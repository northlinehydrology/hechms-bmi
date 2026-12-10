"""HecHmsBmi on HEC's samples: stepped runs against one unbroken run, and each kind of input. Skips without HEC-HMS
and its samples (conftest.py)."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from hechms_bmi.bmi import INPUT_FLOW, INPUT_RAIN, HecHmsBmi
from hechms_bmi.project import Project, edit_file

from conftest import HOME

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
    cfg = prj.folder.parent / f"{prj.folder.name}.toml"
    lines = [f'project = "{prj.hms}"', f'run = "{run}"', f'hms = "{HOME}"',
             f'run_dir = "{prj.folder.name}-bmi"'] + [f"{k} = {v!r}" for k, v in extra.items()]
    cfg.write_text("\n".join(lines).replace("'", '"') + "\n")
    m = HecHmsBmi()
    m.initialize(str(cfg))
    return m


def _flows_by_day(m: HecHmsBmi, set_before=None) -> list[np.ndarray]:
    out = []
    while m.get_current_time() < m.get_end_time():
        if set_before:
            set_before(m)
        m.update()
        out.append(m.get_value_ptr("element_water__volume_flow_rate").copy())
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
    assert m.object_ids(m.get_var_grid("element_water__volume_flow_rate")) == ["74006", "Station I"]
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
    assert m.get_value_ptr("atmosphere_water__precipitation_depth_last_update")[0] == pytest.approx(0.01, rel=1e-12)
    m.set_value(INPUT_RAIN, np.array([np.nan]))  # the gage's own record again
    m.update()
    m.finalize()
    gage = (prj.folder.parent / f"{prj.folder.name}-bmi" / "tifton.gage").read_text()
    assert "/ARS/000038/PRECIP-CUM/01APR1968/15MIN/OBS/" in gage


def test_source_and_diversion_flows(engine, sample):
    prj = _tifton(sample, days=2)
    basin = prj.folder / "Tifton.basin"
    text = basin.read_text()
    i = text.index("Basin Layer Properties:")
    basin.write_text(text[:i] + SOURCE_AND_DIVERSION + text[i:])
    edit_file(basin, "Subbasin", "74006", {"Downstream": "Dv"})
    prj.gage_file.write_text(prj.gage_file.read_text() + GAGES)
    a, b, _ = prj.window(RUN)
    hours = [int((a - timedelta(days=1) - __import__("datetime").datetime(1899, 12, 31)).total_seconds() // 60)
             + 60 * k for k in range(24 * 5)]
    for path in ("/USERS/IN/FLOW//1HOUR/OBS/", "/USERS/DV/FLOW//1HOUR/OBS/"):
        engine.write(prj.folder / "users.dss", path, hours, [0.0] * len(hours), "CFS", "INST-VAL")
    m = _model(prj)
    g = m.get_var_grid(INPUT_FLOW)
    assert m.object_ids(g) == ["In gage", "Dv gage"]
    m.set_value(INPUT_FLOW, np.array([2.0, 0.1]))
    m.update()
    el = m.object_ids(m.get_var_grid("element_water__volume_flow_rate"))
    q = m.get_value_ptr("element_water__volume_flow_rate")
    assert q[el.index("In")] == pytest.approx(2.0, rel=1e-12)
    assert m.get_value_ptr("diversion_water__volume_flow_rate")[0] == pytest.approx(0.1, rel=1e-12)
    vol = m.get_value_ptr("element_water__flow_volume_last_update")[el.index("In")]
    assert vol == pytest.approx(2.0 * 86400, rel=1e-9)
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
        runs[case] = (m.get_value_ptr("soil_water__depth")[0], m.get_value_ptr("element_water__volume_flow_rate")[1])
        m.finalize()
    assert runs["same"] == runs["as is"]
    assert runs["half"][0] < 0.6 * runs["as is"][0]
