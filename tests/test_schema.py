"""Tests for the versioned event and delivery receipt schemas."""

from __future__ import annotations

from dataclasses import replace

import pytest

from nexus_ai_hub.schema import (
    SCHEMA_VERSION,
    DeliveryReceipt,
    PerceptualEvent,
    canonical_json,
    hash_payload,
    human_checkpoint_receipt,
    verify_receipt,
)

KEY = b"local-test-key"


def make_event() -> PerceptualEvent:
    return PerceptualEvent.create(
        "door_knock",
        "openhear",
        {"event_type": "door_knock", "facts": "Someone knocked"},
        0.97,
    )


def device_receipt(event: PerceptualEvent, key: bytes | None = None) -> DeliveryReceipt:
    return DeliveryReceipt.issue(
        event,
        source="simulated-wristband",
        status="confirmed",
        confirmer="simulated-wristband",
        confirmer_type="device",
        details={"haptic_pattern": "double_pulse"},
        key=key,
    )


class TestPerceptualEvent:
    def test_create_sets_version_and_hash(self) -> None:
        event = make_event()
        assert event.schema_version == SCHEMA_VERSION == "1.0"
        assert event.payload_hash == hash_payload(event.payload)
        assert event.event_id.startswith("evt_")
        assert event.timestamp_utc.endswith("Z")
        assert event.validate() == []

    def test_hash_is_deterministic_and_key_order_independent(self) -> None:
        assert hash_payload({"a": 1, "b": [1, 2]}) == hash_payload({"b": [1, 2], "a": 1})
        assert hash_payload({"a": 1}) != hash_payload({"a": 2})

    def test_canonical_json_is_compact_and_sorted(self) -> None:
        assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'

    def test_canonical_json_rejects_nan(self) -> None:
        with pytest.raises(ValueError):
            canonical_json({"x": float("nan")})

    def test_round_trip(self) -> None:
        event = make_event()
        assert PerceptualEvent.from_dict(event.to_dict()) == event

    def test_from_dict_missing_field(self) -> None:
        data = make_event().to_dict()
        del data["event_id"]
        with pytest.raises(ValueError):
            PerceptualEvent.from_dict(data)

    def test_tampered_payload_detected(self) -> None:
        event = make_event()
        tampered = replace(event, payload={"event_type": "door_knock", "facts": "changed"})
        assert "payload_hash does not match payload" in tampered.validate()

    @pytest.mark.parametrize(
        ("changes", "fragment"),
        [
            ({"schema_version": "2.0"}, "schema_version"),
            ({"confidence": 1.5}, "confidence"),
            ({"confidence": float("nan")}, "confidence"),
            ({"timestamp_utc": "2026-12-21T19:00:00"}, "timestamp_utc"),
            ({"timestamp_utc": "2026-12-21T19:00:00+01:00"}, "timestamp_utc"),
            ({"timestamp_utc": "not a time"}, "timestamp_utc"),
            ({"source": ""}, "source"),
        ],
    )
    def test_validation_problems(self, changes: dict[str, object], fragment: str) -> None:
        event = replace(make_event(), **changes)  # type: ignore[arg-type]
        assert any(fragment in problem for problem in event.validate())


