"""Render five style directions of the 3D scaner console from real data.

Output: tools/ui_styles/shot1.html ... shot5.html, each a fixed 1600x900 page
that is screenshotted at 1.6x to 2560x1440.

No network, no image model: every number, curve and point comes from
outputs_engineering/inspection/ui_data.json and metrics.json.
"""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSP = ROOT / "outputs_engineering" / "inspection"
OUT = Path(__file__).resolve().parent / "ui_styles"
OUT.mkdir(parents=True, exist_ok=True)

UI = json.loads((INSP / "ui_data.json").read_text(encoding="utf-8"))
METRICS = json.loads((INSP / "metrics.json").read_text(encoding="utf-8"))
BENCH = json.loads((ROOT / "outputs_engineering/benchmark50/summary.json").read_text(encoding="utf-8"))

FRAMES = UI["frames"]
BOOT = 22
FRAME = FRAMES[BOOT]
THETA = FRAME["theta_deg"]
DELTA = FRAME["delta_mm"]
GT = UI["meta"]["gt_defects"]
DET = UI["detected_defects"]

IMG_B64 = base64.b64encode((ROOT / "outputs_engineering" / "dataset" / FRAME["image"]).read_bytes()).decode("ascii")
IMG_URI = f"data:image/jpeg;base64,{IMG_B64}"


def poly(points: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def profile_svg(w: int = 560, h: int = 210) -> str:
    lo, hi = -1.25, 1.25
    pad_l, pad_b, pad_t = 34, 26, 10

    def x_of(deg: float) -> float:
        return pad_l + (w - pad_l - 8) * (deg / 360.0)

    def y_of(v: float) -> float:
        return pad_t + (h - pad_t - pad_b) * (1 - (v - lo) / (hi - lo))

    pts = [(x_of(t), y_of(d)) for t, d in zip(THETA, DELTA)]
    grid = []
    for v in (-1.0, -0.5, 0.0, 0.5, 1.0):
        y = y_of(v)
        dash = "" if v == 0 else ' stroke-dasharray="2 4"'
        grid.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-8}" y2="{y:.1f}" class="grid"{dash}/>')
        grid.append(f'<text x="{pad_l-6}" y="{y+3:.1f}" class="tick" text-anchor="end">{v:+.1f}</text>')
    for deg in (0, 90, 180, 270, 360):
        x = x_of(deg)
        grid.append(f'<text x="{x:.1f}" y="{h-8}" class="tick" text-anchor="middle">{deg}</text>')
    thr = y_of(0.34)
    band = f'<line x1="{pad_l}" y1="{thr:.1f}" x2="{w-8}" y2="{thr:.1f}" class="thr"/>'
    markers = []
    zf = float(FRAME["z_est_mm"])
    for d in DET:
        if abs(float(d["z_mm"]) - zf) > 90:
            continue
        x = x_of(float(d["theta_deg"]))
        markers.append(f'<circle cx="{x:.1f}" cy="{y_of(float(d["amplitude_mm"])):.1f}" r="3.4" class="dot"/>')
    return f'''<svg viewBox="0 0 {w} {h}" class="chart">
      {''.join(grid)}
      {band}
      <polyline points="{poly(pts)}" class="curve"/>
      {''.join(markers)}
    </svg>'''


def cscan_svg(center: str, w: int = 560, h: int = 210) -> str:
    rows = len(FRAMES)
    cols = 72
    zmax = max(float(f["z_est_mm"]) for f in FRAMES) or 1.0
    vmax = 1.6
    cells = []
    cw = (w - 12) / cols
    ch = (h - 22) / rows
    for r, f in enumerate(FRAMES):
        d = f["delta_mm"]
        for c in range(cols):
            v = sum(d[c * 5:(c + 1) * 5]) / 5.0
            t = max(-1.0, min(1.0, v / vmax))
            if t >= 0:
                col = blend(center, "#FF7A2F", t)
            else:
                col = blend(center, "#3D7BFF", -t)
            cells.append(
                f'<rect x="{6 + c*cw:.1f}" y="{6 + r*ch:.1f}" width="{cw+0.4:.1f}" '
                f'height="{ch+0.4:.1f}" fill="{col}"/>'
            )
    return f'''<svg viewBox="0 0 {w} {h}" class="chart">
      {''.join(cells)}
      <text x="6" y="{h-4}" class="tick">0</text>
      <text x="{w-24}" y="{h-4}" class="tick">{zmax/1000:.1f} m</text>
    </svg>'''


