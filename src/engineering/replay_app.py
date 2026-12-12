# -*- coding: utf-8 -*-
"""3D scaner - professional replay / analysis console for the ring-laser dataset.

Five workspaces share one global timeline:

    LIVE REPLAY   raw camera + ring overlay, cumulative 3D cloud, raw sensors
    PROFILE       cross-section radius vs angle, local defect zoom, unwrapped C-scan
    DEFECT LEDGER detected clusters matched against ground truth with errors
    BENCHMARK 50  50 randomised pipes / 150 defects, error statistics
    ALGORITHM     pipeline description, calibration, sensor inventory, limits

Run with:
    .venv-open3d\\Scripts\\python.exe src\\engineering\\replay_app.py
or:
    run_replay.bat
"""
from __future__ import annotations

import base64
import csv
import io
import json
import math
import sys
from pathlib import Path
from urllib.parse import parse_qs

import numpy as np

from dash import ALL, Dash, Input, Output, Patch, State, ctx, dcc, html, no_update
import plotly
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from flask import abort, send_file

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    ROOT = Path(sys._MEIPASS)
else:
    ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs_engineering"
DATASET = OUT / "dataset"
INSP = OUT / "inspection"
UI_PATH = INSP / "ui_data.json"
METRICS_PATH = INSP / "metrics.json"
BENCH = OUT / "benchmark50"
if not UI_PATH.exists():
    raise SystemExit(f"missing {UI_PATH}; run run_engineering.py first")

UI = json.loads(UI_PATH.read_text(encoding="utf-8"))
METRICS = json.loads(METRICS_PATH.read_text(encoding="utf-8")) if METRICS_PATH.exists() else {}
FRAMES = UI["frames"]
N = len(FRAMES)
META = UI["meta"]
CAM = META["camera"]
CX, CY = CAM["cx"], CAM["cy"]
PIPE = META["pipe"]
CONE = META["cone"]
IMU = UI["imu_series"]
ODOM = UI["odom_series"]
GT = META["gt_defects"]
DET = UI["detected_defects"]

# instrument-panel palette (graphite chassis / amber accent)
COL_BG = "#1A1C1F"
COL_PANEL = "#1A1C1F"
COL_LINE = "#3C4147"
COL_GRID = "rgba(255,255,255,0.10)"
COL_TEXT = "#E8E4DC"
COL_MUTED = "#9A958C"
COL_TEAL = "#F2A33C"
COL_ORANGE = "#FFB454"
COL_RED = "#E5484D"
COL_BLUE = "#6FA8FF"
COL_STEP = "#D8CFC0"
KIND_COLORS = {"bump": COL_ORANGE, "dent": COL_BLUE, "step": COL_STEP}

THR_MM = 0.34          # detection threshold used by inspection.detect_defects
VMAX_MM = 1.6          # colour saturation of the d_r colour map
HEAT_VMAX = 0.7        # c-scan saturates earlier so single-frame defects read
DIVERGING = [[0.0, "#7FB4FF"], [0.25, "#3E5A80"], [0.50, "#34383E"],
             [0.75, "#7A5320"], [1.0, "#FFC061"]]
BOOT_FRAME = 22

# ---------------------------------------------------------------------------
# Pre-computed arrays (every per-frame figure is built from these)
# ---------------------------------------------------------------------------
THETA = np.asarray([f["theta_deg"] for f in FRAMES], dtype=float)          # (N, 360)
DELTA = np.asarray([f["delta_mm"] for f in FRAMES], dtype=float)           # (N, 360)
RHO = np.asarray([f["rho_px"] for f in FRAMES], dtype=float)               # (N, 360)
POINTS = np.asarray([f["points"] for f in FRAMES], dtype=float)            # (N, 360, 3)
R_MEAS = np.hypot(POINTS[:, :, 0], POINTS[:, :, 1])                        # (N, 360)
BASE = R_MEAS - DELTA                                                      # Fourier baseline
Z_EST = np.asarray([f["z_est_mm"] for f in FRAMES], dtype=float)
Z_TRUE = np.asarray([f["z_true_mm"] for f in FRAMES], dtype=float)
T_S = np.asarray([f["t_s"] for f in FRAMES], dtype=float)
THETA_RAD = np.deg2rad(THETA)


def _smoothstep(x, edge0, edge1):
    x = np.clip((x - edge0) / max(edge1 - edge0, 1e-9), 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _pipe_radius(theta, z, pipe):
    """Analytic ground-truth inner radius [mm]; mirrors pipe_scene.radius_at."""
    theta = np.asarray(theta, dtype=float)
    z = np.asarray(z, dtype=float)
    r = np.full(np.broadcast(theta, z).shape, float(pipe["radius_mm"]))
    r = r + pipe["ovality_mm"] * np.cos(2.0 * theta + pipe["ovality_phase_rad"])
    for d in pipe["defects"]:
        t0 = math.radians(d["theta_deg"])
        dt = np.arctan2(np.sin(theta - t0), np.cos(theta - t0))
        if d["kind"] in ("bump", "dent"):
            st = math.radians(max(d["sigma_theta_deg"], 0.5))
            sz = max(d["sigma_z_mm"], 0.5)
            r = r + d["amplitude_mm"] * np.exp(
                -0.5 * (dt / st) ** 2 - 0.5 * ((z - d["z_mm"]) / sz) ** 2)
        elif d["kind"] == "step":
            half = math.radians(max(d["width_deg"], 1.0)) / 2.0
            angular = _smoothstep(dt, -half - math.radians(2.0), -half) * (
                1.0 - _smoothstep(dt, half, half + math.radians(2.0)))
            axial = _smoothstep(z, d["z_mm"] - 8.0, d["z_mm"] - 3.0) * (
                1.0 - _smoothstep(z, d["z_mm"] + 3.0, d["z_mm"] + 8.0))
            r = r + d["amplitude_mm"] * angular * axial
    return r


GT_R = np.asarray([_pipe_radius(THETA_RAD[i], Z_TRUE[i], PIPE) for i in range(N)])
GT_DELTA = GT_R - BASE


def _rgb(delta, vmax=VMAX_MM):
    """Continuous d_r -> rgb() strings: blue dents, neutral zero, orange bumps."""
    t = np.clip(np.asarray(delta, dtype=float) / max(vmax, 1e-6), -1.0, 1.0)
    c = np.empty((len(t), 3), dtype=float)
    c[:] = (0.62, 0.60, 0.55)
    neg = t < 0
    f = -t[neg]
    c[neg, 0] = 0.62 + (0.22 - 0.62) * f
    c[neg, 1] = 0.60 + (0.52 - 0.60) * f
    c[neg, 2] = 0.55 + (1.00 - 0.55) * f
    pos = t > 0
    g = t[pos]
    c[pos, 0] = 0.62 + (1.00 - 0.62) * g
    c[pos, 1] = 0.60 + (0.58 - 0.60) * g
    c[pos, 2] = 0.55 + (0.26 - 0.55) * g
    rgb = np.clip(c * 255, 0, 255).astype(int)
    return ["rgb(%d,%d,%d)" % (r, g, b) for r, g, b in rgb]


def _ang_diff(a, b):
    """Signed smallest circular difference a-b in degrees."""
    return (float(a) - float(b) + 180.0) % 360.0 - 180.0


def _frame_of_z(z_mm):
    return int(np.argmin(np.abs(Z_EST - float(z_mm))))


# ---------------------------------------------------------------------------
# Detected clusters vs ground truth
# ---------------------------------------------------------------------------
def _build_ledger():
    rows, used = [], set()
    for gi, g in enumerate(GT):
        best = None
        for di, d in enumerate(DET):
            if di in used:
                continue
            dth = abs(_ang_diff(d["theta_deg"], g["theta_deg"]))
            dz = abs(d["z_mm"] - g["z_mm"])
            if dth <= 12.0 and dz <= 120.0:
                score = dth + dz / 20.0
                if best is None or score < best[0]:
                    best = (score, di)
        if best is None:
            rows.append(dict(gid="GT-%02d" % (gi + 1), det_id="-", kind=g["kind"],
                             th_gt=g["theta_deg"], z_gt=g["z_mm"], amp_gt=g["amplitude_mm"],
                             th_det=None, z_det=None, amp_det=None, dth=None, damp=None,
                             conf=None, frames=0, status="MISSED",
                             frame=_frame_of_z(g["z_mm"])))
            continue
        di = best[1]
        used.add(di)
        d = DET[di]
        status = "MATCH" if d["kind"] == g["kind"] else "TYPE MISMATCH"
        rows.append(dict(gid="GT-%02d" % (gi + 1), det_id=d.get("id", "DET-%02d" % (di + 1)),
                         kind=g["kind"], th_gt=g["theta_deg"], z_gt=g["z_mm"],
                         amp_gt=g["amplitude_mm"], th_det=d["theta_deg"], z_det=d["z_mm"],
                         amp_det=d["amplitude_mm"],
                         dth=_ang_diff(d["theta_deg"], g["theta_deg"]),
                         damp=d["amplitude_mm"] - g["amplitude_mm"],
                         conf=d.get("confidence"), frames=d.get("frame_count", 0),
                         status=status, frame=_frame_of_z(d["z_mm"])))
    for di, d in enumerate(DET):
        if di in used:
            continue
        rows.append(dict(gid="-", det_id=d.get("id", "DET-%02d" % (di + 1)), kind=d["kind"],
                         th_gt=None, z_gt=None, amp_gt=None, th_det=d["theta_deg"],
                         z_det=d["z_mm"], amp_det=d["amplitude_mm"], dth=None, damp=None,
                         conf=d.get("confidence"), frames=d.get("frame_count", 0),
                         status="FALSE POSITIVE", frame=_frame_of_z(d["z_mm"])))
    for k, row in enumerate(rows):
        row["idx"] = k
    return rows


LEDGER = _build_ledger()
LEDGER_MATCH = [r for r in LEDGER if r["status"] == "MATCH"]
LEDGER_STATS = dict(
    gt=len(GT), det=len(DET), matched=len(LEDGER_MATCH),
    missed=sum(1 for r in LEDGER if r["status"] == "MISSED"),
    false_positive=sum(1 for r in LEDGER if r["status"] == "FALSE POSITIVE"),
    th_mae=(float(np.mean([abs(r["dth"]) for r in LEDGER_MATCH])) if LEDGER_MATCH else 0.0),
    amp_mae=(float(np.mean([abs(r["damp"]) for r in LEDGER_MATCH])) if LEDGER_MATCH else 0.0),
    amp_max=(float(np.max([abs(r["damp"]) for r in LEDGER_MATCH])) if LEDGER_MATCH else 0.0),
)

# ---------------------------------------------------------------------------
# Benchmark (50 randomised pipes)
# ---------------------------------------------------------------------------
BENCH_SUMMARY, BENCH_ROWS, BENCH_CASES = {}, [], []
if (BENCH / "summary.json").exists():
    BENCH_SUMMARY = json.loads((BENCH / "summary.json").read_text(encoding="utf-8"))
if (BENCH / "trials.json").exists():
    for trial in json.loads((BENCH / "trials.json").read_text(encoding="utf-8")):
        BENCH_ROWS.extend(trial["rows"])
if (BENCH / "cases").is_dir():
    BENCH_CASES = sorted((BENCH / "cases").glob("*.jpg"))
BENCH_DET = [r for r in BENCH_ROWS if r.get("detected")]
BENCH_MISSED = [r for r in BENCH_ROWS if not r.get("detected")]


# ---------------------------------------------------------------------------
# Small building blocks
# ---------------------------------------------------------------------------
def _panel(title, subtitle, graph_id, cls="", extra=None, config=None, graph_figure=None):
    head = html.Div([
        html.Div(title, className="panel-title"),
        html.Div(subtitle, className="panel-sub"),
    ], className="panel-head")
    body = [head]
    if extra:
        body.append(html.Div(extra, className="panel-tools"))
    graph_kwargs = {"id": graph_id, "className": "panel-graph", "style": {"height": "100%"},
                    "config": config or {"displayModeBar": False, "responsive": True}}
    if graph_figure is not None:
        graph_kwargs["figure"] = graph_figure
    body.append(dcc.Graph(**graph_kwargs))
    return html.Div(body, className=f"panel {cls}")


def _html_panel(title, subtitle, body_id, cls=""):
    return html.Div([
        html.Div([
            html.Div(title, className="panel-title"),
            html.Div(subtitle, className="panel-sub"),
        ], className="panel-head"),
        html.Div(id=body_id, className="panel-body"),
    ], className=f"panel {cls}")


def _static_panel(title, subtitle, figure, cls="", extra=None):
    """Panel whose figure is rendered once at layout build time (no callback)."""
    body = [html.Div([
        html.Div(title, className="panel-title"),
        html.Div(subtitle, className="panel-sub"),
    ], className="panel-head")]
    if extra:
        body.append(html.Div(extra, className="panel-tools"))
    body.append(dcc.Graph(figure=figure, className="panel-graph",
                          style={"height": "100%"},
                          config={"displayModeBar": False, "responsive": True}))
    return html.Div(body, className=f"panel {cls}")


def _spec_table(rows):
    return html.Table([
        html.Tbody([html.Tr([html.Td(k, className="spec-k"), html.Td(v, className="spec-v")])
                    for k, v in rows])
    ], className="spec-table")


def _data_table(cols, rows, row_cls=None):
    head = html.Thead(html.Tr([html.Th(c) for c in cols]))
    body = []
    for k, r in enumerate(rows):
        cells = [html.Td(v) for v in r]
        body.append(html.Tr(cells, className=(row_cls(k) if row_cls else None)))
    return html.Table([head, html.Tbody(body)], className="grid")


def _fmt(v, spec="%.2f", dash="-"):
    return dash if v is None else spec % v


# Severity grading used by the profile workspace and the exported report.
# The metric is feature amplitude as a percentage of the nominal pipe radius,
# which is scale-free and therefore comparable between DN100 and larger pipes.
SEV_LEVELS = ((2.0, "SEVERE", 3), (1.0, "MODERATE", 2), (0.0, "MINOR", 1))


def severity(amp_mm):
    pct = abs(float(amp_mm)) / float(PIPE["radius_mm"]) * 100.0
    for floor, label, level in SEV_LEVELS:
        if pct >= floor:
            return label, level, pct
    return "MINOR", 1, pct


SEV_STATS = {"severe": 0, "moderate": 0, "minor": 0}
for _g in GT:
    SEV_STATS[severity(_g["amplitude_mm"])[0].lower()] += 1


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------
def camera_figure(i, show_gt=True):
    f = FRAMES[i]
    jpg = (DATASET / f["image"]).read_bytes()
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
    theta = np.deg2rad(THETA[i])
    rho = RHO[i]
    u = CX + rho * np.cos(theta)
    v = CY + rho * np.sin(theta)
    fig = make_subplots(rows=1, cols=2, column_widths=[0.545, 0.455],
                        horizontal_spacing=0.07)
    fig.add_trace(go.Image(source=data_uri, hoverinfo="skip"), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=u, y=v, mode="lines", line=dict(color=COL_TEAL, width=1.0),
        name="EXTRACTED RING", hoverinfo="skip"), row=1, col=1)
    for d in f["detections"]:
        th = math.radians(d["theta_deg"])
        k = int(np.argmin(np.abs(THETA[i] - d["theta_deg"])))
        px, py = CX + rho[k] * math.cos(th), CY + rho[k] * math.sin(th)
        positive = d["amplitude_mm"] >= 0
        fig.add_trace(go.Scatter(
            x=[px], y=[py], mode="markers",
            marker=dict(size=9, color=COL_ORANGE if positive else COL_BLUE,
                        line=dict(color="white", width=1)),
            showlegend=False, hoverinfo="text",
            hovertext=f"{d['kind']} θ={d['theta_deg']:.1f}°  Δr={d['amplitude_mm']:+.2f} mm"),
            row=1, col=1)
    if show_gt:
        for g in GT:
            if abs(g["z_mm"] - f["z_true_mm"]) > 60.0:
                continue
            th = math.radians(g["theta_deg"])
            k = int(np.argmin(np.abs(THETA[i] - g["theta_deg"])))
            px, py = CX + rho[k] * math.cos(th), CY + rho[k] * math.sin(th)
            fig.add_trace(go.Scatter(
                x=[px], y=[py], mode="markers",
                marker=dict(size=15, color="rgba(0,0,0,0)", symbol="circle-open",
                            line=dict(color="white", width=1.1)),
                showlegend=False, hoverinfo="text",
                hovertext=f"GT {g['kind']} θ={g['theta_deg']:.1f}° "
                          f"Δr={g['amplitude_mm']:+.2f} mm z={g['z_mm']:.0f} mm"),
                row=1, col=1)
    # right column: the extracted radial error against angle for this frame
    half = max(0.55, min(2.4, float(np.max(np.abs(DELTA[i]))) * 1.28 + 0.1))
    fig.add_trace(go.Scatter(
        x=THETA[i], y=DELTA[i], mode="lines", line=dict(color=COL_TEAL, width=1.1),
        name="Δr", hovertemplate="θ %{x:.0f}°<br>Δr %{y:+.3f} mm<extra></extra>"),
        row=1, col=2)
    for d in f["detections"]:
        k = int(np.argmin(np.abs(THETA[i] - d["theta_deg"])))
        fig.add_trace(go.Scatter(
            x=[THETA[i][k]], y=[DELTA[i][k]], mode="markers",
            marker=dict(size=6, color=COL_ORANGE if d["amplitude_mm"] >= 0 else COL_BLUE,
                        line=dict(color="white", width=1)),
            showlegend=False, hoverinfo="skip"), row=1, col=2)
    for sign, col in ((1.0, COL_ORANGE), (-1.0, COL_BLUE)):
        fig.add_hline(y=sign * THR_MM, line=dict(color=col, width=0.9, dash="dot"),
                      row=1, col=2)
    fig.update_xaxes(visible=False, range=[0, CAM["width"]], fixedrange=True, row=1, col=1)
    fig.update_yaxes(visible=False, range=[CAM["height"], 0], fixedrange=True, row=1, col=1)
    fig.update_xaxes(row=1, col=2, range=[0, 360], tickvals=[0, 90, 180, 270, 360],
                     title_text="θ / deg", title_font=dict(size=8),
                     gridcolor=COL_GRID, zeroline=False, tickfont=dict(size=8))
    fig.update_yaxes(row=1, col=2, range=[-half, half], title_text="Δr / mm",
                     title_font=dict(size=8), gridcolor=COL_GRID, zeroline=True,
                     zerolinecolor=COL_LINE, tickfont=dict(size=8))
    fig.update_layout(
        margin=dict(l=2, r=4, t=4, b=18), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", showlegend=False,
        uirevision=f"cam-{i}-{int(bool(show_gt))}",
    )
    return fig


