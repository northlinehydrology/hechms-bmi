# The BMI

`HecHmsBmi` is HEC-HMS under BMI 2.0. Each update is one compute of HEC's unchanged program over a window, started
from the state HEC-HMS saved at the end of the window before.

## The wrapper exposes the project as built

hechms-bmi is a general wrapper. Coupled basin studies are one use of it; anyone driving HEC-HMS from another
program is another. So it exposes what the project already has, and it doesn't build anything for a particular use:

- **Inputs are the time series the run already reads:** the precipitation gages its met model's subbasins use, and
  the flow gages its sources (gage flow) and specified diversions use. Subbasin states can also be set.
- **Outputs are what the run already writes:** element flows and volumes, subbasin stores and fluxes, reservoir
  elevation and storage, diversion flows.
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
```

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
| flow gages | each flow gage that sources and specified diversions read, at the mean of their positions |

## Outputs

Each is present if the run writes the HEC-HMS series it comes from. Values on elements that don't write it are NaN.

| Variable | Grid | Units | HEC-HMS series |
|---|---|---|---|
| `element_water__volume_flow_rate` | elements | m3 s-1 | `FLOW` at the update's end |
| `element_water__flow_volume`, `..._last_update` | elements | m3 | `FLOW-CUMULATIVE`, which HEC-HMS restarts at 0 each window: the outflow volume over the update, and its running total |
| `subbasin_water__baseflow_volume_flow_rate` | subbasins | m3 s-1 | `FLOW-BASE` |
| `subbasin_water__direct_runoff_volume_flow_rate` | subbasins | m3 s-1 | `FLOW-DIRECT` |
| `canopy_water__depth` | subbasins | m | `STORAGE-CANOPY` |
| `land_surface_depression_water__depth` | subbasins | m | `STORAGE-SURFACE` |
| `soil_water__depth` | subbasins | m | `STORAGE-SOIL` (soil moisture accounting) |
| `groundwater_layer_1_water__depth`, `groundwater_layer_2_water__depth` | subbasins | m | `STORAGE-GW-1`, `STORAGE-GW-2` |
| `soil_water__moisture_deficit_depth` | subbasins | m | `MOISTURE DEFICIT` (deficit and constant loss) |
| `atmosphere_water__precipitation_depth` | subbasins | m | `PRECIP-INC` (from the met model's DSS file, or the run's for gridded rain) |
| `land_surface_water__runoff_depth` | subbasins | m | `PRECIP-EXCESS` |
| `land_surface_water__loss_depth` | subbasins | m | `PRECIP-LOSS` |
| `soil_surface_water__infiltration_depth` | subbasins | m | `INFILTRATION` |
| `land_surface_water__potential_evapotranspiration_depth` | subbasins | m | `ET-POTENTIAL` |
| `canopy_water__evaporation_depth` | subbasins | m | `ET-CANOPY` |
| `land_surface_depression_water__evaporation_depth` | subbasins | m | `ET-SURFACE` |
| `soil_water__evapotranspiration_depth` | subbasins | m | `ET-SOIL` |
| `soil_water__percolation_depth` | subbasins | m | `PERC-SOIL` |
| `aquifer_water__recharge_depth` | subbasins | m | `AQUIFER RECHARGE`: water percolating out of the lowest groundwater layer, which leaves HEC-HMS; the seam to a groundwater model |
| `reservoir_water_surface__elevation` | reservoirs | m | `ELEVATION` |
| `reservoir_water__volume` | reservoirs | m3 | `STORAGE` |
| `diversion_water__volume_flow_rate` | diversions | m3 s-1 | `FLOW-DIVERSION`: what the diversion took |

Flows and stores hold the value at the end of the last update. Depths are HEC-HMS's totals over the last update
(`..._last_update`) and running totals since the first (the same name without the suffix). Before the first update,
values are NaN and totals 0.

## Inputs

| Variable | Grid | Units | How |
|---|---|---|---|
| `atmosphere_water__precipitation_leq-volume_flux` | precipitation gages | m s-1 | the gage's rain, constant over each following update; every subbasin reading the gage takes it as the met method says (its own gage, or a weight) |
| `boundary_water__volume_flow_rate` | flow gages | m3 s-1 | the flow a source adds or a specified diversion takes, constant over each following update; HEC-HMS caps a diversion at its inflow (`diversion_water__volume_flow_rate` reports what it took) |
| `soil_water__depth`, `groundwater_layer_1_water__depth`, `groundwater_layer_2_water__depth`, `canopy_water__depth`, `land_surface_depression_water__depth` | subbasins | m | written once into the saved state the next update starts from; can be set after the first update |

A gage input holds until set again; NaN (the start) means the gage reads its own series. Values are written to DSS
in double precision, so HEC-HMS takes exactly what was set.

## Not in 0.1.0

- Snow and temperature gages, evapotranspiration gages, reservoir release gages: the same pattern (a gage the run
  reads), not yet tested.
- Gridded precipitation as an input (gridded runs step, and their outputs work; Tenk).
- Setting states other than soil moisture accounting's stores.
- HEC's Windows build.
