# HEC-HMS behavior the wrapper relies on

HEC-HMS is closed source, and HEC's terms of use forbid decompiling or reverse engineering it. These notes come
from HEC's manual and javadoc, and from experiments: files written in, what HEC-HMS wrote back or computed. Each
says how it was found and which script or test shows it. Found on HEC-HMS 4.14 (macOS build, Dec 9, 2026). A new
HEC-HMS version is supported only after these are checked again (COMPATIBILITY.md).

## Running

- **Headless.** `java -Djava.awt.headless=true -cp hms.jar:lib/* hms.Hms -s script.py` runs a Jython script inside
  HEC-HMS's JVM with no display (macOS build, under Rosetta). The Linux build's `hec-hms.sh` refuses to start
  without `DISPLAY` or a running Xvfb, so the wrapper calls Java directly there too.
- **Native libraries.** The macOS build needs `DYLD_FALLBACK_LIBRARY_PATH` and `-Djava.library.path` at
  `Contents/Frameworks` (DSS, GDAL, HDF5), as the app's `Info.plist` sets them; `GDAL_DATA` and `PROJ_LIB` at
  `Contents/Resources/bin`.
- **Cost.** Starting the JVM takes about 10 s under Rosetta. Opening a project takes about 0.6 s; a compute has about
  2 s of fixed cost besides the simulation (Tifton: 6 to 20 s for six months, 2.5 s for a day). So the wrapper keeps one
  session and opens, computes and closes the project in it each window.
- **The API.** HEC documents two scripting surfaces: `hms.model.JythonHms` (OpenProject, Compute/ComputeRun,
  OpenBasinModel, SaveBasinModel(As), SetTimeWindow, Exit and others) and `hms.model.Project` (`open`,
  `computeRun`, `closeProject`, `saveAll`), both in HEC's javadoc. The session uses `Project` and HEC's Java DSS
  library (`hec.heclib.dss.HecDss`, `hec.io.TimeSeriesContainer`). Every other internal class is obfuscated and
  is not used.
- **Re-reading files.** A project opened again sees every file as it is on disk then: a rewritten control, run,
  gage, DSS input or state file takes effect at the next compute in the same session (`scripts/read_source.py`,
  `two_days` and `gage_dss`).
- **HEC-HMS rewrites some files.** A compute rewrites the run file (its execution time; spellings normalized) and
  may rewrite the basin file in its own layout (blank lines between groups, coordinates as doubles). Edits find
  properties by block and key, never by line position.

## Saved states

- **Keywords.** A run saves a state with `Save State Type: At Specified Time`, `Save State Name: <name>`,
  `Save State Date: 1 March 1970`, `Save State Time: 01:00`, and starts from one with `Start State Name: <name>`.
  HEC's manual names the options as the interface shows them, not as the file spells them; these were found by
  writing candidates and reading what HEC-HMS kept (`scripts/probe_keywords.py`):
  - `Start State Name` started from the state (soil storage 7.30 in on 2 January, against the basin's initial
    7.20); `Start State` and `Start States` were dropped and ignored.
  - Any save type given with a date and time (`Specified`, `End`, `At End of Run`) was rewritten as
    `At Specified Time`. Without a date, `End` and `End of Run` were dropped and no state was saved.
- **Save time.** It must fall a whole number of time steps after the run's start, and after it: a save at the start
  itself is refused (`ERROR 15309`) and the run does not compute.
- **Files.** `basinStates/<name>.state`, plain text, one block per element, every value printed as Java prints a
  double (round-trips exactly); `basinStates/<project>.stateIndex` lists them. Values are in HEC-HMS's internal
  units (mm, m3/s, m): Tifton's soil storage of 7.00 in is `Soil Storage: 177.68` in the state file.
