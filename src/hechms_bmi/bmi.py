"""HEC-HMS as a BMI 2.0 model, in SI units, stepped through HEC-HMS's own saved states.

HEC-HMS has no library to step: it computes a simulation run from its start to its end. So each
``update_until(t)`` is one compute of HEC's unchanged program over the window [now, t], started from the state
HEC-HMS saved at the end of the window before and saving one at t (docs/restart-tests.md: windowed runs match an
unbroken one).

The wrapper exposes the project as it is built. Its inputs are the time series the run already reads: the
precipitation, air temperature and evapotranspiration gages its met model uses, and the flow gages its sources and
specified diversions use. It adds no elements and
changes no methods. In its working copy it changes only what stepping needs: the run's window, its saved states,
the DSS file results go to, and, once an input is set, where that gage's series is read from.

Beside the BMI, ``series`` gives a series over the last update as HEC-HMS computed it (its own points, in SI), and
``save_state``/``load_state`` save a run and continue it in another process exactly as the run would have gone on.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from bmipy import Bmi

from .engine import DEFAULT_IMAGE, Engine
from .project import (Project, basin_changes, blocks, dss_interval, dss_time, edit_file, find_block, get_prop,
                      hec_minutes)

INPUT_RAIN = "atmosphere_water__precipitation_leq-volume_flux"
INPUT_FLOW = "boundary_water__volume_flow_rate"                       # a source's flow gage: the flow it adds
INPUT_DEMAND = "channel_water__diversion_demand_volume_flow_rate"     # a specified diversion's: the flow it asks for
INPUT_TEMP = "atmosphere_bottom_air__temperature"
INPUT_PET = "land_surface_water__potential_evapotranspiration_volume_flux"
# gage kind -> (input variable, its units, the gage type HEC-HMS gives it in the gage file). "flow" is a flow gage
# that sources (gage flow) read, "diversion" one that specified diversions read
GAGE_INPUTS = {"precipitation": (INPUT_RAIN, "m s-1", "precipitation"), "flow": (INPUT_FLOW, "m3 s-1", "flow"),
               "temperature": (INPUT_TEMP, "degC", "temperature"),
               "evapotranspiration": (INPUT_PET, "m s-1", "evapotranspiration"),
               "diversion": (INPUT_DEMAND, "m3 s-1", "flow")}
FLOW_KINDS = ("flow", "diversion")
ELEMENTS = ("Subbasin", "Reach", "Junction", "Reservoir", "Source", "Sink", "Diversion")
MARKER = ".hechms-bmi"
RUN_DSS = "bmi_window.dss"
INPUT_DSS = "bmi_inputs.dss"
STATE_MANIFEST = "manifest.json"  # save_state's files
STATE_BASIN = "model.basin"
STATE_VALUES = "values.npz"
STATE_FORMAT = 1

# HEC-HMS result parameter -> (variable, grid, how): "end" the value at the window's end, "sum" the window's total
# (a running total and its last-update total), "volume" HEC-HMS's cumulative volume, which restarts at 0 each window,
# "mean" the mean of the window's period averages
_RESULTS = {
    "FLOW": ("element_water~outgoing__volume_flow_rate", "elements", "end"),
    "FLOW-CUMULATIVE": ("element_water~outgoing__time_integral_of_volume_flow_rate", "elements", "volume"),
    "FLOW-BASE": ("subbasin_water__baseflow_volume_flow_rate", "subbasins", "end"),
    "FLOW-DIRECT": ("subbasin_water__direct_runoff_volume_flow_rate", "subbasins", "end"),
    "STORAGE-CANOPY": ("land_vegetation_canopy_water__depth", "subbasins", "end"),
    "STORAGE-SURFACE": ("land_surface_depression_water__depth", "subbasins", "end"),
    "STORAGE-SOIL": ("soil_water__depth", "subbasins", "end"),
    "STORAGE-GW-1": ("groundwater_layer~first_water__depth", "subbasins", "end"),
    "STORAGE-GW-2": ("groundwater_layer~second_water__depth", "subbasins", "end"),
    "MOISTURE DEFICIT": ("soil_water__moisture_deficit_depth", "subbasins", "end"),
    "PRECIP-INC": ("atmosphere_water__time_integral_of_precipitation_leq-volume_flux", "subbasins", "sum"),
    "PRECIP-EXCESS": ("land_surface_water__time_integral_of_runoff_volume_flux", "subbasins", "sum"),
    "PRECIP-LOSS": ("land_surface_water__time_integral_of_loss_volume_flux", "subbasins", "sum"),
    "INFILTRATION": ("soil_surface_water__time_integral_of_infiltration_volume_flux", "subbasins", "sum"),
    "ET-POTENTIAL": ("land_surface_water__time_integral_of_potential_evapotranspiration_volume_flux", "subbasins",
                     "sum"),
    "ET-CANOPY": ("land_vegetation_canopy_water__time_integral_of_evaporation_volume_flux", "subbasins", "sum"),
    "ET-SURFACE": ("land_surface_depression_water__time_integral_of_evaporation_volume_flux", "subbasins", "sum"),
    "ET-SOIL": ("soil_water__time_integral_of_evapotranspiration_volume_flux", "subbasins", "sum"),
    "PERC-SOIL": ("soil_water__time_integral_of_percolation_volume_flux", "subbasins", "sum"),
    "AQUIFER RECHARGE": ("soil_water_sat-zone_top__time_integral_of_recharge_volume_flux", "subbasins", "sum"),
    # soil moisture accounting's groundwater layers: each one's lateral outflow (to its baseflow reservoir), layer 1's
    # percolation to layer 2, and the baseflow each layer's linear reservoir gives. Layer 2's percolation (PERC-GW-2)
    # is left out: it is the same series as AQUIFER RECHARGE, value for value
    "OUTFLOW-GW-1": ("groundwater_layer~first_water~outgoing__time_integral_of_volume_flux", "subbasins", "sum"),
    "OUTFLOW-GW-2": ("groundwater_layer~second_water~outgoing__time_integral_of_volume_flux", "subbasins", "sum"),
    "PERC-GW-1": ("groundwater_layer~first_water__time_integral_of_percolation_volume_flux", "subbasins", "sum"),
    "FLOW-BASE-1": ("groundwater_layer~first_water__baseflow_volume_flow_rate", "subbasins", "end"),
    "FLOW-BASE-2": ("groundwater_layer~second_water__baseflow_volume_flow_rate", "subbasins", "end"),
    "EXCESS-CANOPY": ("land_vegetation_canopy_water__time_integral_of_throughfall_volume_flux", "subbasins", "sum"),
    # temperature-index snowmelt (HEC-HMS writes the subbasin's, area-weighted over its elevation bands)
    "SWE": ("snowpack__liquid-equivalent_depth", "subbasins", "end"),
    "LIQUID WATER": ("snowpack_water~liquid__depth", "subbasins", "end"),
    "COLD CONTENT": ("snowpack__cold_content_liquid-equivalent_depth", "subbasins", "end"),
    "SNOW COVERED AREA PERCENT": ("land_surface~snow-covered__area_fraction", "subbasins", "end"),
    "PRECIP-LWASS": ("land_surface_water__time_integral_of_rain-and-snowmelt_volume_flux", "subbasins", "sum"),
    "TEMPERATURE-AIR": ("atmosphere_bottom_air__last-update_time_average_of_temperature", "subbasins", "mean"),
    "ELEVATION": ("reservoir_water_surface__elevation", "reservoirs", "end"),
    "STORAGE": ("reservoir_water__volume", "reservoirs", "end"),
    "FLOW-DIVERSION": ("channel_water__diversion_volume_flow_rate", "diversions", "end"),
}
# states that can be set: variable -> (state file key, which occurrence in the subbasin's block)
_STATES = {
    "land_vegetation_canopy_water__depth": ("Canopy Storage", 0),
    "land_surface_depression_water__depth": ("Surface Storage", 0),
    "soil_water__depth": ("Soil Storage", 0),
    "groundwater_layer~first_water__depth": ("Groundwater Storage", 0),
    "groundwater_layer~second_water__depth": ("Groundwater Storage", 1),
}
# The same stores' capacities in the basin file.
_CAPACITIES = {
    "land_vegetation_canopy_water__depth": "Canopy Storage Capacity",
    "land_surface_depression_water__depth": "Surface Storage Capacity",
    "soil_water__depth": "Soil Storage Capacity",
    "groundwater_layer~first_water__depth": "Groundwater 1 Storage Capacity",
    "groundwater_layer~second_water__depth": "Groundwater 2 Storage Capacity",
}


def last_update(name: str) -> str:
    """A running total's name -> the name of its total over the last update (``...__time_integral_of_...`` ->
    ``...__last-update_time_integral_of_...``)."""
    return name.replace("__time_integral_of_", "__last-update_time_integral_of_", 1)


# HEC-DSS units -> SI
_SI = {"IN": 0.0254, "MM": 0.001, "CM": 0.01, "FT": 0.3048, "M": 1.0,
       "CFS": 0.028316846592, "CMS": 1.0, "M3/S": 1.0,
       "AC-FT": 1233.48183754752, "1000 M3": 1000.0, "THOU M3": 1000.0, "M3": 1.0, "%": 0.01}
# temperatures -> degC: (factor, offset)
_DEG = {"DEG F": (5.0 / 9.0, -32.0 * 5.0 / 9.0), "DEG C": (1.0, 0.0), "F": (5.0 / 9.0, -32.0 * 5.0 / 9.0),
        "C": (1.0, 0.0)}
_STORM = re.compile(r"storm", re.I)


def _si(units: str) -> tuple[float, float]:
    """(factor, offset) taking a value in HEC-DSS's units to SI (degC for temperatures)."""
    u = units.strip().upper()
    if u in _DEG:
        return _DEG[u]
    try:
        return _SI[u], 0.0
    except KeyError:
        raise ValueError(f"HEC-DSS units {units!r} are not known to hechms-bmi") from None


