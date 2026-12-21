"""Small, stable adapter interface for delivering alerts and recording receipts.

The contract is deliberately small so an outside builder can add a new device or
a new alert without cloning submodules, buying hardware, or connecting a model:

- A :class:`DeviceAdapter` has a `name`, `capabilities`, and a single method,
  `deliver(event)`, which returns a signed :class:`DeliveryReceipt`.
- An :class:`AlertAdapter` turns a detection (for example an OpenHear payload)
  into a versioned :class:`PerceptualEvent` and dispatches it through any
  :class:`DeviceAdapter`, returning a three-stage :class:`DeliveryTrace`:
  detected, sent, and confirmed or unconfirmed.

:class:`SimulatedWristbandAdapter` ships with the package so the whole flow can
be tested with no hardware at all.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from nexus_ai_hub.schema import DeliveryReceipt, PerceptualEvent, ReceiptStatus, verify_receipt

__all__ = [
    "DEFAULT_HAPTIC_PATTERNS",
    "SAMPLE_KNOCK",
    "AlertAdapter",
    "DeliveryStage",
    "DeliveryTrace",
    "DeviceAdapter",
    "DeviceCapabilities",
    "OpenHearKnockAdapter",
    "SimulatedWristbandAdapter",
]

#: Default haptic patterns by event type, matching the OpenHear wristband style.
DEFAULT_HAPTIC_PATTERNS: dict[str, str] = {
    "door_knock": "double_pulse",
    "doorbell": "long_pulse",
    "smoke_alarm": "rapid_triple_pulse",
    "phone_ringing": "short_repeat_pulse",
}

#: The built-in sample detection used by ``nexus demo knock``.
SAMPLE_KNOCK: dict[str, Any] = {
    "event_type": "door_knock",
    "facts": "Someone knocked at the front door",
    "confidence": 0.97,
    "source": "openhear",
}


@dataclass(frozen=True)
class DeviceCapabilities:
    """What a device can do.

    Attributes:
        can_confirm_playback: True if the device can report that the alert was
            actually played. If False, deliveries are recorded as
            ``unconfirmed`` rather than assumed to have played.
        output: The kind of output, for example ``haptic``.
    """

    can_confirm_playback: bool
    output: str = "haptic"


@runtime_checkable
class DeviceAdapter(Protocol):
    """A device that can receive an alert, such as a wristband."""

    @property
    def name(self) -> str:
        """A stable device name or id, recorded as the receipt confirmer."""
        ...

    @property
    def capabilities(self) -> DeviceCapabilities:
        """What the device can do, including whether it can confirm playback."""
        ...

    def deliver(self, event: PerceptualEvent) -> DeliveryReceipt:
        """Deliver ``event`` and return a signed receipt describing the outcome."""
        ...


@dataclass(frozen=True)
class DeliveryStage:
    """One stage of a delivery trace: ``detected``, ``sent``, or the device outcome."""

    stage: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return the stage as a plain dictionary."""
        return {"stage": self.stage, "summary": self.summary, "data": dict(self.data)}


@dataclass(frozen=True)
class DeliveryTrace:
    """The full detected, sent, confirmed (or unconfirmed) record of one delivery."""

    event: PerceptualEvent
    device: str
    stages: tuple[DeliveryStage, ...]
    receipt: DeliveryReceipt

    @property
    def status(self) -> ReceiptStatus:
        """The receipt status, for example ``confirmed`` or ``unconfirmed``."""
        return self.receipt.status

    @property
    def receipt_valid(self) -> bool:
        """True if the receipt verifies and refers to this trace's event."""
        return verify_receipt(self.receipt, event=self.event)

    def to_dict(self) -> dict[str, Any]:
        """Return the trace as a plain JSON-serialisable dictionary."""
        return {
            "event": self.event.to_dict(),
            "device": self.device,
            "stages": [stage.to_dict() for stage in self.stages],
            "receipt": self.receipt.to_dict(),
            "receipt_valid": self.receipt_valid,
        }


@runtime_checkable
class AlertAdapter(Protocol):
    """A source of alerts that dispatches events through a device adapter."""

    @property
    def name(self) -> str:
        """A stable name for this alert source."""
        ...

    def to_event(self, detection: Mapping[str, Any]) -> PerceptualEvent:
        """Convert a detection payload into a versioned perceptual event."""
        ...

    def dispatch(self, detection: Mapping[str, Any], device: DeviceAdapter) -> DeliveryTrace:
        """Convert, send, and return the three-stage trace plus the receipt."""
        ...


