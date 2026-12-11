"""CAN bus analyser (logic-analyser style instrument) for the SJA1000 work.

This is the "look at the wire" view: differential CAN_H / CAN_L / CAN_H-CAN_L
waveforms in volts, a per-bit protocol decode band (SOF, ID, RTR, IDE, DLC,
DATA, CRC, ACK, EOF, IFS), the transmit state machine, the IRQ line and the
node-ownership strip, all on one shared time axis with zoom, cursors and
live streaming.

Two feeds produce the very same instrument:

  sim   - ``tests/sim/sim_demo``            (deterministic C model, offline)
  qemu  - ``scripts/run_qemu_demo.py``      (real QNX driver on the patched
                                             QEMU SJA1000 + timed CAN bus)

Usage
-----
    python scripts/can_scope.py --source sim
    python scripts/can_scope.py --source qemu --live
    python scripts/can_scope.py --source sim --static

``--live`` starts the QNX+QEMU demo, serves the page over localhost and
streams the bus trace as the guest transmits, so the waveform grows live.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import platform
import shutil
import socketserver
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SIM_TRACE = ROOT / "build" / "sim" / "sim-trace.ndjson"
QEMU_TRACE = ROOT / "build" / "qnx" / "qemu-demo-bus.ndjson"
QEMU_PHASES = ROOT / "build" / "qnx" / "qemu-demo-phases.json"
PAGE = ROOT / "build" / "instrument" / "can-scope.html"
DEFAULT_PORT = 8766


# --------------------------------------------------------------------------
# Feeding the instrument
# --------------------------------------------------------------------------
def to_wsl_path(win_path: Path) -> str:
    s = win_path.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def wsl(args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["wsl", "-d", "Ubuntu", "--", "bash", "-lc", args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    )


def run_sim_build() -> None:
    """Build and run the deterministic C scenario."""
    if platform.system() == "Windows":
        if shutil.which("wsl") is None:
            raise SystemExit(
                "[SCOPE] ERROR: WSL not found. Install WSL2 + Ubuntu, or run on Linux."
            )
        shell_cmd = (
            f"cd '{to_wsl_path(ROOT)}' && make -C tests/sim sim_demo >/dev/null && "
            "mkdir -p build/sim && ./tests/sim/sim_demo build/sim/sim-trace.ndjson"
        )
        proc = wsl(shell_cmd)
    else:
        if shutil.which("make") is None or shutil.which("cc") is None:
            raise SystemExit(
                "[SCOPE] ERROR: missing host C toolchain (make + cc)."
            )
        proc = subprocess.run(
            ["bash", "-lc",
             "make -C tests/sim sim_demo >/dev/null && mkdir -p build/sim && "
             "./tests/sim/sim_demo build/sim/sim-trace.ndjson"],
            cwd=str(ROOT), capture_output=True, text=True, check=False,
        )
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout or "")
        sys.stderr.write(proc.stderr or "")
        raise SystemExit(f"[SCOPE] ERROR: sim_demo failed (exit {proc.returncode})")
    if not SIM_TRACE.exists():
        raise SystemExit(f"[SCOPE] ERROR: {SIM_TRACE} was not produced")


def start_qemu_demo(quiet: bool = True, icount_shift: str = "auto") -> subprocess.Popen:
    cmd = [sys.executable, str(ROOT / "scripts" / "run_qemu_demo.py")]
    if quiet:
        cmd.append("--quiet")
    if icount_shift:
        cmd += ["--icount-shift", icount_shift]
    QEMU_TRACE.parent.mkdir(parents=True, exist_ok=True)
    # Keep the guest serial log out of the way but available for debugging.
    log = open(ROOT / "build" / "qnx" / "scope-demo-console.log", "w",
               encoding="utf-8", errors="replace")
    return subprocess.Popen(cmd, cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT)


# --------------------------------------------------------------------------
# Local server (needed for live streaming; file:// cannot fetch)
# --------------------------------------------------------------------------
class ScopeHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console clean
        pass


class ScopeServer(socketserver.ThreadingTCPServer):
    """Threaded server that ignores clients hanging up mid-download.

    Closing a browser tab while the page or a polling fetch is in flight is
    normal for this tool, so ConnectionAborted/BrokenPipe must not dump a
    traceback into the console.
    """

    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError,
                            BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def serve(port: int) -> threading.Thread:
    handler = functools.partial(ScopeHandler, directory=str(ROOT))
    httpd = ScopeServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return thread


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>CAN Bus Analyser — SJA1000</title>
<style>
  :root{
    --bg:#0b0f14; --panel:#111820; --panel2:#0e141b; --line:#1e2a36;
    --text:#dbe6f0; --muted:#7d8fa3; --accent:#39d0ff; --good:#3ddc84;
    --warn:#ffb020; --bad:#ff4d4f; --grid:#16202b; --zero:#2a6df4;
  }
  *{box-sizing:border-box}
  html,body{margin:0;height:100%}
  body{background:var(--bg);color:var(--text);
       font:13px/1.45 ui-monospace,"Cascadia Mono",Consolas,monospace;
       display:flex;flex-direction:column;overflow:hidden}
  header{display:flex;align-items:center;gap:14px;padding:10px 16px;
         border-bottom:1px solid var(--line);background:var(--panel);flex-wrap:wrap}
  .brand{font-weight:700;letter-spacing:.08em;font-size:13px;color:var(--accent)}
  .src{color:var(--muted)}
  .pill{border:1px solid var(--line);border-radius:999px;padding:2px 10px;
        font-size:11px;color:var(--muted);white-space:nowrap}
  .pill.live{color:var(--good);border-color:#1d5c39}
  .pill.done{color:var(--accent);border-color:#14405a}
  .grow{flex:1}
  .toolbar{display:flex;align-items:center;gap:8px;padding:8px 16px;
           border-bottom:1px solid var(--line);background:var(--panel2);flex-wrap:wrap}
  button{background:#16202b;color:var(--text);border:1px solid var(--line);
         border-radius:5px;padding:5px 10px;font:inherit;font-size:12px;cursor:pointer}
  button:hover{border-color:var(--accent);color:var(--accent)}
  button.on{border-color:var(--accent);color:var(--accent);background:#0d2633}
  .sep{width:1px;height:20px;background:var(--line)}
  .readout{color:var(--muted);font-size:12px;margin-left:auto;display:flex;gap:16px}
  .readout b{color:var(--text);font-weight:600}
  main{flex:1;display:grid;grid-template-columns:1fr 330px;
       grid-template-rows:minmax(0,1fr) 152px;min-height:0}
  .scope{position:relative;min-width:0;min-height:0;display:flex;flex-direction:column}
  canvas{display:block;width:100%;flex:1;min-height:0;background:var(--panel);
          cursor:crosshair}
  .hint{position:absolute;left:12px;bottom:8px;color:var(--muted);font-size:11px;
        pointer-events:none}
  aside{border-left:1px solid var(--line);background:var(--panel2);
        display:flex;flex-direction:column;min-height:0;overflow-y:auto}
  .box{border-bottom:1px solid var(--line);padding:8px 10px;min-height:0;
       display:flex;flex-direction:column}
  .box h3{margin:0 0 6px;font-size:11px;letter-spacing:.08em;color:var(--muted);
          font-weight:600;text-transform:uppercase}
  .box .scroll{overflow:auto;min-height:0}
  .dock{grid-column:1 / -1;border-top:1px solid var(--line);
        background:var(--panel2);display:flex;flex-direction:column;min-height:0}
  .dock h3{margin:0;padding:6px 12px;font-size:11px;letter-spacing:.08em;
           color:var(--muted);font-weight:600;text-transform:uppercase;
           border-bottom:1px solid var(--line)}
  .dock .scroll{overflow:auto;flex:1;min-height:0}
  @media (max-width:1020px){
    main{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr) 150px 152px}
    aside{grid-column:1;grid-row:2;flex-direction:row;border-left:none;
          border-top:1px solid var(--line);overflow-x:auto}
    .box{flex:1 1 240px !important;min-width:240px;max-height:148px;
         border-bottom:none;border-right:1px solid var(--line)}
    .dock{grid-row:3}
  }
  table{border-collapse:collapse;width:100%;font-size:11.5px}
  th{position:sticky;top:0;background:var(--panel2);color:var(--muted);
     text-align:left;font-weight:600;padding:3px 6px;border-bottom:1px solid var(--line)}
  td{padding:3px 6px;border-bottom:1px solid #131c25;white-space:nowrap}
  tr.sel td{background:#0d2633}
  .mono{font-family:inherit}
  .muted{color:var(--muted)}
  .rx{display:grid;grid-template-columns:64px 44px 1fr;gap:4px 8px;font-size:11.5px}
  .rx .k{color:var(--muted)}
  .rx .v{color:var(--text)}
  .rx .wide{grid-column:2 / -1;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  .rx .msg{grid-column:1 / -1;display:block;margin-bottom:4px}
  .rx .msg.muted{color:var(--muted);font-size:11px;line-height:1.5;white-space:normal}
  .rx .order{grid-column:1 / -1;color:#9fb2c6;font-size:11px;letter-spacing:.02em;
             margin:1px 0 7px;overflow-wrap:anywhere}
  .badge{display:inline-block;padding:0 6px;border-radius:4px;font-size:10.5px}
  .b-ok{background:#123524;color:var(--good)}
  .b-bad{background:#3a1416;color:var(--bad)}
  .b-warn{background:#3a2c10;color:var(--warn)}
  .b-idle{background:#16202b;color:var(--muted)}
  footer{border-top:1px solid var(--line);padding:5px 16px;color:var(--muted);
         font-size:11px;background:var(--panel);white-space:nowrap;overflow:hidden;
         text-overflow:ellipsis;flex:0 0 auto}
</style>
</head>
<body>
<header>
  <span class="brand">CAN BUS ANALYSER</span>
  <span class="src" id="src">—</span>
  <span class="pill" id="mode">initialising</span>
  <span class="grow"></span>
  <span class="pill" id="chips">—</span>
</header>

<div class="toolbar">
  <button id="btnRun">▶ Run</button>
  <button id="btnFollow" class="on">Follow</button>
  <span class="sep"></span>
  <button data-zoom="fit">Fit</button>
  <button data-zoom="frame">Frame</button>
  <button data-zoom="in">＋</button>
  <button data-zoom="out">−</button>
  <span class="sep"></span>
  <button id="btnA">A</button>
  <button id="btnB">B</button>
  <button id="btnClear">clear</button>
  <span class="readout">
    <span>t <b id="rt">0</b></span>
    <span>Δt <b id="rdt">—</b></span>
    <span>1/Δt <b id="rf">—</b></span>
    <span>bits <b id="rbits">0</b></span>
    <span>window <b id="rwin">—</b></span>
  </span>
</div>

<main>
  <div class="scope">
    <canvas id="cv"></canvas>
    <span class="hint">drag = pan · wheel = zoom · click a frame bar = zoom to it · A/B = time cursors</span>
  </div>
  <aside>
    <div class="box" style="flex:0 0 auto">
      <h3>Selected frame</h3>
      <div class="scroll"><div class="rx" id="detail"><span class="k">—</span></div></div>
    </div>
    <div class="box" style="flex:0 0 auto">
      <h3>SJA1000 registers (last write)</h3>
      <div class="scroll"><div class="rx" id="regs"><span class="k">not traced in this feed</span></div></div>
    </div>
    <div class="box" style="flex:0 0 auto">
      <h3 id="policyTitle">Driver / application</h3>
      <div class="scroll"><div class="rx" id="policy"><span class="k">—</span></div></div>
    </div>
  </aside>
  <section class="dock">
    <h3>Frames on the wire</h3>
    <div class="scroll"><table id="frames">
      <thead><tr><th>t (µs)</th><th>node</th><th>id</th><th>dlc</th><th>data</th><th>outcome</th></tr></thead>
      <tbody></tbody></table></div>
  </section>
</main>
<footer id="foot">—</footer>

<script>
"use strict";
const SOURCE = __SOURCE__;      /* "sim" | "qemu" */
const STATIC_DATA = __DATA__;   /* inlined rows for --static, else null */
const TRACE_URL = __TRACE_URL__;
const POLICY_URL = __POLICY_URL__;
let phaseData = null;

const V_H_DOM = 3.5, V_H_REC = 2.5, V_L_DOM = 1.5, V_L_REC = 2.5;

let rows = [];            /* raw NDJSON rows */
let frames = [];          /* derived wire frames */
let regWrites = [];       /* derived register writes (sim feed) */
let meta = { bitrate_bps: 0, clock_hz: 0, bit_time_ns: 0 };
let tMin = 0, tMax = 1;   /* full trace extent */
let view = { t0: 0, t1: 1 };
let selected = -1;
let cursorA = null, cursorB = null;
let follow = true, running = true;
let lastSize = -1, live = !STATIC_DATA;
let followSpan = 60e6;          /* trailing window in ns (~60 ms); Fit shows all */
let fitAll = false;
let tOrigin = 0;                /* t=0 reference for displayed timestamps */

/* ---------- feed ---------- */
function parseRows(text) {
  const out = [];
  for (const line of text.split(/\r?\n/)) {
    const s = line.trim();
    if (!s) continue;
    try { out.push(JSON.parse(s)); } catch (e) { /* partial last line */ }
  }
  return out;
}

async function pollLive() {
  try {
    const res = await fetch(TRACE_URL + "?t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) { setTimeout(pollLive, 500); return; }
    const text = await res.text();
    const parsed = parseRows(text);
    /* The demo truncates the file at start: detect shrink and reload. */
    if (parsed.length < rows.length) { rows = []; }
    rows = parsed;
    if (running) ingest();
  } catch (e) { /* file may not exist yet */ }
  setTimeout(pollLive, 450);
}

function ingest() {
  const sim = sourceIsSim();
  const framesOut = [], regs = [];
  const open = new Map();
  const bitTime = meta.bit_time_ns || 0;

  for (const r of rows) {
    const ev = r.ev;
    if (ev === "meta") {
      meta.bitrate_bps = r.bitrate_bps || meta.bitrate_bps;
      meta.clock_hz = r.clock_hz || meta.clock_hz;
      meta.bit_time_ns = r.bit_time_ns || meta.bit_time_ns;
      continue;
    }
    if (ev === "summary") continue;

    if (ev === "reg_write") {
      /* QEMU emits `val`; the sim model emits the byte in `detail` (number). */
      let v = r.val;
      if (typeof v !== "number") v = r.detail;
      if (typeof v !== "number") v = parseInt(String(v), 16);
      regs.push({ t: r.t_ns, reg: r.id, val: Number.isFinite(v) ? v : 0 });
      continue;
    }

    const node = String(r.node);
    const id = r.id >>> 0;
    const key = node + ":" + id;

    if (ev === "hw_load" || ev === "submit" || ev === "bg_inject" ||
        ev === "arb_start") {
      if (!open.has(key)) {
        const f = {
          node, id, t_start: r.t_ns, t_end: null, outcome: "in flight",
          dlc: r.dlc || 0, eff: !!(r.eff || ((r.flags || 0) & 1)),
          rtr: !!(r.rtr || ((r.flags || 0) & 2)),
          data: r.data || [], losses: 0, t_submit: r.t_ns,
        };
        open.set(key, f);
        framesOut.push(f);
      } else if (ev === "arb_start") {
        /* SOF of this transmit attempt, not the earlier queue/load mark. */
        open.get(key).t_start = r.t_ns;
      }
      continue;
    }

    if (ev === "arb_win") {
      /* The model reports the exact SOF time; submit time is only a queue mark. */
      const f = open.get(key);
      if (f) { f.t_start = r.t_ns; f.t_wire = r.t_ns; }
      continue;
    }

    if (ev === "arb_lost") {
      if (open.has(key)) {
        const f = open.get(key);
        f.losses++;
        f.t_lost = r.t_ns;
        f.last_bit = r.detail;
      }
      continue;
    }

    if (ev === "tx_done" || ev === "tx_ack" || ev === "abort_clean" ||
        ev === "abort_clean_queued" || ev === "abort_clean_arb" || ev === "abort_late") {
      const f = open.get(key);
      if (f) {
        f.t_end = r.t_ns;
        f.outcome = ev;
        /* Wire facts are measured by the C/QEMU model, never guessed here. */
        if (typeof r.wire_bits === "number" && r.wire_bits > 0) {
          f.wire_bits = r.wire_bits;
        }
        if (typeof r.crc15 === "number") f.crc15 = r.crc15;
        if (typeof r.ack === "number") f.ack = r.ack;
        open.delete(key);
      }
    }
  }

  /* Close still-open frames at the last timestamp seen. The sim feed ends with
     a summary row that carries no t_ns, so scan for the max numeric time. */
  let last = 0;
  for (const r of rows) {
    if (typeof r.t_ns === "number" && r.t_ns > last) last = r.t_ns;
  }
  for (const f of framesOut) {
    if (f.t_end === null) {
      f.t_end = (f.t_lost || f.t_start);
      f.outcome = f.losses ? "arb_lost" : "never sent";
    }
    /* Measured on-wire duration, in bit times, is the honest number. */
    f.bit_time = bitTime || 0;
    f.bits = nominalBits(f);
  }

  /* The trace is emitted in callback order; with a virtual clock a frame can be
     logged after one with an earlier scheduled time, so order by SOF. */
  framesOut.sort((a, b) => (a.t_start - b.t_start) || (a.node < b.node ? -1 : 1));
  frames = framesOut.filter(f => f.t_end >= f.t_start);
  regWrites = regs;

  /*
   * The QEMU bus trace carries no meta row, so measure the bit time from the
   * wire itself: on-wire duration / nominal bit count, snapped to the nearest
   * standard CAN rate. Labelled as measured, never assumed.
   */
  if (!meta.bit_time_ns) {
    const perBit = frames
      .map(f => (f.t_end - f.t_start) / stuffedBits(f))
      .filter(v => v > 0);
    if (perBit.length) {
      perBit.sort((a, b) => a - b);
      const med = perBit[Math.floor(perBit.length / 2)];
      const std = [10000, 20000, 50000, 100000, 125000, 250000, 500000, 800000, 1000000];
      const est = 1e9 / med;
      const near = std.reduce((a, b) => Math.abs(b - est) < Math.abs(a - est) ? b : a);
      meta.bitrate_bps = Math.abs(near - est) / near < 0.15 ? near : Math.round(est);
      meta.bit_time_ns = 1e9 / meta.bitrate_bps;
      meta.measured = true;
    }
  }

  let t0 = last;
  for (const r of rows) {
    if (typeof r.t_ns === "number" && r.t_ns < t0) t0 = r.t_ns;
  }
  const t1 = Math.max(last, t0 + 1);
  tMin = t0; tMax = t1;
  if (!tOrigin) tOrigin = t0;

  if (fitAll) {
    view.t0 = tMin; view.t1 = tMax;
  } else if (follow) {
    /* Scope behaviour: follow the live edge with a fixed time/div window. */
    const span = Math.min(followSpan, Math.max(tMax - tMin, 1));
    view.t1 = tMax;
    view.t0 = Math.max(tMin, tMax - span);
  } else {
    view.t0 = Math.max(tMin, Math.min(view.t0, tMax));
    view.t1 = Math.max(view.t0 + 1, Math.min(view.t1, tMax));
  }
  paintAll();
}

function sourceIsSim() { return SOURCE === "sim"; }

function nominalBits(f) {
  /*
   * Standard frame without stuffing:
   *   SOF 1 + ID 11 + RTR 1 + IDE 1 + r0 1 + DLC 4 + DATA 8D
   *   + CRC 15 + CRC-delim 1 + ACK 1 + ACK-delim 1 + EOF 7 + IFS 3
   * = 47 + 8D. Extended adds SRR 1 + IDE 1 + EXT 18 + r1 1 = 68 + 8D.
   * Bit stuffing is not decodable from the field values, so it is reported
   * separately as an estimate (QEMU's model uses (34 + 8D) / 4 worst case).
   */
  const dlc = Math.min(f.dlc || 0, 8);
  const base = f.eff ? 68 : 47;
  return base + 8 * dlc;
}

function stuffedBits(f) {
  const dlc = Math.min(f.dlc || 0, 8);
  return nominalBits(f) + Math.floor((34 + 8 * dlc) / 4);
}

/* ---------- protocol bit stream ---------- */
/*
 * The trace carries the completed-frame wire facts measured by the model:
 * the 15-bit CRC sequence (crc15), the ACK slot level (ack) and the exact
 * stuffed bit count (wire_bits). SOF..DATA are reconstructed from the frame,
 * CRC is taken from the trace, and ACK/EOF are decoded from ack. Nothing is
 * invented: a frame that never completed has no crc15 and is drawn only up to
 * DATA, with a grey "not traced" tail.
 *
 * ISO 11898-1 bit stuffing (one opposite bit after five equal bits) applies
 * from SOF through the CRC sequence; delimiters and EOF are fixed-form.
 */
function hasWire(f) {
  return typeof f.crc15 === "number" && (f.wire_bits || 0) > 0;
}

function frameFields(f) {
  const bits = [];
  const push = (v, field) => bits.push({ v: v ? 1 : 0, field });
  const id = f.id >>> 0;

  push(0, "SOF");
  if (!f.eff) {
    for (let i = 10; i >= 0; i--) push((id >> i) & 1, "ID");
    push(f.rtr ? 1 : 0, "RTR");
    push(0, "IDE");
    push(0, "r0");
  } else {
    const base = (id >>> 18) & 0x7ff;
    for (let i = 10; i >= 0; i--) push((base >> i) & 1, "ID");
    push(1, "SRR");
    push(1, "IDE");
    for (let i = 17; i >= 0; i--) push((id >> i) & 1, "EXT");
    push(f.rtr ? 1 : 0, "RTR");
    push(0, "r1");
    push(0, "r0");
  }
  const dlc = Math.min(f.dlc || 0, 8);
  for (let i = 3; i >= 0; i--) push((dlc >> i) & 1, "DLC");
  if (!f.rtr) {
    for (let b = 0; b < dlc; b++) {
      const byte = (f.data && f.data[b]) || 0;
      for (let i = 7; i >= 0; i--) push((byte >> i) & 1, "DATA");
    }
  }
  /* CRC-15 is emitted MSB first and is itself stuffed by the transmitter. */
  if (typeof f.crc15 === "number") {
    for (let i = 14; i >= 0; i--) push((f.crc15 >> i) & 1, "CRC");
  }
  return bits;
}

function stuffFields(raw) {
  const out = [];
  let last = -1, run = 0;
  for (const b of raw) {
    out.push(b);
    if (b.v === last) { run++; } else { last = b.v; run = 1; }
    if (run === 5) {
      const stuff = b.v ? 0 : 1;
      out.push({ v: stuff, field: "STUFF" });
      last = stuff; run = 1;
    }
  }
  return out;
}

function bitStream(f) {
  const out = stuffFields(frameFields(f));
  if (hasWire(f)) {
    out.push({ v: 1, field: "CRC-D" });
    out.push({ v: f.ack ? 0 : 1, field: "ACK" }); /* dominant = acknowledged */
    out.push({ v: 1, field: "ACK-D" });
    for (let i = 0; i < 7; i++) out.push({ v: 1, field: "EOF" });
  }
  return out;
}

const FIELD_COLORS = {
  SOF: "#39d0ff", ID: "#3ddc84", SRR: "#8a7dff", IDE: "#8a7dff",
  EXT: "#3ddc84", RTR: "#ffb020", r0: "#5a6b7d", r1: "#5a6b7d",
  DLC: "#00c2b2", DATA: "#2a6df4", STUFF: "#ff8fd8", TAIL: "#44515f",
  CRC: "#e0b341", "CRC-D": "#5a6b7d", ACK: "#ff6b6b",
  "ACK-D": "#5a6b7d", EOF: "#8a7dff",
};

/* ---------- canvas ---------- */
const cv = document.getElementById("cv");
const ctx = cv.getContext("2d");
let dpr = 1, W = 0, H = 0;

function resize() {
  const w = cv.clientWidth, h = cv.clientHeight;
  if (w === W && h === H && dpr === (window.devicePixelRatio || 1)) return;
  dpr = window.devicePixelRatio || 1;
  W = w; H = h;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  paintAll();
}
window.addEventListener("resize", resize);
if (window.ResizeObserver) new ResizeObserver(() => resize()).observe(cv);

const LEFT = 118, RIGHT = 16, TOP = 10;
const LANES = [
  { key: "h",      label: "CAN_H",        unit: "V", top: 26,  h: 52, vmax: 5 },
  { key: "l",      label: "CAN_L",        unit: "V", top: 84,  h: 52, vmax: 5 },
  { key: "d",      label: "CAN_H−CAN_L",  unit: "V", top: 142, h: 52, vmax: 3 },
  { key: "decode", label: "DECODE",       top: 200, h: 34 },
  { key: "node",   label: "BUS OWNER",    top: 240, h: 20 },
  { key: "state",  label: "TX STATE",     top: 266, h: 20 },
];
let lanes = LANES.slice();
if (sourceIsSim()) lanes.splice(5, 0, { key: "irq", label: "IRQ", top: 262, h: 20 });
const HAS_IRQ = lanes.some(l => l.key === "irq");

/* Recompute vertical layout so lanes stack without gaps. */
function layout() {
  let y = TOP + 16;
  for (const l of lanes) {
    l.top = y;
    y += (l.h || 20) + 16;
  }
}

function t2x(t) { return LEFT + (t - view.t0) / (view.t1 - view.t0) * (W - LEFT - RIGHT); }
const x2t = x => view.t0 + (x - LEFT) / (W - LEFT - RIGHT) * (view.t1 - view.t0);

/* Displayed timestamps are relative to the first trace event, like a scope. */
function rel(ns) { return ns - tOrigin; }

function laneTop(key) {
  const l = lanes.find(v => v.key === key);
  return l ? l.top : 0;
}

function fmtUs(ns) {
  if (!isFinite(ns)) return "—";
  if (Math.abs(ns) >= 1e6) return (ns / 1e6).toFixed(3) + " ms";
  if (Math.abs(ns) >= 1e3) return (ns / 1e3).toFixed(2) + " µs";
  return ns.toFixed(0) + " ns";
}

function paintAll() {
  layout();
  paint();
  paintDetail();
  paintRegs();
  paintPolicy();
  paintFrames();
  paintHeader();
}

function paintPolicy() {
  const el = document.getElementById("policy");
  const title = document.getElementById("policyTitle");

  if (sourceIsSim()) {
    title.textContent = "Model metrics (from trace)";
    const s = rows.find(r => r.ev === "summary");
    if (!s) {
      el.innerHTML = '<span class="k">run the scenario to populate</span>';
      return;
    }
    const pct = (s.abort_success_ratio_permille || 0) / 10;
    el.innerHTML =
      `<span class="k">frames</span><span class="v">${s.tx_acks} acked</span>` +
        `<span class="muted">${s.hw_loads} loaded</span>` +
      `<span class="k">arb</span><span class="v">${s.arb_starts} starts</span>` +
        `<span class="muted">${s.arb_losses} lost</span>` +
      `<span class="k">aborts</span><span class="v">${s.aborts_issued} issued</span>` +
        `<span class="muted">${s.aborts_clean} clean / ${s.aborts_late} late</span>` +
      `<span class="k">success</span><span class="v">${pct.toFixed(0)} %</span>` +
        `<span class="muted">abort ratio</span>` +
      `<span class="k">latency</span><span class="v">${fmtUs(s.min_latency_ns)}–${fmtUs(s.max_latency_ns)}</span>` +
        `<span class="muted">jitter ${fmtUs(s.jitter_ns)}</span>` +
      `<span class="k">inversions</span><span class="v">${s.priority_inversions}</span>` +
        `<span class="muted">priority inversions</span>`;
    return;
  }

  title.textContent = "Driver policy phases (guest report)";
  if (!phaseData || !phaseData.phases) {
    el.innerHTML = '<span class="msg muted">Run scripts/run_qemu_demo.py to produce the driver phase results for this feed.</span>';
    return;
  }
  const order = ["FIFO", "PRIO", "PRIO_ABORT"];
  let html = "";
  for (const name of order) {
    const ph = phaseData.phases[name];
    if (!ph) continue;
    const ds = ph.driver_stats || {}, sm = ph.summary || {};
    const tx = `${sm.tx_frames !== undefined ? sm.tx_frames : (ds.tx !== undefined ? ds.tx : "?")}/` +
               `${ds.enqueued !== undefined ? ds.enqueued : "?"}`;
    const seq = (ph.tx_order || [])
      .map(x => x.toString(16).toUpperCase().padStart(3, "0")).join(" · ");
    const ul = ph.urgent_lat_us;
    const ab = `${ds.abort_req || 0}/${ds.abort_ok || 0}/${ds.abort_late || 0}`;
    html +=
      `<span class="k">${name}</span><span class="v">${tx}</span>` +
        `<span class="muted">${typeof ul === "number" ? (ul / 1000).toFixed(1) + " ms" : "n/a"} · abort ${ab}</span>` +
      `<span class="order">${seq || "—"}</span>`;
  }
  el.innerHTML = html || '<span class="msg muted">No phase results in this capture.</span>';
}

function paintHeader() {
  document.getElementById("src").textContent =
    (SOURCE === "sim" ? "source: tests/sim/sim_demo (C model)" :
                        "source: build/qnx/qemu-demo-bus.ndjson (live QNX driver)");
  const mode = document.getElementById("mode");
  if (STATIC_DATA) { mode.textContent = "capture"; mode.className = "pill done"; }
  else if (running) { mode.textContent = "● live"; mode.className = "pill live"; }
  else { mode.textContent = "frozen"; mode.className = "pill"; }

  const br = meta.bitrate_bps || 0;
  const bt = meta.bit_time_ns || (br ? 1e9 / br : 0);
  const errs = frames.filter(f => f.outcome === "bus_error").length;
  document.getElementById("chips").textContent =
    `${br ? (br / 1000).toFixed(0) + " kbps" + (meta.measured ? " (measured)" : "") : "bitrate ?"}` +
    `${bt ? " · " + (bt / 1000).toFixed(2) + " µs/bit" : ""}` +
    ` · ${frames.length} frames · ${errs} errors`;
  document.getElementById("foot").textContent = sourceIsSim()
    ? "C model feed: bit cells at the programmed nominal bit time (the bus drives real wire time). " +
      "SOF..DATA, CRC-15 (poly 0x4599), ACK and EOF are decoded from the model; the ACK slot is dominant " +
      "because the virtual bus has a modelled receiver. IFS (3 bits) follows the frame."
    : "QEMU feed: bit cells at the measured bit time. SOF..DATA, CRC-15 (poly 0x4599), ACK and EOF are " +
      "measured by the timed bus model; ACK is dominant when a modelled peer station is present. " +
      "Levels: dominant CAN_H 3.5 V / CAN_L 1.5 V / diff 2.0 V, recessive 2.5 V.";
}

function paint() {
  const w = W, h = H;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#111820";
  ctx.fillRect(0, 0, w, h);

  /* time grid */
  const span = view.t1 - view.t0;
  const step = niceStep(span);
  ctx.strokeStyle = "#16202b"; ctx.lineWidth = 1;
  ctx.font = "11px ui-monospace,Consolas,monospace";
  ctx.fillStyle = "#7d8fa3";
  for (let t = Math.ceil(view.t0 / step) * step; t <= view.t1; t += step) {
    const x = t2x(t);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    ctx.fillText(fmtUs(rel(t)), x + 3, 12);
  }

  /* lane labels + baselines */
  for (const l of lanes) {
    ctx.fillStyle = "#7d8fa3";
    ctx.textAlign = "right";
    ctx.fillText(l.label, LEFT - 10, l.top + 10);
    if (l.unit) ctx.fillText(l.unit, LEFT - 10, l.top + 24);
    ctx.textAlign = "left";
    ctx.strokeStyle = "#16202b";
    ctx.beginPath();
    ctx.moveTo(LEFT, l.top + (l.h || 20) + 6);
    ctx.lineTo(w - RIGHT, l.top + (l.h || 20) + 6);
    ctx.stroke();
  }

  /* voltage guides */
  for (const key of ["h", "l", "d"]) {
    const l = lanes.find(v => v.key === key);
    if (!l) continue;
    ctx.setLineDash([3, 4]); ctx.strokeStyle = "#1c2833";
    for (const frac of [0, 0.5, 1]) {
      const y = l.top + l.h - frac * (l.h - 8) - 2;
      ctx.beginPath(); ctx.moveTo(LEFT, y); ctx.lineTo(w - RIGHT, y); ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  /* the wire */
  drawWire("h", f => (isDom(f) ? V_H_DOM : V_H_REC), 5, "#39d0ff");
  drawWire("l", f => (isDom(f) ? V_L_DOM : V_L_REC), 5, "#ffb020");
  drawWire("d", f => (isDom(f) ? V_H_DOM - V_L_DOM : 0), 3, "#c76bff");

  drawDecode();
  drawOwners();
  drawState();
  drawIrq();
  drawCursors();
}

function isDom(v) { return v === 0; }

function niceStep(span) {
  const target = span / 7;
  const pow = Math.pow(10, Math.floor(Math.log10(Math.max(target, 1))));
  for (const m of [1, 2, 2.5, 5, 10]) {
    if (m * pow >= target) return m * pow;
  }
  return 10 * pow;
}

function cellTime(f) {
  /* Both feeds now carry a real bit time; fall back to the measured span. */
  if (meta.bit_time_ns) return meta.bit_time_ns;
  return (f.t_end - f.t_start) / Math.max(bitStream(f).length, 1);
}

function decodedEnd(f) {
  return Math.min(f.t_end, f.t_start + bitStream(f).length * cellTime(f));
}

/* Step-draw a CAN channel from the frame bit streams. */
function drawWire(key, voltFn, vmax, color) {
  const l = lanes.find(v => v.key === key);
  if (!l) return;
  const yOf = v => l.top + l.h - 2 - (v / vmax) * (l.h - 8);

  ctx.strokeStyle = color; ctx.lineWidth = 1.4;
  ctx.beginPath();
  let started = false, prevY = yOf(voltFn(1));

  for (const f of frames) {
    if (f.t_end < view.t0 || f.t_start > view.t1) continue;
    const bits = bitStream(f);
    const dt = cellTime(f);
    let y = yOf(voltFn(1));
    if (!started) { ctx.moveTo(t2x(f.t_start), y); started = true; }
    let t = f.t_start;
    for (const b of bits) {
      y = yOf(voltFn(b.v));
      if (y !== prevY) {
        /* vertical transition at the bit boundary */
        ctx.lineTo(t2x(t), prevY);
        ctx.lineTo(t2x(t), y);
        prevY = y;
      }
      const tNext = Math.min(t + dt, f.t_end);
      ctx.lineTo(t2x(tNext), y);
      t = tNext;
      if (t2x(t) > W) break;
      if (t >= f.t_end) break;
    }
  }
  if (started) ctx.stroke();

  /* Untraced region only for frames that never completed. */
  ctx.save();
  ctx.strokeStyle = "#44515f";
  ctx.lineWidth = 1;
  ctx.setLineDash([2, 3]);
  ctx.beginPath();
  const midY = l.top + l.h / 2;
  for (const f of frames) {
    if (hasWire(f)) continue;
    const end = decodedEnd(f);
    if (end >= f.t_end - 1) continue;
    if (f.t_end < view.t0 || f.t_start > view.t1) continue;
    ctx.moveTo(t2x(end), midY);
    ctx.lineTo(t2x(f.t_end), midY);
  }
  ctx.stroke();
  ctx.restore();
}

/* Field bands under the differential trace. */
function drawDecode() {
  const l = lanes.find(v => v.key === "decode");
  if (!l) return;
  const y = l.top, hh = l.h;

  for (const f of frames) {
    if (f.t_end < view.t0 || f.t_start > view.t1) continue;
    const bits = bitStream(f);
    const dt = cellTime(f);
    const driven = hasWire(f) ? bits.length
      : Math.min(bits.length, Math.max(0, Math.round((f.t_end - f.t_start) / dt)));
    let i = 0;
    let idLabeled = false;
    while (i < driven) {
      const field = bits[i].field;
      let j = i;
      while (j < driven && bits[j].field === field) j++;
      const x0 = t2x(f.t_start + i * dt);
      const x1 = t2x(f.t_start + j * dt);
      if (x1 < LEFT || x0 > W - RIGHT) { i = j; continue; }
      const col = FIELD_COLORS[field] || "#5a6b7d";
      ctx.fillStyle = hexA(col, 0.18);
      ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
      ctx.strokeStyle = hexA(col, 0.55);
      ctx.strokeRect(x0 + .5, y + .5, Math.max(1, x1 - x0) - 1, hh - 1);

      let text = field;
      if (field === "ID" || field === "EXT") {
        text = !idLabeled ? ((x1 - x0 > 60) ? "ID " + hexId(f) : "ID") : "";
        if (text) idLabeled = true;
      } else if (field === "DLC") text = (x1 - x0 > 34) ? "DLC " + (f.dlc || 0) : "DLC";
      else if (field === "STUFF") text = (x1 - x0 > 30) ? "STUFF" : "";
      else if (field === "CRC") text = (x1 - x0 > 70) ? "CRC 0x" + hex4(f.crc15) : "CRC";
      else if (field === "ACK") text = (x1 - x0 > 24) ? (f.ack ? "ACK 0" : "ACK 1") : "";
      else if (field === "EOF") text = (x1 - x0 > 24) ? "EOF 7" : "";
      if (text && x1 - x0 > 22 && x0 >= LEFT) {
        ctx.save();
        ctx.beginPath(); ctx.rect(x0, y, x1 - x0, hh); ctx.clip();
        ctx.fillStyle = col; ctx.font = "10.5px ui-monospace,Consolas,monospace";
        ctx.fillText(text, x0 + 3, y + hh - 10);
        ctx.restore();
      }
      i = j;
    }

    /* Untraced tail exists only when the frame never completed. */
    if (!hasWire(f)) {
      const xe = t2x(decodedEnd(f));
      const xt = t2x(f.t_end);
      if (xt - xe > 2) {
        ctx.fillStyle = "rgba(68,81,95,0.22)";
        ctx.fillRect(xe, y, xt - xe, hh);
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = "rgba(125,143,163,0.5)";
        ctx.strokeRect(xe + .5, y + .5, Math.max(1, xt - xe) - 1, hh - 1);
        ctx.setLineDash([]);
        if (xt - xe > 90 && xe >= LEFT) {
          ctx.save();
          ctx.beginPath(); ctx.rect(xe, y, xt - xe, hh); ctx.clip();
          ctx.fillStyle = "#7d8fa3"; ctx.font = "10.5px ui-monospace,Consolas,monospace";
          ctx.fillText("no completed frame (CRC/ACK/EOF absent)", xe + 3, y + hh - 10);
          ctx.restore();
        }
      }
    }
    /* per-bit ticks when zoomed in far enough */
    if (dt * (W - LEFT - RIGHT) / (view.t1 - view.t0) > 9) {
      ctx.strokeStyle = "#1e2a36";
      for (let k = 0; k < driven; k++) {
        const x = t2x(f.t_start + k * dt);
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y + hh); ctx.stroke();
      }
    }
  }
}

function hexA(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function hexId(f) {
  const s = f.id.toString(16).toUpperCase();
  return "0x" + (f.eff ? s.padStart(8, "0") : s.padStart(3, "0"));
}

function hex4(v) {
  return (v >>> 0).toString(16).toUpperCase().padStart(4, "0");
}

function drawOwners() {
  const l = lanes.find(v => v.key === "node");
  if (!l) return;
  const y = l.top, hh = l.h;
  for (const f of frames) {
    if (f.t_end < view.t0 || f.t_start > view.t1) continue;
    const x0 = t2x(f.t_start), x1 = t2x(f.t_end);
    const isDut = (SOURCE === "sim") ? f.node === "0" : f.node === "dut";
    ctx.fillStyle = isDut ? "rgba(57,208,255,.55)" : "rgba(125,143,163,.45)";
    ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
    if (x1 - x0 > 42) {
      ctx.fillStyle = "#07131c";
      ctx.font = "600 10.5px ui-monospace,Consolas,monospace";
      ctx.fillText(isDut ? "DUT" : "BG", x0 + 4, y + hh - 6);
    }
  }
}

const STATE_COLORS = {
  "in flight": "#7d8fa3", "arb_start": "#39d0ff", "arb_win": "#3ddc84",
  "tx_done": "#3ddc84", "tx_ack": "#3ddc84", "abort_clean": "#ffb020",
  "abort_clean_queued": "#ffb020", "abort_clean_arb": "#ffb020",
  "abort_late": "#ff4d4f", "bus_error": "#ff4d4f", "arb_lost": "#7d8fa3",
  "never sent": "#44515f",
};

function drawState() {
  const l = lanes.find(v => v.key === "state");
  if (!l) return;
  const y = l.top, hh = l.h;
  for (const f of frames) {
    const isDut = (SOURCE === "sim") ? f.node === "0" : f.node === "dut";
    if (!isDut) continue;
    if (f.t_end < view.t0 || f.t_start > view.t1) continue;
    const x0 = t2x(f.t_start), x1 = t2x(f.t_end);
    const col = STATE_COLORS[f.outcome] || "#7d8fa3";
    ctx.fillStyle = hexA(col, 0.55);
    ctx.fillRect(x0, y, Math.max(1, x1 - x0), hh);
    if (x1 - x0 > 60) {
      ctx.fillStyle = "#07131c";
      ctx.font = "600 10.5px ui-monospace,Consolas,monospace";
      ctx.fillText(f.outcome.replace("abort_", "abort "), x0 + 4, y + hh - 6);
    }
  }
}

function drawIrq() {
  const l = lanes.find(v => v.key === "irq");
  if (!l) return;
  const y = l.top, hh = l.h;
  /*
   * Only 0 -> 1 assertions are traced (SIM_EV_IRQ_ASSERT), not the ISR's
   * acknowledge. Draw each assertion as a short pulse instead of inventing a
   * toggle pattern: width is illustrative (3 bit times), height is the real
   * level transition.
   */
  const pulses = rows.filter(r => r.ev === "irq_assert");
  const bt = meta.bit_time_ns || 2000;
  ctx.strokeStyle = "#c76bff"; ctx.lineWidth = 1.4;
  ctx.beginPath();
  ctx.moveTo(LEFT, y + hh);
  for (const p of pulses) {
    const x0 = t2x(p.t_ns);
    const x1 = t2x(p.t_ns + bt * 3);
    if (x1 < LEFT || x0 > W - RIGHT) continue;
    ctx.lineTo(x0, y + hh);
    ctx.lineTo(x0, y + 2);
    ctx.lineTo(Math.max(x0 + 2, x1), y + 2);
    ctx.lineTo(Math.max(x0 + 2, x1), y + hh);
  }
  ctx.lineTo(W - RIGHT, y + hh);
  ctx.stroke();
}

function drawCursors() {
  for (const [t, label, col] of [[cursorA, "A", "#ffb020"], [cursorB, "B", "#3ddc84"]]) {
    if (t === null || t === undefined) continue;
    const x = t2x(t);
    if (x < LEFT || x > W - RIGHT) continue;
    ctx.strokeStyle = col; ctx.setLineDash([4, 3]); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = col; ctx.fillRect(x - 7, 0, 14, 13);
    ctx.fillStyle = "#0b0f14"; ctx.font = "10px ui-monospace,Consolas,monospace";
    ctx.fillText(label, x - 3, 10);
  }
  if (cursorA !== null && cursorB !== null) {
    const dt = Math.abs(cursorB - cursorA);
    document.getElementById("rdt").textContent = fmtUs(dt);
    document.getElementById("rf").textContent =
      dt > 0 ? (1e9 / dt / 1000).toFixed(2) + " kHz" : "—";
  } else {
    document.getElementById("rdt").textContent = "—";
    document.getElementById("rf").textContent = "—";
  }
  const span = view.t1 - view.t0;
  document.getElementById("rwin").textContent = fmtUs(span);
  document.getElementById("rbits").textContent =
    Math.round(span / (meta.bit_time_ns || (meta.bitrate_bps ? 1e9 / meta.bitrate_bps : 1)));
}

/* ---------- side panes ---------- */
/* The portable sim model addresses the PeliCAN map. The QNX guest driver writes
   0x06/0x07/0x08 for BTR0/BTR1/OCR (its own documented layout), so name the
   offsets per feed instead of pretending one map fits both. */
const REG_NAMES_PELICAN = {
  0: "MOD", 1: "CMR", 2: "SR", 3: "IR", 4: "IER", 5: "BTR0", 6: "BTR1",
  7: "OCR", 31: "CDR",
};
const REG_NAMES_QNX = {
  0: "MOD", 1: "CMR", 2: "SR", 3: "IR", 4: "IER", 6: "BTR0", 7: "BTR1",
  8: "OCR", 31: "CDR",
};

/* PeliCAN memory map: whole buffers share one name plus a byte offset. */
function regLabel(r) {
  const names = SOURCE === "qemu" ? REG_NAMES_QNX : REG_NAMES_PELICAN;
  if (names[r]) return names[r];
  const blocks = [[0x10, "TXB0"], [0x20, "TXB1"], [0x30, "TXB2"],
                  [0x40, "RXB0"], [0x50, "RXB1"], [0x60, "ACR"], [0x70, "AMR"]];
  for (const [base, name] of blocks) {
    if (r >= base && r < base + 16) return name + "+" + (r - base);
  }
  return "0x" + r.toString(16).toUpperCase().padStart(2, "0");
}

function paintRegs() {
  const el = document.getElementById("regs");
  const box = el.closest(".box");
  if (!regWrites.length) {
    if (box) box.style.display = "none";
    el.innerHTML =
      '<span class="msg">No register-write events in this feed.</span>' +
      '<span class="msg muted">Re-run the capture with the current device model.</span>';
    return;
  }
  if (box) box.style.display = "";
  const last = new Map();
  for (const w of regWrites) last.set(w.reg, w.val);
  const order = [0, 1, 4, 5, 6, 2, 3];
  let html = "";
  for (const r of order) {
    if (!last.has(r)) continue;
    const v = last.get(r);
    html += `<span class="k">${regLabel(r)}</span>` +
            `<span class="v">0x${v.toString(16).toUpperCase().padStart(2, "0")}</span>` +
            `<span class="muted">${bin(v)}</span>`;
  }
  const lastEvents = regWrites.slice(-3).map(w =>
    `<span class="k">@${fmtUs(w.t)}</span><span class="v">${regLabel(w.reg)}</span>` +
    `<span class="muted">← 0x${w.val.toString(16).toUpperCase().padStart(2, "0")}</span>`).join("");
  el.innerHTML = html + lastEvents;
}

function bin(v) {
  let s = "";
  for (let i = 7; i >= 0; i--) s += (v >> i) & 1 ? "1" : "0";
  return s;
}

function paintDetail() {
  const el = document.getElementById("detail");
  if (selected < 0 || !frames[selected]) {
    el.innerHTML = '<span class="k">click a frame bar</span>';
    return;
  }
  const f = frames[selected];
  const dur = f.t_end - f.t_start;
  const bt = meta.bit_time_ns || (meta.bitrate_bps ? 1e9 / meta.bitrate_bps : 0);
  const planned = bitStream(f).length;
  const driven = hasWire(f) ? planned
    : (bt ? Math.min(planned, Math.max(0, Math.round(dur / bt))) : 0);
  const dat = (f.data || []).slice(0, f.dlc).map(b =>
    b.toString(16).toUpperCase().padStart(2, "0")).join(" ");
  const nodeText = sourceIsSim()
    ? (f.node === "0" ? "DUT" : "BG-" + f.node)
    : f.node;
  const outcomeCls = f.outcome === "tx_done" || f.outcome === "tx_ack" ? "b-ok"
    : f.outcome === "abort_clean" || f.outcome === "abort_clean_arb" ||
      f.outcome === "abort_clean_queued" ? "b-warn"
    : f.outcome === "abort_late" ? "b-bad" : "b-idle";
  el.innerHTML = `
    <span class="k">id</span><span class="v">${hexId(f)}</span>
      <span class="muted">${f.eff ? "extended" : "standard"}${f.rtr ? " · RTR" : ""}</span>
    <span class="k">node</span><span class="v">${nodeText}</span>
      <span class="muted">${(SOURCE === "sim" && f.node === "0") || f.node === "dut" ? "device under test" : "background"}</span>
    <span class="k">payload</span><span class="v">${f.dlc} B</span>
      <span class="muted">${dat || "—"}</span>
    <span class="k">on wire</span><span class="v">${fmtUs(dur)}</span>
      <span class="muted">${bt ? (dur / bt).toFixed(0) + " bit cells" : "model event span"} · ${fmtUs(rel(f.t_start))} → ${fmtUs(rel(f.t_end))}</span>
    <span class="k">crc</span><span class="v">${hasWire(f) ? "0x" + hex4(f.crc15) : "—"}</span>
      <span class="muted">${hasWire(f) ? "15-bit ISO 11898-1, poly 0x4599, computed by the model" : "frame did not complete"}</span>
    <span class="k">ack</span><span class="v">${hasWire(f) ? (f.ack ? "dominant (0)" : "recessive (1)") : "—"}</span>
      <span class="muted">${hasWire(f) ? (f.ack ? "a modelled receiver acknowledged" : "no receiver: ACK error on a real bus") : "not sampled"}</span>
    <span class="k">fields</span><span class="v">${planned} bits</span>
      <span class="muted">${hasWire(f) ? "SOF..DATA, CRC, ACK, EOF (incl. ISO stuffing)" : "planned SOF..DATA; only " + driven + " reached the wire before loss/abort"}</span>
    <span class="k">wire bits</span><span class="v">${hasWire(f) ? f.wire_bits : driven}</span>
      <span class="muted">${hasWire(f) ? (planned === f.wire_bits ? "matches the decoded stream" : "trace/decode mismatch") : "partial drive, no CRC/ACK/EOF on the wire"}</span>
    <span class="k">result</span>
      <span class="v wide"><span class="badge ${outcomeCls}">${f.outcome}</span>${
        f.losses ? `<span class="muted">${f.losses} arb loss</span>` : ""}</span>`;
}

function paintFrames() {
  const tb = document.querySelector("#frames tbody");
  const shown = frames.slice(-400);
  tb.innerHTML = shown.map((f, i) => {
    const idx = frames.length - shown.length + i;
    const dat = (f.data || []).slice(0, f.dlc)
      .map(b => b.toString(16).toUpperCase().padStart(2, "0")).join(" ");
    const nodeText = sourceIsSim()
      ? (f.node === "0" ? "DUT" : "BG-" + f.node)
      : f.node;
    return `<tr data-i="${idx}" class="${idx === selected ? "sel" : ""}">` +
      `<td class="mono">${(rel(f.t_start) / 1000).toFixed(1)}</td>` +
      `<td>${nodeText}</td><td class="mono">${hexId(f)}</td>` +
      `<td>${f.dlc}</td><td class="mono">${dat || "—"}</td>` +
      `<td>${f.outcome}</td></tr>`;
  }).join("");
  tb.querySelectorAll("tr").forEach(tr => {
    tr.onclick = () => { selected = +tr.dataset.i; zoomToFrame(frames[selected]); };
  });
}

function zoomToFrame(f) {
  if (!f) return;
  follow = false; fitAll = false; setFollowUI();
  const pad = Math.max((f.t_end - f.t_start) * 0.15, 1);
  view.t0 = f.t_start - pad; view.t1 = f.t_end + pad;
  selected = frames.indexOf(f);
  paintAll();
}

/* ---------- interaction ---------- */
let dragging = false, dragX = 0, dragT0 = 0;
cv.addEventListener("mousedown", e => {
  dragging = true; dragX = e.offsetX; dragT0 = view.t0;
  const t = x2t(e.offsetX);
  const f = frames.findIndex(fr => t >= fr.t_start && t <= fr.t_end);
  if (f >= 0) selected = f;
});
window.addEventListener("mouseup", () => { dragging = false; });
cv.addEventListener("mousemove", e => {
  const t = x2t(e.offsetX);
  document.getElementById("rt").textContent = fmtUs(t);
  if (!dragging) return;
  follow = false; setFollowUI();
  const dt = (e.offsetX - dragX) / (W - LEFT - RIGHT) * (view.t1 - view.t0);
  const span = view.t1 - view.t0;
  view.t0 = Math.max(tMin - span * 0.05, dragT0 - dt);
  view.t1 = Math.min(tMax + span * 0.05, view.t0 + span);
  paintAll();
});
cv.addEventListener("wheel", e => {
  e.preventDefault();
  const anchor = x2t(e.offsetX);
  const k = e.deltaY > 0 ? 1.25 : 0.8;
  const t0 = anchor - (anchor - view.t0) * k;
  const t1 = anchor + (view.t1 - anchor) * k;
  if (t1 - t0 < 40) return;
  follow = false; setFollowUI();
  view.t0 = t0; view.t1 = t1;
  paintAll();
}, { passive: false });

function setFollowUI() {
  document.getElementById("btnFollow").classList.toggle("on", follow);
  document.getElementById("btnFollow").textContent = follow ? "Follow" : "Follow off";
}

document.getElementById("btnFollow").onclick = () => {
  follow = !follow; setFollowUI();
  if (follow) { fitAll = false; view.t1 = tMax; view.t0 = Math.max(tMin, tMax - followSpan); paintAll(); }
};
document.getElementById("btnRun").onclick = () => {
  running = !running;
  document.getElementById("btnRun").textContent = running ? "▶ Run" : "❚❚ Hold";
  paintHeader();
  if (running) ingest();
};
document.querySelectorAll("[data-zoom]").forEach(b => {
  b.onclick = () => {
    const mode = b.dataset.zoom;
    if (mode === "fit") {
      fitAll = true; follow = true; setFollowUI();
      view.t0 = tMin; view.t1 = tMax; paintAll(); return;
    }
    if (mode === "frame" && frames.length) return zoomToFrame(frames[frames.length - 1]);
    fitAll = false;
    const k = mode === "in" ? 0.55 : 1.8;
    if (follow) {
      followSpan = Math.max(2000, Math.min(2e9, followSpan * k));
    } else {
      const mid = (view.t0 + view.t1) / 2;
      const half = (view.t1 - view.t0) / 2 * k;
      view.t0 = mid - half; view.t1 = mid + half;
    }
    view.t1 = Math.min(tMax, view.t1);
    view.t0 = Math.max(tMin, Math.min(view.t0, view.t1 - 1));
    if (follow) { view.t1 = tMax; view.t0 = Math.max(tMin, tMax - followSpan); }
    paintAll();
  };
});
document.getElementById("btnA").onclick = () => { cursorA = x2t(lastMouseX); paintAll(); };
document.getElementById("btnB").onclick = () => { cursorB = x2t(lastMouseX); paintAll(); };
document.getElementById("btnClear").onclick = () => { cursorA = cursorB = null; paintAll(); };

let lastMouseX = LEFT;
cv.addEventListener("mousemove", e => { lastMouseX = e.offsetX; });

/* ---------- boot ---------- */
async function boot() {
  resize();
  if (STATIC_DATA) {
    rows = STATIC_DATA.rows;
    meta = Object.assign(meta, STATIC_DATA.meta || {});
    ingest();
    view.t0 = tMin; view.t1 = tMax;
    follow = true; setFollowUI(); paintAll();
    live = false;
    document.getElementById("mode").textContent = "capture";
  } else {
    if (SOURCE === "qemu") {
      try {
        const r = await fetch(POLICY_URL, { cache: "no-store" });
        if (r.ok) phaseData = await r.json();
      } catch (e) { /* sidecar is optional */ }
    }
    await pollLive();
  }
}
boot();
</script>
</body>
</html>
"""


