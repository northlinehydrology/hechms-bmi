"""CSDMS's BMI conformance tests (bmi-tester) on HecHmsBmi, run on one of HEC's sample projects.

    uv run python tools/bmi_conformance.py [castro | tenk | river_bend | tifton] [run]

Runs every stage of bmi-tester (bootstrap, then 1 to 3: info, time, variables, values and grids), nothing left
out, with its unit checks (gimli.units, UDUNITS), from CSDMS's main branch at the commit pinned in pyproject.toml:
the latest release, 0.5.10, predates BMI 2.0's `points` grid type, which every HEC-HMS element grid here is. The
sample is copied from HEC's samples.zip as unpacked ($HECHMS_SAMPLES, default work/samples/samples) into a new
folder; each initialize runs its own copy of it (run_dir). Needs HEC-HMS ($HECHMS_HOME: the HEC-HMS-4.x.app bundle
on macOS or the Linux folder holding hms.jar; default work/hms/HEC-HMS-4.14.app). The run is the sample's first
unless named. BMI_CONFORMANCE_ARGS adds arguments to pytest's.

bmi-tester checks each variable name against CSDMS Standard Names (standard_names 0.2.9), and warns on a name that
isn't one. That check's regular expression backtracks exponentially on a name it doesn't match (2 s at 30
characters, 109 s at 36). It is swapped, for the run, for one that accepts exactly the same names in linear time
(`linear_standard_names`).
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("HECHMS_HOME", ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
SAMPLES = Path(os.environ.get("HECHMS_SAMPLES", ROOT / "work" / "samples" / "samples"))


def linear_standard_names() -> None:
    """standard_names' name pattern, written so a name it doesn't match fails in linear time.

    standard_names 0.2.9 writes each half of `<object>__<quantity>` as `[a-z]+(?:[-~_]?[a-zA-Z0-9]+)*`: with the
    separator optional, a run of letters splits between the groups in exponentially many ways, all tried before a
    name fails. `[a-z][a-zA-Z0-9]*(?:[-~_][a-zA-Z0-9]+)*` is the same set of strings (a lowercase letter, then
    letters and digits, any separator followed by at least one of them) with one way to match each. Checked equal on
    every string of up to seven characters over a-, Z, 1, _, -, ~ and : (960,799 strings).
    """
    import standard_names.regex
    import standard_names.standardname

    part = r"[a-z][a-zA-Z0-9]*(?:[-~_][a-zA-Z0-9]+)*"
    pattern = re.compile(rf"^{part}__{part}$")
    standard_names.regex.STANDARD_NAME_REGEX = pattern
    standard_names.standardname.STANDARD_NAME_REGEX = pattern


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    name = argv[0] if argv else "castro"
    from bmi_tester import __version__
    from bmi_tester.api import check_bmi

    from hechms_bmi.project import Project

    if not HOME.exists():
        raise SystemExit(f"no HEC-HMS at {HOME} (set HECHMS_HOME)")
    if not (SAMPLES / name).is_dir():
        raise SystemExit(f"HEC-HMS sample {name} not in {SAMPLES} (set HECHMS_SAMPLES)")
    linear_standard_names()
    args = ["-q", "-p", "no:cacheprovider", *os.environ.get("BMI_CONFORMANCE_ARGS", "").split()]
    with tempfile.TemporaryDirectory(prefix="hechms-bmi-conformance-", ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "source"
        shutil.copytree(SAMPLES / name, src)
        prj = Project.find(src)
        runs = [ln.split(":", 1)[1].strip() for ln in prj.run_file.read_text().splitlines() if ln.startswith("Run:")]
        run = argv[1] if len(argv) > 1 else runs[0]
        # bmi-tester copies the manifest (here the config alone) into a folder of its own for the tests that stage
        # inputs; run_dir is relative to the config, so each initialize runs its own copy of the project
        (Path(tmp) / "hechms.toml").write_text(
            f"project = '{prj.hms.as_posix()}'\nrun = '{run}'\nhms = '{HOME.as_posix()}'\nrun_dir = 'bmi'\n")
        print(f"bmi-tester {__version__}, every stage, {name} ({run})", flush=True)
        prev = os.getcwd()
        os.chdir(tmp)
        try:
            return int(check_bmi("hechms_bmi:HecHmsBmi", input_file="hechms.toml", extra_args=args))
        finally:
            os.chdir(prev)


if __name__ == "__main__":
    sys.exit(main())
