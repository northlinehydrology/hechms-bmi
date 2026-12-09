# Changelog

## Unreleased

First version, exploratory (phase 1): no BMI class yet.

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
