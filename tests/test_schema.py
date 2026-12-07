from __future__ import annotations

import subprocess

import pytest
from pydantic import ValidationError

from tre import config
from tre.data.codebook import load_codebook


def test_labels_are_canonical_and_valid(points, statements):
    cb = load_codebook()
    for x in [*points, *statements]:
        for lab in x.labels.items:
            assert lab.dimension not in cb.renames  # renamed on load
            assert not cb.check_label(lab.phase, lab.object, lab.dimension, lab.side)


def test_renames_live_in_one_place(need_pool):
    """No old dimension name appears in code or prompts; the map is read from the codebook file."""
    old = list(load_codebook().renames)
    assert old
    paths = [str(config.REPO / d) for d in ("src", "scripts", "prompts", "phase0", "tests")]
    pats = [a for o in old for a in ("-e", o)]
    r = subprocess.run(["grep", "-rlF", "--exclude-dir=__pycache__", *pats, *paths], capture_output=True, text=True)
    assert r.stdout.strip() == "", r.stdout


def test_models_are_frozen(points):
    with pytest.raises(ValidationError):
        points[0].trigger = "unprompted"


def test_ranges(points):
    for p in points:
        a, b = p.turn_line_range
        assert 0 <= a < b
