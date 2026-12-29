"""PowerSource telemetry from FrameCluster revision 5, independent of scheduling overrides."""

from ..models import Device


def power_label(state: int | None) -> str:
    return {
        2: "Plugged in",
        3: "Charging",
        4: "Plugged in · Not charging",
        5: "Charging (est.)",
    }.get(state or 0, "")


def battery_interval_seconds(device: Device) -> int:
    # Existing battery settings describe one complete playlist cycle.
    return (device.refresh_interval_minutes or 60) * (30 if device.interlace_dashboard_id else 60)


def plugged_interval_seconds(device: Device) -> int:
    return (device.plugged_interval_minutes or 10) * 60


def slot_interval_seconds(device: Device) -> int:
    if device.power_mode == "plugged" or (device.power_mode != "battery" and device.power_state in (2, 3, 4, 5)):
        return plugged_interval_seconds(device)
    return battery_interval_seconds(device)
