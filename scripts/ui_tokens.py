"""Light-theme design tokens and reusable components (shared CSS).

Used by the live workbench (``scripts/can_scope.py``) and the standalone
report (``scripts/build_report.py``). The palette follows the brief: warm
neutral page, white work surface, near-black text, hairline borders, and no
gradients, glow or glass effects. The logic-analyser plot area is white too;
the only saturated colours are the signal traces and field bands, because
colour is carrying protocol information there.
"""

from __future__ import annotations

APP_CSS = r"""
:root{
  --bg:#F5F5F4; --surface:#FFFFFF; --surface2:#FAFAF9; --line:#E7E5E4;
  --line2:#F1F0EE; --text:#171717; --text2:#57534E; --muted:#78716C;
  --accent:#171717; --accent-fg:#FFFFFF;
  --ok:#15803D; --ok-bg:#F0FDF4; --warn:#B45309; --warn-bg:#FFFBEB;
  --bad:#B91C1C; --bad-bg:#FEF2F2; --info:#1D4ED8; --info-bg:#EFF6FF;
  --sans:Inter,ui-sans-serif,"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,sans-serif;
  --mono:ui-monospace,"Cascadia Mono","SF Mono",Consolas,monospace;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font:13px/1.5 var(--sans);
     -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
button,input,select{font:inherit;color:inherit}
code,.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
.num{font-variant-numeric:tabular-nums}
a{color:inherit}
h1,h2,h3,h4{margin:0}

/* ---------- app shell ---------- */
.app{display:grid;grid-template-columns:208px minmax(0,1fr);height:100vh}
.side{background:var(--surface2);border-right:1px solid var(--line);
      display:flex;flex-direction:column;padding:14px 10px;gap:14px;min-height:0}
.brand{display:flex;flex-direction:column;gap:2px;padding:2px 8px 6px}
.brand b{font-size:12px;letter-spacing:.10em;font-weight:650}
.brand span{font-size:11px;color:var(--muted);letter-spacing:.02em}
.nav{display:flex;flex-direction:column;gap:1px}
.nav .grp{font-size:10px;letter-spacing:.08em;color:var(--muted);
          text-transform:uppercase;padding:8px 8px 4px}
.nav button{display:flex;align-items:center;gap:8px;width:100%;text-align:left;
            border:0;background:transparent;border-radius:6px;padding:6px 8px;
            font-size:12.5px;color:var(--text2);cursor:pointer}
.nav button:hover{background:#F1F0EE;color:var(--text)}
.nav button.on{background:var(--surface);color:var(--text);font-weight:550;
               box-shadow:inset 0 0 0 1px var(--line)}
.nav button .ico{width:15px;height:15px;flex:0 0 15px;opacity:.7}
.nav button .ico svg{width:15px;height:15px;display:block}
.nav button.on .ico{opacity:.9}
.nav button .cnt{margin-left:auto;font-size:10.5px;color:var(--muted);
                 font-variant-numeric:tabular-nums}
.side-foot{margin-top:auto;display:flex;flex-direction:column;gap:8px;
           padding:8px;border-top:1px solid var(--line);font-size:11px;color:var(--muted)}
.side-foot .row{display:flex;justify-content:space-between;gap:8px}
.side-foot b{color:var(--text2);font-weight:500}
.side-foot .rid{font-family:var(--mono);font-size:10px;overflow-wrap:anywhere;line-height:1.35}

.main{display:flex;flex-direction:column;min-width:0;min-height:0}
.top{display:flex;align-items:center;gap:16px;padding:12px 20px;
     border-bottom:1px solid var(--line);background:var(--surface);flex:0 0 auto}
.top .tt{min-width:0}
.top h1{margin:0;font-size:21px;font-weight:600;letter-spacing:-.01em;line-height:1.2}
.top .sub{font-size:11.5px;color:var(--muted);margin-top:2px;white-space:nowrap;
          overflow:hidden;text-overflow:ellipsis}
.top .right{margin-left:auto;display:flex;align-items:center;gap:6px;flex-wrap:wrap;
            justify-content:flex-end}

.pill{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);
      background:var(--surface);border-radius:6px;padding:3px 8px;font-size:11.5px;
      color:var(--text2);white-space:nowrap}
.pill .dot{width:6px;height:6px;border-radius:50%;background:#A8A29E;flex:0 0 6px}
.pill.ok{background:var(--ok-bg);border-color:#BBF7D0;color:var(--ok)}
.pill.ok .dot{background:var(--ok)}
.pill.warn{background:var(--warn-bg);border-color:#FDE68A;color:var(--warn)}
.pill.warn .dot{background:var(--warn)}
.pill.bad{background:var(--bad-bg);border-color:#FECACA;color:var(--bad)}
.pill.bad .dot{background:var(--bad)}
.pill.info{background:var(--info-bg);border-color:#BFDBFE;color:var(--info)}
.pill.info .dot{background:var(--info)}
.pill.self{background:var(--text);border-color:var(--text);color:#fff}
.pill.self .dot{background:#fff}

.btn{display:inline-flex;align-items:center;gap:6px;height:28px;padding:0 10px;
     border:1px solid var(--line);border-radius:6px;background:var(--surface);
     color:var(--text);font-size:12px;cursor:pointer;white-space:nowrap}
.btn:hover{background:var(--surface2);border-color:#D6D3D1}
.btn:active{transform:translateY(.5px)}
.btn.primary{background:var(--text);border-color:var(--text);color:#fff}
.btn.primary:hover{background:#2A2A2A}
.btn.ghost{border-color:transparent;background:transparent}
.btn.on{background:#EEF2FF;border-color:#C7D2FE;color:#3730A3}
.btn[disabled]{opacity:.45;cursor:not-allowed}
.btn.sm{height:24px;font-size:11.5px;padding:0 8px}
.sep{width:1px;height:18px;background:var(--line)}

.sec{display:none;flex:1;min-height:0;overflow:auto;padding:16px 20px 24px}
.sec.on{display:block}
#sec-bus.on{display:flex;flex-direction:column;overflow:hidden;padding-bottom:14px}

/* ---------- reusable components ---------- */
.grid2{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:14px;
       align-items:start}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;
       align-items:start}
@media (max-width:1180px){.grid2,.grid3{grid-template-columns:1fr}}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:8px;
       min-width:0}
.panel-h{display:flex;align-items:center;gap:8px;padding:9px 13px;
         border-bottom:1px solid var(--line2)}
.panel-h h2{margin:0;font-size:13px;font-weight:600}
.panel-h .hint{margin-left:auto;color:var(--muted);font-size:11px}
.panel-b{padding:11px 13px}
.panel-b.tight{padding:0}
.panel + .panel{margin-top:14px}

.kv{display:grid;grid-template-columns:118px minmax(0,1fr);gap:5px 12px;
    font-size:12px;align-items:baseline}
.kv .k{color:var(--muted)}
.kv .v{color:var(--text);min-width:0;overflow-wrap:anywhere}
.kv .v.mono{font-size:11.5px}
.kv .v .sub{color:var(--muted);font-size:11px}

.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(156px,1fr));
      gap:10px;margin-bottom:14px}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:8px;
     padding:10px 12px;display:flex;flex-direction:column;gap:1px;min-width:0}
.kpi .k{font-size:10.5px;letter-spacing:.05em;text-transform:uppercase;
        color:var(--muted);font-weight:600}
.kpi b{font-size:21px;font-weight:550;letter-spacing:-.01em;line-height:1.25;
       font-variant-numeric:tabular-nums}
.kpi .s{font-size:11px;color:var(--muted);white-space:nowrap;overflow:hidden;
        text-overflow:ellipsis}
.kpi.empty b{font-size:14px;font-weight:400;color:var(--muted);letter-spacing:0}

.metric{display:flex;flex-direction:column;gap:1px}
.metric b{font-size:22px;font-weight:550;letter-spacing:-.01em;line-height:1.2;
          font-variant-numeric:tabular-nums}
.metric span{font-size:11px;color:var(--muted)}
.metric.empty b{color:var(--muted);font-weight:400;font-size:15px}

.banner{display:flex;gap:8px;align-items:flex-start;margin:0 0 12px;
        padding:8px 11px;border-radius:6px;font-size:12px;border:1px solid var(--line);
        background:var(--surface)}
.banner.warn{background:var(--warn-bg);border-color:#FDE68A;color:#78350F}
.banner.bad{background:var(--bad-bg);border-color:#FECACA;color:#7F1D1D}
.banner.info{background:var(--info-bg);border-color:#BFDBFE;color:#1E3A8A}
.banner b{font-weight:600}
.banner.hidden{display:none}
.banner .close{margin-left:auto;border:0;background:transparent;cursor:pointer;
               color:inherit;opacity:.6;font-size:14px;line-height:1}

.note{font-size:11.5px;color:var(--muted);line-height:1.55}
.note b{color:var(--text2);font-weight:550}
.note + .note{margin-top:6px}
.empty{padding:18px;text-align:center;color:var(--muted);font-size:12px;
       border:1px dashed var(--line);border-radius:8px;background:var(--surface2)}

.prov{display:inline-block;font-size:9.5px;letter-spacing:.06em;text-transform:uppercase;
      padding:1px 5px;border-radius:3px;border:1px solid var(--line);
      background:var(--surface2);color:var(--muted);white-space:nowrap}
.prov.obs{background:#F0F9FF;border-color:#BAE6FD;color:#075985}
.prov.cmp{background:#F5F3FF;border-color:#DDD6FE;color:#5B21B6}
.prov.rec{background:#FAFAF9;border-color:#E7E5E4;color:#57534E}
.prov.cfg{background:#F8FAFC;border-color:#E2E8F0;color:#475569}

/* ---------- tables ---------- */
.tbl{width:100%;border-collapse:collapse;font-size:12px}
.tbl th{position:sticky;top:0;z-index:1;background:var(--surface2);
        text-align:left;font-size:10.5px;letter-spacing:.05em;text-transform:uppercase;
        color:var(--muted);font-weight:600;padding:6px 10px;
        border-bottom:1px solid var(--line);white-space:nowrap}
.tbl td{padding:5px 10px;border-bottom:1px solid var(--line2);
        white-space:nowrap;vertical-align:top}
.tbl tr:last-child td{border-bottom:0}
.tbl tbody tr:hover td{background:#FCFCFB}
.tbl tr.sel td{background:#EEF2FF}
.tbl .num{text-align:right}
.tbl .wrap{white-space:normal}
.tbl .sub{color:var(--muted);font-size:11px}
.tbl .mono{font-family:var(--mono);font-size:11.5px}
.scroll{overflow:auto;min-height:0}
.scroll.y{max-height:360px}
.scroll.y-lg{max-height:520px}

.badge{display:inline-block;padding:1px 6px;border-radius:4px;font-size:10.5px;
       background:var(--surface2);color:var(--text2);border:1px solid var(--line);
       white-space:nowrap}
.badge.ok{background:var(--ok-bg);border-color:#BBF7D0;color:var(--ok)}
.badge.warn{background:var(--warn-bg);border-color:#FDE68A;color:var(--warn)}
.badge.bad{background:var(--bad-bg);border-color:#FECACA;color:var(--bad)}
.badge.info{background:var(--info-bg);border-color:#BFDBFE;color:var(--info)}
.badge.mute{color:var(--muted)}

.bars{display:flex;flex-direction:column;gap:9px}
.bar-row{display:grid;grid-template-columns:74px minmax(0,1fr) 104px;gap:10px;
         align-items:center;font-size:11.5px}
.bar-row .lbl{color:var(--text2)}
.bar-row .track{height:9px;background:var(--surface2);border:1px solid var(--line);
                border-radius:3px;overflow:hidden}
.bar-row .fill{height:100%;background:#475569}
.bar-row .fill.alt{background:#94A3B8}
.bar-row .val{text-align:right;font-variant-numeric:tabular-nums;color:var(--text)}

/* ---------- analyser ---------- */
.scope-grid{display:grid;grid-template-columns:minmax(0,1fr) 312px;gap:12px;
            flex:1;min-height:0}
@media (max-width:1100px){.scope-grid{grid-template-columns:minmax(0,1fr) 268px}}
.scope-wrap{position:relative;min-width:0;min-height:0;display:flex;
            background:#FFFFFF;border:1px solid var(--line);border-radius:8px;
            overflow:hidden}
.scope-wrap canvas{display:block;width:100%;height:100%;cursor:crosshair}
.scope-wrap .hint{position:absolute;left:10px;bottom:6px;color:#A8A29E;font-size:10.5px;
                  pointer-events:none;font-family:var(--mono)}
.rail{display:flex;flex-direction:column;gap:10px;min-height:0;overflow:auto}
.rail .panel{margin:0}
.rail .panel-b{font-size:11.5px}
.rail .kv{grid-template-columns:66px minmax(0,1fr);font-size:11.5px;gap:4px 8px}

.toolbar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:10px;
         flex:0 0 auto}
.readout{display:flex;gap:14px;margin-left:auto;color:var(--muted);font-size:11.5px;
         font-variant-numeric:tabular-nums;white-space:nowrap}
.readout b{color:var(--text);font-weight:550}

.dock{flex:0 0 auto;height:178px;margin-top:12px;display:flex;flex-direction:column;
      background:var(--surface);border:1px solid var(--line);border-radius:8px;
      min-height:0;overflow:hidden}
.dock .panel-h{padding:7px 12px}
.dock .scroll{flex:1}
.dock .tbl th{padding:4px 10px}
.dock .tbl td{padding:3px 10px}
.dock input[type=search]{height:24px;border:1px solid var(--line);border-radius:5px;
                         padding:0 8px;font-size:11.5px;background:var(--surface);
                         width:210px;outline:none}
.dock input[type=search]:focus{border-color:#A8A29E}
.chk{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;color:var(--text2)}

/* ---------- report ---------- */
.report{max-width:1040px;margin:0 auto;padding:28px 32px 64px}
.cover{border:1px solid var(--line);border-radius:10px;background:var(--surface);
       padding:26px 28px;margin-bottom:22px}
.cover .kicker{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;
               color:var(--muted);font-weight:600}
.cover h1{font-size:30px;line-height:1.16;letter-spacing:-.02em;font-weight:600;
          margin:8px 0 6px}
.cover .lede{color:var(--text2);font-size:13.5px;max-width:70ch}
.cover .meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:16px}
.report-nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:18px}
.toc{border:1px solid var(--line);border-radius:8px;background:var(--surface);
     padding:14px 18px;margin-bottom:22px}
.toc h2{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);
        font-weight:600;margin-bottom:8px}
.toc ul{margin:0;padding-left:0;list-style:none;columns:2;column-gap:28px}
.toc li{font-size:12px;margin:2px 0;break-inside:avoid}
.toc a{text-decoration:none}
.toc a:hover{text-decoration:underline}
.rsection{background:var(--surface);border:1px solid var(--line);border-radius:10px;
          padding:20px 24px;margin-bottom:18px}
.rsection > h2{font-size:18px;font-weight:600;letter-spacing:-.01em;margin-bottom:4px}
.rsection .num{color:var(--muted);font-weight:500;margin-right:8px}
.rsection .standfirst{color:var(--text2);font-size:12.5px;margin-bottom:14px;max-width:82ch}
.rsection h3{font-size:13px;font-weight:600;margin:16px 0 7px}
.rsection p{font-size:12.5px;line-height:1.65;color:var(--text2);margin:0 0 9px;max-width:84ch}
.rsection ul,.rsection ol{font-size:12.5px;line-height:1.65;color:var(--text2);
                          margin:0 0 10px;padding-left:20px}
.rsection li{margin:2px 0}
.rsection .panel{margin-top:10px}
/* The report is a document flow, not a viewport-height app: the embedded
   instrument needs a real height so its lanes and hint cannot collide. */
.rsection .scope-grid{flex:none;margin-top:6px}
.rsection .scope-wrap{height:420px}
.report .kpis{margin-bottom:0}
.doc-foot{border-top:1px solid var(--line);margin-top:26px;padding-top:12px;
          font-size:11px;color:var(--muted)}

/* ---------- responsive ---------- */
@media (max-width:1220px){
  .app{grid-template-columns:64px minmax(0,1fr)}
  .brand span,.nav .grp,.nav button .txt,.nav button .cnt,.side-foot{display:none}
  .brand b{font-size:9px;letter-spacing:.04em;writing-mode:vertical-rl;
           transform:rotate(180deg);padding:8px 0}
  .brand{padding:0}
  .side{padding:10px 8px;align-items:center}
  .nav button{justify-content:center;padding:8px}
  .nav button .ico{width:16px;height:16px;flex:0 0 16px}
  .top{padding:10px 14px}
  .sec{padding:12px 14px 20px}
  .scope-grid{grid-template-columns:minmax(0,1fr) 248px}
  .report{padding:18px 16px 48px}
  .toc ul{columns:1}
}
@media (max-width:980px){
  .app{grid-template-columns:56px minmax(0,1fr)}
  .scope-grid{grid-template-columns:minmax(0,1fr)}
  .rail{display:none}
  .top h1{font-size:18px}
  .readout{display:none}
  .dock{height:150px}
}
@media (max-height:780px){
  .top{padding:9px 16px}
  .top h1{font-size:19px}
  .sec{padding-top:12px}
  .dock{height:148px}
}

/* ---------- print ---------- */
@media print{
  @page{margin:14mm}
  body{background:#fff;font-size:10pt}
  .app{display:block;height:auto}
  .side,.report-nav,.no-print{display:none !important}
  .main{display:block}
  .sec{display:block !important;overflow:visible;padding:0}
  .report{max-width:none;padding:0}
  .cover,.toc,.rsection,.panel{break-inside:avoid;box-shadow:none}
  .rsection{border:0;padding:0;margin:0 0 14pt}
  .scope-wrap,.dock{display:none !important}
  tr,.kpi,.kpi-row{break-inside:avoid}
  h2,h3{break-after:avoid}
  a{color:inherit;text-decoration:none}
  .doc-foot{break-before:avoid}
}
"""
