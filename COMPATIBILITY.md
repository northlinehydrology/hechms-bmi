# HEC-HMS versions

hechms-bmi runs HEC's own HEC-HMS, unchanged, through its scripting interface. It relies on the file formats and
behavior in `docs/hechms-notes.md`: the run file's state keywords, what a saved state holds, where each input is read
and where results are written. HEC-HMS is closed source, so these are found by experiment for each version. A version
is supported only when that has been done and the suite passes on it.

| HEC-HMS | Build | Status | Tested on |
|---|---|---|---|
| 4.14 (Sep 2026) | macOS (x86-64, under Rosetta) | **Tested** (0.1.0) | macOS 14 arm64; HEC's Tifton, Castro, Tenk and River Bend samples, restarts and the BMI against unbroken runs |
| 4.14 | macOS (x86-64, under Rosetta) | **Tested** (0.2.0): snow, air temperature, ET | macOS 14 arm64; Tifton with temperature-index snow in two elevation bands, a temperature gage, and Hamon or gage ET (`scripts/snow_sample.py`): restarts and the BMI against unbroken runs |
| 4.14 | macOS (x86-64, under Rosetta) | **Tested** (0.2.1): long series through the session | macOS 14 arm64: 14-year hourly series written, and twenty read back in one call with a 512 MB heap, exactly; the same through Docker (`linux/amd64`) |
| 4.14 | Linux x86-64 | **Partly tested** | in Docker (`ubuntu:22.04`, `linux/amd64`, Rosetta) on macOS 14 arm64: a Tifton window bit-identical to the macOS build, results and state |
| 4.14 | Linux x86-64 | **Tested** (0.2.3): natively, each night | GitHub's `ubuntu-26.04` runner, HEC's Linux build from HEC's release: the suite with HEC-HMS (24 passed), and CSDMS's bmi-tester, every stage, on Tifton (52 passed, 30 skipped) |
| 4.14 | macOS (x86-64, under Rosetta) | **Tested** (0.3.0): series over an update, save and load | macOS 14 arm64; Tifton, River Bend, Tenk, Castro, Tifton with snow, and the Saline-Raisin study's Upper Saline model: runs saved and continued in a new process bit-identical to the run never stopped (`scripts/series_restart_check.py`) |
| 4.13 and earlier | | Not tested | — |

## Platforms

- **macOS:** HEC's macOS build, natively (Rosetta on Apple silicon).
- **Linux x86-64:** HEC's Linux build, natively (`runner = "native"`); tested each night in CI.
- **Elsewhere (Linux on ARM, or a Mac without the macOS build):** HEC's Linux build in an x86-64 container through
  Docker (`runner = "docker"`, image `ubuntu:22.04`). HEC-HMS 4.14's Linux libraries need glibc 2.29 or later, so
  `rockylinux:8` (2.28, hecras-bmi's image) fails to load its DSS library.
- **Windows:** HEC's Windows build is not supported yet (its install layout differs).

## Methods

Tested methods are the ones in HEC's four samples (`docs/restart-tests.md`) and, for snow and weather:

| Component | Tested | Not tested |
|---|---|---|
| Snowmelt (basin model, per subbasin) | `Temperature Index` in elevation bands, fixed dry melt rate | `Gridded Temperature Index`, ATI melt-rate tables, other snow methods |
| Air temperature (met model) | `Gage`, lapse rate method `None` | gridded temperature, lapse rate methods |
| Evapotranspiration (met model) | `Monthly Evaporation` (Tifton), `Hamon`, `Specified ET` (an ET gage) | gridded and other ET methods (Hargreaves, Priestley-Taylor, Penman-Monteith) |
| Other energy inputs (wind, radiation, dew point, pressure) | | not tested; not inputs |

The Linux build has not been run with snow.