def _version() -> str:
    from . import __version__
    return __version__


def _lines(path: Path) -> list[str]:
    return path.read_text(errors="replace").splitlines()


def _condensed(path: str) -> str:
    parts = path.split("/")
    parts[4] = ""
    return "/".join(parts)


def _bands(lines: list[str], lo: int, hi: int) -> list[tuple[int, int]]:
    """A subbasin's saved state, as line ranges: one per elevation band where it has them (temperature-index snow,
    whose bands each keep their own canopy, surface and soil moisture accounting stores), else the whole block."""
    out, start = [], None
    for j in range(lo, hi):
        t = lines[j].strip()
        if t.startswith("Elevation Band:"):
            start = j
        elif t.startswith("End Band:") and start is not None:
            out.append((start, j))
            start = None
    return out or [(lo, hi)]


@dataclass
class _Grid:
    ids: list[str]
    x: np.ndarray
    y: np.ndarray


@dataclass
class _Var:
    grid: int
    units: str
    value: np.ndarray  # held in place: get_value_ptr hands it out


@dataclass
class _Series:
    dss: str       # "run" or "met"
    path: str      # condensed pathname
    param: str
    element: str
    factor: float  # to SI
    offset: float = 0.0  # to SI, after the factor (temperatures)


@dataclass(frozen=True)
class WindowSeries:
    """One HEC-HMS series over one update, as HEC-HMS computed it (``HecHmsBmi.series``).

    ``times`` are seconds since the control's start (the BMI's time), ``values`` the series in SI at those times,
    HEC-HMS's own points at its control interval, not resampled. An instantaneous series (``kind`` ``INST-VAL``:
    flows, stores) has a point at the update's start and one at each step to its end; a period series (``PER-CUM``,
    ``PER-AVER``: depths over each step, air temperature) has one per step, each labelled at its step's end.
    ``volume`` (m3), for ``FLOW``, is the outflow volume over the update as HEC-HMS integrated it (its
    ``FLOW-CUMULATIVE`` at the update's end, as ``element_water~outgoing__last-update_time_integral_of_volume_flow_rate``
    gives it); None for other series or an element that writes no cumulative volume. NaN where HEC-HMS wrote a missing value."""

    element: str
    param: str
    start: float  # s, the update's start
    end: float    # s, its end
    times: np.ndarray
    values: np.ndarray
    units: str
    kind: str
    volume: float | None = None


@dataclass
class _Gage:
    name: str
    kind: str       # a key of GAGE_INPUTS
    original: dict  # the gage's own Data Source Type, Filename and Pathname
    readers: list[str]
    now: dict | None = None  # what the working copy's gage file says now (None: its own)


