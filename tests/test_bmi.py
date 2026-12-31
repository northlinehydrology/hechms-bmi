"""HecHmsBmi on HEC's samples: stepped runs against one unbroken run, and each kind of input. Skips without HEC-HMS
and its samples (conftest.py)."""

from __future__ import annotations

import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from hechms_bmi.bmi import INPUT_DEMAND, INPUT_FLOW, INPUT_PET, INPUT_RAIN, INPUT_TEMP, HecHmsBmi, last_update
from hechms_bmi.project import Project, edit_file, hec_minutes

from conftest import HOME

AIR_MEAN = "atmosphere_bottom_air__last-update_time_average_of_temperature"  # the subbasin's, over the update
PET_LAST = "land_surface_water__last-update_time_integral_of_potential_evapotranspiration_volume_flux"

_STORES = ("land_vegetation_canopy_water__depth", "land_surface_depression_water__depth", "soil_water__depth",
           "groundwater_layer~first_water__depth", "groundwater_layer~second_water__depth")

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

RUN = "1970 simulation"

# What a user (Basin Ledger, say) adds to Tifton before coupling: a source and a diversion at its outlet, each read
# from a flow gage. The wrapper adds no elements of its own.
SOURCE_AND_DIVERSION = """Source: In
     Canvas X: 245000
     Canvas Y: 3507000
     Downstream: Station I
     Flow Method: GAGE_FLOW
     Flow Gage: In gage
     End Flow Method:
End:

Diversion: Dv
     Canvas X: 244000
     Canvas Y: 3508000
     Downstream: Station I
     Flow Diverter: Specified
     Flow Gage: Dv gage
     End Flow Diverter:
End:

"""
GAGES = """
Gage: In gage
     Gage: In gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/IN/FLOW//1HOUR/OBS/
End:

Gage: Dv gage
     Gage: Dv gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/DV/FLOW//1HOUR/OBS/
End:
"""


def _tifton(sample, days: int = 4) -> Project:
    prj = sample("tifton")
    (prj.folder / prj.run(RUN)["DSS File"]).unlink(missing_ok=True)
    a, _, _ = prj.window(RUN)
    prj.set_window(RUN, a, a + timedelta(days=days))
    return prj


def _model(prj: Project, run: str = RUN, **extra) -> HecHmsBmi:
    if not HOME.exists():
        pytest.skip(f"no HEC-HMS at {HOME} (set HECHMS_HOME)")
    cfg = prj.folder.parent / f"{prj.folder.name}-{extra.get('run_dir', 'bmi')}.toml"
    keys = {"project": str(prj.hms), "run": run, "hms": str(HOME), "run_dir": f"{prj.folder.name}-bmi", **extra}
    cfg.write_text("".join(f"{k} = {str(v).lower() if isinstance(v, bool) else repr(v)}\n".replace("'", '"')
                           for k, v in keys.items()))
    m = HecHmsBmi()
    m.initialize(str(cfg))
    return m


def _flows_by_day(m: HecHmsBmi, set_before=None) -> list[np.ndarray]:
    out = []
    while m.get_current_time() < m.get_end_time():
        if set_before:
            set_before(m)
        m.update()
        out.append(m.get_value_ptr("element_water~outgoing__volume_flow_rate").copy())
    return out


def test_refuses_a_run_it_cant_step(sample, tmp_path):
    prj = sample("castro")
    cfg = tmp_path / "castro.toml"
    cfg.write_text(f'project = "{prj.hms}"\nrun = "Current"\nhms = "{HOME}"\nrun_dir = "w"\n')
    with pytest.raises(ValueError, match="total-storm"):
        HecHmsBmi().initialize(str(cfg))


def test_stepped_matches_one_run(engine, sample):
    """Four daily updates against one unbroken run of the same control: flows and soil water."""
    one, prj = _tifton(sample), _tifton(sample)
    one.set_states(RUN, None, None, None, dss_file="one.dss")
    engine.compute(one.hms, RUN)
    m = _model(prj)
    assert m.object_ids(m.get_var_grid("element_water~outgoing__volume_flow_rate")) == ["74006", "Station I"]
    assert m.get_input_var_names()[0] == INPUT_RAIN
    got = _flows_by_day(m)
    soil = m.get_value_ptr("soil_water__depth").copy()
    assert len(m.windows) == 4
    with pytest.raises(ValueError):
        m.update_until(m.get_current_time() + 1)
    m.finalize()
    p = "//Station I/FLOW//1Hour/RUN:1970 simulation/"
    ref = engine.read(one.folder / "one.dss", [p])[p]
    days = ref["values"][::24][1:]
    assert np.allclose([g[1] for g in got], np.array(days) * 0.028316846592, rtol=1e-12, atol=0)
    s = engine.read(one.folder / "one.dss", ["//74006/STORAGE-SOIL//1Hour/RUN:1970 simulation/"])
    assert soil[0] == pytest.approx(next(iter(s.values()))["values"][-1] * 0.0254, rel=1e-12)


