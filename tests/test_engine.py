"""HEC-HMS run headless: computes, saved states, DSS reads and writes. Skips without HEC-HMS."""

from datetime import timedelta

import numpy as np
import pytest

from hechms_bmi.engine import Engine
from hechms_bmi.project import find_block, hec_minutes


def test_engine_needs_an_install(tmp_path):
    with pytest.raises(FileNotFoundError):
        Engine(tmp_path)


def _recording_only(prj):
    """Castro on its recording gage alone (its total-storm gages scale to whatever period is computed)."""
    met = prj.met_file("Current")
    lines = met.read_text().splitlines()
    for sub in ("Subbasin-1", "Subbasin-2", "Subbasin-3", "Subbasin-4"):
        b = find_block(lines, "Subbasin", sub)
        lines[b.start + 1: b.end] = ["     Gage: Fire Dept.", "     Volume Weight: 1",
                                      "     Temporal Distribution Weight: 1"]
    met.write_text("\n".join(lines) + "\n")


def test_restart_through_saved_state_matches_one_run(engine, sample):
    run = "Current"
    one, two = sample("castro"), sample("castro")
    for prj in (one, two):
        _recording_only(prj)
    a, _, _ = one.window(run)
    mid, end = a + timedelta(hours=1), a + timedelta(hours=2)
    one.set_window(run, a, end)
    one.set_states(run, None, None, None, dss_file="one.dss")
    engine.compute(one.hms, run)
    two.set_window(run, a, mid)
    two.set_states(run, None, "w0", mid, dss_file="w0.dss")
    engine.compute(two.hms, run)
    assert two.state_file("w0").is_file()
    two.set_window(run, mid, end)
    two.set_states(run, "w0", "w1", end, dss_file="w1.dss")
    engine.compute(two.hms, run)
    p = "//Outlet/FLOW//5Minute/RUN:Current/"
    ref = engine.read(one.folder / "one.dss", [p])[p]
    win = engine.read(two.folder / "w1.dss", [p])[p]
    r = dict(zip(ref["times"], ref["values"]))
    later = [(t, v) for t, v in zip(win["times"], win["values"]) if t > hec_minutes(mid)]
    assert len(later) == 12
    assert max(abs(v - r[t]) for t, v in later) < 1e-9
    assert max(r.values()) > 100  # a flood, not a flat line


def test_dss_round_trip(engine, tmp_path):
    ts = [hec_minutes(__import__("datetime").datetime(1970, 3, 1, h)) for h in range(1, 7)]
    vals = [0.0, 0.25, None, 1e-7, 123456.789, 0.1]
    engine.write(tmp_path / "x.dss", "/A/B/FLOW//1HOUR/F/", ts, vals, "CFS", "INST-VAL")
    got = engine.read(tmp_path / "x.dss", ["/A/B/FLOW//1HOUR/F/"])["/A/B/FLOW//1HOUR/F/"]
    assert got["times"] == ts and got["values"] == vals and got["units"] == "CFS"


# -- long series (Dec 11, 2026: a 14-year hourly study stalled on writes and ran the JVM out of memory on reads) ----
FOURTEEN_YEARS = 24 * 365 * 14


def _long(k: int, n: int = FOURTEEN_YEARS) -> tuple[list[int], list[float | None]]:
    import math
    from datetime import datetime

    t0 = hec_minutes(datetime(2013, 1, 1, 1))
    times = [t0 + 60 * i for i in range(n)]  # gaps inside: HEC-DSS trims missing values at the ends of a series
    values = [None if i % 997 == 5 else math.sin(i / 100.0 + k) * 10.0 ** (k % 5) for i in range(n)]
    return times, values


