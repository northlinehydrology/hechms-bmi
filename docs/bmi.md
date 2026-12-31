# The BMI

`HecHmsBmi` is HEC-HMS under BMI 2.0. Each update is one compute of HEC's unchanged program over a window, started
from the state HEC-HMS saved at the end of the window before.

## The wrapper exposes the project as built

hechms-bmi is a general wrapper. Coupled basin studies are one use of it; anyone driving HEC-HMS from another
program is another. So it exposes what the project already has, and it doesn't build anything for a particular use:

- **Inputs are the time series the run already reads:** the precipitation, air temperature and evapotranspiration
  gages its met model's subbasins use, and the flow gages its sources (gage flow) and specified diversions use.
  Subbasin states can also be set.
- **Outputs are what the run already writes:** element flows and volumes, subbasin stores and fluxes, the snowpack
  where a subbasin has snow, reservoir elevation and storage, diversion flows.
- **It adds no elements and changes no methods.** If a coupling needs a source where the project has none (a water
  user's return flow, say), or a gage per subbasin for a study's own rain, the user builds that into the project
  first, in HEC-HMS or by editing its files. `hechms_bmi.project` has helpers for editing HEC-HMS's files for any
  user to call, but the wrapper never calls them to change the model's structure.
- **What it changes, in its working copy only,** is what stepping needs: the control's window, the run's start and
  save states, the DSS file results go to, and, once an input is set, where that gage reads its series. The user's
  project is copied and never touched.
- **What it refuses** is a run that windows would get wrong, not a structure: a met model that spreads a storm
  total over the period computed (frequency, SCS, HMR 52 and other storm methods, and total-storm gages a subbasin
  reads) would give each window the whole storm.

## Configuration

```toml
project = "tifton/tifton.hms"          # the project (.hms or its folder), relative to this file
run = "1970 simulation"                # the simulation run: its basin, met model and control
hms = "/Applications/HEC-HMS-4.14.app" # HEC-HMS's install; default $HECHMS_HOME
runner = "auto"                        # native, docker or auto
run_dir = "runs/a"                     # the working copy; default runs/<run> beside this file
time_step = 86400                      # seconds per update(): a whole number of the control's steps, at least two
heap = "2g"                            # the JVM's memory cap
keep_results = false                   # keep each window's results DSS in run_dir/results
keep_states = false                    # keep every window's saved state in run_dir's basinStates
```

Each update saves a HEC-HMS state at its end and starts the next update from it. Once the next update has saved its
own, the one it started from is deleted, with its entry in HEC-HMS's index of saved states, so only the latest is
left. A daily run of 13 years would otherwise leave 4,748 states (about 200 MB for a seven-subbasin basin) and an
index as long. `keep_states = true` keeps them all, to read an earlier update's state; `save_state` copies the latest
out either way. The run's own start state, from the project, is never deleted.

`initialize` copies the project folder into `run_dir` (a folder it made before is removed and made again; any other
existing folder is refused), checks that the run can be windowed, and starts one HEC-HMS session. It then computes
the run's first two time steps once, in the working copy, to see which series the run writes: the variables are
those. The first update starts where the run itself starts: from the basin's initial conditions, or from the start
state the run names.

## Time

Seconds since the control's start; the end is the control's end. `update()` runs `time_step`;
`update_until(t)` runs to any time on the control's step. HEC-HMS computes at least two time steps
(`ERROR 15257` for one), so each window is at least two.

## How an update runs

1. Each set input is written over the window, constant, into `run_dir/bmi_inputs.dss` (in the project's units, at
   the control's interval), and its gage is pointed there; a gage set back to NaN reads its own series again.
2. Subbasin states set since the last update are written into the saved state the window starts from (after
   `Project.repair_state`, for HEC-HMS 4.14's pump state defect).
3. The control is set to the window, the run to start from the last state and save one at the window's end, and
   results to `bmi_window.dss`.
4. HEC-HMS computes. Any `ERROR` in the run's log, or an aborted run, stops the model with HEC-HMS's message (a
   window outside its gage data would otherwise write values near 1e38). A window that saved no state stops it too.
5. Results are read from `bmi_window.dss` and the met model's DSS file, and converted to SI.

## Grids

All grids are points, at HEC-HMS's canvas coordinates (the basin's projection, for GIS-built models).
`object_ids(grid)` gives HEC-HMS's names. A grid exists only if a variable is on it.

| Grid | Nodes |
|---|---|
| elements | every hydrologic element of the basin: subbasins, reaches, junctions, reservoirs, sources, sinks, diversions |
| subbasins | subbasins |
| reservoirs | reservoirs |
| diversions | diversions |
| precipitation gages | each precipitation gage the met model's subbasins read, at the mean of those subbasins' positions |
| temperature gages | each air temperature gage the met model's subbasins read (its `Gage` air temperature method), placed the same way |
| evapotranspiration gages | each ET gage the met model's subbasins read (its `Specified ET` method), placed the same way |
| flow gages | each flow gage that sources (gage flow) read, at the mean of their positions |
| diversion gages | each flow gage that specified diversions read, placed the same way. A gage that sources and specified diversions both read is one series, so it is on both grids |

## Outputs

Each is present if the run writes the HEC-HMS series it comes from. Values on elements that don't write it are NaN.
Each name's CSDMS Standard Name status is in `docs/standard-names.md`.

| Variable | Grid | Units | HEC-HMS series |
|---|---|---|---|
| `element_water~outgoing__volume_flow_rate` | elements | m3 s-1 | `FLOW` at the update's end |
| `element_water~outgoing__time_integral_of_volume_flow_rate`, `element_water~outgoing__last-update_time_integral_of_volume_flow_rate` | elements | m3 | `FLOW-CUMULATIVE`, which HEC-HMS restarts at 0 each window: the outflow volume over the update, and its running total |
| `subbasin_water__baseflow_volume_flow_rate` | subbasins | m3 s-1 | `FLOW-BASE` |
| `subbasin_water__direct_runoff_volume_flow_rate` | subbasins | m3 s-1 | `FLOW-DIRECT` |
| `land_vegetation_canopy_water__depth` | subbasins | m | `STORAGE-CANOPY` |
| `land_surface_depression_water__depth` | subbasins | m | `STORAGE-SURFACE` |
| `soil_water__depth` | subbasins | m | `STORAGE-SOIL` (soil moisture accounting) |
| `groundwater_layer~first_water__depth`, `groundwater_layer~second_water__depth` | subbasins | m | `STORAGE-GW-1`, `STORAGE-GW-2` |
| `soil_water__moisture_deficit_depth` | subbasins | m | `MOISTURE DEFICIT` (deficit and constant loss) |
| `atmosphere_water__time_integral_of_precipitation_leq-volume_flux` | subbasins | m | `PRECIP-INC` (from the met model's DSS file, or the run's for gridded rain) |
| `land_surface_water__time_integral_of_runoff_volume_flux` | subbasins | m | `PRECIP-EXCESS` |
| `land_surface_water__time_integral_of_loss_volume_flux` | subbasins | m | `PRECIP-LOSS` |
| `soil_surface_water__time_integral_of_infiltration_volume_flux` | subbasins | m | `INFILTRATION` |
| `land_surface_water__time_integral_of_potential_evapotranspiration_volume_flux` | subbasins | m | `ET-POTENTIAL` |
| `land_vegetation_canopy_water__time_integral_of_evaporation_volume_flux` | subbasins | m | `ET-CANOPY`: with soil moisture accounting this holds the soil's ET as well as the canopy's (HEC-HMS 4.14 writes no `ET-SOIL` then; `docs/hechms-notes.md`, "Groundwater layers") |
| `land_surface_depression_water__time_integral_of_evaporation_volume_flux` | subbasins | m | `ET-SURFACE` |
| `soil_water__time_integral_of_evapotranspiration_volume_flux` | subbasins | m | `ET-SOIL`, where the run writes it (HEC's samples don't) |
| `soil_water__time_integral_of_percolation_volume_flux` | subbasins | m | `PERC-SOIL` |
| `soil_water_sat-zone_top__time_integral_of_recharge_volume_flux` | subbasins | m | `AQUIFER RECHARGE`: water percolating out of the lowest groundwater layer, which leaves HEC-HMS; the seam to a groundwater model |
| `groundwater_layer~first_water__time_integral_of_percolation_volume_flux` | subbasins | m | `PERC-GW-1` (layer 1 to layer 2). Layer 2's percolation (`PERC-GW-2`), out of HEC-HMS, is the same series as `AQUIFER RECHARGE` and is given only as `soil_water_sat-zone_top__time_integral_of_recharge_volume_flux` |
| `groundwater_layer~first_water~outgoing__time_integral_of_volume_flux`, `groundwater_layer~second_water~outgoing__time_integral_of_volume_flux` | subbasins | m | `OUTFLOW-GW-1`, `OUTFLOW-GW-2`: each layer's lateral outflow, into its baseflow reservoir |
| `groundwater_layer~first_water__baseflow_volume_flow_rate`, `groundwater_layer~second_water__baseflow_volume_flow_rate` | subbasins | m3 s-1 | `FLOW-BASE-1`, `FLOW-BASE-2`: each layer's linear reservoir baseflow; they add to `FLOW-BASE` |
| `land_vegetation_canopy_water__time_integral_of_throughfall_volume_flux` | subbasins | m | `EXCESS-CANOPY`: what leaves the canopy for the snowpack or the ground |
| `snowpack__liquid-equivalent_depth` | subbasins | m | `SWE`, the snowpack's water equivalent (temperature-index snow), area-weighted over the subbasin's elevation bands. HEC-HMS's SWE is the pack's frozen water only: the water the pack holds is this plus its liquid water |
| `snowpack_water~liquid__depth` | subbasins | m | `LIQUID WATER` held in the pack, apart from its SWE |
| `snowpack__cold_content_liquid-equivalent_depth` | subbasins | m | `COLD CONTENT`, as HEC-HMS writes it: the water the pack's cold would freeze, negative |
| `land_surface~snow-covered__area_fraction` | subbasins | 1 | `SNOW COVERED AREA PERCENT` / 100 |
| `land_surface_water__time_integral_of_rain-and-snowmelt_volume_flux` | subbasins | m | `PRECIP-LWASS`: the liquid water reaching the ground, rain on bare ground and what drains from the pack (melt, and rain through it). HEC-HMS writes no separate melt series; over an update, throughfall less this is the change in the pack's SWE plus liquid water |
| `atmosphere_bottom_air__last-update_time_average_of_temperature` | subbasins | degC | `TEMPERATURE-AIR`, the mean over the last update of HEC-HMS's period averages |
| `reservoir_water_surface__elevation` | reservoirs | m | `ELEVATION` |
| `reservoir_water__volume` | reservoirs | m3 | `STORAGE` |
| `channel_water__diversion_volume_flow_rate` | diversions | m3 s-1 | `FLOW-DIVERSION`: what the diversion took |

With soil moisture accounting, each groundwater layer closes over every update: the change in its depth is its
inflow (`soil_water__time_integral_of_percolation_volume_flux` for layer 1, layer 1's percolation for layer 2) less
its percolation (layer 2's is the aquifer recharge) and outflow (`tests/test_bmi.py`). A layer 2 set up to pass its
water to a groundwater model is in `docs/hechms-notes.md`, "Groundwater layers".

Flows and stores hold the value at the end of the last update; air temperature, the update's mean. The totals
(`time_integral_of_`, in m or m3) listed above are running totals since the first update; each has a twin with
`last-update_time_integral_of_` for HEC-HMS's total over the last update
(`soil_water__last-update_time_integral_of_percolation_volume_flux`). Before the first update, values are NaN and
totals 0.

## Inputs

| Variable | Grid | Units | How |
|---|---|---|---|
| `atmosphere_water__precipitation_leq-volume_flux` | precipitation gages | m s-1 | the gage's rain, constant over each following update; every subbasin reading the gage takes it as the met method says (its own gage, or a weight) |
| `boundary_water__volume_flow_rate` | flow gages | m3 s-1 | the flow a source adds, constant over each following update |
| `channel_water__diversion_demand_volume_flow_rate` | diversion gages | m3 s-1 | the flow a specified diversion asks for, constant over each following update; HEC-HMS caps a diversion at its inflow (`channel_water__diversion_volume_flow_rate` reports what it took). A gage that a source reads too is one series in HEC-HMS: setting either name sets both |
| `atmosphere_bottom_air__temperature` | temperature gages | degC | the gage's air temperature, constant over each following update; it drives temperature-index snowmelt (rain or snow, melt, cold content) and the ET methods computed from temperature (Hamon) in every subbasin reading the gage |
| `land_surface_water__potential_evapotranspiration_volume_flux` | evapotranspiration gages | m s-1 | the gage's potential ET, constant over each following update, for every subbasin reading it (`Specified ET`) |
| `soil_water__depth`, `groundwater_layer~first_water__depth`, `groundwater_layer~second_water__depth`, `land_vegetation_canopy_water__depth`, `land_surface_depression_water__depth` | subbasins | m | written once into the saved state the next update starts from; can be set after the first update. In a subbasin with elevation bands (temperature-index snow), each band keeps its own stores, and every band's is set to the value |

A gage input holds until set again; NaN (the start) means the gage reads its own series. Values are written to DSS
in double precision in the project's units (temperature in deg F for an English met model, deg C for a metric one), so
HEC-HMS takes what was set: exactly for rain, flow and ET, and to the last bits of the deg F conversion for
temperature. Temperature is the one value not in SI base units: degC.

## Snow

A subbasin with temperature-index snowmelt (`Begin Snow: Temperature Index` in the basin model, in elevation bands;
`docs/hechms-notes.md`) steps like any other: its bands' packs (water equivalent, liquid water, cold content, both
antecedent temperature indexes) are in the state HEC-HMS saves, and windows started from it match an unbroken run
through accumulation and melt (`docs/restart-tests.md`). The temperature it melts by is the met model's air
temperature: from a gage, it is an input.

## Series over an update

A BMI variable holds one value per node at one time, so the variables give a flow at the update's end. A coupling
that needs the hydrograph inside the update (HEC-HMS's hourly flow at another model's boundary, say) asks for it
beside the BMI:

```python
s = m.series("Station I")                # the last update's FLOW at Station I
s.times                                  # s since the control's start: the update's start, then each step to its end
s.values                                 # m3 s-1, HEC-HMS's own points, not resampled
s.volume                                 # m3, HEC-HMS's own outflow volume over the update (FLOW-CUMULATIVE)
m.series("74006", "PRECIP-INC")          # any series a variable comes from, for an element that writes it
m.series("Station I", window=3)          # an earlier update's, read back from its results (keep_results = true)
```

`series(element, param="FLOW", window=-1)` returns a `WindowSeries`: `element`, `param`, `start` and `end` (s), `times`,
`values` (SI, as the variable from the same HEC-HMS series: m3 s-1, m, m3, degC), `units`, `kind` (HEC-DSS's type)
and `volume`.

- **The points are HEC-HMS's,** at the control's interval, read from the window's results as HEC-HMS wrote them
  and converted to SI like the variables. Nothing is interpolated or resampled.
- **Instantaneous series** (`INST-VAL`: flows, stores) have a point at the update's start and one at each step to its
  end: 25 points for a day of hourly steps. An update's first point is the update before's last, bit for bit.
- **Period series** (`PER-CUM`, `PER-AVER`: depths over each step, air temperature) have one point per step, labelled
  at the step's end: 24 for a day of hourly steps. Their sum (depths) is the variable's last-update total.
- **`volume`** is given for `FLOW` at an element that writes `FLOW-CUMULATIVE`: the volume HEC-HMS integrated over
  the update, the value of `element_water~outgoing__last-update_time_integral_of_volume_flow_rate`. Following the
  rule that a volume is HEC-HMS's own, the wrapper gives it as HEC-HMS computed it and leaves the comparison with
  the points to the caller. HEC-HMS 4.14 integrates its flow as a trapezoid over each step: on Tifton, River Bend, Tenk, Castro and the Saline-Raisin
  model, the volume and the trapezoid of the points agree to rounding (`docs/restart-tests.md`, "Series and saved
  runs").
- `window=-1` (the last update) is always there. Earlier ones are read back from the results file each window kept,
  so they need `keep_results = true`; the series of the last update is held in memory and nothing more, however
  long the run.
- An element and parameter the run doesn't write is a `KeyError` that lists what the element does write.

## Saving and restarting

`save_state(folder)` saves the run where it stands; `load_state(folder)`, in a model initialized afresh from the
same configuration (in another process, a day or a year later), continues it. The run continued gives every later
update's values and series bit for bit as the run that never stopped (`docs/restart-tests.md`):

```python
m.save_state("saved/day40")              # after any update (or before the first)
m.finalize()

m = HecHmsBmi()
m.initialize("tifton.toml")              # a new run_dir is fine; the old one isn't needed
m.load_state("saved/day40")              # after initialize, before the first update
m.update()                               # day 41, as the run that never stopped had it
```

The folder holds:

| File | What |
|---|---|
| `<name>.state` | the state HEC-HMS saved at the last update's end, as HEC-HMS wrote it (its stores, transforms' queues, routing, reservoirs, snowpack) |
| `manifest.json` | the model's identity (SHA-256 of the `.hms`, basin, met and gage files as copied, before the wrapper edits any; the run, start, control interval and time step; the variables and their grids), the time, the number of updates, the state's name and its entry in HEC-HMS's index of saved states, subbasin states set since the last update and not yet written, and the windows so far |
| `model.basin` | the basin file as copied, to compare with another model's (below) |
| `values.npz` | every variable as it stands, float64: the outputs at the last update's end, the running totals and the last update's totals, and the inputs held (each gage's value, or NaN for its own series); and the last update's series |

What `load_state` does: it puts the state file in the working copy's `basinStates/` and lists it in HEC-HMS's index
of saved states, as HEC-HMS listed it; sets every variable's values in place (arrays from `get_value_ptr` stay
good); and sets the time, the windows and the states waiting to be written. The next update writes the held inputs
and the waiting states and starts from the saved state, as the run that never stopped would have.

It refuses a state from another model: a different `.hms`, basin, met or gage file, run, start, interval or time step,
or different variables. The input data the gages read (DSS files) are not hashed: they are the caller's, and they
can be large. A control that ends later than the saved run's is fine (a run continued further); one that ends
before the saved time is refused.

### Starting from a state with other parameters

A calibration's members differ in their parameters, so none of them is the model a shared warm state came from.
`load_state(folder, parameters="own")` starts from the state all the same, with this model's parameters:

```python
m.initialize("member_17.toml")
m.load_state("saved/2016-12-31", parameters="own")
m.state_changes["parameters"]            # each number that differs: element, property, saved, here
m.state_changes["removed"]               # each store cut to a smaller capacity, in mm
```

- **What may differ:** numbers in the basin file, such as storage capacities, rates, coefficients and the impervious
  share. The elements, their order, connections, methods, gages, areas and counts must be the same, and so must the
  `.hms`, met and gage files. Anything else is refused, by name.
- **What carries over:** every store, as the depth saved. Runoff already queued by a Clark transform leaves on the
  schedule it was saved with, whether the new time of concentration is shorter or longer; new runoff takes the new one.
- **A store over its new capacity** is cut to it, in every elevation band. HEC-HMS would send the excess off as runoff
  in the first hours: with Tifton's soil storage cut from 9 to 5 in on a wet day, 99 mm. The water removed is in
  `state_changes`, so a caller can close its balance. To start some other way (the same share full, say), set the
  stores with `set_value` after loading.
- **What the state can't carry:** it holds outflows, not storage, for linear-reservoir baseflow and for reaches, so a
  changed routing coefficient there changes the water those stores stand for. A changed impervious share changes the
  area the soil's depth covers.
- **It is a warm start, not a continued run.** Stores saved under other parameters need time to settle. A soil cut to its
  capacity starts full and drains to its tension storage: on the Saline model, with soils at 0.6 of their size, flow
  at the outlet more than doubled within two days. Leave a settling period out of any score.

A state saved by hechms-bmi 0.6.1 or earlier has no `model.basin`. Copy the basin file it was saved with into the folder
under that name; `load_state` checks it against the state's SHA-256.

## Not supported yet

- Gridded temperature-index snow (`Gridded Temperature Index`) and gridded air temperature or ET: not tested.
- Air temperature from other met methods than `Gage`, and lapse rates between a gage and the bands (the snow
  method's `Lapse Rate` and the met model's lapse rate methods; the sample uses none): not tested. The other energy
  inputs (wind, radiation, dew point, pressure) are not inputs.
- Setting the snowpack's state (water equivalent, cold content, liquid water): HEC-HMS keeps it per band in the saved
  state, so it could be written there as soil water is; not built.
- Reservoir release gages: the same pattern (a gage the run reads), not yet tested.
- Gridded precipitation as an input (gridded runs step, and their outputs work; Tenk).
- Setting states other than soil moisture accounting's stores.
- HEC's Windows build.