class TestDeviceReceipts:
    def test_issue_and_verify(self) -> None:
        event = make_event()
        receipt = device_receipt(event)
        assert receipt.schema_version == "1.0"
        assert receipt.event_id == event.event_id
        assert receipt.payload_hash == event.payload_hash
        assert receipt.signature_algorithm == "sha256"
        assert receipt.validate() == []
        assert verify_receipt(receipt)
        assert verify_receipt(receipt, event=event)
        assert verify_receipt(receipt.to_dict(), event=event)

    def test_round_trip(self) -> None:
        receipt = device_receipt(make_event())
        assert DeliveryReceipt.from_dict(receipt.to_dict()) == receipt

    def test_from_dict_missing_field(self) -> None:
        data = device_receipt(make_event()).to_dict()
        del data["status"]
        with pytest.raises(ValueError):
            DeliveryReceipt.from_dict(data)
        assert verify_receipt({"not": "a receipt"}) is False

    @pytest.mark.parametrize(
        "changes",
        [
            {"status": "failed"},
            {"confirmer": "other-device"},
            {"timestamp_utc": "2020-01-01T00:00:00.000Z"},
            {"details": {"haptic_pattern": "none"}},
            {"payload_hash": "0" * 64},
            {"event_id": "evt_other"},
        ],
    )
    def test_tampering_detected(self, changes: dict[str, object]) -> None:
        receipt = device_receipt(make_event())
        assert verify_receipt(replace(receipt, **changes)) is False  # type: ignore[arg-type]

    def test_signature_removed_or_forged(self) -> None:
        receipt = device_receipt(make_event())
        assert verify_receipt(replace(receipt, signature="")) is False
        assert verify_receipt(replace(receipt, signature="f" * 64)) is False

    def test_receipt_for_other_event_rejected(self) -> None:
        receipt = device_receipt(make_event())
        assert verify_receipt(receipt, event=make_event()) is False

    def test_event_tampered_after_receipt(self) -> None:
        event = make_event()
        receipt = device_receipt(event)
        tampered = replace(event, payload={"facts": "changed"})
        assert verify_receipt(receipt, event=tampered) is False

    def test_status_must_match_confirmer_type(self) -> None:
        receipt = replace(device_receipt(make_event()), status="sovereign").signed()
        assert verify_receipt(receipt) is False

    def test_unknown_status_rejected(self) -> None:
        receipt = replace(device_receipt(make_event()), status="maybe").signed()  # type: ignore[arg-type]
        assert verify_receipt(receipt) is False

    def test_unsupported_schema_version_rejected(self) -> None:
        receipt = replace(device_receipt(make_event()), schema_version="9.9").signed()
        assert verify_receipt(receipt) is False


class TestHmacReceipts:
    def test_hmac_receipt_verifies_with_key_only(self) -> None:
        event = make_event()
        receipt = device_receipt(event, key=KEY)
        assert receipt.signature_algorithm == "hmac-sha256"
        assert verify_receipt(receipt, KEY, event=event)
        assert verify_receipt(receipt) is False
        assert verify_receipt(receipt, b"wrong-key") is False

    def test_plain_receipt_does_not_verify_with_key(self) -> None:
        assert verify_receipt(device_receipt(make_event()), KEY) is False

    def test_hmac_tampering_detected(self) -> None:
        receipt = device_receipt(make_event(), key=KEY)
        forged = replace(receipt, status="unconfirmed")
        assert verify_receipt(forged, KEY) is False
        # Re-signing without the key downgrades to sha256, which a key check rejects.
        assert verify_receipt(forged.signed(), KEY) is False


class TestHumanCheckpoints:
    @pytest.mark.parametrize("status", ["sovereign", "null", "ambiguous"])
    def test_human_checkpoint_receipt(self, status: str) -> None:
        event = make_event()
        receipt = human_checkpoint_receipt(
            event,
            named_human="reviewer-1",
            role="caseworker",
            status=status,  # type: ignore[arg-type]
        )
        assert receipt.confirmer_type == "human"
        assert receipt.confirmer == "reviewer-1 (caseworker)"
        assert receipt.status == status
        assert verify_receipt(receipt, event=event)

    def test_human_checkpoint_hmac_tamper_detected(self) -> None:
        receipt = human_checkpoint_receipt(
            make_event(), named_human="reviewer-1", role="caseworker", status="null", key=KEY
        )
        assert verify_receipt(receipt, KEY)
        assert verify_receipt(replace(receipt, status="sovereign"), KEY) is False
        assert verify_receipt(replace(receipt, confirmer="someone-else (caseworker)"), KEY) is False

    def test_device_status_not_valid_for_human(self) -> None:
        receipt = human_checkpoint_receipt(
            make_event(), named_human="reviewer-1", role="caseworker", status="sovereign"
        )
        assert verify_receipt(replace(receipt, status="confirmed").signed()) is False

    @pytest.mark.parametrize(
        ("named_human", "role", "status"),
        [("", "caseworker", "sovereign"), ("reviewer-1", " ", "sovereign"),
         ("reviewer-1", "caseworker", "confirmed")],
    )
    def test_invalid_inputs_rejected(self, named_human: str, role: str, status: str) -> None:
        with pytest.raises(ValueError):
            human_checkpoint_receipt(
                make_event(),
                named_human=named_human,
                role=role,
                status=status,  # type: ignore[arg-type]
            )
