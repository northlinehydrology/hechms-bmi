"""Groundwater layer 2 as a pass-through: does HEC-HMS take it, and where does layer 2's water go?

Copies HEC's Tifton sample (six months, soil moisture accounting with two groundwater layers and a linear reservoir
baseflow for each), sets layer 2 to percolate at HEC-HMS's largest rate with the longest routing coefficient, at
several storage capacities, and computes each. For each it prints HEC-HMS's errors and warnings, each layer's totals
(PERC-GW-1 in, PERC-GW-2 and OUTFLOW-GW-2 out), layer 2's balance, the share of what entered layer 2 that left as
aquifer recharge, and layer 2's baseflow. Then the values just past HEC-HMS's limits, which it refuses.
docs/hechms-notes.md, "Groundwater layers", has the results.

    uv run python scripts/gw_pass_through.py
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import numpy as np

from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, edit_file

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = Path(os.environ.get("HECHMS_SAMPLES", ROOT / "work" / "samples" / "samples")) / "tifton"
OUT = ROOT / "work" / "gw_pass_through"
HOME = os.environ.get("HECHMS_HOME", str(ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
RUN = "1970 simulation"

# HEC-HMS 4.14's limits for layer 2 (English units): percolation 500 mm/hr, storage 1500 mm, routing 10000 hr
PASS = {"Initial Gw2 Storage Percent": "0", "GW-2 Initial Baseflow": "0",
        "Groundwater 2 Maximum Percolation": "19.68", "Groundwater 2 Routing Coefficient": "10000"}
CASES = {"as HEC sets it (no deep percolation)": {}}
CASES.update({f"pass-through, storage {c} in": {**PASS, "Groundwater 2 Storage Capacity": c}
              for c in ("24", "5", "1", "0.1", "0.01")})
REFUSED = {"percolation 19.69 in/hr": {**PASS, "Groundwater 2 Maximum Percolation": "19.69"},
           "routing 10001 hr": {**PASS, "Groundwater 2 Routing Coefficient": "10001"},
           "storage 59.06 in": {**PASS, "Groundwater 2 Storage Capacity": "59.06"},
           "storage 0": {**PASS, "Groundwater 2 Storage Capacity": "0"}}
PARAMS = ("PERC-SOIL", "PERC-GW-1", "OUTFLOW-GW-1", "STORAGE-GW-2", "PERC-GW-2", "OUTFLOW-GW-2", "AQUIFER RECHARGE",
          "FLOW-BASE-2")


def run(eng: Engine, name: str, edits: dict[str, str]) -> dict | None:
    w = OUT / re.sub(r"\W+", "_", name).strip("_")
    shutil.rmtree(w, ignore_errors=True)
    shutil.copytree(SAMPLE, w)
    prj = Project.find(w)
    if edits:
        edit_file(w / "Tifton.basin", "Subbasin", "74006", edits)
    dss = w / prj.run(RUN)["DSS File"]
    dss.unlink(missing_ok=True)
    eng.compute(prj.hms, RUN)
    print(f"\n{name}")
    for f in sorted([*w.glob("*.out"), *w.glob("*.log")]):
        for line in f.read_text(errors="replace").splitlines():
            if re.search(r"(ERROR|WARNING) \d+", line) and "Aborted run" not in line:
                print("  " + re.sub(r"^[0-9:. ]*", "", line))
    if not dss.exists() or not any("/74006/PERC-SOIL/" in p for p in eng.catalog(dss)):
        print("  refused: no results")
        return None
    paths = {p: f"//74006/{p}//1Hour/RUN:{RUN.upper()}/" for p in PARAMS}
    got = eng.read(dss, list(paths.values()), arrays=True)
    v = {p: got[paths[p]]["values"] for p in PARAMS}
    tot = {p: float(np.nansum(v[p])) for p in PARAMS if p not in ("STORAGE-GW-2", "FLOW-BASE-2")}
    s2 = v["STORAGE-GW-2"]  # instantaneous, from the start; period series start one step after it
    resid = (s2[-1] - s2[0]) - (tot["PERC-GW-1"] - tot["PERC-GW-2"] - tot["OUTFLOW-GW-2"])
    share = tot["PERC-GW-2"] / tot["PERC-GW-1"] if tot["PERC-GW-1"] else float("nan")
    print(f"  in: PERC-SOIL {tot['PERC-SOIL']:.4f}  PERC-GW-1 {tot['PERC-GW-1']:.4f}  OUTFLOW-GW-1 "
          f"{tot['OUTFLOW-GW-1']:.4f}  PERC-GW-2 {tot['PERC-GW-2']:.4f}  OUTFLOW-GW-2 {tot['OUTFLOW-GW-2']:.3e}")
    print(f"  layer 2: storage max {np.nanmax(s2):.4g} in, balance residual {resid:.1e} in; "
          f"PERC-GW-2 is AQUIFER RECHARGE: {bool(np.array_equal(v['PERC-GW-2'], v['AQUIFER RECHARGE']))}")
    print(f"  share of layer 2's inflow leaving as aquifer recharge {share:.6f}; "
          f"FLOW-BASE-2 max {np.nanmax(v['FLOW-BASE-2']):.3g} cfs")
    return tot


def main() -> None:
    eng = Engine(HOME)
    try:
        for name, edits in CASES.items():
            run(eng, name, edits)
        print("\nJust past HEC-HMS's limits:")
        for name, edits in REFUSED.items():
            run(eng, name, edits)
    finally:
        eng.close()


if __name__ == "__main__":
    main()