def test_rain_on_a_gage(sample):
    prj = _tifton(sample, days=2)
    m = _model(prj)
    g = m.get_var_grid(INPUT_RAIN)
    assert m.object_ids(g) == ["Gage 38"]
    rate = 0.01 / 86400  # 10 mm a day
    m.set_value(INPUT_RAIN, np.array([rate]))
    m.update()
    rain = m.get_value_ptr("atmosphere_water__last-update_time_integral_of_precipitation_leq-volume_flux")[0]
    assert rain == pytest.approx(0.01, rel=1e-12)
    m.set_value(INPUT_RAIN, np.array([np.nan]))  # the gage's own record again
    m.update()
    m.finalize()
    gage = (prj.folder.parent / f"{prj.folder.name}-bmi" / "tifton.gage").read_text()
    assert "/ARS/000038/PRECIP-CUM/01APR1968/15MIN/OBS/" in gage


def _source_and_diversion(engine, sample, diversion_gage: str = "Dv gage") -> Project:
    """Tifton for two days with SOURCE_AND_DIVERSION at its outlet, subbasin 74006 draining to the diversion, and
    the diversion reading ``diversion_gage``."""
    prj = _tifton(sample, days=2)
    basin = prj.folder / "Tifton.basin"
    text = basin.read_text()
    i = text.index("Basin Layer Properties:")
    basin.write_text(text[:i] + SOURCE_AND_DIVERSION + text[i:])
    edit_file(basin, "Subbasin", "74006", {"Downstream": "Dv"})
    edit_file(basin, "Diversion", "Dv", {"Flow Gage": diversion_gage})
    prj.gage_file.write_text(prj.gage_file.read_text() + GAGES)
    a, b, _ = prj.window(RUN)
    hours = [int((a - timedelta(days=1) - __import__("datetime").datetime(1899, 12, 31)).total_seconds() // 60)
             + 60 * k for k in range(24 * 5)]
    for path in ("/USERS/IN/FLOW//1HOUR/OBS/", "/USERS/DV/FLOW//1HOUR/OBS/"):
        engine.write(prj.folder / "users.dss", path, hours, [0.0] * len(hours), "CFS", "INST-VAL")
    return prj


def test_source_and_diversion_flows(engine, sample):
    """A source's flow and a specified diversion's demand are two inputs, each on a grid of its own."""
    m = _model(_source_and_diversion(engine, sample))
    assert m.object_ids(m.get_var_grid(INPUT_FLOW)) == ["In gage"]
    assert m.object_ids(m.get_var_grid(INPUT_DEMAND)) == ["Dv gage"]
    assert m.get_var_grid(INPUT_FLOW) != m.get_var_grid(INPUT_DEMAND)
    m.set_value(INPUT_FLOW, np.array([2.0]))
    m.set_value(INPUT_DEMAND, np.array([0.1]))
    m.update()
    el = m.object_ids(m.get_var_grid("element_water~outgoing__volume_flow_rate"))
    q = m.get_value_ptr("element_water~outgoing__volume_flow_rate")
    assert q[el.index("In")] == pytest.approx(2.0, rel=1e-12)
    assert m.get_value_ptr("channel_water__diversion_volume_flow_rate")[0] == pytest.approx(0.1, rel=1e-12)
    vol = m.get_value_ptr("element_water~outgoing__last-update_time_integral_of_volume_flow_rate")[el.index("In")]
    assert vol == pytest.approx(2.0 * 86400, rel=1e-9)
    m.finalize()


def test_a_gage_a_source_and_a_diversion_both_read(engine, sample):
    """A flow gage both a source and a specified diversion read is one series: a node on both grids, set as one."""
    m = _model(_source_and_diversion(engine, sample, diversion_gage="In gage"))
    assert m.object_ids(m.get_var_grid(INPUT_FLOW)) == ["In gage"]
    assert m.object_ids(m.get_var_grid(INPUT_DEMAND)) == ["In gage"]
    m.set_value(INPUT_FLOW, np.array([2.0]))
    m.set_value(INPUT_DEMAND, np.array([0.1]))  # the same series: the source's flow is now 0.1 too
    assert m.get_value_ptr(INPUT_FLOW)[0] == 0.1
    m.update()
    el = m.object_ids(m.get_var_grid("element_water~outgoing__volume_flow_rate"))
    assert m.get_value_ptr("element_water~outgoing__volume_flow_rate")[el.index("In")] == pytest.approx(0.1, rel=1e-12)
    assert m.get_value_ptr("channel_water__diversion_volume_flow_rate")[0] == pytest.approx(0.1, rel=1e-12)
    m.finalize()


def test_set_state(sample):
    """Setting soil water to what it is changes nothing; halving it lowers the next day's soil water."""
    runs = {}
    for case in ("as is", "same", "half"):
        m = _model(_tifton(sample, days=2))
        m.update()
        soil = m.get_value_ptr("soil_water__depth").copy()
        if case == "same":
            m.set_value("soil_water__depth", soil)
        if case == "half":
            m.set_value("soil_water__depth", soil / 2)
            assert m.get_value_ptr("soil_water__depth")[0] == soil[0] / 2
        m.update()
        runs[case] = (m.get_value_ptr("soil_water__depth")[0],
                      m.get_value_ptr("element_water~outgoing__volume_flow_rate")[1])
        m.finalize()
    assert runs["same"] == runs["as is"]
    assert runs["half"][0] < 0.6 * runs["as is"][0]


def _snowy(sample, engine, et: str, start: datetime, days: int) -> Project:
    """Tifton with temperature-index snow in two bands and an air temperature gage (scripts/snow_sample.py)."""
    # Imported here, not at the top: the wheel's check runs these tests without scripts/, where they skip
    # (no HEC-HMS), and the import at the top would stop the whole module from loading.
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from snow_sample import make_snowy

    prj = sample("tifton")
    (prj.folder / prj.run(RUN)["DSS File"]).unlink(missing_ok=True)
    make_snowy(prj, engine, et=et)
    prj.set_window(RUN, start, start + timedelta(days=days))
    return prj


def test_snow_stepped_matches_one_run(engine, sample):
    """Four daily updates in mid-February, with snow on the ground, against one unbroken run: snow water equivalent,
    the pack's liquid water and cold content, and the outlet's flow."""
    start = datetime(1970, 2, 15, 1)
    one, prj = _snowy(sample, engine, "hamon", start, 4), _snowy(sample, engine, "hamon", start, 4)
    one.set_states(RUN, None, None, None, dss_file="one.dss")
    engine.compute(one.hms, RUN)
    m = _model(prj)
    names = ("snowpack__liquid-equivalent_depth", "snowpack_water~liquid__depth",
             "snowpack__cold_content_liquid-equivalent_depth", "element_water~outgoing__volume_flow_rate")
    got = []
    while m.get_current_time() < m.get_end_time():
        m.update()
        got.append([m.get_value_ptr(n).copy() for n in names])
    m.finalize()
    ref = {}
    for n, par in zip(names[:3], ("SWE", "LIQUID WATER", "COLD CONTENT")):
        p = f"//74006/{par}//1Hour/RUN:1970 simulation/"
        ref[n] = np.array(engine.read(one.folder / "one.dss", [p])[p]["values"][::24][1:]) * 0.0254
    p = "//Station I/FLOW//1Hour/RUN:1970 simulation/"
    ref[names[3]] = np.array(engine.read(one.folder / "one.dss", [p])[p]["values"][::24][1:]) * 0.028316846592
    swe = ref["snowpack__liquid-equivalent_depth"]
    assert swe.min() > 0.001 and np.ptp(swe) > 0.005  # there is snow, and it changes
    for k, n in enumerate(names):
        col = -1 if n == names[3] else 0
        assert np.allclose([g[k][col] for g in got], ref[n], rtol=1e-12, atol=1e-15), n


def test_temperature_on_a_gage(engine, sample):
    """A cold day: Tifton's rain falls as snow and stays. Then a warm one: the pack melts. The subbasin's air
    temperature is what was set."""
    prj = _snowy(sample, engine, "hamon", datetime(1970, 1, 1, 1), 2)
    m = _model(prj)
    g = m.get_var_grid(INPUT_TEMP)
    assert m.object_ids(g) == ["Thermo"]
    assert m.get_var_units(INPUT_TEMP) == "degC"
    assert INPUT_TEMP in m.get_input_var_names()
    m.set_value(INPUT_TEMP, np.array([-15.0]))
    m.set_value(INPUT_RAIN, np.array([0.02 / 86400]))  # 20 mm, all of it snow
    m.update()
    assert m.get_value_ptr(AIR_MEAN)[0] == pytest.approx(-15.0, abs=1e-9)
    swe = m.get_value_ptr("snowpack__liquid-equivalent_depth")[0]
    assert m.get_value_ptr("land_surface_water__last-update_time_integral_of_rain-and-snowmelt_volume_flux")[0] == 0.0
    # the bands started with 0 and 25.4 mm (0.6 and 0.4 of the area): 10.16 mm, plus the day's snow less the canopy's
    fall = m.get_value_ptr("land_vegetation_canopy_water__last-update_time_integral_of_throughfall_volume_flux")[0]
    assert swe == pytest.approx(0.01016 + fall, rel=1e-9)
    cold_pet = m.get_value_ptr(PET_LAST)[0]
    m.set_value(INPUT_TEMP, np.array([10.0]))
    m.set_value(INPUT_RAIN, np.array([0.0]))
    m.update()
    # Hamon's ET is computed from the same temperature
    assert m.get_value_ptr(PET_LAST)[0] > 2 * cold_pet
    assert m.get_value_ptr(AIR_MEAN)[0] == pytest.approx(10.0, abs=1e-9)
    assert m.get_value_ptr("snowpack__liquid-equivalent_depth")[0] < swe
    assert m.get_value_ptr("land_surface_water__last-update_time_integral_of_rain-and-snowmelt_volume_flux")[0] > 0.0
    m.finalize()


def test_et_on_a_gage(engine, sample):
    prj = _snowy(sample, engine, "gage", datetime(1970, 4, 1, 1), 2)
    m = _model(prj)
    assert m.object_ids(m.get_var_grid(INPUT_PET)) == ["PET"]
    rate = 0.004 / 86400  # 4 mm a day
    m.set_value(INPUT_PET, np.array([rate]))
    m.update()
    pet = m.get_value_ptr(PET_LAST)[0]
    assert pet == pytest.approx(0.004, rel=1e-12)
    m.set_value(INPUT_PET, np.array([np.nan]))  # the gage's own series again
    m.update()
    m.finalize()
    gage = (prj.folder.parent / f"{prj.folder.name}-bmi" / "tifton.gage").read_text()
    assert "/SNOW-TEST/PET/ET-POTENTIAL//1HOUR/INVENTED/" in gage


def test_set_state_in_every_band(engine, sample):
    """With snow, each elevation band keeps its own soil moisture stores; setting soil water sets them all."""
    prj = _snowy(sample, engine, "hamon", datetime(1970, 1, 1, 1), 2)
    m = _model(prj, keep_states=True)  # reads the state an earlier update saved
    m.update()
    m.set_value("soil_water__depth", np.array([0.1]))
    state = m.windows[-1]["state"]
    m.update()
    m.finalize()
    text = m.project.state_file(state).read_text()
    assert text.count("Soil Storage: 100.0") == 2


def test_set_state_before_the_first_update(sample):
    """Before the first update a state reads NaN (none saved yet) and can only be set to what it reads, which
    changes nothing: the run is as if it hadn't been set. Any value is refused."""
    runs = {}
    for case in ("as is", "same"):
        m = _model(_tifton(sample, days=2))
        soil = m.get_value_ptr("soil_water__depth").copy()
        assert np.isnan(soil).all()
        if case == "same":
            m.set_value("soil_water__depth", soil)
            with pytest.raises(RuntimeError, match="after the first update"):
                m.set_value("soil_water__depth", np.full_like(soil, 0.1))
        m.update()
        runs[case] = m.get_value_ptr("soil_water__depth")[0]
        m.finalize()
    assert runs["same"] == runs["as is"]


def test_series_over_updates(sample):
    """Each update's FLOW series: HEC-HMS's hourly points from the update's start to its end, in m3 s-1, each
    starting where the last ended; HEC-HMS's own volume over the update is the trapezoid of its points to rounding.
    A period series has a point per step. Earlier updates' series come back from their kept results."""
    prj = _tifton(sample)
    m = _model(prj, keep_results=True)
    m.set_value(INPUT_RAIN, np.array([0.02 / 86400]))  # a wet first day, so the hydrograph moves
    with pytest.raises(RuntimeError, match="no update yet"):
        m.series("Station I")
    got, first = [], []
    while m.get_current_time() < m.get_end_time():
        m.update()
        if m.get_current_time() == 86400:
            m.set_value(INPUT_RAIN, np.array([np.nan]))
        s = m.series("Station I")
        assert (s.units, s.kind, s.param, s.start, s.end) == ("m3 s-1", "INST-VAL", "FLOW",
                                                             m.get_current_time() - 86400, m.get_current_time())
        assert s.times[0] == s.start and s.times[-1] == s.end and len(s.times) == 25
        assert s.values[-1] == m.get_value_ptr("element_water~outgoing__volume_flow_rate")[1]
        assert s.volume == m.get_value_ptr("element_water~outgoing__last-update_time_integral_of_volume_flow_rate")[1]
        trap = float(np.sum((s.values[1:] + s.values[:-1]) / 2 * np.diff(s.times)))
        assert s.volume == pytest.approx(trap, rel=1e-13, abs=0)
        first.append(s.values[0])
        got.append(s)
        rain = m.series("74006", "precip-inc")  # a period series: one per step, at each step's end
        assert rain.kind == "PER-CUM" and len(rain.times) == 24 and rain.times[0] == s.start + 3600
        assert rain.volume is None
        assert rain.values.sum() == pytest.approx(
            m.get_value_ptr("atmosphere_water__last-update_time_integral_of_precipitation_leq-volume_flux")[0],
            rel=1e-12)
    assert all(a == b.values[-1] for a, b in zip(first[1:], got[:-1]))
    early = m.series("Station I", window=0)  # read back from the window's kept results
    assert np.array_equal(early.values, got[0].values) and np.array_equal(early.times, got[0].times)
    assert early.volume == got[0].volume
    with pytest.raises(KeyError, match="writes no STORAGE-SOIL"):
        m.series("Station I", "STORAGE-SOIL")
    with pytest.raises(IndexError):
        m.series("Station I", window=4)
    m.finalize()


def test_series_without_inputs_is_the_unbroken_runs(engine, sample):
    """With the gages on their own series, the joined hourly FLOW at every element is the unbroken run's, bit for
    bit."""
    one, prj = _tifton(sample, days=3), _tifton(sample, days=3)
    one.set_states(RUN, None, None, None, dss_file="one.dss")
    engine.compute(one.hms, RUN)
    m = _model(prj)
    joined: dict[str, list] = {"74006": [], "Station I": []}
    while m.get_current_time() < m.get_end_time():
        m.update()
        for e, vals in joined.items():
            s = m.series(e)
            vals.extend(s.values if not vals else s.values[1:])
    with pytest.raises(ValueError, match="keep_results"):
        m.series("Station I", window=0)
    m.finalize()
    for e, vals in joined.items():
        p = f"//{e}/FLOW//1Hour/RUN:1970 simulation/"
        ref = np.array(engine.read(one.folder / "one.dss", [p])[p]["values"]) * 0.028316846592
        assert len(vals) == 3 * 24 + 1
        assert np.array_equal(np.array(vals), ref[: len(vals)]), e


def _everything(m: HecHmsBmi) -> dict[str, np.ndarray]:
    out = {n: m.get_value_ptr(n).copy() for n in m.get_output_var_names()}
    for e, prm in sorted(m._last_points):
        s = m.series(e, prm)
        out[f"{e}|{prm}|t"], out[f"{e}|{prm}|v"] = s.times, s.values
        out[f"{e}|{prm}|vol"] = np.array([np.nan if s.volume is None else s.volume])
    return out


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(np.array_equal(a[k], b[k], equal_nan=True) for k in a)


def _schedule(m: HecHmsBmi, k: int) -> None:
    """Rain set on the first update and held, the gage's own again on the fourth; soil water set before the third."""
    if k == 0:
        m.set_value(INPUT_RAIN, np.array([0.015 / 86400]))
    if k == 2:
        m.set_value("soil_water__depth", m.get_value_ptr("soil_water__depth") * 0.8)
    if k == 3:
        m.set_value(INPUT_RAIN, np.array([np.nan]))


def test_save_and_load_continue_bit_for_bit(sample, tmp_path):
    """Saved after two updates, with rain held and a soil water state set but not yet written, and loaded into a
    new model in a new run folder: the last two updates give the straight run's every value and series, bit for
    bit. Without the state that was set, they don't."""
    prj = _tifton(sample)
    straight = _model(prj, run_dir="straight")
    rows = []
    for k in range(4):
        _schedule(straight, k)
        straight.update()
        rows.append(_everything(straight))
    straight.finalize()

    first = _model(prj, run_dir="first")
    for k in range(2):
        _schedule(first, k)
        first.update()
        assert _same(_everything(first), rows[k])
    _schedule(first, 2)  # set before the save: carried, written by the next update
    saved = first.save_state(tmp_path / "saved")
    first.finalize()
    shutil.rmtree(first.run_dir)
    assert sorted(p.name for p in saved.iterdir()) == ["bmi_w00001.state", "manifest.json", "model.basin", "values.npz"]

    second = _model(prj, run_dir="second")
    ptr = second.get_value_ptr("element_water~outgoing__volume_flow_rate")
    second.load_state(saved)
    assert second.get_current_time() == 2 * 86400 and len(second.windows) == 2
    assert ptr is second.get_value_ptr("element_water~outgoing__volume_flow_rate")
    assert np.array_equal(ptr, rows[1]["element_water~outgoing__volume_flow_rate"])
    assert second.get_value_ptr(INPUT_RAIN)[0] == 0.015 / 86400
    assert second.series("Station I").volume == rows[1]["Station I|FLOW|vol"][0]
    for k in (2, 3):
        if k == 3:
            _schedule(second, k)
        second.update()
        assert _same(_everything(second), rows[k]), k
    second.finalize()

    # the same, but losing the state set before the save: the test would see it
    third = _model(prj, run_dir="third")
    third.load_state(saved)
    third._pending.clear()
    third.update()
    assert not np.array_equal(third.get_value_ptr("soil_water__depth"), rows[2]["soil_water__depth"])
    third.finalize()


def test_window_states_dont_pile_up(sample):
    """Each update deletes the state it started from once it has saved its own, and drops it from HEC-HMS's index;
    the results match a run that keeps them all (keep_states = true)."""
    prj = _tifton(sample)
    pruned = _model(prj, run_dir="pruned")
    kept = _model(prj, run_dir="kept", keep_states=True)
    for k in range(4):
        pruned.update()
        kept.update()
        assert _same(_everything(pruned), _everything(kept))
        folder = pruned.project.folder / "basinStates"
        assert sorted(p.name for p in folder.glob("bmi_w*.state")) == [f"bmi_w{k:05d}.state"]
        index = pruned._index_file().read_text()
        assert [ln.split(":", 1)[1].strip() for ln in index.splitlines() if ln.startswith("Snapshot:")
                and "bmi_w" in ln] == [f"bmi_w{k:05d}"]
    assert len(list((kept.project.folder / "basinStates").glob("bmi_w*.state"))) == 4
    pruned.finalize()
    kept.finalize()


def test_load_state_refuses(sample, tmp_path):
    """A saved state loads only before the first update, and only into the model it came from."""
    prj = _tifton(sample, days=2)
    m = _model(prj, run_dir="a")
    m.update()
    saved = m.save_state(tmp_path / "saved")
    with pytest.raises(RuntimeError, match="before the first update"):
        m.load_state(saved)
    m.finalize()
    (tmp_path / "junk").mkdir()
    (tmp_path / "junk" / "x").write_text("x")
    other = _model(prj, run_dir="b")
    with pytest.raises(FileExistsError):
        other.save_state(tmp_path / "junk")
    other.finalize()
    basin = prj.folder / "Tifton.basin"
    basin.write_text(basin.read_text().replace("Description:", "Description: changed", 1))
    changed = _model(prj, run_dir="c")
    with pytest.raises(ValueError, match="basin file differs"):
        changed.load_state(saved)
    changed.finalize()


def _edit_basin(prj: Project, **props) -> None:
    edit_file(prj.folder / "Tifton.basin", "Subbasin", "74006", {k.replace("_", " "): v for k, v in props.items()})


def test_warm_start_with_other_parameters(sample, tmp_path):
    """parameters="own": a wet state carries on in a model with other parameters. The stores are kept, one over its
    new capacity is cut to it and reported, and water closes. Left over capacity, it would leave as runoff at once."""
    prj = _tifton(sample, days=4)
    a = _model(prj, run_dir="a")
    a.set_value(INPUT_RAIN, np.array([0.06 / 86400]))
    a.update()
    a.set_value(INPUT_RAIN, np.array([0.0]))
    saved = a.save_state(tmp_path / "saved")
    a.update()
    want = _everything(a)
    a.finalize()

    same = _model(prj, run_dir="same")
    same.load_state(saved, parameters="own")
    assert same.state_changes == {"parameters": [], "removed": []}
    same.update()
    assert _same(_everything(same), want)
    same.finalize()

    # smaller soil (5 in; it holds about 8.9), faster runoff, slower percolation to layer 2
    _edit_basin(prj, Soil_Storage_Capacity="5.0", Soil_Tension_Capacity="4.5", Time_of_Concentration="5",
                Groundwater_1_Maximum_Percolation="0.01")
    b = _model(prj, run_dir="b")
    with pytest.raises(ValueError, match="basin file differs"):
        b.load_state(saved)
    b.load_state(saved, parameters="own")
    assert {(c["property"], c["saved"], c["here"]) for c in b.state_changes["parameters"]} == {
        ("Soil Storage Capacity", 9.0, 5.0), ("Soil Tension Capacity", 8.5, 4.5), ("Time of Concentration", 20.0, 5.0),
        ("Groundwater 1 Maximum Percolation", 0.02, 0.01)}
    (cut,) = b.state_changes["removed"]
    soil = "soil_water__depth"
    assert cut["variable"] == soil and cut["here_mm"] == pytest.approx(127.0) and cut["removed_mm"] > 50
    assert b.get_value_ptr(soil)[0] == pytest.approx(0.127)
    before = sum(b.get_value_ptr(n)[0] for n in b.get_output_var_names() if n in _STORES)
    b.update()
    after = sum(b.get_value_ptr(n)[0] for n in b.get_output_var_names() if n in _STORES)
    total = lambda n: b.get_value_ptr(n)[0]
    out = (total("land_vegetation_canopy_water__last-update_time_integral_of_evaporation_volume_flux")
           + total("groundwater_layer~first_water~outgoing__last-update_time_integral_of_volume_flux")
           + total("groundwater_layer~second_water~outgoing__last-update_time_integral_of_volume_flux")
           + total("land_surface_water__last-update_time_integral_of_runoff_volume_flux"))
    assert abs(total("land_surface_water__last-update_time_integral_of_runoff_volume_flux")) < 1e-6
    assert before - after == pytest.approx(out, abs=2e-5)
    b.finalize()

    (saved / "model.basin").rename(tmp_path / "kept.basin")  # as a state saved by 0.6.1
    c = _model(prj, run_dir="c")
    with pytest.raises(FileNotFoundError, match="model.basin"):
        c.load_state(saved, parameters="own")
    shutil.copy2(prj.folder / "Tifton.basin", saved / "model.basin")
    with pytest.raises(ValueError, match="isn't the basin file"):
        c.load_state(saved, parameters="own")
    shutil.copy2(tmp_path / "kept.basin", saved / "model.basin")
    c.load_state(saved, parameters="own")
    c.finalize()

    _edit_basin(prj, Area="20.0")
    d = _model(prj, run_dir="d")
    with pytest.raises(ValueError, match="Area"):
        d.load_state(saved, parameters="own")
    d.finalize()


def test_save_before_the_first_update(sample, tmp_path):
    """A state saved before any update loads as the start: the run is as if nothing had been loaded."""
    prj = _tifton(sample, days=2)
    a = _model(prj, run_dir="a")
    saved = a.save_state(tmp_path / "saved")
    assert not list(saved.glob("*.state"))
    a.update()
    want = _everything(a)
    a.finalize()
    b = _model(prj, run_dir="b")
    b.load_state(saved)
    b.update()
    assert _same(_everything(b), want)
    b.finalize()


# Groundwater layer 2 as a pass-through (docs/hechms-notes.md, "Groundwater layers"): HEC-HMS's largest percolation
# rate (500 mm/hr) and routing coefficient (10000 hr) for it, an inch of storage, empty at the start; layer 1 starts
# half full so both layers move water in four days.
PASS_THROUGH = {"Initial Gw1 Storage Percent": "50", "Initial Gw2 Storage Percent": "0",
                "Groundwater 2 Storage Capacity": "1.0",
                "Groundwater 2 Maximum Percolation": "19.68", "Groundwater 2 Routing Coefficient": "10000",
                "GW-2 Initial Baseflow": "0"}
# layer 2's percolation (PERC-GW-2) is the aquifer recharge, which the BMI gives under that name alone
GW = ("groundwater_layer~first_water~outgoing__time_integral_of_volume_flux",
      "groundwater_layer~second_water~outgoing__time_integral_of_volume_flux",
      "groundwater_layer~first_water__time_integral_of_percolation_volume_flux",
      "soil_water_sat-zone_top__time_integral_of_recharge_volume_flux")


def test_groundwater_layers(engine, sample):
    """Each layer's outflow and percolation over each update are HEC-HMS's own over that day in the unbroken run,
    and with the stores they close each layer's balance; layer 2's percolation is the aquifer recharge, and the
    BMI has no second name for it. Set up as a pass-through, layer 2 sends nearly all its water to the aquifer and
    makes almost no baseflow."""
    one, prj = _tifton(sample), _tifton(sample)
    for p in (one, prj):
        edit_file(p.folder / "Tifton.basin", "Subbasin", "74006", PASS_THROUGH)
    one.set_states(RUN, None, None, None, dss_file="one.dss")
    engine.compute(one.hms, RUN)
    m = _model(prj)
    assert set(GW) <= set(m.get_output_var_names())
    assert not any("layer~second_water__time_integral_of_percolation" in v for v in m.get_output_var_names())
    for v in GW:
        assert m.get_var_units(v) == "m" and m.get_var_units(last_update(v)) == "m"
        assert m.get_var_grid(v) == m.get_var_grid("soil_water_sat-zone_top__time_integral_of_recharge_volume_flux")
    assert m.get_var_units("groundwater_layer~second_water__baseflow_volume_flow_rate") == "m3 s-1"
    names = ("OUTFLOW-GW-1", "OUTFLOW-GW-2", "PERC-GW-1", "PERC-GW-2")
    paths = {n: f"//74006/{n}//1Hour/RUN:1970 simulation/" for n in names}
    ref = engine.read(one.folder / "one.dss", list(paths.values()), arrays=True)
    stores = [m.get_value_ptr(f"groundwater_layer~{k}_water__depth").copy() for k in ("first", "second")]
    day = 0
    while m.get_current_time() < m.get_end_time():
        m.update()
        got = {v: m.get_value_ptr(last_update(v))[0] for v in GW}
        for v, n in zip(GW, names):
            assert ref[paths[n]]["times"][0] == hec_minutes(one.window(RUN)[0]) + 60  # a period series' first step
            want = ref[paths[n]]["values"][24 * day: 24 * day + 24].sum() * 0.0254
            assert got[v] == pytest.approx(want, rel=1e-12, abs=1e-15)
        perc_soil = m.get_value_ptr("soil_water__last-update_time_integral_of_percolation_volume_flux")[0]
        new = [m.get_value_ptr(f"groundwater_layer~{k}_water__depth").copy() for k in ("first", "second")]
        if day:  # the stores are known from the first update's end
            in1 = perc_soil - got[GW[2]] - got[GW[0]]
            in2 = got[GW[2]] - got[GW[3]] - got[GW[1]]
            assert new[0][0] - stores[0][0] == pytest.approx(in1, abs=1e-12)
            assert new[1][0] - stores[1][0] == pytest.approx(in2, abs=1e-12)
        stores, day = new, day + 1
    totals = {v: m.get_value_ptr(v)[0] for v in GW}
    assert totals[GW[2]] > 1e-4  # layer 1 percolated
    assert totals[GW[3]] > 0.99 * totals[GW[2]]  # and layer 2 passed it on
    assert totals[GW[1]] < 1e-3 * totals[GW[3]]
    assert 0 < m.get_value_ptr("groundwater_layer~second_water__baseflow_volume_flow_rate")[0] < 1e-3
    m.finalize()
