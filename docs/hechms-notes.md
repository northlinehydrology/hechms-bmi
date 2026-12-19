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
- **HEC-DSS prints through its own buffer.** HEC's native DSS library writes its messages (`-----DSS--- zwrite
  ...`, one per block written or read: a 14-year hourly series is 168 monthly blocks) to stdout through the C
  library's buffer, which goes out when it fills, not at line ends. Whatever the JVM prints meanwhile, the session's
  answers included, can land in the middle of one of its lines: `... zwrite  Han@@HECHMS_BMI {"ok": true}`, then
  `dle 117;  Version 1: ...` on the next. So the engine looks for its marker anywhere in a line. Up to 0.2.0 it
  looked only at the start of a line, missed such an answer and waited for ever at 0 % CPU (a 2013-2026 hourly study,
  Dec 11, 2026; `tests/test_engine.py`, `test_long_writes_answer`).
- **Long series go through a file.** HEC-HMS's Jython builds a JSON answer as Python objects and then one string:
  twenty 14-year hourly series (2.5 million values) in one read ran a 512 MB heap out of memory in `json`'s
  `_iterencode`. The session moves a series' times and values through a binary file in the engine's temporary
  folder instead, copied to and from Java's own arrays with `java.nio`, one series at a time, so a read needs no more
  heap than its longest series (`test_long_reads_fit_a_small_heap`). The commands themselves stay short JSON lines.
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
- **Reading a whole series trims missing ends.** `HecDss.get(path, True)` (the D part blank: every block) returns a
  series from its first value present to its last; missing values inside it come back as missing.
- **Air temperature and ET gages** are read the same way, at each compute, from the series a gage points at
  ("Snow, temperature and ET" below).
- **Not tested yet:** gridded precipitation written per window (Tenk reads HRAP grids from `hrap.dss`), gridded
  temperature, other met gages (wind, radiation, dew point, pressure), reservoir specified releases, observed flow at
  junctions.

## Snow, temperature and ET (Dec 10, 2026)

None of HEC's samples has snow, so these were found on copies of Tifton: candidate spellings written into its basin
and met files, and what HEC-HMS kept, saved back (`SaveBasinModelAs` for the basin model; a compute rewrites the met
model in its own layout and drops what it doesn't know) or said in its log. `scripts/snow_sample.py` builds the
project the tests use from them.

- **Snow is in the basin model, on the subbasin.** Temperature-index snowmelt is a block in the subbasin:
  `Begin Snow: Temperature Index` ... `End Snow:` (`Gridded Temperature Index` for gridded subbasins;
  `TEMPERATURE_INDEX` and `Snow: Temperature Index` were dropped). The met model's own `Snowmelt Method` stays
  `None`. HEC-HMS kept every key the Truckee River model (HEC-HMS 4.13, gridded) uses: `Base Temperature`,
  `Snow vs Rain Temperature`, `Dry Melt Rain Rate Limit`, `Cold Content ATI Snow Rate Limit`,
  `Cold Content ATI Decay Factor`, `Melt Rate ATI Decay Factor`, `Tree Line Elevation`, `Interception Capacity`,
  `Liquid Water Holding Capacity`, `Ground Melt Method: Fixed Value`, `Ground Melt Rate`,
  `Dry Melt Rate Method` (`ATI Function` with a table, or `Fixed Value` with `Dry Melt Rate`),
  `Wet Melt Method: Fixed Value`, `Rain Melt Rate`, and `Lapse Rate`.
- **Elevation bands.** A subbasin without bands is refused (`ERROR 21401: No elevation bands are set`,
  `ERROR 21414: Band area does not equal 100%`). A band is `Elevation Band: <name>` ... `End Elevation Band:`,
  holding `Band Elevation`, `Percent of Subbasin`, and its starting pack: `Snow Water Equivalent`,
  `Initial Cold Content`, `Liquid Water Content`, `Cold Content ATI`, `Melt Rate ATI` (and
  `Cumulative Interception`). A starting cold content with a cold content ATI of 28 F gave
  `ERROR 21059: Invalid cold content`; the sample starts both bands at zero cold content.
- **Air temperature from a gage.** The met model's `Air Temperature Method: Gage` (`Specified Thermograph`,
  `Thermograph`, `Specified Average` and others were dropped to `None`), with an empty
  `Air Temperature Method Parameters: Gage` block, and in each subbasin
  `Begin Air Temperature: Gage` / `Lapse Rate Method: None` / `End Lapse Rate Method:` /
  `Temperature Gage Name: <gage>` / `End Air Temperature:`. The gage is `Gage Type: Temperature`; HEC-HMS refuses
  any other type (`ERROR 24301: Temperature gage ... does not exist`). `Gage:` inside the block is read as the
  subbasin's precipitation gage (a temperature gage there aborts the run with a `NullPointerException` and
  `ERROR 20601`). A series in `DEG F`, `INST-VAL`, hourly, was read in an English project.
- **ET.** `Evapotranspiration Method: Hamon`, with `Begin ET: Hamon` / `Hamon Coefficient: 0.0065` / `End ET:` in each
  subbasin, computes ET from the air temperature method; it needs the subbasin's `Latitude Degrees` and
  `Longitude Degrees` in the basin model (`ERROR 23755`, `23757` without them). An ET gage is
  `Evapotranspiration Method: Specified ET` (case doesn't matter; `Specified Evapotranspiration`, the manual's name,
  is dropped to `No Evapotranspiration`), with `Begin ET: Specified ET` / `ET Gage: <gage>` / `End ET:` in each
  subbasin and `Gage Type: Evapotranspiration`. A series of 0.004 in an hour (`IN`, `PER-CUM`) gave exactly 0.004 in
  of potential ET each hour.
- **With snow, a subbasin is computed band by band.** Results are written for each band (element
  `<subbasin>-Band 1`, ...) and for the subbasin, area-weighted. The subbasin writes `SWE`, `LIQUID WATER`,
  `COLD CONTENT` (in, negative), `ATI-COLD`, `ATI-MELT` (DEGF-DAY), `SNOW COVERED AREA PERCENT`,
  `TEMPERATURE-AIR` (`PER-AVER`), and `PRECIP-LWASS`: the liquid water reaching the ground, rain on bare ground and
  what drains from the pack. There is no separate melt series. `SWE` is the pack's frozen water only; `LIQUID WATER`
  is held apart from it. In every hour of Tifton's six months with snow, `EXCESS-CANOPY` (what leaves the canopy) less
  `PRECIP-LWASS` equalled the change in `SWE` plus `LIQUID WATER` to 1.8e-15 in; against `SWE` alone it was off by up
  to 0.04 in in an hour (`scripts/bmi_check.py` checks it every update).
- **What a state holds with snow.** Each band is a section of the subbasin's state (`Elevation Band: Band 1` ...
  `End Band: Band 1`) with its own canopy, surface and soil moisture accounting stores, and its pack:
  `Snow Pack: Temperature Index` with `Interception`, `Cold Content`, `Cold Content ATI`, `Liquid Water`,
  `Melt Rate ATI` and `SWE` (mm), closed by `End Snow Pack;` (HEC-HMS's semicolon). The transform's queue and the
  baseflow stay at the subbasin. Setting a soil moisture store with bands means setting it in every band.

## Groundwater layers (Dec 18, 2026)

Found on copies of Tifton, six months, soil moisture accounting with two groundwater layers and a linear reservoir
baseflow for each (`scripts/gw_pass_through.py`).

- **What a subbasin writes.** With soil moisture accounting, every subbasin writes, per step: `PERC-SOIL` (soil to
  layer 1), `PERC-GW-1` (layer 1 to layer 2), `PERC-GW-2` (out of layer 2, leaving HEC-HMS), `OUTFLOW-GW-1` and
  `OUTFLOW-GW-2` (each layer's lateral outflow, into its baseflow reservoir), all `PER-CUM`; `STORAGE-GW-1` and
  `STORAGE-GW-2` (`INST-VAL`); and `FLOW-BASE-1`, `FLOW-BASE-2` (each layer's linear reservoir) beside `FLOW-BASE`.
  `PERC-GW-2` and `AQUIFER RECHARGE` are the same series, value for value.
- **Each layer closes.** Over the six months, a layer's storage change is its inflow less its percolation and
  outflow to within 2e-16 in (layer 1: `PERC-SOIL`; layer 2: `PERC-GW-1`). Period series start one step after the
  run's start (a value at the start is the step before's, and isn't written); instantaneous ones at the start.
- **No `ET-SOIL`.** HEC-HMS 4.14 wrote no `ET-SOIL` on Tifton, with its simple canopy or with `Canopy: None`. The
  soil's ET is in `ET-CANOPY`: over the six months, `ET-CANOPY` (18.7267 in) is the canopy's own balance
  (`PRECIP-INC` less `EXCESS-CANOPY` less the change in `STORAGE-CANOPY`: 6.7415 in) plus the soil's (`INFILTRATION`
  less `PERC-SOIL` less the change in `STORAGE-SOIL`: 11.9851 in), to the last digit. The wrapper still maps
  `ET-SOIL` for a project that writes it.
- **Limits on a layer's parameters.** In an English project HEC-HMS 4.14 refuses a layer 2 maximum percolation
  above 19.68 in/hr (500 mm/hr; `ERROR 42003`), a storage above 59.05 in (1500 mm; `ERROR 42001`) and a routing
  coefficient above 10000 hr (`ERROR 42005`). A storage of 0 is refused too (`WARNING 42014`, no percolation or
  outflow computed for the layer, then `ERROR 41864`). A baseflow method with fewer layers than soil moisture
  accounting has is refused (`ERROR 41866`), so layer 2 keeps a linear reservoir.
- **Layer 2 as a pass-through.** Set to percolate at 19.68 in/hr with a 10000 hr routing coefficient, empty at the
  start, layer 2 is accepted with no warning and passes on what layer 1 percolates into it:

  | Layer 2 storage | `PERC-GW-1` (in) | `PERC-GW-2` (in) | `OUTFLOW-GW-2` (in) | Share to the aquifer | `FLOW-BASE-2` max (cfs) |
  |---|---|---|---|---|---|
  | HEC's Tifton (24 in, no deep percolation, 500 hr) | 0.8040 | 0 | 1.214 | 0 | 20 |
  | 24 in | 0.8080 | 0.8079 | 9.9e-05 | 0.99988 | 1.1e-03 |
  | 5 in | 0.8080 | 0.8080 | 3.0e-05 | 0.99996 | 3.3e-04 |
  | 1 in | 0.8078 | 0.8078 | 2.2e-05 | 0.99997 | 2.4e-04 |
  | 0.1 in | 0.8058 | 0.8058 | 2.0e-05 | 0.99997 | 2.2e-04 |
  | 0.01 in | 0.7849 | 0.7849 | 2.0e-05 | 0.99997 | 2.2e-04 |

  Layer 2's baseflow is never exactly zero: HEC-HMS takes lateral outflow from whatever the layer holds, and it holds
  about 0.0016 in at most however small its capacity. Below about an inch of storage the leak stops falling
  (2e-5 in in six months, 3e-5 of what entered the layer), and layer 1 percolates less, because its percolation
  falls as layer 2 fills (3% less at 0.01 in). About an inch is where both are smallest. Layer 2's storage can read
  above a tiny capacity (0.0016 in against 0.0001 in) without a warning. A coupled model that sends `PERC-GW-2` to
  a groundwater model should carry `OUTFLOW-GW-2` too (it reaches the river as baseflow), so nothing is lost.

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
