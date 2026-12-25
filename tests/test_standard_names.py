"""Every BMI variable's CSDMS Standard Name, held to docs/standard-names.md and the pinned registry.

The names a model has depend on its project, so the names the wrapper can return are taken from its own tables
(bmi.py: the result series it reads, the gage inputs, the states it sets), which is where initialize takes them
from. One test also initializes HEC's Tifton sample, and skips without HEC-HMS (conftest.py).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hechms_bmi.bmi import _RESULTS, _STATES, GAGE_INPUTS, HecHmsBmi, last_update

from conftest import HOME

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "standard-names.md"
REGISTRY = Path(__file__).resolve().parent / "data" / "csdms_names.txt"
# CSDMS Standard Names grammar (csdms/standard_names_registry README; standard_names package)
CSN = re.compile(r"^[a-z]([a-zA-Z0-9~-]|_(?!_))*(__)[a-z0-9]([a-z0-9~-]|_(?!_))*[a-z0-9]$")
# the words from CSDMS's list of process names (csdms.colorado.edu/wiki/CSN_Process_Names) that these names use. A
# process goes in the quantity part, before the base quantity; an object is never a process
PROCESSES = {"baseflow", "demand", "diversion", "evaporation", "evapotranspiration", "infiltration", "loss",
             "percolation", "precipitation", "recharge", "runoff", "throughfall"}
# the base quantity that ends every quantity part here
BASE = re.compile(r"(^|[_-])(volume_flow_rate|volume_flux|depth|volume|elevation|temperature|area_fraction)$")


def _wrapper_names() -> dict[str, tuple[str, str]]:
    """Every name the wrapper can return -> (in/out, units), from the tables initialize builds its variables from."""
    out: dict[str, tuple[str, str]] = {}
    for param, (name, _, how) in _RESULTS.items():
        if how in ("end", "mean"):
            out[name] = ("out", HecHmsBmi._units(param))
        else:
            units = "m3" if how == "volume" else "m"
            out[name] = out[last_update(name)] = ("out", units)
    for name, units, _ in GAGE_INPUTS.values():
        out[name] = ("in, out", units)
    for name in _STATES:
        out[name] = ("in, out", out[name][1])
    return out


def _registry() -> set[str]:
    lines = REGISTRY.read_text(encoding="utf-8").splitlines()
    return {ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")}


def _table() -> dict[str, dict[str, str]]:
    if not DOC.exists():
        pytest.skip(f"no {DOC} beside the tests (the wheel's check runs them outside the source tree)")
    rows: dict[str, dict[str, str]] = {}
    head = None
    for ln in DOC.read_text(encoding="utf-8").splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if head is None:
            head = cells
            continue
        if set(cells[0]) <= {"-", ":"}:
            continue
        row = dict(zip(head, (c.strip("`") for c in cells)))
        assert row["BMI name"] not in rows, f"{row['BMI name']} is listed twice"
        rows[row["BMI name"]] = row
    return rows


def test_names_follow_the_grammar():
    bad = [n for n in _wrapper_names() if not CSN.match(n)]
    assert not bad, f"not CSDMS Standard Names by the grammar: {bad}"


def test_processes_go_before_the_base_quantity():
    for name in _wrapper_names():
        obj, quantity = name.split("__")
        assert not PROCESSES & set(re.split(r"[_~-]", obj)), f"{name}: a process names the object"
        assert BASE.search(quantity), f"{name}: the quantity doesn't end in its base quantity"


def test_registry_is_the_pinned_one():
    reg = _registry()
    assert len(reg) == 3066
    assert "atmosphere_water__precipitation_leq-volume_flux" in reg


def test_table_lists_exactly_the_wrapper_names():
    table, names = _table(), _wrapper_names()
    assert sorted(set(names) - set(table)) == [], "names the wrapper returns that the table lacks"
    assert sorted(set(table) - set(names)) == [], "names in the table the wrapper doesn't return"
    for name, (direction, units) in names.items():
        assert table[name]["in/out"] == direction, name
        assert table[name]["units"] == units, name


def test_status_matches_the_registry():
    reg = _registry()
    for name, row in _table().items():
        assert row["status"] == ("registry" if name in reg else "new"), name
        close = row["closest registry name"]
        if row["status"] == "registry":
            assert close == "", f"{name} is on the registry; it needs no closest name"
        elif close:
            assert close in reg, f"{name}: {close} isn't on the registry"


def test_a_model_returns_names_in_the_table(sample):
    """Tifton, initialized: its inputs and outputs are in the table, with their units and direction."""
    if not HOME.exists():
        pytest.skip(f"no HEC-HMS at {HOME} (set HECHMS_HOME)")
    prj = sample("tifton")
    cfg = prj.folder.parent / "tifton-names.toml"
    cfg.write_text(f'project = "{prj.hms.as_posix()}"\nrun = "1970 simulation"\nhms = "{HOME.as_posix()}"\n'
                   'run_dir = "tifton-names-bmi"\n')
    m = HecHmsBmi()
    m.initialize(str(cfg))
    try:
        table, inputs = _table(), set(m.get_input_var_names())
        assert inputs <= set(m.get_output_var_names())
        for name in m.get_output_var_names():
            assert name in table, name
            assert table[name]["units"] == m.get_var_units(name), name
            assert table[name]["in/out"] == ("in, out" if name in inputs else "out"), name
    finally:
        m.finalize()