def cloud_figure(i, show_gt=True, mode="cumulative"):
    if mode == "current":
        lo = i
    elif mode == "window":
        lo = max(0, i - 23)
    else:
        lo = 0
    count = i - lo + 1
    per_frame = max(40, min(POINTS.shape[1], 9000 // count))
    xs, ys, zs, ds = [], [], [], []
    for j in range(lo, i + 1):
        step = max(1, POINTS.shape[1] // per_frame)
        p = POINTS[j][::step]
        xs.append(p[:, 0])
        ys.append(p[:, 1])
        zs.append(p[:, 2])
        ds.append(DELTA[j][::step])
    xs = np.concatenate(xs)
    ys = np.concatenate(ys)
    zs = np.concatenate(zs)
    ds = np.concatenate(ds)
    fig = go.Figure()
    fig.add_trace(go.Scatter3d(
        x=xs, y=ys, z=zs, mode="markers",
        marker=dict(size=1.7, color=_rgb(ds), opacity=0.95),
        name="WALL POINTS", hoverinfo="skip",
    ))
    for d in FRAMES[i]["detections"]:
        th = math.radians(d["theta_deg"])
        rr = PIPE["radius_mm"] + d["amplitude_mm"]
        fig.add_trace(go.Scatter3d(
            x=[rr * math.cos(th)], y=[rr * math.sin(th)], z=[FRAMES[i]["z_est_mm"]],
            mode="markers+text",
            marker=dict(size=5, color=COL_ORANGE if d["amplitude_mm"] >= 0 else COL_BLUE,
                        symbol="diamond", line=dict(color="white", width=1)),
            text=[d["kind"]], textposition="top center",
            textfont=dict(color="white", size=9), showlegend=False,
            hovertext=f"{d['kind']} {d['amplitude_mm']:+.2f} mm @ {d['z_mm']:.0f} mm",
            hoverinfo="text",
        ))
    if show_gt:
        for g in GT:
            if abs(g["z_mm"] - FRAMES[i]["z_true_mm"]) > 60.0:
                continue
            th = math.radians(g["theta_deg"])
            rr = PIPE["radius_mm"] + g["amplitude_mm"]
            fig.add_trace(go.Scatter3d(
                x=[rr * math.cos(th)], y=[rr * math.sin(th)], z=[g["z_mm"]],
                mode="markers", marker=dict(size=7, color="rgba(0,0,0,0)", symbol="circle-open",
                                            line=dict(color=COL_STEP, width=1.5)),
                showlegend=False, hoverinfo="text",
                hovertext=f"GT {g['kind']} {g['amplitude_mm']:+.2f} mm @ {g['z_mm']:.0f} mm"))
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        paper_bgcolor=COL_BG, plot_bgcolor=COL_BG,
        scene=dict(
            bgcolor=COL_BG,
            xaxis=dict(title=dict(text="X / mm", font=dict(color=COL_MUTED, size=10)),
                       gridcolor=COL_GRID, zeroline=False, showbackground=False,
                       tickfont=dict(color=COL_MUTED, size=9)),
            yaxis=dict(title=dict(text="Y / mm", font=dict(color=COL_MUTED, size=10)),
                       gridcolor=COL_GRID, zeroline=False, showbackground=False,
                       tickfont=dict(color=COL_MUTED, size=9)),
            zaxis=dict(title=dict(text="Z / mm", font=dict(color=COL_MUTED, size=10)),
                       gridcolor=COL_GRID, zeroline=False, showbackground=False,
                       tickfont=dict(color=COL_MUTED, size=9)),
            aspectmode="manual",
            aspectratio=dict(x=1.0, y=1.0, z=2.6),
            camera=dict(projection=dict(type="orthographic"), eye=dict(x=1.6, y=1.6, z=2.0)),
        ),
        showlegend=False, uirevision=f"cloud-{mode}-{int(bool(show_gt))}",
    )
    return fig


def signal_figure(i):
    t = T_S[i]
    imu_t = np.asarray(IMU["t_s"], dtype=float)
    sel = imu_t <= t + 1e-9
    odom_t = np.asarray(ODOM["t_s"], dtype=float)
    osel = odom_t <= t + 1e-9
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.10,
                        row_heights=[0.55, 0.45])
    for key, color in [("ax", COL_ORANGE), ("ay", COL_TEAL), ("az", COL_BLUE)]:
        fig.add_trace(go.Scatter(x=imu_t[sel], y=np.asarray(IMU[key])[sel],
                                 mode="lines", name=key, line=dict(color=color, width=1.3)),
                      row=1, col=1)
    fig.add_trace(go.Scatter(x=odom_t[osel], y=np.asarray(ODOM["vx_mps"])[osel],
                             mode="lines", name="vx", line=dict(color=COL_TEAL, width=1.3)),
                  row=2, col=1)
    fig.add_trace(go.Scatter(x=odom_t[osel], y=np.asarray(ODOM["left_vel_mps"])[osel],
                             mode="lines", name="LEFT WHEEL",
                             line=dict(color=COL_ORANGE, width=1.0, dash="dot")),
                  row=2, col=1)
    fig.add_trace(go.Scatter(x=odom_t[osel], y=np.asarray(ODOM["right_vel_mps"])[osel],
                             mode="lines", name="RIGHT WHEEL",
                             line=dict(color=COL_BLUE, width=1.0, dash="dot")),
                  row=2, col=1)
    fig.add_vline(x=t, line=dict(color="white", width=0.8, dash="dash"))
    fig.update_layout(
        margin=dict(l=38, r=8, t=24, b=24), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=COL_MUTED, size=9),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0,
                    font=dict(size=8, color=COL_MUTED)),
        hovermode="x unified", uirevision="signals",
    )
    for r in (1, 2):
        fig.update_xaxes(row=r, col=1, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
        fig.update_yaxes(row=r, col=1, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="accel / m·s⁻²", row=1, col=1)
    fig.update_yaxes(title_text="wheel / m·s⁻¹", row=2, col=1)
    fig.update_xaxes(title_text="time / s", row=2, col=1)
    return fig


def profile_figure(i, show_gt=True):
    """Cross-section: measured radius, Fourier baseline and truth against angle."""
    th = np.append(THETA[i], 360.0)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        row_heights=[0.55, 0.45])
    fig.add_trace(go.Scatter(x=th, y=np.append(R_MEAS[i], R_MEAS[i][0]), mode="lines",
                             name="MEASURED r", line=dict(color=COL_TEAL, width=1.6)),
                  row=1, col=1)
    fig.add_trace(go.Scatter(x=th, y=np.append(BASE[i], BASE[i][0]), mode="lines",
                             name="FOURIER BASELINE",
                             line=dict(color=COL_MUTED, width=1.2, dash="dash")),
                  row=1, col=1)
    if show_gt:
        fig.add_trace(go.Scatter(x=th, y=np.append(GT_R[i], GT_R[i][0]), mode="lines",
                                 name="GROUND TRUTH r",
                                 line=dict(color=COL_ORANGE, width=1.1, dash="dot")),
                      row=1, col=1)
    fig.add_trace(go.Scatter(x=th, y=np.append(DELTA[i], DELTA[i][0]), mode="lines",
                             name="Δr MEASURED", line=dict(color=COL_TEAL, width=1.4)),
                  row=2, col=1)
    if show_gt:
        fig.add_trace(go.Scatter(x=th, y=np.append(GT_DELTA[i], GT_DELTA[i][0]), mode="lines",
                                 name="Δr TRUTH", line=dict(color=COL_ORANGE, width=1.1, dash="dot")),
                      row=2, col=1)
    for sgn in (1, -1):
        fig.add_hline(y=sgn * THR_MM, line=dict(color=COL_RED, width=0.8, dash="dash"),
                      row=2, col=1)
    for d in FRAMES[i]["detections"]:
        fig.add_trace(go.Scatter(
            x=[d["theta_deg"]], y=[d["amplitude_mm"]], mode="markers",
            marker=dict(size=9, symbol="diamond", color=COL_ORANGE if d["amplitude_mm"] >= 0 else COL_BLUE,
                        line=dict(color="white", width=1)),
            showlegend=False, hoverinfo="text",
            hovertext=f"{d['kind']} {d['amplitude_mm']:+.2f} mm"), row=2, col=1)
    fig.update_layout(
        margin=dict(l=46, r=10, t=26, b=30), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
        legend=dict(orientation="h", y=1.10, x=0, font=dict(size=8, color=COL_MUTED)),
        hovermode="x unified", uirevision=f"profile-{int(bool(show_gt))}",
    )
    for r in (1, 2):
        fig.update_xaxes(row=r, col=1, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
        fig.update_yaxes(row=r, col=1, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="radius / mm", row=1, col=1)
    fig.update_yaxes(title_text="Δr / mm", row=2, col=1)
    fig.update_xaxes(title_text="circumferential angle / deg", row=2, col=1)
    return fig


def _zoom_target(i):
    dets = FRAMES[i]["detections"]
    if dets:
        d = max(dets, key=lambda x: abs(x["amplitude_mm"]))
        return d["theta_deg"], "%s %+.2f mm @ %.1f°" % (d["kind"].upper(), d["amplitude_mm"], d["theta_deg"])
    near = [g for g in GT if abs(g["z_mm"] - Z_TRUE[i]) <= 90.0]
    if near:
        g = near[0]
        return g["theta_deg"], "NO DETECTION · GT %s %+.2f mm" % (g["kind"].upper(), g["amplitude_mm"])
    k = int(np.argmax(np.abs(DELTA[i])))
    return float(THETA[i][k]), "NO DEFECT NEARBY"


def zoom_figure(i, show_gt=True):
    """Local +-45 deg window around the strongest feature of the frame."""
    target, caption = _zoom_target(i)
    d = ((THETA[i] - target + 180.0) % 360.0) - 180.0
    mask = np.abs(d) <= 45.0
    order = np.argsort(d[mask])
    x = d[mask][order]
    y = DELTA[i][mask][order]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=y, mode="lines+markers", name="Δr MEASURED",
                             line=dict(color=COL_TEAL, width=1.6), marker=dict(size=4)))
    if show_gt:
        yg = GT_DELTA[i][mask][order]
        fig.add_trace(go.Scatter(x=x, y=yg, mode="lines", name="Δr TRUTH",
                                 line=dict(color=COL_ORANGE, width=1.2, dash="dot")))
    for sgn in (1, -1):
        fig.add_hline(y=sgn * THR_MM, line=dict(color=COL_RED, width=0.8, dash="dash"))
    fig.add_vline(x=0.0, line=dict(color="white", width=0.8, dash="dash"))
    fig.update_layout(
        margin=dict(l=46, r=10, t=26, b=32), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
        legend=dict(orientation="h", y=1.12, x=0, font=dict(size=8, color=COL_MUTED)),
        title=dict(text=caption, font=dict(size=10, color=COL_TEXT), x=0.01, y=0.98),
        hovermode="x unified", uirevision=f"zoom-{int(bool(show_gt))}",
    )
    fig.update_xaxes(title_text="angle offset from feature / deg", gridcolor=COL_GRID,
                     zeroline=False, tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="Δr / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    return fig


def heatmap_figure(i=BOOT_FRAME):
    """Static unwrapped C-scan: theta (y) against axial position (x)."""
    fig = go.Figure(go.Heatmap(
        x=Z_EST, y=THETA[0], z=DELTA.T, colorscale=DIVERGING, zmid=0.0,
        zmin=-HEAT_VMAX, zmax=HEAT_VMAX, hoverongaps=False,
        colorbar=dict(title=dict(text="Δr / mm", font=dict(size=9, color=COL_MUTED)),
                      tickfont=dict(size=8, color=COL_MUTED), thickness=10, len=0.92,
                      outlinecolor=COL_LINE, outlinewidth=1),
        hovertemplate="z %{x:.0f} mm<br>θ %{y:.0f}°<br>Δr %{z:+.3f} mm<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=[d["z_mm"] for d in DET], y=[d["theta_deg"] for d in DET],
        mode="markers", name="DETECTED",
        marker=dict(size=9, symbol="diamond", color=[KIND_COLORS.get(d["kind"], COL_TEXT) for d in DET],
                    line=dict(color="white", width=1)),
        text=["%s %+.2f mm" % (d["kind"], d["amplitude_mm"]) for d in DET],
        hoverinfo="text"))
    fig.add_trace(go.Scatter(
        x=[g["z_mm"] for g in GT], y=[g["theta_deg"] for g in GT],
        mode="markers", name="GROUND TRUTH",
        marker=dict(size=15, symbol="circle-open", color="rgba(0,0,0,0)",
                    line=dict(color="white", width=1.2)),
        text=["GT %s %+.2f mm" % (g["kind"], g["amplitude_mm"]) for g in GT],
        hoverinfo="text"))
    z0 = float(Z_EST[i])
    fig.update_layout(
        margin=dict(l=40, r=10, t=24, b=32), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(size=8, color=COL_MUTED)),
        shapes=[dict(type="line", xref="x", yref="paper", x0=z0, x1=z0, y0=0, y1=1,
                     line=dict(color=COL_LINE, width=1.1, dash="dash"))],
    )
    fig.update_xaxes(title_text="axial position z / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="θ / deg", gridcolor=COL_GRID,
                     zeroline=False, tickfont=dict(size=8, color=COL_MUTED))
    return fig


