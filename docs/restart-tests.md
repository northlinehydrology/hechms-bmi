# Restart tests (Dec 9, 2026)

The tests that showed HEC-HMS can be stepped one window at a time through its own saved states, before the BMI was
written. `scripts/restart_test.py` runs each of HEC's sample projects (from the `samples.zip` that ships with
HEC-HMS 4.14) unbroken, then as a chain of windows, each started from the state HEC-HMS saved at the end of the one
before, all in one HEC-HMS session. It compares every time series HEC-HMS wrote, at every element and time, and the
final saved states. HEC-HMS 4.14's macOS build, on an Apple silicon Mac under Rosetta, with the machine otherwise
busy (load about 20 on 14 cores).

## Method

- **Unbroken.** The sample's run over its control's whole period, saving its state at the end (`full_end`).
- **Windows.** The same run with the control set to each window in turn: the first from the basin's initial
  conditions, each later one with `Start State Name` set to the state the last window saved at its end, and each
  writing its own DSS file.
- **Stitched.** Window k gives the times after its start up to its end (the first window also gives its start).
  HEC-HMS's cumulative series start again from 0 in each window, so they are stitched by adding the last window's
  final value.
- **Compared.** Every record in the unbroken run's DSS file, at every shared time: the largest difference, the share
  of values bit-identical, and the totals. Then the final saved states, number by number. Precipitation and ET in
  the met model's own DSS file were compared for Tifton separately.

## Results

| Sample | Run | Windows | Elements | Flows | Other series | Final state |
|---|---|---|---|---|---|---|
| Tifton (ARS watershed 74006, Georgia) | Jan-Jun 1970, hourly | 180 daily | 1 subbasin, 1 junction | **all identical** (34,566 values) | **all identical** (86,407 values: soil, groundwater, canopy and surface storage, percolation, infiltration, excess, ET, recharge) | identical (163 lines) |
| Tenk (Illinois River, Oklahoma) | 17-21 Jan 1996, hourly | 5 daily | 4 gridded subbasins, 5 reaches, 5 junctions | within 2.0e-12 cfs (9e-16 of the peak); 94% identical | all identical | 41 of 10,917 lines differ, each by one or two bits |
| Castro (Castro Valley, California), recording gage only | 16 Jan 1973, 03:00-09:55, 5 minutes | 7 hourly | 4 subbasins, 2 reaches, 3 junctions | within 1.1e-16 cfs; 97% identical | all identical | 1 of 821 lines differs, by one bit |
| River Bend (detention basin with a pump), "Minimum Facility + Pump" | 1951, hourly | 365 daily | 2 subbasins, a reach, a reservoir with a pump, a junction | subbasins, reach and pump identical; reservoir outflow within 1.1e-11 cfs (5e-14 of the peak); 99% identical | reservoir elevation within 2.7e-13 ft, storage within 1.1e-11 acre-ft; the rest identical | identical (110 lines) |

Cumulative series (each element's `FLOW-CUMULATIVE`, `PRECIP-LOSS-CUM`, ...) agree to about 1e-14 relative or better
in all four; that is the stitching's own addition. Tifton's precipitation and reference ET in the met DSS file are identical
(4,320 hours each).

- **The state carries everything.** In Tifton, where the state is soil moisture accounting, the Clark transform's
  queued runoff and the linear-reservoir baseflow, 180 daily restarts give the unbroken run bit for bit.
- **The only differences are single bits, and they don't grow.** Tenk's and Castro's come from recession baseflow
  (`Initial Baseflow`) and the routing reaches' subreach outflows, which HEC-HMS writes as exact doubles but
  evidently recomputes from them when it starts; the saved value comes back one bit off (Castro: 0.013715339901379195
  against ...197). Over Tenk's five days the worst flow difference is 2e-12 cfs.
- **The reservoir and its pump carry across days.** River Bend's pump ran (198 cfs at its peak; three of the daily
  states caught it on) and its flow is identical in every hour of 1951. The reservoir's outflow, elevation and
  storage differ by single bits, from the elevation HEC-HMS restarts from.
- **Cost.** About 2.2 to 4.7 s a window here: almost all of it HEC-HMS's fixed cost per compute, not the simulation.
  Tifton: 20 s unbroken for 180 days, 2.56 s a day as windows (7.7 min). River Bend: 226 s unbroken for a year,
  3.66 s a day (22 min). The JVM starts once (about 10 s).

## Two problems found on the way

- **Total-storm gages.** Castro's met model weights two "Total Storm" gages, whose storm depths HEC-HMS spreads over
  whatever period is computed. In windows, each window took the whole storm: 882 cfs more at Subbasin-3 in the first
  hour. So Castro was tested on its recording gage alone (`castro_recording` in the script), and the BMI will refuse
  met models that scale to the run's length (`docs/hechms-notes.md`).
- **A window past the gage's data.** Castro's recording gage ends at about 10:00. Windows after it had no valid
  value at all; HEC-HMS logged `ERROR 10308` but computed anyway and wrote values near 1e38 into the results and the
  state, which the next window carried. The test ends at 09:55; the BMI will stop on an error in the log.
