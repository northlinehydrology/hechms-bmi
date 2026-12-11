"""Can HEC-HMS be stepped one window at a time through its own saved states?

For each case: runs the sample's simulation unbroken, then as a chain of windows (a day by default), each window
starting from the state HEC-HMS saved at the end of the one before. Compares every time series HEC-HMS wrote, at
every element, and the final saved states.

    HECHMS_HOME=work/hms/HEC-HMS-4.14.app uv run python scripts/restart_test.py tifton [castro ...]

Projects come from HEC's samples.zip, unpacked in work/samples (git-ignored); results go to work/restart/<case>.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path

from hechms_bmi.engine import Engine
from hechms_bmi.project import Project, find_block, from_hec_minutes, hec_minutes

sys.path.insert(0, str(Path(__file__).parent))
from snow_sample import make_snowy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "work" / "samples" / "samples"
OUT = ROOT / "work" / "restart"



def castro_recording(prj: Project, eng: Engine | None = None) -> None:
    """Castro with its recording gage alone: HEC's met spreads its two total-storm gages' depths over whatever
    period is computed, so a window would get the whole storm (docs/hechms-notes.md). Ends at 09:55, where the
    recording gage's data end."""
    met = prj.met_file("Current")
    text = met.read_text()
    for sub in ("Subbasin-1", "Subbasin-2", "Subbasin-3", "Subbasin-4"):
        lines = text.splitlines()
        b = find_block(lines, "Subbasin", sub)
        body = ["     Gage: Fire Dept.", "     Volume Weight: 1", "     Temporal Distribution Weight: 1"]
        lines[b.start + 1: b.end] = [ln for ln in lines[b.start + 1: b.end] if ln.startswith("     Last")] + body
        text = "\n".join(lines) + "\n"
    met.write_text(text)
    a, _, _ = prj.window("Current")
    prj.set_window("Current", a, a.replace(hour=9, minute=55))


def snow_hamon(prj: Project, eng: Engine) -> None:
    """Tifton with temperature-index snow in two elevation bands, a temperature gage, and Hamon ET from it."""
    make_snowy(prj, eng, et="hamon")


def snow_et_gage(prj: Project, eng: Engine) -> None:
    """Tifton with the same snow and temperature gage, and ET from an ET gage (Specified ET)."""
    make_snowy(prj, eng, et="gage")


# case: sample folder, run, window length, preparation of the copied project (given it and the session)
CASES = {
    "tifton": ("tifton", "1970 simulation", timedelta(days=1), None),
    "river_bend": ("river_bend", "Minimum Facility + Pump", timedelta(days=1), None),
    "castro": ("castro", "Current", timedelta(hours=1), castro_recording),
    "tenk": ("tenk", "Jan 96 storm", timedelta(days=1), None),
    "tifton_snow": ("tifton", "1970 simulation", timedelta(days=1), snow_hamon),
    "tifton_snow_et_gage": ("tifton", "1970 simulation", timedelta(days=1), snow_et_gage),
}


def condensed(paths: list[str]) -> list[str]:
    """One path per record with the D part (block date) blank, so a read returns the whole series."""
    out = []
    for p in paths:
        parts = p.split("/")
        if len(parts) < 7:
            continue
        parts[4] = ""
        c = "/".join(parts)
        if c not in out:
            out.append(c)
    return sorted(out)


def stage(case: str, variant: str, eng: Engine) -> Project:
    folder, run, _, prepare = CASES[case]
    d = OUT / case / variant
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(SAMPLES / folder, d)
    prj = Project.find(d)
    (d / prj.run(run)["DSS File"]).unlink(missing_ok=True)  # the sample's own results
    shutil.rmtree(d / "basinStates", ignore_errors=True)
    (d / "basinStates").mkdir()
    if prepare is not None:
        prepare(prj, eng)
    return prj


