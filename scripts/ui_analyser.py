"""Canvas logic analyser (shared instrument).

Renders the SJA1000 wire view from ``Core`` output: CAN_H, CAN_L and the
differential voltage, a per-bit protocol decode band, bus owner, transmit
state and the controller IRQ lane, on one time axis with zoom, pan, fit,
follow and A/B cursors.

The decoding semantics are unchanged from the previous instrument: SOF..DATA
are reconstructed from the frame record, CRC-15 / ACK / EOF come from the
model's measured wire facts, and a frame that never completed is drawn only
up to its last driven bit with an explicit untraced tail.
"""

from __future__ import annotations

ANALYSER_JS = r"""
"use strict";
var Scope = (function () {
  var S = {
    cv: null, ctx: null, W: 0, H: 0, dpr: 1, left: 112, right: 14, top: 8,
    frames: [], rows: [], meta: { bit_time_ns: 0, bitrate_bps: 0 },
    tMin: 0, tMax: 1, view: { t0: 0, t1: 1 },
    selected: -1, cursorA: null, cursorB: null,
    follow: true, fitAll: false, followSpan: 60e6, tOrigin: 0,
    source: "sim", lanes: [], dragging: false, dragX: 0, dragT0: 0,
    lastMouseX: 112, hover: null
  };
  var onChange = null, onSelect = null;
  var COL = {
    bg: "#FFFFFF", grid: "#EFEEEC", axis: "#78716C", label: "#57534E",
    h: "#0369A1", l: "#B45309", d: "#6D28D9", irq: "#7C3AED",
    selected: "rgba(2,132,199,.06)", selLine: "rgba(2,132,199,.55)",
    muted: "#A8A29E"
  };
  var FIELD_COLORS = {
    SOF: "#0369A1", ID: "#15803D", SRR: "#6D28D9", IDE: "#6D28D9",
    EXT: "#15803D", RTR: "#B45309", r0: "#78716C", r1: "#78716C",
    DLC: "#0F766E", DATA: "#1D4ED8", STUFF: "#BE185D", TAIL: "#78716C",
    CRC: "#A16207", "CRC-D": "#78716C", ACK: "#B91C1C",
    "ACK-D": "#78716C", EOF: "#6D28D9"
  };
  var STATE_COLORS = {
    "in flight": "#64748B", "tx_done": "#15803D", "tx_ack": "#15803D",
    "arb_lost": "#64748B", "abort_clean": "#B45309", "abort_clean_queued": "#B45309",
    "abort_clean_arb": "#B45309", "abort_late": "#B91C1C", "bus_error": "#B91C1C",
    "queued": "#78716C", "abort_pending": "#B45309", "tx_error": "#B91C1C",
    "never sent": "#78716C"
  };
  var LANE_DEF = [
    { key: "h", label: "CAN_H", unit: "V", w: 1.10, vmax: 5 },
    { key: "l", label: "CAN_L", unit: "V", w: 1.10, vmax: 5 },
    { key: "d", label: "CAN_H \u2212 CAN_L", unit: "V", w: 1.10, vmax: 3 },
    { key: "decode", label: "DECODE", w: 0.66 },
    { key: "node", label: "BUS OWNER", w: 0.34 },
    { key: "state", label: "TX STATE", w: 0.34 },
    { key: "irq", label: "IRQ", w: 0.34 }
  ];

  function lane(key) {
    for (var i = 0; i < S.lanes.length; i++) if (S.lanes[i].key === key) return S.lanes[i];
    return null;
  }
  function span() { return Math.max(S.view.t1 - S.view.t0, 1); }
  function t2x(t) { return S.left + (t - S.view.t0) / span() * (S.W - S.left - S.right); }
  function x2t(x) { return S.view.t0 + (x - S.left) / Math.max(1, S.W - S.left - S.right) * span(); }
  function rel(ns) { return ns - S.tOrigin; }
  function isDut(f) { return f.node === "dut" || f.node === "0"; }
  function niceStep(s) {
    var target = s / 7, pow = Math.pow(10, Math.floor(Math.log10(Math.max(target, 1))));
    var mults = [1, 2, 2.5, 5, 10];
    for (var i = 0; i < mults.length; i++) if (mults[i] * pow >= target) return mults[i] * pow;
    return 10 * pow;
  }
  function hexA(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }
  function cellTime(f) {
    var bt = Core.bitTime({ meta: S.meta });
    if (bt > 0) return bt;
    return (f.t_end - f.t_start) / Math.max(Core.bitStream(f).length, 1);
  }
  function decodedEnd(f) {
    return Math.min(f.t_end, f.t_start + Core.bitStream(f).length * cellTime(f));
  }

  function layout() {
    var defs = LANE_DEF.filter(function (d) {
      return d.key !== "irq" || S.rows.some(function (r) { return r.ev === "irq_assert"; });
    });
    var gap = S.H < 420 ? 8 : 12;
    /* 18 px start offset for the time ruler + 26 px foot for the hint line:
       without both, the last lane is pushed under the hint text. */
    var avail = Math.max(60, S.H - S.top - 44 - gap * (defs.length - 1));
    var total = 0;
    for (var i = 0; i < defs.length; i++) total += defs[i].w;
    var y = S.top + 18;
    S.lanes = defs.map(function (d) {
      var h = Math.max(12, avail * d.w / total);
      var l = { key: d.key, label: d.label, unit: d.unit, vmax: d.vmax,
                top: y, h: h };
      y += h + gap;
      return l;
    });
  }

  function resize() {
    if (!S.cv) return;
    var w = S.cv.clientWidth, h = S.cv.clientHeight;
    var dpr = window.devicePixelRatio || 1;
    if (w === S.W && h === S.H && dpr === S.dpr) return;
    S.W = w; S.H = h; S.dpr = dpr;
    S.cv.width = Math.max(1, Math.round(w * dpr));
    S.cv.height = Math.max(1, Math.round(h * dpr));
    S.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (w > 20 && h > 20) paint();
  }

  function paint() {
    if (!S.ctx || S.W < 40 || S.H < 40) return;
    var ctx = S.ctx, w = S.W, h = S.H;
    layout();
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = COL.bg;
    ctx.fillRect(0, 0, w, h);

    var step = niceStep(span());
    ctx.strokeStyle = COL.grid; ctx.lineWidth = 1;
    ctx.font = "10.5px " + getComputedStyle(document.body).getPropertyValue("--mono");
    ctx.fillStyle = COL.axis;
    for (var t = Math.ceil(S.view.t0 / step) * step; t <= S.view.t1; t += step) {
      var x = t2x(t);
      if (x < S.left - 1 || x > w - S.right) continue;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      ctx.textAlign = "left";
      ctx.fillText(Core.fmtNs(rel(t)), x + 3, 11);
    }

    for (var li = 0; li < S.lanes.length; li++) {
      var l = S.lanes[li];
      ctx.textAlign = "right";
      ctx.fillStyle = COL.label;
      ctx.fillText(l.label, S.left - 8, l.top + Math.min(10, l.h - 2));
      if (l.unit) ctx.fillText(l.unit, S.left - 8, l.top + Math.min(23, l.h - 2));
      ctx.strokeStyle = COL.grid;
      ctx.beginPath();
      ctx.moveTo(S.left, l.top + l.h + 4);
      ctx.lineTo(w - S.right, l.top + l.h + 4);
      ctx.stroke();
    }
    ctx.textAlign = "left";

    var sel = S.frames[S.selected];
    if (sel) {
      var xs = t2x(sel.t_start), xe = t2x(sel.t_end);
      ctx.fillStyle = COL.selected;
      ctx.fillRect(xs, 0, Math.max(1, xe - xs), h);
      ctx.strokeStyle = COL.selLine;
      ctx.setLineDash([2, 3]);
      ctx.beginPath(); ctx.moveTo(xs, 0); ctx.lineTo(xs, h); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(xe, 0); ctx.lineTo(xe, h); ctx.stroke();
      ctx.setLineDash([]);
    }

    for (var gi = 0; gi < 3; gi++) {
      var gl = lane(["h", "l", "d"][gi]);
      if (!gl) continue;
      ctx.setLineDash([3, 4]); ctx.strokeStyle = "#F3F2F0";
      for (var f2 = 0; f2 < 3; f2++) {
        var frac = [0, 0.5, 1][f2];
        var yy = gl.top + gl.h - frac * (gl.h - 6) - 1;
        ctx.beginPath(); ctx.moveTo(S.left, yy); ctx.lineTo(w - S.right, yy); ctx.stroke();
      }
      ctx.setLineDash([]);
    }

    drawWire("h", function (v) { return v ? 2.5 : 3.5; }, 5, COL.h);
    drawWire("l", function (v) { return v ? 2.5 : 1.5; }, 5, COL.l);
    drawWire("d", function (v) { return v ? 0 : 2.0; }, 3, COL.d);
    drawDecode();
    drawOwners();
    drawState();
    drawIrq();
    drawCursors();

    if (onChange) onChange(info());
  }

  function yOf(l, v) { return l.top + l.h - 1 - (v / l.vmax) * (l.h - 6); }

  function drawWire(key, voltFn, vmax, color) {
    var l = lane(key);
    if (!l) return;
    l.vmax = vmax;
    var ctx = S.ctx;
    var started = false, prevY = yOf(l, voltFn(1));
    ctx.strokeStyle = color; ctx.lineWidth = 1.35;
    ctx.beginPath();
    for (var i = 0; i < S.frames.length; i++) {
      var f = S.frames[i];
      if (f.t_end < S.view.t0 || f.t_start > S.view.t1) continue;
      var dt = cellTime(f);
      if (!(dt > 0)) continue;
      var bits = Core.bitStream(f);
      var driven = Core.drivenBits(f, { meta: S.meta });
      var y = yOf(l, voltFn(1));
      if (!started) { ctx.moveTo(t2x(f.t_start), y); started = true; }
      var t = f.t_start;
      for (var b = 0; b < driven; b++) {
        y = yOf(l, voltFn(bits[b].v));
        if (Math.abs(y - prevY) > 0.2) {
          ctx.lineTo(t2x(t), prevY);
          ctx.lineTo(t2x(t), y);
          prevY = y;
        }
        var tNext = Math.min(t + dt, f.t_end);
        ctx.lineTo(t2x(tNext), y);
        t = tNext;
        if (t2x(t) > S.W + 2 || t >= f.t_end) break;
      }
    }
    if (started) ctx.stroke();

    ctx.save();
    ctx.strokeStyle = "#C7C2BC"; ctx.lineWidth = 1; ctx.setLineDash([2, 3]);
    ctx.beginPath();
    var midY = l.top + l.h / 2;
    for (var j = 0; j < S.frames.length; j++) {
      var fj = S.frames[j];
      if (Core.hasWire(fj)) continue;
      var end = decodedEnd(fj);
      if (end >= fj.t_end - 1) continue;
      if (fj.t_end < S.view.t0 || fj.t_start > S.view.t1) continue;
      ctx.moveTo(t2x(end), midY);
      ctx.lineTo(t2x(fj.t_end), midY);
    }
    ctx.stroke();
    ctx.restore();
  }

  function drawDecode() {
    var l = lane("decode");
    if (!l) return;
    var ctx = S.ctx, y = l.top, hh = l.h;

    for (var fi = 0; fi < S.frames.length; fi++) {
      var f = S.frames[fi];
      if (f.t_end < S.view.t0 || f.t_start > S.view.t1) continue;
      var dt = cellTime(f);
      if (!(dt > 0)) continue;
      var bits = Core.bitStream(f);
      var driven = Core.drivenBits(f, { meta: S.meta });
      var i = 0, idLabeled = false;
      while (i < driven) {
        var field = bits[i].field, j = i;
        while (j < driven && bits[j].field === field) j++;
        var x0 = t2x(f.t_start + i * dt);
        var x1 = t2x(f.t_start + j * dt);
        if (x1 < S.left || x0 > S.W - S.right) { i = j; continue; }
        var col = FIELD_COLORS[field] || "#78716C";
        ctx.fillStyle = hexA(col, 0.10);
        ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
        ctx.strokeStyle = hexA(col, 0.45);
        ctx.strokeRect(x0 + .5, y + .5, Math.max(1, x1 - x0) - 1, hh - 1);

        var text = field;
        if (field === "ID" || field === "EXT") {
          text = !idLabeled ? ((x1 - x0 > 58) ? "ID " + Core.idStr(f) : "ID") : "";
          if (text) idLabeled = true;
        } else if (field === "DLC") text = (x1 - x0 > 34) ? "DLC " + (f.dlc || 0) : "DLC";
        else if (field === "STUFF") text = (x1 - x0 > 30) ? "STUFF" : "";
        else if (field === "CRC") text = (x1 - x0 > 70) ? "CRC 0x" + Core.hex4(f.crc15) : "CRC";
        else if (field === "ACK") text = (x1 - x0 > 24) ? (f.ack ? "ACK 0" : "ACK 1") : "";
        else if (field === "EOF") text = (x1 - x0 > 24) ? "EOF 7" : "";
        if (text && x1 - x0 > 22 && x0 >= S.left) {
          ctx.save();
          ctx.beginPath(); ctx.rect(x0, y, x1 - x0, hh); ctx.clip();
          ctx.fillStyle = col;
          ctx.font = "10px ui-monospace,Consolas,monospace";
          ctx.fillText(text, x0 + 3, y + hh - Math.max(3, Math.min(8, hh / 4)));
          ctx.restore();
        }
        i = j;
      }

      if (!Core.hasWire(f)) {
        var xe = t2x(decodedEnd(f)), xt = t2x(f.t_end);
        if (xt - xe > 2) {
          ctx.fillStyle = "rgba(120,113,108,0.10)";
          ctx.fillRect(xe, y, xt - xe, hh);
          ctx.setLineDash([3, 3]);
          ctx.strokeStyle = "rgba(120,113,108,0.45)";
          ctx.strokeRect(xe + .5, y + .5, Math.max(1, xt - xe) - 1, hh - 1);
          ctx.setLineDash([]);
          if (xt - xe > 110 && xe >= S.left) {
            ctx.save();
            ctx.beginPath(); ctx.rect(xe, y, xt - xe, hh); ctx.clip();
            ctx.fillStyle = "#78716C";
            ctx.font = "10px ui-monospace,Consolas,monospace";
            ctx.fillText("no completed frame (CRC/ACK/EOF absent)", xe + 3, y + hh - 9);
            ctx.restore();
          }
        }
      }
      if (dt * (S.W - S.left - S.right) / span() > 9) {
        ctx.strokeStyle = "#F3F2F0";
        for (var k = 0; k < driven; k++) {
          var xk = t2x(f.t_start + k * dt);
          ctx.beginPath(); ctx.moveTo(xk, y); ctx.lineTo(xk, y + hh); ctx.stroke();
        }
      }
    }
  }

  function drawOwners() {
    var l = lane("node");
    if (!l) return;
    var ctx = S.ctx, y = l.top, hh = l.h;
    for (var i = 0; i < S.frames.length; i++) {
      var f = S.frames[i];
      if (f.t_end < S.view.t0 || f.t_start > S.view.t1) continue;
      var x0 = t2x(f.t_start), x1 = t2x(f.t_end);
      ctx.fillStyle = isDut(f) ? "rgba(3,105,161,.16)" : "rgba(120,113,108,.16)";
      ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
      if (x1 - x0 > 42) {
        ctx.fillStyle = isDut(f) ? "#0C4A6E" : "#44403C";
        ctx.font = "600 10px ui-monospace,Consolas,monospace";
        ctx.fillText(isDut(f) ? "DUT" : "BG", x0 + 4, y + hh - 5);
      }
    }
  }

  function drawState() {
    var l = lane("state");
    if (!l) return;
    var ctx = S.ctx, y = l.top, hh = l.h;
    for (var i = 0; i < S.frames.length; i++) {
      var f = S.frames[i];
      if (!isDut(f)) continue;
      if (f.t_end < S.view.t0 || f.t_start > S.view.t1) continue;
      var x0 = t2x(f.t_start), x1 = t2x(f.t_end);
      var col = STATE_COLORS[f.outcome] || "#64748B";
      ctx.fillStyle = hexA(col, 0.15);
      ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
      if (x1 - x0 > 60) {
        ctx.fillStyle = col;
        ctx.font = "600 10px ui-monospace,Consolas,monospace";
        ctx.fillText(f.outcome.replace("abort_", "abort "), x0 + 4, y + hh - 5);
      }
    }
  }

  function drawIrq() {
    var l = lane("irq");
    if (!l) return;
    var ctx = S.ctx, y = l.top, hh = l.h;
    var bt = Core.bitTime({ meta: S.meta }) || 2000;
    var pulses = S.rows.filter(function (r) { return r.ev === "irq_assert"; });
    ctx.strokeStyle = COL.irq; ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.moveTo(S.left, y + hh);
    for (var i = 0; i < pulses.length; i++) {
      var x0 = t2x(pulses[i].t_ns), x1 = t2x(pulses[i].t_ns + bt * 3);
      if (x1 < S.left || x0 > S.W - S.right) continue;
      ctx.lineTo(x0, y + hh);
      ctx.lineTo(x0, y + 2);
      ctx.lineTo(Math.max(x0 + 2, x1), y + 2);
      ctx.lineTo(Math.max(x0 + 2, x1), y + hh);
    }
    ctx.lineTo(S.W - S.right, y + hh);
    ctx.stroke();
  }

  function drawCursors() {
    var ctx = S.ctx;
    var marks = [[S.cursorA, "A", "#B45309"], [S.cursorB, "B", "#15803D"]];
    for (var i = 0; i < marks.length; i++) {
      var t = marks[i][0];
      if (t === null || t === undefined) continue;
      var x = t2x(t);
      if (x < S.left || x > S.W - S.right) continue;
      ctx.strokeStyle = marks[i][2]; ctx.setLineDash([4, 3]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, S.H); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = marks[i][2]; ctx.fillRect(x - 7, 0, 14, 13);
      ctx.fillStyle = "#FFFFFF"; ctx.font = "10px ui-monospace,Consolas,monospace";
      ctx.fillText(marks[i][1], x - 3, 10);
    }
  }

  function info() {
    return { selected: S.selected, frame: S.frames[S.selected] || null,
             view: { t0: S.view.t0, t1: S.view.t1 },
             cursorA: S.cursorA, cursorB: S.cursorB, follow: S.follow,
             fitAll: S.fitAll, tMin: S.tMin, tMax: S.tMax,
             bitTimeNs: S.meta.bit_time_ns || 0,
             span: span(), selectedIndex: S.selected };
  }

  function clampView() {
    var lo = S.tMin, hi = Math.max(S.tMax, S.tMin + 1);
    S.view.t0 = Math.max(lo, Math.min(S.view.t0, hi - 1));
    S.view.t1 = Math.min(hi, Math.max(S.view.t1, S.view.t0 + 1));
  }

  function setData(d) {
    var newRun = !!d.newRun;
    var prevKey = S.selected >= 0 && S.frames[S.selected] ? S.frames[S.selected].key : null;
    if (newRun) {
      prevKey = null;
      S.view = { t0: 0, t1: 1 };
      S.cursorA = S.cursorB = null;
      S.fitAll = false;
      S.follow = true;
    }
    S.frames = d.frames || [];
    S.rows = d.rows || [];
    S.meta = d.meta || { bit_time_ns: 0, bitrate_bps: 0 };
    S.source = d.source || "sim";
    S.tMin = d.tMin || 0;
    S.tMax = Math.max(d.tMax || 0, S.tMin + 1);
    if (!S.tOrigin || newRun) S.tOrigin = S.tMin;
    if (prevKey) {
      var idx = -1;
      for (var i = 0; i < S.frames.length; i++) {
        if (S.frames[i].key === prevKey) { idx = i; break; }
      }
      S.selected = idx;
    } else {
      S.selected = -1;
    }
    if (S.fitAll) {
      S.view.t0 = S.tMin; S.view.t1 = S.tMax;
    } else if (S.follow) {
      var sp = Math.min(S.followSpan, Math.max(S.tMax - S.tMin, 1));
      S.view.t1 = S.tMax;
      S.view.t0 = Math.max(S.tMin, S.tMax - sp);
    } else {
      clampView();
    }
    paint();
  }

  function select(i, zoom) {
    if (i < 0 || i >= S.frames.length) return;
    S.selected = i;
    if (zoom) zoomToFrame(i);
    else { paint(); if (onSelect) onSelect(info()); }
  }

  function zoomToFrame(i) {
    var f = S.frames[i];
    if (!f) return;
    S.follow = false; S.fitAll = false;
    var pad = Math.max((f.t_end - f.t_start) * 0.15, 1);
    S.view.t0 = f.t_start - pad; S.view.t1 = f.t_end + pad;
    S.selected = i;
    clampView();
    paint();
    if (onSelect) onSelect(info());
  }

  function zoomToTime(t, s) {
    S.follow = false; S.fitAll = false;
    var half = Math.max((s || 1e5) / 2, 1);
    S.view.t0 = t - half; S.view.t1 = t + half;
    clampView();
    paint();
    if (onSelect) onSelect(info());
  }

  function fit() {
    S.fitAll = true; S.follow = false;
    S.view.t0 = S.tMin; S.view.t1 = S.tMax;
    paint();
  }

  function setFollow(v) {
    S.follow = !!v;
    if (S.follow) {
      S.fitAll = false;
      var sp = Math.min(S.followSpan, Math.max(S.tMax - S.tMin, 1));
      S.view.t1 = S.tMax;
      S.view.t0 = Math.max(S.tMin, S.tMax - sp);
    }
    paint();
  }

  function zoomBy(k) {
    S.fitAll = false;
    if (S.follow) {
      S.followSpan = Math.max(40, Math.min(2e9, S.followSpan * k));
      if (S.follow) {
        S.view.t1 = S.tMax;
        S.view.t0 = Math.max(S.tMin, S.tMax - S.followSpan);
      }
    } else {
      var mid = (S.view.t0 + S.view.t1) / 2;
      var half = span() / 2 * k;
      S.view.t0 = mid - half;
      S.view.t1 = mid + half;
      if (S.view.t1 - S.view.t0 < 40) {
        S.view.t0 = mid - 20;
        S.view.t1 = mid + 20;
      }
    }
    clampView();
    paint();
  }

  function init(canvasId) {
    S.cv = document.getElementById(canvasId);
    if (!S.cv) return false;
    S.ctx = S.cv.getContext("2d");
    /* Re-mounting happens when a run is replaced; abort the previous canvas
       listeners so they cannot accumulate, and bind window handlers once. */
    if (typeof AbortController === "function") {
      if (S.abort) S.abort.abort();
      S.abort = new AbortController();
      S.signal = { signal: S.abort.signal };
    } else {
      S.signal = undefined;
    }
    if (window.ResizeObserver) {
      if (S.ro) S.ro.disconnect();
      S.ro = new ResizeObserver(resize);
      S.ro.observe(S.cv);
    }
    if (!S.windowBound) {
      S.windowBound = true;
      window.addEventListener("resize", resize);
      window.addEventListener("mouseup", function () { S.dragging = false; });
    }

    S.cv.addEventListener("mousedown", function (e) {
      S.dragging = true; S.dragX = e.offsetX; S.dragT0 = S.view.t0;
      var t = x2t(e.offsetX);
      var idx = -1;
      for (var i = 0; i < S.frames.length; i++) {
        if (t >= S.frames[i].t_start && t <= S.frames[i].t_end) { idx = i; break; }
      }
      if (idx >= 0) {
        S.selected = idx;
        paint();
        if (onSelect) onSelect(info());
      }
    }, S.signal);
    S.cv.addEventListener("mousemove", function (e) {
      S.lastMouseX = e.offsetX;
      if (!S.dragging) return;
      S.follow = false;
      var dt = (e.offsetX - S.dragX) / Math.max(1, S.W - S.left - S.right) * span();
      var sp = span();
      S.view.t0 = Math.max(S.tMin - sp * 0.05, S.dragT0 - dt);
      S.view.t1 = S.view.t0 + sp;
      clampView();
      paint();
    }, S.signal);
    S.cv.addEventListener("wheel", function (e) {
      e.preventDefault();
      var anchor = x2t(e.offsetX);
      var k = e.deltaY > 0 ? 1.25 : 0.8;
      var t0 = anchor - (anchor - S.view.t0) * k;
      var t1 = anchor + (S.view.t1 - anchor) * k;
      if (t1 - t0 < 40) return;
      S.follow = false;
      S.view.t0 = t0; S.view.t1 = t1;
      clampView();
      paint();
    }, S.signal ? { passive: false, signal: S.signal.signal } : { passive: false });
    S.cv.addEventListener("dblclick", function () { fit(); }, S.signal);

    resize();
    return true;
  }

  return {
    init: init, setData: setData, paint: paint, resize: resize, info: info,
    select: select, zoomToFrame: zoomToFrame, zoomToTime: zoomToTime,
    fit: fit, setFollow: setFollow, zoomBy: zoomBy,
    timeAtX: x2t, frameCount: function () { return S.frames.length; },
    isFollow: function () { return S.follow; },
    isFit: function () { return S.fitAll; },
    cursorAtMouse: function (which) {
      if (which === "A") S.cursorA = x2t(S.lastMouseX);
      else S.cursorB = x2t(S.lastMouseX);
      paint();
    },
    clearCursors: function () { S.cursorA = S.cursorB = null; paint(); },
    onChange: function (cb) { onChange = cb; },
    onSelect: function (cb) { onSelect = cb; },
    selectedFrame: function () { return S.frames[S.selected] || null; }
  };
})();
"""
