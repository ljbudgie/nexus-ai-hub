"""The documented second-alert example runs as written."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "second_alert_example.py"


def test_second_alert_example_runs(capsys: pytest.CaptureFixture[str]) -> None:
    runpy.run_path(str(EXAMPLE), run_name="__main__")
    out = capsys.readouterr().out
    assert out.count("smoke alarm") >= 2
    assert "valid=True" in out
    assert "logging-wristband" in out
