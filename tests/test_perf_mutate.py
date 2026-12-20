"""tools/perf/mutate.py: generación de mutaciones de claves de caché."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "perf"))

import mutate  # noqa: E402


def test_split_respects_brackets_strings_and_comments():
    text = """w, h, f(a, b),
        tuple((p.name, p.color) for p in ps),  # un comentario, con coma
        "x,y", [1, 2], {3: 4}"""
    assert mutate.split_top_level(text) == [
        "w", "h", "f(a, b)", "tuple((p.name, p.color) for p in ps)", '"x,y"', "[1, 2]", "{3: 4}",
    ]


def test_key_must_be_unique_and_have_several_elements():
    source = "key = (a, b)\n"
    with pytest.raises(SystemExit):
        mutate.build_mutations(source, ["a, b, c"], [])  # no aparece
    with pytest.raises(SystemExit):
        mutate.build_mutations("x = (a)\n", ["a"], [])  # un solo elemento


def test_removed_elements_and_custom_mutations():
    source = "key = (alpha, beta, gamma)\nif guard:\n    pass\n"
    mutations = mutate.build_mutations(source, ["alpha, beta, gamma"], ["if guard:=>if True:"])
    assert [m[1] for m in mutations] == [
        "key = (beta, gamma)\nif guard:\n    pass\n",
        "key = (alpha, gamma)\nif guard:\n    pass\n",
        "key = (alpha, beta)\nif guard:\n    pass\n",
        "key = (alpha, beta, gamma)\nif True:\n    pass\n",
    ]