def heatmap_cursor(i):
    """Patch that only moves the C-scan cursor - keeps the payload tiny."""
    patch = Patch()
    z = float(Z_EST[i])
    patch["layout"]["shapes"] = [dict(type="line", xref="x", yref="paper", x0=z, x1=z,
                                      y0=0, y1=1,
                                      line=dict(color=COL_LINE, width=1.1, dash="dash"))]
    return patch


def trend_figure():
    """Static axial trend: per-frame peak wall loss + confirmed detections."""
    peak = np.max(np.abs(DELTA), axis=1)
    top = float(np.max(peak)) * 1.14 + 0.05
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=Z_EST, y=peak, mode="lines", name="max |Δr| per frame",
        line=dict(color=COL_TEAL, width=1.4),
        hovertemplate="z %{x:.0f} mm<br>max|Δr| %{y:.3f} mm<extra></extra>"))
    matched = [r for r in LEDGER if r.get("det_id") not in (None, "-")]
    if matched:
        fig.add_trace(go.Scatter(
            x=[r["z_det"] for r in matched],
            y=[float(peak[max(0, min(int(r["frame"]), N - 1))]) for r in matched],
            mode="markers", name="detected cluster",
            marker=dict(size=8, symbol="diamond",
                        color=[KIND_COLORS.get(r["kind"], COL_TEXT) for r in matched],
                        line=dict(color="white", width=1)),
            text=["%s %+.2f mm" % (r["kind"], r["amp_det"]) for r in matched],
            hoverinfo="text"))
    fig.add_trace(go.Scatter(
        x=[g["z_mm"] for g in GT], y=[top * 0.97] * len(GT),
        mode="markers", name="ground truth", marker=dict(
            size=8, symbol="triangle-down", color="rgba(0,0,0,0)",
            line=dict(color="white", width=1.2)),
        text=["GT %s %+.2f mm" % (g["kind"], g["amplitude_mm"]) for g in GT],
        hoverinfo="text"))
    fig.add_hline(y=THR_MM, line=dict(color=COL_ORANGE, width=1, dash="dot"))
    fig.update_layout(
        margin=dict(l=44, r=8, t=26, b=28), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=8),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(size=8, color=COL_MUTED)),
        yaxis=dict(range=[0, top], gridcolor=COL_GRID, zeroline=False,
                   tickfont=dict(size=8, color=COL_MUTED)),
        xaxis=dict(gridcolor=COL_GRID, zeroline=False,
                   tickfont=dict(size=8, color=COL_MUTED)))
    fig.update_xaxes(title_text="axial position z / mm", title_font=dict(size=8))
    fig.update_yaxes(title_text="max |Δr| / mm", title_font=dict(size=8))
    return fig


def severity_figure():
    """Static ranking of ground-truth features by amplitude / radius."""
    rows = sorted(GT, key=lambda g: -abs(g["amplitude_mm"]))
    labels, pct, colors, texts = [], [], [], []
    for k, g in enumerate(rows):
        label, level, p = severity(g["amplitude_mm"])
        labels.append("#%02d %s %.0f°" % (k + 1, g["kind"].upper(), g["theta_deg"]))
        pct.append(p)
        colors.append({3: COL_RED, 2: COL_ORANGE, 1: COL_MUTED}[level])
        texts.append("%s %.2f%%" % (label, p))
    fig = go.Figure(go.Bar(
        x=pct, y=labels, orientation="h", marker=dict(color=colors,
                                                      line=dict(color="#000", width=1)),
        text=texts, textposition="outside", textfont=dict(color=COL_TEXT, size=8),
        hovertemplate="%{y}<br>%{x:.2f} %% of radius<extra></extra>"))
    fig.update_layout(
        margin=dict(l=8, r=58, t=8, b=24), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=8),
        showlegend=False, bargap=0.34,
        xaxis=dict(range=[0, max(pct) * 1.42], gridcolor=COL_GRID, zeroline=True,
                   zerolinecolor=COL_LINE, zerolinewidth=1,
                   tickfont=dict(size=8, color=COL_MUTED), ticksuffix="%"),
        yaxis=dict(tickfont=dict(size=8, color=COL_TEXT), autorange="reversed",
                   automargin=True, ticklabelposition="outside", ticks=""))
    return fig


TREND_FIG = trend_figure()
SEV_FIG = severity_figure()


