# -*- coding: utf-8 -*-
"""Dash replay console for the synthetic ring-laser inspection dataset.

Run with:
    .venv-open3d\\Scripts\\python.exe src\\engineering\\replay_app.py
or:
    run_replay.bat
"""
from __future__ import annotations

import base64
import json
import math
import sys
from pathlib import Path

import numpy as np

from dash import Dash, Input, Output, State, ctx, dcc, html, no_update
import plotly.graph_objects as go
from plotly.subplots import make_subplots

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    ROOT = Path(sys._MEIPASS)
else:
    ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "outputs_engineering" / "dataset"
UI_PATH = ROOT / "outputs_engineering" / "inspection" / "ui_data.json"
if not UI_PATH.exists():
    raise SystemExit(f"missing {UI_PATH}; run run_engineering.py first")

UI = json.loads(UI_PATH.read_text(encoding="utf-8"))
FRAMES = UI["frames"]
N = len(FRAMES)
META = UI["meta"]
CAM = META["camera"]
CX, CY = CAM["cx"], CAM["cy"]
IMU = UI["imu_series"]
ODOM = UI["odom_series"]
GT = META["gt_defects"]

COL_BG = "#000000"
COL_PANEL = "#000000"
COL_LINE = "#FFFFFF"
COL_GRID = "rgba(255,255,255,0.16)"
COL_TEXT = "#FFFFFF"
COL_MUTED = "#A7B0BC"
COL_TEAL = "#2EE6C5"
COL_ORANGE = "#FFB454"
COL_RED = "#FF5A4E"
COL_BLUE = "#4DA3FF"


def _panel(title, subtitle, graph_id, cls=""):
    return html.Div([
        html.Div([
            html.Div(title, className="panel-title"),
            html.Div(subtitle, className="panel-sub"),
        ], className="panel-head"),
        dcc.Graph(id=graph_id, config={"displayModeBar": False, "responsive": True},
                  className="panel-graph", style={"height": "100%"}),
    ], className=f"panel {cls}")


def camera_figure(i):
    f = FRAMES[i]
    jpg = (DATASET / f["image"]).read_bytes()
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
    theta = np.deg2rad(np.asarray(f["theta_deg"], dtype=float))
    rho = np.asarray(f["rho_px"], dtype=float)
    u = CX + rho * np.cos(theta)
    v = CY + rho * np.sin(theta)
    fig = go.Figure()
    fig.add_trace(go.Image(source=data_uri, hoverinfo="skip"))
    fig.add_trace(go.Scatter(
        x=u, y=v, mode="lines", line=dict(color=COL_TEAL, width=1.2),
        name="EXTRACTED RING", hoverinfo="skip"))
    for d in f["detections"]:
        th = math.radians(d["theta_deg"])
        k = int(np.argmin(np.abs(np.rad2deg(theta) - d["theta_deg"])))
        px, py = CX + rho[k] * math.cos(th), CY + rho[k] * math.sin(th)
        positive = d["amplitude_mm"] >= 0
        fig.add_trace(go.Scatter(
            x=[px], y=[py], mode="markers+text",
            marker=dict(size=11, color=COL_ORANGE if positive else COL_BLUE,
                        line=dict(color="white", width=1)),
            text=[f"{d['kind']} {d['amplitude_mm']:+.2f} mm"],
            textposition="top center", textfont=dict(size=10, color="white"),
            showlegend=False, hoverinfo="text",
            hovertext=f"{d['kind']} θ={d['theta_deg']:.1f}°  Δr={d['amplitude_mm']:+.2f} mm"))
    fig.update_xaxes(visible=False, range=[0, 1280])
    fig.update_yaxes(visible=False, range=[720, 0])
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", showlegend=False,
        uirevision=f"cam-{i}",
    )
    return fig