def render_page(source: str, trace_url: str, policy_url: str,
                static_data: Optional[Dict[str, Any]]) -> str:
    data = "null" if static_data is None else json.dumps(static_data)
    return (HTML
            .replace("__SOURCE__", json.dumps(source))
            .replace("__DATA__", data)
            .replace("__POLICY_URL__", json.dumps(policy_url))
            .replace("__TRACE_URL__", json.dumps(trace_url)))


def write_page(source: str, trace_url: str, policy_url: str,
               static_data: Optional[Dict[str, Any]]) -> Path:
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(render_page(source, trace_url, policy_url, static_data),
                    encoding="utf-8")
    return PAGE


def load_ndjson(path: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Open the CAN bus analyser on the C model or the live QNX driver.")
    ap.add_argument("--source", choices=["sim", "qemu"], default="sim")
    ap.add_argument("--live", action="store_true",
                    help="qemu only: boot the guest and stream the trace as it runs")
    ap.add_argument("--static", action="store_true",
                    help="inline the trace into the page instead of serving it")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--icount-shift", default="7",
                    help="QEMU icount shift for --source qemu (default 7 = reproducible)")
    ap.add_argument("--no-open", action="store_true", help="do not launch a browser")
    args = ap.parse_args()

    if args.source == "sim":
        print("[SCOPE] building and running the C model scenario ...")
        run_sim_build()
        trace_path = SIM_TRACE
    else:
        trace_path = QEMU_TRACE

    if args.source == "qemu" and not args.live:
        if not trace_path.exists():
            raise SystemExit(
                f"[SCOPE] ERROR: {trace_path} not found.\n"
                f"        Run once without --live, or use --live to record a new one."
            )

    qemu_proc: Optional[subprocess.Popen] = None
    if args.source == "qemu" and args.live:
        print("[SCOPE] starting QNX 8.0 + QEMU (this takes ~20 s to boot) ...")
        qemu_proc = start_qemu_demo(quiet=True, icount_shift=args.icount_shift)

    if args.static:
        if not trace_path.exists():
            raise SystemExit(f"[SCOPE] ERROR: {trace_path} not found")
        rows = load_ndjson(trace_path)
        if not rows:
            raise SystemExit(f"[SCOPE] ERROR: {trace_path} has no events")
        meta = next((r for r in rows if r.get("ev") == "meta"), {})
        page = write_page(args.source, "", "",
                          {"rows": rows, "meta": meta})
        print(f"[SCOPE] capture written to {page}")
        if not args.no_open:
            webbrowser.open(page.resolve().as_uri())
        return 0

    trace_url = "/" + trace_path.relative_to(ROOT).as_posix()
    policy_url = ("/" + QEMU_PHASES.relative_to(ROOT).as_posix()) if args.source == "qemu" else ""
    page = write_page(args.source, trace_url, policy_url, None)
    serve(args.port)
    url = f"http://127.0.0.1:{args.port}/{page.relative_to(ROOT).as_posix()}"
    print(f"[SCOPE] instrument : {url}")
    print(f"[SCOPE] trace feed : {trace_url}")
    if qemu_proc is not None:
        print("[SCOPE] the waveform fills in as the guest transmits; "
              "close the terminal or Ctrl+C here to stop.")
    if not args.no_open:
        webbrowser.open(url)

    try:
        if qemu_proc is not None:
            rc = qemu_proc.wait()
            print(f"[SCOPE] QEMU demo exited with code {rc}. "
                  f"Trace kept at {trace_path}.")
        else:
            threading.Event().wait()
    except KeyboardInterrupt:
        if qemu_proc is not None and qemu_proc.poll() is None:
            qemu_proc.terminate()
        print("\n[SCOPE] stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
