#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import assert from "node:assert";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");

// 1. Verify offline vendor assets exist locally and HTML references ./vendor/ (no CDN)
const vendorFiles = [
  "chart.umd.min.js",
  "chartjs-adapter-date-fns.bundle.min.js",
  "sql-wasm.js",
  "sql-wasm.wasm"
];
for (const vf of vendorFiles) {
  const full = path.join(repoRoot, "www", "vendor", vf);
  assert(fs.existsSync(full) && fs.statSync(full).size > 1000, `Missing or empty vendor asset: ${vf}`);
}

const html = fs.readFileSync(path.join(repoRoot, "www", "glide_auditor.html"), "utf8");
assert(html.includes("./vendor/chart.umd.min.js"), "glide_auditor.html must load local ./vendor/chart.umd.min.js first");
assert(html.includes("loadScriptWithFallback"), "glide_auditor.html must include automatic CDN fallback loader");
assert(html.includes('typeof Chart === "undefined"'), "renderAll must guard against undefined Chart");
const match = html.match(/<script>([\s\S]*?)<\/script>/);
assert(match, "Main <script> block not found");

const sandbox = { console, Date, Math, Number, String, Array, Object, Set, Map, JSON, isNaN, encodeURIComponent };
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox);
const ZONES = vm.runInContext("ZONES", sandbox);
const VENDOR_SOURCES = vm.runInContext("VENDOR_SOURCES", sandbox);
assert.strictEqual(VENDOR_SOURCES.chart.local, "./vendor/chart.umd.min.js");
assert.strictEqual(VENDOR_SOURCES.dateAdapter.local, "./vendor/chartjs-adapter-date-fns.bundle.min.js");
assert.strictEqual(VENDOR_SOURCES.sqlJs.local, "./vendor/sql-wasm.js");

// 2. Verify head unit models & BTU weights
assert.strictEqual(ZONES["climate.living_room"].model, "SLZ-KF12NA");
assert.strictEqual(ZONES["climate.living_room"].btu, 12000);
assert.strictEqual(ZONES["climate.bedroom_mitp_heat_pump_1_climate"].model, "MSZ-GL09NA");
assert.strictEqual(ZONES["climate.bedroom_mitp_heat_pump_1_climate"].btu, 9000);

// 3. Verify UTC epoch parsing distinguishes DST fall-back hours
const epochSec = 1793521800;
assert.strictEqual(sandbox.parseTimestampMs("2026-11-01 01:30:00", epochSec), epochSec * 1000);
assert.strictEqual(sandbox.parseTimestampMs("2026-11-01 01:30:00", epochSec + 3600), (epochSec + 3600) * 1000);

// 4. Verify calibrated wattage model:
//    - Cold-night standby crankcase heater (<50°F adds +25W at 45°F)
assert.strictEqual(
  sandbox.estimateCondenserWatts({ activeCount: 0, modeKind: "idle", weightedActiveZones: 0, weightedDelta: 0, idleFanWatts: 0, outdoorTemp: 65 }),
  15
);
assert.strictEqual(
  sandbox.estimateCondenserWatts({ activeCount: 0, modeKind: "idle", weightedActiveZones: 0, weightedDelta: 0, idleFanWatts: 0, outdoorTemp: 45 }),
  40
);
//    - Cooling power increases at hotter outdoor temp (95°F > 70°F)
const cool70 = sandbox.estimateCondenserWatts({ activeCount: 2, modeKind: "cool", weightedActiveZones: 2.19, weightedDelta: 3.0, idleFanWatts: 0, outdoorTemp: 70 });
const cool95 = sandbox.estimateCondenserWatts({ activeCount: 2, modeKind: "cool", weightedActiveZones: 2.19, weightedDelta: 3.0, idleFanWatts: 0, outdoorTemp: 95 });
assert(cool95 > cool70, `Expected 95°F cooling watts (${cool95}) > 70°F (${cool70})`);
//    - Heating power increases at colder outdoor temp (40°F > 55°F)
const heat55 = sandbox.estimateCondenserWatts({ activeCount: 1, modeKind: "heat", weightedActiveZones: 0.94, weightedDelta: 2.0, idleFanWatts: 0, outdoorTemp: 55 });
const heat40 = sandbox.estimateCondenserWatts({ activeCount: 1, modeKind: "heat", weightedActiveZones: 0.94, weightedDelta: 2.0, idleFanWatts: 0, outdoorTemp: 40 });
assert(heat40 > heat55, `Expected 40°F heating watts (${heat40}) > 55°F (${heat55})`);
//    - SLZ-KF12NA (12k) draws more than MSZ-GL09NA (9k) at equal delta
const lrSolo = sandbox.estimateCondenserWatts({ activeCount: 1, modeKind: "cool", weightedActiveZones: 1.25, weightedDelta: 1.25 * 2.0, idleFanWatts: 0, outdoorTemp: 75 });
const mbSolo = sandbox.estimateCondenserWatts({ activeCount: 1, modeKind: "cool", weightedActiveZones: 0.94, weightedDelta: 0.94 * 2.0, idleFanWatts: 0, outdoorTemp: 75 });
assert(lrSolo > mbSolo, `Expected 12k SLZ-KF12NA (${lrSolo}W) > 9k MSZ-GL09NA (${mbSolo}W)`);