class HecHmsBmi(Bmi):
    """HEC-HMS under BMI 2.0.

    ``initialize`` takes a TOML file::

        project = "tifton/tifton.hms"          # the project (.hms or its folder), relative to this file
        run = "1970 simulation"                # the simulation run: its basin, met model and control
        hms = "/Applications/HEC-HMS-4.14.app" # HEC-HMS's install; default $HECHMS_HOME
        runner = "auto"                        # native, docker or auto
        run_dir = "runs/a"                     # the working copy; default runs/<run> beside this file
        time_step = 86400                      # seconds per update(): a whole number of the control's time steps
        heap = "2g"                            # the JVM's memory cap
        keep_results = false                   # keep each window's results DSS in run_dir/results
        keep_states = false                    # keep every window's saved state in run_dir's basinStates

    Time is in seconds since the control's start. Values are in SI (m, m3, m s-1, m3 s-1), at the end of the last
    update; depths and volumes named ``...__last-update_time_integral_of_...`` are HEC-HMS's totals over it, and the
    same names with ``time_integral_of_`` alone are running totals. Before the first update, values are NaN and
    totals 0. The variables are the ones this run writes: ``initialize`` computes the run's first time step once to
    see which.
    """

    _name = "HEC-HMS (hechms-bmi)"

    def __init__(self):
        self._open = False
        self._vars: dict[str, _Var] = {}
        self._grids: list[_Grid] = []
        self._grid_index: dict[str, int] = {}

    # ------------------------------------------------------------------ setup
    def initialize(self, config_file: str | None = None) -> None:
        if config_file is None:
            raise ValueError("initialize needs a TOML config naming the project and run")
        cfg_path = Path(config_file).resolve()
        cfg = tomllib.loads(cfg_path.read_text())
        base = cfg_path.parent
        src = Project.find(base / cfg["project"])
        self.run = cfg["run"]
        src.run(self.run)  # the run exists
        hms = cfg.get("hms") or os.environ.get("HECHMS_HOME")
        if not hms:
            raise ValueError("no HEC-HMS: set hms in the TOML or HECHMS_HOME")
        hms = Path(hms).expanduser()
        if not hms.is_absolute():
            hms = base / hms
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", self.run)
        self.run_dir = (base / cfg.get("run_dir", f"runs/{safe}")).resolve()
        self._keep_results = bool(cfg.get("keep_results", False))
        self._keep_states = bool(cfg.get("keep_states", False))

        # the working copy: the project folder, without the run folder if it lies inside it
        if self.run_dir.exists():
            if not (self.run_dir / MARKER).exists() and any(self.run_dir.iterdir()):
                raise FileExistsError(f"{self.run_dir} exists and isn't a hechms-bmi run folder; give another run_dir")
            shutil.rmtree(self.run_dir)
        skip = self.run_dir

        def ignore(folder, names):
            return [n for n in names if (Path(folder) / n).resolve() == skip]

        shutil.copytree(src.folder, self.run_dir, ignore=ignore)
        (self.run_dir / MARKER).write_text("a hechms-bmi working copy; removed and remade by initialize\n")
        self.project = Project(self.run_dir / src.hms.name)
        prj = self.project
        self._identity = self._model_files()
        self._basin_as_copied = prj.basin_file(self.run).read_bytes()
        self.state_changes: dict[str, list[dict]] = {"parameters": [], "removed": []}

        self.start_datetime, end, self._interval = prj.window(self.run)
        self._end = (end - self.start_datetime).total_seconds()
        self._step = float(cfg.get("time_step", 86400.0))
        if self._step < 2 * self._interval * 60 or self._step % (self._interval * 60):
            raise ValueError(f"time_step {self._step} s isn't a whole number, at least two, of the control's "
                             f"{self._interval} minute steps")
        run = prj.run(self.run)
        self._first_state = run.get("Start State Name") or None
        self._log = prj.folder / run.get("Log File", f"{self.run}.log")
        self._met = prj.met_file(self.run)
        self._met_dss = self._met.with_suffix(".dss")
        self._check_met()
        self._read_basin()
        self._read_gages()

        self.engine = Engine(hms, cfg.get("runner", "auto"), cfg.get("image", DEFAULT_IMAGE),
                             mounts=[self.run_dir], heap=cfg.get("heap", "2g"))
        self._series = self._probe()
        self._t = 0.0
        self._k = 0
        self._state: str | None = None
        self._pending: dict[tuple[str, int], float] = {}
        self._last_points: dict[tuple[str, str], tuple[np.ndarray, np.ndarray, str]] = {}
        self.windows: list[dict] = []
        self._define()
        self._open = True

    def _model_files(self) -> dict[str, str]:
        """SHA-256 of the files that make the model, as copied (before the wrapper edits any): the .hms, the run's
        basin and met models and the gage file. A saved state loads only into the same model."""
        prj = self.project
        files = {"hms": prj.hms, "basin": prj.basin_file(self.run), "met": prj.met_file(self.run),
                 "gage": prj.gage_file}
        return {k: hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else "" for k, f in files.items()}

    def _check_met(self) -> None:
        """Refuse met models a window can't take: storms spread over whatever period is computed."""
        lines = _lines(self._met)
        top = find_block(lines, "Meteorology")
        method = get_prop(lines, top, "Precipitation Method") or ""
        if _STORM.search(method):
            raise ValueError(f"the met model's precipitation method, {method!r}, spreads a storm over the period "
                             "computed, so a window would take the whole storm: it can't be stepped")
        storm = {b.name for b in blocks(lines)
                 if b.kind == "Gage" and (get_prop(lines, b, "Type") or "").lower() == "total storm"}
        for b in blocks(lines):
            if b.kind != "Subbasin":
                continue
            for ln in lines[b.start + 1: b.end]:
                g = ln.split(":", 1)[1].strip() if ln.strip().startswith("Gage:") else None
                if g in storm:
                    raise ValueError(f"subbasin {b.name!r} reads the total-storm gage {g!r}, which HEC-HMS spreads "
                                     "over the period computed, so a window would take the whole storm: the run "
                                     "can't be stepped")
        self._met_units = (get_prop(lines, top, "Unit System") or "English").lower()

    def _read_basin(self) -> None:
        lines = _lines(self.project.basin_file(self.run))
        self._elements: list[tuple[str, str, float, float]] = []  # kind, name, x, y
        # flow gage -> the sources (gage flow) that read it, and -> the specified diversions
        self._flow_readers: dict[str, dict[str, list[str]]] = {k: {} for k in FLOW_KINDS}
        for b in blocks(lines):
            if b.kind not in ELEMENTS:
                continue
            x, y = (get_prop(lines, b, k) for k in ("Canvas X", "Canvas Y"))
            self._elements.append((b.kind, b.name, float(x) if x else math.nan, float(y) if y else math.nan))
            if b.kind in ("Source", "Diversion"):
                g = get_prop(lines, b, "Flow Gage")
                method = get_prop(lines, b, "Flow Method") or get_prop(lines, b, "Flow Diverter") or ""
                if g and method in ("GAGE_FLOW", "Specified"):
                    kind = "flow" if b.kind == "Source" else "diversion"
                    self._flow_readers[kind].setdefault(g, []).append(b.name)
        top = find_block(lines, "Basin")
        self._basin_units = (get_prop(lines, top, "Unit System") or "English").lower()
        self._xy = {name: (x, y) for _, name, x, y in self._elements}

    def _read_gages(self) -> None:
        """The gages the met model's subbasins read (precipitation; air temperature, with the met model's "Gage"
        method; evapotranspiration, with its "Specified ET" method), the flow gages sources read, and those
        specified diversions read. Each is a gage of the matching type in the gage file (docs/hechms-notes.md)."""
        gage_file = self.project.gage_file
        glines = _lines(gage_file) if gage_file.exists() else []
        defined = {b.name: b for b in blocks(glines) if b.kind == "Gage"}
        mlines = _lines(self._met)
        top = find_block(mlines, "Meteorology")
        methods = {"temperature": (get_prop(mlines, top, "Air Temperature Method") or "").lower() == "gage",
                   "evapotranspiration": (get_prop(mlines, top, "Evapotranspiration Method") or "").lower()
                   == "specified et"}
        # the key each subbasin names its gage with, inside the met model's subbasin block
        keys = {"precipitation": "Gage:", "temperature": "Temperature Gage Name:", "evapotranspiration": "ET Gage:"}
        read: dict[str, dict[str, list[str]]] = {k: {} for k in keys}
        for b in blocks(mlines):
            if b.kind != "Subbasin":
                continue
            for ln in mlines[b.start + 1: b.end]:
                for kind, key in keys.items():
                    if not ln.strip().startswith(key) or not methods.get(kind, True):
                        continue
                    g = ln.split(":", 1)[1].strip()
                    gb = defined.get(g)
                    if gb is not None and (get_prop(glines, gb, "Gage Type") or "").lower() == GAGE_INPUTS[kind][2]:
                        read[kind].setdefault(g, []).append(b.name)
        self._gages: dict[str, list[_Gage]] = {k: [] for k in GAGE_INPUTS}
        for kind, found in {**read, **self._flow_readers}.items():
            for g, readers in found.items():
                if g not in defined:
                    raise KeyError(f"gage {g!r} is used but not defined in {gage_file.name}")
                gb = defined[g]
                orig = {k: get_prop(glines, gb, k) for k in ("Data Source Type", "Filename", "Pathname")}
                self._gages[kind].append(_Gage(g, kind, orig, readers))

    # ------------------------------------------------------------- running
    def _compute(self, start: datetime, end: datetime, start_state: str | None, save_state: str | None,
                 dss: str) -> float:
        prj = self.project
        prj.set_window(self.run, start, end)
        prj.set_states(self.run, start_state, save_state, end if save_state else None, dss_file=dss)
        (prj.folder / dss).unlink(missing_ok=True)
        before = self._log.read_text(errors="replace") if self._log.exists() else ""
        seconds = self.engine.compute(prj.hms, self.run)
        log = self._log.read_text(errors="replace") if self._log.exists() else ""
        if log.startswith(before):
            log = log[len(before):]
        bad = [ln.strip() for ln in log.splitlines() if re.search(r"\bERROR\s+\d+", ln) or "WARNING 15303" in ln]
        if bad:
            raise RuntimeError(f"HEC-HMS window {start} to {end} failed:\n" + "\n".join(bad[:20]))
        if save_state and not prj.state_file(save_state).is_file():
            raise RuntimeError(f"HEC-HMS window {start} to {end} saved no state; see {self._log}")
        return seconds

    def _probe(self) -> list[_Series]:
        """Compute the run's first time step once, and list what it writes, so the variables are known."""
        start = self.start_datetime
        self._compute(start, start + timedelta(minutes=2 * self._interval), self._first_state, None, "bmi_probe.dss")
        out: list[_Series] = []
        for which, f in (("run", self.project.folder / "bmi_probe.dss"), ("met", self._met_dss)):
            if not f.exists():
                continue
            seen = set()
            for p in self.engine.catalog(f):
                c = _condensed(p)
                parts = c.split("/")
                if len(parts) < 7 or c in seen or parts[3] not in _RESULTS:
                    continue
                if which == "met" and not parts[6].upper().startswith("MET:"):
                    continue
                if which == "met" and any(s.dss == "run" and s.param == parts[3] and s.element == parts[2]
                                          for s in out):
                    continue  # the run's own (air temperature, with snow, is in both)
                seen.add(c)
                out.append(_Series(which, c, parts[3], parts[2], 0.0))
            got = self.engine.read(f, [s.path for s in out if s.dss == which]) if seen else {}
            for s in out:
                if s.dss == which and s.path in got:
                    s.factor, s.offset = _si(got[s.path]["units"])
            # a series HEC-HMS writes once, at the start, isn't computed (canopy storage with no canopy method)
            out = [s for s in out if s.dss != which or len(got.get(s.path, {}).get("values", [])) > 1]
        (self.project.folder / "bmi_probe.dss").unlink(missing_ok=True)
        return out

    def _define(self) -> None:
        kinds = {"subbasins": "Subbasin", "reservoirs": "Reservoir", "diversions": "Diversion"}

        def grid(key: str, ids: list[str], xy: list[tuple[float, float]]) -> int:
            if key not in self._grid_index:
                self._grid_index[key] = len(self._grids)
                self._grids.append(_Grid(list(ids), np.array([p[0] for p in xy], dtype=float),
                                         np.array([p[1] for p in xy], dtype=float)))
            return self._grid_index[key]

        def ids_of(key: str) -> list[str]:
            if key == "elements":
                return [n for _, n, _, _ in self._elements]
            return [n for k, n, _, _ in self._elements if k == kinds[key]]

        order = ("elements", "subbasins", "reservoirs", "diversions")
        self._where: dict[str, list[tuple[int, _Series]]] = {}
        for s in sorted(self._series, key=lambda s: order.index(_RESULTS[s.param][1])):
            name, key, how = _RESULTS[s.param]
            ids = ids_of(key)
            if s.element not in ids:
                continue
            g = grid(key, ids, [self._xy[i] for i in ids])
            n = len(ids)
            if name not in self._vars:
                if how in ("end", "mean"):
                    self._vars[name] = _Var(g, self._units(s.param), np.full(n, np.nan))
                else:
                    u = "m3" if how == "volume" else "m"
                    self._vars[name] = _Var(g, u, np.zeros(n))
                    self._vars[last_update(name)] = _Var(g, u, np.zeros(n))
            self._where.setdefault(name, []).append((ids.index(s.element), s))
        for kind, (var, units, _) in GAGE_INPUTS.items():
            gages = self._gages[kind]
            if not gages:
                continue
            xy = []
            for gg in gages:
                pts = [self._xy[r] for r in gg.readers if r in self._xy]
                xy.append((float(np.mean([p[0] for p in pts])) if pts else math.nan,
                           float(np.mean([p[1] for p in pts])) if pts else math.nan))
            g = grid(f"{kind} gages", [gg.name for gg in gages], xy)
            self._vars[var] = _Var(g, units, np.full(len(gages), np.nan))
        # a flow gage that both a source and a specified diversion read is one series in HEC-HMS, so a node on both
        # grids: (its index on the sources' flow gages, its index on the diversions')
        names = {k: [gg.name for gg in self._gages[k]] for k in FLOW_KINDS}
        self._shared = [(i, names["diversion"].index(g)) for i, g in enumerate(names["flow"])
                        if g in names["diversion"]]
        self._inputs = tuple(v for v, _, _ in GAGE_INPUTS.values() if v in self._vars) + tuple(
            n for n in _STATES if n in self._vars)

    @staticmethod
    def _units(param: str) -> str:
        if param == "FLOW-CUMULATIVE":
            return "m3"
        if param.startswith("FLOW"):
            return "m3 s-1"
        if param == "STORAGE":
            return "m3"
        if param == "TEMPERATURE-AIR":
            return "degC"
        if param == "SNOW COVERED AREA PERCENT":
            return "1"
        return "m"

    # ------------------------------------------------------------------- time
    def update(self) -> None:
        self.update_until(min(self._t + self._step, self._end))

    def update_until(self, time: float) -> None:
        self._check_open()
        time = float(time)
        if time <= self._t + 1e-6:
            raise ValueError(f"update_until({time}): the model is already at {self._t} s")
        if time > self._end + 1e-6:
            raise ValueError(f"update_until({time}): past the control's end, {self._end} s")
        dt = self._interval * 60
        if abs(time / dt - round(time / dt)) > 1e-9:
            raise ValueError(f"update_until({time}): not on the control's {self._interval} minute time step")
        if time - self._t < 2 * dt - 1e-6:
            raise ValueError(f"update_until({time}): HEC-HMS computes at least two time steps "
                             f"({2 * self._interval} minutes; ERROR 15257 for one)")
        self._run_window(self._t, round(time / dt) * dt)

    def _run_window(self, t0: float, t1: float) -> None:
        start = self.start_datetime + timedelta(seconds=t0)
        end = self.start_datetime + timedelta(seconds=t1)
        self._write_inputs(start, end)
        if self._state is not None:
            self.project.repair_state(self._state)
            self._apply_states()
        name = f"bmi_w{self._k:05d}"
        first = self._state if self._state is not None else self._first_state
        seconds = self._compute(start, end, first, name, RUN_DSS)
        self._read(start, end)
        window = {"start": start, "end": end, "seconds": round(seconds, 3), "state": name}
        if self._keep_results:
            kept = self.run_dir / "results" / f"{name}.dss"
            kept.parent.mkdir(exist_ok=True)
            shutil.copy2(self.project.folder / RUN_DSS, kept)
            window["results"] = kept
        self.windows.append(window)
        if not self._keep_states and self._state is not None:
            self._drop_state(self._state)
        self._state = name
        self._k += 1
        self._t = t1

    def _write_inputs(self, start: datetime, end: datetime) -> None:
        """Each set gage as a constant series over the window, in bmi_inputs.dss; unset ones read their own."""
        dt = timedelta(minutes=self._interval)
        e = dss_interval(self._interval)
        n = int((end - start) / dt)
        done = set()  # a gage on two grids (a flow gage a source and a specified diversion read) is written once
        for kind, (var, _, _) in GAGE_INPUTS.items():
            if var not in self._vars:
                continue
            for gg, q in zip(self._gages[kind], self._vars[var].value):
                if gg.name in done:
                    continue
                done.add(gg.name)
                if math.isnan(q):
                    self._point(gg, None)
                    continue
                label = re.sub(r"[/\\]", "_", gg.name).upper()
                if kind in ("precipitation", "evapotranspiration"):  # a depth over each step, as HEC-HMS's PER-CUM
                    metric = self._met_units == "metric"
                    units, f = ("MM", 0.001) if metric else ("IN", 0.0254)
                    c = "PRECIP-INC" if kind == "precipitation" else "ET-POTENTIAL"
                    path = f"/BMI/{label}/{c}//{e}/INPUT/"
                    times = [start + dt * i for i in range(0, n + 2)]
                    vals = [q * self._interval * 60 / f] * len(times)
                    kind_dss = "PER-CUM"
                elif kind == "temperature":  # instantaneous, from the step before the window to the one after
                    metric = self._met_units == "metric"
                    units, v = ("DEG C", q) if metric else ("DEG F", q * 9.0 / 5.0 + 32.0)
                    path = f"/BMI/{label}/TEMPERATURE//{e}/INPUT/"
                    times = [start + dt * i for i in range(-1, n + 2)]
                    vals = [v] * len(times)
                    kind_dss = "INST-VAL"
                else:
                    metric = self._basin_units == "metric"
                    units, f = ("CMS", 1.0) if metric else ("CFS", 0.028316846592)
                    path = f"/BMI/{label}/FLOW//{e}/INPUT/"
                    times = [start + dt * i for i in range(-1, n + 2)]
                    vals = [q / f] * len(times)
                    kind_dss = "INST-VAL"
                self.engine.write(self.project.folder / INPUT_DSS, path, [hec_minutes(t) for t in times], vals,
                                  units, kind_dss)
                self._point(gg, path)

    def _point(self, gage: _Gage, path: str | None) -> None:
        """Point a gage at the wrapper's series, or (None) back at its own."""
        want = gage.original if path is None else {"Data Source Type": "External DSS", "Filename": INPUT_DSS,
                                                   "Pathname": path}
        if (gage.now or gage.original) == want:
            return
        edit_file(self.project.gage_file, "Gage", gage.name, want)
        gage.now = want

    def _apply_states(self) -> None:
        if not self._pending:
            return
        path = self.project.state_file(self._state)
        with open(path, newline="") as fh:
            text = fh.read()
        nl = "\r\n" if "\r\n" in text else "\n"
        lines = text.splitlines()
        ids = self._grids[self._grid_index["subbasins"]].ids
        for (var, i), mm in self._pending.items():
            key, nth = _STATES[var]
            b = find_block(lines, "Subbasin", ids[i])
            for lo, hi in _bands(lines, b.start + 1, b.end):
                hits = [j for j in range(lo, hi) if lines[j].strip().startswith(key + ":")]
                if len(hits) <= nth:
                    raise KeyError(f"subbasin {ids[i]!r}'s saved state has no {key!r} #{nth + 1}")
                j = hits[nth]
                lines[j] = lines[j][: lines[j].index(key)] + f"{key}: {mm!r}"
        with open(path, "w", newline="") as fh:
            fh.write(nl.join(lines) + nl)
        self._pending.clear()

    def _fetch(self, start: datetime, end: datetime, run_dss: Path, series: list[_Series]) -> dict[str, dict]:
        """The window's records of ``series``: the run's from ``run_dss``, the met model's from its own DSS file."""
        got: dict[str, dict] = {}
        run_paths = [s.path for s in series if s.dss == "run"]
        met_paths = [s.path for s in series if s.dss == "met"]
        if run_paths:
            got.update(self.engine.read(run_dss, run_paths))
        if met_paths:
            got.update(self.engine.read(self._met_dss, met_paths, dss_time(start), dss_time(end)))
        return got

    def _points(self, got: dict[str, dict], start: datetime, end: datetime,
                series: list[_Series]) -> dict[tuple[str, str], tuple[np.ndarray, np.ndarray, str]]:
        """Each series' points in the window, as (seconds since the control's start, SI values, HEC-DSS type):
        instantaneous ones from its start to its end, period ones after its start (a period labelled at the
        window's start is the window before's)."""
        t0, t1 = hec_minutes(start), hec_minutes(end)
        origin = hec_minutes(self.start_datetime)
        out = {}
        for s in series:
            rec = got.get(s.path)
            if rec is None:
                continue
            kind = str(rec.get("type", "")).upper()
            lo = t0 + 1 if kind.startswith("PER") else t0
            pts = [(t, v) for t, v in zip(rec["times"], rec["values"]) if lo <= t <= t1]
            times = np.array([(t - origin) * 60.0 for t, _ in pts], dtype=np.float64)
            vals = np.array([np.nan if v is None else v for _, v in pts], dtype=np.float64) * s.factor + s.offset
            out[(s.element, s.param)] = (times, vals, kind)
        return out

    def _read(self, start: datetime, end: datetime) -> None:
        t0, t1 = hec_minutes(start), hec_minutes(end)
        got = self._fetch(start, end, self.project.folder / RUN_DSS, self._series)
        self._last_points = self._points(got, start, end, self._series)
        for name, where in self._where.items():
            _, _, how = _RESULTS[where[0][1].param]
            var = self._vars[name]
            if how in ("sum", "volume"):
                last = self._vars[last_update(name)].value
                last[:] = 0.0
            for i, s in where:
                rec = got.get(s.path)
                if rec is None:
                    raise RuntimeError(f"HEC-HMS wrote no {s.path} for the window ending {end}")
                pts = [(t, v) for t, v in zip(rec["times"], rec["values"]) if t0 <= t <= t1]
                if how == "sum":
                    total = sum(v for t, v in pts if t > t0 and v is not None) * s.factor
                    last[i] = total
                    var.value[i] += total
                    continue
                if how == "mean":  # period averages, each labelled at its period's end
                    vals = [v for t, v in pts if t > t0 and v is not None]
                    if not vals:
                        raise RuntimeError(f"HEC-HMS wrote no value of {s.path} in the window ending {end}")
                    var.value[i] = sum(vals) / len(vals) * s.factor + s.offset
                    continue
                at_end = [v for t, v in pts if t == t1]
                if not at_end or at_end[0] is None:
                    raise RuntimeError(f"HEC-HMS wrote no value of {s.path} at {end}")
                if how == "volume":
                    last[i] = at_end[0] * s.factor
                    var.value[i] += last[i]
                else:
                    var.value[i] = at_end[0] * s.factor + s.offset

    def get_current_time(self) -> float:
        return self._t

    def get_start_time(self) -> float:
        return 0.0

    def get_end_time(self) -> float:
        return self._end

    def get_time_step(self) -> float:
        return self._step

    def get_time_units(self) -> str:
        return "s"

    # ------------------------------------------------------- series over an update
    def series(self, element: str, param: str = "FLOW", window: int = -1) -> WindowSeries:
        """A series over one update as HEC-HMS computed it: its own points at the control's interval, in SI.

        ``element`` is the HEC-HMS element (an outlet, a junction, a subbasin...), ``param`` the HEC-HMS parameter
        (``FLOW``, ``FLOW-BASE``, ``STORAGE-SOIL``, ``PRECIP-INC``...: any the BMI's variables come from, where this
        element writes it). ``window`` indexes ``self.windows``: -1, the last update, is always kept; an earlier one
        is read back from its results file, which needs ``keep_results = true``. For ``FLOW``, ``volume`` is
        HEC-HMS's own outflow volume over the update; the trapezoid of the points is the caller's to compare with it
        (docs/bmi.md, "Series over an update")."""
        self._check_open()
        if not self.windows:
            raise RuntimeError("series: no update yet")
        n = len(self.windows)
        k = window + n if window < 0 else window
        if not 0 <= k < n:
            raise IndexError(f"series: window {window}, but there have been {n} updates")
        param = param.upper()
        found = [s for s in self._series if s.element == element and s.param == param]
        if not found:
            has = sorted(s.param for s in self._series if s.element == element)
            raise KeyError(f"series: HEC-HMS writes no {param} for {element!r}"
                           + (f"; it writes {has}" if has else "; no element of that name writes results"))
        cum = [s for s in self._series if s.element == element and s.param == "FLOW-CUMULATIVE"]
        want = found + (cum if param == "FLOW" else [])
        w = self.windows[k]
        if k == n - 1:
            pts = self._last_points
        else:
            kept = w.get("results")
            if kept is None or not Path(kept).is_file():
                raise ValueError(f"series: window {k}'s results weren't kept; set keep_results = true to read "
                                 "earlier updates' series")
            pts = self._points(self._fetch(w["start"], w["end"], Path(kept), want), w["start"], w["end"], want)
        if (element, param) not in pts:
            raise RuntimeError(f"series: HEC-HMS wrote no {param} for {element!r} in window {k}")
        times, values, kind = pts[(element, param)]
        volume = None
        if param == "FLOW" and (element, "FLOW-CUMULATIVE") in pts:
            ct, cv, _ = pts[(element, "FLOW-CUMULATIVE")]
            t1 = (w["end"] - self.start_datetime).total_seconds()
            at = np.flatnonzero(ct == t1)
            if at.size:
                volume = float(cv[at[0]])
        return WindowSeries(element, param, (w["start"] - self.start_datetime).total_seconds(),
                            (w["end"] - self.start_datetime).total_seconds(), times.copy(), values.copy(),
                            self._units(param), kind, volume)

    # ------------------------------------------------------------ saved runs
    def save_state(self, folder: str | os.PathLike) -> Path:
        """Save the run where it stands, so ``load_state`` in another process continues it exactly as this one
        would go on: the same values from every later update, bit for bit (docs/bmi.md, "Saving and restarting").

        The folder gets ``manifest.json`` (the model's identity, the time, the windows so far, states set but not
        yet written, and the series each variable came from), ``values.npz`` (every variable's values as they
        stand, inputs held and running totals among them, and the last update's series), and the state HEC-HMS
        saved at the last update's end (``<name>.state``, as HEC-HMS wrote it) with its snapshot entry. A folder
        save_state wrote before is replaced; any other folder must be empty or not exist. Returns the folder."""
        self._check_open()
        folder = Path(folder).resolve()
        if folder.exists():
            if any(folder.iterdir()) and not (folder / STATE_MANIFEST).is_file():
                raise FileExistsError(f"save_state: {folder} isn't empty and isn't a saved state")
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        snapshot = None
        if self._state is not None:
            shutil.copy2(self.project.state_file(self._state), folder / f"{self._state}.state")
            snapshot = self._snapshot(self._state)
        manifest = {
            "format": STATE_FORMAT, "hechms_bmi": _version(), "run": self.run,
            "start": self.start_datetime.isoformat(), "interval_minutes": self._interval, "time_step": self._step,
            "model": self._identity, "variables": {k: [v.grid, v.units, int(v.value.size)]
                                                   for k, v in self._vars.items()},
            "grids": [g.ids for g in self._grids],
            "time": self._t, "windows_run": self._k, "state": self._state, "snapshot": snapshot,
            "pending": [[var, i, mm] for (var, i), mm in self._pending.items()],
            "windows": [{**w, "start": w["start"].isoformat(), "end": w["end"].isoformat(),
                         **({"results": str(w["results"])} if "results" in w else {})} for w in self.windows],
            "series": [[e, prm, kind] for (e, prm), (_, _, kind) in self._last_points.items()],
        }
        arrays = {f"var.{k}": v.value for k, v in self._vars.items()}
        for i, (key, (t, v, _)) in enumerate(self._last_points.items()):
            arrays[f"series.{i}.times"], arrays[f"series.{i}.values"] = t, v
        np.savez(folder / STATE_VALUES, **arrays)
        (folder / STATE_MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
        (folder / STATE_BASIN).write_bytes(self._basin_as_copied)
        return folder

    def load_state(self, folder: str | os.PathLike, parameters: str = "saved") -> None:
        """Continue a run that ``save_state`` saved, in this freshly initialized model: after ``initialize``, before
        the first update. The model must be the same: the same .hms, basin, met and gage files as copied, the same
        run, start, control interval and time step, and the same variables; anything else is refused. The control
        may end later than the saved run's did, but not before the time saved.

        ``parameters="own"`` is a warm start with this model's parameters: numbers in the basin file (storage
        capacities, rates, coefficients) may differ from the saved run's, and the saved stores carry on in it. The
        elements, connections, methods, gages and areas must still be the same, and so must the .hms, met and gage
        files. A store holding more than its capacity here is cut to it, since HEC-HMS would send the excess off as
        runoff in the first steps. ``state_changes`` then lists each parameter that differs and the water removed
        (docs/bmi.md, "Starting from a state with other parameters")."""
        if parameters not in ("saved", "own"):
            raise ValueError(f'load_state: parameters is "saved" or "own", not {parameters!r}')
        self._check_open()
        if self._k or self.windows:
            raise RuntimeError("load_state: after initialize, before the first update")
        folder = Path(folder).resolve()
        mf = folder / STATE_MANIFEST
        if not mf.is_file():
            raise FileNotFoundError(f"load_state: no {STATE_MANIFEST} in {folder}")
        man = json.loads(mf.read_text())
        if man.get("format") != STATE_FORMAT:
            raise ValueError(f"load_state: saved state format {man.get('format')}, this hechms-bmi reads "
                             f"{STATE_FORMAT}")
        here = {"run": self.run, "start": self.start_datetime.isoformat(), "interval_minutes": self._interval,
                "time_step": self._step}
        diff = [f"{k} {man.get(k)!r} saved, {v!r} here" for k, v in here.items() if man.get(k) != v]
        changed = [k for k, h in self._identity.items() if man["model"].get(k) != h]
        params: list[tuple[str, str, str, float, float]] = []
        if parameters == "own" and "basin" in changed:
            changed.remove("basin")
            params, other = basin_changes(self._saved_basin(folder, man["model"].get("basin")),
                                          self._basin_as_copied.decode(errors="replace").splitlines())
            diff += other
        diff += [f"the {k} file differs from the one saved with" for k in changed]
        variables = {k: [v.grid, v.units, int(v.value.size)] for k, v in self._vars.items()}
        if man["variables"] != variables or man["grids"] != [g.ids for g in self._grids]:
            diff.append("the variables or their grids differ")
        if man["time"] > self._end + 1e-6:
            diff.append(f"the state was saved at {man['time']} s, past this control's end, {self._end} s")
        if diff:
            raise ValueError("load_state: not the model the state was saved from: " + "; ".join(diff))
        state = man["state"]
        if state is not None:
            src = folder / f"{state}.state"
            dst = self.project.state_file(state)
            dst.parent.mkdir(exist_ok=True)
            shutil.copy2(src, dst)
            self._register_snapshot(state, man["snapshot"])
        with np.load(folder / STATE_VALUES) as z:
            for k, v in self._vars.items():
                v.value[...] = z[f"var.{k}"]  # in place: pointers from get_value_ptr stay good
            points = {(e, prm): (z[f"series.{i}.times"].copy(), z[f"series.{i}.values"].copy(), kind)
                      for i, (e, prm, kind) in enumerate(man["series"])}
        self._t = float(man["time"])
        self._k = int(man["windows_run"])
        self._state = state
        self._pending = {(var, int(i)): float(mm) for var, i, mm in man["pending"]}
        self._last_points = points
        self.windows = [{**w, "start": datetime.fromisoformat(w["start"]), "end": datetime.fromisoformat(w["end"]),
                         **({"results": Path(w["results"])} if "results" in w else {})} for w in man["windows"]]
        self.state_changes = {
            "parameters": [dict(zip(("kind", "element", "property", "saved", "here"), x)) for x in params],
            "removed": self._cap_stores(params)}

    @staticmethod
    def _saved_basin(folder: Path, sha: str | None) -> list[str]:
        """The basin file a state was saved with. States from hechms-bmi 0.6.1 and earlier lack it: a copy put in
        the folder will do, since its SHA-256 must be the manifest's."""
        f = folder / STATE_BASIN
        if not f.is_file():
            raise FileNotFoundError(f"load_state: {folder} has no {STATE_BASIN} (hechms-bmi 0.6.1 and earlier didn't "
                                    f"keep it). Copy "
                                    f"the basin file the state was saved with there under that name; its SHA-256 is "
                                    f"{sha}")
        data = f.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"load_state: {f} isn't the basin file the state was saved with (SHA-256 {sha})")
        return data.decode(errors="replace").splitlines()

    def _cap_stores(self, params: list[tuple[str, str, str, float, float]]) -> list[dict]:
        """Cut each store whose capacity changed to that capacity, where it holds more: in the state file (in every
        elevation band), in the variable, and in a value set but not yet written. Returns what was removed, as mean
        depths over the store's area."""
        mm = 1.0 if self._basin_units == "metric" else 25.4
        caps = {(e, key): here * mm for kind, e, key, _, here in params if kind == "Subbasin"}
        if not caps:
            return []
        ids = self._grids[self._grid_index["subbasins"]].ids
        path = lines = None
        if self._state is not None:
            path = self.project.state_file(self._state)
            with open(path, newline="") as fh:
                text = fh.read()
            nl = "\r\n" if "\r\n" in text else "\n"
            lines = text.splitlines()
        removed, edited = [], False
        for var, prop in _CAPACITIES.items():
            for i, e in enumerate(ids):
                cap = caps.get((e, prop))
                if cap is None or var not in self._vars:
                    continue
                key, nth = _STATES[var]
                if (var, i) in self._pending:  # set since the last update: it replaces the file's in every band
                    before = self._pending[var, i]
                    after = self._pending[var, i] = min(before, cap)
                elif lines is not None:
                    b = find_block(lines, "Subbasin", e)
                    was, now = [], []
                    for lo, hi in _bands(lines, b.start + 1, b.end):
                        j = [j for j in range(lo, hi) if lines[j].strip().startswith(key + ":")][nth]
                        x = float(lines[j].split(":", 1)[1])
                        was.append(x)
                        now.append(min(x, cap))
                        if x > cap:
                            lines[j] = lines[j][: lines[j].index(key)] + f"{key}: {cap!r}"
                            edited = True
                    w = self._band_shares(e, len(was))
                    before, after = float(np.dot(w, was)), float(np.dot(w, now))
                else:
                    continue  # nothing has run: the start is the basin's own initial conditions
                if after < before:
                    self._vars[var].value[i] = after / 1000.0  # variables are in m, HEC-HMS's state in mm
                    removed.append({"element": e, "variable": var, "saved_mm": before, "here_mm": after,
                                    "removed_mm": before - after})
        if edited:
            with open(path, "w", newline="") as fh:
                fh.write(nl.join(lines) + nl)
        return removed

    def _band_shares(self, subbasin: str, n: int) -> np.ndarray:
        """Each elevation band's share of a subbasin (its ``Percent of Subbasin``); one share of 1 without bands."""
        if n == 1:
            return np.ones(1)
        lines = _lines(self.project.basin_file(self.run))
        b = find_block(lines, "Subbasin", subbasin)
        pct = np.array([float(ln.split(":", 1)[1]) for ln in lines[b.start: b.end]
                        if ln.strip().startswith("Percent of Subbasin:")])
        if pct.size != n:
            raise ValueError(f"subbasin {subbasin!r}: {pct.size} elevation bands in the basin, {n} in the state")
        return pct / pct.sum()

    def _index_file(self) -> Path:
        return self.project.folder / "basinStates" / f"{self.project.name}.stateIndex"

    def _snapshot(self, name: str) -> list[str] | None:
        """The state's entry in HEC-HMS's index of saved states (its lines, as HEC-HMS wrote them)."""
        f = self._index_file()
        if not f.is_file():
            return None
        lines = _lines(f)
        try:
            b = find_block(lines, "Snapshot", name)
        except KeyError:
            return None
        return lines[b.start: b.end + 1]

    def _drop_state(self, name: str) -> None:
        """Delete a window's state once the next window has saved its own, and its entry in HEC-HMS's index.

        A run saves a state at every update's end and starts the next update from it. Kept, they pile up: a daily
        run of 13 years leaves 4,748 files (about 200 MB for a seven-subbasin basin) and an index of 4,748 entries.
        Only the latest is needed to go on; ``save_state`` copies it out. The run's own
        start state, from the project, is never a window's and is never deleted."""
        self.project.state_file(name).unlink(missing_ok=True)
        f = self._index_file()
        if not f.is_file():
            return
        lines = _lines(f)
        try:
            b = find_block(lines, "Snapshot", name)
        except KeyError:
            return
        end = b.end + 1
        while end < len(lines) and not lines[end].strip():
            end += 1
        text = f.read_text(errors="replace")
        nl = "\r\n" if "\r\n" in text else "\n"
        rest = lines[:b.start] + lines[end:]
        f.write_text(nl.join(rest) + (nl if rest else ""))

    def _register_snapshot(self, name: str, entry: list[str] | None) -> None:
        """List a loaded state in HEC-HMS's index of saved states, as HEC-HMS listed it when it saved it."""
        if not entry:
            return
        f = self._index_file()
        text = f.read_text(errors="replace") if f.is_file() else ""
        if any(b.kind == "Snapshot" and b.name == name for b in blocks(text.splitlines())):
            return
        nl = "\r\n" if "\r\n" in text else "\n"
        if text and not text.endswith(nl * 2):
            text += nl if text.endswith(nl) else nl * 2
        f.write_text(text + nl.join(entry) + nl * 2)

    # ---------------------------------------------------------------- finish
    def finalize(self) -> None:
        if getattr(self, "engine", None) is not None:
            self.engine.close()
        self._open = False

    def _check_open(self):
        if not self._open:
            raise RuntimeError("the model isn't initialized")

    # -------------------------------------------------------------- metadata
    def get_component_name(self) -> str:
        return self._name

    def get_output_var_names(self) -> tuple[str, ...]:
        return tuple(self._vars)

    def get_input_var_names(self) -> tuple[str, ...]:
        return self._inputs

    def get_input_item_count(self) -> int:
        return len(self._inputs)

    def get_output_item_count(self) -> int:
        return len(self._vars)

    def _var(self, name: str) -> _Var:
        try:
            return self._vars[name]
        except KeyError:
            raise KeyError(f"no variable {name!r}") from None

    def get_var_grid(self, name: str) -> int:
        return self._var(name).grid

    def get_var_units(self, name: str) -> str:
        return self._var(name).units

    def get_var_type(self, name: str) -> str:
        return str(self._var(name).value.dtype)

    def get_var_itemsize(self, name: str) -> int:
        return self._var(name).value.itemsize

    def get_var_nbytes(self, name: str) -> int:
        return self._var(name).value.nbytes

    def get_var_location(self, name: str) -> str:
        self._var(name)
        return "node"

    def object_ids(self, grid: int) -> list[str]:
        """Each node's HEC-HMS name: an element, or a gage."""
        return list(self._grids[grid].ids)

    def get_object_index(self, name: str, object_id: str) -> int:
        return self._grids[self.get_var_grid(name)].ids.index(object_id)

    # ---------------------------------------------------------------- values
    def get_value(self, name: str, dest: np.ndarray) -> np.ndarray:
        dest[:] = self._var(name).value
        return dest

    def get_value_ptr(self, name: str) -> np.ndarray:
        return self._var(name).value

    def get_value_at_indices(self, name: str, dest: np.ndarray, inds: np.ndarray) -> np.ndarray:
        dest[:] = self._var(name).value[np.asarray(inds, dtype=int)]
        return dest

    def set_value(self, name: str, src: np.ndarray) -> None:
        self.set_value_at_indices(name, np.arange(self._var(name).value.size), src)

    def set_value_at_indices(self, name: str, inds: np.ndarray, src: np.ndarray) -> None:
        """Set an input.

        - ``atmosphere_water__precipitation_leq-volume_flux`` (m s-1, at least 0), on the precipitation gages the met
          model reads: the gage's rain, constant over each following update, until set again. NaN gives the gage back
          its own series. Every subbasin reading the gage takes it as its met method says (its own gage, or a weight).
        - ``boundary_water__volume_flow_rate`` (m3 s-1), on the flow gages that sources (gage flow) read: the flow a
          source adds, held the same way.
        - ``channel_water__diversion_demand_volume_flow_rate`` (m3 s-1), on the flow gages that specified diversions
          read: the flow a diversion asks for, held the same way. HEC-HMS caps a diversion at the element's inflow;
          ``channel_water__diversion_volume_flow_rate`` gives what it took. A flow gage that both a source and a
          specified diversion read is one series, on both grids: setting it through either name sets both.
        - ``atmosphere_bottom_air__temperature`` (degC), on the temperature gages the met model's subbasins read
          (its "Gage" air temperature method): the air temperature, held the same way. It drives temperature-index
          snowmelt and the ET methods computed from temperature (Hamon).
        - ``land_surface_water__potential_evapotranspiration_volume_flux`` (m s-1, at least 0), on the ET gages the
          met model's subbasins read (its "Specified ET" method): the potential ET, held the same way.
        - Subbasin states (``soil_water__depth``, ``groundwater_layer~first_water__depth``,
          ``groundwater_layer~second_water__depth``, ``land_vegetation_canopy_water__depth``,
          ``land_surface_depression_water__depth``; m, at least 0): written into the saved state the next update
          starts from, once. They can be set after the first update. Before it they read NaN
          (no state saved yet), and setting NaN back is taken as the nothing it changes. In a subbasin with elevation
          bands (temperature-index snow), every band's store is set to the value.
        """
        self._check_open()
        if name not in self._inputs:
            raise KeyError(f"{name!r} isn't an input; inputs are {self._inputs}")
        inds = np.atleast_1d(np.asarray(inds, dtype=int))
        src = np.broadcast_to(np.asarray(src, dtype=np.float64), inds.shape)
        var = self._vars[name]
        if name in (INPUT_RAIN, INPUT_FLOW, INPUT_DEMAND, INPUT_TEMP, INPUT_PET):
            if np.any(~np.isnan(src) & ~np.isfinite(src)):
                raise ValueError(f"{name}: values must be finite, or NaN for the gage's own")
            if name in (INPUT_RAIN, INPUT_PET) and np.any(src < 0):
                raise ValueError(f"{name}: must be at least 0 (NaN for the gage's own)")
            if name == INPUT_TEMP and np.any(src < -273.15):
                raise ValueError(f"{name}: below absolute zero")
            var.value[inds] = src
            if name in (INPUT_FLOW, INPUT_DEMAND) and self._shared:  # a gage on both flow grids: one series
                other = self._vars[INPUT_DEMAND if name == INPUT_FLOW else INPUT_FLOW].value
                for i, j in self._shared:
                    here, there = (i, j) if name == INPUT_FLOW else (j, i)
                    other[there] = var.value[here]
            return
        if self._state is None:
            # no saved state to write into before the first update; a state equal to its value now changes
            # nothing, and is taken as that, so what get_value gives can be set back
            if np.array_equal(src, var.value[inds], equal_nan=True):
                return
            raise RuntimeError(f"{name}: states can be set after the first update, from the state it saved")
        if not np.all(np.isfinite(src)) or np.any(src < 0):
            raise ValueError(f"{name}: states must be finite and at least 0")
        for i, v in zip(inds, src):
            self._pending[(name, int(i))] = float(v) * 1000.0  # HEC-HMS keeps states in mm
            var.value[i] = v

    # ----------------------------------------------------------------- grids
    def _grid(self, grid: int) -> _Grid:
        return self._grids[grid]

    def get_grid_type(self, grid: int) -> str:
        self._grid(grid)
        return "points"

    def get_grid_rank(self, grid: int) -> int:
        return 2

    def get_grid_size(self, grid: int) -> int:
        return len(self._grid(grid).ids)

    def get_grid_node_count(self, grid: int) -> int:
        return len(self._grid(grid).ids)

    def get_grid_x(self, grid: int, x: np.ndarray) -> np.ndarray:
        x[:] = self._grid(grid).x
        return x

    def get_grid_y(self, grid: int, y: np.ndarray) -> np.ndarray:
        y[:] = self._grid(grid).y
        return y

    def get_grid_z(self, grid: int, z: np.ndarray) -> np.ndarray:
        raise NotImplementedError("grids are 2D (x, y)")

    def get_grid_shape(self, grid: int, shape: np.ndarray) -> np.ndarray:
        raise NotImplementedError("no structured grids")

    def get_grid_spacing(self, grid: int, spacing: np.ndarray) -> np.ndarray:
        raise NotImplementedError("no uniform rectilinear grids")

    def get_grid_origin(self, grid: int, origin: np.ndarray) -> np.ndarray:
        raise NotImplementedError("no uniform rectilinear grids")

    def get_grid_edge_count(self, grid: int) -> int:
        raise NotImplementedError("points grids have no edges")

    def get_grid_face_count(self, grid: int) -> int:
        raise NotImplementedError("points grids have no faces")

    def get_grid_edge_nodes(self, grid: int, edge_nodes: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no edges")

    def get_grid_face_edges(self, grid: int, face_edges: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")

    def get_grid_face_nodes(self, grid: int, face_nodes: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")

    def get_grid_nodes_per_face(self, grid: int, nodes_per_face: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")
