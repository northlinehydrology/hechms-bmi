# Contributing

hechms-bmi is a standalone BMI for HEC-HMS: any BMI framework or driver can use it. It was written so that HEC-HMS
can run a day at a time beside other models and be coupled through a daily ledger that must conserve, as
[Basin Ledger](https://github.com/northlinehydrology/basinledger) does. So the promise it makes is: **every value
is HEC-HMS's own, from HEC's unchanged program, in SI converted exactly, and every input is the value HEC-HMS took.**

## Ways to contribute

- **Report a bug.** Open an issue with your HEC-HMS version, platform and Python, what you ran and what happened. A
  small public project that shows it is the most useful thing to attach.
- **Share a test project.** The tests run on HEC's samples. Public projects with snow, reservoirs with specified
  releases, sources, diversions, gridded states or SI units would widen them most.
- **Ask for a variable or input.** Say what you want to read or set, where HEC-HMS keeps it, and what you would check
  it against.
- **Pull requests** are welcome for fixes, variables, tests and documentation. For a larger change (a new HEC-HMS
  version, Windows), open an issue first.

## Rules for changes

1. **HEC-HMS's numbers, not ours.** A volume is one HEC-HMS integrated, never an integral of its output the wrapper
   computes.
2. **HEC's program, unchanged, through its published interfaces.** The wrapper writes HEC-HMS's project files and
   reads its results, and calls only HEC's documented scripting API. HEC's terms forbid decompiling or reverse
   engineering HEC-HMS: findings come from experiments, the manual and the javadoc. No HEC software is in this
   repository or its packages.
3. **Inputs reach HEC-HMS exactly as read back.** A new input is written where HEC-HMS reads it (found by
   experiment, `docs/hechms-notes.md`), and reading it back gives the value as written.
4. **HEC-HMS's behavior is written down.** Anything a coupling has to know about (keywords, where a value is read,
   units, states) goes in `docs/hechms-notes.md` with how it was found and a test or script where one can hold it.
5. **Plain writing.** Documentation and comments say what the code does and why, plainly.

## Running the checks

```bash
uv sync
uv run pytest
```

Tests that run HEC-HMS need it and HEC's samples (README, Tests). CI runs the tests that need neither, on Linux, macOS
and Windows.

## Releasing

A release sets the version in `pyproject.toml`, `src/hechms_bmi/__init__.py` and `CITATION.cff`, gives
`CHANGELOG.md` a heading `## <version> (<date>)`, and pushes a tag `v<version>`. The publish workflow checks the four
agree, builds and checks the wheel on Linux, macOS and Windows, sends it to PyPI by trusted publishing, and makes a
GitHub release from the changelog's section, which Zenodo archives with a DOI.

## Conduct

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## License of contributions

Everything here is under the BSD 3-Clause license. By opening a pull request you agree to license your
contribution that way.
