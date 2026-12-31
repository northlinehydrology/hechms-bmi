# Changelog

## 0.7.0 (2026-12-30)

- `load_state(folder, parameters="own")`: a warm start from a saved state in a model with other basin parameters, as a
  calibration's members have. Until now a state loaded only into the very files it was saved from. Numbers in the
  basin file may differ; elements, connections, methods, gages and areas may not. A store holding more than its new
  capacity is cut to it, since HEC-HMS would send the excess off as runoff at once (99 mm in a day, in the test case).
  `state_changes` lists the parameters that differ and the water removed. The default, `parameters="saved"`, is
  unchanged.
- `save_state` also keeps the basin file (`model.basin`). A state saved by an earlier version takes a copy of its basin
  file, checked by SHA-256.

## 0.6.1 (2026-12-27)

- Window states no longer pile up. Each update deletes the state it started from once it has saved its own, and drops
  it from HEC-HMS's index of saved states, so `run_dir/basinStates` holds only the latest. A daily coupled run of 13
  years had left 4,748 states (197 MB) and an index of 4,748 entries; with them gone, a HEC-HMS day on that run's
  last window took about 5-10 % less (measured on a busy machine). Results are unchanged: the test runs a pruned and
  a kept model side by side and compares every variable at each update. `keep_states = true` keeps them all, as
  before.

## 0.6.0 (2026-12-25)

Two names broke CSDMS's naming conventions. One covered two quantities. The other used a process as its object.
Both are fixed. Code that sets a specified diversion's flow or reads what a diversion took must change. Names change
outright, with no aliases.

- A specified diversion's flow is its own input. `boundary_water__volume_flow_rate` took a source's flow and a
  specified diversion's alike, so a positive value added water at a source and took it at a diversion. Sources keep
  the name, on the flow gages sources read. The flow a specified diversion asks for is
  `channel_water__diversion_demand_volume_flow_rate` (m3 s-1), on a new grid of the flow gages specified diversions
  read. That grid is numbered after the others.
- A flow gage that both a source and a specified diversion read is one series in HEC-HMS. It is on both grids.
  Setting either name sets both.
- What a diversion took (`FLOW-DIVERSION`) is `channel_water__diversion_volume_flow_rate`. Its object is no longer
  the process `diversion`.
- Old name -> new name:
  - `boundary_water__volume_flow_rate` on a flow gage specified diversions read ->
    `channel_water__diversion_demand_volume_flow_rate`
  - `boundary_water__volume_flow_rate` on a flow gage sources read -> unchanged
  - `diversion_water__volume_flow_rate` -> `channel_water__diversion_volume_flow_rate`
- The other 53 names already followed the conventions and are unchanged. There are 56 names now, 5 of them on the
  registry. hspf-bmi gives a reach outflow demand and what it took the same two names. swatplus-bmi gives water
  allocation's take from a channel the same name as what a diversion took here.
- A state saved by 0.5.0 from a model with a diversion won't load: its variables differ.
- `tests/test_standard_names.py` also fails a name whose object is a process, or whose quantity part doesn't end in
  its base quantity. `docs/standard-names.md` gives the rule and why the diversion names use `channel_water`.

## 0.5.0 (2026-12-22)

The BMI's names are CSDMS Standard Names, on conventions shared with the other wrappers, so one quantity has one
name in each. Names change outright, with no aliases.

- Renamed: 41 of the 55 names (`docs/standard-names.md` lists every name, its status on the registry and the
  closest registry name). Totals over time are `time_integral_of_` the rate (since the first update) and
  `last-update_time_integral_of_` (over the last update), in place of `_depth`, `_volume` and `_last_update`:
  `aquifer_water__recharge_depth_last_update` is
  `soil_water_sat-zone_top__last-update_time_integral_of_recharge_volume_flux`. Direction and layer are adjectives
  on the object (`element_water~outgoing__volume_flow_rate`, `groundwater_layer~first_water__depth`), and the
  canopy is the registry's `land_vegetation_canopy`. The gage inputs keep their names.
- Dropped: `groundwater_layer_2_water__percolation_depth` and its `_last_update` total. `PERC-GW-2` is
  `AQUIFER RECHARGE`, value for value, and is given once, as the recharge totals.
- The subbasin air temperature output, `land_surface_air__temperature`, is the mean over the last update, not an
  instant: it is now `atmosphere_bottom_air__last-update_time_average_of_temperature`, apart from the gage input
  `atmosphere_bottom_air__temperature`.
- `docs/standard-names.md` and `tests/test_standard_names.py` hold the names to the CSN grammar, the table to the
  names the wrapper can return, and each status to CSDMS's registry.