# ---------------------------------------------------------------------------
# Self-contained HTML report (plotly.js inlined, no network access needed)
# ---------------------------------------------------------------------------
REPORT_CSS = """
*{box-sizing:border-box}body{margin:0;background:#000;color:#fff;
font-family:'Segoe UI','Microsoft YaHei',Arial,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:26px 28px 40px}
h1{font-size:22px;letter-spacing:.6px;margin:0}
.sub{color:#9a958c;font-size:10px;letter-spacing:1.4px;text-transform:uppercase;margin-top:6px}
.rule{border-top:1px solid #fff;margin:16px 0 0}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;border-bottom:1px solid #fff}
.card{border-left:1px solid #fff;padding:10px 14px}
.card:first-child{border-left:0;padding-left:0}
.k{color:#9a958c;font-size:8px;letter-spacing:1.4px;text-transform:uppercase}
.v{font-family:Consolas,'Courier New',monospace;font-size:18px;font-weight:700;margin-top:4px}
.n{color:#9a958c;font-size:8px;margin-top:2px}
section{margin-top:26px}
h2{font-size:11px;letter-spacing:1.6px;text-transform:uppercase;margin:0 0 8px;
border-bottom:1px solid #fff;padding-bottom:6px}
table{width:100%;border-collapse:collapse;font-size:10px}
th{color:#9a958c;font-size:8px;letter-spacing:1.1px;text-transform:uppercase;
text-align:left;padding:4px 6px;border-bottom:1px solid #fff;white-space:nowrap}
td{padding:4px 6px;border-bottom:1px solid rgba(255,255,255,.12);
font-family:Consolas,'Courier New',monospace;white-space:nowrap}
.sev{font-weight:700}.sev-3{color:#e5484d}.sev-2{color:#ffb454}.sev-1{color:#9a958c}
footer{margin-top:30px;color:#9a958c;font-size:9px;line-height:1.6;
border-top:1px solid #fff;padding-top:10px}
"""

_PLOTLY_JS = None


def _plotly_js():
    global _PLOTLY_JS
    if _PLOTLY_JS is None:
        path = Path(plotly.__file__).resolve().parent / "package_data" / "plotly.min.js"
        _PLOTLY_JS = path.read_text(encoding="utf-8")
    return _PLOTLY_JS


def _fig_html(fig):
    return fig.to_html(full_html=False, include_plotlyjs=False,
                       config={"displayModeBar": False, "responsive": True})


def build_report_html():
    from datetime import datetime

    cards = [
        ("DATASET", "DN100 · %.1f mm" % PIPE["radius_mm"],
         "%d frames · %d points" % (N, METRICS.get("point_count", 0))),
        ("Δr ACCURACY", "%.4f mm" % METRICS.get("delta_mae_mm", 0.0),
         "RMSE %.4f mm" % METRICS.get("delta_rmse_mm", 0.0)),
        ("DEFECT LEDGER", "%d / %d" % (LEDGER_STATS["matched"], LEDGER_STATS["gt"]),
         "matched · %d missed · %d false pos" % (LEDGER_STATS["missed"],
                                                 LEDGER_STATS["false_positive"])),
        ("BENCHMARK 50", "%.1f %%" % (BENCH_SUMMARY.get("detection_rate", 0) * 100),
         "%d trials · %d defects" % (BENCH_SUMMARY.get("trials", 0),
                                     BENCH_SUMMARY.get("defect_instances", 0))),
    ]
    card_html = "".join(
        '<div class="card"><div class="k">%s</div><div class="v">%s</div>'
        '<div class="n">%s</div></div>' % c for c in cards)

    rows = []
    for r in sorted(GT, key=lambda g: -abs(g["amplitude_mm"])):
        label, level, p = severity(r["amplitude_mm"])
        rows.append("<tr><td>%s</td><td>%.1f°</td><td>%.0f</td><td>%+.2f</td>"
                    "<td>%.2f%%</td><td class=\"sev sev-%d\">%s</td></tr>"
                    % (r["kind"].upper(), r["theta_deg"], r["z_mm"],
                       r["amplitude_mm"], p, level, label))
    gt_table = ("<table><thead><tr><th>kind</th><th>θ</th><th>z / mm</th>"
                "<th>amplitude / mm</th><th>of radius</th><th>severity</th></tr></thead>"
                "<tbody>%s</tbody></table>" % "".join(rows))

    led = []
    for r in LEDGER:
        led.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                   "<td>%s</td><td>%s</td></tr>"
                   % (r["gid"], r["kind"].upper(), _fmt(r["th_gt"], "%.1f°"),
                      _fmt(r["z_gt"], "%.0f"), _fmt(r["amp_gt"], "%+.2f"),
                      r["status"], _fmt(r["damp"], "%+.3f")))
    led_table = ("<table><thead><tr><th>gt</th><th>kind</th><th>θ gt</th>"
                 "<th>z gt</th><th>amp gt</th><th>status</th><th>Δamp</th></tr></thead>"
                 "<tbody>%s</tbody></table>" % "".join(led))

    bench = BENCH_SUMMARY
    bench_table = (
        "<table><thead><tr><th>trials</th><th>defects</th><th>3/3 correct</th>"
        "<th>detected</th><th>detection rate</th><th>amp MAE</th><th>angle MAE</th>"
        "</tr></thead><tbody><tr><td>%d</td><td>%d</td><td>%d</td><td>%d</td>"
        "<td>%.1f%%</td><td>%.3f mm</td><td>%.2f°</td></tr></tbody></table>"
        % (bench.get("trials", 0), bench.get("defect_instances", 0),
           bench.get("all_three_correct", 0), bench.get("detected", 0),
           bench.get("detection_rate", 0) * 100, bench.get("amplitude_mae_mm", 0),
           bench.get("angle_mae_deg", 0)))

    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>3D scaner · inspection report</title><style>%s</style></head><body>'
        '<div class="wrap"><h1>3D scaner · RING LASER INSPECTION REPORT</h1>'
        '<div class="sub">%s · %d frames · generated %s</div>'
        '<div class="rule"></div><div class="grid">%s</div>'
        '<section><h2>Wall map · unwrapped C-scan</h2>%s</section>'
        '<section><h2>Cross-section profile · frame %03d</h2>%s</section>'
        '<section><h2>Axial wall-loss trend</h2>%s</section>'
        '<section><h2>Defect severity ranking</h2>%s</section>'
        '<section><h2>Ground-truth feature set</h2>%s</section>'
        '<section><h2>Detection ledger</h2>%s</section>'
        '<section><h2>Randomised benchmark · 50 pipes</h2>%s</section>'
        '<footer>Generated by 3D scaner v1.4 · offline self-contained report · '
        'plotly.js inlined, no network access required.<br>'
        'Ring-laser triangulation onto a 45° cone mirror · Fourier order-2 baseline · '
        'defect threshold %.2f mm · severity graded as |amplitude| / radius.</footer>'
        '</div><script>%s</script></body></html>'
        % (REPORT_CSS,
           "DN100 cast-iron · R %.1f mm · %.0f mm long" % (PIPE["radius_mm"], PIPE["length_mm"]),
           N, datetime.now().strftime("%Y-%m-%d %H:%M"),
           card_html,
           _fig_html(heatmap_figure(BOOT_FRAME)),
           BOOT_FRAME + 1, _fig_html(profile_figure(BOOT_FRAME, True)),
           _fig_html(TREND_FIG), _fig_html(SEV_FIG),
           gt_table, led_table, bench_table, THR_MM,
           _plotly_js()))


_REPORT_CACHE = []


def report_html():
    if not _REPORT_CACHE:
        _REPORT_CACHE.append(build_report_html())
    return _REPORT_CACHE[0]


# ---------------------------------------------------------------------------
# HTML fragments
# ---------------------------------------------------------------------------
def sensor_html(i):
    f = FRAMES[i]
    imu, odom = f["imu"], f["odom"]
    dt_imu = (f["stamp_ns"] - imu["stamp_ns"]) / 1e6
    dt_odom = (f["stamp_ns"] - odom["stamp_ns"]) / 1e6
    return html.Div([
        html.Div([
            html.Span("CAM", className="tag"),
            html.Span(f"{f['stamp_ns']/1e9:.3f} s", className="mono"),
            html.Span(f"z {f['z_est_mm']:.1f} mm", className="mono muted"),
            html.Span(f"err {f['z_est_mm']-f['z_true_mm']:+.1f} mm", className="mono muted"),
        ], className="sensor-row"),
        html.Div([
            html.Span("RING", className="tag"),
            html.Span(f"ρ̄ {np.mean(RHO[i]):.1f} px", className="mono"),
            html.Span(f"r̄ {np.mean(R_MEAS[i]):.2f} mm", className="mono"),
            html.Span(f"max|Δr| {np.max(np.abs(DELTA[i])):.2f} mm", className="mono"),
        ], className="sensor-row"),
        html.Div([
            html.Span("IMU", className="tag"),
            html.Span(f"ax {imu['ax']:+.2f}", className="mono"),
            html.Span(f"ay {imu['ay']:+.2f}", className="mono"),
            html.Span(f"az {imu['az']:+.2f}", className="mono"),
            html.Span(f"Δt {dt_imu:+.1f} ms", className="mono muted"),
        ], className="sensor-row"),
        html.Div([
            html.Span("GYRO", className="tag"),
            html.Span(f"gx {imu['gx']:+.3f}", className="mono"),
            html.Span(f"gy {imu['gy']:+.3f}", className="mono"),
            html.Span(f"gz {imu['gz']:+.3f}", className="mono"),
        ], className="sensor-row"),
        html.Div([
            html.Span("ODOM", className="tag"),
            html.Span(f"L {odom['left_ticks']}", className="mono"),
            html.Span(f"R {odom['right_ticks']}", className="mono"),
            html.Span(f"v {odom['vx_mps']:.3f} m/s", className="mono"),
            html.Span(f"Δt {dt_odom:+.1f} ms", className="mono muted"),
        ], className="sensor-row"),
        html.Div([
            html.Span("DIST", className="tag"),
            html.Span(f"{odom['distance_m']:.3f} m", className="mono"),
            html.Span(f"yaw {math.degrees(odom['yaw_rad']):+.2f}°", className="mono"),
            html.Span(f"wz {odom['wz_radps']:+.4f}", className="mono muted"),
        ], className="sensor-row"),
    ], className="sensor-box")


def defect_html(i):
    f = FRAMES[i]
    items = []
    for d in f["detections"]:
        positive = d["amplitude_mm"] >= 0
        items.append(html.Div([
            html.Span("●", style={"color": COL_ORANGE if positive else COL_BLUE}),
            html.Span(d["kind"], className="defect-kind"),
            html.Span(f"{d['theta_deg']:.1f}° / {d['z_mm']:.0f} mm", className="mono"),
            html.Span(f"{d['amplitude_mm']:+.2f} mm", className="mono strong",
                      style={"color": COL_ORANGE if positive else COL_BLUE}),
            html.Span(f"{d['confidence']*100:.0f}%", className="mono muted"),
        ], className="defect-row"))
    if not items:
        items = [html.Div("NO DEFECT IN THIS FRAME", className="empty")]
    return html.Div([
        html.Div([
            html.Span("FRAME DECISION", className="tag"),
            html.Span("ALERT" if f["detections"] else "PASS",
                      className="badge " + ("alert" if f["detections"] else "pass")),
        ], className="defect-head"),
        html.Div(items, className="defect-list"),
        html.Div([
            html.Span(f"CUMULATIVE UNIQUE DEFECTS  {len(DET)}", className="muted small"),
            html.Span(f"GT  {len(GT)}", className="muted small"),
        ], className="defect-foot"),
    ])


