"""Versioned perceptual event and delivery receipt schemas (schema version 1.0).

Nexus proves whether a signal reached its destination. That destination can be a
device (for example an OpenHear haptic wristband confirming playback) or a named
human (for example a reviewer confirming they personally considered the specific
facts of a case). Both are recorded in the same versioned envelope, the
:class:`DeliveryReceipt`, so one verifier can check either kind of confirmation.

Canonical form
--------------
Hashes and signatures are computed over a canonical JSON encoding: UTF-8, sorted
keys, no insignificant whitespace, and non-ASCII characters preserved. Two
implementations that follow these rules produce byte-identical input, so receipts
can be verified outside Python.

Integrity and signatures
------------------------
Without a key, a receipt carries a deterministic SHA-256 digest of its canonical
form. This detects accidental change or naive tampering, but anyone can recompute
it. With a shared secret key, the receipt carries an HMAC-SHA256 tag instead,
which only a holder of the key can produce or verify. Neither mode identifies who
issued a receipt on its own; treat a verified receipt as evidence of integrity,
not proof of identity.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Literal

__all__ = [
    "SCHEMA_VERSION",
    "ConfirmerType",
    "DeliveryReceipt",
    "PerceptualEvent",
    "ReceiptStatus",
    "SignatureAlgorithm",
    "canonical_json",
    "hash_payload",
    "human_checkpoint_receipt",
    "utc_now_iso",
    "verify_receipt",
]

#: The schema version written by this release.
SCHEMA_VERSION = "1.0"

ReceiptStatus = Literal["confirmed", "unconfirmed", "failed", "sovereign", "null", "ambiguous"]
ConfirmerType = Literal["device", "human"]
SignatureAlgorithm = Literal["sha256", "hmac-sha256"]

DEVICE_STATUSES: frozenset[str] = frozenset({"confirmed", "unconfirmed", "failed"})
HUMAN_STATUSES: frozenset[str] = frozenset({"sovereign", "null", "ambiguous"})
_ALL_STATUSES: frozenset[str] = DEVICE_STATUSES | HUMAN_STATUSES
_CONFIRMER_TYPES: frozenset[str] = frozenset({"device", "human"})
_SIGNATURE_ALGORITHMS: frozenset[str] = frozenset({"sha256", "hmac-sha256"})


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string ending in ``Z``."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Return a random identifier with a readable prefix, for example ``evt_...``."""
    return f"{prefix}_{uuid.uuid4().hex}"


def canonical_json(data: Any) -> str:
    """Serialise ``data`` to canonical JSON (sorted keys, compact, UTF-8 safe).

    Raises:
        ValueError: If ``data`` contains values that JSON cannot represent,
            including NaN or infinite floats.
    """
    try:
        return json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"value is not canonical JSON serialisable: {exc}") from exc


def hash_payload(payload: Mapping[str, Any]) -> str:
    """Return the SHA-256 hex digest of a payload in canonical JSON form."""
    return hashlib.sha256(canonical_json(dict(payload)).encode("utf-8")).hexdigest()


def _sign(body: Mapping[str, Any], key: bytes | None) -> tuple[str, SignatureAlgorithm]:
    blob = canonical_json(dict(body)).encode("utf-8")
    if key is None:
        return hashlib.sha256(blob).hexdigest(), "sha256"
    return hmac.new(key, blob, hashlib.sha256).hexdigest(), "hmac-sha256"


def _is_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    offset = parsed.utcoffset()
    return offset is not None and offset.total_seconds() == 0


