"""Tests for the adapter interface, simulated wristband, and OpenHear knock flow."""

from __future__ import annotations

from nexus_ai_hub.adapters import (
    SAMPLE_KNOCK,
    AlertAdapter,
    DeliveryTrace,
    DeviceAdapter,
    DeviceCapabilities,
    OpenHearKnockAdapter,
    SimulatedWristbandAdapter,
)
from nexus_ai_hub.cli import run_knock_demo
from nexus_ai_hub.schema import DeliveryReceipt, PerceptualEvent, verify_receipt


class TestSampleKnockDemo:
    def test_confirmed_path(self) -> None:
        trace = run_knock_demo()
        assert [stage.stage for stage in trace.stages] == ["detected", "sent", "confirmed"]
        assert trace.status == "confirmed"
        assert trace.event.event_type == "door_knock"
        assert trace.event.source == "openhear"
        assert trace.receipt.confirmer_type == "device"
        assert trace.receipt.details["haptic_pattern"] == "double_pulse"
        assert trace.receipt_valid

    def test_unconfirmed_path_says_so_plainly(self) -> None:
        trace = run_knock_demo(unconfirmed=True)
        assert [stage.stage for stage in trace.stages] == ["detected", "sent", "unconfirmed"]
        assert trace.status == "unconfirmed"
        assert "cannot confirm playback" in trace.stages[2].summary
        assert trace.receipt_valid


class TestSimulatedWristband:
    def test_satisfies_device_protocol(self) -> None:
        assert isinstance(SimulatedWristbandAdapter(), DeviceAdapter)

    def test_records_played_patterns(self) -> None:
        band = SimulatedWristbandAdapter()
        event = PerceptualEvent.create("doorbell", "openhear")
        receipt = band.deliver(event)
        assert receipt.status == "confirmed"
        assert band.played == [{"event_id": event.event_id, "haptic_pattern": "long_pulse"}]

    def test_unknown_event_gets_default_pattern(self) -> None:
        receipt = SimulatedWristbandAdapter().deliver(PerceptualEvent.create("kettle", "x"))
        assert receipt.details["haptic_pattern"] == "single_pulse"

    def test_failure_path(self) -> None:
        band = SimulatedWristbandAdapter(fail=True)
        receipt = band.deliver(PerceptualEvent.create("door_knock", "openhear"))
        assert receipt.status == "failed"
        assert band.played == []
        assert verify_receipt(receipt)

    def test_hmac_signed_receipts(self) -> None:
        band = SimulatedWristbandAdapter(signing_key=b"k")
        receipt = band.deliver(PerceptualEvent.create("door_knock", "openhear"))
        assert receipt.signature_algorithm == "hmac-sha256"
        assert verify_receipt(receipt, b"k")


class TestOpenHearKnockAdapter:
    def test_satisfies_alert_protocol(self) -> None:
        assert isinstance(OpenHearKnockAdapter(), AlertAdapter)

    def test_converts_wifi_endpoint_payload(self) -> None:
        event = OpenHearKnockAdapter().to_event(
            {"event_type": "door_knock", "facts": "Someone at the door", "user_id": "local"}
        )
        assert event.event_type == "door_knock"
        assert event.source == "openhear"
        assert event.confidence == 1.0
        assert event.payload["user_id"] == "local"
        assert event.validate() == []

    def test_sample_knock_confidence(self) -> None:
        event = OpenHearKnockAdapter().to_event(SAMPLE_KNOCK)
        assert event.confidence == 0.97
        assert "confidence" not in event.payload

    def test_missing_event_type(self) -> None:
        assert OpenHearKnockAdapter().to_event({}).event_type == "unknown"


class PhoneFlashAdapter:
    """A custom second device written by an outside builder."""

    name = "phone-flash"
    capabilities = DeviceCapabilities(can_confirm_playback=False, output="visual")

    def deliver(self, event: PerceptualEvent) -> DeliveryReceipt:
        return DeliveryReceipt.issue(
            event,
            source=self.name,
            status="unconfirmed",
            confirmer=self.name,
            confirmer_type="device",
            details={"explanation": "Flash sent; this device cannot confirm playback."},
        )


class SmokeAlarmAdapter:
    """A custom second alert source written by an outside builder."""

    name = "smoke-alarm-sensor"

    def to_event(self, detection: dict[str, object]) -> PerceptualEvent:
        return PerceptualEvent.create("smoke_alarm", self.name, dict(detection), 0.99)

    def dispatch(self, detection: dict[str, object], device: DeviceAdapter) -> DeliveryTrace:
        event = self.to_event(detection)
        receipt = device.deliver(event)
        return DeliveryTrace(event=event, device=device.name, stages=(), receipt=receipt)


class TestSecondAlertAndDevice:
    def test_second_alert_through_reference_adapter(self) -> None:
        trace = OpenHearKnockAdapter().dispatch(
            {"event_type": "smoke_alarm", "facts": "Smoke alarm in the kitchen"},
            SimulatedWristbandAdapter(),
        )
        assert trace.event.event_type == "smoke_alarm"
        assert trace.receipt.details["haptic_pattern"] == "rapid_triple_pulse"
        assert trace.status == "confirmed"
        assert trace.receipt_valid

    def test_custom_device_adapter(self) -> None:
        device = PhoneFlashAdapter()
        assert isinstance(device, DeviceAdapter)
        trace = OpenHearKnockAdapter().dispatch(SAMPLE_KNOCK, device)
        assert trace.device == "phone-flash"
        assert trace.status == "unconfirmed"
        assert trace.stages[1].data["can_confirm_playback"] is False
        assert trace.receipt_valid

    def test_custom_alert_adapter(self) -> None:
        alerts = SmokeAlarmAdapter()
        assert isinstance(alerts, AlertAdapter)
        trace = alerts.dispatch({"zone": "kitchen"}, SimulatedWristbandAdapter())
        assert trace.event.source == "smoke-alarm-sensor"
        assert trace.event.payload == {"zone": "kitchen"}
        assert verify_receipt(trace.receipt, event=trace.event)
