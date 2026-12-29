import type { BatteryReading, DeviceRecord } from "./types";

// Report the last hardware reading independently of any timing override.
export function batteryStatus(device: BatteryReading): string {
  const percent = device.battery_percent == null ? "" : `${Math.round(device.battery_percent)}%`;
  const label = device.power_label || "";
  const source = label.startsWith("Charging") ? `Plugged in · ${label}` : label;
  return [percent, source].filter(Boolean).join(" · ") || "Unavailable";
}

export function validInterval(minutes: number): boolean {
  return Number.isInteger(minutes) && minutes >= 10 && minutes <= 3600;
}

export function batteryMinutes(minutes: number, alternating: boolean): number {
  return alternating ? minutes / 2 : minutes;
}

export function activeMinutes(device: DeviceRecord): number {
  // The hub already accounts for interlacing on the active schedule.
  return device.active_interval_seconds
    ? device.active_interval_seconds / 60
    : batteryMinutes(device.refresh_interval_minutes, Boolean(device.interlace_dashboard_id));
}
