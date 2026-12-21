"""nexus command line.

``nexus demo knock`` runs the first-run OpenHear demo against the simulated
wristband and needs no hardware, submodules, or model keys. Running ``nexus``
with no arguments keeps the original behaviour and starts the local OpenHear
WiFi endpoint.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from nexus_ai_hub.adapters import (
    SAMPLE_KNOCK,
    DeliveryTrace,
    OpenHearKnockAdapter,
    SimulatedWristbandAdapter,
)


def run_knock_demo(unconfirmed: bool = False) -> DeliveryTrace:
    """Run the sample knock through the simulated wristband and return the trace."""
    device = SimulatedWristbandAdapter(can_confirm_playback=not unconfirmed)
    return OpenHearKnockAdapter().dispatch(SAMPLE_KNOCK, device)


def format_trace(trace: DeliveryTrace) -> str:
    """Format a delivery trace for people to read in a terminal."""
    event = trace.event
    receipt = trace.receipt
    detected, sent, outcome = trace.stages
    facts = event.payload.get("facts")
    lines = [
        "Nexus demo: sample knock",
        "========================",
        "",
        f"1. Detected:  {detected.summary}",
    ]
    if facts:
        lines.append(f"   Facts:       {facts}")
    lines += [
        f"   Event id:    {event.event_id}",
        f"   Detected at: {event.timestamp_utc}",
        f"   Payload hash: {event.payload_hash}",
        "",
        f"2. Sent:      {sent.summary}",
        f"   Device can confirm playback: {'yes' if sent.data['can_confirm_playback'] else 'no'}",
        "",
        f"3. {outcome.stage.capitalize()}: {outcome.summary}",
        f"   Status:    {receipt.status}",
        f"   Confirmer: {receipt.confirmer} ({receipt.confirmer_type})",
    ]
    pattern = receipt.details.get("haptic_pattern")
    if pattern:
        lines.append(f"   Haptic pattern: {pattern}")
    lines += [
        "",
        f"Receipt {receipt.receipt_id} (schema {receipt.schema_version}, "
        f"{receipt.signature_algorithm}): "
        f"{'verified' if trace.receipt_valid else 'VERIFICATION FAILED'}",
    ]
    return "\n".join(lines)


def _demo_knock(args: argparse.Namespace) -> int:
    trace = run_knock_demo(unconfirmed=args.unconfirmed)
    if args.json:
        print(json.dumps(trace.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(format_trace(trace))
    return 0 if trace.receipt_valid else 1


def _serve(args: argparse.Namespace) -> int:
    from nexus_ai_hub import IrisCompanion, NexusHub, serve_openhear

    hub = NexusHub()
    iris = IrisCompanion(hub)

    print()
    print("Nexus AI Hub")
    print("============")
    print("Local-first OpenHear + Iris companion")
    print("Burgess Principle enforced on every action")
    print()
    print(f"Listening on http://{args.host}:{args.port}")
    print()
    print("Try it from another device on the same WiFi:")
    print(f"  curl http://localhost:{args.port}/health")
    print(f"  curl http://localhost:{args.port}/haptic/profile/you")
    print()
    print("  curl -X POST http://localhost:{args.port}/haptic/event \\")
    print("       -H 'Content-Type: application/json' \\")
    print('       -d \'{"event_type":"door_knock","facts":"Someone at the door"}\'')
    print()
    print("Pure notifications (door knock, traffic…) are low-impact → SOVEREIGN.")
    print("Anything higher-stakes still requires a named human review.")
    print()
    print("Press Ctrl+C to stop.")
    print()

    # Quiet smoke-test so the first-time user sees Iris working immediately
    surface = iris.on_haptic_event("door_knock", "Someone at the door", user_id="you")
    print(f"Iris ready: {surface.message}")
    print()

    try:
        serve_openhear(hub, host=args.host, port=args.port)
    except KeyboardInterrupt:
        print("\nStopped. Memory and ledger stay on disk.")
        sys.exit(0)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the ``nexus`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="nexus",
        description="Nexus AI Hub: prove whether a signal reached its destination.",
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    commands = parser.add_subparsers(dest="command")

    demo = commands.add_parser("demo", help="Run a built-in demo with no hardware")
    demos = demo.add_subparsers(dest="demo_name", required=True)
    knock = demos.add_parser(
        "knock",
        help="Send a sample OpenHear door knock to the simulated wristband",
    )
    knock.add_argument(
        "--unconfirmed",
        action="store_true",
        help="Use a simulated wristband that cannot confirm playback",
    )
    knock.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``nexus`` command."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        return _demo_knock(args)
    return _serve(args)


if __name__ == "__main__":
    sys.exit(main())