def cloud_figure(i):
    xs, ys, zs, ds = [], [], [], []
    for f in FRAMES[:i + 1]:
        p = np.asarray(f["points"], dtype=float)
        # Dense enough to read the wall shape while keeping the Dash payload bounded.
        step = max(1, len(p) // 120)
        p = p[::step]
        delta = np.asarray(f["delta_mm"], dtype=float)[::step]
        xs.extend(p[:, 0].tolist())
        ys.extend(p[:, 1].tolist())
        zs.extend(p[:, 2].tolist())
        ds.extend(delta.tolist())
    # Explicit per-point RGB avoids Plotly 3D's colorscale normalisation, which
    # was rendering the whole cloud in the default near-white marker colour.
    def _dcolor(d):
        if d <= -0.60:
            return "#1E6BFF"
        if d <= -0.25:
            return "#6FA8FF"
        if d < 0.25:
            return "#7C8FA6"
        if d < 0.60:
            return "#FFA36C"
        return "#FF3B30"

    colors = [_dcolor(float(d)) for d in ds]
    fig = go.Figure()
    fig.add_trace(go.Scatter3d(
        x=xs, y=ys, z=zs, mode="markers",
        marker=dict(size=1.7, color=colors, opacity=0.95),
        name="WALL POINTS", hoverinfo="skip",
    ))
    for d in FRAMES[i]["detections"]:
        th = math.radians(d["theta_deg"])
        rr = 50.0 + d["amplitude_mm"]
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
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        paper_bgcolor="#000000", plot_bgcolor="#000000",
        scene=dict(
            bgcolor="#000000",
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
        showlegend=False, uirevision="cloud",
    )
    return fig


def signal_figure(i):
    t = FRAMES[i]["t_s"]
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
                             mode="lines", name="LEFT WHEEL", line=dict(color=COL_ORANGE, width=1.0, dash="dot")),
                  row=2, col=1)
    fig.add_trace(go.Scatter(x=odom_t[osel], y=np.asarray(ODOM["right_vel_mps"])[osel],
                             mode="lines", name="RIGHT WHEEL", line=dict(color=COL_BLUE, width=1.0, dash="dot")),
                  row=2, col=1)
    fig.add_vline(x=t, line=dict(color="white", width=0.8, dash="dash"))
    fig.update_layout(
        margin=dict(l=38, r=8, t=8, b=24), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=COL_MUTED, size=9),
        legend=dict(orientation="h", y=1.02, x=0, font=dict(size=8, color=COL_MUTED)),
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
            html.Span(f"CUMULATIVE UNIQUE DEFECTS  {len(UI['detected_defects'])}", className="muted small"),
            html.Span(f"GT  {len(GT)}", className="muted small"),
        ], className="defect-foot"),
    ])


def kpi_html(i):
    f = FRAMES[i]
    amps = [abs(d["amplitude_mm"]) for d in f["detections"]] or [0.0]
    return [
        html.Div([html.Span("FRAME", className="kpi-label"),
                  html.Span(f"{i+1:03d} / {N:03d}", className="kpi-value")], className="kpi"),
        html.Div([html.Span("TIME", className="kpi-label"),
                  html.Span(f"{f['t_s']:.1f} s", className="kpi-value")], className="kpi"),
        html.Div([html.Span("AXIAL", className="kpi-label"),
                  html.Span(f"{f['z_est_mm']:.0f} mm", className="kpi-value")], className="kpi"),
        html.Div([html.Span("DEFECTS", className="kpi-label"),
                  html.Span(f"{len(f['detections'])}", className="kpi-value " +
                            ("warn" if f["detections"] else "ok"))], className="kpi"),
        html.Div([html.Span("MAX |Δr|", className="kpi-label"),
                  html.Span(f"{max(amps):.2f} mm", className="kpi-value")], className="kpi"),
        html.Div([html.Span("SENSORS", className="kpi-label"),
                  html.Span("CAM 5 · IMU 200 · ODOM 50", className="kpi-value small")], className="kpi"),
    ]


app = Dash(__name__, title="3D scaner", assets_folder=str(ROOT / "assets"))


