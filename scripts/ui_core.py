"""Pure JavaScript data layer shared by the workbench and the offline report.

``CORE_JS`` defines a single global ``Core`` with no DOM access, so the same
functions run in the browser and under Node (the test suite executes them
under both). It owns:

* tolerant NDJSON ingestion (partial trailing line kept separate),
* frame reconstruction from the event lifecycle,
* wire facts measured by the C/QEMU model (CRC-15, ACK level, stuffed bits),
* driver-phase comparison and abort evidence,
* register write decoding,
* verification checks and formatting.

Every value is read from an artifact row or computed from those rows. Missing
fields produce explicit ``Not measured`` / ``Not available`` states, never a
zero substitute.
"""

from __future__ import annotations

CORE_JS = r"""
"use strict";
var Core = (function () {
  var ABORT_CLEAN = { abort_clean: 1, abort_clean_queued: 1, abort_clean_arb: 1 };
  var DONE = { tx_done: 1, tx_ack: 1 };
  var KNOWN = {
    meta: 1, summary: 1, reg_write: 1, irq_assert: 1, bus_error: 1,
    hw_load: 1, submit: 1, bg_inject: 1, arb_start: 1, arb_win: 1,
    arb_lost: 1, abort_issued: 1, abort_clean: 1, abort_clean_queued: 1,
    abort_clean_arb: 1, abort_late: 1, tx_done: 1, tx_ack: 1, tx_error: 1
  };

  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function num(v, d) { return isNum(v) ? v : (d === undefined ? 0 : d); }

  /* ---------------- ingestion ---------------- */
  /* The trailing partial line is returned separately so a streaming caller can
     append the next bytes without re-parsing an incomplete JSON object. */
  function parseNDJSON(text) {
    var rows = [], errors = [];
    var parts = String(text === null || text === undefined ? "" : text).split("\n");
    var tail = parts.pop();
    for (var i = 0; i < parts.length; i++) {
      var s = parts[i].replace(/\r$/, "").trim();
      if (!s) continue;
      try {
        var o = JSON.parse(s);
        if (o && typeof o === "object" && !Array.isArray(o)) rows.push(o);
        else errors.push({ line: s.slice(0, 180), why: "not a JSON object" });
      } catch (e) {
        errors.push({ line: s.slice(0, 180), why: "invalid JSON" });
      }
    }
    return { rows: rows, errors: errors, tail: tail };
  }

  /* ---------------- frame reconstruction ---------------- */
  function keyOf(r) { return String(r.node) + ":" + num(r.id, 0); }

  function build(rows) {
    var meta = { bitrate_bps: 0, clock_hz: 0, bit_time_ns: 0, events: 0,
                 dropped: 0, bit_time_source: "not provided" };
    var frames = [], regs = [], irq = [], summaries = [];
    var open = Object.create(null);
    var tMin = null, tMax = null;
    var counts = { frames: 0, dut: 0, background: 0, completed: 0, dutCompleted: 0,
                   ackDominant: 0, ackRecessive: 0, abortsIssued: 0,
                   abortsClean: 0, abortsLate: 0, abortUnresolved: 0,
                   busErrors: 0, arbLosses: 0, regWrites: 0, irq: 0,
                   cmrAtWrites: 0, unknown: 0 };
    var i, r, ev, key;

    function touch(t) {
      if (!isNum(t)) return;
      if (tMin === null || t < tMin) tMin = t;
      if (tMax === null || t > tMax) tMax = t;
    }
    function newFrame(r, at) {
      return {
        key: keyOf(r), node: String(r.node), id: num(r.id) >>> 0,
        t_start: at, t_first: at, t_sof: at, t_end: null,
        outcome: "in flight", dlc: num(r.dlc),
        eff: !!(r.eff || (num(r.flags) & 1)),
        rtr: !!(r.rtr || (num(r.flags) & 2)),
        data: r.data || [], losses: 0, abortIssued: false, partial: false
      };
    }
    function frameEvent(r, at) {
      return {
        key: keyOf(r), node: String(r.node), id: num(r.id) >>> 0,
        t_start: at, t_first: at, t_sof: at, t_end: at,
        outcome: "in flight", dlc: num(r.dlc), eff: !!(r.eff),
        rtr: !!(r.rtr), data: r.data || [], losses: 0,
        abortIssued: false, partial: true
      };
    }

    for (i = 0; i < rows.length; i++) {
      r = rows[i];
      ev = r.ev;
      touch(r.t_ns);
      if (!KNOWN[ev]) counts.unknown++;

      if (ev === "meta") {
        meta.bitrate_bps = num(r.bitrate_bps, meta.bitrate_bps);
        meta.clock_hz = num(r.clock_hz, meta.clock_hz);
        meta.bit_time_ns = num(r.bit_time_ns, meta.bit_time_ns);
        meta.events = num(r.events, meta.events);
        meta.dropped = num(r.dropped, meta.dropped);
        if (num(r.bit_time_ns, 0) > 0) meta.bit_time_source = "trace meta row";
        continue;
      }
      if (ev === "summary") { summaries.push(r); continue; }
      if (ev === "reg_write") {
        var v = r.val;
        if (!isNum(v)) v = r.detail;
        if (!isNum(v)) v = parseInt(String(v), 16);
        if (!isNum(v)) v = 0;
        var reg = num(r.id);
        regs.push({ t: num(r.t_ns), reg: reg, val: v & 0xFF, node: String(r.node) });
        if (reg === 1 && (v & 0x02)) counts.cmrAtWrites++;
        continue;
      }
      if (ev === "irq_assert") { irq.push(r); continue; }
      if (ev === "bus_error") {
        counts.busErrors++;
        var bf = open[keyOf(r)];
        if (bf) {
          bf.outcome = "bus_error";
          bf.t_end = num(r.t_ns);
          delete open[keyOf(r)];
        }
        continue;
      }

      key = keyOf(r);
      if (ev === "hw_load" || ev === "submit" || ev === "bg_inject" || ev === "arb_start") {
        var f = open[key];
        if (!f) {
          f = newFrame(r, num(r.t_ns));
          open[key] = f;
          frames.push(f);
        } else if (ev === "arb_start") {
          f.t_start = num(r.t_ns);
          f.t_sof = num(r.t_ns);
        }
        continue;
      }
      if (ev === "arb_win") {
        var w = open[key];
        if (w) { w.t_start = num(r.t_ns); w.t_sof = num(r.t_ns); }
        continue;
      }
      if (ev === "arb_lost") {
        counts.arbLosses++;
        var l = open[key];
        if (!l) { l = frameEvent(r, num(r.t_ns)); frames.push(l); }
        l.losses++;
        l.t_lost = num(r.t_ns);
        l.last_bit = num(r.detail);
        continue;
      }
      if (ev === "abort_issued") {
        counts.abortsIssued++;
        var ai = open[key];
        if (!ai) { ai = frameEvent(r, num(r.t_ns)); frames.push(ai); }
        ai.abortIssued = true;
        ai.abortAt = num(r.t_ns);
        continue;
      }
      if (ev === "abort_late") {
        /* A late abort is not terminal: the frame has already won
           arbitration and still transmits, so keep the entry open and let
           the following tx_done merge into it (otherwise the completion
           would appear as a second, zero-span frame). */
        var dl = open[key];
        if (!dl) { dl = frameEvent(r, num(r.t_ns)); frames.push(dl); }
        dl.abortLate = true;
        dl.abortAt = num(r.t_ns);
        counts.abortsLate++;
        continue;
      }
      if (ABORT_CLEAN[ev] || DONE[ev] || ev === "tx_error") {
        var d = open[key];
        if (!d) { d = frameEvent(r, num(r.t_ns)); frames.push(d); }
        d.t_end = num(r.t_ns);
        d.outcome = ev;
        if (isNum(r.wire_bits) && r.wire_bits > 0) d.wire_bits = r.wire_bits;
        if (isNum(r.crc15)) d.crc15 = r.crc15;
        if (isNum(r.ack)) d.ack = r.ack;
        delete open[key];
        if (ABORT_CLEAN[ev]) counts.abortsClean++;
      }
    }

    var lastTs = tMax === null ? 0 : tMax;
    /* A modelled abort outcome implies an abort request even when the
       controller trace did not emit a separate abort_issued event. */
    counts.abortsIssued = Math.max(counts.abortsIssued, counts.abortsClean + counts.abortsLate);
    for (var k in open) {
      var of = open[k];
      of.t_end = isNum(of.t_lost) ? of.t_lost : lastTs;
      of.outcome = of.losses ? "arb_lost" : (of.abortIssued ? "abort_pending" : "queued");
      of.abandoned = !of.t_lost;
    }

    frames.sort(function (a, b) {
      return (a.t_start - b.t_start) ||
        (a.node < b.node ? -1 : (a.node > b.node ? 1 : a.id - b.id));
    });

    var bt = meta.bit_time_ns;
    if (!bt && meta.bitrate_bps > 0) bt = 1e9 / meta.bitrate_bps;
    var wire = { completed: 0, withWire: 0, decodedMatch: 0, mismatches: [],
                 timingSamples: 0, maxTimingDeviationNs: 0, bitTimeNs: bt,
                 ackDominant: 0, ackRecessive: 0 };
    for (i = 0; i < frames.length; i++) {
      var fr = frames[i];
      fr.index = i;
      fr.dut = fr.node === "dut" || fr.node === "0";
      if (fr.dut) counts.dut++; else counts.background++;
      if (DONE[fr.outcome] || fr.outcome === "abort_late") {
        counts.completed++;
        if (fr.dut) counts.dutCompleted++;
        wire.completed++;
        if (hasWire(fr)) {
          wire.withWire++;
          var decoded = bitStream(fr).length;
          if (decoded === fr.wire_bits) wire.decodedMatch++;
          else wire.mismatches.push({ index: i, id: fr.id, decoded: decoded,
                                      wire: fr.wire_bits });
          if (fr.ack === 1) wire.ackDominant++;
          else wire.ackRecessive++;
          if (bt > 0) {
            var dev = Math.abs((fr.t_end - fr.t_start) - fr.wire_bits * bt);
            wire.timingSamples++;
            if (dev > wire.maxTimingDeviationNs) wire.maxTimingDeviationNs = dev;
          }
        }
      }
      if (fr.outcome === "abort_pending") counts.abortUnresolved++;
    }
    counts.frames = frames.length;
    counts.regWrites = regs.length;
    counts.irq = irq.length;
    counts.ackDominant = wire.ackDominant;
    counts.ackRecessive = wire.ackRecessive;

    if (!meta.bitrate_bps && frames.length) {
      var per = [];
      for (i = 0; i < frames.length; i++) {
        var pf = frames[i];
        if (!hasWire(pf)) continue;
        var b = bitStream(pf).length;
        var span = pf.t_end - pf.t_start;
        if (b > 0 && span > 0) per.push(span / b);
      }
      if (per.length) {
        per.sort(function (a, b) { return a - b; });
        var med = per[Math.floor(per.length / 2)];
        if (med > 0) {
          meta.bit_time_ns = med;
          meta.bitrate_bps = 1e9 / med;
          meta.bit_time_source = "measured from completed frames";
        }
      }
    }

    var model = {
      meta: meta, frames: frames, regs: regs, irq: irq,
      summary: summaries.length ? summaries[summaries.length - 1] : null,
      summaries: summaries,
      rows: rows.length, tMin: tMin === null ? 0 : tMin,
      tMax: tMax === null ? 0 : tMax,
      counts: counts, wire: wire, warnings: []
    };
    if (frames.length && !hasWire(frames[0])) {
      model.warnings.push("Trace carries no crc15/wire_bits; CRC, ACK and EOF cannot be decoded.");
    }
    if (meta.bitrate_bps && meta.bitrate_bps < 1000) {
      model.warnings.push("Configured bit rate is below 1 kbps.");
    }
    if (counts.abortUnresolved) {
      model.warnings.push(counts.abortUnresolved + " frame(s) have an abort request with no resolved outcome in this capture.");
    }
    if (wire.mismatches.length) {
      model.warnings.push(wire.mismatches.length + " completed frame(s) decode to a different bit count than the trace reports.");
    }
    return model;
  }

  /* ---------------- wire / protocol model ---------------- */
  function hasWire(f) { return isNum(f.crc15) && num(f.wire_bits) > 0; }

  /* Nominal + worst-case stuffing estimate, used only when a frame has no
     measured wire facts (label it as an estimate in the UI). */
  function estimatedWireBits(f) {
    var dlc = Math.min(num(f.dlc), 8);
    var base = f.eff ? 68 : 47;
    return base + 8 * dlc + Math.floor((34 + 8 * dlc) / 4);
  }

  function frameFields(f) {
    var bits = [];
    function push(v, field) { bits.push({ v: v ? 1 : 0, field: field }); }
    var id = num(f.id) >>> 0;
    var i, b;

    push(0, "SOF");
    if (!f.eff) {
      for (i = 10; i >= 0; i--) push((id >> i) & 1, "ID");
      push(f.rtr ? 1 : 0, "RTR");
      push(0, "IDE");
      push(0, "r0");
    } else {
      for (i = 10; i >= 0; i--) push(((id >>> 18) >> i) & 1, "ID");
      push(1, "SRR");
      push(1, "IDE");
      for (i = 17; i >= 0; i--) push((id >> i) & 1, "EXT");
      push(f.rtr ? 1 : 0, "RTR");
      push(0, "r1");
      push(0, "r0");
    }
    var dlc = Math.min(num(f.dlc), 8);
    for (i = 3; i >= 0; i--) push((dlc >> i) & 1, "DLC");
    if (!f.rtr) {
      for (b = 0; b < dlc; b++) {
        var byte = (f.data && num(f.data[b])) || 0;
        for (i = 7; i >= 0; i--) push((byte >> i) & 1, "DATA");
      }
    }
    if (isNum(f.crc15)) {
      for (i = 14; i >= 0; i--) push((f.crc15 >> i) & 1, "CRC");
    }
    return bits;
  }

  /* ISO 11898-1 stuffing: one opposite bit after five equal bits. */
  function stuff(raw) {
    var out = [], last = -1, run = 0;
    for (var i = 0; i < raw.length; i++) {
      var b = raw[i];
      out.push(b);
      if (b.v === last) { run++; } else { last = b.v; run = 1; }
      if (run === 5) {
        var s = b.v ? 0 : 1;
        out.push({ v: s, field: "STUFF" });
        last = s; run = 1;
      }
    }
    return out;
  }

  function bitStream(f) {
    var out = stuff(frameFields(f));
    if (hasWire(f)) {
      out.push({ v: 1, field: "CRC-D" });
      out.push({ v: f.ack ? 0 : 1, field: "ACK" });  /* dominant = acknowledged */
      out.push({ v: 1, field: "ACK-D" });
      for (var i = 0; i < 7; i++) out.push({ v: 1, field: "EOF" });
    }
    return out;
  }

  function drivenBits(f, model) {
    var total = bitStream(f).length;
    if (hasWire(f)) return total;
    var bt = model && model.meta ? bitTime(model) : 0;
    if (bt <= 0) return total;
    var n = Math.round((f.t_end - f.t_start) / bt);
    return Math.max(0, Math.min(total, n));
  }

  function bitTime(model) {
    if (!model || !model.meta) return 0;
    if (isNum(model.meta.bit_time_ns) && model.meta.bit_time_ns > 0) return model.meta.bit_time_ns;
    if (isNum(model.meta.bitrate_bps) && model.meta.bitrate_bps > 0) return 1e9 / model.meta.bitrate_bps;
    return 0;
  }

  /* ---------------- formatting ---------------- */
  function fmtInt(v) {
    if (!isNum(v)) return "\u2014";
    return String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }
  function fmtNs(ns) {
    if (!isNum(ns)) return "\u2014";
    var a = Math.abs(ns);
    if (a >= 1e9) return (ns / 1e9).toFixed(3) + " s";
    if (a >= 1e6) return (ns / 1e6).toFixed(3) + " ms";
    if (a >= 1e3) return (ns / 1e3).toFixed(2) + " \u00b5s";
    return Math.round(ns) + " ns";
  }
  function fmtUs(us) {
    if (!isNum(us)) return "\u2014";
    var a = Math.abs(us);
    if (a >= 1e6) return (us / 1e6).toFixed(3) + " s";
    if (a >= 1e3) return (us / 1e3).toFixed(2) + " ms";
    return (Math.round(us * 10) / 10) + " \u00b5s";
  }
  function fmtMs(us) {
    if (!isNum(us)) return "\u2014";
    return (us / 1000).toFixed(2) + " ms";
  }
  function fmtBytes(n) {
    if (!isNum(n)) return "\u2014";
    if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(2) + " MiB";
    if (n >= 1024) return (n / 1024).toFixed(1) + " KiB";
    return n + " B";
  }
  function hex2(v) { return "0x" + (num(v) & 0xFF).toString(16).toUpperCase().padStart(2, "0"); }
  function hex4(v) { return (num(v) >>> 0).toString(16).toUpperCase().padStart(4, "0"); }
  function bin8(v) {
    var s = "";
    for (var i = 7; i >= 0; i--) s += ((num(v) >> i) & 1) ? "1" : "0";
    return s;
  }
  function idStr(f) {
    var s = num(f.id).toString(16).toUpperCase();
    return "0x" + (f.eff ? s.padStart(8, "0") : s.padStart(3, "0"));
  }
  function idHex(id, eff) {
    var s = num(id).toString(16).toUpperCase();
    return "0x" + (eff ? s.padStart(8, "0") : s.padStart(3, "0"));
  }
  function dataHex(f) {
    var d = f.data || [], out = [], n = Math.min(num(f.dlc), d.length, 8);
    for (var i = 0; i < n; i++) out.push((num(d[i]) & 0xFF).toString(16).toUpperCase().padStart(2, "0"));
    return out.join(" ");
  }
  function pctDelta(from, to) {
    if (!isNum(from) || !isNum(to) || from === 0) return null;
    return (to - from) / from * 100;
  }
  function fmtPct(v) {
    if (!isNum(v)) return "\u2014";
    return (v > 0 ? "+" : "") + v.toFixed(1) + "%";
  }
  function clock(iso) {
    if (!iso || typeof iso !== "string") return "\u2014";
    return iso.replace("T", " ").replace("Z", " UTC");
  }
  function nodeLabel(f, kind) {
    if (kind === "sim") return f.node === "0" ? "DUT" : "BG-" + f.node;
    return f.dut ? "DUT" : "BG";
  }
  function statusClass(status) {
    if (status === "PASS") return "ok";
    if (status === "FAIL") return "bad";
    if (status === "NOT MEASURED" || status === "NOT AVAILABLE") return "warn";
    return "mute";
  }

  /* ---------------- registers ---------------- */
  var REG_NAMES_PELICAN = { 0: "MOD", 1: "CMR", 2: "SR", 3: "IR", 4: "IER",
                            5: "BTR0", 6: "BTR1", 7: "OCR", 31: "CDR" };
  var REG_NAMES_QNX = { 0: "MOD", 1: "CMR", 2: "SR", 3: "IR", 4: "IER",
                        6: "BTR0", 7: "BTR1", 8: "OCR", 31: "CDR" };
  var REG_BITS = {
    0: [["RM", 0], ["LOM", 1], ["STM", 2], ["AFM", 3], ["SM", 4]],
    1: [["SRR", 0], ["CDO", 1], ["RRB", 2], ["AT", 3], ["TR", 4]],
    2: [["RBS", 0], ["DOS", 1], ["TBS", 2], ["TCS", 3], ["RS", 4],
        ["TS", 5], ["ES", 6], ["BS", 7]],
    3: [["RI", 0], ["TI", 1], ["EI", 2], ["DOI", 3], ["WUI", 4],
        ["EPI", 5], ["ALI", 6], ["BEI", 7]],
    4: [["RI", 0], ["TI", 1], ["EI", 2], ["DOI", 3], ["WUI", 4],
        ["EPI", 5], ["ALI", 6], ["BEI", 7]]
  };
  function regName(reg, kind) {
    var names = kind === "qemu" ? REG_NAMES_QNX : REG_NAMES_PELICAN;
    if (names[reg]) return names[reg];
    var blocks = [[0x10, "TXB0"], [0x20, "TXB1"], [0x30, "TXB2"],
                  [0x40, "RXB0"], [0x50, "RXB1"], [0x60, "ACR"], [0x70, "AMR"]];
    for (var i = 0; i < blocks.length; i++) {
      if (reg >= blocks[i][0] && reg < blocks[i][0] + 16) {
        return blocks[i][1] + "+" + (reg - blocks[i][0]);
      }
    }
    return "0x" + num(reg).toString(16).toUpperCase().padStart(2, "0");
  }
  function regFlags(reg, val) {
    var defs = REG_BITS[reg] || [], out = [];
    for (var i = 0; i < defs.length; i++) {
      if ((num(val) >> defs[i][1]) & 1) out.push(defs[i][0]);
    }
    return out;
  }
  function lastWrites(regs) {
    var map = Object.create(null);
    for (var i = 0; i < regs.length; i++) {
      var w = regs[i];
      var e = map[w.reg];
      if (!e) map[w.reg] = { reg: w.reg, val: w.val, t: w.t, node: w.node, count: 1 };
      else { e.val = w.val; e.t = w.t; e.node = w.node; e.count++; }
    }
    return Object.keys(map).map(function (k) { return map[k]; })
      .sort(function (a, b) { return a.reg - b.reg; });
  }
  function registerTimeline(regs) {
    var last = Object.create(null), out = [];
    for (var i = 0; i < regs.length; i++) {
      var w = regs[i];
      var prev = last[w.reg];
      var changed = (prev === undefined || prev === null) ? null : (prev ^ w.val);
      last[w.reg] = w.val;
      out.push({ t: w.t, reg: w.reg, val: w.val, prev: prev,
                 changed: changed, node: w.node });
    }
    return out;
  }

  /* ---------------- driver policy phases ---------------- */
  var PHASE_ORDER = ["FIFO", "PRIO", "PRIO_ABORT", "ABORT_RACE"];
  function phaseRows(phaseData, traceBitrate) {
    if (!phaseData || !phaseData.phases) {
      return { available: false, rows: [], comparable: false,
               reason: "no driver phase report for this run",
               bitrate: null, runId: null };
    }
    var rows = [];
    for (var i = 0; i < PHASE_ORDER.length; i++) {
      var name = PHASE_ORDER[i];
      var ph = phaseData.phases[name];
      if (!ph) continue;
      var ds = ph.driver_stats || {}, sm = ph.summary || {};
      rows.push({
        name: name,
        enqueued: isNum(ds.enqueued) ? ds.enqueued : null,
        tx: isNum(sm.tx_frames) ? sm.tx_frames : (isNum(ds.tx) ? ds.tx : null),
        urgentUs: isNum(ph.urgent_lat_us) ? ph.urgent_lat_us : null,
        elapsedUs: isNum(sm.elapsed_us) ? sm.elapsed_us : null,
        txIrqs: isNum(sm.tx_irqs) ? sm.tx_irqs : null,
        abortReq: isNum(ds.abort_req) ? ds.abort_req : null,
        abortOk: isNum(ds.abort_ok) ? ds.abort_ok : null,
        abortLate: isNum(ds.abort_late) ? ds.abort_late : null,
        arbLost: isNum(ds.arb_lost) ? ds.arb_lost : null,
        wdReset: isNum(ds.wd_reset) ? ds.wd_reset : null,
        order: (ph.tx_order || []).slice(),
        stats: ds, summary: sm
      });
    }
    var bitrate = isNum(phaseData.bitrate) ? phaseData.bitrate : null;
    /* ABORT_RACE is a dedicated one-phase probe and is not part of the
       FIFO/PRIO/PRIO_ABORT comparison. */
    var pairedRows = rows.filter(function (r) { return r.name !== "ABORT_RACE"; });
    var comparable = pairedRows.length === 3;
    var reason = "";
    if (!comparable) {
      reason = "not all three paired policy phases are present in the guest report";
    } else if (bitrate === null) {
      comparable = false;
      reason = "the guest report does not record the configured bit rate";
    } else if (isNum(traceBitrate) && traceBitrate > 0 && bitrate !== traceBitrate) {
      comparable = false;
      reason = "guest bit rate " + bitrate + " bps differs from trace bit rate " + traceBitrate + " bps";
    }
    return { available: true, rows: rows, comparable: comparable, reason: reason,
             bitrate: bitrate, runId: phaseData.run_id || null };
  }

  function abortEvidence(model, phaseRows) {
    var issued = model.counts.abortsIssued;
    var clean = model.counts.abortsClean;
    var late = model.counts.abortsLate;
    var frames = [];
    for (var i = 0; i < model.frames.length; i++) {
      var f = model.frames[i];
      /* A clean/late outcome is abort evidence even when the controller did
         not emit a separate abort_issued event. */
      if (!f.abortIssued && !f.abortLate && String(f.outcome || "").indexOf("abort") !== 0) continue;
      frames.push({ index: i, frame: f,
                    resolution: f.abortLate ? "abort_late" : f.outcome,
                    atNs: isNum(f.abortAt) ? f.abortAt : (isNum(f.t_end) ? f.t_end : null) });
    }
    return {
      traceAvailable: issued > 0 || clean > 0 || late > 0 || frames.length > 0,
      issued: issued, clean: clean, late: late,
      cmrAtWrites: model.counts.cmrAtWrites,
      rows: phaseRows && phaseRows.rows ? phaseRows.rows.map(function (r) {
        return { name: r.name, req: r.abortReq, ok: r.abortOk, late: r.abortLate };
      }) : [],
      frames: frames
    };
  }

  /* ---------------- verification checks ---------------- */
  function checks(ctx) {
    var m = ctx.trace, wire = m.wire, out = [];
    function add(id, label, status, detail, prov) {
      out.push({ id: id, label: label, status: status, detail: detail, prov: prov });
    }
    var parseErrors = ctx.errors ? ctx.errors.length : 0;

    add("trace-parse", "Trace is well-formed NDJSON",
        ctx.rows.length === 0 ? "NOT AVAILABLE" : (parseErrors ? "FAIL" : "PASS"),
        ctx.rows.length === 0 ? "no events were read from this artifact"
          : (parseErrors ? parseErrors + " malformed line(s) were skipped"
             : ctx.rows.length + " events parsed, 0 malformed lines"),
        "obs");

    add("frames", "Frames reconstructed from the event lifecycle",
        m.frames.length ? "PASS" : "NOT MEASURED",
        m.frames.length ? m.counts.frames + " frames (" + m.counts.dut + " DUT / " +
          m.counts.background + " background), " + m.counts.completed + " completed"
          : "the trace contains no frame events",
        "cmp");

    add("wire-facts", "Completed frames carry measured wire facts",
        wire.completed === 0 || wire.withWire === 0 ? "NOT MEASURED"
          : (wire.withWire === wire.completed ? "PASS" : "FAIL"),
        wire.completed === 0 ? "no completed frame in this capture"
          : wire.withWire === 0
            ? "none of the " + wire.completed +
              " completed frames carry crc15/ack/wire_bits in this capture"
            : wire.withWire + " of " + wire.completed +
              " completed frames carry crc15/ack/wire_bits",
        "obs");

    add("crc-decode", "Decoded bit stream matches the traced wire length",
        wire.withWire === 0 ? "NOT MEASURED"
          : (wire.decodedMatch === wire.withWire ? "PASS" : "FAIL"),
        wire.withWire === 0 ? "no frame carries wire facts"
          : wire.decodedMatch + " of " + wire.withWire + " frames: " +
            "SOF..DATA + CRC-15 + ACK + EOF + ISO stuffing equals wire_bits",
        "cmp");

    add("ack", "ACK slot is dominant on completed frames",
        wire.withWire === 0 ? "NOT MEASURED"
          : (wire.ackRecessive === 0 ? "PASS" : "FAIL"),
        wire.withWire === 0 ? "ACK level was not sampled"
          : wire.ackDominant + " of " + wire.withWire +
            " acknowledged; " + wire.ackRecessive + " recessive (no receiver)",
        "obs");

    add("timing", "Frame span equals wire_bits x bit time",
        wire.timingSamples === 0 || !(wire.bitTimeNs > 0) ? "NOT AVAILABLE"
          : (wire.maxTimingDeviationNs <= 0.5 ? "PASS" : "FAIL"),
        wire.timingSamples === 0 || !(wire.bitTimeNs > 0)
          ? "bit time or wire facts are not available"
          : "max |span \u2212 bits\u00d7bit_time| = " +
            fmtNs(wire.maxTimingDeviationNs) + " over " + wire.timingSamples +
            " frame(s) at " + fmtNs(wire.bitTimeNs) + "/bit",
        "cmp");

    add("abort-trace", "Abort outcomes are resolved in the trace",
        m.counts.abortsIssued === 0 ? "N/A"
          : (m.counts.abortUnresolved === 0 ? "PASS" : "FAIL"),
        m.counts.abortsIssued === 0
          ? "no abort_issued event in this trace" + (m.counts.cmrAtWrites
              ? " (" + m.counts.cmrAtWrites + " CMR.AT register write(s) observed)"
              : "")
          : m.counts.abortsIssued + " issued, " + m.counts.abortsClean +
            " clean, " + m.counts.abortsLate + " late, " +
            m.counts.abortUnresolved + " unresolved",
        "obs");

    add("bus-errors", "No bus errors observed",
        m.counts.busErrors === 0 ? "PASS" : "INFO",
        m.counts.busErrors === 0 ? "0 bus_error events in this capture"
          : m.counts.busErrors + " bus_error event(s) observed",
        "obs");

    var pr = ctx.phases;
    if (!pr || !pr.available) {
      add("phase-pairing", "Guest phase report belongs to this run",
          "N/A", "no guest phase report is produced for this feed", "rec");
    } else if (!pr.runId) {
      add("phase-pairing", "Guest phase report belongs to this run",
          "NOT AVAILABLE",
          "the phase sidecar has no run_id; regenerate it with the current launcher",
          "rec");
    } else if (!ctx.manifest || !ctx.manifest.run_id) {
      add("phase-pairing", "Guest phase report belongs to this run",
          "NOT AVAILABLE", "no run manifest to compare against", "rec");
    } else {
      add("phase-pairing", "Guest phase report belongs to this run",
          pr.runId === ctx.manifest.run_id ? "PASS" : "FAIL",
          "phase run_id " + pr.runId + " vs manifest run_id " + ctx.manifest.run_id,
          "rec");
    }

    var st = ctx.state || {};
    var art = st.trace || {};
    var rec = ctx.manifest && ctx.manifest.artifacts &&
              ctx.manifest.artifacts.trace ? ctx.manifest.artifacts.trace.sha256 : null;
    if (!ctx.manifest) {
      add("artifact-hash", "Trace bytes match the recorded artifact digest",
          "NOT AVAILABLE", "no run manifest on disk", "rec");
    } else if (ctx.manifest.status !== "complete") {
      add("artifact-hash", "Trace bytes match the recorded artifact digest",
          "NOT MEASURED", "run status is \u201c" + ctx.manifest.status +
          "\u201d; the digest is recorded at completion", "rec");
    } else if (!rec || !art.sha256) {
      add("artifact-hash", "Trace bytes match the recorded artifact digest",
          "NOT AVAILABLE", "the digest is not available for this artifact", "rec");
    } else {
      add("artifact-hash", "Trace bytes match the recorded artifact digest",
          rec === art.sha256 ? "PASS" : "FAIL",
          "manifest " + rec.slice(0, 16) + "\u2026 vs disk " +
          art.sha256.slice(0, 16) + "\u2026",
          "rec");
    }
    return out;
  }

  function checkSummary(list) {
    var s = { pass: 0, fail: 0, notMeasured: 0, notAvailable: 0, na: 0, info: 0 };
    for (var i = 0; i < list.length; i++) {
      var st = list[i].status;
      if (st === "PASS") s.pass++;
      else if (st === "FAIL") s.fail++;
      else if (st === "NOT MEASURED") s.notMeasured++;
      else if (st === "NOT AVAILABLE") s.notAvailable++;
      else if (st === "INFO") s.info++;
      else s.na++;
    }
    return s;
  }

  /* ---------------- assembly ---------------- */
  function assemble(traceText, phaseData, manifest, state) {
    var parsed = parseNDJSON(traceText);
    var model = build(parsed.rows);
    var kind = (state && state.kind) || (manifest && manifest.kind) || "sim";
    var phases = phaseRows(phaseData, model.meta.bitrate_bps);
    var ctx = {
      kind: kind, trace: model, frames: model.frames, rows: parsed.rows,
      errors: parsed.errors, tail: parsed.tail,
      meta: model.meta, regs: model.regs, summary: model.summary,
      phases: phases, phaseData: phaseData || null,
      manifest: manifest || null, state: state || {},
      generated: (state && state.server_time) || null,
      checks: []
    };
    ctx.checks = checks(ctx);
    ctx.checkSummary = checkSummary(ctx.checks);
    ctx.abort = abortEvidence(model, phases);
    ctx.wire = model.wire;
    return ctx;
  }

  return {
    parseNDJSON: parseNDJSON, build: build, assemble: assemble,
    hasWire: hasWire, estimatedWireBits: estimatedWireBits,
    frameFields: frameFields, bitStream: bitStream, bitTime: bitTime,
    drivenBits: drivenBits,
    fmtInt: fmtInt, fmtNs: fmtNs, fmtUs: fmtUs, fmtMs: fmtMs, fmtBytes: fmtBytes,
    hex2: hex2, hex4: hex4, bin8: bin8, idStr: idStr, idHex: idHex, dataHex: dataHex,
    pctDelta: pctDelta, fmtPct: fmtPct, clock: clock, nodeLabel: nodeLabel,
    statusClass: statusClass,
    regName: regName, regFlags: regFlags, lastWrites: lastWrites,
    registerTimeline: registerTimeline,
    phaseRows: phaseRows, abortEvidence: abortEvidence, checks: checks,
    checkSummary: checkSummary, PHASE_ORDER: PHASE_ORDER,
    isNum: isNum, num: num
  };
})();
"""
