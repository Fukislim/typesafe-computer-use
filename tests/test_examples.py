"""The offline example runs as shipped; the others at least import against the public surface."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_own_decision_model_example_runs(capsys):
    load("own_decision_model").main()
    assert capsys.readouterr().out.startswith("done after [\"clicked 'Pricing'\"] on the pricing page")


@pytest.mark.parametrize("name", ["embed_in_a_script", "headless_in_the_sandbox"])
def test_the_other_examples_import(name):
    assert callable(load(name).main)
