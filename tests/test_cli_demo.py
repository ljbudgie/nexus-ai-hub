"""Tests for the ``nexus demo knock`` command line."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from nexus_ai_hub.cli import main
from nexus_ai_hub.schema import DeliveryReceipt, PerceptualEvent, verify_receipt


class TestDemoKnockCli:
    def test_confirmed_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["demo", "knock"]) == 0
        out = capsys.readouterr().out
        assert "1. Detected:  openhear detected door knock" in out
        assert "2. Sent:" in out
        assert "3. Confirmed:" in out
        assert "Device can confirm playback: yes" in out
        assert "verified" in out

    def test_unconfirmed_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["demo", "knock", "--unconfirmed"]) == 0
        out = capsys.readouterr().out
        assert "3. Unconfirmed:" in out
        assert "cannot confirm playback" in out
        assert "Device can confirm playback: no" in out

    @pytest.mark.parametrize("flags", [[], ["--unconfirmed"]])
    def test_json_output(self, capsys: pytest.CaptureFixture[str], flags: list[str]) -> None:
        assert main(["demo", "knock", "--json", *flags]) == 0
        data = json.loads(capsys.readouterr().out)
        assert [s["stage"] for s in data["stages"]][:2] == ["detected", "sent"]
        expected = "unconfirmed" if flags else "confirmed"
        assert data["stages"][2]["stage"] == expected
        assert data["receipt"]["status"] == expected
        event = PerceptualEvent.from_dict(data["event"])
        assert verify_receipt(DeliveryReceipt.from_dict(data["receipt"]), event=event)
        assert data["receipt_valid"] is True

    def test_demo_requires_name(self) -> None:
        with pytest.raises(SystemExit):
            main(["demo"])

    def test_console_script_runs(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "nexus_ai_hub.cli", "demo", "knock"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0
        assert "3. Confirmed:" in result.stdout

    def test_installed_nexus_command(self) -> None:
        exe = shutil.which("nexus")
        if exe is None:
            pytest.skip("nexus console script is not on PATH")
        result = subprocess.run(
            [exe, "demo", "knock", "--unconfirmed", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0
        assert json.loads(result.stdout)["receipt"]["status"] == "unconfirmed"
