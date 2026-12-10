"""Fixtures: HEC-HMS and HEC's sample projects.

Tests that run HEC-HMS need it ($HECHMS_HOME: the HEC-HMS-4.x.app bundle on macOS or the Linux folder holding
hms.jar; default work/hms/HEC-HMS-4.14.app) and HEC's samples unpacked from its samples.zip ($HECHMS_SAMPLES,
default work/samples/samples). Without them they are skipped. Neither is in this repository.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("HECHMS_HOME", ROOT / "work" / "hms" / "HEC-HMS-4.14.app"))
SAMPLES = Path(os.environ.get("HECHMS_SAMPLES", ROOT / "work" / "samples" / "samples"))


@pytest.fixture(scope="session")
def engine():
    from hechms_bmi.engine import Engine

    if not HOME.exists():
        pytest.skip(f"no HEC-HMS at {HOME} (set HECHMS_HOME)")
    eng = Engine(HOME)
    yield eng
    eng.close()


@pytest.fixture
def sample(tmp_path):
    """sample("castro") -> a fresh copy of HEC's sample project, as a Project."""
    from hechms_bmi.project import Project

    made = []

    def make(name: str) -> Project:
        src = SAMPLES / name
        if not src.is_dir():
            pytest.skip(f"HEC-HMS sample {name} not in {SAMPLES} (set HECHMS_SAMPLES)")
        made.append(name)
        dst = tmp_path / f"{name}{len(made)}"
        shutil.copytree(src, dst)
        return Project.find(dst)

    return make
