import assert from "node:assert/strict";
import { test } from "node:test";
import { activeMinutes, batteryMinutes, batteryStatus, validInterval } from "../src/lib/power.ts";

test("power indications always reflect telemetry, independent of the selected schedule", () => {
  const device = { battery_percent: 59.2, power_mode: "plugged", power_label: "" };
  assert.equal(batteryStatus(device), "59%");
  assert.equal(batteryStatus({ ...device, power_label: "Plugged in" }), "59% · Plugged in");
  assert.equal(batteryStatus({ ...device, power_mode: "battery", power_label: "Charging" }),
    "59% · Plugged in · Charging");
  assert.equal(batteryStatus({ battery_percent: null, power_label: "Plugged in · Not charging" }),
    "Plugged in · Not charging");
  assert.equal(batteryStatus({ battery_percent: null, power_label: "" }), "Unavailable");
});

test("the hub's active interval is already per screen, including alternating mode", () => {
  const display = { refresh_interval_minutes: 61, interlace_dashboard_id: "sample" };
  assert.equal(activeMinutes({ ...display, active_interval_seconds: 600 }), 10);
  assert.equal(activeMinutes({ ...display, active_interval_seconds: 1830 }), 30.5);
  assert.equal(activeMinutes(display), 30.5);
  assert.equal(batteryMinutes(61, false), 61);
  assert.equal(batteryMinutes(61, true), 30.5);
});

test("both fields accept whole minutes in the supported range", () => {
  for (const n of [0, 9, 10.5, NaN, 3601]) assert.equal(validInterval(n), false);
  for (const n of [10, 11, 3600]) assert.equal(validInterval(n), true);
});