- **What a state holds,** by method (from the samples' state files):
  - soil moisture accounting: canopy and surface storage, soil storage, each groundwater layer's storage;
  - Clark and SCS transforms: the queued runoff (`Residual Runoff`, one value per step of the unit hydrograph);
    ModClark: each grid cell's lag table;
  - initial and constant loss: the remaining initial loss (per grid cell for gridded subbasins); deficit and
    constant: the moisture deficit;
  - linear-reservoir baseflow: each layer's routing steps' outflow; recession baseflow: the current baseflow
    (`Initial Baseflow`);
  - Muskingum and Modified Puls reaches: each subreach's outflow and loss;
  - reservoirs: elevation, and each pump's on/off state and when it last switched.
- **Start time.** A state saved at another time can start a run; HEC-HMS warns (`WARNING 15258`, `15311`) and
  uses it. The wrapper always starts a window at the time its state was saved.
- **A state HEC-HMS can't read back.** For a reservoir pump that has not switched, HEC-HMS writes
  `State Change Time: null`, and a run started from that state is aborted with no message but
  `WARNING 15303: Aborted run` (River Bend, "Minimum Facility + Pump", 2 January 1951). Dropping that one line lets
  it run (`Project.repair_state`; `End Baseflow` written without a colon for subbasins with no baseflow did not
  matter). The run then matches an unbroken one: River Bend's 365 daily windows, with the line dropped from 129
  states, gave the year's pump flow bit for bit (`docs/restart-tests.md`).
- **Setting a state.** Editing a value in the state file before a window sets it: soil storage halved in the file
  gave 3.4977 in in the next window's first hour, against 6.9954 in from the state as saved
  (`scripts/read_source.py`, `state`).

## Where inputs are read

Each tested by changing one input in one place and running (`scripts/read_source.py`, HEC's Tifton sample over
1-5 March 1970 with a source and a diversion added at its outlet):

- **Precipitation gages are read from their DSS record at each compute.** Doubling the gage's record
  (`/ARS/000038/PRECIP-CUM//15MIN/OBS/` in `tifton.dss`) between two computes of one session doubled the subbasin's
  rain (1.00 to 2.00 in). The met model's own DSS file (`Tifton_Hyetograph.dss`, written by the first compute) is
  output, not a cache that is read back.
- **A gage can point at the wrapper's own DSS file.** With gage 38's `Filename` and `Pathname` set to a series the
  wrapper wrote (`/BMI/74006/PRECIP-INC//1HOUR/INPUT/`, inches, `PER-CUM`, 0.1 in an hour for six hours), the
  subbasin's rain was exactly 0.6 in.
- **Sources.** A source element reads a flow gage with `Flow Method: GAGE_FLOW` and `Flow Gage: <gage>` (the
  manual's "Discharge Gage"; `Flow Method: CONSTANT_FLOW` with `Constant Flow:` for the constant method). A gage
  in the wrapper's DSS at 100 cfs added exactly 100 cfs at the junction for every hour (9,700 cfs-hours over 97).
- **Diversions.** `Flow Diverter: Specified` with `Flow Gage: <gage>` (the manual's "Specified Flow Divert"; the
  spelling `Specified Flow` is refused). A gage at 5 cfs took exactly 5 cfs every hour (485 cfs-hours). HEC-HMS caps
  a diversion at the element's inflow and warns (`WARNING 42803`).
- **Between windows.** A source gage rewritten from 100 to 200 cfs between two windows of one session gave 100 cfs in
  the first and 200 in the second.
- **Writing DSS.** HEC's Java DSS library stores a series in single precision unless told otherwise; the session
  stores doubles (`setStoreAsDoubles`), so what is read back is what HEC-HMS takes (`tests/test_engine.py`).
- **Not tested yet:** gridded precipitation written per window (Tenk reads HRAP grids from `hrap.dss`), temperature
  and other met gages (snow), evapotranspiration inputs, reservoir specified releases, observed flow at junctions.

## Results

- **Where.** Element results go to the run's DSS file (`DSS File:` in the run), path `//<element>/<parameter>/<block
  date>/<interval>/RUN:<run name>/`. Precipitation and reference ET for subbasins on gage methods go to the met
  model's own DSS file (`<met file>.dss`, F part `MET:<met name>`); gridded subbasins write theirs to the run's.
- **Precision.** Results are doubles.
- **Cumulative series** (`FLOW-CUMULATIVE`, `PRECIP-CUM`, `PRECIP-LOSS-CUM` ...) start again from 0 in each window.
- **Units.** As the project's unit system (Tifton, Castro, Tenk: English: CFS, IN, AC-FT); the wrapper converts.

## Methods that can't be windowed

- **Storm totals spread over the run.** A met model whose gages are "Total Storm" gages (Castro's Proctor and
  Sidney schools) spreads each gage's depth over whatever period is computed, so a window receives the whole storm.
  The same is expected of the design-storm methods (frequency storm, SCS storm, HMR 52) [not tested]. The BMI will
  refuse them; time-series gages, gridded and specified hyetographs window correctly.
- **No data in a window.** A window in which a recording gage has no valid value at all is an error in HEC-HMS
  (`ERROR 10308`), but the compute goes on and writes values near 1e38 into results and states (Castro after
  10:00, where its gage ends). HEC-HMS sets single missing values to zero when the met model allows it, so this is
  only a window wholly outside the data. The BMI will check its log for errors after each window.
