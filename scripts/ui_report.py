"""Report composition layer.

``Report.sections(ctx)`` turns the shared ``Core`` context into the numbered
engineering-publication sections requested by the brief. It reuses the very
same ``Render`` blocks as the workbench (tables, checks, analyser), so a
metric shown in the report is produced by the same code as the workbench for
the same artifact.
"""

from __future__ import annotations

REPORT_JS = r"""
"use strict";
var Report = (function () {
  function esc(s) { return Render.esc(s); }
  function pl(n, one, many) { return Number(n) === 1 ? one : many; }
  function sec(num, id, title, standfirst, body) {
    return { num: num, id: id, title: title, standfirst: standfirst, body: body };
  }
  function p(text) { return "<p>" + text + "</p>"; }
  function h3(text) { return "<h3>" + esc(text) + "</h3>"; }
  function code(text) { return "<code>" + esc(text) + "</code>"; }
  function kpis(items) { return Render.kpis(items); }
  function kpi(label, value, sub, empty) { return Render.kpi(label, value, sub, empty); }

  function artifactRows(ctx) {
    var st = ctx.state || {};
    var rows = [["trace", st.trace], ["phases", st.phases]];
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var name = rows[i][0], a = rows[i][1];
      out.push("<tr><td>" + esc(name) + "</td><td class=\"mono\">" +
        esc(a && a.path || "\u2014") + "</td><td>" +
        (a && a.exists ? "present" : "not present") + "</td><td class=\"num\">" +
        (a && a.exists ? Core.fmtBytes(a.bytes) : "\u2014") + "</td><td class=\"num\">" +
        (a && Core.isNum(a.lines) ? Core.fmtInt(a.lines) : "\u2014") + "</td><td class=\"mono wrap\">" +
        (a && a.sha256 ? a.sha256 : "\u2014") + "</td></tr>");
    }
    return "<table class=\"tbl\"><thead><tr><th>artifact</th><th>path</th><th>state</th>" +
      "<th class=\"num\">bytes</th><th class=\"num\">lines</th><th>sha-256</th></tr></thead><tbody>" +
      out.join("") + "</tbody></table>";
  }

  function execSummary(ctx) {
    var t = ctx.trace, c = t.counts, w = t.wire, st = ctx.state || {};
    var m = ctx.manifest, pr = ctx.phases, cs = ctx.checkSummary;
    var tracePath = (st.trace && st.trace.path) || "the trace artifact";
    var paras = [];
    paras.push(p("This report was generated from " + code(tracePath) + " (" +
      Core.fmtInt(ctx.rows.length) + " NDJSON " + pl(ctx.rows.length, "event", "events") + ", " +
      Core.fmtInt(c.frames) + " reconstructed " + pl(c.frames, "frame", "frames") + ")" +
      (st.phases && st.phases.exists ? " and the guest phase report " + code(st.phases.path) : "") +
      ". Every value below is read from those artifacts or computed from them by the same shared " +
      "data layer that drives the live workbench. No result is hand-entered."));

    var items = [
      kpi("Frames", Core.fmtInt(c.frames), Core.fmtInt(c.dut) + " DUT \u00b7 " + Core.fmtInt(c.background) + " background"),
      kpi("Completed TX", Core.fmtInt(c.completed), "wire facts on " + Core.fmtInt(w.withWire)),
      kpi("ACK coverage", w.withWire ? w.ackDominant + "/" + w.withWire : "Not measured",
          w.withWire ? "dominant slots" : "no completed frame", !w.withWire),
      kpi("Arbitration losses", Core.fmtInt(c.arbLosses), "observed contention"),
      kpi("Abort requests", Core.fmtInt(c.abortsIssued), Core.fmtInt(c.abortsClean) + " clean \u00b7 " + Core.fmtInt(c.abortsLate) + " late"),
      kpi("Verification", cs.pass + " pass",
          cs.fail + " fail \u00b7 " + (cs.notMeasured + cs.notAvailable) + " unmeasured" +
          (cs.na ? " \u00b7 " + cs.na + " N/A" : ""))
    ];
    var body = kpis(items);

    body += h3("Observed outcome");
    body += p(Core.fmtInt(c.frames) + " frames were reconstructed: " + Core.fmtInt(c.dut) +
      " from the device under test and " + Core.fmtInt(c.background) + " from background stations. " +
      Core.fmtInt(c.completed) + " completed transmission; " + Core.fmtInt(w.withWire) +
      " carry the model's measured CRC-15, ACK level and stuffed bit count. " +
      (w.withWire ? ("The ACK slot was dominant on " + w.ackDominant + " of " + w.withWire +
        " completed frames and recessive on " + w.ackRecessive + ". ") : "") +
      (c.arbLosses ? ("Arbitration was lost " + c.arbLosses + " " + pl(c.arbLosses, "time", "times") + ". ") : "") +
      "Abort requests observed in the trace: " + c.abortsIssued + " (" + c.abortsClean + " clean, " +
      c.abortsLate + " late). Bus errors: " + c.busErrors + ".");

    body += h3("Verification at a glance");
    body += p(cs.pass + " " + pl(cs.pass, "check", "checks") + " passed, " + cs.fail + " failed, " +
      cs.notMeasured + " not measured, " + cs.notAvailable + " not available" +
      (cs.na ? ", " + cs.na + " not applicable" : "") + ". " +
      (cs.fail ? "At least one check failed; read section 8 before quoting this run." :
        "The checks only assert properties of this capture; they are not a substitute for the C test suites."));

    if (pr.available) {
      var lat = [];
      for (var i = 0; i < pr.rows.length; i++) {
        var r = pr.rows[i];
        if (Core.isNum(r.urgentUs)) lat.push(r.name + " " + Core.fmtUs(r.urgentUs));
      }
      body += h3("Driver policy result");
      body += p(pr.comparable
        ? ("Guest-reported urgent-frame latency: " + lat.join(", ") + ". " +
           "PRIO_ABORT requested " + pr.rows[2].abortReq + " abort(s), " +
           pr.rows[2].abortOk + " successful and " + pr.rows[2].abortLate + " late. " +
           "These are guest-clock measurements; the virtual bus trace is a separate clock.")
        : ("The guest phase results are present but are not directly comparable: " + pr.reason + "."));
    }
    body += p("<span class=\"note\">Run identity: " +
      (m ? code(m.run_id) + " \u00b7 status " + esc(m.status) : "no run manifest was found") +
      ". Provenance tags below distinguish observed, derived, artifact and configured values.</span>");
    return sec("1", "executive-summary", "Executive summary",
      "What was measured, what passed, and what cannot be claimed from this capture.", body);
  }

  function problem(ctx) {
    return sec("2", "problem-statement", "Problem statement",
      "Priority inversion in a portable CAN transmit path, and how it is verified.",
      p("A CAN controller transmits frames in the order the driver loads them into the hardware. " +
        "When an urgent frame arrives behind a burst of low-priority frames, a first-in-first-out " +
        "driver leaves it blocked behind the burst. Re-ordering the software queue helps only until " +
        "a low-priority frame has already been loaded; at that point the controller, not the driver, " +
        "owns the bus attempt.") +
      p("The QNX driver under test therefore implements three behaviours: FIFO, a priority queue " +
        "(PRIO), and priority plus a hardware abort request through CMR.AT (PRIO_ABORT). The " +
        "abort path has an unavoidable race: the request can arrive while the frame is still " +
        "arbitrating (the abort succeeds), or after the frame has won arbitration (the frame must " +
        "be allowed to finish, and must not be sent a second time).") +
      p("This workbench and report exist to make that race visible from measured evidence: the " +
        "reconstructed frame lifecycle, the measured on-wire CRC/ACK facts, the controller register " +
        "writes, and the guest driver's own phase counters.") +
      p("<span class=\"note\">Scope: this is a virtual bus and a modelled controller. The objective is " +
        "deterministic, inspectable evidence for driver logic, not silicon characterisation.</span>"));
  }

  function environment(ctx) {
    var m = ctx.manifest, st = ctx.state || {}, cfg = (m && m.config) || {};
    var host = (m && m.host) || {};
    var rows = [
      ["Platform", host.platform || null],
      ["Machine", host.machine || null],
      ["Python", host.python || null],
      ["Controller", cfg.controller || "SJA1000 PeliCAN"],
      ["Bus", cfg.bus || "timed virtual CAN bus"],
      ["Guest", cfg.guest || null],
      ["Configured bit rate", Core.isNum(cfg.bitrate_bps) ? Render.fmtBitrate(cfg.bitrate_bps) : null],
      ["Background burst", Core.isNum(cfg.bg_burst) ? cfg.bg_burst : null],
      ["icount shift", cfg.icount_shift === undefined ? null : String(cfg.icount_shift)],
      ["Scenario", cfg.scenario || null]
    ];
    var kvRows = rows.map(function (r) {
      return ["<span class=\"k\">" + esc(r[0]) + "</span><span class=\"v mono\">" +
        (r[1] === null ? "\u2014" : esc(String(r[1]))) + "</span>"];
    });
    return sec("3", "environment", "Environment and artifacts",
      "The machine, configuration and exact files this report was built from.",
      p("Configuration values are inputs declared by the launcher. They are not measurements. " +
        "The artifact table records what was actually on disk when this document was generated, " +
        "including the SHA-256 that is compared against the manifest digest.") +
      "<div class=\"grid2\"><div class=\"panel\"><div class=\"panel-h\"><h2>Host and configuration</h2></div>" +
      "<div class=\"panel-b\"><div class=\"kv\">" + kvRows.join("") + "</div></div></div>" +
      "<div class=\"panel\"><div class=\"panel-h\"><h2>Run manifest</h2><span class=\"hint\">" +
      esc(st.manifest_path || "") + "</span></div><div class=\"panel-b\"><div class=\"kv\">" +
      "<span class=\"k\">Run ID</span><span class=\"v mono\">" + esc((m && m.run_id) || "\u2014") + "</span>" +
      "<span class=\"k\">Status</span><span class=\"v\">" + (m ? Render.badge(String(m.status).toUpperCase()) : "\u2014") + "</span>" +
      "<span class=\"k\">Started</span><span class=\"v mono\">" + esc(Core.clock(m && m.started_at)) + "</span>" +
      "<span class=\"k\">Finished</span><span class=\"v mono\">" + esc(Core.clock(m && m.finished_at)) + "</span>" +
      "<span class=\"k\">Wall time</span><span class=\"v mono\">" + (Core.isNum(m && m.duration_s) ? m.duration_s + " s" : "\u2014") + "</span>" +
      "<span class=\"k\">Manifest digest</span><span class=\"v mono wrap\">" +
      esc((m && m.artifacts && m.artifacts.trace && m.artifacts.trace.sha256) || "\u2014") + "</span>" +
      "</div></div></div></div>" +
      "<h3>Artifacts</h3>" + artifactRows(ctx) +
      p("<span class=\"note\">A missing artifact is shown as not present; its metrics become " +
        "Not available rather than zero.</span>"));
  }

  function methodology(ctx) {
    return sec("4", "methodology", "Methodology",
      "One ingestion path, one derivation layer, explicit provenance.",
      "<ol>" +
      "<li><b>Capture.</b> The portable C model writes a deterministic scenario trace, or the patched " +
      "QEMU SJA1000 device writes a line-buffered NDJSON bus trace while the QNX guest runs. Both use " +
      "the same event vocabulary for frame lifecycle, register writes and wire facts.</li>" +
      "<li><b>Ingest.</b> The shared data layer parses NDJSON tolerantly: complete lines become events, " +
      "a trailing partial line stays buffered for the next poll, and malformed lines are counted and " +
      "reported rather than silently dropped.</li>" +
      "<li><b>Reconstruct.</b> A frame begins at its first load/start event and closes at a completion, " +
      "abort resolution, bus error or loss. The wire start is the arbitration start (or win) event, not " +
      "the earlier queue mark, so queue waiting time is never presented as bus time.</li>" +
      "<li><b>Decode.</b> SOF..DATA are reconstructed from the frame record. CRC-15, the ACK slot level " +
      "and the exact stuffed bit count are taken from the model's measured wire facts. A frame that " +
      "never completed has no CRC/ACK/EOF and is drawn only up to its last driven bit.</li>" +
      "<li><b>Verify.</b> Checks assert data-consistency properties of this capture: parse integrity, " +
      "wire-fact coverage, decoded length versus traced length, ACK level, span versus " +
      "bits \u00d7 bit time, abort resolution, pairing and artifact digest.</li>" +
      "<li><b>Compare.</b> Driver policy results are read from the guest phase report, matched to the " +
      "trace by run ID when the sidecar records one. Guest-clock latency is never mixed with virtual " +
      "bus timestamps.</li>" +
      "<li><b>Reproduce.</b> A determinism campaign compares exact bytes, event sequence and DUT wire " +
      "order. Cold boots and record/replay are reported separately; a pass is never inferred.</li>" +
      "</ol>" +
      "<h3>Provenance classes</h3>" +
      "<table class=\"tbl\"><thead><tr><th>Tag</th><th>Meaning</th></tr></thead><tbody>" +
      "<tr><td>" + Render.prov("obs") + "</td><td>Read directly from an artifact row.</td></tr>" +
      "<tr><td>" + Render.prov("cmp") + "</td><td>Computed by the shared data layer from observed rows.</td></tr>" +
      "<tr><td>" + Render.prov("rec") + "</td><td>A file identity, digest or lifecycle fact recorded by the launcher.</td></tr>" +
      "<tr><td>" + Render.prov("cfg") + "</td><td>An input to the run, not a measurement.</td></tr>" +
      "<tr><td>" + Render.prov("guest") + "</td><td>Reported by the guest driver on its own clock.</td></tr>" +
      "</tbody></table>");
  }

  function bus(ctx) {
    var t = ctx.trace, w = t.wire;
    var rows = [
      ["Bit time", Core.fmtNs(t.meta.bit_time_ns), t.meta.bit_time_source, false, "obs"],
      ["Trace extent", Core.fmtNs(t.tMax - t.tMin), "first to last event", false, "obs"],
      ["Completed frames", Core.fmtInt(w.completed), null, false, "cmp"],
      ["With wire facts", Core.fmtInt(w.withWire), "crc15 + ack + wire_bits", false, "obs"],
      ["Decoded length match", w.withWire ? w.decodedMatch + " / " + w.withWire : "Not measured", null, false, "cmp"],
      ["ACK dominant", w.withWire ? w.ackDominant + " / " + w.withWire : "Not measured", null, false, "obs"],
      ["Max timing deviation", w.timingSamples ? Core.fmtNs(w.maxTimingDeviationNs) : "Not measured",
        w.timingSamples + " sample(s)", false, "cmp"],
      ["Arbitration losses", Core.fmtInt(t.counts.arbLosses), null, false, "obs"],
      ["Register writes", Core.fmtInt(t.counts.regWrites), null, false, "obs"]
    ];
    var kvRows = rows.map(function (r) {
      return ["<span class=\"k\">" + esc(r[0]) + "</span><span class=\"v\">" + esc(String(r[1])) +
        (r[2] ? " <span class=\"sub\">" + esc(r[2]) + "</span>" : "") + " " + Render.prov(r[4]) + "</span>"];
    });
    return sec("5", "bus-analysis", "Bus analysis",
      "What the reconstructed traffic shows on the modelled wire.",
      p(Core.fmtInt(t.counts.frames) + " frames span " + Core.fmtNs(t.tMax - t.tMin) +
        " of trace time at " + Core.fmtNs(t.meta.bit_time_ns) + " per bit. " +
        Core.fmtInt(t.counts.dut) + " frames belong to the device under test; the rest are " +
        "background contention. Of " + w.completed + " completed frames, " + w.withWire +
        " carry measured wire facts.") +
      "<div class=\"grid2\"><div class=\"panel\"><div class=\"panel-h\"><h2>Wire facts</h2></div>" +
      "<div class=\"panel-b\"><div class=\"kv\">" + kvRows.join("") + "</div></div></div>" +
      "<div class=\"panel\"><div class=\"panel-h\"><h2>Decode model</h2></div><div class=\"panel-b\">" +
      "<div class=\"note\"><b>SOF..DATA</b> reconstructed from the frame record (ID, DLC, payload).</div>" +
      "<div class=\"note\"><b>CRC-15</b> measured by the model (ISO 11898-1, polynomial 0x4599).</div>" +
      "<div class=\"note\"><b>ACK / EOF</b> measured on the modelled wire; a dominant ACK means a " +
      "modelled receiver was present.</div>" +
      "<div class=\"note\"><b>Stuffing</b> one opposite bit after five equal bits, from SOF through CRC.</div>" +
      "<div class=\"note\"><b>Tail</b> a frame that never completed is drawn only to its last driven bit.</div>" +
      "</div></div></div>" +
      "<h3>Interactive analyser</h3>" +
      p("The embedded instrument below is the same canvas engine as the live workbench, rendered " +
        "from this static snapshot. Pan, wheel zoom and double-click fit work offline; nothing is " +
        "fetched and streaming is unavailable by design. The full frame table is in Appendix A.") +
      "<div class=\"scope-wrap no-print\"><canvas id=\"cv\"></canvas>" +
      "<span class=\"hint\">drag to pan \u00b7 wheel to zoom \u00b7 double-click to fit</span></div>" +
      "<div class=\"note no-print\" style=\"margin-top:8px\">Snapshot view: no live polling. " +
      "The live workbench adds streaming, a frame dock and run-lifecycle pills.</div>");
  }

  function policies(ctx) {
    var pr = ctx.phases, body = "";
    if (!pr.available) {
      body = p("No guest driver phase report is available for this run, so the FIFO / PRIO / " +
        "PRIO_ABORT comparison is not reported. " + (ctx.kind === "sim"
          ? "This feed is the deterministic C scenario, which reports model metrics instead."
          : "Run the QNX + QEMU launcher to produce it.")) +
        Render.policyModel(ctx);
    } else {
      body = p(pr.comparable
        ? "The three paired policy phases are present and the guest bit rate matches the trace bit rate, " +
          "so the comparison is shown without a guard. (A separate ABORT_RACE probe, when present, " +
          "records the clean-abort case and is not part of this comparison.)"
        : "The phase data is displayed as recorded, but the comparison is not directly valid: " +
          esc(pr.reason) + ".") +
        Render.policyTable(ctx);
      var fifo = pr.rows[0], pa = pr.rows[2];
      if (pr.comparable && fifo && pa && Core.isNum(fifo.urgentUs) && Core.isNum(pa.urgentUs)) {
        var pct = Core.pctDelta(fifo.urgentUs, pa.urgentUs);
        body += h3("Interpretation");
        body += p("Urgent-frame latency moves from " + Core.fmtUs(fifo.urgentUs) + " under FIFO to " +
          Core.fmtUs(pa.urgentUs) + " under PRIO_ABORT (" + Core.fmtPct(pct) + "). " +
          "PRIO_ABORT reported " + pa.abortReq + " abort " + pl(pa.abortReq, "request", "requests") +
          ", " + pa.abortOk + " successful and " + pa.abortLate + " late. A late abort means the " +
          "frame had already won arbitration: the correct outcome is that it is transmitted once, " +
          "not that it is withdrawn.");
      }
    }
    return sec("6", "policy-comparison", "Driver policy comparison",
      "FIFO versus priority versus priority with hardware abort, from guest evidence.", body);
  }

  function abortSection(ctx) {
    return sec("7", "abort-validation", "Abort-race validation",
      "Requested, clean and late abort outcomes, with the evidence that supports each claim.",
      p("The abort race has three possible outcomes. <b>Case A</b>: the request arrives while the bus " +
        "is idle and the frame is withdrawn cleanly. <b>Case B</b>: the request arrives after the " +
        "frame has won arbitration; the abort is late and the frame must complete exactly once. " +
        "<b>Case C</b>: the request arrives during arbitration and the frame loses arbitration, so it " +
        "is withdrawn cleanly with the arbitration-lost capture recorded.") +
      p("Only outcomes present in the artifacts are claimed below. Guest counters and trace events " +
        "are kept separate because they are different evidence sources.") +
      Render.abort(ctx));
  }

  function verification(ctx) {
    var cs = ctx.checkSummary;
    return sec("8", "verification", "Verification",
      "Data-consistency checks evaluated against this capture.",
      p(cs.pass + " passed, " + cs.fail + " failed, " + cs.notMeasured + " not measured, " +
        cs.notAvailable + " not available, " + cs.na + " not applicable. " +
        "A PASS means the observed data satisfies the stated property. It does not mean the C unit " +
        "tests or the driver suite passed; those are separate runs and are not represented by this page.") +
      Render.checksTable(ctx.checks) +
      p("<span class=\"note\">Checks are recomputed from the artifact each time the page is opened; " +
        "there is no stored pass flag to drift out of date.</span>"));
  }

  function performance(ctx) {
    var t = ctx.trace, pr = ctx.phases, st = ctx.state || {};
    var span = Math.max(1, t.tMax - t.tMin);
    var meanWire = 0, nWire = 0;
    for (var i = 0; i < t.frames.length; i++) {
      if (!Core.hasWire(t.frames[i])) continue;
      meanWire += t.frames[i].t_end - t.frames[i].t_start;
      nWire++;
    }
    meanWire = nWire ? meanWire / nWire : null;
    var rows = [];
    if (pr.available) {
      for (var j = 0; j < pr.rows.length; j++) {
        var r = pr.rows[j];
        var fps = (Core.isNum(r.tx) && Core.isNum(r.elapsedUs) && r.elapsedUs > 0)
          ? (r.tx / (r.elapsedUs / 1e6)) : null;
        rows.push("<tr><td><b>" + esc(r.name) + "</b></td><td class=\"num\">" +
          (r.urgentUs === null ? "Not measured" : Core.fmtUs(r.urgentUs)) + "</td><td class=\"num\">" +
          (r.elapsedUs === null ? "\u2014" : Core.fmtUs(r.elapsedUs)) + "</td><td class=\"num\">" +
          (r.tx === null ? "\u2014" : r.tx) + "</td><td class=\"num\">" +
          (fps === null ? "\u2014" : fps.toFixed(2)) + "</td></tr>");
      }
    }
    var body = p("Recorded trace extent: " + Core.fmtNs(span) + " containing " +
      Core.fmtInt(t.counts.completed) + " completed transmissions. Mean on-wire frame duration is " +
      (meanWire === null ? "not measured" : Core.fmtNs(meanWire)) + " over " + nWire + " frames. " +
      "These are trace-derived figures at the configured bit rate, not a host CPU benchmark.") +
      (pr.available
        ? "<h3>Guest phase timing</h3><table class=\"tbl\"><thead><tr><th>policy</th>" +
          "<th class=\"num\">urgent latency</th><th class=\"num\">phase elapsed</th>" +
          "<th class=\"num\">tx frames</th><th class=\"num\">frames/s (derived)</th></tr></thead><tbody>" +
          rows.join("") + "</tbody></table>" +
          p("<span class=\"note\">Frames/s is derived from guest tx count over guest phase elapsed time. " +
            "It is a workload observation, not a bus-utilisation measurement.</span>")
        : p("No guest phase timing is available for this run."));
    return sec("9", "performance", "Performance",
      "Latency and duration figures that the artifacts actually contain.", body);
  }

  function reproducibility(ctx) {
    var det = (ctx.state && ctx.state.determinism) || { available: false };
    var m = ctx.manifest;
    var body = "";
    var simDet = m && m.determinism;
    if (simDet) {
      body += h3("Deterministic scenario repeat");
      body += p("The C scenario was executed twice and the trace bytes compared: " +
        (simDet.exact_bytes_equal ? "identical" : "different") + ". SHA-256 " +
        code(simDet.sha256_a || "") + " and " + code(simDet.sha256_b || "") + ".");
    }
    if (!det.available) {
      body += "<h3>QNX + QEMU campaign</h3><div class=\"empty\">Not available \u2014 " +
        esc(det.reason || "no campaign artifacts") + ".</div>";
    } else {
      body += "<h3>QNX + QEMU campaign</h3>" +
        p("Three criteria are always reported: exact trace bytes, event sequence and DUT wire " +
          "order. Independent cold boots are expected to differ in absolute virtual timestamps; " +
          "record/replay is the canonical byte-identical mode.");
      var frows = det.files.map(function (f) {
        return "<tr><td class=\"mono\">" + esc(f.name) + "</td><td class=\"num\">" +
          Core.fmtInt(f.events) + "</td><td class=\"num\">" + Core.fmtBytes(f.bytes) +
          "</td><td class=\"mono wrap\">" + esc(f.sha256) + "</td></tr>";
      }).join("");
      body += "<table class=\"tbl\"><thead><tr><th>file</th><th class=\"num\">events</th>" +
        "<th class=\"num\">bytes</th><th>sha-256</th></tr></thead><tbody>" + frows + "</tbody></table>";
      body += "<div style=\"height:12px\"></div>" + Render.checksTable([
        { label: "Exact trace bytes equal", status: det.exact_bytes_equal ? "PASS" : "FAIL",
          detail: det.exact_bytes_equal ? "SHA-256 identical across campaign runs"
            : "SHA-256 differs across runs", prov: "cmp" },
        { label: "Event sequence equal", status: det.event_sequence_equal ? "PASS" : "FAIL",
          detail: "same (ev, node, id, dlc) order across runs", prov: "cmp" },
        { label: "DUT wire order equal", status: det.dut_tx_order_equal ? "PASS" : "FAIL",
          detail: det.dut_tx_order.length ? det.dut_tx_order.map(function (x) {
            return Core.idHex(x, false); }).join(" \u2192 ") : "no DUT tx_done rows", prov: "cmp" }
      ]);
      body += p("Maximum timestamp drift after aligning the first event: " +
        (Core.isNum(det.max_drift_ns) ? "<b>" + Core.fmtNs(det.max_drift_ns) + "</b>" : "not measured") +
        ". Campaign mode: " + esc(det.mode_hint) + "." +
        (det.exact_bytes_equal ? "" : " The canonical G3 artifact is therefore the record/replay pair, not a cold boot."));
    }
    body += h3("Manifest digest");
    body += p("This run's manifest records the trace digest " + code(
      (m && m.artifacts && m.artifacts.trace && m.artifacts.trace.sha256) || "not available") +
      ". The environment section compares it with the bytes on disk at generation time; " +
      "a replaced trace is reported as a failed digest check.");
    return sec("10", "reproducibility", "Reproducibility",
      "What can be replayed exactly, and what only repeats in sequence.", body);
  }

  function limitations(ctx) {
    var t = ctx.trace, cfg = (ctx.manifest && ctx.manifest.config) || {}, det = (ctx.state && ctx.state.determinism) || {};
    var items = [
      "The bus, controller and peer station are models. Wire levels and ACK are modelled, not " +
      "measured on a physical transceiver.",
      "Guest timestamps (CLOCK_MONOTONIC) and virtual bus timestamps are different clocks. Urgent " +
      "latency is guest-reported and is not derived from trace time.",
      "The register view is a timeline of observed writes. Reads, reset values and bits changed by " +
      "the controller itself are not traced, so it is not a reconstructed register file.",
      "Background traffic is generated by the model's background station. It represents contention, " +
      "not independent ECUs with their own clocks and error states."
    ];
    if (t.counts.busErrors === 0) {
      items.push("No bus errors occurred in this capture, so error-counter and error-frame handling " +
        "were not exercised here.");
    } else {
      items.push(t.counts.busErrors + " bus error event(s) occurred; error recovery is only " +
        "represented to the extent those events were traced.");
    }
    if (det.available && !det.exact_bytes_equal) {
      items.push("Cold-boot traces are not byte-identical: the last campaign measured up to " +
        (Core.isNum(det.max_drift_ns) ? Core.fmtNs(det.max_drift_ns) : "an unrecorded amount") +
        " of timestamp drift. Only record/replay is claimed byte-identical.");
    }
    if (cfg.icount_shift === "auto") {
      items.push("QEMU icount shift is set to auto, which is host-speed dependent. Fixed-shift " +
        "campaigns are required for instruction-deterministic comparison.");
    }
    if (!ctx.phases.available) {
      items.push("No guest driver phase report is paired with this trace, so policy-level claims " +
        "are limited to what the bus trace shows.");
    } else if (!ctx.phases.runId) {
      items.push("The guest phase sidecar records no run ID, so same-run pairing with the trace " +
        "cannot be proven; regenerate it with the current launcher.");
    }
    items.push("The trace covers one scenario. It does not establish behaviour under sustained load, " +
      "bus-off recovery, or arbitrary error injection.");
    var html = "<ul>" + items.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>";
    return sec("11", "limitations", "Limitations",
      "Claims this evidence does not support.", html);
  }

  function appendix(ctx) {
    var t = ctx.trace;
    var inv = Object.create(null);
    for (var i = 0; i < ctx.rows.length; i++) {
      var ev = ctx.rows[i].ev || "(missing)";
      inv[ev] = (inv[ev] || 0) + 1;
    }
    var invRows = Object.keys(inv).sort().map(function (k) {
      return "<tr><td class=\"mono\">" + esc(k) + "</td><td class=\"num\">" + Core.fmtInt(inv[k]) + "</td></tr>";
    }).join("");
    var regCount = Object.create(null);
    for (i = 0; i < ctx.regs.length; i++) {
      var nm = Core.regName(ctx.regs[i].reg, ctx.kind) + " (" + Core.hex2(ctx.regs[i].reg) + ")";
      regCount[nm] = (regCount[nm] || 0) + 1;
    }
    var regRows = Object.keys(regCount).sort().map(function (k) {
      return "<tr><td>" + esc(k) + "</td><td class=\"num\">" + Core.fmtInt(regCount[k]) + "</td></tr>";
    }).join("");
    var frameTable = "<div class=\"scroll y-lg\"><table class=\"tbl\"><thead><tr>" +
      "<th class=\"num\">t (\u00b5s)</th><th>node</th><th>id</th><th class=\"num\">dlc</th>" +
      "<th>data</th><th>wire bits</th><th>outcome</th></tr></thead><tbody>" +
      Render.frameRows(ctx) + "</tbody></table></div>";
    var body =
      h3("A.1 Frames reconstructed") + frameTable +
      h3("A.2 Event inventory") +
      "<div class=\"grid2\"><table class=\"tbl\"><thead><tr><th>event</th><th class=\"num\">count</th>" +
      "</tr></thead><tbody>" + invRows + "</tbody></table>" +
      "<table class=\"tbl\"><thead><tr><th>register</th><th class=\"num\">writes</th></tr></thead><tbody>" +
      (regRows || "<tr><td colspan=\"2\">No register writes.</td></tr>") + "</tbody></table></div>" +
      h3("A.3 Commands") +
      "<div class=\"note\">Launcher command recorded in the manifest:</div><pre class=\"mono\" style=\"white-space:pre-wrap;font-size:11px;line-height:1.5;background:var(--surface2);border:1px solid var(--line);border-radius:6px;padding:9px\">" +
      esc((ctx.manifest && (ctx.manifest.command || []).join(" ")) || "not recorded") + "</pre>" +
      "<div class=\"note\">Regenerate this document: <code>python scripts/build_report.py --source " +
      esc(ctx.kind) + "</code>. Open the live workbench: <code>python scripts/can_scope.py --source " +
      esc(ctx.kind) + "</code>.</div>" +
      h3("A.4 Register offset mapping") +
      "<div class=\"note\">The portable C model uses the PeliCAN map (BTR0/BTR1/OCR at 0x05/0x06/0x07). " +
      "The QNX driver writes its documented layout (0x06/0x07/0x08). The table names offsets per feed " +
      "rather than forcing one map onto both.</div>";
    return sec("A", "appendix", "Appendix",
      "Complete frame table, event inventory and reproduction commands.", body);
  }

  function sections(ctx) {
    return [
      execSummary(ctx), problem(ctx), environment(ctx), methodology(ctx),
      bus(ctx), policies(ctx), abortSection(ctx), verification(ctx),
      performance(ctx), reproducibility(ctx), limitations(ctx), appendix(ctx)
    ];
  }

  function toc(list) {
    return "<ul>" + list.map(function (s) {
      return "<li><a href=\"#" + s.id + "\"><b>" + esc(s.num) + "</b>" +
        "&nbsp;&nbsp;" + esc(s.title) + "</a></li>";
    }).join("") + "</ul>";
  }

  function render(list) {
    return list.map(function (s) {
      return "<section class=\"rsection\" id=\"" + s.id + "\">" +
        "<h2><span class=\"num\">" + esc(s.num) + "</span>" + esc(s.title) + "</h2>" +
        (s.standfirst ? "<div class=\"standfirst\">" + s.standfirst + "</div>" : "") +
        s.body + "</section>";
    }).join("");
  }

  return { sections: sections, toc: toc, render: render, artifactRows: artifactRows };
})();
"""