def kpi_html(i):
    f = FRAMES[i]
    amps = [abs(d["amplitude_mm"]) for d in f["detections"]] or [0.0]
    return [
        html.Div([html.Span("FRAME", className="kpi-label"),
                  html.Span(f"{i+1:03d} / {N:03d}", className="kpi-value"),
                  html.Span(f"{f['t_s']:.1f} s", className="kpi-note")], className="kpi"),
        html.Div([html.Span("AXIAL", className="kpi-label"),
                  html.Span(f"{f['z_est_mm']:.0f} mm", className="kpi-value"),
                  html.Span(f"err {f['z_est_mm']-f['z_true_mm']:+.1f} mm", className="kpi-note")],
                 className="kpi"),
        html.Div([html.Span("FRAME DEFECTS", className="kpi-label"),
                  html.Span(f"{len(f['detections'])}", className="kpi-value " +
                            ("warn" if f["detections"] else "ok")),
                  html.Span("ALERT" if f["detections"] else "PASS", className="kpi-note")],
                 className="kpi"),
        html.Div([html.Span("MAX |Δr|", className="kpi-label"),
                  html.Span(f"{max(amps):.2f} mm", className="kpi-value"),
                  html.Span(f"thr {THR_MM:.2f} mm", className="kpi-note")], className="kpi"),
        html.Div([html.Span("UNIQUE / GT", className="kpi-label"),
                  html.Span(f"{len(DET)} / {len(GT)}", className="kpi-value"),
                  html.Span(f"matched {LEDGER_STATS['matched']}", className="kpi-note")],
                 className="kpi"),
        html.Div([html.Span("Δr MAE", className="kpi-label"),
                  html.Span(f"{METRICS.get('delta_mae_mm', 0.0):.4f} mm", className="kpi-value"),
                  html.Span(f"RMSE {METRICS.get('delta_rmse_mm', 0.0):.4f} mm", className="kpi-note")],
                 className="kpi"),
        html.Div([html.Span("POINTS", className="kpi-label"),
                  html.Span(f"{METRICS.get('point_count', 0):,}", className="kpi-value"),
                  html.Span(f"{N} frames · {POINTS.shape[1]}/frame", className="kpi-note")],
                 className="kpi"),
        html.Div([html.Span("SENSORS", className="kpi-label"),
                  html.Span("5 / 200 / 50 Hz", className="kpi-value small"),
                  html.Span("CAM · IMU · ODOM", className="kpi-note")], className="kpi"),
    ]


def legend_html():
    return html.Div([
        html.Div(className="legend-bar"),
        html.Div([
            html.Span(f"{-VMAX_MM:+.1f} mm"),
            html.Span("dent"),
            html.Span("0"),
            html.Span("bump"),
            html.Span(f"{VMAX_MM:+.1f} mm"),
        ], className="legend-row"),
    ], className="legend")


def ledger_table():
    cols = ["GT", "KIND", "θ GT", "z GT", "AMP GT", "DET", "θ DET", "z DET", "AMP DET",
            "Δθ", "ΔAMP", "CONF", "FR", "STATUS", ""]
    rows = []
    for r in LEDGER:
        rows.append([
            r["gid"], r["kind"].upper(),
            _fmt(r["th_gt"], "%.1f°"), _fmt(r["z_gt"], "%.0f"), _fmt(r["amp_gt"], "%+.2f"),
            r["det_id"], _fmt(r["th_det"], "%.1f°"), _fmt(r["z_det"], "%.0f"),
            _fmt(r["amp_det"], "%+.2f"), _fmt(r["dth"], "%+.2f°"), _fmt(r["damp"], "%+.3f"),
            _fmt(r["conf"], "%.2f"), str(r["frames"]),
            html.Span(r["status"], className="status " + r["status"].lower().replace(" ", "-")),
            html.Button("VIEW", id={"type": "jump", "index": r["idx"]}, n_clicks=0,
                        className="mini-btn"),
        ])
    return _data_table(cols, rows)


def bench_trials_table(kind="all"):
    if kind == "missed":
        rows_src = BENCH_MISSED
    elif kind == "all":
        rows_src = BENCH_ROWS
    else:
        rows_src = [r for r in BENCH_ROWS if r.get("defect") == kind]
    cols = ["TRIAL", "R / mm", "OVAL", "KIND", "θ TRUE", "z TRUE", "AMP TRUE",
            "DET", "KIND DET", "θ DET", "AMP DET", "Δθ", "ΔAMP", "NOTE"]
    rows = []
    for r in rows_src:
        rows.append([
            "%02d" % r["trial"], "%.1f" % r["radius_mm"], "%.3f" % r["ovality_mm"],
            r["defect"].upper(), "%.1f°" % r["theta_true"], "%.0f" % r["z_true"],
            "%+.2f" % r["amp_true"], "YES" if r.get("detected") else "NO",
            (r.get("kind_detected") or "-").upper(),
            _fmt(r.get("theta_det"), "%.1f°"), _fmt(r.get("amp_det"), "%+.2f"),
            _fmt(r.get("theta_err"), "%+.2f°"), _fmt(r.get("amp_err"), "%+.3f"),
            r.get("error") or "",
        ])
    return _data_table(cols, rows, row_cls=lambda k: ("row-bad" if not rows_src[k].get("detected") else None))


