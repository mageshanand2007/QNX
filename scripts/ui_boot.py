"""Boot scripts for the two front ends.

``WORKBENCH_JS`` polls the local server: it fetches run state, appends new
trace bytes by offset (so a replaced or truncated trace is detected rather
than silently mixed), rebuilds the shared model and repaints. ``REPORT_JS``
has no network access at all: it embeds the artifacts and builds the same
model once.
"""

from __future__ import annotations

WORKBENCH_JS = r"""
"use strict";
(function () {
  var KIND = __KIND__;
  var PHASES_URL = __PHASES_URL__;
  var API = "/api/state?kind=" + encodeURIComponent(KIND);
  var TRACE_API = "/api/trace?kind=" + encodeURIComponent(KIND);
  var state = {
    text: "", offset: 0, manifest: null, st: null, phases: null, phasesSha: null,
    ctx: null, hold: false, busMounted: false, runId: null, lastKey: "",
    busy: false, net: null, buffered: 0
  };

  function $(id) { return document.getElementById(id); }
  function setText(id, t) { var e = $(id); if (e) e.textContent = t; }
  function setHTML(id, h) { var e = $(id); if (e) e.innerHTML = h; }

  function resetTrace() {
    state.text = ""; state.offset = 0; state.phases = null; state.phasesSha = null;
    state.ctx = null; state.busMounted = false; state.lastKey = ""; state.buffered = 0;
    setHTML("sec-bus", "");
  }

  function setNet(ok) {
    if (state.net === ok) return;
    state.net = ok;
    setHTML("pillNet", Render.pill(ok ? "Server connected" : "Server unreachable",
                                   ok ? "ok" : "bad"));
  }

  function getState() {
    return fetch(API + "&_=" + Date.now(), { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("state " + r.status);
      return r.json();
    });
  }

  function appendBytes(retried) {
    var url = TRACE_API + "&offset=" + state.offset;
    if (state.runId) url += "&run=" + encodeURIComponent(state.runId);
    return fetch(url + "&_=" + Date.now(), { cache: "no-store" }).then(function (r) {
      if (r.status === 409) {
        /* The trace was replaced or truncated under us: restart from zero. */
        resetTrace();
        return retried ? null : appendBytes(true);
      }
      if (!r.ok) return null;
      return r.text().then(function (text) {
        state.text += text;
        var next = parseInt(r.headers.get("X-Offset") || "0", 10);
        state.offset = isFinite(next) && next > 0 ? next : state.offset + text.length;
        return null;
      });
    });
  }

  function ensurePhases(st) {
    if (!PHASES_URL || !st.phases || !st.phases.exists || !st.phases.sha256) return Promise.resolve();
    if (st.phases.sha256 === state.phasesSha) return Promise.resolve();
    return fetch(PHASES_URL + "?_=" + Date.now(), { cache: "no-store" }).then(function (r) {
      if (!r.ok) return null;
      return r.json().then(function (j) {
        state.phases = j;
        state.phasesSha = st.phases.sha256;
      });
    }).catch(function () { return null; });
  }

  function banners(st, ctx) {
    var out = [];
    var m = ctx.manifest;
    if (st.stale) {
      out.push('<div class="banner bad"><span><b>Trace replaced.</b> The bytes on disk no longer ' +
        'match the digest recorded for this run. The view is showing what is on disk now; ' +
        'the manifest no longer describes it.</span></div>');
    }
    if (m && m.status === "failed") {
      out.push('<div class="banner bad"><span><b>Run failed.</b> ' + Render.esc(m.error || "no error recorded") +
        '</span></div>');
    }
    if (!m) {
      out.push('<div class="banner info"><span><b>No run manifest.</b> Showing the trace file directly. ' +
        'Lifecycle, pairing and digest checks cannot be evaluated.</span></div>');
    }
    if (ctx.errors.length) {
      out.push('<div class="banner warn"><span><b>Malformed trace lines.</b> ' + ctx.errors.length +
        ' line(s) were skipped; the parser reports them instead of hiding them.</span></div>');
    }
    if (ctx.phases.available && !ctx.phases.comparable) {
      out.push('<div class="banner warn"><span><b>Policy data not comparable.</b> ' +
        Render.esc(ctx.phases.reason) + '.</span></div>');
    }
    if (state.hold) {
      out.push('<div class="banner warn"><span><b>View paused.</b> The simulator and capture continue; ' +
        (state.buffered > 0 ? state.buffered + ' byte(s) are buffered and will be appended when you resume.'
          : 'no new bytes have arrived yet.') + '</span></div>');
    }
    return out.join("");
  }

  function renderChrome(st, ctx) {
    var f = Render.feedState(ctx, { hold: state.hold });
    setHTML("pillSim", Render.pill(f.simulator.label, f.simulator.cls));
    setHTML("pillTrace", Render.pill(f.trace.label, f.trace.cls));
    setHTML("pillView", Render.pill(f.view.label, f.view.cls));
    var m = ctx.manifest;
    setText("runSub", (m ? m.run_id : "no run manifest") +
      (st.trace && st.trace.path ? " \u00b7 " + st.trace.path : ""));
    setText("footRun", m ? m.run_id : "no run manifest");
    setText("footTrace", st.trace && st.trace.exists
      ? Core.fmtBytes(st.trace.bytes) + " \u00b7 " + Core.fmtInt(ctx.rows.length) + " events"
      : "waiting for trace");
    setText("footDigest", st.trace && st.trace.sha256 ? Render.shortHash(st.trace.sha256) : "\u2014");
    setText("footAge", st.trace && st.trace.exists ? Render.ageText(st.trace_age_s) : "\u2014");
    var btn = $("btnHold");
    if (btn) {
      btn.textContent = state.hold ? "Resume view" : "Pause view";
      btn.classList.toggle("on", state.hold);
    }
  }

  function renderBus(ctx) {
    if (!state.busMounted) {
      setHTML("sec-bus", Render.bus(ctx));
      Render.mountAnalyser(ctx, { mode: "live" });
      state.busMounted = true;
    } else {
      Render.updateAnalyser(ctx);
    }
  }

  function render(st) {
    if (!state.ctx) return;
    var ctx = state.ctx;
    renderChrome(st, ctx);
    setHTML("banners", banners(st, ctx));
    setHTML("sec-overview", Render.overview(ctx));
    var key = [ctx.rows.length, state.phasesSha || "", ctx.manifest ? ctx.manifest.status : "",
               ctx.frames.length, ctx.regs.length, (st.runs || []).length,
               (st.determinism && st.determinism.available) ? 1 : 0].join("|");
    if (key !== state.lastKey) {
      setHTML("sec-registers", Render.registers(ctx));
      setHTML("sec-policies", ctx.kind === "sim" ? Render.policyModel(ctx) : Render.policyTable(ctx));
      setHTML("sec-abort", Render.abort(ctx));
      setHTML("sec-history", Render.history(ctx));
      state.lastKey = key;
    }
    renderBus(ctx);
    setText("navFrames", Core.fmtInt(ctx.frames.length));
    setText("navChecks", ctx.checkSummary.pass + "/" + ctx.checks.length);
  }

  function tick() {
    if (state.busy) return;
    state.busy = true;
    var chain = Promise.resolve();
    chain.then(getState).then(function (st) {
      if (!st) return;
      setNet(true);
      state.st = st;
      var rid = st.manifest ? st.manifest.run_id : null;
      if (rid !== state.runId) { state.runId = rid; resetTrace(); }
      var size = st.trace && st.trace.exists ? st.trace.bytes : 0;
      if (size < state.offset) resetTrace();
      state.buffered = Math.max(0, size - state.offset);
      if (!state.hold && size > state.offset) return appendBytes().then(function () { return st; });
      return st;
    }).then(function (st) {
      if (!st) return null;
      return ensurePhases(st).then(function () { return st; });
    }).then(function (st) {
      if (!st) return;
      state.ctx = Core.assemble(state.text, state.phases, st.manifest, st);
      render(st);
    }).catch(function () {
      setNet(false);
    }).then(function () {
      state.busy = false;
      window.setTimeout(tick, 450);
    });
  }

  function nav() {
    var buttons = document.querySelectorAll(".nav button[data-sec]");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].addEventListener("click", function () {
        for (var j = 0; j < buttons.length; j++) buttons[j].classList.remove("on");
        this.classList.add("on");
        var secs = document.querySelectorAll(".sec");
        for (var k = 0; k < secs.length; k++) secs[k].classList.remove("on");
        var target = document.getElementById("sec-" + this.getAttribute("data-sec"));
        if (target) target.classList.add("on");
        if (this.getAttribute("data-sec") === "bus") {
          window.setTimeout(function () { Scope.resize(); }, 0);
        }
      });
    }
  }

  nav();
  var hold = $("btnHold");
  if (hold) hold.onclick = function () {
    state.hold = !state.hold;
    renderChrome(state.st || {}, state.ctx || { manifest: null });
  };
  var reload = $("btnReload");
  if (reload) reload.onclick = function () { resetTrace(); tick(); };
  tick();
})();
"""