## 0.4.0 (2026-12-18)

Soil moisture accounting's groundwater layers, term by term.

- New outputs on subbasins, each layer's over each update and since the first, in m:
  `groundwater_layer_1_water__percolation_depth` and `groundwater_layer_2_water__percolation_depth` (`PERC-GW-1`,
  `PERC-GW-2`), `groundwater_layer_1_water__outflow_depth` and `groundwater_layer_2_water__outflow_depth`
  (`OUTFLOW-GW-1`, `OUTFLOW-GW-2`); and each layer's baseflow at the update's end, in m3 s-1:
  `groundwater_layer_1_water__baseflow_volume_flow_rate`, `groundwater_layer_2_water__baseflow_volume_flow_rate`
  (`FLOW-BASE-1`, `FLOW-BASE-2`). With them each layer's balance closes over every update.
- `PERC-GW-2` is `AQUIFER RECHARGE`, value for value, so `groundwater_layer_2_water__percolation_depth` equals
  `aquifer_water__recharge_depth`.
- HEC-HMS 4.14 writes no `ET-SOIL` on HEC's samples: the soil's ET is in `ET-CANOPY`
  (`canopy_water__evaporation_depth`), to the last digit on Tifton.
- Layer 2 as a pass-through to a groundwater model, on Tifton: HEC-HMS's limits (500 mm/hr percolation, 1500 mm
  storage, 10000 hr routing), and what it does at them: 99.997% of layer 2's inflow leaves as aquifer recharge, and
  its baseflow is small but never zero (`docs/hechms-notes.md`, "Groundwater layers"; `scripts/gw_pass_through.py`).

## 0.3.0 (2026-12-12)

HEC-HMS's hydrograph inside an update, and runs saved and continued in another process.

- `series(element, param="FLOW", window=-1)`, beside the BMI: a series over an update as HEC-HMS computed it, its
  own points at the control's interval (not resampled), in SI, with times in seconds since the control's start. For
  `FLOW`, also the outflow volume HEC-HMS integrated over the update (`FLOW-CUMULATIVE`), so a caller can compare it
  with the points' trapezoid. Instantaneous series include the update's start; period series give one point per
  step. The last update's are kept in memory; earlier ones are read back from their results with `keep_results`.
  Returned as a `WindowSeries`.
- `save_state(folder)` and `load_state(folder)`: the state HEC-HMS saved at the last update's end with its index
  entry, every variable's values (held inputs and running totals among them), states set but not yet written, the
  time and the windows. A model initialized afresh that loads them continues bit for bit as the run that never
  stopped. A state from another model (its `.hms`, basin, met or gage file, run, start, interval, time step or
  variables) is refused.
- HEC-HMS 4.14's outflow volume over an update is the trapezoid of its flow points, to rounding (at most 7.2e-16
  relative on HEC's samples and the Saline-Raisin model).
- `scripts/series_restart_check.py`: each update's series joined against an unbroken run, the volume against the
  trapezoid, and a run saved halfway and continued in a new process against the run that never stopped, on HEC's
  samples and any project (`docs/restart-tests.md`).

## 0.2.3 (2026-12-12)

Passes CSDMS's BMI conformance tests.

- A state set before the first update to what it reads (NaN: no state saved yet) changes nothing, and is taken as
  that instead of refused, so what `get_value` gives can be set back. Any other value is still refused until the
  first update.
- CSDMS's BMI conformance tests (bmi-tester, every stage, with its unit checks; `tools/bmi_conformance.py`), and the
  tests that run HEC-HMS, each night on HEC-HMS 4.14's Linux build from HEC's release, run natively on Linux.

## 0.2.2 (2026-12-11)

Lighter long reads.

- `Engine.read(..., arrays=True)` returns each series' times as an int64 numpy array and its values as a float64
  one, with NaN where HEC-DSS's value is missing (None in the lists). Reading the 475 result series of a 2013-2026
  hourly study (57.6 million values) in one call peaked at 0.95 GB in Python, against 4.5 GB as lists; the values
  are the same doubles.
- Both forms decode the session's series file one series at a time, rather than holding the whole file in memory
  first.

## 0.2.1 (2026-12-11)

Long series through the engine's session, from a 2013-2026 hourly study whose writes stalled and whose reads ran
HEC-HMS's JVM out of memory. No result changes: values reach and leave HEC-DSS bit for bit as before.

- Writes no longer stall. HEC-DSS's native library prints through its own buffer, so the session's answer could land
  in the middle of one of its lines, and the engine, looking only at line starts, waited for ever. It now finds the
  answer anywhere in a line (`docs/hechms-notes.md`, "Running").
