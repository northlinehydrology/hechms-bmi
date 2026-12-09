# The proposed BMI (phase 2)

`HecHmsBmi`, a BMI 2.0 class modeled on hecras-bmi's `HecRasBmi`, over the engine and project editing in this
repository. Proposed after the restart tests and input experiments (Dec 9, 2026); nothing here is built yet.

## Configuration

```toml
project = "tifton/tifton.hms"          # the project, relative to this file; copied into run_dir, never changed
run = "1970 simulation"                # the simulation run: its basin, met and control
hms = "/Applications/HEC-HMS-4.14.app" # HEC-HMS's install; default $HECHMS_HOME
runner = "auto"                        # native, docker or auto
run_dir = "runs/a"                     # where windows run; default runs/<run> beside the project
time_step = 86400                      # seconds per update(); a whole number of the control's time steps
heap = "2g"                            # the JVM's memory cap
keep_results = false                   # keep each window's DSS file
```

## How an update runs

1. Write each set input as a series over the window into `run_dir/bmi_inputs.dss` (constant over the window, at the
   control's interval, in the project's units).
2. Set the control to [now, now + step], the run to start from the last window's state (after
   `Project.repair_state`) and to save one at the window's end, and to write `w<k>.dss`.
3. Compute in the one HEC-HMS session. Read the run's log: any `ERROR` stops the model with HEC-HMS's message
   (a window outside its gage data writes values near 1e38 rather than failing).
4. Read the window's results from its DSS files and the states from the saved state file, converted to SI.

`initialize` copies the project, checks that the met model can be windowed (no total-storm gages or design storms),
repoints the inputs' gages at `bmi_inputs.dss`, and starts the session. The first window starts from the basin's
initial conditions, as an unbroken run does.

## Grids

| Grid | Type | Nodes |
|---|---|---|
| 0 elements | points | every hydrologic element: subbasins, reaches, junctions, reservoirs, sources, sinks, diversions; at the basin's canvas coordinates (the model's projection, for GIS-built models) |
| 1 subbasins | points | subbasins |
| 2 reservoirs | points | reservoirs |
| 3 sources, 4 diversions | points | as named |
| 5 cells (later) | points, or a uniform rectilinear grid | gridded subbasins' cells (HRAP, SHG), for gridded rain and states |

`object_ids(grid)` gives HEC-HMS's element names.

## Outputs

| Variable | Grid | Units | From |
|---|---|---|---|
| `element_water__volume_flow_rate` | elements | m3 s-1 | each element's outflow (`FLOW`) at the window's end |
| `element_water__flow_volume_last_update` | elements | m3 | HEC-HMS's own `FLOW-CUMULATIVE` at the window's end (it restarts at 0 each window) |
| `soil_water__depth` | subbasins | m | soil moisture accounting's soil storage, from the state file |
| `groundwater_layer_1_water__depth`, `..._layer_2_...` | subbasins | m | each groundwater layer's storage |
| `canopy_water__depth`, `land_surface_water__depth` | subbasins | m | canopy and surface storage |
| `snowpack_liquid-equivalent__depth` | subbasins | m | temperature-index snow (not yet tested) |
| `atmosphere_water__precipitation_depth_last_update` | subbasins | m | rain each subbasin took (`PRECIP-INC`, met DSS or run DSS) |
| `land_surface_water__evapotranspiration_depth_last_update` | subbasins | m | actual ET (canopy, surface, soil) |
| `soil_water__infiltration_depth_last_update` | subbasins | m | `INFILTRATION` |
| `land_surface_water__runoff_depth_last_update` | subbasins | m | `PRECIP-EXCESS` |
| `aquifer_water__recharge_depth_last_update` | subbasins | m | `AQUIFER RECHARGE`: water percolating out of the lowest groundwater layer, which leaves HEC-HMS; the seam to a groundwater model |
| `reservoir_water_surface__elevation`, `reservoir_water__volume` | reservoirs | m, m3 | reservoir results and state |
| `diversion_water__volume_flow_rate` | diversions | m3 s-1 | the diverted flow (**input** and output) |

Values hold the end of the last update; `_last_update` volumes and depths are HEC-HMS's totals over it. Before the
first update, flows are NaN and states are the basin's initial conditions.

## Inputs

| Variable | Grid | Units | How | Status |
|---|---|---|---|---|
| `atmosphere_water__precipitation_leq-volume_flux` | subbasins | m s-1 | each subbasin's gage repointed to a series in `bmi_inputs.dss`; NaN keeps the subbasin's own gage | read path tested (exactly what was written) |
| `source_water__volume_flow_rate` | sources | m3 s-1 | the source's `GAGE_FLOW` gage in `bmi_inputs.dss` | tested (exact) |
| `diversion_water__volume_flow_rate` | diversions | m3 s-1 | a `Specified` diversion's gage; HEC-HMS caps it at the inflow, and the output reports what it took | tested (exact) |
| `soil_water__depth`, groundwater layers, canopy, surface | subbasins | m | written into the saved state before the next window | tested (soil) |
| `land_surface_air__temperature` | subbasins | K | temperature gages, for snow | not tested |
| `land_surface_water__potential_evapotranspiration_leq-volume_flux` | subbasins | m s-1 | ET gages, for the specified-ET method | not tested |
| `reservoir_water__release_volume_flow_rate` | reservoirs | m3 s-1 | a specified-release reservoir's gage | not tested |
| gridded rain | cells | m s-1 | per-cell DSS grids, written by HEC's Java DSS library | not tested |

A set value is held, constant over each following update, until set again (as hecras-bmi does).

## Open choices for Andrew

- **Sources and diversions the model doesn't have.** A coupling (a well field, a wastewater return) needs a source
  or diversion where the project has none. The wrapper could add them from the configuration (`[[source]] name,
  downstream`), as `read_source.py` does, or require them to be in the project. Adding them keeps the user's project
  as built and makes Basin Ledger's users portable; requiring them is simpler and leaves HEC-HMS's interface as the
  only editor.
- **Rain input.** Repointing a subbasin's gage works when the met model has a gage per subbasin (specified average or
  hyetograph); for gage weights or inverse distance, the wrapper would switch the met model to a gage per subbasin.
  Proposed: allow it on those methods and refuse the rest until needed.
- **Speed.** About 2.5 s a window under Rosetta for small models (HEC-HMS's fixed cost per compute, not the
  simulation): about 15 minutes a simulated year on a daily step. A Linux x86-64 machine should be several times
  faster. Worth measuring before committing to long coupled runs on the Mac.