def run_case(eng: Engine, case: str) -> dict:
    _, run, step, _ = CASES[case]
    # unbroken, saving its state at the end
    full = stage(case, "full", eng)
    t_start, t_end, dt = full.window(run)
    full.set_states(run, None, "full_end", t_end, dss_file="full.dss")
    t0 = time.time()
    eng.compute(full.hms, run)
    full_seconds = time.time() - t0
    paths = condensed(eng.catalog(full.folder / "full.dss"))
    ref = eng.read(full.folder / "full.dss", paths)

    # windows
    win = stage(case, "windows", eng)
    edges = [t_start]
    while edges[-1] < t_end:
        edges.append(min(edges[-1] + step, t_end))
    prev, seconds, warnings, repaired = None, [], [], 0
    for k, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        win.set_window(run, a, b)
        if prev is not None:
            repaired += win.repair_state(prev)
        win.set_states(run, prev, f"w{k:04d}", b, dss_file=f"w{k:04d}.dss")
        t0 = time.time()
        eng.compute(win.hms, run)
        seconds.append(time.time() - t0)
        if not win.state_file(f"w{k:04d}").is_file():
            raise RuntimeError(f"window {k} ({a} to {b}) saved no state")
        log = win.folder / win.run(run)["Log File"]
        warnings += [f"w{k:04d}: {ln.strip()}" for ln in log.read_text(errors="replace").splitlines()
                     if ln.startswith(("WARNING", "ERROR"))]
        prev = f"w{k:04d}"

    # stitch: window k gives (a, b]; the first window also gives its start
    # HEC-HMS's cumulative series (C part with CUM) start again from 0 in each window: carry each window's end on
    stitched: dict[str, dict[int, float | None]] = {p: {} for p in ref}
    for k, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        got = eng.read(win.folder / f"w{k:04d}.dss", list(ref))
        lo, hi = hec_minutes(a), hec_minutes(b)
        for p, s in got.items():
            cum = "CUM" in p.split("/")[3]
            offset = (stitched[p].get(lo) or 0.0) if cum and k else 0.0
            first = dict(zip(s["times"], s["values"])).get(lo) if cum and k else None
            if first:
                offset -= first  # a window whose cumulative series doesn't start at 0
            for t, v in zip(s["times"], s["values"]):
                if (lo < t <= hi) or (k == 0 and t == lo):
                    stitched[p][t] = v if v is None else v + offset

    # compare
    rows = []
    for p, s in ref.items():
        rt = dict(zip(s["times"], s["values"]))
        common = sorted(set(rt) & set(stitched[p]))
        if not common:
            rows.append({"path": p, "n": 0, "missing": len(rt)})
            continue
        diffs, same, worst_t = [], 0, None
        scale = max((abs(v) for v in rt.values() if v is not None), default=0.0)
        for t in common:
            x, y = rt[t], stitched[p][t]
            if x is None or y is None:
                d = 0.0 if x is y else math.inf
            else:
                d = abs(x - y)
            same += d == 0
            if not diffs or d > max(diffs):
                worst_t = t
            diffs.append(d)
        total_ref = sum(v for t in common if (v := rt[t]) is not None)
        total_win = sum(v for t in common if (v := stitched[p][t]) is not None)
        rows.append({"path": p, "units": s["units"], "type": s["type"], "n": len(common),
                     "missing": len(rt) - len(common), "identical": same, "max_abs": max(diffs),
                     "worst_at": str(from_hec_minutes(worst_t)) if worst_t is not None else None,
                     "scale": scale, "max_rel_of_scale": (max(diffs) / scale) if scale else 0.0,
                     "sum_ref": total_ref, "sum_windows": total_win,
                     "sum_rel": abs(total_win - total_ref) / abs(total_ref) if total_ref else 0.0})

    # the met model's own DSS file (precipitation, reference ET, air temperature for subbasins on gage methods):
    # every window writes its times into the same file, so its final contents are compared with the unbroken run's
    met_rows = []
    met_name = full.met_file(run).with_suffix(".dss").name
    if (full.folder / met_name).exists() and (win.folder / met_name).exists():
        mp = [p for p in condensed(eng.catalog(full.folder / met_name)) if "CUM" not in p.split("/")[3]]
        ma, mb = eng.read(full.folder / met_name, mp), eng.read(win.folder / met_name, mp)
        for p in mp:
            if p not in ma:
                continue
            ra = dict(zip(ma[p]["times"], ma[p]["values"]))
            rb = dict(zip(mb.get(p, {"times": [], "values": []})["times"], mb.get(p, {"values": []})["values"]))
            common = [t for t in ra if t in rb and ra[t] is not None and rb[t] is not None]
            diffs = [abs(ra[t] - rb[t]) for t in common]
            met_rows.append({"path": p, "units": ma[p]["units"], "n": len(common), "missing": len(ra) - len(common),
                             "identical": sum(d == 0 for d in diffs), "max_abs": max(diffs, default=0.0)})

    # window by window: the worst difference in any flow, and in any storage, within each window
    per_window = []
    for k, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        lo, hi = hec_minutes(a), hec_minutes(b)
        worst = {"FLOW": (0.0, None), "STORAGE": (0.0, None)}
        for p, s in ref.items():
            c = p.split("/")[3]
            kind = "FLOW" if c.startswith("FLOW") and "CUMULATIVE" not in c and "OBSERVED" not in c else (
                "STORAGE" if c.startswith("STORAGE") else None)
            if kind is None:
                continue
            for t, x in zip(s["times"], s["values"]):
                if not (lo < t <= hi) or t not in stitched[p]:
                    continue
                y = stitched[p][t]
                d = math.inf if (x is None) != (y is None) else (0.0 if x is None else abs(x - y))
                if d > worst[kind][0]:
                    worst[kind] = (d, p.split("/")[2])
        per_window.append({"window": k, "start": str(a), "flow_max_abs": worst["FLOW"][0],
                           "flow_where": worst["FLOW"][1], "storage_max_abs": worst["STORAGE"][0],
                           "storage_where": worst["STORAGE"][1], "seconds": seconds[k]})

    # final states, number by number
    num = re.compile(r"-?\d+\.\d+(?:[eE][-+]?\d+)?")
    a_state = full.state_file("full_end").read_text().splitlines()
    b_state = win.state_file(prev).read_text().splitlines()
    state_rows = []
    for la, lb in zip(a_state, b_state):
        if la.strip().startswith(("Run ID", "Snapshot", "Execution Time")):
            continue
        xa, xb = [float(v) for v in num.findall(la)], [float(v) for v in num.findall(lb)]
        if xa != xb:
            state_rows.append({"line": la.strip(), "windows": lb.strip(),
                               "max_abs": max((abs(p - q) for p, q in zip(xa, xb)), default=None)})

    rep = {"case": case, "run": run, "start": str(t_start), "end": str(t_end), "step_minutes": dt,
           "window": str(step), "windows": len(edges) - 1, "full_seconds": full_seconds,
           "window_seconds_mean": sum(seconds) / len(seconds), "window_seconds_total": sum(seconds),
           "warnings": warnings[:20], "n_warnings": len(warnings), "series": rows, "met_series": met_rows,
           "per_window": per_window,
           "state_lines_differing": state_rows, "state_lines": len(a_state),
           "state_lines_repaired": repaired}
    (OUT / case / "report.json").write_text(json.dumps(rep, indent=1))
    return rep


