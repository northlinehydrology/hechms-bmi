"""Does a run stepped through the BMI give what one unbroken HEC-HMS run gives?

For each case: computes the run unbroken in a copy of the project, then steps the same project through
``HecHmsBmi`` (a day at a time by default), and after every update compares every output variable with the
unbroken run at the same time: flows and states at the update's end, depths over the update (sums of HEC-HMS's
incremental series), and volumes over the update (differences of the unbroken run's cumulative volume).

    HECHMS_HOME=work/hms/HEC-HMS-4.14.app uv run python scripts/bmi_check.py tifton [river_bend tenk castro]

Results go to work/bmi_check/<case>/report.json.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np

from hechms_bmi.bmi import _RESULTS, HecHmsBmi, last_update
from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, hec_minutes

sys.path.insert(0, str(Path(__file__).parent))
from restart_test import castro_recording, snow_et_gage, snow_hamon  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "work" / "samples" / "samples"
OUT = ROOT / "work" / "bmi_check"
HOME = ROOT / "work" / "hms" / "HEC-HMS-4.14.app"

def snow_season(prepare):
    """The snow case over Tifton's invented winter only, 1 January to 1 April 1970: accumulation and melt."""
    def prep(prj: Project, eng: Engine) -> None:
        prepare(prj, eng)
        a, _, _ = prj.window("1970 simulation")
        prj.set_window("1970 simulation", a, a.replace(month=4))
    return prep


CASES = {
    "tifton": ("tifton", "1970 simulation", timedelta(days=1), None),
    "river_bend": ("river_bend", "Minimum Facility + Pump", timedelta(days=1), None),
    "castro": ("castro", "Current", timedelta(hours=1), castro_recording),
    "tenk": ("tenk", "Jan 96 storm", timedelta(days=1), None),
    "tifton_snow": ("tifton", "1970 simulation", timedelta(days=1), snow_season(snow_hamon)),
    "tifton_snow_et_gage": ("tifton", "1970 simulation", timedelta(days=1), snow_season(snow_et_gage)),
}


def series(eng: Engine, f: Path, paths: list[str]) -> dict[str, dict[int, float]]:
    got = eng.read(f, paths) if f.exists() else {}
    return {p: dict(zip(s["times"], s["values"])) for p, s in got.items()}