def bench_figures():
    figs = {}
    by = BENCH_SUMMARY.get("by_kind", {})
    kinds = list(by.keys())
    fig = go.Figure(go.Bar(
        x=[k.upper() for k in kinds], y=[by[k]["rate"] * 100 for k in kinds],
        marker=dict(color=[KIND_COLORS.get(k, COL_TEXT) for k in kinds],
                    line=dict(color=COL_LINE, width=1)),
        text=["%d/%d · %.0f%%" % (by[k]["detected"], by[k]["n"], by[k]["rate"] * 100) for k in kinds],
        textposition="outside", textfont=dict(color=COL_TEXT, size=10)))
    fig.update_layout(margin=dict(l=60, r=14, t=24, b=30), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
                      showlegend=False)
    fig.update_yaxes(title_text="detection rate / %", range=[0, 112], gridcolor=COL_GRID,
                     automargin=True, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    fig.update_xaxes(tickfont=dict(size=9, color=COL_TEXT))
    figs["rate"] = fig

    amp_err = [abs(r["amp_err"]) for r in BENCH_DET if r.get("amp_err") is not None]
    th_err = [abs(r["theta_err"]) for r in BENCH_DET if r.get("theta_err") is not None]
    amp_mae = sum(amp_err) / len(amp_err) if amp_err else 0.0
    amp_p95 = float(np.percentile(amp_err, 95)) if amp_err else 0.0
    exact = sum(1 for v in th_err if v <= 0.5)
    exact_pct = exact / len(th_err) * 100.0 if th_err else 0.0
    fig = make_subplots(
        rows=1, cols=2, horizontal_spacing=0.10,
        subplot_titles=("|amplitude error| / mm   MAE %.3f · P95 %.3f" % (amp_mae, amp_p95),
                        "|angle error| / deg   ≤0.5° %.0f%%" % exact_pct))
    fig.add_trace(go.Histogram(x=amp_err, nbinsx=18,
                               marker=dict(color=COL_TEAL, line=dict(color="#000", width=1)),
                               name="amplitude"), row=1, col=1)
    bucket_labels = ["≤0.5°", "0.5–2°", "2–5°", "5–10°", ">10°"]
    bucket_edges = [(0.0, 0.5), (0.5, 2.0), (2.0, 5.0), (5.0, 10.0), (10.0, float("inf"))]
    bucket_counts = [sum(1 for v in th_err if lo <= v < hi) for lo, hi in bucket_edges]
    fig.add_trace(go.Bar(
        x=bucket_labels, y=bucket_counts,
        marker=dict(color=COL_ORANGE, line=dict(color="#000", width=1)),
        text=[str(c) for c in bucket_counts], textposition="outside",
        textfont=dict(size=9, color=COL_TEXT), name="angle"), row=1, col=2)
    fig.update_layout(margin=dict(l=44, r=12, t=40, b=28), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
                      showlegend=False, bargap=0.30)
    for c in (1, 2):
        fig.update_xaxes(row=1, col=c, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
        fig.update_yaxes(row=1, col=c, gridcolor=COL_GRID, zeroline=False,
                         tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(row=1, col=2, range=[0, max(bucket_counts) * 1.26 + 1])
    figs["hist"] = fig

    fig = go.Figure()
    for kind, color in KIND_COLORS.items():
        sel = [r for r in BENCH_DET if r.get("defect") == kind and r.get("amp_det") is not None]
        if not sel:
            continue
        fig.add_trace(go.Scatter(
            x=[r["amp_true"] for r in sel], y=[r["amp_det"] for r in sel], mode="markers",
            name=kind.upper(), marker=dict(size=6, color=color, line=dict(color="#000", width=0.6)),
            text=["trial %02d" % r["trial"] for r in sel], hoverinfo="text+x+y"))
    fig.add_trace(go.Scatter(x=[-2.0, 2.0], y=[-2.0, 2.0], mode="lines", name="y = x",
                             line=dict(color=COL_LINE, width=1, dash="dash")))
    fig.update_layout(margin=dict(l=46, r=10, t=28, b=32), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
                      legend=dict(orientation="h", y=1.10, x=0, font=dict(size=8, color=COL_MUTED)))
    fig.update_xaxes(title_text="true amplitude / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="measured amplitude / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    figs["scatter"] = fig

    fig = go.Figure()
    for kind, color in KIND_COLORS.items():
        sel = [r for r in BENCH_DET if r.get("defect") == kind and r.get("amp_err") is not None]
        if not sel:
            continue
        fig.add_trace(go.Scatter(
            x=[r["radius_mm"] for r in sel], y=[abs(r["amp_err"]) for r in sel], mode="markers",
            name=kind.upper(), marker=dict(size=6, color=color, line=dict(color="#000", width=0.6)),
            text=["trial %02d · ovality %.3f" % (r["trial"], r["ovality_mm"]) for r in sel],
            hoverinfo="text+x+y"))
    fig.update_layout(margin=dict(l=46, r=10, t=28, b=32), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=COL_MUTED, size=9),
                      legend=dict(orientation="h", y=1.10, x=0, font=dict(size=8, color=COL_MUTED)))
    fig.update_xaxes(title_text="pipe radius / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    fig.update_yaxes(title_text="|amplitude error| / mm", gridcolor=COL_GRID, zeroline=False,
                     tickfont=dict(size=8, color=COL_MUTED))
    figs["radius"] = fig
    return figs


def algo_tab():
    steps = [
        ("01 RING EXTRACTION",
         "polar resample 0.5 px · response 0.68R+0.22G+0.10B · 3-point smoothing · "
         "argmax + parabolic sub-pixel · peak threshold max(12, P20·0.55) · "
         "circular interpolation + 5-point circular median"),
        ("02 ρ → r",
         "r = (ρ − offset) / scale · scale = fx / (2·d·tanα) = %.3f px/mm · "
         "offset = −scale·R_cone = %.1f px" % (CONE["rho_per_mm"], CONE["rho_offset_px"])),
        ("03 CYLINDRICAL STITCH",
         "every frame contributes %d angular samples placed at the odometry estimate z_est" %
         POINTS.shape[1]),
        ("04 BASELINE",
         "2nd-order Fourier fit with 3σ clipping, 4 iterations — absorbs ovality and "
         "eccentricity, not defects"),
        ("05 Δr",
         "Δr = r − baseline · global MAE %.4f mm · RMSE %.4f mm against the analytic wall" %
         (METRICS.get("delta_mae_mm", 0.0), METRICS.get("delta_rmse_mm", 0.0))),
        ("06 DETECTION",
         "noise = 1.4826·MAD · threshold max(%.2f mm, 4σ) · circular segments merged "
         "across 0°/360° · crest ≤ 1.25 → step · confidence 0.55 + 0.06·SNR" % THR_MM),
        ("07 CLUSTERING",
         "cross-frame merge when Δz ≤ 80 mm and Δθ ≤ 12°; the strongest member "
         "defines the final kind"),
    ]
    calib = [
        ("camera", "%d × %d px · global shutter" % (CAM["width"], CAM["height"])),
        ("fx / fy", "%.1f / %.1f px" % (CAM["fx"], CAM["fy"])),
        ("cx / cy", "%.1f / %.1f px" % (CAM["cx"], CAM["cy"])),
        ("distortion", "k1..k3, p1, p2 = %s" % ", ".join("%.1f" % v for v in CAM["distortion"])),
        ("exposure / gain", "%d µs / %.1f dB" % (CAM["exposure_us"], CAM["gain_db"])),
        ("cone half-angle", "%.1f°" % CONE["half_angle_deg"]),
        ("cone radius", "%.1f mm" % CONE["cone_radius_mm"]),
        ("camera → cone", "%.1f mm" % CONE["camera_to_cone_mm"]),
        ("laser plane z", "%.1f mm" % CONE["laser_plane_z_mm"]),
        ("ρ per mm", "%.3f px/mm" % CONE["rho_per_mm"]),
        ("ρ offset", "%.1f px" % CONE["rho_offset_px"]),
        ("reflectivity", "%.2f" % CONE["reflectivity"]),
        ("model", CONE.get("model", "-")),
    ]
    sensors = [
        ("camera", "5 Hz · %d frames · %d×%d JPEG" % (N, CAM["width"], CAM["height"])),
        ("IMU", "200 Hz · %d samples · accel + gyro + quaternion" % len(IMU["t_s"])),
        ("wheel odom", "50 Hz · %d samples · ticks, vx, wz, pose" % len(ODOM["t_s"])),
        ("alignment", "nearest timestamp, no index interpolation"),
        ("epoch", "%d ns" % int(FRAMES[0]["stamp_ns"] - FRAMES[0]["t_s"] * 1e9)),
    ]
    pipe = [
        ("pipe", PIPE["name"]),
        ("radius / length", "%.1f mm / %.0f mm" % (PIPE["radius_mm"], PIPE["length_mm"])),
        ("ovality", "%.2f mm @ phase %.2f rad" % (PIPE["ovality_mm"], PIPE["ovality_phase_rad"])),
        ("defects", "%d (4 bump · 4 dent · 2 step)" % len(GT)),
        ("traversal", "%.0f mm/s · %.1f s · %d frames" % (150.0, float(T_S[-1]), N)),
        ("points", "%s (%.0f per frame)" % (format(METRICS.get("point_count", 0), ","),
                                             METRICS.get("point_count", 0) / max(N, 1))),
    ]
    limits = [
        "The 2nd-order baseline absorbs trilobed (3-lobe) deformation; such a wall can be "
        "read as a defect or silently removed.",
        "z inside reconstruction.npz is ground truth; the console and the detections use the "
        "odometry estimate, which carries the simulated 0.4 % wheel slip.",
        "Everything here is synthetic: no real camera calibration, no laser speckle, no "
        "surface reflectivity variation beyond the cone model.",
        "The %.2f mm threshold is tuned to this noise floor; a real pipe needs re-tuning "
        "before any quantitative claim." % THR_MM,
        "Angular sampling is 0.5° (720 rays) ≈ %.2f mm of arc at r = %.0f mm." %
        (math.radians(0.5) * PIPE["radius_mm"], PIPE["radius_mm"]),
    ]
    return html.Div([
        html.Div([
            html.Div([
                html.Div("PROCESSING PIPELINE", className="panel-title"),
                html.Div("ring laser → Δr → defect list", className="panel-sub"),
            ], className="panel-head"),
            html.Div([html.Div([html.Div(t, className="step-title"), html.Div(b, className="step-body")],
                               className="step") for t, b in steps], className="panel-body scroll"),
        ], className="panel algo-panel"),
        html.Div([
            html.Div([
                html.Div("CALIBRATION", className="panel-title"),
                html.Div("camera · cone mirror · laser plane", className="panel-sub"),
            ], className="panel-head"),
            html.Div(_spec_table(calib), className="panel-body scroll"),
        ], className="panel algo-panel"),
        html.Div([
            html.Div([
                html.Div("SENSORS / DATASET", className="panel-title"),
                html.Div("rates, counts, pipe parameters", className="panel-sub"),
            ], className="panel-head"),
            html.Div([_spec_table(sensors), html.Div(className="gap"),
                      _spec_table(pipe)], className="panel-body scroll"),
        ], className="panel algo-panel"),
        html.Div([
            html.Div([
                html.Div("KNOWN LIMITS", className="panel-title"),
                html.Div("what this demo does not prove", className="panel-sub"),
            ], className="panel-head"),
            html.Div([html.Div("• " + s, className="limit") for s in limits],
                     className="panel-body scroll"),
        ], className="panel algo-panel"),
    ], className="algo-grid")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = Dash(__name__, title="3D scaner", assets_folder=str(ROOT / "assets"))


@app.server.after_request
def _no_cache(resp):
    # The demo is served from a local server; never let Edge keep a stale bundle
    # after the simulation dataset or layout changes.
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.server.route("/cases/<path:name>")
def _case_image(name):
    path = (BENCH / "cases" / Path(name).name)
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg")


def _bench_children():
    if not BENCH_ROWS:
        return [html.Div("outputs_engineering/benchmark50 not found — run benchmark.py",
                         className="empty")]
    return [
        html.Div([
            html.Div([html.Span("TRIALS", className="kpi-label"),
                      html.Span(str(BENCH_SUMMARY.get("trials", 0)), className="kpi-value")], className="kpi"),
            html.Div([html.Span("DEFECT INSTANCES", className="kpi-label"),
                      html.Span(str(BENCH_SUMMARY.get("defect_instances", 0)), className="kpi-value")],
                     className="kpi"),
            html.Div([html.Span("TRIAL ACCURACY", className="kpi-label"),
                      html.Span("%.0f%%" % (100 * BENCH_SUMMARY.get("trial_accuracy", 0.0)),
                                className="kpi-value ok"),
                      html.Span("%d / %d all three correct" %
                                (BENCH_SUMMARY.get("all_three_correct_trials", 0),
                                 BENCH_SUMMARY.get("trials", 0)), className="kpi-note")], className="kpi"),
            html.Div([html.Span("DETECTION RATE", className="kpi-label"),
                      html.Span("%.2f%%" % (100 * BENCH_SUMMARY.get("detection_rate", 0.0)),
                                className="kpi-value")], className="kpi"),
            html.Div([html.Span("TYPE ACCURACY", className="kpi-label"),
                      html.Span("%.0f%%" % (100 * BENCH_SUMMARY.get("type_accuracy", 0.0)),
                                className="kpi-value ok")], className="kpi"),
            html.Div([html.Span("AMPLITUDE MAE", className="kpi-label"),
                      html.Span("%.3f mm" % BENCH_SUMMARY.get("amplitude_mae_mm", 0.0),
                                className="kpi-value")], className="kpi"),
            html.Div([html.Span("ANGLE MAE", className="kpi-label"),
                      html.Span("%.2f°" % BENCH_SUMMARY.get("angle_mae_deg", 0.0),
                                className="kpi-value")], className="kpi"),
            html.Div([html.Span("FALSE POSITIVES", className="kpi-label"),
                      html.Span("%.2f / frame" % BENCH_SUMMARY.get("false_positives_per_frame", 0.0),
                                className="kpi-value ok")], className="kpi"),
        ], className="kpi-strip inner"),
        html.Div([
            html.Div([dcc.Graph(figure=BENCH_FIGS.get("rate"), className="panel-graph",
                                config={"displayModeBar": False, "responsive": True})],
                     className="panel bench-panel"),
            html.Div([dcc.Graph(figure=BENCH_FIGS.get("hist"), className="panel-graph",
                                config={"displayModeBar": False, "responsive": True})],
                     className="panel bench-panel"),
        ], className="bench-row"),
        html.Div([
            html.Div([dcc.Graph(figure=BENCH_FIGS.get("scatter"), className="panel-graph",
                                config={"displayModeBar": False, "responsive": True})],
                     className="panel bench-panel"),
            html.Div([dcc.Graph(figure=BENCH_FIGS.get("radius"), className="panel-graph",
                                config={"displayModeBar": False, "responsive": True})],
                     className="panel bench-panel"),
        ], className="bench-row"),
        html.Div([
            html.Div([
                html.Div([
                    html.Div("REPRESENTATIVE FRAMES", className="panel-title"),
                    html.Div("saved by the benchmark runner", className="panel-sub"),
                ], className="panel-head"),
                html.Div([
                    html.Div([
                        html.Img(src=f"/cases/{p.name}", className="thumb",
                                 alt=p.stem),
                        html.Div(p.stem.replace("_", " · ").upper(), className="thumb-cap"),
                    ], className="thumb-cell")
                    for p in BENCH_CASES[:6]
                ], className="thumb-grid"),
            ], className="panel bench-panel"),
        ], className="bench-row"),
        html.Div([
            html.Div([
                html.Div([
                    html.Div("TRIAL TABLE", className="panel-title"),
                    html.Div("%d rows · filter by defect type" % len(BENCH_ROWS), className="panel-sub"),
                ], className="panel-head"),
                html.Div([
                    html.Span("FILTER", className="muted small"),
                    html.Button("ALL", id="tf-all", n_clicks=0, className="mini-btn active"),
                    html.Button("BUMP", id="tf-bump", n_clicks=0, className="mini-btn"),
                    html.Button("DENT", id="tf-dent", n_clicks=0, className="mini-btn"),
                    html.Button("STEP", id="tf-step", n_clicks=0, className="mini-btn"),
                    html.Button("MISSED", id="tf-missed", n_clicks=0, className="mini-btn"),
                    html.Button("EXPORT TRIALS CSV", id={"type": "export", "key": "trials"},
                                n_clicks=0, className="mini-btn"),
                ], className="panel-tools"),
                html.Div(bench_trials_table("all"), id="trials-table", className="panel-body scroll tbl"),
            ], className="panel bench-panel"),
        ], className="bench-row"),
    ]


BENCH_FIGS = bench_figures() if BENCH_ROWS else {}
TAB_LABELS = [("replay", "LIVE REPLAY"), ("profile", "PROFILE / C-SCAN"),
              ("ledger", "DEFECT LEDGER"), ("bench", "BENCHMARK 50"),
              ("algo", "ALGORITHM")]


TAB_KEYS = [key for key, _ in TAB_LABELS]
CLOUD_MODES = ("cumulative", "window", "current")


DEFAULT_LINK = ("replay", BOOT_FRAME, True, "cumulative")


def _parse_link(search):
    """Parse ?tab= / ?frame= / ?gt= / ?cloud= from the dcc.Location search.

    Contract: unknown tab -> replay, frame clamped to 0..N-1, gt treated as
    ON unless it is an explicit false token, unknown cloud mode -> cumulative.
    """
    args = parse_qs((search or "").lstrip("?"))

    def one(key, default=""):
        values = args.get(key)
        return values[0] if values else default

    tab = (one("tab") or "").strip().lower()
    if tab not in TAB_KEYS:
        tab = "replay"
    try:
        frame = int(one("frame", str(BOOT_FRAME)))
    except (TypeError, ValueError):
        frame = BOOT_FRAME
    frame = max(0, min(frame, N - 1))
    gt_raw = (one("gt") or "").strip().lower()
    show_gt = gt_raw not in ("0", "false", "off", "no")
    cloud = (one("cloud") or "").strip().lower()
    if cloud not in CLOUD_MODES:
        cloud = "cumulative"
    return tab, frame, show_gt, cloud


def _head_meta():
    return html.Div([
        html.Span([html.B("DATASET"), " DN100 · R %.1f mm" % PIPE["radius_mm"]]),
        html.Span([html.B("ACQUISITION"), " %d frames · 5 Hz · %.1f m" % (N, PIPE["length_mm"] / 1000)]),
        html.Span([html.B("Δr MAE"), " %.4f mm" % METRICS.get("delta_mae_mm", 0.0)]),
        html.Span([html.B("LEDGER"), " %d/%d matched" % (LEDGER_STATS["matched"], LEDGER_STATS["gt"])]),
    ], className="header-meta")


def _sev_badge(label, count, level):
    return html.Span("%s %d" % (label, count), className="sev sev-%d" % level)


def _help_overlay():
    rows = [
        ("SPACE", "play / pause the timeline"),
        ("← →", "step one frame back / forward"),
        ("HOME END", "jump to the first / last frame"),
        ("G", "toggle the ground-truth overlay"),
        ("1 – 5", "switch workspace (replay / profile / ledger / benchmark / algorithm)"),
        ("C", "cycle cloud view: cumulative → last 24 frames → this frame"),
        ("L", "copy a deep link to the current tab and frame"),
        ("H / ESC", "open or close this reference"),
    ]
    return html.Div([
        html.Div([
            html.Div("OPERATOR REFERENCE · KEYBOARD", className="help-title"),
            *[html.Div([html.Span(k, className="help-key"), html.Span(v)],
                       className="help-row") for k, v in rows],
            html.Div("3D scaner · ring-laser replay console · v1.4",
                     className="help-foot"),
        ], className="help-card"),
    ], id="help-overlay", className="help-overlay", style={"display": "none"})


def _tab_pane(key, children, visible):
    return html.Div(children, id=f"tab-{key}", className="tabpane",
                    style={"display": "block" if visible else "none"})


def serve_layout():
    tab, frame, show_gt, cloud = DEFAULT_LINK
    return html.Div([
        html.Link(rel="icon", href="/assets/icon.ico"),
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="boot", data=BOOT_FRAME),
        dcc.Store(id="frame", data=frame),
        dcc.Store(id="playing", data=False),
        dcc.Store(id="tab", data=tab),
        dcc.Store(id="show-gt", data=show_gt),
        dcc.Store(id="cloud-mode", data=cloud),
        dcc.Store(id="kb-init", data=0),
        dcc.Store(id="kb-done", data=0),
        dcc.Download(id="dl"),
        dcc.Interval(id="tick", interval=200, n_intervals=0, disabled=True),
        html.Button(id="step-prev", n_clicks=0, className="hidden-btn"),
        html.Button(id="step-next", n_clicks=0, className="hidden-btn"),
        html.Button(id="step-home", n_clicks=0, className="hidden-btn"),
        html.Button(id="step-end", n_clicks=0, className="hidden-btn"),
        html.Div(id="link-url", className="link-url"),

        html.Header([
            html.Div([
                html.Img(src="/assets/icon_64.png", className="brand-mark", alt="3D scaner"),
                html.Div([
                    html.Div("3D scaner", className="brand-title"),
                    html.Div("RING LASER · MONO CAMERA · DIGITAL REPLAY", className="brand-sub"),
                ]),
            ], className="brand"),
            _head_meta(),
            html.Div([
                html.Button("GT OVERLAY ON" if show_gt else "GT OVERLAY OFF",
                            id="gt-btn", n_clicks=0,
                            className="mini-btn" + (" active" if show_gt else "")),
                html.Button("COPY LINK", id="copy-link", n_clicks=0, className="mini-btn"),
                html.Button("EXPORT REPORT", id="export-report", n_clicks=0, className="mini-btn"),
                html.Button("?", id="help-btn", n_clicks=0, className="mini-btn help-btn",
                            title="keyboard reference (H)"),
                html.Span("● LIVE REPLAY", className="live"),
                html.Span("v1.4", className="mono muted small"),
            ], className="header-right"),
        ], className="topbar"),

        html.Div(kpi_html(frame), id="kpi", className="kpi-strip"),

        html.Nav([
            html.Button([html.Span(str(k + 1), className="tab-key"), label],
                        id={"type": "tabbtn", "key": key}, n_clicks=0,
                        className="tab-btn" + (" active" if key == tab else ""))
            for k, (key, label) in enumerate(TAB_LABELS)
        ], className="tabbar"),

        _tab_pane("replay", html.Main([
            html.Div([
                _panel("RAW CAMERA / RING EXTRACTION",
                       "camera %d×%d · sub-pixel ring overlay" % (CAM["width"], CAM["height"]),
                       "camera-graph", "camera-panel"),
                _panel("3D POINT CLOUD / Δr COLOR",
                       "drag to rotate · scroll to zoom", "cloud-graph", "cloud-panel",
                       extra=[
                           html.Span("VIEW", className="muted small"),
                           html.Button("CUMULATIVE", id="cm-cum", n_clicks=0, className="mini-btn active"),
                           html.Button("LAST 24", id="cm-win", n_clicks=0, className="mini-btn"),
                           html.Button("THIS FRAME", id="cm-cur", n_clicks=0, className="mini-btn"),
                           legend_html(),
                       ]),
            ], className="left-col"),
            html.Div([
                _html_panel("RAW SENSOR DATA", "time-synchronised snapshot", "sensor-panel", "sensor-panel"),
                _html_panel("DEFECT DECISION", "per-frame detection / confidence", "defect-panel", "defect-panel"),
                _panel("IMU / WHEEL ODOM", "200 Hz IMU · 50 Hz wheel odom", "signal-graph", "signal-panel"),
            ], className="right-col"),
        ], className="main-grid"), tab == "replay"),

        _tab_pane("profile", html.Div([
            html.Div([
                _panel("CROSS-SECTION PROFILE", "measured r · Fourier baseline · truth",
                       "profile-graph", "profile-panel"),
                _panel("LOCAL FEATURE ZOOM", "±45° around the strongest feature", "zoom-graph", "zoom-panel"),
            ], className="profile-top"),
            html.Div([
                _static_panel("AXIAL WALL-LOSS TREND",
                              "peak |Δr| per frame · threshold %.2f mm" % THR_MM,
                              TREND_FIG, "trend-panel"),
                _static_panel("DEFECT SEVERITY",
                              "|amplitude| / radius · %d features" % len(GT),
                              SEV_FIG, "trend-panel", extra=[
                                  _sev_badge("SEVERE", SEV_STATS["severe"], 3),
                                  _sev_badge("MODERATE", SEV_STATS["moderate"], 2),
                                  _sev_badge("MINOR", SEV_STATS["minor"], 1),
                                  html.Span("≥2% / 1–2% / <1% of radius",
                                            className="muted small"),
                              ]),
            ], className="trend-grid"),
            _panel("UNWRAPPED Δr MAP (C-SCAN)", "θ vs axial position · dashed line = current frame",
                   "heatmap-graph", "heatmap-panel", extra=[
                       html.Button("EXPORT PROFILE CSV", id="export-profile",
                                   n_clicks=0, className="mini-btn"),
                   ], graph_figure=heatmap_figure()),
        ], className="profile-grid"), tab == "profile"),

        _tab_pane("ledger", html.Div([
            html.Div([
                html.Div([html.Span("GROUND TRUTH", className="kpi-label"),
                          html.Span(str(LEDGER_STATS["gt"]), className="kpi-value")], className="kpi"),
                html.Div([html.Span("DETECTED CLUSTERS", className="kpi-label"),
                          html.Span(str(LEDGER_STATS["det"]), className="kpi-value")], className="kpi"),
                html.Div([html.Span("MATCHED", className="kpi-label"),
                          html.Span(str(LEDGER_STATS["matched"]), className="kpi-value ok")], className="kpi"),
                html.Div([html.Span("MISSED / FALSE POSITIVE", className="kpi-label"),
                          html.Span(f"{LEDGER_STATS['missed']} / {LEDGER_STATS['false_positive']}",
                                    className="kpi-value " +
                                    ("warn" if (LEDGER_STATS["missed"] or LEDGER_STATS["false_positive"])
                                     else "ok"))], className="kpi"),
                html.Div([html.Span("θ MAE", className="kpi-label"),
                          html.Span(f"{LEDGER_STATS['th_mae']:.2f}°", className="kpi-value")], className="kpi"),
                html.Div([html.Span("AMPLITUDE MAE", className="kpi-label"),
                          html.Span(f"{LEDGER_STATS['amp_mae']:.3f} mm", className="kpi-value"),
                          html.Span(f"worst {LEDGER_STATS['amp_max']:.3f} mm", className="kpi-note")],
                         className="kpi"),
            ], className="kpi-strip inner"),
            html.Div([
                html.Div([
                    html.Div([
                        html.Div("DETECTED CLUSTERS vs GROUND TRUTH", className="panel-title"),
                        html.Div("match window Δθ ≤ 12° · Δz ≤ 120 mm", className="panel-sub"),
                    ], className="panel-head"),
                    html.Div([
                        html.Button("EXPORT DETECTIONS CSV", id={"type": "export", "key": "detections"},
                                    n_clicks=0, className="mini-btn"),
                        html.Button("EXPORT GROUND TRUTH CSV", id={"type": "export", "key": "gt"},
                                    n_clicks=0, className="mini-btn"),
                        html.Button("EXPORT LEDGER CSV", id={"type": "export", "key": "ledger"},
                                    n_clicks=0, className="mini-btn"),
                        html.Span("VIEW jumps the timeline to the frame that carries the defect",
                                  className="muted small"),
                    ], className="panel-tools"),
                    html.Div(ledger_table(), className="panel-body scroll tbl"),
                ], className="panel ledger-panel"),
            ], className="ledger-grid"),
        ]), tab == "ledger"),

        _tab_pane("bench", _bench_children(), tab == "bench"),

        _tab_pane("algo", algo_tab(), tab == "algo"),

        html.Footer([
            html.Button("▶ PLAY", id="play", n_clicks=0, className="play-btn"),
            html.Div([
                dcc.Slider(id="slider", min=0, max=N - 1, value=frame, step=1,
                           marks={0: "0", 30: "30", 60: "60", 90: "90", 120: "120"},
                           tooltip={"placement": "bottom"}),
            ], className="timeline"),
            html.Div([
                html.Span("SPEED", className="muted small"),
                dcc.Dropdown(id="speed", options=[{"label": "0.5×", "value": 0.5},
                                                   {"label": "1×", "value": 1},
                                                   {"label": "2×", "value": 2},
                                                   {"label": "4×", "value": 4}],
                             value=1, clearable=False, className="speed-dd"),
                html.Span("%.1f s / %.1f s" % (FRAMES[frame]["t_s"], FRAMES[-1]["t_s"]),
                          id="time-label", className="mono time-label"),
                html.Span("SPACE play · ←/→ step · G truth · 1–5 tabs · C cloud · L link · H help",
                          className="muted small keys"),
            ], className="timeline-right"),
        ], className="footer"),

        _help_overlay(),
    ], className="app", id="app-root")


app.layout = serve_layout


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------
@app.callback(Output("tick", "disabled"), Input("playing", "data"))
def toggle_tick(playing):
    # Only run the timer while playback is active. A paused page must not
    # re-render or poll the server, otherwise the browser tab keeps flashing.
    return not bool(playing)


@app.callback(Output("show-gt", "data"), Output("gt-btn", "children"),
              Output("gt-btn", "className"),
              Input("gt-btn", "n_clicks"), Input("url", "search"),
              State("show-gt", "data"))
def toggle_gt(clicks, search, current):
    trig = ctx.triggered_id
    if trig in (None, "url"):
        new = _parse_link(search)[2]
    else:
        if not clicks:
            return no_update
        new = not bool(current)
    return new, ("GT OVERLAY ON" if new else "GT OVERLAY OFF"), \
        ("mini-btn active" if new else "mini-btn")


@app.callback(Output("cloud-mode", "data"),
              Output("cm-cum", "className"), Output("cm-win", "className"),
              Output("cm-cur", "className"),
              Input("cm-cum", "n_clicks"), Input("cm-win", "n_clicks"),
              Input("cm-cur", "n_clicks"), Input("url", "search"))
def set_cloud_mode(_a, _b, _c, search):
    trig = ctx.triggered_id
    if trig in (None, "url"):
        mode = _parse_link(search)[3]
    else:
        mode = {"cm-cum": "cumulative", "cm-win": "window", "cm-cur": "current"}.get(trig, "cumulative")
        if not any([_a, _b, _c]):
            return no_update

    def cls(btn):
        active = {"cumulative": "cm-cum", "window": "cm-win", "current": "cm-cur"}[mode]
        return "mini-btn" + (" active" if btn == active else "")

    return mode, cls("cm-cum"), cls("cm-win"), cls("cm-cur")


@app.callback(Output("tab", "data"), Output({"type": "tabbtn", "key": ALL}, "className"),
              Input({"type": "tabbtn", "key": ALL}, "n_clicks"),
              Input({"type": "jump", "index": ALL}, "n_clicks"),
              Input("url", "search"))
def route_tab(_tab_clicks, _jump_clicks, search):
    trig = ctx.triggered_id
    keys = [item["id"]["key"] for item in ctx.inputs_list[0]]
    if trig in (None, "url"):
        key = _parse_link(search)[0]
    else:
        key = "replay"
        if isinstance(trig, dict) and trig.get("type") == "tabbtn":
            key = trig.get("key", "replay")
    return key, ["tab-btn" + (" active" if k == key else "") for k in keys]


app.clientside_callback(
    """
    function(tab) {
      const ids = ["replay", "profile", "ledger", "bench", "algo"];
      const styles = ids.map(function (k) {
        return (k === tab) ? {display: "block"} : {display: "none"};
      });
      setTimeout(function () { window.dispatchEvent(new Event("resize")); }, 80);
      return styles;
    }
    """,
    Output("tab-replay", "style"), Output("tab-profile", "style"),
    Output("tab-ledger", "style"), Output("tab-bench", "style"),
    Output("tab-algo", "style"),
    Input("tab", "data"),
)

app.clientside_callback(
    """
    function(tab, frame, gt, cloud) {
      const p = new URLSearchParams();
      p.set("tab", tab || "replay");
      p.set("frame", String(frame == null ? 0 : frame));
      p.set("gt", gt ? "1" : "0");
      p.set("cloud", cloud || "cumulative");
      return window.location.origin + window.location.pathname + "?" + p.toString();
    }
    """,
    Output("link-url", "children"),
    Input("tab", "data"), Input("frame", "data"),
    Input("show-gt", "data"), Input("cloud-mode", "data"),
)

app.clientside_callback(
    """
    function(_) {
      if (window.__scanerKeys) { return window.dash_clientside.no_update; }
      window.__scanerKeys = true;
      const TABS = ["replay", "profile", "ledger", "bench", "algo"];
      const CLOUDS = ["cm-cum", "cm-win", "cm-cur"];
      const click = function (id) {
        const el = document.getElementById(id);
        if (el) { el.click(); }
      };
      const clickTab = function (idx) {
        const btns = document.querySelectorAll(".tab-btn");
        if (btns && btns[idx]) { btns[idx].click(); }
      };
      const flash = function (el, text) {
        if (!el) { return; }
        if (!el.getAttribute("data-label")) { el.setAttribute("data-label", el.textContent); }
        el.textContent = text;
        setTimeout(function () { el.textContent = el.getAttribute("data-label"); }, 1600);
      };
      const copyLink = function () {
        const box = document.getElementById("link-url");
        const url = box ? box.textContent : window.location.href;
        const done = function () { flash(document.getElementById("copy-link"), "COPIED ✓"); };
        const fallback = function () {
          const ta = document.createElement("textarea");
          ta.value = url;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          try { document.execCommand("copy"); } catch (err) {}
          document.body.removeChild(ta);
          done();
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).then(done, fallback);
        } else { fallback(); }
      };
      const cycleCloud = function () {
        let idx = 0;
        CLOUDS.forEach(function (id, k) {
          const el = document.getElementById(id);
          if (el && el.className.indexOf("active") >= 0) { idx = k; }
        });
        click(CLOUDS[(idx + 1) % CLOUDS.length]);
      };
      const toggleHelp = function () {
        const el = document.getElementById("help-overlay");
        if (!el) { return; }
        const open = el.style.display !== "none" && el.style.display !== "";
        el.style.display = open ? "none" : "flex";
      };
      document.addEventListener("keydown", function (e) {
        const tag = (e.target && e.target.tagName) || "";
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") { return; }
        const k = e.key;
        if (k === "Escape") {
          const el = document.getElementById("help-overlay");
          if (el) { el.style.display = "none"; }
          return;
        }
        if (k === " ") {
          e.preventDefault();
          if (document.activeElement && document.activeElement.blur) { document.activeElement.blur(); }
          click("play");
        } else if (k === "ArrowRight") { e.preventDefault(); click("step-next"); }
        else if (k === "ArrowLeft") { e.preventDefault(); click("step-prev"); }
        else if (k === "Home") { e.preventDefault(); click("step-home"); }
        else if (k === "End") { e.preventDefault(); click("step-end"); }
        else if (k === "g" || k === "G") { e.preventDefault(); click("gt-btn"); }
        else if (k >= "1" && k <= "5") { e.preventDefault(); clickTab(parseInt(k, 10) - 1); }
        else if (k === "c" || k === "C") { e.preventDefault(); cycleCloud(); }
        else if (k === "l" || k === "L") { e.preventDefault(); copyLink(); }
        else if (k === "h" || k === "H") { e.preventDefault(); toggleHelp(); }
      });
      setTimeout(function () {
        const bind = function (id, fn) {
          const el = document.getElementById(id);
          if (el && !el.__scanerBound) { el.__scanerBound = true; el.addEventListener("click", fn); }
        };
        bind("copy-link", copyLink);
        bind("help-btn", toggleHelp);
      }, 300);
      return window.dash_clientside.no_update;
    }
    """,
    Output("kb-done", "data"), Input("kb-init", "data"),
)


@app.callback(
    Output("frame", "data"),
    Output("playing", "data"),
    Output("slider", "value"),
    Output("play", "children"),
    Input("tick", "n_intervals"),
    Input("play", "n_clicks"),
    Input("slider", "value"),
    Input("speed", "value"),
    Input("step-prev", "n_clicks"),
    Input("step-next", "n_clicks"),
    Input("step-home", "n_clicks"),
    Input("step-end", "n_clicks"),
    Input({"type": "jump", "index": ALL}, "n_clicks"),
    Input("url", "search"),
    State("frame", "data"),
    State("playing", "data"),
)
def advance(tick, play_clicks, slider, speed, _prev, _next, _home, _end, jump_clicks, search, frame, playing):
    trigger = ctx.triggered_id
    frame = max(0, min(int(frame or 0), N - 1))
    keep = (no_update, no_update, no_update, no_update)
    if trigger in (None, "url"):
        value = _parse_link(search)[1]
        return value, False, value, "▶ PLAY"
    if trigger == "play":
        if not play_clicks:
            return keep
        playing = not bool(playing)
        return frame, playing, frame, ("⏸ PAUSE" if playing else "▶ PLAY")
    if trigger == "slider":
        value = max(0, min(int(slider or 0), N - 1))
        return value, False, value, "▶ PLAY"
    if trigger == "tick":
        if not playing:
            return keep
        factor = float(speed or 1)
        if factor < 1 and tick % 2:
            return keep
        nxt = (frame + max(1, int(factor))) % N
        return nxt, True, nxt, "⏸ PAUSE"
    if trigger == "step-next":
        value = min(frame + 1, N - 1)
        return value, False, value, "▶ PLAY"
    if trigger == "step-prev":
        value = max(frame - 1, 0)
        return value, False, value, "▶ PLAY"
    if trigger == "step-home":
        return 0, False, 0, "▶ PLAY"
    if trigger == "step-end":
        return N - 1, False, N - 1, "▶ PLAY"
    if isinstance(trigger, dict) and trigger.get("type") == "jump":
        idx = trigger.get("index")
        if not jump_clicks or idx is None or idx >= len(jump_clicks) or not jump_clicks[idx]:
            return keep
        value = int(LEDGER[idx]["frame"])
        return value, False, value, "▶ PLAY"
    return keep


@app.callback(
    Output("camera-graph", "figure"),
    Output("cloud-graph", "figure"),
    Output("signal-graph", "figure"),
    Output("sensor-panel", "children"),
    Output("defect-panel", "children"),
    Output("kpi", "children"),
    Output("time-label", "children"),
    Output("profile-graph", "figure"),
    Output("zoom-graph", "figure"),
    Output("heatmap-graph", "figure"),
    Input("boot", "data"),
    Input("frame", "data"),
    State("show-gt", "data"),
    State("cloud-mode", "data"),
)
def render(boot, frame, show_gt, cloud_mode):
    i = frame if frame is not None else boot
    i = max(0, min(int(i or 0), N - 1))
    f = FRAMES[i]
    show_gt = bool(show_gt)
    # The C-scan is a heavy static figure: send it whole only on the first
    # paint, then move the cursor with a tiny Patch.
    trig = ctx.triggered_id
    heat = heatmap_figure() if trig in (None, "boot") else heatmap_cursor(i)
    return (camera_figure(i, show_gt), cloud_figure(i, show_gt, cloud_mode or "cumulative"),
            signal_figure(i), sensor_html(i), defect_html(i), kpi_html(i),
            f"{f['t_s']:.1f} s / {FRAMES[-1]['t_s']:.1f} s",
            profile_figure(i, show_gt), zoom_figure(i, show_gt), heat)


@app.callback(Output("trials-table", "children"),
              Output("tf-all", "className"), Output("tf-bump", "className"),
              Output("tf-dent", "className"), Output("tf-step", "className"),
              Output("tf-missed", "className"),
              Input("tf-all", "n_clicks"), Input("tf-bump", "n_clicks"),
              Input("tf-dent", "n_clicks"), Input("tf-step", "n_clicks"),
              Input("tf-missed", "n_clicks"), prevent_initial_call=True)
def filter_trials(_a, _b, _c, _d, _e):
    trig = ctx.triggered_id or "tf-all"
    kind = {"tf-all": "all", "tf-bump": "bump", "tf-dent": "dent",
            "tf-step": "step", "tf-missed": "missed"}.get(trig, "all")

    def cls(btn):
        return "mini-btn" + (" active" if btn == trig else "")

    return (bench_trials_table(kind), cls("tf-all"), cls("tf-bump"), cls("tf-dent"),
            cls("tf-step"), cls("tf-missed"))


def _csv_text(cols, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(cols)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue()


@app.callback(Output("dl", "data"),
              Input("export-profile", "n_clicks"),
              Input("export-report", "n_clicks"),
              Input({"type": "export", "key": ALL}, "n_clicks"),
              State("frame", "data"), prevent_initial_call=True)
def export_csv(profile_clicks, report_clicks, clicks, frame):
    trig = ctx.triggered_id
    if trig == "export-profile":
        if not profile_clicks:
            return no_update
        key = "profile"
    elif trig == "export-report":
        if not report_clicks:
            return no_update
        return dcc.send_string(report_html(), "3D_scaner_report.html", type="text/html")
    elif isinstance(trig, dict) and trig.get("type") == "export":
        if not clicks or not any(clicks):
            return no_update
        key = trig.get("key")
    else:
        return no_update
    i = max(0, min(int(frame or 0), N - 1))
    if key == "profile":
        cols = ["frame", "t_s", "z_est_mm", "theta_deg", "rho_px", "r_measured_mm",
                "baseline_mm", "delta_mm", "r_truth_mm", "delta_truth_mm"]
        rows = [[i, "%.4f" % T_S[i], "%.3f" % Z_EST[i], "%.2f" % THETA[i][k],
                 "%.3f" % RHO[i][k], "%.4f" % R_MEAS[i][k], "%.4f" % BASE[i][k],
                 "%.4f" % DELTA[i][k], "%.4f" % GT_R[i][k], "%.4f" % GT_DELTA[i][k]]
                for k in range(POINTS.shape[1])]
        return dcc.send_string(_csv_text(cols, rows), f"profile_frame_{i:03d}.csv")
    if key == "detections":
        cols = ["id", "kind", "theta_deg", "z_mm", "amplitude_mm", "confidence", "frame_count"]
        rows = [[d.get("id"), d["kind"], d["theta_deg"], d["z_mm"], d["amplitude_mm"],
                 d.get("confidence"), d.get("frame_count")] for d in DET]
        return dcc.send_string(_csv_text(cols, rows), "detected_defects.csv")
    if key == "gt":
        cols = ["kind", "theta_deg", "z_mm", "amplitude_mm", "sigma_theta_deg",
                "sigma_z_mm", "width_deg"]
        rows = [[g["kind"], g["theta_deg"], g["z_mm"], g["amplitude_mm"],
                 g.get("sigma_theta_deg"), g.get("sigma_z_mm"), g.get("width_deg")] for g in GT]
        return dcc.send_string(_csv_text(cols, rows), "ground_truth_defects.csv")
    if key == "ledger":
        cols = ["gt_id", "det_id", "kind", "theta_gt", "z_gt", "amp_gt", "theta_det",
                "z_det", "amp_det", "dtheta_deg", "damp_mm", "confidence", "frames",
                "status", "frame"]
        rows = [[r["gid"], r["det_id"], r["kind"], r["th_gt"], r["z_gt"], r["amp_gt"],
                 r["th_det"], r["z_det"], r["amp_det"], r["dth"], r["damp"], r["conf"],
                 r["frames"], r["status"], r["frame"]] for r in LEDGER]
        return dcc.send_string(_csv_text(cols, rows), "defect_ledger.csv")
    if key == "trials" and BENCH_ROWS:
        cols = list(BENCH_ROWS[0].keys())
        rows = [[r.get(c) for c in cols] for r in BENCH_ROWS]
        return dcc.send_string(_csv_text(cols, rows), "benchmark50_trials.csv")
    return no_update


if __name__ == "__main__":
    # Waitress is a production WSGI server and does not die when a browser
    # closes a keep-alive connection (the Flask dev server did).
    from waitress import serve
    print("Replay console: http://127.0.0.1:8050/", flush=True)
    serve(app.server, host="127.0.0.1", port=8050, threads=4)