// 5. Verify exact sweep-line zoom invariance (24h vs 30d) + solo-9k turndown tracking
const baseMs = Date.UTC(2026, 10, 15, 23, 0, 0);
const tStart = baseMs + 10 * 60000;
const tEnd = baseMs + 20 * 60000;
const tSoloEnd = baseMs + 35 * 60000;
const testRecs = [
  { ts: baseMs, zone: "climate.living_room", mode: "off", action: "off", curr: 77.0, targ: 76.0, delta: 0 },
  { ts: baseMs, zone: "climate.bedroom_mitp_heat_pump_1_climate", mode: "off", action: "off", curr: 77.0, targ: 76.0, delta: 0 },
  // 10m multi-zone overlap (LR 12k + MB 9k)
  { ts: tStart, zone: "climate.living_room", mode: "cool", action: "cooling", curr: 78.0, targ: 76.0, delta: 2.0 },
  { ts: tStart, zone: "climate.bedroom_mitp_heat_pump_1_climate", mode: "cool", action: "cooling", curr: 78.0, targ: 76.0, delta: 2.0 },
  // 15m solo 9k (MB alone, below 11.7k condenser floor)
  { ts: tEnd, zone: "climate.living_room", mode: "off", action: "off", curr: 76.0, targ: 76.0, delta: 0 },
  { ts: tSoloEnd, zone: "climate.bedroom_mitp_heat_pump_1_climate", mode: "off", action: "off", curr: 76.0, targ: 76.0, delta: 0 }
];
const envHist = [
  { ts: baseMs, sensor: "sensor.bedroom_mitp_heat_pump_1_outdoor_temperature", val: 75.0 }
];

function runSweep(winStart, winEnd) {
  const full = {};
  for (const z of Object.keys(ZONES)) {
    full[z] = sandbox.buildZoneIntervals(testRecs, z, winStart, winEnd);
  }
  return sandbox.computeSystemSweep(full, winStart, winEnd, envHist);
}

const s24h = runSweep(baseMs, baseMs + 24 * 3600000);
const s30d = runSweep(baseMs - 29 * 86400000, baseMs + 24 * 3600000);

assert(Math.abs(s24h.activeCondenserMin - 25.0) < 1e-6);
assert(Math.abs(s30d.activeCondenserMin - 25.0) < 1e-6);
assert(Math.abs(s24h.overlapCondenserMin - 10.0) < 1e-6);
assert(Math.abs(s30d.overlapCondenserMin - 10.0) < 1e-6);
assert(Math.abs(s24h.solo9kMin - 15.0) < 1e-6, `Expected 15m solo 9k, got ${s24h.solo9kMin}`);
assert(Math.abs(s30d.solo9kMin - 15.0) < 1e-6);
assert.strictEqual(s24h.peakWatts, s30d.peakWatts);

// 6. Offline tail cap & dynamic lookback gap-fill
const staleRecs = [{ ts: baseMs, zone: "climate.living_room", mode: "cool", action: "cooling", curr: 78, targ: 76, delta: 2 }];
const tenDaysLater = baseMs + 10 * 86400000;
const capped = sandbox.buildZoneIntervals(staleRecs, "climate.living_room", baseMs, tenDaysLater);
assert.strictEqual(capped[0].durMin, 60);
assert.strictEqual(sandbox.computeAnchorEndMs(staleRecs, true, tenDaysLater), baseMs);

const fiftyRecs = Array.from({ length: 60 }, (_, i) => ({ ts: baseMs + i * 60000 }));
assert.strictEqual(sandbox.computeDynamicLookbackHours(fiftyRecs, fiftyRecs[59].ts + 96 * 3600000), 102);

// 7. daily_glide_summary.csv parsing for Self-Tuner Audit table
const csvText = [
  "date,glide_start_time,lr_7pm_temp,lr_7pm_offset,mb_10pm_temp,mb_445am_temp,mb_445am_offset,lr_cool_hrs,off_cool_hrs,b2_cool_hrs,mb_cool_hrs,mb_heat_hrs,max_cool_delta_t,max_heat_delta_t",
  "2026-12-22,15:30,76.4,0.4,75.2,68.5,0.5,1.8,1.5,0.4,0.9,0.5,2.1,1.8"
].join("\n");
const parsedSummary = sandbox.parseDailySummaryCsvText(csvText);
assert.strictEqual(parsedSummary.length, 1);
assert.strictEqual(parsedSummary[0].glide_start_time, "15:30");

console.log("[PASS] test_auditor.mjs: offline vendor assets, BTU/COP wattage model, solo-9k tracking, 24h vs 30d sweep invariance, tail cap, dynamic lookback, and self-tuner CSV verified.");
