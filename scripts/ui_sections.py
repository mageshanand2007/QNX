"""Section renderers shared by the live workbench and the offline report.

``Render`` is pure HTML generation from the ``Core.assemble`` context, except
for :func:`mountAnalyser`, which binds the shared canvas instrument to the
markup it just produced. The report reuses these functions verbatim.
"""

from __future__ import annotations

SECTIONS_JS = r"""
"use strict";
var Render = (function () {
  var currentCtx = null;
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c];
    });
  }
  function n(v) { return Core.isNum(v) ? v : null; }
  function nOr(v, text) { return Core.isNum(v) ? String(v) : '<span class="note">' + text + '</span>'; }
  function cls(status) { return status === "INFO" ? "info" : Core.statusClass(status); }
  function badge(status) { return '<span class="badge ' + cls(status) + '">' + esc(status) + '</span>'; }
  function prov(kind, label) {
    var map = { obs: "Observed", cmp: "Derived", rec: "Artifact", cfg: "Configured",
                guest: "Guest", model: "Model" };
    return '<span class="prov ' + kind + '">' + esc(label || map[kind] || kind) + '</span>';
  }
  function panel(title, hint, body, tight) {
    return '<div class="panel">' +
      '<div class="panel-h"><h2>' + esc(title) + '</h2>' +
      (hint ? '<span class="hint">' + hint + '</span>' : '') + '</div>' +
      '<div class="panel-b' + (tight ? ' tight' : '') + '">' + body + '</div></div>';
  }
  function kv(rows) {
    return '<div class="kv">' + rows.map(function (r) {
      return '<span class="k">' + esc(r[0]) + '</span><span class="v' +
        (r[3] ? ' mono' : '') + '">' + (r[1] === null || r[1] === undefined ? '\u2014' : r[1]) +
        (r[2] ? ' <span class="sub">' + r[2] + '</span>' : '') +
        (r[4] ? ' ' + prov(r[4]) : '') + '</span>';
    }).join("") + '</div>';
  }
  function kpi(label, value, sub, empty) {
    return '<div class="kpi' + (empty ? ' empty' : '') + '"><span class="k">' + esc(label) +
      '</span><b>' + value + '</b><span class="s">' + (sub || "") + '</span></div>';
  }
  function kpis(items) { return '<div class="kpis">' + items.join("") + '</div>'; }
  function fmtBitrate(bps) {
    if (!Core.isNum(bps) || bps <= 0) return "\u2014";
    if (bps >= 1e6) return (bps / 1e6).toFixed(2) + " Mbps";
    if (bps >= 1e3) return (bps / 1e3).toFixed(1).replace(/\.0$/, "") + " kbps";
    return bps + " bps";
  }
  function yesNo(v) { return v === true ? "yes" : (v === false ? "no" : "\u2014"); }
  function shortHash(h) { return h ? h.slice(0, 16) + "\u2026" : "\u2014"; }
  function ageText(s) {
    if (!Core.isNum(s)) return "age unknown";
    if (s < 1) return "just now";
    if (s < 60) return s.toFixed(1) + " s ago";
    return (s / 60).toFixed(1) + " min ago";
  }
  function feedState(ctx, client) {
    var st = ctx.state || {}, m = ctx.manifest, tr = st.trace || {};
    var sim = { key: "unknown", label: "No run manifest", cls: "" };
    if (m) {
      if (m.status === "running") sim = { key: "running", label: "Simulator running", cls: "info" };
      else if (m.status === "complete") sim = { key: "complete", label: "Run complete", cls: "ok" };
      else if (m.status === "failed") sim = { key: "failed", label: "Run failed", cls: "bad" };
      else sim = { key: "other", label: "Run status: " + m.status, cls: "warn" };
    }
    var feed;
    if (!tr.exists) feed = { key: "waiting", label: "Waiting for trace file", cls: "warn" };
    else if (m && m.status === "running") {
      feed = (Core.isNum(st.trace_age_s) && st.trace_age_s < 4)
        ? { key: "streaming", label: "Trace streaming", cls: "info" }
        : { key: "stalled", label: "Trace stalled", cls: "warn" };
    } else if (m && st.stale) feed = { key: "stale", label: "Trace replaced", cls: "bad" };
    else if (m && m.status === "complete" && st.trace_matches_manifest === true)
      feed = { key: "complete", label: "Trace complete", cls: "ok" };
    else feed = { key: "ready", label: "Trace loaded", cls: "ok" };
    var view;
    if (!client || client.mode === "report") view = { key: "snapshot", label: "Static snapshot", cls: "" };
    else if (client.hold) view = { key: "held", label: "View paused (capture continues)", cls: "warn" };
    else view = { key: "following", label: "Following live edge", cls: "ok" };
    return { simulator: sim, trace: feed, view: view, age: st.trace_age_s };
  }
  function pill(label, kind) {
    return '<span class="pill ' + (kind || "") + '"><span class="dot"></span>' + esc(label) + '</span>';
  }

  /* ---------------- overview ---------------- */
  function overview(ctx) {
    var t = ctx.trace, m = ctx.manifest, st = ctx.state || {};
    var cfg = (m && m.config) || {};
    var meta = t.meta;
    var wire = t.wire;

    var idRows = [];
    idRows.push(["Run ID", m ? '<span class="mono">' + esc(m.run_id) + '</span>' : null,
                 m ? null : "no manifest", false, null]);
    idRows.push(["Status", m ? badge(m.status.toUpperCase()) : "\u2014", null, false, null]);
    idRows.push(["Started", Core.clock(m && m.started_at), null, true, "rec"]);
    idRows.push(["Finished", Core.clock(m && m.finished_at), null, true, "rec"]);
    idRows.push(["Wall duration", Core.isNum(m && m.duration_s) ? m.duration_s + " s" : null, null, false, "rec"]);
    idRows.push(["Manifest", '<span class="mono">' + esc(st.manifest_path || "\u2014") + '</span>', null, false, null]);
    if (m && m.error) idRows.push(["Error", '<span style="color:#B91C1C">' + esc(m.error) + '</span>', null, false, null]);

    var cfgRows = [];
    cfgRows.push(["Bit rate", fmtBitrate(meta.bitrate_bps), meta.bit_time_source, false, "obs"]);
    cfgRows.push(["Bit time", Core.fmtNs(meta.bit_time_ns), null, false, "obs"]);
    if (Core.isNum(cfg.bitrate_bps)) cfgRows.push(["Configured rate", fmtBitrate(cfg.bitrate_bps), null, false, "cfg"]);
    cfgRows.push(["Controller", cfg.controller || "SJA1000 PeliCAN", null, false, "cfg"]);
    cfgRows.push(["Bus", cfg.bus || "timed virtual CAN bus", null, false, "cfg"]);
    if (cfg.guest) cfgRows.push(["Guest", esc(cfg.guest), null, false, "cfg"]);
    if (cfg.icount_shift) cfgRows.push(["icount shift", esc(String(cfg.icount_shift)), null, false, "cfg"]);
    if (Core.isNum(cfg.bg_burst)) cfgRows.push(["Background burst", String(cfg.bg_burst), null, false, "cfg"]);
    if (cfg.scenario) cfgRows.push(["Scenario", '<span class="mono">' + esc(cfg.scenario) + '</span>', null, false, "cfg"]);
    if (cfg.deterministic === true) cfgRows.push(["Deterministic", "yes", null, false, "cfg"]);

    var artRows = [];
    artRows.push(["Trace", '<span class="mono">' + esc((st.trace && st.trace.path) || "\u2014") + '</span>',
                  st.trace && st.trace.exists
                    ? Core.fmtBytes(st.trace.bytes) + " \u00b7 " + Core.fmtInt(st.trace.lines) + " lines"
                    : "not present", false, "rec"]);
    artRows.push(["Trace age", st.trace && st.trace.exists ? ageText(st.trace_age_s) : null, null, false, "rec"]);
    artRows.push(["Trace digest", st.trace && st.trace.sha256 ? '<span class="mono">' + shortHash(st.trace.sha256) + '</span>' : null,
                  null, false, "rec"]);
    artRows.push(["Digest match", st.trace_matches_manifest === true ? badge("PASS")
                    : (st.trace_matches_manifest === false ? badge("FAIL") : "\u2014"),
                  null, false, "cmp"]);
    artRows.push(["Phases", st.phases && st.phases.exists ? "present" : "not available",
                  st.phases && st.phases.exists ? Core.fmtBytes(st.phases.bytes) : null, false, "rec"]);
    artRows.push(["Phase run ID", st.phases_run_id ? '<span class="mono">' + esc(st.phases_run_id) + '</span>' : null,
                  st.phases_run_id ? null : "not recorded", false, "rec"]);
    artRows.push(["Events", Core.fmtInt(ctx.rows.length), null, false, "obs"]);
    if (t.meta.dropped) artRows.push(["Dropped events", Core.fmtInt(t.meta.dropped), "trace ring", false, "obs"]);

    var items = [
      kpi("Frames observed", Core.fmtInt(t.counts.frames),
          Core.fmtInt(t.counts.dut) + " DUT \u00b7 " + Core.fmtInt(t.counts.background) + " background"),
      kpi("Completed TX", Core.fmtInt(t.counts.completed),
          Core.fmtInt(wire.withWire) + " with wire facts"),
      kpi("ACK coverage", wire.withWire ? wire.ackDominant + " / " + wire.withWire : "Not measured",
          wire.withWire ? "dominant ACK slots" : "no completed frame", !wire.withWire),
      kpi("Arbitration losses", Core.fmtInt(t.counts.arbLosses),
          "observed bus contention"),
      kpi("Abort requests", Core.fmtInt(t.counts.abortsIssued),
          t.counts.abortsIssued
            ? Core.fmtInt(t.counts.abortsClean) + " clean \u00b7 " + Core.fmtInt(t.counts.abortsLate) + " late"
            : "none requested"),
      kpi("Bus errors", Core.fmtInt(t.counts.busErrors),
          t.counts.busErrors ? "error frames observed" : "none observed")
    ];

    var warnHtml = "";
    if (t.warnings.length) {
      warnHtml = '<div class="banner warn"><span><b>Trace notes.</b> ' +
        esc(t.warnings.join(" ")) + '</span></div>';
    }

    return warnHtml + kpis(items) +
      '<div class="grid2">' +
        panel("Run identity", "from the run manifest", kv(idRows)) +
        panel("Configuration", "configured vs observed", kv(cfgRows)) +
      '</div>' +
      '<div class="grid2" style="margin-top:14px">' +
        panel("Artifacts", "files this view is built from", kv(artRows)) +
        panel("How to read this page", null,
          '<div class="note"><b>Observed</b> \u2014 read directly from a trace row.</div>' +
          '<div class="note"><b>Derived</b> \u2014 computed from observed rows by one shared data layer.</div>' +
          '<div class="note"><b>Artifact</b> \u2014 a file identity or digest recorded when the run completed.</div>' +
          '<div class="note"><b>Configured</b> \u2014 an input to the run, not a measurement.</div>' +
          '<div class="note" style="margin-top:8px">A dash means the artifact does not contain the value. ' +
          'It is never replaced by zero.</div>') +
      '</div>';
  }

  /* ---------------- bus analyser ---------------- */
  function bus(ctx) {
    var t = ctx.trace;
    return '<div class="toolbar no-print">' +
      '<button class="btn" id="btnFollow">Follow</button>' +
      '<button class="btn" data-zoom="fit">Fit all</button>' +
      '<button class="btn" data-zoom="frame">Last frame</button>' +
      '<button class="btn" data-zoom="in">Zoom +</button>' +
      '<button class="btn" data-zoom="out">Zoom \u2212</button>' +
      '<span class="sep"></span>' +
      '<button class="btn" id="btnA">Cursor A</button>' +
      '<button class="btn" id="btnB">Cursor B</button>' +
      '<button class="btn ghost" id="btnClear">Clear</button>' +
      '<span class="readout">' +
        '<span>t <b id="rt">\u2014</b></span>' +
        '<span>\u0394t <b id="rdt">\u2014</b></span>' +
        '<span>1/\u0394t <b id="rf">\u2014</b></span>' +
        '<span>bits <b id="rbits">\u2014</b></span>' +
        '<span>window <b id="rwin">\u2014</b></span>' +
      '</span>' +
    '</div>' +
    '<div class="scope-grid">' +
      '<div class="scope-wrap"><canvas id="cv"></canvas>' +
        '<span class="hint">drag to pan \u00b7 wheel to zoom \u00b7 click a frame \u00b7 A/B cursors</span></div>' +
      '<div class="rail">' +
        panel("Selected frame", '<span id="detailProv"></span>', '<div id="detail" class="note">Click a frame bar or a row to inspect it.</div>') +
        panel("Register snapshot", "last observed write", '<div id="regsMini" class="note">No register writes in this feed.</div>') +
        panel("Decode", null,
          '<div class="kv">' +
            '<span class="k">SOF..DATA</span><span class="v">reconstructed from the frame record</span>' +
            '<span class="k">CRC-15</span><span class="v">measured by the model (poly 0x4599)</span>' +
            '<span class="k">ACK / EOF</span><span class="v">measured on the modelled wire</span>' +
            '<span class="k">Bit time</span><span class="v">' + Core.fmtNs(t.meta.bit_time_ns) + '</span>' +
          '</div>') +
      '</div>' +
    '</div>' +
    '<div class="dock no-print">' +
      '<div class="panel-h"><h2>Frames on the wire</h2>' +
        '<input type="search" id="frameSearch" placeholder="filter id, data, outcome\u2026">' +
        '<span class="hint" id="frameCount">' + Core.fmtInt(t.frames.length) + ' frames</span></div>' +
      '<div class="scroll"><table class="tbl"><thead><tr>' +
        '<th class="num">t (\u00b5s)</th><th>node</th><th>id</th><th class="num">dlc</th>' +
        '<th>data</th><th>wire bits</th><th>outcome</th></tr></thead>' +
        '<tbody id="frameBody">' + frameRows(ctx) + '</tbody></table></div>' +
    '</div>';
  }

  function frameRows(ctx, filter) {
    var f = (filter || "").toLowerCase();
    var out = [], shown = 0;
    for (var i = 0; i < ctx.frames.length; i++) {
      var fr = ctx.frames[i];
      var node = Core.nodeLabel(fr, ctx.kind);
      var id = Core.idStr(fr);
      var dat = Core.dataHex(fr);
      var hay = (node + " " + id + " " + dat + " " + fr.outcome + " " + fr.dlc).toLowerCase();
      if (f && hay.indexOf(f) < 0) continue;
      shown++;
      out.push('<tr data-i="' + i + '">' +
        '<td class="num mono">' + ((fr.t_start - ctx.trace.tMin) / 1000).toFixed(1) + '</td>' +
        '<td>' + esc(node) + '</td>' +
        '<td class="mono">' + esc(id) + '</td>' +
        '<td class="num">' + fr.dlc + '</td>' +
        '<td class="mono">' + (esc(dat) || "\u2014") + '</td>' +
        '<td class="mono">' + (Core.hasWire(fr) ? fr.wire_bits : '<span class="note">partial</span>') + '</td>' +
        '<td>' + esc(fr.outcome) + '</td></tr>');
      if (shown >= 500) break;
    }
    return out.length ? out.join("") : '<tr><td colspan="7"><span class="note">No frame matches this filter.</span></td></tr>';
  }

  function detail(ctx, info) {
    var el = document.getElementById("detail");
    var pv = document.getElementById("detailProv");
    if (!el) return;
    if (!info || !info.frame) {
      el.innerHTML = "Click a frame bar or a row to inspect it.";
      if (pv) pv.innerHTML = "";
      return;
    }
    var f = info.frame;
    var dur = f.t_end - f.t_start;
    var bt = Core.bitTime({ meta: ctx.meta });
    var planned = Core.bitStream(f).length;
    var driven = Core.drivenBits(f, { meta: ctx.meta });
    var dat = Core.dataHex(f);
    var decoded = Core.hasWire(f) ? planned : null;
    var resultCls = (f.outcome === "tx_done" || f.outcome === "tx_ack") ? "ok"
      : (f.outcome === "abort_late" || f.outcome === "bus_error") ? "bad"
      : (f.outcome.indexOf("abort") === 0) ? "warn" : "mute";
    if (pv) pv.innerHTML = Core.hasWire(f) ? prov("obs", "wire facts") : prov("cmp", "reconstructed");
    el.innerHTML = '<div class="kv">' +
      '<span class="k">id</span><span class="v mono">' + esc(Core.idStr(f)) + ' <span class="sub">' +
        (f.eff ? "extended" : "standard") + (f.rtr ? " \u00b7 RTR" : "") + '</span></span>' +
      '<span class="k">node</span><span class="v">' + esc(Core.nodeLabel(f, ctx.kind)) +
        ' <span class="sub">' + (f.dut ? "device under test" : "background station") + '</span></span>' +
      '<span class="k">payload</span><span class="v mono">' + f.dlc + ' B <span class="sub">' + (esc(dat) || "\u2014") + '</span></span>' +
      '<span class="k">on wire</span><span class="v">' + Core.fmtNs(dur) +
        ' <span class="sub">' + (bt ? (dur / bt).toFixed(0) + ' bits' : "bit time unknown") + '</span></span>' +
      '<span class="k">time</span><span class="v mono">' + Core.fmtNs(f.t_start - ctx.trace.tMin) + ' \u2192 ' +
        Core.fmtNs(f.t_end - ctx.trace.tMin) + '</span>' +
      '<span class="k">crc15</span><span class="v mono">' + (Core.hasWire(f) ? "0x" + Core.hex4(f.crc15) : "\u2014") +
        ' <span class="sub">' + (Core.hasWire(f) ? "measured" : "not on the wire") + '</span></span>' +
      '<span class="k">ack</span><span class="v">' + (Core.hasWire(f)
        ? (f.ack ? "dominant (0) <span class=\"sub\">acknowledged</span>" : "recessive (1) <span class=\"sub\">no receiver</span>")
        : "\u2014 <span class=\"sub\">not sampled</span>") + '</span>' +
      '<span class="k">stream</span><span class="v">' + planned + ' bits <span class="sub">decoded incl. stuffing</span></span>' +
      '<span class="k">wire bits</span><span class="v mono">' + (Core.hasWire(f) ? f.wire_bits : driven) +
        ' <span class="sub">' + (Core.hasWire(f)
          ? (decoded === f.wire_bits ? "matches decode" : "decode mismatch")
          : "partial drive, no CRC/ACK/EOF") + '</span></span>' +
      '<span class="k">result</span><span class="v"><span class="badge ' + resultCls + '">' + esc(f.outcome) +
        '</span>' + (f.losses ? ' <span class="sub">' + f.losses + ' arb loss</span>' : "") + '</span>' +
      '</div>';
  }

  function regMini(ctx) {
    var el = document.getElementById("regsMini");
    if (!el) return;
    if (!ctx.regs.length) { el.innerHTML = "No register writes in this feed."; return; }
    var last = Core.lastWrites(ctx.regs);
    var bits = [];
    for (var i = 0; i < last.length; i++) {
      var w = last[i];
      if (w.reg > 8 && w.reg < 31) continue;
      bits.push('<span class="k">' + esc(Core.regName(w.reg, ctx.kind)) + '</span>' +
        '<span class="v mono">' + Core.hex2(w.val) + ' <span class="sub">' + Core.bin8(w.val) + '</span></span>');
    }
    el.innerHTML = '<div class="kv">' + bits.join("") + '</div>' +
      '<div class="note" style="margin-top:6px">Last observed write \u2014 not a reconstructed state.</div>';
  }

  /* ---------------- registers ---------------- */
  function registers(ctx) {
    if (!ctx.regs.length) {
      return '<div class="empty">No register-write events in this capture.<br>' +
        'The current device model traces writes to the PeliCAN register window; ' +
        'an older capture was produced without that probe.</div>';
    }
    var kind = ctx.kind;
    var last = Core.lastWrites(ctx.regs);
    var rows = [], i;
    for (i = 0; i < last.length; i++) {
      var w = last[i];
      var flags = Core.regFlags(w.reg, w.val);
      rows.push('<tr><td class="mono">' + Core.hex2(w.reg) + '</td>' +
        '<td>' + esc(Core.regName(w.reg, kind)) + '</td>' +
        '<td class="mono">' + Core.hex2(w.val) + '</td>' +
        '<td class="mono">' + Core.bin8(w.val) + '</td>' +
        '<td>' + (flags.length ? flags.map(function (x) { return '<span class="badge">' + esc(x) + '</span>'; }).join(" ") : '<span class="note">\u2014</span>') + '</td>' +
        '<td class="num">' + Core.fmtInt(w.count) + '</td>' +
        '<td class="mono">' + Core.fmtNs(w.t - ctx.trace.tMin) + '</td></tr>');
    }
    var tl = Core.registerTimeline(ctx.regs);
    var trows = [];
    for (i = tl.length - 1; i >= 0 && trows.length < 400; i--) {
      var e = tl[i];
      trows.push('<tr><td class="mono">' + Core.fmtNs(e.t - ctx.trace.tMin) + '</td>' +
        '<td class="mono">' + Core.hex2(e.reg) + '</td>' +
        '<td>' + esc(Core.regName(e.reg, kind)) + '</td>' +
        '<td class="mono">' + Core.hex2(e.val) + '</td>' +
        '<td class="mono">' + (e.changed === null ? '<span class="note">first</span>' : (e.changed ? "0x" + e.changed.toString(16).toUpperCase().padStart(2, "0") : "\u2014")) + '</td>' +
        '<td>' + esc(e.node) + '</td></tr>');
    }
    return '<div class="banner info"><span><b>Write timeline, not controller state.</b> ' +
      'Each row is a physical write observed by the device probe. Reads, reset values and ' +
      'bits changed by the controller itself are not traced, so this is not a reconstruction ' +
      'of the live register file.</span></div>' +
      kpis([
        kpi("Register writes", Core.fmtInt(ctx.regs.length), "observed bus writes"),
        kpi("Registers touched", Core.fmtInt(last.length), "distinct offsets"),
        kpi("CMR.AT writes", Core.fmtInt(ctx.trace.counts.cmrAtWrites), "abort-request bit"),
        kpi("Probe", "device model", ctx.kind === "qemu" ? "QEMU SJA1000" : "C SJA1000 model")
      ]) +
      panel("Last observed write per register", "ordered by offset", '<div class="scroll y">' +
        '<table class="tbl"><thead><tr><th>offset</th><th>register</th><th>value</th><th>bits</th>' +
        '<th>decoded flags</th><th class="num">writes</th><th>last write</th></tr></thead><tbody>' +
        rows.join("") + '</tbody></table></div>', true) +
      '<div class="panel" style="margin-top:14px"><div class="panel-h"><h2>Write timeline</h2>' +
        '<span class="hint">newest first \u00b7 offsets per feed</span></div>' +
        '<div class="scroll y-lg"><table class="tbl"><thead><tr><th>time</th><th>offset</th>' +
        '<th>register</th><th>value</th><th>changed bits</th><th>node</th></tr></thead><tbody>' +
        trows.join("") + '</tbody></table></div></div>' +
      '<div class="note" style="margin-top:10px">Offset naming follows the writer: the portable C model uses the ' +
        'PeliCAN map (BTR0/BTR1/OCR at 0x05/0x06/0x07); the QNX driver writes its documented layout ' +
        '(0x06/0x07/0x08). Values are shown verbatim.</div>';
  }

  /* ---------------- driver policies ---------------- */
  function policyTable(ctx) {
    var pr = ctx.phases;
    if (!pr.available) {
      return '<div class="empty">No guest driver phase report for this run.<br>' +
        (ctx.kind === "sim"
          ? "The deterministic C scenario reports model metrics instead of driver policies."
          : "Run scripts/run_qemu_demo.py to produce FIFO / PRIO / PRIO_ABORT results.") + '</div>';
    }
    var rows = [], maxLat = 0, i;
    for (i = 0; i < pr.rows.length; i++) {
      var r = pr.rows[i];
      if (Core.isNum(r.urgentUs) && r.urgentUs > maxLat) maxLat = r.urgentUs;
    }
    for (i = 0; i < pr.rows.length; i++) {
      r = pr.rows[i];
      var order = r.order.map(function (x) { return Core.idHex(x, false); }).join(" \u00b7 ");
      rows.push('<tr><td><b>' + esc(r.name) + '</b></td>' +
        '<td class="num">' + (r.enqueued === null ? "\u2014" : r.enqueued) + '</td>' +
        '<td class="num">' + (r.tx === null ? "\u2014" : r.tx) + '</td>' +
        '<td class="mono wrap">' + (order || "\u2014") + '</td>' +
        '<td class="num">' + (r.urgentUs === null ? '<span class="note">Not measured</span>' : Core.fmtUs(r.urgentUs)) + '</td>' +
        '<td class="num">' + (r.abortReq === null ? "\u2014" : r.abortReq) + '</td>' +
        '<td class="num">' + (r.abortOk === null ? "\u2014" : r.abortOk) + '</td>' +
        '<td class="num">' + (r.abortLate === null ? "\u2014" : r.abortLate) + '</td>' +
        '<td class="num">' + (r.elapsedUs === null ? "\u2014" : Core.fmtUs(r.elapsedUs)) + '</td></tr>');
    }
    var bars = [];
    for (i = 0; i < pr.rows.length; i++) {
      r = pr.rows[i];
      if (r.urgentUs === null) {
        bars.push('<div class="bar-row"><span class="lbl">' + esc(r.name) + '</span>' +
          '<span class="track"></span><span class="val note">Not measured</span></div>');
        continue;
      }
      var pct = maxLat > 0 ? Math.max(2, r.urgentUs / maxLat * 100) : 0;
      var delta = i > 0 && pr.rows[0].urgentUs ? Core.pctDelta(pr.rows[0].urgentUs, r.urgentUs) : null;
      bars.push('<div class="bar-row"><span class="lbl">' + esc(r.name) + '</span>' +
        '<span class="track"><span class="fill' + (i ? " alt" : "") + '" style="width:' + pct.toFixed(1) + '%"></span></span>' +
        '<span class="val">' + Core.fmtUs(r.urgentUs) + (delta === null ? "" :
          ' <span class="note">' + Core.fmtPct(delta) + '</span>') + '</span></div>');
    }
    var guard = "";
    if (!pr.comparable) {
      guard = '<div class="banner warn"><span><b>Not directly comparable.</b> ' + esc(pr.reason) +
        '. The numbers below are shown as recorded.</span></div>';
    }
    return guard +
      panel("Policy comparison", "guest driver counters and guest-monotonic timestamps",
        '<div class="scroll"><table class="tbl"><thead><tr>' +
          '<th>policy</th><th class="num">enqueued</th><th class="num">tx</th><th>wire order</th>' +
          '<th class="num">urgent latency</th><th class="num">abort req</th><th class="num">ok</th>' +
          '<th class="num">late</th><th class="num">phase elapsed</th></tr></thead><tbody>' +
          rows.join("") + '</tbody></table></div>', true) +
      panel("Urgent-frame response", "guest-reported latency, lower is better",
        '<div class="bars">' + bars.join("") + '</div>' +
        '<div class="note" style="margin-top:10px">Latency is reported by the guest workload on ' +
        'CLOCK_MONOTONIC. It is not derived from the virtual bus trace, whose timestamps are a ' +
        'different clock.</div>') +
      '<div class="note" style="margin-top:10px">Provenance: guest driver counters and the guest ' +
        'summary record. ' + prov("guest") + ' The phase sidecar is paired to the trace by run ID ' +
        'when available (see Abort &amp; verification).</div>';
  }

  function policyModel(ctx) {
    var s = ctx.summary;
    if (!s) {
      return '<div class="empty">The deterministic scenario has not produced its summary record.<br>' +
        'Run the sim feed to populate model metrics.</div>';
    }
    var pct = Core.isNum(s.abort_success_ratio_permille)
      ? (s.abort_success_ratio_permille / 10) : null;
    var rows = [
      ["Frames acknowledged", Core.fmtInt(s.tx_acks), null, false, "obs"],
      ["Hardware loads", Core.fmtInt(s.hw_loads), null, false, "obs"],
      ["Arbitration starts", Core.fmtInt(s.arb_starts), null, false, "obs"],
      ["Arbitration losses", Core.fmtInt(s.arb_losses), null, false, "obs"],
      ["Aborts issued", Core.fmtInt(s.aborts_issued), null, false, "obs"],
      ["Aborts clean", Core.fmtInt(s.aborts_clean), null, false, "obs"],
      ["Aborts late", Core.fmtInt(s.aborts_late), null, false, "obs"],
      ["Abort success", pct === null ? "\u2014" : pct.toFixed(0) + " %", null, false, "cmp"],
      ["Latency range", Core.isNum(s.min_latency_ns)
        ? Core.fmtNs(s.min_latency_ns) + " \u2013 " + Core.fmtNs(s.max_latency_ns) : "\u2014", null, false, "obs"],
      ["Jitter", Core.fmtNs(s.jitter_ns), null, false, "obs"],
      ["Priority inversions", Core.fmtInt(s.priority_inversions), null, false, "obs"],
      ["Latency samples", Core.fmtInt(s.latency_samples), null, false, "obs"]
    ];
    return '<div class="banner info"><span><b>Model scenario, not a driver-policy experiment.</b> ' +
      'The portable C model runs one deterministic scenario (CASES A\u2013C) and reports these ' +
      'counters in its summary row. The FIFO / PRIO / PRIO_ABORT comparison comes from the ' +
      'QNX + QEMU feed.</span></div>' +
      panel("Scenario metrics", "from the trace summary row", kv(rows));
  }

  /* ---------------- abort + verification ---------------- */
  function abort(ctx) {
    var a = ctx.abort;
    var items = [
      kpi("Trace aborts issued", Core.fmtInt(a.issued), "abort_issued events"),
      kpi("Resolved clean", Core.fmtInt(a.clean), "frame not transmitted"),
      kpi("Resolved late", Core.fmtInt(a.late), "frame already won"),
      kpi("CMR.AT writes", Core.fmtInt(a.cmrAtWrites), "register-level requests")
    ];
    var frameRowsHtml = [];
    for (var i = 0; i < a.frames.length; i++) {
      var fr = a.frames[i];
      var outcome = fr.frame.outcome;
      var label = outcome === "abort_late" ? "late \u2014 frame transmitted"
        : outcome === "abort_pending" ? "unresolved in capture"
        : outcome.indexOf("abort_clean") === 0 ? "clean \u2014 frame withdrawn"
        : outcome;
      frameRowsHtml.push('<tr><td class="mono">' + esc(Core.idStr(fr.frame)) + '</td>' +
        '<td>' + esc(Core.nodeLabel(fr.frame, ctx.kind)) + '</td>' +
        '<td class="mono">' + (fr.atNs === null ? "\u2014" : Core.fmtNs(fr.atNs - ctx.trace.tMin)) + '</td>' +
        '<td>' + esc(label) + '</td></tr>');
    }
    var frameTable = a.frames.length
      ? '<table class="tbl"><thead><tr><th>frame</th><th>node</th><th>abort issued at</th><th>resolution</th>' +
        '</tr></thead><tbody>' + frameRowsHtml.join("") + '</tbody></table>'
      : '<div class="note">No abort_issued event in this trace. ' +
        (a.cmrAtWrites ? 'CMR.AT was written ' + a.cmrAtWrites + ' time(s), but the trace does not emit a matching abort event.'
                        : 'No abort was requested in this capture.') + '</div>';

    var guest = "";
    if (ctx.phases.available) {
      var grows = [];
      for (var j = 0; j < a.rows.length; j++) {
        var r = a.rows[j];
        grows.push('<tr><td><b>' + esc(r.name) + '</b></td>' +
          '<td class="num">' + (r.req === null ? "\u2014" : r.req) + '</td>' +
          '<td class="num">' + (r.ok === null ? "\u2014" : r.ok) + '</td>' +
          '<td class="num">' + (r.late === null ? "\u2014" : r.late) + '</td></tr>');
      }
      guest = panel("Guest driver counters", "reported by the driver at phase end",
        '<table class="tbl"><thead><tr><th>policy</th><th class="num">abort req</th>' +
        '<th class="num">successful</th><th class="num">late</th></tr></thead><tbody>' +
        grows.join("") + '</tbody></table>' +
        '<div class="note" style="margin-top:8px">' + prov("guest") +
        ' These counters are the driver\'s own report. The QEMU bus trace emits no abort event, ' +
        'so it cannot independently reclassify a request as clean or late.</div>', true);
    }

    return kpis(items) +
      '<div class="grid2">' +
        panel("Trace evidence", null, frameTable +
          '<div class="note" style="margin-top:8px">A clean abort withdraws a frame that has not ' +
          'won arbitration (Case A or C). A late abort is issued after the frame has won; the ' +
          'frame is transmitted and must not be duplicated (Case B).</div>') +
        guest +
      '</div>' +
      '<div class="panel" style="margin-top:14px"><div class="panel-h"><h2>Verification checks</h2>' +
        '<span class="hint">assertions evaluated against this capture only</span></div>' +
        checksTable(ctx.checks) + '</div>' +
      '<div class="note" style="margin-top:10px">Status meanings: <b>PASS</b> the observed data ' +
        'satisfies the stated check; <b>FAIL</b> it does not; <b>NOT MEASURED</b> the artifact ' +
        'does not contain the field; <b>NOT AVAILABLE</b> the artifact is missing; <b>N/A</b> the ' +
        'check does not apply to this run; <b>INFO</b> an observation with no pass threshold.</div>';
  }

  function checksTable(list) {
    var rows = list.map(function (c) {
      return '<tr><td class="wrap">' + esc(c.label) + '</td><td>' + badge(c.status) +
        '</td><td class="wrap">' + esc(c.detail) + '</td><td>' + prov(c.prov) + '</td></tr>';
    }).join("");
    return '<div class="scroll"><table class="tbl"><thead><tr><th>Check</th><th>Result</th>' +
      '<th>Evidence</th><th>Source</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  /* ---------------- history ---------------- */
  function history(ctx) {
    var st = ctx.state || {}, runs = st.runs || [];
    var rows = [];
    for (var i = 0; i < runs.length; i++) {
      var m = runs[i].manifest || {};
      var art = (m.artifacts || {}).trace || {};
      rows.push('<tr><td>' + esc(runs[i].kind) + '</td>' +
        '<td class="mono">' + esc(m.run_id || "\u2014") + '</td>' +
        '<td>' + badge(String(m.status || "unknown").toUpperCase()) + '</td>' +
        '<td class="mono">' + esc(Core.clock(m.started_at)) + '</td>' +
        '<td class="num">' + (Core.isNum(m.duration_s) ? m.duration_s + " s" : "\u2014") + '</td>' +
        '<td class="mono">' + (art.sha256 ? shortHash(art.sha256) : "\u2014") + '</td>' +
        '<td class="mono">' + esc(runs[i].manifest_path) + '</td></tr>');
    }
    var runsPanel = rows.length
      ? panel("Runs on disk", "newest first", '<div class="scroll"><table class="tbl"><thead><tr>' +
          '<th>feed</th><th>run id</th><th>status</th><th>started</th><th class="num">wall</th>' +
          '<th>trace sha-256</th><th>manifest</th></tr></thead><tbody>' + rows.join("") +
          '</tbody></table></div>', true)
      : '<div class="empty">No run manifests on disk yet.<br>' +
        'Run <code>python scripts/run_qemu_demo.py</code> or the sim feed.</div>';

    var det = st.determinism || { available: false };
    var detHtml;
    if (!det.available) {
      detHtml = '<div class="empty">Not available \u2014 ' + esc(det.reason || "no campaign artifacts") + '.</div>';
    } else {
      var frows = det.files.map(function (f) {
        return '<tr><td class="mono">' + esc(f.name) + '</td><td class="num">' + Core.fmtInt(f.events) +
          '</td><td class="num">' + Core.fmtBytes(f.bytes) + '</td><td class="mono">' +
          shortHash(f.sha256) + '</td></tr>';
      }).join("");
      detHtml = panel("Artifacts", null, '<table class="tbl"><thead><tr><th>file</th>' +
          '<th class="num">events</th><th class="num">bytes</th><th>sha-256</th></tr></thead><tbody>' +
          frows + '</tbody></table>', true) +
        '<div style="height:12px"></div>' +
        panel("Criteria", "reported, never assumed", checksTable([
          { label: "Exact trace bytes equal", status: det.exact_bytes_equal ? "PASS" : "FAIL",
            detail: det.exact_bytes_equal ? "SHA-256 identical across campaign runs"
              : "SHA-256 differs across runs (expected for independent cold boots)",
            prov: "cmp" },
          { label: "Event sequence equal", status: det.event_sequence_equal ? "PASS" : "FAIL",
            detail: "same (ev, node, id, dlc) order across runs", prov: "cmp" },
          { label: "DUT wire order equal", status: det.dut_tx_order_equal ? "PASS" : "FAIL",
            detail: det.dut_tx_order.length ? det.dut_tx_order.map(function (x) {
              return Core.idHex(x, false); }).join(" \u2192 ") : "no DUT tx_done rows",
            prov: "cmp" }
        ]) + '<div class="note" style="margin-top:8px">Max timestamp drift after aligning the first ' +
          'event: <b>' + (Core.isNum(det.max_drift_ns) ? Core.fmtNs(det.max_drift_ns) : "\u2014") +
          '</b>. Mode: ' + esc(det.mode_hint) + '.</div>');
    }
    return runsPanel + '<div class="panel" style="margin-top:14px"><div class="panel-h">' +
      '<h2>Determinism campaign</h2><span class="hint">build/qnx/determinism</span></div>' +
      '<div class="panel-b">' + detHtml + '</div></div>';
  }

  /* ---------------- analyser mounting ---------------- */
  function readouts(info) {
    var rdt = document.getElementById("rdt");
    var rf = document.getElementById("rf");
    var rwin = document.getElementById("rwin");
    var rbits = document.getElementById("rbits");
    if (!rdt || !rf) return;
    if (Core.isNum(info.cursorA) && Core.isNum(info.cursorB)) {
      var dt = Math.abs(info.cursorB - info.cursorA);
      rdt.textContent = Core.fmtNs(dt);
      rf.textContent = dt > 0 ? (1e9 / dt / 1000).toFixed(2) + " kHz" : "\u2014";
    } else {
      rdt.textContent = "\u2014";
      rf.textContent = "\u2014";
    }
    if (rwin) rwin.textContent = Core.fmtNs(info.span);
    var bt = Core.bitTime({ meta: { bit_time_ns: info.bitTimeNs } });
    if (rbits) rbits.textContent = bt > 0 ? Core.fmtInt(Math.round(info.span / bt)) : "\u2014";
  }

  function highlight(info) {
    var body = document.getElementById("frameBody");
    if (!body) return;
    var trs = body.querySelectorAll("tr[data-i]");
    for (var i = 0; i < trs.length; i++) {
      trs[i].classList.toggle("sel", Number(trs[i].getAttribute("data-i")) === info.selected);
    }
  }

  function bindCanvas(ctx) {
    var cv = document.getElementById("cv");
    if (!cv) return;
    cv.addEventListener("mousemove", function (e) {
      var rt = document.getElementById("rt");
      if (rt && currentCtx) rt.textContent = Core.fmtNs(Scope.timeAtX(e.offsetX) - (currentCtx.trace.tMin || 0));
    });
    var body = document.getElementById("frameBody");
    if (body && !body.dataset.bound) {
      body.dataset.bound = "1";
      body.addEventListener("click", function (e) {
        var tr = e.target.closest ? e.target.closest("tr[data-i]") : null;
        if (!tr) return;
        Scope.select(Number(tr.getAttribute("data-i")), true);
      });
    }
    var search = document.getElementById("frameSearch");
    if (search && !search.dataset.bound) {
      search.dataset.bound = "1";
      search.addEventListener("input", function () {
        var c = currentCtx;
        if (!c) return;
        var b = document.getElementById("frameBody");
        if (b) b.innerHTML = frameRows(c, search.value);
        var count = document.getElementById("frameCount");
        if (count) {
          var visible = b ? b.querySelectorAll("tr[data-i]").length : 0;
          count.textContent = visible + " of " + c.frames.length + " frames";
        }
      });
    }
  }

  function wireButtons() {
    var f = document.getElementById("btnFollow");
    if (f && !f.dataset.bound) {
      f.dataset.bound = "1";
      f.onclick = function () {
        Scope.setFollow(!Scope.isFollow());
        f.classList.toggle("on", Scope.isFollow());
      };
    }
    var buttons = document.querySelectorAll("[data-zoom]");
    for (var i = 0; i < buttons.length; i++) {
      if (buttons[i].dataset.bound) continue;
      buttons[i].dataset.bound = "1";
      buttons[i].onclick = function () {
        var mode = this.getAttribute("data-zoom");
        if (mode === "fit") { Scope.fit(); return; }
        if (mode === "frame") { Scope.zoomToFrame(Scope.frameCount() - 1); return; }
        Scope.zoomBy(mode === "in" ? 0.55 : 1.8);
      };
    }
    var a = document.getElementById("btnA"), b = document.getElementById("btnB"),
        c = document.getElementById("btnClear");
    if (a && !a.dataset.bound) {
      a.dataset.bound = "1";
      a.onclick = function () { Scope.cursorAtMouse("A"); };
      b.onclick = function () { Scope.cursorAtMouse("B"); };
      c.onclick = function () { Scope.clearCursors(); };
    }
  }

  function mountAnalyser(ctx, opts) {
    if (!document.getElementById("cv")) return false;
    currentCtx = ctx;
    var mode = (opts && opts.mode) || "live";
    var ok = Scope.init("cv");
    if (!ok) return false;
    Scope.setData({ frames: ctx.frames, rows: ctx.rows, meta: ctx.meta, source: ctx.kind,
                    tMin: ctx.trace.tMin, tMax: ctx.trace.tMax, newRun: true });
    if (mode === "report") Scope.fit();
    else Scope.setFollow(true);
    Scope.onChange(function (info) {
      if (!currentCtx) return;
      detail(currentCtx, info);
      readouts(info);
      highlight(info);
      var f = document.getElementById("btnFollow");
      if (f) f.classList.toggle("on", Scope.isFollow());
    });
    Scope.onSelect(function (info) {
      if (!currentCtx) return;
      detail(currentCtx, info);
      readouts(info);
      highlight(info);
    });
    wireButtons();
    bindCanvas(ctx);
    regMini(ctx);
    detail(ctx, { frame: null });
    return true;
  }

  function updateAnalyser(ctx, opts) {
    if (!document.getElementById("cv")) return;
    currentCtx = ctx;
    var sel = (Scope.selectedFrame() || {}).key || null;
    Scope.setData({ frames: ctx.frames, rows: ctx.rows, meta: ctx.meta, source: ctx.kind,
                    tMin: ctx.trace.tMin, tMax: ctx.trace.tMax });
    var body = document.getElementById("frameBody");
    if (body) body.innerHTML = frameRows(ctx, (document.getElementById("frameSearch") || {}).value || "");
    var c = document.getElementById("frameCount");
    if (c) c.textContent = Core.fmtInt(ctx.frames.length) + " frames";
    regMini(ctx);
    if (sel) {
      for (var i = 0; i < ctx.frames.length; i++) {
        if (ctx.frames[i].key === sel) { Scope.select(i, false); break; }
      }
    }
  }

  return {
    esc: esc, prov: prov, panel: panel, kv: kv, kpi: kpi, kpis: kpis,
    badge: badge, fmtBitrate: fmtBitrate, shortHash: shortHash, ageText: ageText,
    feedState: feedState, pill: pill,
    overview: overview, bus: bus, frameRows: frameRows, detail: detail,
    registers: registers, policyTable: policyTable, policyModel: policyModel,
    abort: abort, checksTable: checksTable, history: history,
    mountAnalyser: mountAnalyser, updateAnalyser: updateAnalyser,
    readouts: readouts, highlight: highlight
  };
})();
"""
