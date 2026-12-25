# Standard names

hechms-bmi names its variables by the CSDMS Standard Names rules
([csdms.colorado.edu/wiki/CSDMS_Standard_Names](https://csdms.colorado.edu/wiki/CSDMS_Standard_Names)): an object
part, `__`, then a quantity part. Units are never in a name. The registry of names
([csdms/standard_names_registry](https://github.com/csdms/standard_names_registry)) was last changed on 2016-08-03,
so most names here are new: built by the rules, not on the registry. Five of the 56 are on it.

The table lists every name the wrapper can return. Which ones a model has depends on the project: a variable is
there only if the run writes the HEC-HMS series it comes from, or reads the gage it sets (`docs/bmi.md`). Every
input is also an output.

- **status:** `registry` if the name is in the registry's `names.txt` at commit `7f971e5`
  (`tests/data/csdms_names.txt`), else `new`.
- **closest registry name:** for a new name, the nearest registry name in meaning. It may differ in object, quantity
  or units (a registry `volume_flux` is a rate per area). Blank where nothing is close.
- **model variable:** the HEC-HMS result series (its DSS C part) the value comes from, or, for an input, what it
  sets in HEC-HMS.
- **How names are formed** (shared with the other wrappers' names, so one quantity has one name in each): a total
  over time is `time_integral_of_` on its rate (a depth in m integrates a `volume_flux`, a volume in m3 a
  `volume_flow_rate`), the running total since the first update; `last-update_time_integral_of_` is the same total
  over the last update. Direction is an adjective on the object (`element_water~outgoing`), and so is which layer
  (`groundwater_layer~first`). The water table is the registry's `sat-zone_top`, the canopy its
  `land_vegetation_canopy`. A process is a word on CSDMS's list of process names
  ([csdms.colorado.edu/wiki/CSN_Process_Names](https://csdms.colorado.edu/wiki/CSN_Process_Names)), such as
  `baseflow`, `percolation` or `diversion`. It goes in the quantity part, before the base quantity
  (`subbasin_water__baseflow_volume_flow_rate`). An object is never a process. Each name is one quantity.
- **Sources and diversions.** HEC-HMS reads a source's flow (gage flow) and a specified diversion's flow from flow
  gages alike. They are two quantities with two names, each on a grid of its own. A source's flow keeps
  `boundary_water__volume_flow_rate`. hecras-bmi uses that name for a flow set at a boundary. hspf-bmi uses it for
  a reach inflow. The flow a specified diversion asks for is `channel_water__diversion_demand_volume_flow_rate`.
  What a diversion took, by any method, is `channel_water__diversion_volume_flow_rate`. hspf-bmi gives a reach
  outflow demand and what it took the same two names. `diversion` and `demand` are both on CSDMS's list of process
  names. They go in the quantity part before the base quantity. The object is the registry's `channel_water`. A
  HEC-HMS diversion takes from the flow in the stream network where it stands. hspf-bmi's reach and swatplus-bmi's
  channel are that same water. The wrapper's own `element_water` would also fit. It was not chosen because it would
  give one quantity a second name among the wrappers.

`tests/test_standard_names.py` holds this table to the code. Every name passes the CSN grammar. No object is a
process, and every quantity part ends in its base quantity. The table lists exactly the names the wrapper can
return, with their units and direction. Each status matches the registry.

| BMI name | in/out | units | status | closest registry name | model variable | meaning |
|---|---|---|---|---|---|---|
| `element_water~outgoing__volume_flow_rate` | out | m3 s-1 | new | `channel_water_x-section__volume_flow_rate` | `FLOW` | each element's outflow at the update's end |
| `element_water~outgoing__time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `FLOW-CUMULATIVE` | each element's outflow volume, running total |
| `element_water~outgoing__last-update_time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `FLOW-CUMULATIVE` | each element's outflow volume over the last update, as HEC-HMS integrated it |
| `subbasin_water__baseflow_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water__baseflow_volume_flux` | `FLOW-BASE` | subbasin baseflow at the update's end |
| `subbasin_water__direct_runoff_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water__runoff_volume_flux` | `FLOW-DIRECT` | subbasin direct runoff (the transform's outflow) at the update's end |
| `land_vegetation_canopy_water__depth` | in, out | m | new | | `STORAGE-CANOPY`; sets `Canopy Storage` in the saved state | water held on the canopy |
| `land_surface_depression_water__depth` | in, out | m | new | `land_surface_water__depth` | `STORAGE-SURFACE`; sets `Surface Storage` in the saved state | water held in surface depressions |
| `soil_water__depth` | in, out | m | new | `soil_water__volume_fraction` | `STORAGE-SOIL`; sets `Soil Storage` in the saved state | soil moisture accounting's soil store |
| `groundwater_layer~first_water__depth` | in, out | m | new | | `STORAGE-GW-1`; sets the first `Groundwater Storage` in the saved state | soil moisture accounting's first groundwater layer |
| `groundwater_layer~second_water__depth` | in, out | m | new | | `STORAGE-GW-2`; sets the second `Groundwater Storage` in the saved state | soil moisture accounting's second groundwater layer |
| `soil_water__moisture_deficit_depth` | out | m | new | | `MOISTURE DEFICIT` | the soil moisture deficit (deficit and constant loss) |
| `atmosphere_water__time_integral_of_precipitation_leq-volume_flux` | out | m | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `PRECIP-INC` | subbasin precipitation, running total |
| `atmosphere_water__last-update_time_integral_of_precipitation_leq-volume_flux` | out | m | new | `atmosphere_water__one-day_time_integral_of_precipitation_leq-volume_flux` | `PRECIP-INC` | subbasin precipitation over the last update |
| `land_surface_water__time_integral_of_runoff_volume_flux` | out | m | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `PRECIP-EXCESS` | excess precipitation (the loss method's runoff), running total |
| `land_surface_water__last-update_time_integral_of_runoff_volume_flux` | out | m | new | `land_surface_water__runoff_volume_flux` | `PRECIP-EXCESS` | excess precipitation over the last update |
| `land_surface_water__time_integral_of_loss_volume_flux` | out | m | new | | `PRECIP-LOSS` | the loss method's losses, running total |
| `land_surface_water__last-update_time_integral_of_loss_volume_flux` | out | m | new | | `PRECIP-LOSS` | the loss method's losses over the last update |
| `soil_surface_water__time_integral_of_infiltration_volume_flux` | out | m | registry | | `INFILTRATION` | infiltration into the soil, running total |
| `soil_surface_water__last-update_time_integral_of_infiltration_volume_flux` | out | m | new | `soil_surface_water__time_integral_of_infiltration_volume_flux` | `INFILTRATION` | infiltration into the soil over the last update |
| `land_surface_water__time_integral_of_potential_evapotranspiration_volume_flux` | out | m | new | `land_surface_water__potential_evaporation_volume_flux` | `ET-POTENTIAL` | potential ET, running total |
| `land_surface_water__last-update_time_integral_of_potential_evapotranspiration_volume_flux` | out | m | new | `land_surface_water__potential_evaporation_volume_flux` | `ET-POTENTIAL` | potential ET over the last update |
| `land_vegetation_canopy_water__time_integral_of_evaporation_volume_flux` | out | m | new | `land_surface_water__evaporation_volume_flux` | `ET-CANOPY` | canopy ET, running total; with soil moisture accounting it holds the soil's ET too |
| `land_vegetation_canopy_water__last-update_time_integral_of_evaporation_volume_flux` | out | m | new | `land_surface_water__evaporation_volume_flux` | `ET-CANOPY` | canopy ET over the last update, as above |
| `land_surface_depression_water__time_integral_of_evaporation_volume_flux` | out | m | new | `land_surface_water__evaporation_volume_flux` | `ET-SURFACE` | evaporation from surface depressions, running total |
| `land_surface_depression_water__last-update_time_integral_of_evaporation_volume_flux` | out | m | new | `land_surface_water__evaporation_volume_flux` | `ET-SURFACE` | evaporation from surface depressions over the last update |
| `soil_water__time_integral_of_evapotranspiration_volume_flux` | out | m | new | `land_vegetation_canopy_water__transpiration_volume_flux` | `ET-SOIL` | ET from the soil, running total, where the run writes it |
| `soil_water__last-update_time_integral_of_evapotranspiration_volume_flux` | out | m | new | `land_vegetation_canopy_water__transpiration_volume_flux` | `ET-SOIL` | ET from the soil over the last update |
| `soil_water__time_integral_of_percolation_volume_flux` | out | m | new | `soil_water_sat-zone_top__time_integral_of_recharge_volume_flux` | `PERC-SOIL` | percolation from the soil to groundwater layer 1, running total |
| `soil_water__last-update_time_integral_of_percolation_volume_flux` | out | m | new | `soil_water_sat-zone_top__recharge_volume_flux` | `PERC-SOIL` | percolation from the soil to groundwater layer 1 over the last update |
| `soil_water_sat-zone_top__time_integral_of_recharge_volume_flux` | out | m | registry | | `AQUIFER RECHARGE` | water percolating out of the lowest groundwater layer and leaving HEC-HMS, running total |
| `soil_water_sat-zone_top__last-update_time_integral_of_recharge_volume_flux` | out | m | new | `soil_water_sat-zone_top__recharge_volume_flux` | `AQUIFER RECHARGE` | the same over the last update |
| `groundwater_layer~first_water~outgoing__time_integral_of_volume_flux` | out | m | new | `land_surface_water__baseflow_volume_flux` | `OUTFLOW-GW-1` | layer 1's lateral outflow to its baseflow reservoir, running total |
| `groundwater_layer~first_water~outgoing__last-update_time_integral_of_volume_flux` | out | m | new | `land_surface_water__baseflow_volume_flux` | `OUTFLOW-GW-1` | layer 1's lateral outflow over the last update |
| `groundwater_layer~second_water~outgoing__time_integral_of_volume_flux` | out | m | new | `land_surface_water__baseflow_volume_flux` | `OUTFLOW-GW-2` | layer 2's lateral outflow to its baseflow reservoir, running total |
| `groundwater_layer~second_water~outgoing__last-update_time_integral_of_volume_flux` | out | m | new | `land_surface_water__baseflow_volume_flux` | `OUTFLOW-GW-2` | layer 2's lateral outflow over the last update |
| `groundwater_layer~first_water__time_integral_of_percolation_volume_flux` | out | m | new | `soil_water_sat-zone_top__recharge_volume_flux` | `PERC-GW-1` | percolation from layer 1 to layer 2, running total |
| `groundwater_layer~first_water__last-update_time_integral_of_percolation_volume_flux` | out | m | new | `soil_water_sat-zone_top__recharge_volume_flux` | `PERC-GW-1` | percolation from layer 1 to layer 2 over the last update |
| `groundwater_layer~first_water__baseflow_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water__baseflow_volume_flux` | `FLOW-BASE-1` | layer 1's linear reservoir baseflow at the update's end |
| `groundwater_layer~second_water__baseflow_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water__baseflow_volume_flux` | `FLOW-BASE-2` | layer 2's linear reservoir baseflow at the update's end |
| `land_vegetation_canopy_water__time_integral_of_throughfall_volume_flux` | out | m | new | `land_vegetation_canopy_water__throughfall_volume_flux` | `EXCESS-CANOPY` | water leaving the canopy for the snowpack or the ground, running total |
| `land_vegetation_canopy_water__last-update_time_integral_of_throughfall_volume_flux` | out | m | new | `land_vegetation_canopy_water__throughfall_volume_flux` | `EXCESS-CANOPY` | the same over the last update |
| `snowpack__liquid-equivalent_depth` | out | m | registry | | `SWE` | the snowpack's water equivalent (its frozen water only), area-weighted over the subbasin's elevation bands |
| `snowpack_water~liquid__depth` | out | m | new | `snowpack_water~liquid__volume_fraction` | `LIQUID WATER` | liquid water held in the snowpack, apart from its SWE |
| `snowpack__cold_content_liquid-equivalent_depth` | out | m | new | `snowpack__cold_content` | `COLD CONTENT` | the water the pack's cold would freeze, negative, as HEC-HMS writes it |
| `land_surface~snow-covered__area_fraction` | out | 1 | new | `region_state_land~snow-covered__area_fraction` | `SNOW COVERED AREA PERCENT` | share of the subbasin covered by snow (HEC-HMS's percent / 100) |
| `land_surface_water__time_integral_of_rain-and-snowmelt_volume_flux` | out | m | new | `snowpack_meltwater__volume_flux` | `PRECIP-LWASS` | liquid water reaching the ground (rain on bare ground and what drains from the pack), running total |
| `land_surface_water__last-update_time_integral_of_rain-and-snowmelt_volume_flux` | out | m | new | `snowpack_meltwater__volume_flux` | `PRECIP-LWASS` | the same over the last update |
| `atmosphere_bottom_air__last-update_time_average_of_temperature` | out | degC | new | `atmosphere_bottom_air__temperature` | `TEMPERATURE-AIR` | subbasin air temperature, the mean over the last update of HEC-HMS's period averages |
| `reservoir_water_surface__elevation` | out | m | new | `channel_water_surface__elevation` | `ELEVATION` | reservoir pool elevation at the update's end |
| `reservoir_water__volume` | out | m3 | new | `channel_water__volume` | `STORAGE` | reservoir storage at the update's end |
| `channel_water__diversion_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water_sink__volume_flow_rate` | `FLOW-DIVERSION` | the flow a diversion took, at the update's end |
| `atmosphere_water__precipitation_leq-volume_flux` | in, out | m s-1 | registry | | a precipitation gage's series | rain on a precipitation gage the met model reads, constant over each following update |
| `boundary_water__volume_flow_rate` | in, out | m3 s-1 | new | `land_surface_water_source__volume_flow_rate` | the series of a flow gage sources read | the flow a source (gage flow) adds, constant over each following update |
| `channel_water__diversion_demand_volume_flow_rate` | in, out | m3 s-1 | new | `land_surface_water_sink__volume_flow_rate` | the series of a flow gage specified diversions read | the flow a specified diversion asks for, constant over each following update; HEC-HMS takes at most the diversion's inflow |
| `atmosphere_bottom_air__temperature` | in, out | degC | registry | | a temperature gage's series | air temperature on a temperature gage the met model reads, constant over each following update |
| `land_surface_water__potential_evapotranspiration_volume_flux` | in, out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | an ET gage's series (`Specified ET`) | potential ET on an ET gage the met model reads, constant over each following update |