- **A state HEC-HMS can't read back.** River Bend's second window aborted (`WARNING 15303`, no other message):
  HEC-HMS had saved the reservoir pump's last switch time as `null`. Dropping that line lets the window run
  (`Project.repair_state`). The line was dropped from 129 of the 364 states, and the chain still matched the
  unbroken run, pump flow included, so nothing depended on it.

## Through the BMI (Dec 10, 2026)

The same samples stepped through `HecHmsBmi` (`scripts/bmi_check.py`): after every update, each output variable
against the unbroken run at the same time. Flows and stores at the update's end; depths as the sum of HEC-HMS's
incremental series over the update; outflow volumes as the difference of the unbroken run's cumulative volume.

| Sample | Updates | Seconds per update | Result |
|---|---|---|---|
| Tifton | 180 daily | 3.6 | all 20 variables identical at every update, but outflow volume (5.7e-15 relative) |
| River Bend | 365 daily | 5.2 | subbasins, reach and junction identical; reservoir outflow within 4.6e-14 m3 s-1, elevation within 3.2e-14 m, storage within 9.6e-9 m3 (5e-15 relative) |
| Tenk | 5 daily | 6.1 | flows identical or within 7.1e-15 m3 s-1; every depth identical |
| Castro | 7 hourly | 3.3 | all identical but one subbasin's baseflow (3.5e-18 m3 s-1) |
| Tifton with snow, Hamon ET (`tifton_snow`, 1 January to 1 April) | 90 daily | 3.6 | all 27 variables identical until the pack melts (2 March), then within 2.1e-15 relative: SWE within 5.6e-17 m, the pack's liquid water within 9e-19 m, cold content within 2.8e-17 m, outlet flow within 3.6e-15 m3 s-1; air temperature, snow cover and potential ET identical at every update |
| Tifton with snow, ET from a gage (`tifton_snow_et_gage`, the same months) | 90 daily | 3.4 | within 3.0e-15 relative; SWE within 4.2e-17 m, outlet flow within 1.8e-15 m3 s-1; air temperature and potential ET identical |

With snow, `bmi_check.py` also balances the pack every update: the change in its SWE plus its liquid water against
throughfall less rain and snowmelt. It closes to 7.1e-17 m (Hamon) and 5.9e-17 m (gage ET). HEC-HMS's SWE alone
leaves out the pack's liquid water: the first run of the check, on SWE alone, was off by up to 5.2 mm in a day.

The reservoir's differences are the single-bit ones the restart test found. The outflow volumes' (at most 3e-14
relative) come from the reference: the unbroken run's volume over a day is the difference of two cumulative totals
much larger than it, while HEC-HMS's own total in each window starts from 0. The Mac was heavily loaded during these
runs (load average over 100), so the times are slow; `initialize` took 16 to 23 s (the JVM's start and the first two
steps computed to find the run's outputs).

## Snow (Dec 10, 2026)

None of HEC's samples has snow, so `scripts/snow_sample.py` builds one from Tifton: temperature-index snowmelt in
two elevation bands (60% of the area at 300 ft starting bare, 40% at 500 ft starting with 1 in of snow water
equivalent), air temperature from a gage, and ET from Hamon (computed from that temperature) or from an ET gage. The
temperature is invented: 18 F on 1 January, warming 0.3 F a day, with a 9 F daily swing, so Tifton's January and
February rain builds a pack of about 6 in that melts through March. `scripts/restart_test.py tifton_snow
tifton_snow_et_gage` runs the same chain of 180 daily windows as Tifton above, and also compares the met model's own
DSS file (precipitation, reference ET, air temperature).

| Case | Windows | Series | Snowpack | Flows | Final state |
|---|---|---|---|---|---|
| `tifton_snow` (Hamon ET) | 180 daily, Jan-Jun 1970 | 95 records (subbasin, each band, junction), 410,447 values, 83% bit-identical | SWE within 2.0e-15 in, liquid water within 8e-17 in, cold content within 1.3e-15 in, melt-rate ATI within 7e-14 F-day, cold-content ATI identical | within 2.6e-13 cfs (1.7e-16 of the peak) | 2 of 195 lines differ, each by one bit |
| `tifton_snow_et_gage` (ET from a gage) | 180 daily, Jan-Jun 1970 | 95 records, 410,447 values, 87% bit-identical | SWE within 1.8e-15 in, liquid water within 1.4e-15 in, cold content within 1.8e-15 in, melt-rate ATI within 1.4e-14 F-day, cold-content ATI identical | within 1.1e-13 cfs (8e-17 of the peak) | identical (195 lines) |

- **The snowpack carries across days.** Each band's pack is in the state HEC-HMS saves (`docs/hechms-notes.md`), and
  windows started from it give the unbroken run through accumulation, mid-winter melt and the spring melt-out.
- **Identical until the melt.** Every value of the first 60 windows (55 with gage ET), January and February with the
  pack building, is bit-identical. From late February, as the pack melts, single-bit differences appear in band 2's
  stores and pass to the flows; they don't grow (the worst flow difference in June is 1.4e-14 cfs). With Hamon ET the
  final states differ in one groundwater storage and one baseflow residual, each in its last bit; with gage ET they
  are identical.
- **The met model's series are identical:** precipitation, reference ET, and the air temperature at every hour, and
  its daily mean, maximum and minimum.
- **ET from the gage reaches HEC-HMS exactly:** potential ET identical in every hour, as with Hamon.
- **Cost.** 3.9 to 4.2 s a window; 99 to 142 s unbroken for six months, on a Mac under heavy load (load average 100
  to 360).

## Series and saved runs (Dec 12, 2026)

`scripts/series_restart_check.py` checks the two things 0.3.0 adds, on HEC's samples and the Saline-Raisin study's
Upper Saline model (7 subbasins, 3 reaches, 3 junctions, 2 sewer plant sources and 3 well diversions, hourly,
gridMET weather on precipitation, temperature and ET gages; `/Users/andrew/repos/saline-raisin-study/data/hms/project`),
each from its control's start, a day an update (Castro: an hour), on HEC-HMS 4.14's macOS build under Rosetta.

1. **Series.** Each update's `series(element, "FLOW")` for every element, joined over the updates, against one
   unbroken HEC-HMS run's `FLOW` at every hour; each update's first point against the update before's last; and
   each update's `volume` (HEC-HMS's `FLOW-CUMULATIVE` at its end) against the trapezoid of its points.
