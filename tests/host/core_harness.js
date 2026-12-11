/* Execute the shared Core data layer under Node and print its derived metrics.
 *
 * Usage: node core_harness.js <payload.json> <core.js>
 *
 * The payload is the same object the report embeds and the workbench builds
 * from its HTTP feed: { trace, phases, manifest, state, kind }. The output is
 * a stable JSON document plus a SHA-256 over it, which the test suite uses to
 * prove that two front ends fed the same artifacts derive identical numbers.
 *
 * This file deliberately contains no assertions of its own: it must not be
 * able to "help" a test pass.
 */
"use strict";

const fs = require("fs");
const vm = require("vm");
const crypto = require("crypto");

const payloadPath = process.argv[2];
const corePath = process.argv[3];
if (!payloadPath || !corePath) {
  process.stderr.write("usage: node core_harness.js <payload.json> <core.js>\n");
  process.exit(2);
}

const payload = JSON.parse(fs.readFileSync(payloadPath, "utf8"));
const sandbox = { window: {}, document: {}, console };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(corePath, "utf8"), sandbox, { filename: "core.js" });
const Core = sandbox.Core;
if (!Core || typeof Core.assemble !== "function") {
  process.stderr.write("core.js did not define Core.assemble\n");
  process.exit(3);
}

const ctx = Core.assemble(
  payload.trace, payload.phases, payload.manifest, payload.state || {});
const m = ctx.trace;

function opt(v) { return v === undefined ? null : v; }

const metrics = {
  kind: ctx.kind,
  rows: ctx.rows.length,
  parseErrors: ctx.errors.length,
  bitrate: m.meta.bitrate_bps,
  bitTimeNs: m.meta.bit_time_ns,
  bitTimeSource: m.meta.bit_time_source,
  frameCount: m.counts.frames,
  dut: m.counts.dut,
  background: m.counts.background,
  completed: m.counts.completed,
  withWire: m.wire.withWire,
  decodedMatch: m.wire.decodedMatch,
  ackDominant: m.wire.ackDominant,
  ackRecessive: m.wire.ackRecessive,
  timingSamples: m.wire.timingSamples,
  maxTimingDeviationNs: m.wire.maxTimingDeviationNs,
  arbLosses: m.counts.arbLosses,
  abortsIssued: m.counts.abortsIssued,
  abortsClean: m.counts.abortsClean,
  abortsLate: m.counts.abortsLate,
  abortUnresolved: m.counts.abortUnresolved,
  cmrAtWrites: m.counts.cmrAtWrites,
  busErrors: m.counts.busErrors,
  regWrites: m.counts.regWrites,
  irq: m.counts.irq,
  phasesAvailable: ctx.phases.available,
  phasesComparable: ctx.phases.comparable,
  phaseReason: ctx.phases.reason || "",
  phaseRunId: ctx.phases.runId,
  phaseRows: ctx.phases.rows.map(function (r) {
    return { name: r.name, enqueued: r.enqueued, tx: r.tx, urgentUs: r.urgentUs,
             abortReq: r.abortReq, abortOk: r.abortOk, abortLate: r.abortLate,
             elapsedUs: r.elapsedUs, order: r.order };
  }),
  checks: ctx.checks.map(function (c) { return { id: c.id, status: c.status, detail: c.detail }; }),
  checkSummary: ctx.checkSummary,
  frames: m.frames.map(function (f) {
    return { node: f.node, id: f.id, dlc: f.dlc, outcome: f.outcome,
             wire: opt(f.wire_bits), crc: opt(f.crc15), ack: opt(f.ack),
             stream: Core.bitStream(f).length };
  })
};

const digest = crypto.createHash("sha256").update(JSON.stringify(metrics)).digest("hex");
process.stdout.write(JSON.stringify({ digest: digest, metrics: metrics }));
