"""Where does HEC-HMS read each input from, and does a window pick up a rewritten one?

Runs HEC's Tifton sample (one subbasin to one junction) over a few days of March 1970, with a source and a
diversion added at the junction, each changed in one place at a time:

  base      as staged; the source and diversion read 0 cfs from bmi_inputs.dss
  gage_dss  the precipitation gage's record in tifton.dss doubled, between two computes of one open session
            (does HEC-HMS read the gage's DSS file at each compute, or keep a copy?)
  own_dss   the precipitation gage pointed at bmi_inputs.dss, holding a series this script wrote
  source    the source's gage in bmi_inputs.dss set to 100 cfs
  divert    the diversion's gage in bmi_inputs.dss set to 5 cfs
  two_days  one session, two windows: the source at 100 cfs, then rewritten to 200 cfs before the second
  state     the second of two windows started from the saved state with soil storage halved in the state file

    uv run python scripts/read_source.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, edit_file, from_hec_minutes, hec_minutes

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "work" / "samples" / "samples" / "tifton"
OUT = ROOT / "work" / "read_source"
RUN = "1970 simulation"
T0 = datetime(1970, 3, 1, 1, 0)
T1 = T0 + timedelta(days=4)
F = "RUN:1970 SIMULATION"

ADD_BASIN = """Source: In
     Canvas X: 245000
     Canvas Y: 3507000
     Downstream: Station I
     Flow Method: GAGE_FLOW
     Flow Gage: BMI In
     End Flow Method:
End:

Diversion: Dv
     Canvas X: 244000
     Canvas Y: 3508000
     Downstream: Station I
     Flow Diverter: Specified
     Flow Gage: BMI Dv
     End Flow Diverter:
End:

"""

ADD_GAGES = """
Gage: BMI In
     Gage: BMI In
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: bmi_inputs.dss
     Pathname: /BMI/IN/FLOW//1HOUR/INPUT/
End:

Gage: BMI Dv
     Gage: BMI Dv
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: bmi_inputs.dss
     Pathname: /BMI/DV/FLOW//1HOUR/INPUT/
