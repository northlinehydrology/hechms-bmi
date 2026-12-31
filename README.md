# hechms-bmi

[![PyPI](https://img.shields.io/pypi/v/hechms-bmi)](https://pypi.org/project/hechms-bmi/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25065253.svg)](https://doi.org/10.5281/zenodo.25065253)
[![test](https://github.com/northlinehydrology/hechms-bmi/actions/workflows/test.yml/badge.svg)](https://github.com/northlinehydrology/hechms-bmi/actions/workflows/test.yml)
[![nightly](https://github.com/northlinehydrology/hechms-bmi/actions/workflows/nightly.yml/badge.svg)](https://github.com/northlinehydrology/hechms-bmi/actions/workflows/nightly.yml)

A Basic Model Interface ([BMI 2.0](https://bmi.readthedocs.io), CSDMS) for HEC-HMS, HEC's hydrologic model. It steps HEC's own program one window at a time (a day, for a coupled basin model) through HEC-HMS's own
saved states, so a driver can run HEC-HMS beside other models.

**hechms-bmi is not affiliated with or endorsed by the U.S. Army Corps of Engineers or its Hydrologic Engineering
Center (HEC).** It is named for HEC-HMS so that people looking for that model can find it, and it will be renamed
if HEC asks. It contains no HEC software: you install HEC-HMS yourself, under HEC's terms. It uses HEC-HMS only
through HEC's published scripting interface and the project files HEC-HMS reads and writes; it does not decompile
or modify HEC-HMS.

**Status:** 0.6.1, released 2026-12-27 ([PyPI](https://pypi.org/project/hechms-bmi/), [Zenodo](https://doi.org/10.5281/zenodo.25065253)); alpha, expect changes. Tested on HEC-HMS 4.14's macOS build on Apple silicon, and its Linux build in Docker
and natively on Linux (COMPATIBILITY.md). Passes CSDMS's BMI conformance tests (bmi-tester).

```python
import numpy as np
from hechms_bmi import HecHmsBmi

m = HecHmsBmi()
m.initialize("tifton.toml")       # the project, the run, HEC-HMS's install, a daily time step (docs/bmi.md)
gages = m.object_ids(m.get_var_grid("atmosphere_water__precipitation_leq-volume_flux"))   # ["Gage 38"]
m.set_value("atmosphere_water__precipitation_leq-volume_flux", np.array([0.01 / 86400]))  # 10 mm over the day
m.update()                        # one day of HEC's own HEC-HMS, from the state it saved last
q = m.get_value_ptr("element_water~outgoing__volume_flow_rate")       # each element's outflow, m3 s-1
# m per subbasin, over the update: water leaving the lowest groundwater layer
recharge = m.get_value_ptr("soil_water_sat-zone_top__last-update_time_integral_of_recharge_volume_flux")
hourly = m.series("Station I")    # the day's hourly flow as HEC-HMS computed it: times (s), values (m3 s-1), volume
m.save_state("saved/day1")        # load_state in a new model continues the run bit for bit
m.finalize()
```

```toml
# tifton.toml
project = "tifton/tifton.hms"
run = "1970 simulation"
hms = "/Applications/HEC-HMS-4.14.app"
time_step = 86400
```

## Why

HEC-HMS is the rainfall-runoff model U.S. agencies and consultants use for watersheds: losses, transforms, baseflow,
channel routing, reservoirs and diversions. A coupled basin model needs it to take inputs each day (rain, an
inflow, a withdrawal) and hand back each element's flow and each subbasin's water stores. HEC-HMS has no library to
call: a simulation run goes from its start to its end. So this wrapper runs it in windows, each starting from the
state HEC-HMS saved at the end of the one before.

## What the tests found

Runs stepped through `HecHmsBmi`, a day at a time, give what one unbroken HEC-HMS run gives: every output variable,
after every update (`scripts/bmi_check.py`, `docs/restart-tests.md`):

| HEC sample | Updates | Through the BMI against one unbroken run |
|---|---|---|
| Tifton | 180 daily | every flow, store and depth identical at every update |
| River Bend | 365 daily | subbasins, reach and junction identical; reservoir outflow, elevation and storage within 5e-15 relative |
| Tenk | 5 daily | flows identical or within 7e-15 m3 s-1; depths identical |
| Castro | 7 hourly | identical but one baseflow, within 3e-18 m3 s-1 |
| Tifton with snow (Hamon ET, or ET from a gage) | 90 daily, Jan-Mar 1970 | bit-identical until the pack melts, then within 3e-15 relative: snowpack, flows, stores and depths; air temperature and potential ET identical; the pack's balance closes every update to 7e-17 m |

Outflow volumes agree to 3e-14 relative or better; the reference there is a difference of the unbroken run's
cumulative volumes, which rounds. Inputs reach HEC-HMS exactly as set (`tests/test_bmi.py`): 10 mm on a gage over a
day gave the subbasin 10 mm, a source set to 2 m3 s-1 added 2 m3 s-1, and a diversion set to 0.1 m3 s-1 took it.

A run saved with `save_state` and continued in a new process with `load_state` is the run that never stopped, bit
for bit, on Tifton, River Bend, Tenk, Castro, Tifton with snow and the Saline-Raisin study's Upper Saline model (up
to 956,700 values compared; `scripts/series_restart_check.py`, `docs/restart-tests.md`). Each update's `series` is
HEC-HMS's own hydrograph: joined, it is the unbroken run's, and HEC-HMS's volume over the update is the trapezoid of
its points to 7e-16.

Restarts through HEC-HMS's saved states match an unbroken run exactly or to the last bit of a double
(`docs/restart-tests.md`):

| HEC sample | Elements and methods | Windows | Daily (or hourly) chain against one run |
|---|---|---|---|
| Tifton | soil moisture accounting, Clark, linear-reservoir baseflow | 180 daily, Jan-Jun 1970 | **every flow, store and flux identical** (121,000 hourly values in 28 series); final state identical |
| Tenk | gridded rain (HRAP), ModClark, initial and constant loss, recession baseflow, Modified Puls, Lag; 4 subbasins, 5 reaches | 5 daily | flows within 2e-12 cfs (1e-15 relative); 94% bit-identical |
| Castro | Snyder, initial and constant loss, recession baseflow, Muskingum, Modified Puls; 4 subbasins, 2 reaches | 7 hourly, through a flood | flows within 1e-16 cfs; 97% bit-identical |
| River Bend | reservoir with a pump, deficit and constant loss, SCS unit hydrograph, Muskingum | 365 daily, 1951 | subbasins, reach and pump identical; reservoir outflow within 1e-11 cfs, elevation within 3e-13 ft; final state identical |
| Tifton with snow (`scripts/snow_sample.py`) | temperature-index snow in two elevation bands, a temperature gage, Hamon ET; an invented winter | 180 daily, Jan-Jun 1970 | bit-identical through the snowpack's build-up; once it melts, SWE within 2e-15 in and flows within 3e-13 cfs (2e-16 relative); final state 2 lines differ by one bit |

The only differences are single-bit ones in a few routing, recession-baseflow and reservoir states that HEC-HMS
recomputes when it starts from a state, and they don't grow. One HEC-HMS defect turned up: a state saved with a
reservoir pump that hasn't switched can't be read back; the wrapper drops the offending line, and the year's chain
then matches (`docs/hechms-notes.md`). Every input a coupling would set was found and checked by experiment
(`docs/hechms-notes.md`): precipitation, air temperature and ET gages, gage-driven sources and specified-flow
diversions read from a DSS file the wrapper writes before each window, and subbasin states (soil, groundwater, canopy) set by editing the
saved state file. A window that runs out of gage data or uses a storm method that scales to the run's length is not
safe; the notes say which.

## The BMI

The wrapper exposes the project as built (`docs/bmi.md`). It adds no elements and changes no methods; a coupling
that needs a source, a diversion or a gage the project lacks builds it into the project first.

- **Inputs** are the time series the run already reads: rain, air temperature and potential ET on each gage its met
  model uses, the flow a source adds on each flow gage its sources read, and the flow a specified diversion asks for
  on each flow gage its diversions read, held constant over each update until set again. Air temperature drives
  temperature-index snowmelt and Hamon ET. Soil moisture accounting's stores (soil, groundwater layers, canopy,
  surface) can be set in the saved state.
- **Outputs** are what the run writes: each element's flow and outflow volume; each subbasin's baseflow, direct
  runoff, stores, snowpack (water equivalent, liquid water, cold content, snow cover), air temperature, and rain,
  losses, infiltration, ET, percolation, rain and snowmelt reaching the ground, and aquifer recharge over the update;
  each groundwater layer's percolation, lateral outflow and baseflow;
  reservoir elevation and storage; diversion flows. All in SI, but temperature in degC.
- **Series over an update,** beside the BMI: `series(element, param)` gives HEC-HMS's own points inside the last
  update (an outlet's hourly flow over a day, say), unresampled, in SI, and for flow the volume HEC-HMS integrated.
- **Warm starts with other parameters:** `load_state(folder, parameters="own")` starts a model whose basin parameters
  differ from the saved run's, as a calibration's members do (`docs/bmi.md`).
- **Saving and restarting:** `save_state(folder)` saves the run where it stands; `load_state(folder)` in a model
  initialized afresh continues it, bit for bit as the run that never stopped.
- **Refused:** runs a window would get wrong, where the met model spreads a storm total over the period computed.
  A window with an `ERROR` in HEC-HMS's log stops the model.

### Standard names

Variable names follow the CSDMS Standard Names rules. The registry was last updated in 2016, so 51 of the 56 names
are new, built by those rules; 5 are on it. `docs/standard-names.md` lists each name with its status, the closest
registry name and the HEC-HMS series it comes from, and `tests/test_standard_names.py` holds it to the code.

## How it works

1. **One HEC-HMS session.** HEC-HMS is Java with a Jython scripting interface (`hms.Hms -s script.py`). Its JVM
   takes about 10 s to start under Rosetta, far longer than a day's compute, so the wrapper starts it once and keeps
   it: `jython/session.py` takes commands on stdin: open a project, compute a run, close it; read and write DSS
   records with HEC's Java DSS library (`engine.py`).
2. **Each window.** The wrapper sets the control's start and end, the run's start state (the one saved by the last
   window) and save state (at this window's end), and a DSS file of its own (`project.py`). Inputs set through the
   BMI are written as DSS series that the project's gages then read.
3. **Read.** Each element's results at the window's end, and over the window, come from the DSS file HEC-HMS wrote;
   precipitation and evapotranspiration from the met model's own DSS file.

## Running HEC-HMS headless

HEC ships HEC-HMS 4.14 for Windows, macOS and Linux, each with its own Java runtime
([HEC's downloads](https://github.com/HydrologicEngineeringCenter/hec-downloads/releases)). Three ways were open on a
Mac with Apple silicon; the first is used:

- **HEC's macOS build, natively.** Its Java runtime and native libraries are x86-64, so macOS runs them through
  Rosetta, with no container. It runs headless with `-Djava.awt.headless=true` and no display. Simplest: nothing
  but HEC-HMS itself.
- **HEC's Linux build in an x86-64 container** (as hecras-bmi runs HEC-RAS), `runner="docker"`. Works in
  `ubuntu:22.04` (HEC-HMS 4.14's libraries need glibc 2.29, newer than `rockylinux:8`'s), and a Tifton window gave
  results and a state bit-identical to the macOS build's. Its launcher `hec-hms.sh` insists on a display or Xvfb;
  the wrapper calls Java directly instead. The container's start adds about 10 s, once per session.
- **HEC's Linux build natively** on Linux x86-64, the same way. Tested each night in CI (below).

The engine can also be used alone:

```python
from hechms_bmi.engine import Engine
from hechms_bmi.project import Project

with Engine("/Applications/HEC-HMS-4.14.app") as hms:    # or the Linux folder holding hms.jar
    prj = Project.find("tifton")
    prj.set_window("1970 simulation", start, end)
    prj.set_states("1970 simulation", start_state="w0", save_state="w1", save_at=end, dss_file="w1.dss")
    hms.compute(prj.hms, "1970 simulation")
    flow = hms.read(prj.folder / "w1.dss", ["//Station I/FLOW//1Hour/RUN:1970 simulation/"])
```

`read` and `write` take series of any length (14 years of hourly values is routine): their values go between Python
and HEC-HMS through a file in a temporary folder the engine keeps for its session, not through the session's pipe.
For long reads, `hms.read(dss, paths, arrays=True)` gives numpy arrays (int64 times, float64 values with NaN where
missing) instead of lists, in about a fifth of the memory: a 14-year hourly study's 475 result series (57.6 million
values) took 0.95 GB as arrays and 4.5 GB as lists.

## Install

```bash
pip install hechms-bmi
```

## Requirements

- Python 3.11 or later.
- **HEC-HMS 4.14**, installed under HEC's terms: the macOS app, or the Linux build. Docker for the Linux build
  elsewhere.

## Tests

```bash
uv sync
uv run pytest                     # project files; HEC-HMS tests where HEC-HMS and its samples are present
uv run python scripts/bmi_check.py tifton castro tenk river_bend
uv run python scripts/restart_test.py tifton castro tenk river_bend
uv run python scripts/series_restart_check.py tifton river_bend tenk castro tifton_snow
uv run python tools/bmi_conformance.py tifton    # CSDMS's BMI conformance tests (bmi-tester), every stage
uv run python scripts/read_source.py
uv run python scripts/probe_keywords.py
```

Tests that run HEC-HMS need it (`HECHMS_HOME`, default `work/hms/HEC-HMS-4.14.app`) and HEC's sample projects,
unpacked from the `samples.zip` that ships with HEC-HMS (`HECHMS_SAMPLES`, default `work/samples/samples`); without
them they are skipped. Neither is in this repository.

CI runs the tests that need no HEC-HMS on Linux, macOS and Windows on every push. Each night it also downloads
HEC-HMS 4.14's Linux build from HEC's release and runs, natively on Linux, the whole suite and CSDMS's BMI
conformance tests (bmi-tester, every stage, with its unit checks) on HEC's Tifton sample. bmi-tester's
`tools/bmi_conformance.py` runs on any sample whose run can be stepped (Castro's runs read a total-storm gage, which
the wrapper refuses).

## Layout

- `src/hechms_bmi/`: `bmi.py` (`HecHmsBmi`), `engine.py` (the HEC-HMS session), `jython/session.py` (the script
  that runs inside HEC-HMS), `project.py` (HEC-HMS's text files: control, run, gages, states).
- `scripts/`: the BMI against unbroken runs (`bmi_check.py`), the restart tests (`restart_test.py`), series over
  updates and runs saved and continued in a new process (`series_restart_check.py`), where each input
  is read (`read_source.py`), which spellings HEC-HMS takes in its files (`probe_keywords.py`), and groundwater
  layer 2 as a pass-through to a groundwater model (`gw_pass_through.py`).
- `docs/`: the BMI (`bmi.md`), its variables' standard names (`standard-names.md`), HEC-HMS notes (`hechms-notes.md`), and the restart tests (`restart-tests.md`).

## License

BSD 3-Clause (LICENSE). HEC-HMS itself is HEC's, under HEC's terms.