- Long reads no longer run the JVM out of memory. `Engine.read` and `Engine.write` move times and values through a
  binary file in a temporary folder the engine keeps for its session (big-endian 32-bit times and doubles, copied
  straight to and from Java's arrays), one series at a time, instead of as JSON on the pipe. Twenty 14-year hourly
  series read back exactly in one call with a 512 MB heap. The folder is removed when the engine closes; with
  `runner="docker"` it is mounted into the container.
- The session script still takes a series inline in its JSON command when no file is named, as before.
- Tests: 14-year hourly writes and reads with HEC-HMS (`tests/test_engine.py`); the answer's framing and the series
  file's layout without it.

## 0.2.0 (2026-12-10)

Snow, air temperature and evapotranspiration, so a run can step through winters with its weather set through the BMI.

- Inputs: air temperature on each temperature gage the met model's subbasins read (`atmosphere_bottom_air__temperature`,
  degC; the met model's `Gage` air temperature method), and potential ET on each ET gage they read
  (`land_surface_water__potential_evapotranspiration_volume_flux`, m s-1; its `Specified ET` method), held constant
  over each update like rain and flow. Temperature drives temperature-index snowmelt and Hamon ET.
- Outputs, where the run writes them: the subbasin's snowpack water equivalent, liquid water and cold content, snow
  cover fraction, the liquid water reaching the ground (rain and snowmelt, HEC-HMS's `PRECIP-LWASS`), throughfall
  from the canopy (`EXCESS-CANOPY`), and the air temperature (the update's mean, degC).
- Setting a soil moisture accounting store in a subbasin with elevation bands sets it in every band, where HEC-HMS
  keeps them with snow.
- Restarts through temperature-index snow match an unbroken run: Tifton with snow in two bands, 180 daily windows,
  bit-identical through the snowpack's build-up and within single bits once it melts, the pack's states included
  (`docs/restart-tests.md`).
- `scripts/snow_sample.py`: HEC's Tifton sample with temperature-index snow, a temperature gage and Hamon or
  gage ET (with an invented winter), for the restart test, `scripts/bmi_check.py` and the tests.
- How HEC-HMS 4.14 spells snow, elevation bands, gage air temperature, Hamon and gage ET in its files, and what a
  state holds with snow, each by experiment (`docs/hechms-notes.md`).
- Units: temperatures are converted from deg F or deg C; `%` is read as a fraction.

## 0.1.0 (2026-12-10)

First version.

- `HecHmsBmi`: HEC-HMS under BMI 2.0, each update one compute of HEC's unchanged program over a window, started from
  the state HEC-HMS saved at the end of the window before; every value in SI.
- The wrapper exposes the project as built: it adds no elements and changes no methods (`docs/bmi.md`).
- Inputs: rain on each precipitation gage the met model's subbasins read, and the flow on each flow gage that sources
  and specified diversions read, held constant over each update until set again (NaN for the gage's own series);
  soil moisture accounting's stores (soil, two groundwater layers, canopy, surface), written into the saved state.
- Outputs: what the run writes, found by computing its first two steps at `initialize`: each element's flow and
  outflow volume; each subbasin's baseflow and direct runoff, stores, and rain, losses, infiltration, ET,
  percolation and aquifer recharge over the update; reservoir elevation and storage; diversion flows.
- Refuses runs a window would get wrong (storm methods and total-storm gages that spread a storm over the period
  computed), and stops on any `ERROR` in HEC-HMS's log or a window that saved no state.
- `scripts/bmi_check.py`: a run stepped through the BMI against one unbroken run, every output after every update.
- `Engine`: one long-lived, headless HEC-HMS session (HEC's macOS build natively; HEC's Linux build natively or in an
  x86-64 container), running a Jython script inside HEC-HMS's JVM that opens, computes and closes projects and reads
  and writes DSS records with HEC's Java DSS library, written in double precision.
- `Project`: HEC-HMS's text files edited block by block (control window, run start and save states, the run's DSS
  file), keeping HEC-HMS's line endings; `repair_state` drops the `State Change Time: null` line HEC-HMS 4.14 can't
  read back.
- Restart tests on HEC's samples: windows started from HEC-HMS's saved states match an unbroken run exactly or to the
  last bit of a double (`docs/restart-tests.md`).
- Where HEC-HMS reads precipitation gages, gage-driven sources and specified diversions, and setting a subbasin's
  state through its saved state file, each by experiment (`docs/hechms-notes.md`).