class SimulatedWristbandAdapter:
    """An in-memory wristband so the integration can be tested without hardware.

    Args:
        can_confirm_playback: If True (default), the simulated wristband reports
            that it played the haptic pattern and the receipt status is
            ``confirmed``. If False, it behaves like a device with no playback
            feedback: the receipt status is ``unconfirmed`` and the details say
            plainly that the device cannot confirm playback.
        name: Device name recorded as the receipt confirmer.
        signing_key: Optional HMAC-SHA256 secret for signing receipts.
        fail: If True, simulate a delivery failure (status ``failed``).
    """

    def __init__(
        self,
        can_confirm_playback: bool = True,
        *,
        name: str = "simulated-wristband",
        signing_key: bytes | None = None,
        fail: bool = False,
    ) -> None:
        self._name = name
        self._capabilities = DeviceCapabilities(can_confirm_playback=can_confirm_playback)
        self._signing_key = signing_key
        self._fail = fail
        self.played: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        """The simulated device name."""
        return self._name

    @property
    def capabilities(self) -> DeviceCapabilities:
        """The simulated device capabilities."""
        return self._capabilities

    def deliver(self, event: PerceptualEvent) -> DeliveryReceipt:
        """Play (simulate) the haptic pattern for ``event`` and return a receipt."""
        pattern = DEFAULT_HAPTIC_PATTERNS.get(event.event_type, "single_pulse")
        details: dict[str, Any] = {
            "event_type": event.event_type,
            "haptic_pattern": pattern,
            "simulated": True,
        }
        status: ReceiptStatus
        if self._fail:
            status = "failed"
            details["explanation"] = "The simulated device reported a delivery failure."
        else:
            self.played.append({"event_id": event.event_id, "haptic_pattern": pattern})
            if self.capabilities.can_confirm_playback:
                status = "confirmed"
                details["explanation"] = (
                    f"The device confirmed it played the {pattern} haptic pattern."
                )
            else:
                status = "unconfirmed"
                details["explanation"] = (
                    "The alert was sent, but this device cannot confirm playback, "
                    "so Nexus cannot say whether it was felt."
                )
        return DeliveryReceipt.issue(
            event,
            source=self._name,
            status=status,
            confirmer=self._name,
            confirmer_type="device",
            details=details,
            key=self._signing_key,
        )


class OpenHearKnockAdapter:
    """Reference alert adapter: OpenHear detections to any device adapter.

    Accepts the same payload shape as the local OpenHear WiFi endpoint
    (``{"event_type": "door_knock", "facts": "..."}``). Although named for the
    knock demo, it handles any OpenHear event type, so a second alert such as a
    doorbell or smoke alarm can reuse it unchanged.
    """

    def __init__(self, name: str = "openhear") -> None:
        self._name = name

    @property
    def name(self) -> str:
        """The alert source name."""
        return self._name

    def to_event(self, detection: Mapping[str, Any]) -> PerceptualEvent:
        """Convert an OpenHear detection payload into a perceptual event."""
        event_type = str(detection.get("event_type", "unknown"))
        payload = {k: v for k, v in detection.items() if k not in {"confidence", "source"}}
        payload.setdefault("event_type", event_type)
        confidence = detection.get("confidence", 1.0)
        return PerceptualEvent.create(
            event_type=event_type,
            source=str(detection.get("source", self._name)),
            payload=payload,
            confidence=float(confidence),
        )

    def dispatch(self, detection: Mapping[str, Any], device: DeviceAdapter) -> DeliveryTrace:
        """Run the detected, sent, confirmed (or unconfirmed) flow."""
        event = self.to_event(detection)
        detected = DeliveryStage(
            stage="detected",
            summary=(
                f"{event.source} detected {event.event_type.replace('_', ' ')} "
                f"(confidence {event.confidence:.2f})."
            ),
            data=event.to_dict(),
        )
        receipt = device.deliver(event)
        sent = DeliveryStage(
            stage="sent",
            summary=f"Sent event {event.event_id} to {device.name}.",
            data={
                "device": device.name,
                "event_id": event.event_id,
                "payload_hash": event.payload_hash,
                "can_confirm_playback": device.capabilities.can_confirm_playback,
            },
        )
        explanation = receipt.details.get("explanation", "")
        outcome = DeliveryStage(
            stage=receipt.status,
            summary=str(explanation) or f"Device reported status {receipt.status}.",
            data={"status": receipt.status, "confirmer": receipt.confirmer},
        )
        return DeliveryTrace(
            event=event,
            device=device.name,
            stages=(detected, sent, outcome),
            receipt=receipt,
        )
