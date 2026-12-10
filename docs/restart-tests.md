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

The reservoir's differences are the single-bit ones the restart test found. The outflow volumes' (at most 3e-14
relative) come from the reference: the unbroken run's volume over a day is the difference of two cumulative totals
much larger than it, while HEC-HMS's own total in each window starts from 0. The Mac was heavily loaded during these
runs (load average over 100), so the times are slow; `initialize` took 16 to 23 s (the JVM's start and the first two
steps computed to find the run's outputs).

## Open questions

- Snow (temperature index), which none of HEC's samples has: its state and its temperature input.
- Gridded rain set per window (Tenk reads HRAP grids from `hrap.dss`).
- Whether HEC-HMS's fixed cost per compute can be cut (fewer output series; a Linux x86-64 machine).
- HEC-HMS 4.14's Linux build, natively and in a container.