def _is_sha256_hex(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def _is_json_mapping(value: object) -> bool:
    if not isinstance(value, Mapping):
        return False
    try:
        canonical_json(dict(value))
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class PerceptualEvent:
    """A versioned perceptual event, for example an OpenHear door knock detection.

    Attributes:
        schema_version: Schema version, ``"1.0"`` for this release.
        event_id: Unique identifier for this event.
        timestamp_utc: When the event was detected, ISO 8601 in UTC.
        event_type: What was detected, for example ``"door_knock"``.
        source: What detected it, for example ``"openhear"``.
        confidence: Detector confidence between 0.0 and 1.0.
        payload: Event details as a JSON-serialisable mapping.
        payload_hash: SHA-256 of the canonical JSON payload.
    """

    event_id: str
    timestamp_utc: str
    event_type: str
    source: str
    confidence: float
    payload: dict[str, Any]
    payload_hash: str
    schema_version: str = SCHEMA_VERSION

    @classmethod
    def create(
        cls,
        event_type: str,
        source: str,
        payload: Mapping[str, Any] | None = None,
        confidence: float = 1.0,
        *,
        event_id: str | None = None,
        timestamp_utc: str | None = None,
    ) -> PerceptualEvent:
        """Build an event, filling in the id, timestamp, and payload hash."""
        body = dict(payload or {})
        return cls(
            event_id=event_id or new_id("evt"),
            timestamp_utc=timestamp_utc or utc_now_iso(),
            event_type=event_type,
            source=source,
            confidence=float(confidence),
            payload=body,
            payload_hash=hash_payload(body),
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the event as a plain JSON-serialisable dictionary."""
        return {
            "schema_version": self.schema_version,
            "event_id": self.event_id,
            "timestamp_utc": self.timestamp_utc,
            "event_type": self.event_type,
            "source": self.source,
            "confidence": self.confidence,
            "payload": dict(self.payload),
            "payload_hash": self.payload_hash,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PerceptualEvent:
        """Rebuild an event from a dictionary produced by :meth:`to_dict`.

        Raises:
            ValueError: If required fields are missing.
        """
        try:
            return cls(
                event_id=str(data["event_id"]),
                timestamp_utc=str(data["timestamp_utc"]),
                event_type=str(data["event_type"]),
                source=str(data["source"]),
                confidence=float(data["confidence"]),
                payload=dict(data["payload"]),
                payload_hash=str(data["payload_hash"]),
                schema_version=str(data.get("schema_version", SCHEMA_VERSION)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid perceptual event: {exc}") from exc

    def validate(self) -> list[str]:
        """Return a list of problems with this event (empty if it is valid)."""
        problems: list[str] = []
        if self.schema_version != SCHEMA_VERSION:
            problems.append(f"unsupported schema_version {self.schema_version!r}")
        for name in ("event_id", "event_type", "source"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                problems.append(f"{name} must be a non-empty string")
        if not _is_utc_timestamp(self.timestamp_utc):
            problems.append("timestamp_utc must be an ISO 8601 UTC timestamp")
        if (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (int, float))
            or not math.isfinite(self.confidence)
            or not 0.0 <= self.confidence <= 1.0
        ):
            problems.append("confidence must be a number between 0.0 and 1.0")
        if not _is_json_mapping(self.payload):
            problems.append("payload must be a JSON-serialisable mapping")
        elif self.payload_hash != hash_payload(self.payload):
            problems.append("payload_hash does not match payload")
        return problems


@dataclass(frozen=True)
class DeliveryReceipt:
    """A versioned, signed envelope recording whether a signal reached its destination.

    The same envelope records a device confirming (or being unable to confirm)
    playback, and a named human recording a checkpoint outcome.

    Attributes:
        schema_version: Schema version, ``"1.0"`` for this release.
        receipt_id: Unique identifier for this receipt.
        event_id: The :class:`PerceptualEvent` this receipt refers to.
        timestamp_utc: When the receipt was issued, ISO 8601 in UTC.
        source: What issued the receipt, for example the adapter name.
        payload_hash: The payload hash of the event this receipt refers to.
        status: One of ``confirmed``, ``unconfirmed``, ``failed`` (device), or
            ``sovereign``, ``null``, ``ambiguous`` (named-human checkpoint).
        confirmer: Device id or name, or the named human and their role.
        confirmer_type: ``device`` or ``human``.
        details: Extra structured information, for example the haptic pattern.
        signature_algorithm: ``sha256`` or ``hmac-sha256``.
        signature: Hex digest or HMAC tag over the other fields.
    """

    receipt_id: str
    event_id: str
    timestamp_utc: str
    source: str
    payload_hash: str
    status: ReceiptStatus
    confirmer: str
    confirmer_type: ConfirmerType
    details: dict[str, Any] = field(default_factory=dict)
    signature_algorithm: SignatureAlgorithm = "sha256"
    signature: str = ""
    schema_version: str = SCHEMA_VERSION

    def _signed_body(self) -> dict[str, Any]:
        body = self.to_dict()
        del body["signature"]
        return body

    def signed(self, key: bytes | None = None) -> DeliveryReceipt:
        """Return a copy of this receipt with a fresh signature."""
        algorithm: SignatureAlgorithm = "sha256" if key is None else "hmac-sha256"
        signature, _ = _sign(replace(self, signature_algorithm=algorithm)._signed_body(), key)
        return replace(self, signature=signature, signature_algorithm=algorithm)

    @classmethod
    def issue(
        cls,
        event: PerceptualEvent,
        *,
        source: str,
        status: ReceiptStatus,
        confirmer: str,
        confirmer_type: ConfirmerType,
        details: Mapping[str, Any] | None = None,
        key: bytes | None = None,
        receipt_id: str | None = None,
        timestamp_utc: str | None = None,
    ) -> DeliveryReceipt:
        """Issue and sign a receipt for ``event``."""
        receipt = cls(
            receipt_id=receipt_id or new_id("rcpt"),
            event_id=event.event_id,
            timestamp_utc=timestamp_utc or utc_now_iso(),
            source=source,
            payload_hash=event.payload_hash,
            status=status,
            confirmer=confirmer,
            confirmer_type=confirmer_type,
            details=dict(details or {}),
        )
        return receipt.signed(key)

    def to_dict(self) -> dict[str, Any]:
        """Return the receipt as a plain JSON-serialisable dictionary."""
        return {
            "schema_version": self.schema_version,
            "receipt_id": self.receipt_id,
            "event_id": self.event_id,
            "timestamp_utc": self.timestamp_utc,
            "source": self.source,
            "payload_hash": self.payload_hash,
            "status": self.status,
            "confirmer": self.confirmer,
            "confirmer_type": self.confirmer_type,
            "details": dict(self.details),
            "signature_algorithm": self.signature_algorithm,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DeliveryReceipt:
        """Rebuild a receipt from a dictionary produced by :meth:`to_dict`.

        Raises:
            ValueError: If required fields are missing.
        """
        try:
            return cls(
                receipt_id=str(data["receipt_id"]),
                event_id=str(data["event_id"]),
                timestamp_utc=str(data["timestamp_utc"]),
                source=str(data["source"]),
                payload_hash=str(data["payload_hash"]),
                status=data["status"],
                confirmer=str(data["confirmer"]),
                confirmer_type=data["confirmer_type"],
                details=dict(data.get("details", {})),
                signature_algorithm=data.get("signature_algorithm", "sha256"),
                signature=str(data.get("signature", "")),
                schema_version=str(data.get("schema_version", SCHEMA_VERSION)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid delivery receipt: {exc}") from exc

    def validate(self) -> list[str]:
        """Return a list of structural problems with this receipt (empty if valid)."""
        problems: list[str] = []
        if self.schema_version != SCHEMA_VERSION:
            problems.append(f"unsupported schema_version {self.schema_version!r}")
        for name in ("receipt_id", "event_id", "source", "confirmer"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                problems.append(f"{name} must be a non-empty string")
        if not _is_utc_timestamp(self.timestamp_utc):
            problems.append("timestamp_utc must be an ISO 8601 UTC timestamp")
        if not _is_sha256_hex(self.payload_hash):
            problems.append("payload_hash must be a SHA-256 hex digest")
        if self.status not in _ALL_STATUSES:
            problems.append(f"unknown status {self.status!r}")
        if self.confirmer_type not in _CONFIRMER_TYPES:
            problems.append(f"unknown confirmer_type {self.confirmer_type!r}")
        elif self.status in _ALL_STATUSES:
            if self.confirmer_type == "device" and self.status not in DEVICE_STATUSES:
                problems.append(f"status {self.status!r} is not valid for a device confirmer")
            if self.confirmer_type == "human" and self.status not in HUMAN_STATUSES:
                problems.append(f"status {self.status!r} is not valid for a human confirmer")
        if self.signature_algorithm not in _SIGNATURE_ALGORITHMS:
            problems.append(f"unknown signature_algorithm {self.signature_algorithm!r}")
        if not _is_json_mapping(self.details):
            problems.append("details must be a JSON-serialisable mapping")
        return problems


def verify_receipt(
    receipt: DeliveryReceipt | Mapping[str, Any],
    key: bytes | None = None,
    *,
    event: PerceptualEvent | None = None,
) -> bool:
    """Return True if a receipt is well formed and its signature is intact.

    Args:
        receipt: A :class:`DeliveryReceipt` or its dictionary form.
        key: The shared secret used when the receipt was signed with HMAC-SHA256.
            Leave as None for receipts signed with the plain SHA-256 digest.
        event: Optional event the receipt should refer to. When given, the
            receipt's ``event_id`` and ``payload_hash`` must match it.

    A receipt signed with HMAC-SHA256 never verifies without the matching key,
    and a receipt signed with plain SHA-256 never verifies when a key is given.
    """
    if isinstance(receipt, Mapping):
        try:
            receipt = DeliveryReceipt.from_dict(receipt)
        except ValueError:
            return False
    if receipt.validate():
        return False
    if not _is_sha256_hex(receipt.signature):
        return False
    if key is None and receipt.signature_algorithm != "sha256":
        return False
    if key is not None and receipt.signature_algorithm != "hmac-sha256":
        return False
    try:
        expected, _ = _sign(receipt._signed_body(), key)
    except ValueError:
        return False
    if not hmac.compare_digest(expected, receipt.signature):
        return False
    if event is not None:
        if receipt.event_id != event.event_id or receipt.payload_hash != event.payload_hash:
            return False
        if event.validate():
            return False
    return True


def human_checkpoint_receipt(
    event: PerceptualEvent,
    *,
    named_human: str,
    role: str,
    status: Literal["sovereign", "null", "ambiguous"],
    source: str = "nexus-human-checkpoint",
    details: Mapping[str, Any] | None = None,
    key: bytes | None = None,
) -> DeliveryReceipt:
    """Record a named-human checkpoint in the same receipt envelope as a device.

    This helper records what a named human decided. It never decides for them:
    the caller supplies the outcome after the human has reviewed the facts.

    Args:
        event: The event the checkpoint relates to.
        named_human: The name or stable identifier of the human who reviewed.
        role: Their role, for example ``caseworker`` or ``reviewer``.
        status: ``sovereign`` (review happened), ``null`` (it did not), or
            ``ambiguous`` (unclear from the records).
        source: What issued the receipt.
        details: Optional extra structured information.
        key: Optional HMAC-SHA256 secret.
    """
    if not named_human.strip():
        raise ValueError("named_human must be a non-empty name or identifier")
    if not role.strip():
        raise ValueError("role must be a non-empty role")
    if status not in HUMAN_STATUSES:
        raise ValueError("human checkpoint status must be sovereign, null, or ambiguous")
    return DeliveryReceipt.issue(
        event,
        source=source,
        status=status,
        confirmer=f"{named_human.strip()} ({role.strip()})",
        confirmer_type="human",
        details=details,
        key=key,
    )
