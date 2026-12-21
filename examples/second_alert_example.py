#!/usr/bin/env python3
"""Add a second alert (a smoke alarm) through the documented adapter interface.

Run with:
    python examples/second_alert_example.py

No hardware, submodules, or model keys are needed.
"""

from nexus_ai_hub import (
    DeliveryReceipt,
    DeviceAdapter,
    DeviceCapabilities,
    OpenHearKnockAdapter,
    PerceptualEvent,
    SimulatedWristbandAdapter,
    verify_receipt,
)


class LoggingWristband:
    """A custom device adapter: anything with name, capabilities and deliver() fits."""

    name = "logging-wristband"
    capabilities = DeviceCapabilities(can_confirm_playback=True)

    def __init__(self) -> None:
        self._inner = SimulatedWristbandAdapter(name=self.name)

    def deliver(self, event: PerceptualEvent) -> DeliveryReceipt:
        print(f"[{self.name}] playing alert for {event.event_type}")
        return self._inner.deliver(event)


def main() -> None:
    alerts = OpenHearKnockAdapter()  # handles any OpenHear event type, not only knocks
    smoke_alarm = {"event_type": "smoke_alarm", "facts": "Smoke alarm in the kitchen"}

    devices: list[DeviceAdapter] = [SimulatedWristbandAdapter(), LoggingWristband()]
    for device in devices:
        trace = alerts.dispatch(smoke_alarm, device)
        for stage in trace.stages:
            print(f"{stage.stage:>11}: {stage.summary}")
        print(f"    receipt: {trace.receipt.status}, valid={verify_receipt(trace.receipt)}\n")


if __name__ == "__main__":
    main()