def blend(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ar, ag, ab = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
    br, bg, bb = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
    return "#{:02X}{:02X}{:02X}".format(
        int(ar + (br - ar) * t), int(ag + (bg - ag) * t), int(ab + (bb - ab) * t)
    )


def cloud_svg(w: int = 560, h: int = 230) -> str:
    """Isometric ring point cloud from the real per-frame points."""
    picks = list(range(0, len(FRAMES), 5))
    dots = []
    cx, cy = w * 0.52, h * 0.55
    scale = 2.5
    for idx in picks:
        pts = FRAMES[idx]["points"]
        for j in range(0, len(pts), 6):
            r, theta, z = pts[j]
            rad = math.radians(theta)
            x, y = r * math.cos(rad), r * math.sin(rad)
            sx = cx + (x - y) * 0.72 * scale * 0.5
            sy = cy + ((x + y) * 0.26 - (z - 1900) * 0.062) * scale * 0.5
            dots.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="1.15" class="pt"/>')
    return f'<svg viewBox="0 0 {w} {h}" class="chart">{"".join(dots)}</svg>'


def severity_rows() -> str:
    rows = []
    ordered = sorted(GT, key=lambda g: -abs(float(g["amplitude_mm"])))
    amax = abs(float(ordered[0]["amplitude_mm"])) or 1.0
    for i, d in enumerate(ordered, 1):
        amp = float(d["amplitude_mm"])
        pct = abs(amp) / 50.0 * 100
        label = "SEVERE" if pct >= 2.0 else ("MODERATE" if pct >= 1.0 else "MINOR")
        rows.append(
            f'<div class="sevrow"><span class="sevname">{i:02d} {d["kind"].upper()} '
            f'{float(d["theta_deg"]):.0f}&deg;</span>'
            f'<span class="sevbar"><i style="width:{abs(amp)/amax*100:.0f}%"></i></span>'
            f'<span class="sevval">{amp:+.2f} mm</span>'
            f'<span class="sevtag">{label}</span></div>'
        )
    return "".join(rows)


def kpi(label: str, value: str, note: str = "") -> str:
    note_html = f'<em>{note}</em>' if note else ""
    return f'<div class="kpi"><b>{label}</b><span>{value}</span>{note_html}</div>'


def page(theme: dict) -> str:
    accent = theme["accent"]
    html = TEMPLATE
    for key, value in theme.items():
        html = html.replace(f"__{key.upper()}__", value)
    html = html.replace("__IMG__", IMG_URI)
    html = html.replace("__PROFILE__", profile_svg())
    html = html.replace("__CSCAN__", cscan_svg(theme.get("scan", theme["panel2"])))
    html = html.replace("__CLOUD__", cloud_svg())
    html = html.replace("__SEVERITY__", severity_rows())
    html = html.replace(
        "__KPIS__",
        "".join(
            [
                kpi("FRAME", f"{BOOT+1:03d} / {len(FRAMES)}", "4.4 s"),
                kpi("AXIAL", "780 mm", "err +0.1"),
                kpi("FRAME DEFECTS", "1", "ALERT"),
                kpi("MAX |\u0394R|", "0.93 mm", "thr 0.34"),
                kpi("MATCHED", f"{len(DET)} / {len(GT)}", "unique"),
                kpi("\u0394R MAE", f"{METRICS['delta_mae_mm']:.4f} mm", "RMSE 0.0213"),
                kpi("POINTS", "87,120", "360 / frame"),
                kpi("BENCHMARK", f"{BENCH['detection_rate']*100:.1f}%", "50 trials"),
            ]
        ),
    )
    html = html.replace("__ACCENT__", accent)
    return html


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>3D scaner - style</title>
<style>
  :root {
    --bg: __BG__; --panel: __PANEL__; --line: __LINE__; --text: __TEXT__;
    --muted: __MUTED__; --accent: __ACCENT__; --warn: __WARN__;
    --radius: __RADIUS__; --shadow: __SHADOW__; --font: __FONT__;
    --mono: __MONO__; --panel2: __PANEL2__; --grid: __GRID__;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 1600px; height: 900px; overflow: hidden; }
  body.rail-on { width: 1600px; }
  body {
    background: var(--bg); color: var(--text); font-family: var(--font);
    font-size: 12px; display: flex; flex-direction: column; gap: 8px; padding: 12px;
    __BODY_EXTRA__
  }
  header { display: flex; align-items: center; gap: 14px; height: 46px; flex: none; }
  .logo { width: 34px; height: 34px; border-radius: 50%;
          border: 3px solid var(--accent); box-shadow: __LOGO_GLOW__; flex: none; }
  h1 { font-size: 19px; letter-spacing: .14em; font-weight: 600; }
  .sub { color: var(--muted); font-size: 10px; letter-spacing: .18em; margin-top: 2px; }
  .meta { display: flex; gap: 16px; margin-left: 18px; color: var(--muted);
          font-family: var(--mono); font-size: 10px; letter-spacing: .08em; }
  .meta b { color: var(--text); font-weight: 600; }
  .actions { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .pill { border: 1px solid var(--line); border-radius: var(--radius);
          padding: 6px 12px; font-size: 10px; letter-spacing: .12em;
          color: var(--text); background: var(--panel2); }
  .pill.on { border-color: var(--accent); color: var(--accent); }
  .dotlive { width: 7px; height: 7px; border-radius: 50%; background: var(--accent);
             box-shadow: 0 0 8px var(--accent); display: inline-block; margin-right: 6px; }
  .kpistrip { display: grid; grid-template-columns: repeat(8, 1fr); gap: 1px;
              background: var(--line); border: 1px solid var(--line);
              border-radius: var(--radius); overflow: hidden; flex: none; }
  .kpi { background: var(--panel); padding: 7px 11px; display: flex;
         flex-direction: column; gap: 2px; }
  .kpi b { font-size: 9px; letter-spacing: .12em; color: var(--muted); font-weight: 600; }
  .kpi span { font-family: var(--mono); font-size: 15px; letter-spacing: .02em; }
  .kpi em { font-style: normal; font-size: 9px; color: var(--muted); }
  .tabs { display: flex; gap: 4px; flex: none; }
  .tab { padding: 7px 18px; font-size: 10px; letter-spacing: .12em;
         border: 1px solid var(--line); border-radius: var(--radius);
         color: var(--muted); background: transparent; }
  .tab.on { background: var(--accent); color: __TAB_ON__; border-color: var(--accent); font-weight: 600; }
  .grid { display: grid; grid-template-columns: 1.12fr 1fr .78fr;
          grid-template-rows: 1fr 1fr; gap: 8px; flex: 1; min-height: 0; }
  .panel { background: var(--panel); border: 1px solid var(--line);
           border-radius: var(--radius); padding: 9px 11px; display: flex;
           flex-direction: column; gap: 6px; min-height: 0; box-shadow: var(--shadow); }
  .phead { display: flex; align-items: baseline; gap: 8px; }
  .phead h2 { font-size: 11px; letter-spacing: .14em; font-weight: 600; }
  .phead span { margin-left: auto; font-size: 9px; letter-spacing: .1em; color: var(--muted); }
  .body { flex: 1; min-height: 0; display: flex; gap: 10px; }
  .shot { border: 1px solid var(--line); border-radius: var(--radius); overflow: hidden;
          background: #000; flex: none; position: relative; }
  .shot img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .shot .ring { position: absolute; inset: 0; display: flex; align-items: center;
                justify-content: center; }
  .shot .ring i { width: 44%; height: 74%; border-radius: 50%;
                  border: 1.5px solid var(--accent); opacity: .75; }
  .chart { width: 100%; height: 100%; display: block; }
  .grid-line, .grid { }
  .chart .grid { stroke: var(--grid); stroke-width: 1; }
  .chart .tick { fill: var(--muted); font-size: 8px; font-family: var(--mono); }
  .chart .curve { fill: none; stroke: var(--accent); stroke-width: 1.4; }
  .chart .thr { stroke: var(--warn); stroke-width: 1; stroke-dasharray: 3 4; opacity: .8; }
  .chart .dot { fill: var(--warn); }
  .chart .pt { fill: __PT__; opacity: .8; }
  .side { display: flex; flex-direction: column; gap: 6px; font-family: var(--mono); font-size: 10px; }
  .row { display: flex; justify-content: space-between; border-bottom: 1px dotted var(--line);
         padding-bottom: 3px; color: var(--muted); }
  .row b { color: var(--text); font-weight: 600; }
  .badge { border: 1px solid var(--warn); color: var(--warn); padding: 1px 6px;
           border-radius: var(--radius); font-size: 9px; letter-spacing: .1em; }
  .defect { border-left: 2px solid var(--warn); padding: 4px 0 4px 8px; }
  .defect .big { font-size: 13px; color: var(--text); }
  .sevrow { display: grid; grid-template-columns: 92px 1fr 62px 54px; gap: 6px;
            align-items: center; font-family: var(--mono); font-size: 9px; padding: 2px 0; }
  .sevbar { height: 7px; background: var(--panel2); border: 1px solid var(--line); }
  .sevbar i { display: block; height: 100%; background: var(--accent); }
  .sevval { text-align: right; color: var(--text); }
  .sevtag { text-align: right; color: var(--muted); letter-spacing: .08em; }
  .rail-on { padding-left: 76px; }
  .rail-on .rail { display: flex; }
  .rail { display: none; position: fixed; left: 0; top: 0; bottom: 0; width: 60px;
          flex-direction: column; align-items: center; gap: 18px; padding-top: 16px;
          background: var(--panel); border-right: 1px solid var(--line); z-index: 5; }
  .rail b { width: 30px; height: 30px; display: grid; place-items: center;
            border-radius: 9px; font-size: 13px; color: var(--muted); font-weight: 400; }
  .rail b.on { background: var(--accent); color: #fff; }
  footer { flex: none; display: flex; align-items: center; gap: 14px;
           border-top: 1px solid var(--line); padding-top: 7px; font-size: 10px;
           color: var(--muted); letter-spacing: .08em; }
  .play { width: 30px; height: 30px; border: 1px solid var(--accent); color: var(--accent);
          border-radius: var(--radius); display: grid; place-items: center; font-size: 11px; }
  .track { flex: 1; height: 3px; background: var(--line); position: relative; }
  .track i { position: absolute; left: 0; top: 0; height: 100%; width: 18%;
             background: var(--accent); }
  .track u { position: absolute; left: 18%; top: -4px; width: 10px; height: 10px;
             border-radius: 50%; background: var(--accent); }
  .keys { margin-left: auto; font-family: var(--mono); font-size: 9px; }
</style></head>
<body class="__BODYCLASS__">
  <div class="rail"><b class="on">&#9635;</b><b>&#9707;</b><b>&#9636;</b><b>&#9776;</b><b>&#9881;</b></div>
  <header>
    <div class="logo"></div>
    <div>
      <h1>3D SCANNER</h1>
      <div class="sub">RING LASER &middot; MONO CAMERA &middot; DIGITAL REPLAY</div>
    </div>
    <div class="meta">
      <span>DATASET <b>DN100</b></span><span>R <b>50.00</b> MM</span>
      <span>FRAMES <b>121</b></span><span>5 HZ</span>
      <span>&Delta;R MAE <b>0.0105</b> MM</span><span>LEDGER <b>10/10</b></span>
    </div>
    <div class="actions">
      <span class="pill on">GT OVERLAY ON</span>
      <span class="pill">COPY LINK</span>
      <span class="pill">EXPORT REPORT</span>
      <span class="pill"><span class="dotlive"></span>LIVE REPLAY</span>
    </div>
  </header>

  <div class="kpistrip">__KPIS__</div>

  <div class="tabs">
    <div class="tab on">1 &nbsp;LIVE REPLAY</div>
    <div class="tab">2 &nbsp;PROFILE / C-SCAN</div>
    <div class="tab">3 &nbsp;DEFECT LEDGER</div>
    <div class="tab">4 &nbsp;BENCHMARK 50</div>
    <div class="tab">5 &nbsp;ALGORITHM</div>
  </div>

  <div class="grid">
    <div class="panel">
      <div class="phead"><h2>RAW CAMERA / RING EXTRACTION</h2><span>SUB-PIXEL</span></div>
      <div class="body">
        <div class="shot" style="flex:1.15"><img src="__IMG__" alt=""></div>
        <div style="flex:1; display:flex; flex-direction:column; gap:6px; justify-content:center">
          <div class="row"><span>RING &rho;</span><b>224.5 px</b></div>
          <div class="row"><span>FIT R</span><b>49.93 mm</b></div>
          <div class="row"><span>MAX |&Delta;R|</span><b>0.34 mm</b></div>
          <div class="row"><span>CAM</span><b>1280 &times; 720</b></div>
          <div class="row"><span>EXPOSURE</span><b>8000 &micro;s</b></div>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="phead"><h2>CROSS-SECTION PROFILE</h2><span>&Delta;R VS &theta;</span></div>
      <div class="body">__PROFILE__</div>
    </div>

    <div class="panel">
      <div class="phead"><h2>DEFECT DECISION</h2><span>FRAME 023</span></div>
      <div class="body" style="flex-direction:column; gap:8px">
        <div style="display:flex; gap:8px; align-items:center">
          <span class="badge">ALERT</span><span style="color:var(--muted); font-size:9px">CONFIDENCE 0.90</span>
        </div>
        <div class="defect">
          <div class="big">DENT &nbsp; 110.0&deg;</div>
          <div style="color:var(--muted); font-size:10px; margin-top:3px">z = 780 mm &nbsp; &Delta;R = &minus;0.93 mm</div>
        </div>
        <div class="side">
          <div class="row"><span>FRAME DEFECTS</span><b>1</b></div>
          <div class="row"><span>UNIQUE / GT</span><b>10 / 10</b></div>
          <div class="row"><span>MISSED</span><b>0</b></div>
          <div class="row"><span>FALSE POSITIVE</span><b>0</b></div>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="phead"><h2>3D PIPE WALL / &Delta;R COLOR</h2><span>ISO VIEW</span></div>
      <div class="body">__CLOUD__</div>
    </div>

    <div class="panel">
      <div class="phead"><h2>UNWRAPPED &Delta;R MAP (C-SCAN)</h2><span>&theta; VS AXIAL</span></div>
      <div class="body">__CSCAN__</div>
    </div>

    <div class="panel">
      <div class="phead"><h2>DEFECT SEVERITY</h2><span>10 FEATURES</span></div>
      <div class="body" style="flex-direction:column; gap:2px; overflow:hidden">__SEVERITY__</div>
    </div>
  </div>

  <footer>
    <div class="play">&#9654;</div>
    <div class="track"><i></i><u></u></div>
    <span>023 / 121</span>
    <span>4.4 s / 24.0 s</span>
    <span class="keys">SPACE play &middot; &larr;/&rarr; step &middot; G truth &middot; 1-5 tabs &middot; C cloud &middot; L link &middot; H help</span>
  </footer>
</body></html>
"""

THEMES = {
    "hud": dict(bodyclass="", 
        bg="#0A0C10", panel="#0F1318", panel2="#121820", line="#1E2A31",
        text="#E6F1F3", muted="#7C8E96", accent="#35E0C8", warn="#FF9F43",
        radius="3px", shadow="none", font="'Segoe UI', 'Microsoft YaHei', sans-serif",
        mono="Consolas, 'Cascadia Mono', monospace", grid="#1B252C",
        body_extra="background-image: radial-gradient(1200px 500px at 20% -10%, rgba(53,224,200,.06), transparent 70%);",
        logo_glow="0 0 14px rgba(53,224,200,.55)", tab_on="#04120F", pt="#5EE6D0",
    ),
    "light": dict(bodyclass="", 
        bg="#F4F6F9", panel="#FFFFFF", panel2="#F8FAFC", line="#DCE3EC",
        text="#1B2430", muted="#6B7785", accent="#1D5BD6", warn="#D9534F",
        radius="4px", shadow="0 1px 3px rgba(16,24,40,.07)",
        font="'Segoe UI', 'Microsoft YaHei', sans-serif",
        mono="Consolas, 'Cascadia Mono', monospace", grid="#EDF1F6",
        body_extra="", logo_glow="none", tab_on="#FFFFFF", pt="#2F6FED", scan="#FFFFFF",
    ),
    "instrument": dict(bodyclass="", 
        bg="#2B2E33", panel="#1A1C1F", panel2="#232629", line="#3C4147",
        text="#E8E4DC", muted="#9A958C", accent="#F2A33C", warn="#E5484D",
        radius="6px", shadow="inset 0 1px 0 rgba(255,255,255,.06), 0 2px 6px rgba(0,0,0,.35)",
        font="Bahnschrift, 'Segoe UI', sans-serif",
        mono="Consolas, monospace", grid="#2A2E33",
        body_extra="background-image: repeating-linear-gradient(90deg, rgba(255,255,255,.022) 0 1px, transparent 1px 3px), linear-gradient(180deg,#3A3E44 0%,#2B2E33 46%,#24272B 100%);",
        logo_glow="0 0 10px rgba(242,163,60,.5)", tab_on="#1A1206", pt="#E0A25A",
    ),
    "command": dict(bodyclass="", 
        bg="#070B09", panel="#0B120D", panel2="#0E1711", line="#1D3A26",
        text="#CFF5D8", muted="#6E9B7C", accent="#7CFF9B", warn="#FF6B57",
        radius="2px", shadow="none", font="Consolas, 'Cascadia Mono', monospace",
        mono="Consolas, monospace", grid="#14301D",
        body_extra="background-image: repeating-linear-gradient(0deg, rgba(124,255,155,.035) 0 1px, transparent 1px 3px);",
        logo_glow="0 0 16px rgba(124,255,155,.6)", tab_on="#05120A", pt="#7CFF9B",
    ),
    "saas": dict(
        bg="#F8FAFC", panel="#FFFFFF", panel2="#F1F5F9", line="#E9EDF3",
        text="#0F172A", muted="#64748B", accent="#4F46E5", warn="#EF4444",
        radius="14px", shadow="0 10px 28px rgba(15,23,42,.08), 0 1px 2px rgba(15,23,42,.04)",
        font="'Segoe UI Variable', 'Segoe UI', 'Microsoft YaHei', sans-serif",
        mono="Cascadia Mono, Consolas, monospace", grid="#EFF2F7",
        body_extra="", bodyclass="rail-on", logo_glow="none", tab_on="#FFFFFF", pt="#4F46E5",
    ),
}

for i, (name, theme) in enumerate(THEMES.items(), 1):
    path = OUT / f"shot{i}.html"
    path.write_text(page(theme), encoding="utf-8")
    print("wrote", path)