2. **Saved and continued.** The run stepped through the BMI with inputs set on every third update and held between
   (rain, air temperature, ET and flow gages, where the run has them), NaN on every seventh (the gage's own series
   again), and the soil water set after the save's update, so the save carries held inputs and a state not yet
   written. Saved halfway; the first process's run folder deleted; a new Python process initializes the model,
   `load_state`s and runs the rest. Every output variable after every update, and every series of every update
   (times, values, volume), against the same run never stopped, compared with tolerance 0.

| Case | Updates | Saved after | Restarted against the run never stopped | Series joined against one unbroken HEC-HMS run | Volume against trapezoid |
|---|---|---|---|---|---|
| Tifton | 30 daily | 15 | **bit-identical** (31,860 values) | all 1,442 points identical | within 3.7e-16 relative |
| River Bend (reservoir with a pump) | 30 daily | 15 | **bit-identical** (57,660 values) | 4,807 of 5,047 identical; within 3.0e-13 m3 s-1 | within 5.3e-16 |
| Tenk (gridded rain) | 5 daily | 2 | **bit-identical** (13,076 values) | 1,588 of 1,680 identical; within 5.7e-14 m3 s-1 | within 7.2e-16 |
| Castro (recording gage) | 7 hourly | 3 | **bit-identical** (10,657 values) | all 756 identical | within 4.0e-16 |
| Tifton with snow (Hamon ET) | 70 daily, through the melt | 35 | **bit-identical** (211,960 values) | 3,076 of 3,362 identical; within 3.6e-15 m3 s-1 | within 4.3e-16 |
| Upper Saline (Saline-Raisin study) | 60 daily, Jan-Feb 2013 | 30 | **bit-identical** (956,700 values) | 25,632 of 25,938 identical; within 6.7e-16 m3 s-1 | within 5.6e-16 |

- **A run saved and continued in another process is the run that never stopped,** bit for bit, on every case:
  flows, stores, depths, snowpack, reservoirs, running totals and every point of every series. Both runs read the
  same files at every update (the saved state is HEC-HMS's own file, and the inputs are written again from the held
  values), so nothing is left to round.
- **The series are HEC-HMS's.** Each update's first point is the last update's last, in every case. Joined, they are
  the unbroken run's flow, identical where the windowed run is (Tifton, Castro) and otherwise within the single-bit
  differences the windows themselves have (above).
- **HEC-HMS 4.14 integrates its flow as a trapezoid.** Over every update and element, `FLOW-CUMULATIVE` equals the
  trapezoid of the `FLOW` points to rounding: at most 7.2e-16 relative. So a coupling that books the gap between
  HEC-HMS's volume and the trapezoid of the points it hands on (the HEC-RAS slot's `:shape`) books rounding only.
- **Without the waiting state the restart is wrong,** as it should be: `tests/test_bmi.py`
  (`test_save_and_load_continue_bit_for_bit`) drops the soil water set before the save from the loaded model, and
  the next update's soil water differs; the test would see a save that lost it.
- **Cost.** Saving and loading copy one state file and the variables (well under a second here). Saline: 64 s for
  the 60 days unbroken in HEC-HMS; 71 s for the second process's 30 updates, its `initialize` included.

## Open questions

- Gridded rain set per window (Tenk reads HRAP grids from `hrap.dss`).
- Whether HEC-HMS's fixed cost per compute can be cut (fewer output series; a Linux x86-64 machine).
- HEC-HMS 4.14's Linux build, natively and in a container.
