"""HEC-HMS's text files: blocks, property edits, times. Needs no HEC-HMS."""

from datetime import datetime

import pytest

from hechms_bmi.project import (Project, basin_changes, blocks, find_block, from_hec_minutes, get_prop, hec_minutes, hms_date,
                                hms_time, parse_hms_datetime, set_props)

RUN = """Run: Day run
     Description: test
     Log File: day.log
     DSS File: day.dss
     Basin: B
     Precip: M
     Control: C
     Save State Type: None
     Time-Series Output: Save All
End:

Run: Other
     Basin: B
     Precip: M
     Control: C
End:
"""

HMS = """Project: p
     Version: 4.14
End:

Precipitation: M
     Filename: M.met
End:

Basin: B
     Filename: B.basin
End:

Control: C
     FileName: C.control
End:
"""

CONTROL = """Control: C
     Start Date: 1 January 1970
     Start Time: 01:00
     End Date: 30 June 1970
     End Time: 01:00
     Time Interval: 60
End:
"""


def test_blocks():
    lines = RUN.splitlines()
    assert [(b.kind, b.name) for b in blocks(lines)] == [("Run", "Day run"), ("Run", "Other")]
    b = find_block(lines, "Run", "Day run")
    assert get_prop(lines, b, "Control") == "C"
    with pytest.raises(KeyError):
        find_block(lines, "Run")


def test_set_props_replaces_adds_and_removes_in_one_block():
    lines = set_props(RUN.splitlines(), "Run", "Day run",
                      {"Save State Type": "At Specified Time", "Start State Name": "w0", "Description": None})
    b = find_block(lines, "Run", "Day run")
    body = lines[b.start + 1: b.end]
    assert "     Save State Type: At Specified Time" in body
    assert body[-1] == "     Start State Name: w0"
    assert not any(ln.startswith("     Description") for ln in body)
    other = find_block(lines, "Run", "Other")
    assert get_prop(lines, other, "Start State Name") is None


def test_times():
    t = datetime(1970, 3, 1, 1, 0)
    assert hms_date(t) == "1 March 1970" and hms_time(t) == "01:00"
    assert parse_hms_datetime("1 March 1970", "01:00") == t
    assert parse_hms_datetime("28 February 1970", "24:00") == datetime(1970, 3, 1)
    assert hec_minutes(datetime(1900, 1, 1)) == 1440
    assert from_hec_minutes(hec_minutes(t)) == t


def test_project_window_and_states(tmp_path):
    (tmp_path / "p.hms").write_text(HMS)
    (tmp_path / "p.run").write_text(RUN)
    (tmp_path / "C.control").write_text(CONTROL)
    prj = Project.find(tmp_path)
    assert prj.window("Day run") == (datetime(1970, 1, 1, 1), datetime(1970, 6, 30, 1), 60)
    prj.set_window("Day run", datetime(1970, 1, 2, 1), datetime(1970, 1, 3, 1))
    assert prj.window("Day run")[:2] == (datetime(1970, 1, 2, 1), datetime(1970, 1, 3, 1))
    prj.set_states("Day run", "w0", "w1", datetime(1970, 1, 3, 1), dss_file="w1.dss")
    r = prj.run("Day run")
    assert r["Start State Name"] == "w0"
    assert r["Save State Type"] == "At Specified Time"
    assert (r["Save State Name"], r["Save State Date"], r["Save State Time"]) == ("w1", "3 January 1970", "01:00")
    assert r["DSS File"] == "w1.dss"
    prj.set_states("Day run", None, None, None)
    r = prj.run("Day run")
    assert "Start State Name" not in r and "Save State Name" not in r and r["Save State Type"] == "None"
    assert prj.run("Other") == {"Basin": "B", "Precip": "M", "Control": "C"}
    assert prj.met_file("Day run").name == "M.met" and prj.basin_file("Day run").name == "B.basin"
    assert prj.state_file("w1") == tmp_path / "basinStates" / "w1.state"


def test_crlf_kept(tmp_path):
    (tmp_path / "p.hms").write_text(HMS)
    (tmp_path / "p.run").write_bytes(RUN.replace("\n", "\r\n").encode())
    (tmp_path / "C.control").write_text(CONTROL)
    Project.find(tmp_path).set_states("Day run", None, "w0", datetime(1970, 1, 2, 1))
    data = (tmp_path / "p.run").read_bytes()
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")


def test_repair_state_drops_null_pump_time(tmp_path):
    (tmp_path / "p.hms").write_text(HMS)
    (tmp_path / "basinStates").mkdir()
    s = tmp_path / "basinStates" / "w0.state"
    s.write_text("Reservoir: R\n  Route: Controlled Outflow\n    Elevation: 27.79\n    Pump ID: 1\n"
                 "      Pump State: Off\n      State Change Time: null\n    End Pump: 1\n  End Route:\nEnd:\n")
    prj = Project.find(tmp_path)
    assert prj.repair_state("w0") == 1
    assert "null" not in s.read_text() and "Pump State: Off" in s.read_text()
    assert prj.repair_state("w0") == 0


BASIN = """Basin: B
     Last Modified Time: 03:13:00
     Unit System: Metric
End:

Subbasin: S
     Area: 10.0
     Downstream: J
     Canopy: Simple
     Canopy Storage Capacity: 2
     End Canopy:
     LossRate: Soil Moisture Account
     Soil Storage Capacity: 100
     GW-1 Number Reservoirs: 1
End:

Junction: J
End:
"""


def test_basin_changes_sorts_parameters_from_the_rest():
    def diff(*edits):
        text = BASIN
        for a, b in edits:
            assert a in text
            text = text.replace(a, b)
        return basin_changes(BASIN.splitlines(), text.splitlines())

    assert diff() == ([], [])
    assert diff(("03:13:00", "04:00:00"), ("Capacity: 100", "Capacity: 100.0")) == ([], [])
    assert diff(("Capacity: 100", "Capacity: 80")) == ([("Subbasin", "S", "Soil Storage Capacity", 100.0, 80.0)], [])
    for edit in [("Area: 10.0", "Area: 11.0"), ("Downstream: J", "Downstream: K"), ("Reservoirs: 1", "Reservoirs: 2"),
                 ("Metric", "English"), ("     LossRate: Soil Moisture Account\n", ""), ("Junction: J", "Junction: K")]:
        params, other = diff(edit)
        assert not params and other, edit
