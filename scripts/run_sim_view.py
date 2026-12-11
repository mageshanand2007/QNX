"""Build and replay the SJA1000 simulation as an offline, watchable timeline.

The C scenario ``tests/sim/sim_demo.c`` drives the virtual bus through a
priority-inversion segment, an abort-race Case C segment and an urgent-frame
preemption. It writes the trace ring as NDJSON. This script compiles and runs
that scenario, then renders ``build/sim/sim-timeline.html``: a self-contained
HTML/SVG animation (no CDN, no server, works offline).

Usage:
    python scripts/run_sim_view.py            # build, run, write report
    python scripts/run_sim_view.py --open     # ... and open it in a browser
    python scripts/run_sim_view.py --trace build/sim/sim-trace.ndjson
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_manifest as rm  # noqa: E402

TRACE_PATH = ROOT / "build" / "sim" / "sim-trace.ndjson"
HTML_PATH = ROOT / "build" / "sim" / "sim-timeline.html"

NODE_LABELS = {
    0: "SJA1000 controller (DUT)",
    1: "Background node 1",
    2: "Background node 2",
    3: "Background node 3",
}


def to_wsl_path(win_path: Path) -> str:
    s = win_path.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def run_command(cmd: List[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )


def build_and_run_trace() -> str:
    """Compile and run the C scenario, returning its stdout."""
    TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)

    if platform.system() == "Windows":
        if shutil.which("wsl") is None:
            raise SystemExit(
                "[VIEW] ERROR: WSL is not available. Install WSL2 + Ubuntu "
                "(README 'Full Environment Setup') or run this on Linux."
            )
        wsl_root = to_wsl_path(ROOT)
        script = (
            f"cd '{wsl_root}' && "
            "make -C tests/sim sim_demo >/dev/null && "
            "mkdir -p build/sim && "
            "./tests/sim/sim_demo build/sim/sim-trace.ndjson"
        )
        proc = run_command(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], ROOT)
    else:
        if shutil.which("make") is None or shutil.which("cc") is None:
            raise SystemExit(
                "[VIEW] ERROR: missing host C toolchain (make + cc). "
                "Install build-essential (Ubuntu) or MSYS2 MinGW-w64 (Windows)."
            )
        proc = run_command(
            ["bash", "-lc",
             "make -C tests/sim sim_demo >/dev/null && "
             "mkdir -p build/sim && "
             "./tests/sim/sim_demo build/sim/sim-trace.ndjson"],
            ROOT,
        )

    if proc.returncode != 0:
        sys.stderr.write(proc.stdout or "")
        sys.stderr.write(proc.stderr or "")
        raise SystemExit(f"[VIEW] ERROR: simulation exit code {proc.returncode}")
    return proc.stdout


def load_trace(path: Path) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    summary: Dict[str, Any] = {}
    events: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SystemExit(f"[VIEW] ERROR: cannot read trace {path}: {exc}") from exc

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        ev = obj.get("ev")
        if ev == "meta":
            meta = obj
        elif ev == "summary":
            summary = obj
        else:
            events.append(obj)

    if not events:
        raise SystemExit(f"[VIEW] ERROR: {path} contains no trace events")
    return {"meta": meta, "summary": summary, "events": events}


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>SJA1000 CAN Simulation Timeline</title>
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --line: #30363d; --text: #e6edf3;
    --muted: #8b949e; --accent: #58a6ff; --good: #3fb950; --warn: #d29922;
    --bad: #f85149; --purple: #bc8cff;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text);
         font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
  header { padding: 20px 26px 10px; }
  h1 { margin: 0 0 4px; font-size: 22px; }
  .meta { color: var(--muted); font-size: 13px; }
  .cards { display: flex; flex-wrap: wrap; gap: 10px; padding: 14px 26px; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
          padding: 10px 14px; min-width: 118px; }
  .card .k { color: var(--muted); font-size: 11px; text-transform: uppercase;
             letter-spacing: .04em; }
  .card .v { font-size: 20px; font-weight: 600; margin-top: 3px; }
  .controls { display: flex; align-items: center; gap: 12px; padding: 8px 26px 4px; }
  button { background: var(--panel); color: var(--text); border: 1px solid var(--line);
           border-radius: 6px; padding: 7px 14px; cursor: pointer; font-size: 13px; }
  button:hover { border-color: var(--accent); }
  input[type=range] { accent-color: var(--accent); }
  .now { color: var(--muted); font-variant-numeric: tabular-nums; font-size: 13px;
         min-width: 190px; }
  .wrap { padding: 6px 18px 24px; }
  svg { width: 100%; height: auto; background: var(--panel);
        border: 1px solid var(--line); border-radius: 10px; }
  .lane-label { fill: var(--text); font-size: 12px; font-weight: 600; }
  .lane-sub { fill: var(--muted); font-size: 10px; }
  .tick { stroke: var(--line); stroke-width: 1; }
  .tick-label { fill: var(--muted); font-size: 10px; }
  .frame { stroke: #0d1117; stroke-width: 1; }
  .frame-label { fill: #0d1117; font-size: 10.5px; font-weight: 700; }
  .ev-dot { stroke: #0d1117; stroke-width: 1; }
  .playhead { stroke: var(--accent); stroke-width: 1.5; }
  .bars { padding: 0 26px 30px; display: grid; gap: 14px;
          grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); }
  .round { background: var(--panel); border: 1px solid var(--line);
           border-radius: 10px; padding: 12px 14px; }
  .round h3 { margin: 0 0 8px; font-size: 13px; color: var(--muted);
              font-weight: 600; letter-spacing: .03em; }
  .bits { font-family: ui-monospace, "Cascadia Code", Consolas, monospace;
          font-size: 11.5px; line-height: 1.7; white-space: nowrap; overflow-x: auto; }
  .bits .id { display: inline-block; width: 104px; color: var(--text); }
  .bits .b0 { color: var(--accent); font-weight: 700; }
  .bits .b1 { color: var(--muted); }
  .bits .lose { color: var(--bad); font-weight: 700; text-decoration: underline; }
  .verdict-win { color: var(--good); font-weight: 700; }
  .verdict-lose { color: var(--bad); font-weight: 700; }
  .verdict-tie { color: var(--warn); font-weight: 700; }
  .legend { display: flex; flex-wrap: wrap; gap: 16px; padding: 0 26px 8px;
            color: var(--muted); font-size: 12px; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .sw { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
  table { width: calc(100% - 52px); margin: 0 26px 30px; border-collapse: collapse;
          font-size: 12px; }
  th, td { border-bottom: 1px solid var(--line); padding: 6px 10px; text-align: left; }
  th { color: var(--muted); font-weight: 600; }
  td.mono { font-family: ui-monospace, Consolas, monospace; }
  .foot { color: var(--muted); font-size: 11.5px; padding: 0 26px 26px; }
</style>
</head>
<body>
<header>
  <h1>SJA1000 CAN Bus &amp; Abort-Race Simulation</h1>
  <div class="meta" id="meta"></div>
</header>
<div class="cards" id="cards"></div>
<div class="controls">
  <button id="play">▶ Play</button>
  <input id="speed" type="range" min="0.25" max="4" step="0.25" value="1">
  <span class="now" id="now">t = 0 ns</span>
  <input id="scrub" type="range" min="0" max="1000" value="0" style="flex:1">
</div>
<div class="legend" id="legend"></div>
<div class="wrap"><svg id="timeline" viewBox="0 0 1100 300" preserveAspectRatio="xMinYMin meet"></svg></div>
<div class="bars" id="rounds"></div>
<h3 style="padding:0 26px;font-size:13px;color:var(--muted);">Event log up to playhead</h3>
<table id="log"><thead><tr><th>t (ns)</th><th>event</th><th>node</th><th>id</th><th>flags</th><th>detail</th></tr></thead><tbody></tbody></table>
<p class="foot">
  Replayed from the shared virtual clock trace. This is model time in
  nanoseconds, not wall-clock latency. Priority ordering uses the raw CAN
  identifier (docs/INTERFACES.md §6.1). Flags: bit0 = extended (EFF),
  bit1 = remote (RTR).
</p>
<script>
const TRACE = __DATA__;

const NODE_LABELS = {
  0: "SJA1000 controller (DUT)",
  1: "Background node 1",
  2: "Background node 2",
  3: "Background node 3"
};
const EV_LABEL = {
  queue_submit: "queued", hw_load: "HW load", arb_start: "arb start",
  arb_lost: "arb lost", abort_issued: "CMR.AT", abort_clean: "clean abort",
  abort_late: "late abort", tx_ack: "TX ACK", bus_error: "bus error",
  irq_assert: "IRQ"
};

const events = TRACE.events || [];
const meta = TRACE.meta || {};
const summary = TRACE.summary || {};
const tmax = Math.max(1, ...events.map(e => e.t_ns));

document.getElementById("meta").textContent =
  `Controller ${meta.clock_hz ? (meta.clock_hz/1e6).toFixed(0) : "?"} MHz · ` +
  `bit rate ${meta.bitrate_bps ? (meta.bitrate_bps/1000).toFixed(0) : "?"} kbps · ` +
  `nominal bit time ${meta.bit_time_ns || "?"} ns · ` +
  `${events.length} trace events` + (meta.dropped ? ` · ${meta.dropped} dropped` : "");

const fmt = n => n.toLocaleString("en-US");
const cards = [
  ["TX ACKs", summary.tx_acks ?? 0],
  ["Arbitration losses", summary.arb_losses ?? 0],
  ["Aborts issued", summary.aborts_issued ?? 0],
  ["Clean / late", `${summary.aborts_clean ?? 0} / ${summary.aborts_late ?? 0}`],
  ["Abort success", `${((summary.abort_success_ratio_permille ?? 0)/10).toFixed(0)}%`],
  ["Priority inversions", summary.priority_inversions ?? 0],
  ["Latency min", `${fmt(summary.min_latency_ns ?? 0)} ns`],
  ["Latency max", `${fmt(summary.max_latency_ns ?? 0)} ns`],
  ["Jitter", `${fmt(summary.jitter_ns ?? 0)} ns`],
];
document.getElementById("cards").innerHTML = cards.map(
  ([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`
).join("");

const legend = [
  ["#2f81f7", "frame in flight / acknowledged"],
  ["#8b949e", "cleanly aborted frame"],
  ["#d29922", "late (already-won) abort"],
  ["#f85149", "arbitration loss"],
  ["#d29922", "CMR.AT issued"],
  ["#bc8cff", "IRQ assertion"],
];
document.getElementById("legend").innerHTML = legend.map(
  ([c, t]) => `<span><i class="sw" style="background:${c}"></i>${t}</span>`
).join("");

/* ---- Rebuild per-node transmission attempts from the event stream ---- */
const nodes = [...new Set(events.map(e => e.node))].sort((a, b) => a - b);
const attempts = [];
const open = new Map();
for (const e of events) {
  if (e.ev === "hw_load" || e.ev === "arb_start") {
    if (!open.has(e.node)) {
      const a = { node: e.node, id: e.id, flags: e.flags, start: e.t_ns,
                  end: null, outcome: "in flight", losses: 0 };
      open.set(e.node, a);
      attempts.push(a);
    }
  } else if (e.ev === "arb_lost") {
    if (open.has(e.node)) open.get(e.node).losses++;
  } else if (e.ev === "tx_ack" || e.ev === "abort_clean" || e.ev === "abort_late") {
    const a = open.get(e.node);
    if (a) {
      a.end = e.t_ns;
      a.outcome = e.ev;
      open.delete(e.node);
    }
  }
}
for (const a of attempts) {
  if (a.end === null) a.end = tmax;
}

/* ---- Arbitration rounds: arb_start events sharing one timestamp ---- */
const groups = new Map();
for (const e of events) {
  if (e.ev === "arb_start") {
    if (!groups.has(e.t_ns)) groups.set(e.t_ns, []);
    groups.get(e.t_ns).push(e);
  }
}
const rounds = [...groups.entries()].sort((a, b) => a[0] - b[0]);

function arbitrationBits(id, flags) {
  const extended = (flags & 1) !== 0;
  const rtr = (flags & 2) !== 0;
  const bits = [];
  if (!extended) {
    for (let i = 10; i >= 0; i--) bits.push((id >> i) & 1);
    bits.push(rtr ? 1 : 0);
    bits.push(0);            /* dominant IDE */
  } else {
    const base = (id >>> 18) & 0x7ff;
    for (let i = 10; i >= 0; i--) bits.push((base >> i) & 1);
    bits.push(1);            /* SRR */
    bits.push(1);            /* recessive IDE */
    for (let i = 17; i >= 0; i--) bits.push((id >> i) & 1);
    bits.push(rtr ? 1 : 0);
  }
  return bits;
}

/*
 * ISO 11898-1 non-destructive arbitration over a whole round: sweep the bit
 * stream in order and eliminate every node that sends a recessive bit while
 * another still-active node sends a dominant bit. Scanning each row on its
 * own would wrongly blame a node that already won (e.g. 0x050 vs 0x200).
 */
function resolveRound(group) {
  const streams = group.map(g => arbitrationBits(g.id, g.flags || 0));
  const len = Math.max(...streams.map(b => b.length));
  const alive = group.map(() => true);
  const loseAt = group.map(() => -1);
  for (let i = 0; i < len; i++) {
    const bitOf = (k) => (i < streams[k].length ? streams[k][i] : 0);
    const active = group.map((_, k) => alive[k]);
    const anyZero = group.some((_, k) => active[k] && bitOf(k) === 0);
    const anyOne = group.some((_, k) => active[k] && bitOf(k) === 1);
    if (anyZero && anyOne) {
      group.forEach((_, k) => {
        if (active[k] && bitOf(k) === 1) { alive[k] = false; loseAt[k] = i; }
      });
    }
    if (alive.filter(Boolean).length <= 1) break;
  }
  return { loseAt, winners: alive.filter(Boolean).length };
}

const SHORT = { 0: "DUT", 1: "BG-1", 2: "BG-2", 3: "BG-3" };

document.getElementById("rounds").innerHTML = rounds.map(([t, group], gi) => {
  const { loseAt, winners } = resolveRound(group);
  const rows = group.map((g, k) => {
    const b = arbitrationBits(g.id, g.flags || 0);
    const lost = loseAt[k];
    const bits = b.map((bit, i) =>
      `<span class="${i === lost ? "lose" : (bit ? "b1" : "b0")}">${bit}</span>`
    ).join("");
    const who = SHORT[g.node] || `n${g.node}`;
    const verdict = lost >= 0
      ? `<span class="verdict-lose">lost at bit ${lost}</span>`
      : `<span class="${winners > 1 ? "verdict-tie" : "verdict-win"}">` +
        `${winners > 1 ? "tied" : "winner"}</span>`;
    return `<div class="bits"><span class="id">${who} 0x${g.id.toString(16).toUpperCase().padStart(3,"0")}</span>` +
           `${bits} ${verdict}</div>`;
  }).join("");
  return `<div class="round"><h3>ARBITRATION ROUND ${gi + 1} · t = ${fmt(t)} ns ` +
         `<span style="font-weight:400">(dominant 0 wins, recessive 1 backs off)</span></h3>${rows}</div>`;
}).join("") || `<div class="round"><h3>NO ARBITRATION ROUNDS</h3></div>`;

/* ---- Timeline SVG ---- */
const W = 1100, LEFT = 186, RIGHT = 24, TOP = 62, LANE = 52;
const H = TOP + nodes.length * LANE + 18;
const svg = document.getElementById("timeline");
svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
const x = t => LEFT + (t / tmax) * (W - LEFT - RIGHT);
const laneY = n => TOP + nodes.indexOf(n) * LANE;

let g = "";
/* time grid */
const ticks = 8;
for (let i = 0; i <= ticks; i++) {
  const t = Math.round((i / ticks) * tmax);
  const px = x(t);
  g += `<line class="tick" x1="${px}" y1="${TOP - 14}" x2="${px}" y2="${H - 10}"/>`;
  g += `<text class="tick-label" x="${px}" y="${TOP - 20}" text-anchor="middle">${fmt(t)}</text>`;
}
g += `<text class="tick-label" x="${LEFT - 12}" y="${TOP - 20}" text-anchor="end">virtual time (ns)</text>`;

/* lanes */
for (const n of nodes) {
  const y = laneY(n);
  g += `<text class="lane-label" x="14" y="${y + 22}">${NODE_LABELS[n] || ("node " + n)}</text>`;
  const count = attempts.filter(a => a.node === n).length;
  g += `<text class="lane-sub" x="14" y="${y + 38}">${count} attempt(s)</text>`;
  g += `<line class="tick" x1="${LEFT}" y1="${y + 44}" x2="${W - RIGHT}" y2="${y + 44}"/>`;
}

/* attempts */
for (const a of attempts) {
  const y = laneY(a.node);
  const x0 = x(a.start), x1 = Math.max(x0 + 3, x(a.end));
  const col = a.outcome === "abort_clean" ? "#8b949e"
            : a.outcome === "abort_late"  ? "#d29922"
            : "#2f81f7";
  const label = `0x${a.id.toString(16).toUpperCase().padStart(3, "0")}`;
  g += `<g><title>${label} · ${a.outcome} · ${fmt(a.start)}–${fmt(a.end)} ns` +
       `${a.losses ? " · " + a.losses + " arb loss" : ""}</title>` +
       `<rect class="frame" x="${x0}" y="${y + 14}" width="${x1 - x0}" height="24" rx="4" fill="${col}" opacity="0.9"/>` +
       `<text class="frame-label" x="${x0 + 6}" y="${y + 31}">${label}</text></g>`;
}

/* event markers */
for (const e of events) {
  const y = laneY(e.node);
  let c = null, shape = "circle", r = 4, dy = 0;
  if (e.ev === "arb_lost") { c = "#f85149"; shape = "rect"; }
  else if (e.ev === "abort_issued") { c = "#d29922"; shape = "polygon"; }
  else if (e.ev === "abort_clean" || e.ev === "tx_ack") { c = "#3fb950"; }
  else if (e.ev === "abort_late") { c = "#ff7b72"; shape = "rect"; }
  else if (e.ev === "irq_assert") { c = "#bc8cff"; r = 3; dy = -12; }
  else if (e.ev === "bus_error") { c = "#f85149"; shape = "cross"; }
  if (!c) continue;
  const px = x(e.t_ns), py = y + 26 + dy;
  if (shape === "rect") {
    g += `<rect class="ev-dot" x="${px - 4}" y="${py - 4}" width="8" height="8" fill="${c}"><title>${EV_LABEL[e.ev]} @ ${fmt(e.t_ns)} ns</title></rect>`;
  } else if (shape === "polygon") {
    g += `<polygon class="ev-dot" points="${px},${py - 6} ${px + 6},${py + 4} ${px - 6},${py + 4}" fill="${c}"><title>CMR.AT @ ${fmt(e.t_ns)} ns</title></polygon>`;
  } else {
    g += `<circle class="ev-dot" cx="${px}" cy="${py}" r="${r}" fill="${c}"><title>${EV_LABEL[e.ev]} @ ${fmt(e.t_ns)} ns</title></circle>`;
  }
}

/* playhead */
g += `<line class="playhead" id="ph" x1="${LEFT}" y1="${TOP - 14}" x2="${LEFT}" y2="${H - 10}"/>`;
g += `<circle id="phdot" cx="${LEFT}" cy="${TOP - 8}" r="5" fill="#58a6ff"/>`;
svg.innerHTML = g;

/* ---- Playback ---- */
const playBtn = document.getElementById("play");
const speed = document.getElementById("speed");
const scrub = document.getElementById("scrub");
const nowEl = document.getElementById("now");
const ph = document.getElementById("ph");
const phdot = document.getElementById("phdot");
const tbody = document.querySelector("#log tbody");

let current = 0, playing = false, last = 0;
const DURATION_MS = 6000;

function setTime(t) {
  current = Math.max(0, Math.min(tmax, t));
  const px = x(current);
  ph.setAttribute("x1", px);
  ph.setAttribute("x2", px);
  phdot.setAttribute("cx", px);
  nowEl.textContent = `t = ${fmt(Math.round(current))} ns`;
  scrub.value = String(Math.round((current / tmax) * 1000));
  const visible = events.filter(e => e.t_ns <= current);
  tbody.innerHTML = visible.slice(-14).map(e =>
    `<tr><td class="mono">${fmt(e.t_ns)}</td><td>${EV_LABEL[e.ev] || e.ev}</td>` +
    `<td>${e.node}</td><td class="mono">0x${e.id.toString(16).toUpperCase().padStart(3,"0")}</td>` +
    `<td>${e.flags}</td><td>${e.detail}</td></tr>`
  ).join("");
}

function frame(ts) {
  if (!playing) return;
  if (!last) last = ts;
  const dt = ts - last;
  last = ts;
  const rate = (tmax / DURATION_MS) * Number(speed.value);
  let next = current + dt * rate;
  if (next >= tmax) { next = tmax; playing = false; playBtn.textContent = "▶ Play"; }
  setTime(next);
  if (playing) requestAnimationFrame(frame);
}

playBtn.onclick = () => {
  if (playing) { playing = false; playBtn.textContent = "▶ Play"; return; }
  if (current >= tmax) current = 0;
  last = 0;
  playing = true;
  playBtn.textContent = "❚❚ Pause";
  requestAnimationFrame(frame);
};
scrub.oninput = () => setTime((Number(scrub.value) / 1000) * tmax);
setTime(0);

/* console summary for terminal users */
console.log("SJA1000 simulation trace:", summary);
</script>
</body>
</html>
"""


