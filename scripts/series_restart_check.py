"""Series over each update, and runs saved and continued in another process, against unbroken runs.

For each case:

1. **Series.** One unbroken HEC-HMS run of the case; the same run stepped through ``HecHmsBmi``. Each update's
   ``series(element, "FLOW")``, joined over the updates, against the unbroken run's ``FLOW`` at every point, for
   every element; each update's first point against the update before's last. Each update's ``volume`` (HEC-HMS's
   own) against the trapezoid of its points (decision 1.2 of the HEC-RAS slot design: measured, not adjusted).
2. **Save and continue.** The stepped run again, with inputs set on some updates and held on others (rain, air
   temperature, ET, and the flow gages sources and diversions read, where the run has them; NaN some days, giving a
   gage its own series back) and a soil water state set just before the save, so the save carries held inputs and a
   state not yet written. Saved after update k; a new Python process initializes the model afresh, ``load_state``s
   and runs the rest. Every output variable after every update, and every series of every update, against the run
   that never stopped: bit for bit (tolerance 0).

    uv run python scripts/series_restart_check.py tifton river_bend tenk castro tifton_snow saline

``saline`` is the Saline-Raisin study's Upper Saline model (``$SALINE_HMS``, default
/Users/andrew/repos/saline-raisin-study/data/hms/project), over ``$SALINE_DAYS`` days (default 60) from its control's
start. Results go to work/series_restart/<case>/report.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np

from hechms_bmi.bmi import GAGE_INPUTS, INPUT_DEMAND, INPUT_FLOW, INPUT_PET, INPUT_RAIN, INPUT_TEMP, HecHmsBmi
from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, hec_minutes

sys.path.insert(0, str(Path(__file__).parent))
from bmi_check import CASES as BMI_CASES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = Path(os.environ.get("HECHMS_SAMPLES", ROOT / "work" / "samples" / "samples"))
HOME = Path(os.environ.get("HECHMS_HOME", ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
OUT = ROOT / "work" / "series_restart"
SALINE = Path(os.environ.get("SALINE_HMS", "/Users/andrew/repos/saline-raisin-study/data/hms/project"))
SALINE_RUN = "Upper Saline 2013-2026"
SOIL = "soil_water__depth"
DAYS = {"tifton_snow": 70, "tifton_snow_et_gage": 70}  # through the melt; others $CHECK_DAYS (default 30) at most


def stage(case: str, out: Path) -> tuple[Project, str, timedelta]:
    """The case's project in out/source, with its run's results file removed."""
    src = out / "source"
    if case == "saline":
        shutil.copytree(SALINE, src, ignore=shutil.ignore_patterns("results.dss", "results", "*.out", "*.log",
                                                                   "basinStates"))
        prj = Project.find(src)
        a, _, _ = prj.window(SALINE_RUN)
        prj.set_window(SALINE_RUN, a, a + timedelta(days=int(os.environ.get("SALINE_DAYS", "60"))))
        return prj, SALINE_RUN, timedelta(days=1)
    folder, run, step, prepare = BMI_CASES[case]
    shutil.copytree(SAMPLES / folder, src)
    prj = Project.find(src)
    (src / prj.run(run)["DSS File"]).unlink(missing_ok=True)
    if prepare:
        with Engine(HOME) as eng:
            prepare(prj, eng)
    a, b, _ = prj.window(run)
    days = DAYS.get(case, int(os.environ.get("CHECK_DAYS", "30")))
    if b - a > timedelta(days=days):
        prj.set_window(run, a, a + timedelta(days=days))
    return prj, run, step


def config(out: Path, prj: Project, run: str, step: timedelta, name: str) -> Path:
    cfg = out / f"{name}.toml"
    cfg.write_text(f'project = "{prj.hms.as_posix()}"\nrun = "{run}"\nhms = "{HOME.as_posix()}"\n'
                   f'run_dir = "{name}"\ntime_step = {int(step.total_seconds())}\nheap = "2g"\n')
    return cfg


# what is set before update k (counted from 0): inputs on every third update, NaN (the gage's own series) on
# every seventh; held otherwise
_SETS = {INPUT_RAIN: lambda k: (k % 4) * 0.004 / 86400, INPUT_TEMP: lambda k: -5.0 + 2.5 * (k % 6),
         INPUT_PET: lambda k: (1 + k % 3) * 0.001 / 86400, INPUT_FLOW: lambda k: 0.05 * (1 + k % 2),
         INPUT_DEMAND: lambda k: 0.05 * (1 + k % 2)}


def drive(m: HecHmsBmi, k: int, save_at: int) -> None:
    """Set what update k gets: the gage inputs on their days, and the soil water before the update after the save
    (so the save carries a state set but not yet written)."""
    for var in (v for v, _, _ in GAGE_INPUTS.values()):
        if var not in m.get_input_var_names():
            continue
        n = m.get_grid_size(m.get_var_grid(var))
        if k % 7 == 6:
            m.set_value(var, np.full(n, np.nan))
        elif k % 3 == 0:
            m.set_value(var, np.full(n, _SETS[var](k)))
    if k == save_at + 1 and SOIL in m.get_input_var_names():  # set after the save's update, written at the next
        m.set_value(SOIL, m.get_value_ptr(SOIL) * 0.9)


def record(m: HecHmsBmi) -> dict[str, np.ndarray]:
    """Every output variable, and every series of the last update (with FLOW's volume), as arrays."""
    out = {f"var.{n}": m.get_value(n, np.empty(m.get_grid_size(m.get_var_grid(n)))).copy()
           for n in m.get_output_var_names()}
    for (e, prm) in sorted(m._last_points):
        s = m.series(e, prm)
        out[f"series.{e}.{prm}.times"] = s.times
        out[f"series.{e}.{prm}.values"] = s.values
        if s.volume is not None:
            out[f"series.{e}.{prm}.volume"] = np.array([s.volume])
    return out


def steps(m: HecHmsBmi, first: int, save_at: int, driven: bool = False) -> list[dict[str, np.ndarray]]:
    """Updates to the end from update ``first``; ``driven``: what update ``first`` gets was set already."""
    rows, k = [], first
    while m.get_current_time() < m.get_end_time():
        if not (driven and k == first):
            drive(m, k, save_at)
        m.update()
        rows.append(record(m))
        k += 1
    return rows


def resume(cfg: str, state: str, first: int, save_at: int, dest: str) -> None:
    """The second half, in its own process: initialize, load the saved state, run to the end. What the first update
    after the save gets was set before the save, and comes with it."""
    m = HecHmsBmi()
    m.initialize(cfg)
    m.load_state(state)
    rows = steps(m, first, save_at, driven=True)
    m.finalize()
    np.savez(dest, **{f"{i}|{k}": v for i, r in enumerate(rows) for k, v in r.items()})


def check(case: str) -> dict:
    out = OUT / case
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    prj, run, step = stage(case, out)
    rep: dict = {"case": case, "run": run}

    # 1. series against one unbroken HEC-HMS run
    one = out / "unbroken"
    shutil.copytree(prj.folder, one)
    unbroken = Project.find(one)
    unbroken.set_states(run, None, None, None, dss_file="unbroken.dss")
    m = HecHmsBmi()
    m.initialize(str(config(out, prj, run, step, "series")))
    flows = [s for s in m._series if s.param == "FLOW" and s.dss == "run"]
    with Engine(HOME, heap="2g") as eng:
        t = time.time()
        eng.compute(unbroken.hms, run)
        rep["unbroken_seconds"] = round(time.time() - t, 1)
        ref = eng.read(one / "unbroken.dss", [s.path for s in flows])
    origin = hec_minutes(m.start_datetime)
    joined = {s.element: ([], []) for s in flows}
    first_last = {"updates": 0, "identical": 0}
    shape = {"max_abs_m3": 0.0, "max_rel": 0.0, "at": None, "n": 0}
    last_end: dict[str, float] = {}
    while m.get_current_time() < m.get_end_time():
        m.update()
        for s in flows:
            w = m.series(s.element, "FLOW")
            tt, vv = joined[s.element]
            if s.element in last_end:
                first_last["updates"] += 1
                first_last["identical"] += int(w.values[0] == last_end[s.element])
                tt.extend(w.times[1:])
                vv.extend(w.values[1:])
            else:
                tt.extend(w.times)
                vv.extend(w.values)
            last_end[s.element] = w.values[-1]
            if w.volume is not None:
                trap = float(np.sum((w.values[1:] + w.values[:-1]) / 2 * np.diff(w.times)))
                d = abs(w.volume - trap)
                shape["n"] += 1
                if d > shape["max_abs_m3"]:
                    shape.update(max_abs_m3=d, at=f"{s.element} {m.windows[-1]['end']}", volume_m3=w.volume,
                                 trapezoid_m3=trap)
                if w.volume:
                    shape["max_rel"] = max(shape["max_rel"], d / abs(w.volume))
    rep["updates"] = len(m.windows)
    m.finalize()
    worst = {"points": 0, "identical": 0, "max_abs_m3s": 0.0}
    for s in flows:
        r = ref[s.path]
        want = {(t - origin) * 60.0: v for t, v in zip(r["times"], r["values"])}
        tt, vv = joined[s.element]
        for t_, v in zip(tt, vv):
            w_ = want[t_] * s.factor
            worst["points"] += 1
            worst["identical"] += int(v == w_)
            worst["max_abs_m3s"] = max(worst["max_abs_m3s"], abs(v - w_))
    rep["series_vs_unbroken"] = worst
    rep["series_first_vs_last"] = first_last
    rep["volume_vs_trapezoid"] = shape

    # 2. saved and continued in another process
    n = rep["updates"]
    save_at = n // 2 - 1  # saved after update save_at (counted from 0)
    m = HecHmsBmi()
    m.initialize(str(config(out, prj, run, step, "straight")))
    straight = steps(m, 0, save_at)
    m.finalize()
    m = HecHmsBmi()
    m.initialize(str(config(out, prj, run, step, "before")))
    before = []
    for k in range(save_at + 1):
        drive(m, k, save_at)
        m.update()
        before.append(record(m))
    drive(m, save_at + 1, save_at)  # what the next update gets, set before the save
    state = m.save_state(out / "saved")
    m.finalize()
    shutil.rmtree(out / "before")  # nothing of the first process's run folder is left to the second
    dest = out / "after.npz"
    t = time.time()
    subprocess.run([sys.executable, __file__, "--resume", str(config(out, prj, run, step, "after")), str(state),
                    str(save_at + 1), str(save_at), str(dest)], check=True)
    rep["resume_seconds"] = round(time.time() - t, 1)
    with np.load(dest) as z:
        after: list[dict] = [{} for _ in range(n - save_at - 1)]
        for key in z.files:
            i, name = key.split("|", 1)
            after[int(i)][name] = z[key]
    got = before + after
    diffs, compared = [], 0
    for k, (a, b) in enumerate(zip(straight, got)):
        if a.keys() != b.keys():
            diffs.append(f"update {k}: different names {sorted(set(a) ^ set(b))[:5]}")
            continue
        for name in a:
            compared += a[name].size
            if a[name].shape != b[name].shape or not np.array_equal(a[name], b[name], equal_nan=True):
                d = np.nanmax(np.abs(a[name] - b[name])) if a[name].shape == b[name].shape else "shape"
                diffs.append(f"update {k} {name}: {d}")
    rep["restart"] = {"saved_after_update": save_at + 1, "of": n, "values_compared": compared,
                      "updates_compared": len(got), "differences": diffs[:50], "bit_identical": not diffs
                      and len(got) == len(straight)}
    (out / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str), flush=True)
    return rep


if __name__ == "__main__":
    if sys.argv[1:2] == ["--resume"]:
        cfg, state, first, save_at, dest = sys.argv[2:7]
        resume(cfg, state, int(first), int(save_at), dest)
    else:
        for c in sys.argv[1:] or ["tifton"]:
            check(c)
