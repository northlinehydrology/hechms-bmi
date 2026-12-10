"""Which spellings does HEC-HMS take in its project files? Asks HEC-HMS itself.

HEC-HMS's manual names options as its interface shows them ("Discharge Gage"), not as its files spell them
(GAGE_FLOW). This writes a candidate spelling into a copy of HEC's Tifton sample, has HEC-HMS open the basin model and
save it again through its documented Jython commands (OpenProject, OpenBasinModel, SaveBasinModelAs), and prints
what HEC-HMS wrote back, or the error it gave. Run states are checked the same way through a compute: the run file
HEC-HMS rewrites, and the state files it writes.

    uv run python scripts/probe_keywords.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, edit_file

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "work" / "samples" / "samples" / "tifton"
OUT = ROOT / "work" / "probe"
HOME = os.environ.get("HECHMS_HOME", str(ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))

SRC = "Source: In\n     Downstream: Station I\n{body}End:\n\n"
BASIN_CASES = {
    "source, no method": SRC.format(body=""),
    "source, Discharge Gage": SRC.format(body="     Flow Method: Discharge Gage\n     End Flow Method:\n"),
    "source, DISCHARGE_GAGE": SRC.format(body="     Flow Method: DISCHARGE_GAGE\n     End Flow Method:\n"),
    "source, a gage named": SRC.format(body="     Flow Method: ZERO_FLOW\n     Flow Gage: Gage 74006\n"
                                            "     End Flow Method:\n"),
    "source, CONSTANT_FLOW": SRC.format(body="     Flow Method: CONSTANT_FLOW\n     Constant Flow: 10\n"
                                             "     End Flow Method:\n"),
    "diversion, no method": "Diversion: Dv\n     Downstream: Station I\n     Divert To: Station I\nEnd:\n\n",
    "diversion, Specified Flow": "Diversion: Dv\n     Downstream: Station I\n     Flow Diverter: Specified Flow\n"
                                 "     Flow Gage: Gage 74006\n     End Flow Diverter:\nEnd:\n\n",
    "diversion, Specified": "Diversion: Dv\n     Downstream: Station I\n     Flow Diverter: Specified\n"
                            "     Flow Gage: Gage 74006\n     End Flow Diverter:\nEnd:\n\n",
}

JYTHON = """import os, sys
from hms.model.JythonHms import *
base = sys.argv[-1] if len(sys.argv) > 1 else %r
for n in sorted(os.listdir(base)):
    try:
        OpenProject("tifton", os.path.join(base, n))
        OpenBasinModel("Tifton")
        SaveBasinModelAs("Saved")
        print "@@ %%s | saved" %% n
    except:
        print "@@ %%s | %%s" %% (n, str(sys.exc_info()[1])[:160])
"""


def basin_cases() -> None:
    base = OUT / "basin"
    shutil.rmtree(base, ignore_errors=True)
    names = {}
    for i, (label, block) in enumerate(BASIN_CASES.items()):
        d = base / f"c{i:02d}"
        shutil.copytree(SAMPLE, d)
        t = (d / "Tifton.basin").read_text()
        k = t.index("Basin Layer Properties:")
        (d / "Tifton.basin").write_text(t[:k] + block + t[k:])
        names[d.name] = label
    script = OUT / "save_basins.py"
    script.write_text(JYTHON % str(base))
    eng = Engine(HOME)
    cmd = eng._command()
    cmd[-1] = str(script)
    env = dict(os.environ, **eng.layout["env"])
    out = subprocess.run(cmd, capture_output=True, text=True, env=env).stdout
    for line in out.splitlines():
        if line.startswith("@@ "):
            d, res = line[3:].split(" | ", 1)
            print(f"\n{names[d]}: {res}")
            saved = base / d / "Saved.basin"
            if saved.exists():
                text = saved.read_text().splitlines()
                start = [i for i, ln in enumerate(text) if ln.startswith(("Source:", "Diversion:"))][0]
                end = text.index("End:", start)
                for ln in text[start: end + 1]:
                    if ln.strip() and not ln.strip().startswith(("Canvas", "Label", "Last Modified")):
                        print("   ", ln)


def run_cases() -> None:
    """Save-state types and the start-state keyword, through computes."""
    from datetime import datetime

    base = OUT / "run"
    shutil.rmtree(base, ignore_errors=True)
    with Engine(HOME) as eng:
        for typ in ("Specified", "At Specified Time", "End", "At End of Run"):
            d = base / typ.replace(" ", "_")
            shutil.copytree(SAMPLE, d)
            prj = Project.find(d)
            edit_file(prj.run_file, "Run", "1970 simulation",
                      {"Save State Type": typ, "Save State Name": "s", "Save State Date": "2 January 1970",
                       "Save State Time": "01:00"})
            eng.compute(prj.hms, "1970 simulation")
            r = prj.run("1970 simulation")
            print(f"\nSave State Type: {typ} -> run file now says {r.get('Save State Type')!r}; "
                  f"state written: {prj.state_file('s').is_file()}")
        src = base / "At_Specified_Time"
        for key in ("Start State Name", "Start State", "Start States"):
            d = base / ("start_" + key.replace(" ", "_"))
            shutil.copytree(src, d)
            prj = Project.find(d)
            edit_file(prj.run_file, "Run", "1970 simulation",
                      {"Save State Type": "None", "Save State Name": None, "Save State Date": None,
                       "Save State Time": None, key: "s", "DSS File": "probe.dss"})
            prj.set_window("1970 simulation", datetime(1970, 1, 2, 1), datetime(1970, 1, 3, 1))
            eng.compute(prj.hms, "1970 simulation")
            # the basin starts the soil at 80% of 9 in; the state saved on 2 January holds less
            p = "//74006/STORAGE-SOIL//1Hour/RUN:1970 simulation/"
            first = eng.read(d / "probe.dss", [p])[p]["values"][0]
            print(f"\n{key}: s -> kept in run file: {key in prj.run('1970 simulation')}; "
                  f"first soil storage {first:.4f} in (basin's initial 7.2000)")


if __name__ == "__main__":
    basin_cases()
    run_cases()