def write_html(trace: Dict[str, Any]) -> Path:
    payload = json.dumps(trace, separators=(",", ":")).replace("</", "<\\/")
    HTML_PATH.parent.mkdir(parents=True, exist_ok=True)
    HTML_PATH.write_text(HTML_TEMPLATE.replace("__DATA__", payload), encoding="utf-8")
    return HTML_PATH


def print_summary(trace: Dict[str, Any]) -> None:
    s = trace.get("summary", {})
    m = trace.get("meta", {})
    clock = m.get("clock_hz", 0)
    bitrate = m.get("bitrate_bps", 0)
    timing = ("n/a" if not clock or not bitrate
              else f"{clock / 1e6:.0f} MHz / {bitrate / 1000:.0f} kbps "
                   f"({m.get('bit_time_ns', 0)} ns per bit)")
    print("\n=== SJA1000 simulation trace ===")
    print(f"Bit timing        : {timing}")
    print(f"Trace events      : {len(trace['events'])}"
          + (f" (+{m['dropped']} dropped)" if m.get("dropped") else ""))
    print(f"TX ACKs           : {s.get('tx_acks', 0)}")
    print(f"Arbitration losses: {s.get('arb_losses', 0)}")
    print(f"Aborts            : {s.get('aborts_issued', 0)} issued, "
          f"{s.get('aborts_clean', 0)} clean, {s.get('aborts_late', 0)} late")
    print(f"Abort success     : {s.get('abort_success_ratio_permille', 0) / 10:.0f}%")
    print(f"Priority inversions: {s.get('priority_inversions', 0)}")
    print(f"Latency min/max   : {s.get('min_latency_ns', 0)} / "
          f"{s.get('max_latency_ns', 0)} ns (jitter {s.get('jitter_ns', 0)} ns)")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build the SJA1000 simulation and render an offline timeline.")
    parser.add_argument("--open", action="store_true", help="Open the HTML after writing it")
    parser.add_argument("--trace", type=Path, default=None,
                        help="Replay an existing NDJSON trace instead of rebuilding")
    parser.add_argument("--quiet", action="store_true", help="Suppress the C scenario stdout")
    args = parser.parse_args()

    if args.trace is None:
        started_at = rm.utc_now()
        started = time.monotonic()
        stdout = build_and_run_trace()
        duration = time.monotonic() - started
        if not args.quiet and stdout.strip():
            print(stdout.rstrip())
        manifest = rm.write_sim_manifest(
            ROOT, TRACE_PATH, started_at, duration,
            command=["make", "-C", "tests/sim", "sim_demo"],
            error=None if TRACE_PATH.exists() else "trace file was not produced")
        print(f"[VIEW] Run manifest   : {ROOT / rm.MANIFEST_PATHS['sim']} "
              f"({manifest['run_id']})")
    trace = load_trace(args.trace if args.trace else TRACE_PATH)
    path = write_html(trace)
    print_summary(trace)
    print(f"\n[VIEW] Timeline report : {path}")
    print(f"[VIEW] Trace (NDJSON)  : {args.trace if args.trace else TRACE_PATH}")
    if args.open:
        webbrowser.open(path.resolve().as_uri())
    else:
        print("[VIEW] Open it with: start \"\" \"" + str(path) + "\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