@app.server.after_request
def _no_cache(resp):
    # The demo is served from a dev server; never let Edge keep a stale bundle
    # after the simulation dataset or layout changes.
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp
app.layout = html.Div([
    html.Link(rel="icon", href="/assets/icon.ico"),
    dcc.Store(id="boot", data=22),
    dcc.Store(id="frame", data=22),
    dcc.Store(id="playing", data=False),
    dcc.Interval(id="tick", interval=200, n_intervals=0, disabled=True),
    html.Header([
        html.Div([
            html.Img(src="/assets/icon_64.png", className="brand-mark", alt="3D scaner"),
            html.Div([
                html.Div("3D scaner", className="brand-title"),
                html.Div("RING LASER · MONO CAMERA · DIGITAL REPLAY", className="brand-sub"),
            ]),
        ], className="brand"),
        html.Div([
            html.Span("● LIVE REPLAY", className="live"),
            html.Span("3D scaner v1.0", className="mono muted small"),
        ], className="header-right"),
    ], className="topbar"),
    html.Div(kpi_html(22), id="kpi", className="kpi-strip"),
    html.Main([
        html.Div([
            _panel("RAW CAMERA / RING EXTRACTION", "CAMERA 1280×720 · ring overlay", "camera-graph", "camera-panel"),
            _panel("3D POINT CLOUD / Δr COLOR", "blue=dent · gray=normal · red=bump · drag to rotate", "cloud-graph", "cloud-panel"),
        ], className="left-col"),
        html.Div([
            html.Div([
                html.Div([html.Div("RAW SENSOR DATA", className="panel-title"),
                          html.Div("time-synchronised snapshot", className="panel-sub")], className="panel-head"),
                html.Div(id="sensor-panel", className="panel-body"),
            ], className="panel sensor-panel"),
            html.Div([
                html.Div([html.Div("DEFECT DECISION", className="panel-title"),
                          html.Div("per-frame detection / confidence", className="panel-sub")], className="panel-head"),
                html.Div(id="defect-panel", className="panel-body"),
            ], className="panel defect-panel"),
            _panel("IMU / WHEEL ODOM", "200 Hz IMU · 50 Hz wheel odom", "signal-graph", "signal-panel"),
        ], className="right-col"),
    ], className="main-grid"),
    html.Footer([
        html.Button("▶ PLAY", id="play", n_clicks=0, className="play-btn"),
        html.Div([
            dcc.Slider(id="slider", min=0, max=N - 1, value=22, step=1,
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
            html.Span(id="time-label", className="mono time-label"),
        ], className="timeline-right"),
    ], className="footer"),
], className="app")


@app.callback(Output("tick", "disabled"), Input("playing", "data"))
def toggle_tick(playing):
    # Only run the timer while playback is active. A paused page must not
    # re-render or poll the server, otherwise the browser tab keeps flashing.
    return not bool(playing)


@app.callback(
    Output("frame", "data"),
    Output("playing", "data"),
    Output("slider", "value"),
    Output("play", "children"),
    Input("tick", "n_intervals"),
    Input("play", "n_clicks"),
    Input("slider", "value"),
    Input("speed", "value"),
    State("frame", "data"),
    State("playing", "data"),
)
def advance(tick, play_clicks, slider, speed, frame, playing):
    trigger = ctx.triggered_id
    frame = int(frame or 0)
    if trigger == "play":
        if not play_clicks:
            return no_update, no_update, no_update, no_update
        playing = not bool(playing)
        label = "⏸ PAUSE" if playing else "▶ PLAY"
        return frame, playing, frame, label
    if trigger == "slider":
        return int(slider), False, int(slider), "▶ PLAY"
    if trigger == "tick" and playing:
        if speed == 0.5 and tick % 2:
            return no_update, no_update, no_update, no_update
        step = max(1, int(float(speed)))
        nxt = (frame + step) % N
        return nxt, True, nxt, "⏸ PAUSE"
    if trigger == "tick":
        return no_update, no_update, no_update, no_update
    return no_update, no_update, no_update, no_update


@app.callback(
    Output("camera-graph", "figure"),
    Output("cloud-graph", "figure"),
    Output("signal-graph", "figure"),
    Output("sensor-panel", "children"),
    Output("defect-panel", "children"),
    Output("kpi", "children"),
    Output("time-label", "children"),
    Input("boot", "data"),
    Input("frame", "data"),
)
def render(boot, frame):
    i = frame if frame is not None else boot
    i = max(0, min(int(i or 0), N - 1))
    f = FRAMES[i]
    return (camera_figure(i), cloud_figure(i), signal_figure(i),
            sensor_html(i), defect_html(i), kpi_html(i),
            f"{f['t_s']:.1f} s / {FRAMES[-1]['t_s']:.1f} s")


if __name__ == "__main__":
    # Waitress is a production WSGI server and does not die when a browser
    # closes a keep-alive connection (the Flask dev server did).
    from waitress import serve
    print("Replay console: http://127.0.0.1:8050/", flush=True)
    serve(app.server, host="127.0.0.1", port=8050, threads=4)