REPORT_JS = r"""
"use strict";
(function () {
  var ART = __ARTIFACTS__;
  var ctx = Core.assemble(ART.trace, ART.phases, ART.manifest, ART.state);
  var secs = Report.sections(ctx);
  var toc = document.getElementById("toc");
  var body = document.getElementById("sections");
  if (toc) toc.innerHTML = Report.toc(secs);
  if (body) body.innerHTML = Report.render(secs);

  var f = Render.feedState(ctx, { mode: "report" });
  var meta = document.getElementById("coverMeta");
  if (meta) {
    meta.innerHTML = Render.pill(f.simulator.label, f.simulator.cls) +
      Render.pill(f.trace.label, f.trace.cls) +
      Render.pill(f.view.label, f.view.cls) +
      Render.pill(Render.fmtBitrate(ctx.meta.bitrate_bps) + " \u00b7 " +
        Core.fmtNs(ctx.meta.bit_time_ns) + "/bit", "");
  }
  var line = document.getElementById("docMeta");
  if (line) {
    line.textContent = "Generated from " +
      ((ctx.state.trace && ctx.state.trace.path) || "the trace artifact") +
      " \u00b7 run " + ((ctx.manifest && ctx.manifest.run_id) || "no manifest") +
      " \u00b7 " + Core.fmtInt(ctx.rows.length) + " events \u00b7 " +
      Core.fmtInt(ctx.frames.length) + " frames \u00b7 static snapshot";
  }
  var title = document.getElementById("docTitle");
  if (title) title.textContent = (ctx.kind === "sim" ? "Deterministic SJA1000 model" : "QNX 8.0 + QEMU SJA1000") +
    " \u2014 CAN transmit evidence";

  Render.mountAnalyser(ctx, { mode: "report" });
  window.__CAN_REPORT__ = { ctx: ctx, sections: secs };

  /* Deep links work even though the body is rendered after load. */
  function gotoHash() {
    var id = (location.hash || "").replace(/^#/, "");
    if (!id) return;
    var el = document.getElementById(id);
    if (el) el.scrollIntoView();
  }
  gotoHash();
  window.addEventListener("hashchange", gotoHash);
})();
"""
