"""HEC-HMS run headless: computes, saved states, DSS reads and writes. Skips without HEC-HMS."""

from datetime import timedelta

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