def show(rep: dict) -> None:
    print(f"\n== {rep['case']}: {rep['windows']} windows of {rep['window']} ({rep['start']} to {rep['end']}, "
          f"{rep['step_minutes']}-min step); unbroken {rep['full_seconds']:.1f} s, windows "
          f"{rep['window_seconds_total']:.1f} s ({rep['window_seconds_mean']:.2f} s each); "
          f"{rep['n_warnings']} warnings; {rep['state_lines_repaired']} state lines repaired")
    for w in rep["warnings"][:4]:
        print("   ", w)
    print(f"{'record':58s} {'n':>5s} {'same':>5s} {'max |d|':>11s} {'of max':>9s} {'sum rel':>9s}  units")
    for r in rep["series"]:
        if not r["n"]:
            print(f"{r['path'][:58]:58s} missing in windows")
            continue
        print(f"{r['path'][:58]:58s} {r['n']:5d} {r['identical']:5d} {r['max_abs']:11.4g} "
              f"{r['max_rel_of_scale']:9.2e} {r['sum_rel']:9.2e}  {r['units']}")
    for r in rep.get("met_series", []):
        print(f"{('met ' + r['path'])[:58]:58s} {r['n']:5d} {r['identical']:5d} {r['max_abs']:11.4g} "
              f"{'':9s} {'':9s}  {r['units']} ({r['missing']} missing)")
    pw = rep["per_window"]
    show_k = pw if len(pw) <= 12 else pw[:6] + pw[-3:]
    print(f"{'window':>6s} {'start':19s} {'max |dQ|':>10s} {'at':14s} {'max |dS|':>10s} {'at':14s}")
    for w in show_k:
        print(f"{w['window']:6d} {w['start']:19s} {w['flow_max_abs']:10.4g} {str(w['flow_where'])[:14]:14s} "
              f"{w['storage_max_abs']:10.4g} {str(w['storage_where'])[:14]:14s}")
    print(f"final state: {len(rep['state_lines_differing'])} of {rep['state_lines']} lines differ")
    for s in rep["state_lines_differing"][:10]:
        print("   ", s["line"], "|", s["windows"])


def main() -> None:
    home = os.environ.get("HECHMS_HOME", str(ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
    cases = sys.argv[1:] or list(CASES)
    with Engine(home) as eng:
        for case in cases:
            show(run_case(eng, case))


if __name__ == "__main__":
    main()