def check(case: str) -> dict:
    folder, run, step, prepare = CASES[case]
    out = OUT / case
    shutil.rmtree(out, ignore_errors=True)
    src = out / "source"
    shutil.copytree(SAMPLES / folder, src)
    prj = Project.find(src)
    (src / prj.run(run)["DSS File"]).unlink(missing_ok=True)
    if prepare:
        with Engine(HOME) as eng:
            prepare(prj, eng)
    one = out / "unbroken"
    shutil.copytree(src, one)
    unbroken = Project.find(one)
    unbroken.set_states(run, None, None, None, dss_file="unbroken.dss")

    cfg = out / "bmi.toml"
    cfg.write_text(f'project = "source/{prj.hms.name}"\nrun = "{run}"\nhms = "{HOME}"\nrun_dir = "bmi"\n'
                   f"time_step = {int(step.total_seconds())}\n")
    m = HecHmsBmi()
    t = time.time()
    m.initialize(str(cfg))
    init_s = time.time() - t
    with Engine(HOME) as eng:
        t = time.time()
        eng.compute(unbroken.hms, run)
        full_s = time.time() - t
        met = unbroken.met_file(run).with_suffix(".dss")
        ref = series(eng, one / "unbroken.dss", [s.path for s in m._series if s.dss == "run"])
        ref.update(series(eng, met, [s.path for s in m._series if s.dss == "met"]))

    worst: dict[str, dict] = {}
    t0 = hec_minutes(m.start_datetime)
    # the snowpack's balance over each update, where the run has snow: the change in the water it holds (HEC-HMS's
    # SWE, its frozen water, and its liquid water) against what came in from the canopy less what left for the ground
    pack = all(n in m.get_output_var_names() for n in (
        "snowpack__liquid-equivalent_depth", "snowpack_water~liquid__depth",
        "land_vegetation_canopy_water__time_integral_of_throughfall_volume_flux",
        "land_surface_water__time_integral_of_rain-and-snowmelt_volume_flux"))
    swe0, balance = None, {"max_abs_m": 0.0, "at": None, "updates": 0}
    t = time.time()
    while m.get_current_time() < m.get_end_time():
        m.update()
        if pack:
            swe = m.get_value_ptr("snowpack__liquid-equivalent_depth") + m.get_value_ptr("snowpack_water~liquid__depth")
            if swe0 is not None:
                fall = m.get_value_ptr("land_vegetation_canopy_water__last-update_time_integral_of_throughfall_volume_flux")
                melt = m.get_value_ptr("land_surface_water__last-update_time_integral_of_rain-and-snowmelt_volume_flux")
                r = (swe - swe0) - (fall - melt)
                balance["updates"] += 1
                if np.max(np.abs(r)) > balance["max_abs_m"]:
                    balance["max_abs_m"] = float(np.max(np.abs(r)))
                    balance["at"] = str(m.start_datetime + timedelta(seconds=m.get_current_time()))
            swe0 = swe
        t1 = hec_minutes(m.start_datetime + timedelta(seconds=m.get_current_time()))
        for name, where in m._where.items():
            how = _RESULTS[where[0][1].param][2]
            got = m.get_value_ptr(name if how in ("end", "mean") else last_update(name))
            for i, s in where:
                r = ref[s.path]
                if how == "end":
                    want = r[t1] * s.factor + s.offset
                elif how == "mean":
                    vals = [v for k, v in r.items() if t0 < k <= t1 and v is not None]
                    want = sum(vals) / len(vals) * s.factor + s.offset
                elif how == "sum":
                    want = sum(v for k, v in r.items() if t0 < k <= t1 and v is not None) * s.factor
                else:
                    want = (r[t1] - r.get(t0, 0.0)) * s.factor
                d = abs(got[i] - want)
                w = worst.setdefault(f"{name} {s.element}", {"max_abs": 0.0, "at": None, "scale": 0.0, "n": 0,
                                                             "identical": 0})
                w["n"] += 1
                w["identical"] += int(got[i] == want)
                w["scale"] = max(w["scale"], abs(want))
                if d > w["max_abs"]:
                    w["max_abs"], w["at"] = float(d), str(m.start_datetime + timedelta(seconds=m.get_current_time()))
        t0 = t1
    steps_s = time.time() - t
    n = len(m.windows)
    m.finalize()
    for w in worst.values():
        w["relative"] = w["max_abs"] / w["scale"] if w["scale"] else 0.0
    rep = {"case": case, "run": run, "updates": n, "init_seconds": round(init_s, 1),
           "unbroken_seconds": round(full_s, 1), "update_seconds_mean": round(steps_s / n, 2),
           "variables": worst, "snowpack_balance": balance if pack else None}
    (out / "report.json").write_text(json.dumps(rep, indent=1))
    print(f"== {case}: {n} updates, {rep['update_seconds_mean']} s each (unbroken {rep['unbroken_seconds']} s, "
          f"initialize {rep['init_seconds']} s)")
    if pack:
        print(f"  snowpack balance over {balance['updates']} updates: worst {balance['max_abs_m']:.3g} m "
              f"(change in SWE and liquid water against throughfall less rain and snowmelt) at {balance['at']}")
    for k, w in sorted(worst.items()):
        print(f"  {k:70s} {w['identical']:5d}/{w['n']:<5d} identical  max {w['max_abs']:.3g}  rel {w['relative']:.2g}")
    return rep


if __name__ == "__main__":
    for c in sys.argv[1:] or ["tifton"]:
        check(c)