def _bounded(fn, seconds: float, eng: Engine):
    """Run fn on a thread; a session that stops answering fails the test instead of hanging it."""
    import threading

    box = {}

    def go():
        try:
            box["ok"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            box["err"] = e

    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(seconds)
    if th.is_alive():
        if eng._proc is not None:
            eng._proc.kill()  # this session only, by its own handle
        pytest.fail(f"HEC-HMS session gave no answer in {seconds:.0f} s")
    if "err" in box:
        raise box["err"]
    return box["ok"]


@pytest.fixture
def small_engine():
    """A session of its own with a small heap, so a read that holds every value at once runs out."""
    from conftest import HOME

    if not HOME.exists():
        pytest.skip(f"no HEC-HMS at {HOME} (set HECHMS_HOME)")
    eng = Engine(HOME, heap="512m")
    yield eng
    eng.close()


def test_long_writes_answer(small_engine, tmp_path):
    """A 14-year hourly write: HEC-DSS's own messages, flushed from its C buffer, can put the session's reply in the
    middle of a line. The session must still find it."""
    dss = tmp_path / "long.dss"
    for k in range(3):
        times, values = _long(k)
        _bounded(lambda: small_engine.write(dss, f"//S{k}/PRECIP-INC//1HOUR/GAGE/", times, values, "MM", "PER-CUM"),
                 120, small_engine)
    times, values = _long(2)
    got = _bounded(lambda: small_engine.read(dss, ["//S2/PRECIP-INC//1HOUR/GAGE/"]), 120, small_engine)
    s = got["//S2/PRECIP-INC//1HOUR/GAGE/"]
    assert s["times"] == times and s["values"] == values
    assert s["units"] == "MM" and s["type"] == "PER-CUM" and s["interval"] == 60


def test_long_reads_fit_a_small_heap(small_engine, tmp_path):
    """Twenty 14-year hourly series read in one call, with a 512 MB heap: every value back exactly."""
    dss = tmp_path / "long.dss"
    want = {}
    for k in range(20):
        times, values = _long(k)
        path = f"//S{k}/FLOW//1HOUR/R/"
        _bounded(lambda: small_engine.write(dss, path, times, values, "CMS", "PER-AVER"), 120, small_engine)
        want[path] = (times, values)
    got = _bounded(lambda: small_engine.read(dss, list(want)), 300, small_engine)
    assert set(got) == set(want)
    for path, (times, values) in want.items():
        assert got[path]["times"] == times
        assert got[path]["values"] == values  # exact: None where missing, the same doubles elsewhere
    arr = _bounded(lambda: small_engine.read(dss, list(want), arrays=True), 300, small_engine)
    for path, (times, values) in want.items():
        assert arr[path]["times"].tolist() == times
        v = arr[path]["values"]
        assert [None if x != x else x for x in v.tolist()] == values  # NaN where missing, the same doubles elsewhere
    # a window of the same series, by HEC-DSS time
    win = _bounded(lambda: small_engine.read(dss, ["//S3/FLOW//1HOUR/R/"], "01JUL2020 0100", "02JUL2020 2400"),
                   60, small_engine)["//S3/FLOW//1HOUR/R/"]
    times, values = want["//S3/FLOW//1HOUR/R/"]
    i = times.index(win["times"][0])
    assert len(win["times"]) == 48 and win["values"] == values[i:i + 48]


# -- the session's framing and series files, without HEC-HMS -------------------------------------------------------
def test_answer_found_after_hec_dss_text():
    from hechms_bmi.engine import split_reply

    assert split_reply("23:07:01.854 -----DSS--- zwrite  Han@@HECHMS_BMI {\"ok\": true}\n") == (
        "23:07:01.854 -----DSS--- zwrite  Han", {"ok": True})
    assert split_reply('@@HECHMS_BMI {"ready": true}\n') == ("", {"ready": True})
    assert split_reply("NOTE 10008: Finished opening project\n") == ("NOTE 10008: Finished opening project\n", None)


def test_series_file_round_trip():
    import io
    import struct

    from hechms_bmi.engine import UNDEFINED, pack, unpack

    times = [-5, 0, 60, 2**31 - 1]
    values = [0.1, None, -3.4028234663852886e38, 1e-300]
    buf = pack(times, values)
    assert buf[:4] == struct.pack(">i", -5) and buf[16:24] == struct.pack(">d", 0.1)
    assert buf[24:32] == struct.pack(">d", UNDEFINED)
    two = buf + pack([7], [float("inf")])
    layout = [["/A/B/C//1HOUR/F/", {"nt": 4, "nv": 4, "units": "MM", "type": "PER-CUM", "interval": 60}],
              ["/A/X/C//1HOUR/F/", {"nt": 1, "nv": 1, "units": "MM", "type": "PER-CUM", "interval": 60}]]
    got = unpack(io.BytesIO(two), layout)
    a = got["/A/B/C//1HOUR/F/"]
    assert a["times"] == times and a["values"] == [0.1, None, None, 1e-300] and a["units"] == "MM"
    assert got["/A/X/C//1HOUR/F/"]["values"] == [float("inf")]
    arr = unpack(io.BytesIO(two), layout, arrays=True)["/A/B/C//1HOUR/F/"]
    assert arr["times"].dtype == np.int64 and arr["values"].dtype == np.float64
    assert arr["times"].tolist() == times and arr["units"] == "MM"
    assert np.array_equal(arr["values"], [0.1, np.nan, np.nan, 1e-300], equal_nan=True)
    from hechms_bmi.engine import EngineError

    with pytest.raises(EngineError):
        unpack(io.BytesIO(two[:-1]), layout)
    with pytest.raises(EngineError):
        unpack(io.BytesIO(two + b"x"), layout)
    with pytest.raises(ValueError):
        pack([2**31], [1.0])
    with pytest.raises(ValueError):
        pack([1, 2], [1.0])