End:
"""


def hours(a: datetime, b: datetime) -> list[int]:
    """Hourly HEC times from a to b inclusive, with a day either side."""
    t = a - timedelta(days=1)
    out = []
    while t <= b + timedelta(days=1):
        out.append(hec_minutes(t))
        t += timedelta(hours=1)
    return out


def stage(name: str, eng: Engine, inflow: float = 0.0, divert: float = 0.0) -> Project:
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(SAMPLE, d)
    (d / "1970_simulation.dss").unlink(missing_ok=True)
    shutil.rmtree(d / "basinStates", ignore_errors=True)
    (d / "basinStates").mkdir()
    basin = d / "Tifton.basin"
    t = basin.read_text()
    i = t.index("Basin Layer Properties:")
    basin.write_text(t[:i] + ADD_BASIN + t[i:])
    edit_file(basin, "Subbasin", "74006", {"Downstream": "Dv"})
    (d / "tifton.gage").write_text((d / "tifton.gage").read_text() + ADD_GAGES)
    prj = Project.find(d)
    prj.set_window(RUN, T0, T1)
    prj.set_states(RUN, None, None, None)
    set_flow(eng, prj, "IN", inflow)
    set_flow(eng, prj, "DV", divert)
    return prj


def set_flow(eng: Engine, prj: Project, b: str, q: float) -> None:
    ts = hours(T0, T1 + timedelta(days=4))
    eng.write(prj.folder / "bmi_inputs.dss", f"/BMI/{b}/FLOW//1HOUR/INPUT/", ts, [q] * len(ts), "CFS", "INST-VAL")


def series(eng: Engine, prj: Project, rec: list[str]) -> dict[str, dict[int, float]]:
    """Element results from the run's DSS file; precipitation from the met model's own (<met>.dss, MET:<name>)."""
    met = prj.met_file(RUN)
    paths = [f"//{r}//1Hour/{F}/" for r in rec if "PRECIP-INC" not in r]
    got = eng.read(prj.folder / prj.run(RUN)["DSS File"], paths)
    got.update(eng.read(met.with_suffix(".dss"), [f"//{r}//1Hour/MET:Tifton Hyetograph/" for r in rec
                                                 if "PRECIP-INC" in r]))
    return {p.split("/")[2] + "/" + p.split("/")[3]: dict(zip(s["times"], s["values"])) for p, s in got.items()}


def total(s: dict[int, float]) -> float:
    return sum(v for v in s.values() if v is not None)


RECS = ["74006/PRECIP-INC", "74006/FLOW", "74006/STORAGE-SOIL", "In/FLOW", "Dv/FLOW", "Dv/FLOW-DIVERSION",
        "Station I/FLOW"]


def main() -> None:
    home = os.environ.get("HECHMS_HOME", str(ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
    rep = {}
    with Engine(home) as eng:
        base = stage("base", eng)
        eng.compute(base.hms, RUN)
        print("records:", [p for p in eng.catalog(base.folder / "1970_simulation.dss") if "/Dv/" in p or "/In/" in p][:12])
        b = series(eng, base, RECS)
        rep["base"] = {k: total(v) for k, v in b.items()}

        # the precipitation gage's own DSS record, doubled between two computes of one open session
        g = stage("gage_dss", eng)
        eng.compute(g.hms, RUN)
        made = sorted(p.name for p in g.folder.glob("*.dss"))
        pc = "/ARS/000038/PRECIP-CUM/01APR1968/15MIN/OBS/"
        cum = eng.read(g.folder / "tifton.dss", ["/ARS/000038/PRECIP-CUM//15MIN/OBS/"])
        s = next(iter(cum.values()))
        eng.write(g.folder / "tifton.dss", "/ARS/000038/PRECIP-CUM//15MIN/OBS/", s["times"],
                  [None if v is None else 2 * v for v in s["values"]], s["units"], s["type"])
        eng.compute(g.hms, RUN)
        rep["gage_dss"] = {"dss files after first compute": made, "record": pc,
                           **{k: total(v) for k, v in series(eng, g, RECS).items()}}

        # the precipitation gage pointed at our own DSS file
        o = stage("own_dss", eng)
        ts = hours(T0, T1)
        vals = [0.1 if T0 + timedelta(days=1) < from_hec_minutes(t) <= T0 + timedelta(days=1, hours=6) else 0.0
                for t in ts]
        eng.write(o.folder / "bmi_inputs.dss", "/BMI/74006/PRECIP-INC//1HOUR/INPUT/", ts, vals, "IN", "PER-CUM")
        edit_file(o.folder / "tifton.gage", "Gage", "Gage 38",
                  {"Filename": "bmi_inputs.dss", "Pathname": "/BMI/74006/PRECIP-INC//1HOUR/INPUT/"})
        eng.compute(o.hms, RUN)
        rep["own_dss"] = {"written_in": sum(vals), **{k: total(v) for k, v in series(eng, o, RECS).items()}}

        for name, kw in (("source", {"inflow": 100.0}), ("divert", {"divert": 5.0})):
            p = stage(name, eng, **kw)
            eng.compute(p.hms, RUN)
            r = series(eng, p, RECS)
            rep[name] = {k: total(v) for k, v in r.items()}
            rep[name]["Station I/FLOW minus base"] = rep[name]["Station I/FLOW"] - rep["base"]["Station I/FLOW"]
            rep[name]["hours"] = len(r["Station I/FLOW"])

        # one session, two windows, the source rewritten between them
        w = stage("two_days", eng, inflow=100.0)
        mid = T0 + timedelta(days=2)
        w.set_window(RUN, T0, mid)
        w.set_states(RUN, None, "w0", mid, dss_file="w0.dss")
        eng.compute(w.hms, RUN)
        set_flow(eng, w, "IN", 200.0)
        w.set_window(RUN, mid, T1)
        w.set_states(RUN, "w0", "w1", T1, dss_file="w1.dss")
        eng.compute(w.hms, RUN)
        in0 = eng.read(w.folder / "w0.dss", [f"//In/FLOW//1Hour/{F}/"])
        in1 = eng.read(w.folder / "w1.dss", [f"//In/FLOW//1Hour/{F}/"])
        rep["two_days"] = {"window 1 source flows": sorted(set(next(iter(in0.values()))["values"])),
                           "window 2 source flows": sorted(set(next(iter(in1.values()))["values"]))}

        # a saved state edited before the next window
        st = stage("state", eng)
        st.set_window(RUN, T0, mid)
        st.set_states(RUN, None, "w0", mid, dss_file="w0.dss")
        eng.compute(st.hms, RUN)
        sf = st.state_file("w0")
        orig = sf.read_text()
        st.set_window(RUN, mid, T1)
        st.set_states(RUN, "w0", "w1", T1, dss_file="w1a.dss")
        eng.compute(st.hms, RUN)
        soil = float(re.search(r"Soil Storage: (\S+)", orig).group(1))
        sf.write_text(orig.replace(f"Soil Storage: {re.search(r'Soil Storage: (\S+)', orig).group(1)}",
                                   f"Soil Storage: {soil / 2!r}"))
        st.set_states(RUN, "w0", "w1", T1, dss_file="w1b.dss")
        eng.compute(st.hms, RUN)
        p_soil = f"//74006/STORAGE-SOIL//1Hour/{F}/"
        a = eng.read(st.folder / "w1a.dss", [p_soil])[p_soil]
        b2 = eng.read(st.folder / "w1b.dss", [p_soil])[p_soil]
        rep["state"] = {"saved soil storage (state file)": soil, "units": a["units"],
                        "first soil storage, state as saved": a["values"][:2],
                        "first soil storage, soil halved": b2["values"][:2]}
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


if __name__ == "__main__":
    main()
