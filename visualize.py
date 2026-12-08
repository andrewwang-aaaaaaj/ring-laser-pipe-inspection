# -*- coding: utf-8 -*-
"""Static dashboard and self-contained interactive HTML for ring-laser simulation."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from src.pipeline import reconstruct_frame

# ---------------------------------------------------------------- palette
BG = (11, 18, 32)
PANEL = (17, 28, 47)
BORDER = (31, 42, 68)
TEXT = (229, 231, 235)
MUTED = (148, 163, 184)
TEAL = (45, 212, 191)
ORANGE = (245, 158, 11)
RED = (239, 68, 68)
BLUE = (59, 130, 246)

FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_B = "C:/Windows/Fonts/msyhbd.ttc"


def font(size: int, bold: bool = False):
    return ImageFont.truetype(FONT_B if bold else FONT, size=size)


def rounded(draw, xy, radius=14, fill=PANEL, outline=BORDER, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def cmap(values, vmin=-1.5, vmax=1.5):
    t = np.clip((np.asarray(values, dtype=float) - vmin) / (vmax - vmin), 0, 1)
    c = np.zeros(t.shape + (3,), dtype=float)
    lo = t < 0.5
    c[lo] = np.stack([
        37 + (248 - 37) * (t[lo] * 2),
        99 + (250 - 99) * (t[lo] * 2),
        235 + (252 - 235) * (t[lo] * 2),
    ], axis=-1)
    hi = ~lo
    c[hi] = np.stack([
        248 + (220 - 248) * ((t[hi] - 0.5) * 2),
        250 + (38 - 250) * ((t[hi] - 0.5) * 2),
        252 + (38 - 252) * ((t[hi] - 0.5) * 2),
    ], axis=-1)
    return c.astype(np.uint8)


def fit_image(img: Image.Image, box):
    x, y, w, h = box
    r = min(w / img.width, h / img.height)
    nw, nh = max(1, int(img.width * r)), max(1, int(img.height * r))
    return img.resize((nw, nh), Image.Resampling.LANCZOS), (x + (w - nw) // 2, y + (h - nh) // 2)


def load_data(dataset_dir: Path, run_dir: Path):
    summary = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    npz = np.load(run_dir / "reconstruction.npz")
    return summary, metrics, npz


def camera_panel(draw, panel, dataset_dir: Path, summary, z_target=118.0):
    x, y, w, h = panel
    rounded(draw, (x, y, x + w, y + h))
    draw.text((x + 18, y + 12), "相机图 + 提取环线", font=font(18, True), fill=TEXT)
    draw.text((x + 18, y + 38), f"z = {z_target:.0f} mm  ·  green = centreline", font=font(12), fill=MUTED)

    idx = int(np.argmin([abs(f["z_mm"] - z_target) for f in summary["frames"]]))
    rec = reconstruct_frame(dataset_dir / "frames" / f"frame_{idx:03d}.png",
                            dataset_dir / "meta" / f"frame_{idx:03d}.json")
    rgb = rec["rgb"]
    uv = rec["uv"]
    delta = rec["delta"]
    img = Image.fromarray(rgb)

    main, (mx, my) = fit_image(img, (x + 18, y + 66, w - 210, h - 88))
    draw.rectangle((mx - 1, my - 1, mx + main.width, my + main.height), outline=(45, 60, 86))
    draw._image.paste(main, (mx, my))

    # overlay
    ox, oy = mx, my
    for (u, v), d in zip(uv, delta):
        if not (np.isfinite(u) and np.isfinite(v)):
            continue
        px = ox + int(round(u * main.width / rgb.shape[1]))
        py = oy + int(round(v * main.height / rgb.shape[0]))
        if 0 <= px < ox + main.width and 0 <= py < oy + main.height:
            color = (45, 212, 191) if abs(d) < 0.25 else (250, 204, 21) if d > 0 else (248, 113, 113)
            draw.ellipse((px - 1, py - 1, px + 1, py + 1), fill=color)

    # zoom crop around the ring
    cx, cy = rec["center"]
    half = 190
    crop = img.crop((max(0, int(cx - half)), max(0, int(cy - half)),
                     min(img.width, int(cx + half)), min(img.height, int(cy + half))))
    crop = crop.resize((200, 200), Image.Resampling.LANCZOS)
    ix, iy = x + w - 220, y + 70
    draw.rectangle((ix - 1, iy - 1, ix + 201, iy + 201), outline=(45, 60, 86))
    draw._image.paste(crop, (ix, iy))
    # zoom points
    for (u, v), d in zip(uv, delta):
        if not (np.isfinite(u) and np.isfinite(v)):
            continue
        px = ix + int(round((u - (cx - half)) * 200 / (2 * half)))
        py = iy + int(round((v - (cy - half)) * 200 / (2 * half)))
        if ix <= px < ix + 200 and iy <= py < iy + 200:
            color = (45, 212, 191) if abs(d) < 0.25 else (250, 204, 21) if d > 0 else (248, 113, 113)
            draw.ellipse((px - 1, py - 1, px + 1, py + 1), fill=color)
    draw.text((ix, iy + 208), "局部 1.05×", font=font(11), fill=MUTED)
    draw.text((x + 18, y + h - 20), "绿线：几何反演点；黄/红：凸/凹候选", font=font(11), fill=MUTED)


def heatmap_panel(draw, panel, npz, metrics):
    x, y, w, h = panel
    rounded(draw, (x, y, x + w, y + h))
    draw.text((x + 18, y + 12), "Δr(θ, z) 缺陷图", font=font(18, True), fill=TEXT)
    draw.text((x + 18, y + 38), "mm  ·  blue = dent  ·  red = bump", font=font(12), fill=MUTED)
    b = metrics["defect_peaks"][0]
    d = metrics["defect_peaks"][1]
    draw.text((x + 18, y + 54),
              f"peak  bump {b['height_rec_mm']:+.2f}  /  dent {d['height_rec_mm']:+.2f} mm",
              font=font(10), fill=(203, 213, 225))

    grid = npz["delta_map"]
    z = npz["z_grid"]
    theta = np.degrees(npz["theta_grid"])
    plot = (x + 50, y + 70, w - 95, h - 112)
    px, py, pw, ph = plot

    arr = np.clip((grid - (-1.5)) / 3.0, 0, 1)
    rgb = cmap(grid, -1.5, 1.5)
    im = Image.fromarray(rgb).resize((pw, ph), Image.Resampling.BICUBIC)
    draw._image.paste(im, (px, py))
    draw.rectangle((px, py, px + pw, py + ph), outline=(45, 60, 86))

    # axes
    for t in [0, 90, 180, 270, 360]:
        xx = px + int(t / 360 * pw)
        draw.line((xx, py + ph, xx, py + ph + 5), fill=MUTED)
        draw.text((xx - 10, py + ph + 8), str(t), font=font(10), fill=MUTED)
    for zz in [0, 100, 200, 300]:
        yy = py + ph - int(zz / 300 * ph)
        draw.line((px - 5, yy, px, yy), fill=MUTED)
        draw.text((px - 38, yy - 7), str(zz), font=font(10), fill=MUTED)
    draw.text((px + pw // 2 - 30, py + ph + 26), "θ (deg)", font=font(11), fill=MUTED)
    draw.text((x + 8, py + ph // 2 - 5), "z", font=font(11), fill=MUTED)

    # defect markers
    for th, zz, lab in [(42, 118, "bump"), (205, 205, "dent"), (315, 78, "step")]:
        xx = px + int(th / 360 * pw)
        yy = py + ph - int(zz / 300 * ph)
        draw.ellipse((xx - 9, yy - 9, xx + 9, yy + 9), outline=(255, 255, 255), width=2)
        draw.text((xx + 11, yy - 18), lab, font=font(11, True), fill=(255, 255, 255),
                  stroke_width=2, stroke_fill=(10, 16, 28))

    # colorbar
    cbx, cby, cbw, cbh = px + pw + 16, py, 14, ph
    cb = np.linspace(1.5, -1.5, cbh).reshape(cbh, 1)
    cb_rgb = cmap(cb, -1.5, 1.5).repeat(cbw, axis=1)
    draw._image.paste(Image.fromarray(cb_rgb), (cbx, cby))
    draw.rectangle((cbx, cby, cbx + cbw, cby + cbh), outline=(45, 60, 86))
    for v in [1.5, 0.0, -1.5]:
        yy = cby + int((1.5 - v) / 3.0 * cbh)
        draw.line((cbx + cbw, yy, cbx + cbw + 4, yy), fill=MUTED)
        draw.text((cbx + cbw + 6, yy - 7), f"{v:+.1f}", font=font(10), fill=MUTED)

def cloud_panel(draw, panel, npz):
    x, y, w, h = panel
    rounded(draw, (x, y, x + w, y + h))
    draw.text((x + 18, y + 12), "3D 点云（按 Δr 着色）", font=font(18, True), fill=TEXT)
    draw.text((x + 18, y + 38), "rotate -35° / tilt 20°  ·  drag in HTML version", font=font(12), fill=MUTED)

    pts = npz["points"]
    d = npz["delta_points"]
    sx, sy, sz = pts[:, 0], pts[:, 1], pts[:, 2]

    a = np.deg2rad(-35.0)
    xr = sx * np.cos(a) - sy * np.sin(a)
    yr = sx * np.sin(a) + sy * np.cos(a)
    vx = xr
    vy = -sz * 0.95 + yr * 0.32

    px, py, pw, ph = x + 40, y + 72, w - 80, h - 108
    vx0, vx1 = vx.min(), vx.max()
    vy0, vy1 = vy.min(), vy.max()
    scale = min(pw / (vx1 - vx0 + 1e-6), ph / (vy1 - vy0 + 1e-6)) * 0.92
    ox = px + (pw - (vx1 - vx0) * scale) / 2 - vx0 * scale
    oy = py + (ph - (vy1 - vy0) * scale) / 2 - vy0 * scale

    # longitudinal guides, to read the cloud as a cylinder rather than 8 rings
    for th0 in np.linspace(0, 2 * np.pi, 18, endpoint=False):
        x0, y0 = 50.0 * np.cos(th0), 50.0 * np.sin(th0)
        X0 = x0 * np.cos(a) - y0 * np.sin(a)
        Y0 = x0 * np.sin(a) + y0 * np.cos(a)
        p0 = (ox + X0 * scale, oy + (0.0 * 0.95 + Y0 * 0.32) * scale)
        p1 = (ox + X0 * scale, oy + (-300.0 * 0.95 + Y0 * 0.32) * scale)
        draw.line([p0, p1], fill=(30, 44, 66), width=1)

    # pipe end rings
    th = np.linspace(0, 2 * np.pi, 160)
    for zz in [0.0, 300.0]:
        rr = 50.0
        rx, ry = rr * np.cos(th), rr * np.sin(th)
        rr_x = rx * np.cos(a) - ry * np.sin(a)
        rr_y = -np.full_like(th, zz) * 0.95 + (rx * np.sin(a) + ry * np.cos(a)) * 0.32
        poly = [(ox + X * scale, oy + Y * scale) for X, Y in zip(rr_x, rr_y)]
        draw.line(poly, fill=(51, 65, 85), width=2)

    order = np.argsort(yr)
    rgb = cmap(d, -1.5, 1.5)
    for i in order:
        px_i = ox + vx[i] * scale
        py_i = oy + vy[i] * scale
        if px <= px_i < px + pw and py <= py_i < py + ph:
            c = tuple(int(v) for v in rgb[i])
            draw.ellipse((px_i - 1.1, py_i - 1.1, px_i + 1.1, py_i + 1.1), fill=c)

    # simple legend
    lx, ly = px + pw - 145, py + 8
    for j, (lab, val) in enumerate([("+1.5", 1.5), ("0", 0.0), ("-1.5", -1.5)]):
        c = tuple(int(v) for v in cmap(np.array([val]), -1.5, 1.5)[0])
        draw.rectangle((lx, ly + j * 18, lx + 10, ly + j * 18 + 10), fill=c)
        draw.text((lx + 15, ly + j * 18 - 3), lab, font=font(10), fill=MUTED)
    draw.text((x + 18, y + h - 20), f"{len(pts):,} points  ·  PLY: outputs/run1/reconstruction.ply",
              font=font(11), fill=MUTED)


def section_panel(draw, panel, npz, metrics):
    x, y, w, h = panel
    rounded(draw, (x, y, x + w, y + h))
    draw.text((x + 18, y + 12), "截面半径与基准", font=font(18, True), fill=TEXT)
    draw.text((x + 18, y + 38), "solid = reconstructed  ·  dashed = Fourier baseline", font=font(12), fill=MUTED)

    theta = np.degrees(npz["theta_grid"])
    z = npz["z_grid"]
    r_map = npz["r_map"]
    f_map = npz["r_fit_map"]

    # two small sections
    left = (x + 18, y + 68, 420, 112)
    for n, (target, title) in enumerate([(118, "z = 118 mm · bump"), (205, "z = 205 mm · dent")]):
        px, py, pw, ph = left[0], left[1] + n * 136, left[2], left[3]
        idx = int(np.argmin(np.abs(z - target)))
        draw.text((px, py - 14), title, font=font(11, True), fill=TEAL if n == 0 else ORANGE)
        draw.rectangle((px, py, px + pw, py + ph), outline=(38, 52, 76))
        lo, hi = 47.0, 53.0
        for k in range(1, 4):
            yy = py + ph - int((k * 2.0) / (hi - lo) * ph)
            draw.line((px, yy, px + pw, yy), fill=(28, 40, 60))
            draw.text((px - 28, yy - 6), f"{lo + k * 2:.0f}", font=font(9), fill=MUTED)
        for t in [0, 90, 180, 270, 360]:
            xx = px + int(t / 360 * pw)
            draw.line((xx, py + ph, xx, py + ph + 4), fill=MUTED)
            if n == 1:
                draw.text((xx - 10, py + ph + 6), str(t), font=font(9), fill=MUTED)
        rr = r_map[idx]
        ff = f_map[idx]
        pts_r = [(px + int(t / 360 * pw), py + ph - int(np.clip((v - lo) / (hi - lo), 0, 1) * ph)) for t, v in zip(theta, rr)]
        pts_f = [(px + int(t / 360 * pw), py + ph - int(np.clip((v - lo) / (hi - lo), 0, 1) * ph)) for t, v in zip(theta, ff)]
        draw.line(pts_f, fill=(100, 116, 139), width=1)
        draw.line(pts_r, fill=TEAL if n == 0 else ORANGE, width=2)
        th_mark = 42 if n == 0 else 205
        xx = px + int(th_mark / 360 * pw)
        draw.line((xx, py, xx, py + ph), fill=(255, 255, 255), width=1)
        draw.text((xx + 3, py + 2), "defect", font=font(9), fill=(255, 255, 255))

    # metrics cards
    mx = x + 460
    items = [
        ("Δr MAE", f"{metrics['delta_mae_mm']:.3f}", "mm", TEAL),
        ("Δr RMSE", f"{metrics['delta_rmse_mm']:.3f}", "mm", TEAL),
        ("Bump", f"{metrics['defect_peaks'][0]['height_rec_mm']:+.2f}", "mm", ORANGE),
        ("Dent", f"{metrics['defect_peaks'][1]['height_rec_mm']:+.2f}", "mm", RED),
        ("Points", f"{metrics['n_points']:,}", "", BLUE),
        ("Frames", f"{metrics['frame_count']}", "", BLUE),
    ]
    for i, (lab, val, unit, col) in enumerate(items):
        cx = mx + (i % 2) * 140
        cy = y + 74 + (i // 2) * 92
        draw.rounded_rectangle((cx, cy, cx + 126, cy + 76), radius=10, fill=(13, 23, 40), outline=(38, 52, 76))
        draw.text((cx + 10, cy + 8), lab, font=font(10), fill=MUTED)
        draw.text((cx + 10, cy + 26), val, font=font(21, True), fill=col)
        if unit:
            draw.text((cx + 92, cy + 34), unit, font=font(10), fill=MUTED)
    draw.text((x + 18, y + h - 20), "指标为 8 帧合成数据；真实标定后需重测。", font=font(11), fill=MUTED)


def make_dashboard(dataset_dir: Path, run_dir: Path, out_png: Path, out_html: Path):
    summary, metrics, npz = load_data(dataset_dir, run_dir)
    W, H = 1600, 1000
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw._image = img

    draw.rectangle((0, 0, W, 96), fill=(15, 26, 46))
    draw.text((40, 24), "环形激光管道内壁检测 · 虚拟仿真", font=font(34, True), fill=TEXT)
    draw.text((40, 70), "合成管道  |  DN100-like  |  R=50 mm  |  Δr = r − r_fit  |  Python + NumPy + Pillow",
              font=font(15), fill=MUTED)
    draw.text((W - 260, 36), "RING LASER / SIM", font=font(14, True), fill=TEAL)
    draw.text((W - 260, 58), "2026-12  ·  demo", font=font(11), fill=MUTED)

    camera_panel(draw, (30, 112, 760, 390), dataset_dir, summary, 118.0)
    heatmap_panel(draw, (810, 112, 760, 390), npz, metrics)
    cloud_panel(draw, (30, 522, 760, 438), npz)
    section_panel(draw, (810, 522, 760, 438), npz, metrics)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    make_html(dataset_dir, run_dir, out_html, summary, metrics, npz)
    return out_png, out_html


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>环形激光管道内壁检测 · 虚拟仿真</title>
<style>
:root{--bg:#0b1220;--panel:#111c2f;--border:#1f2a44;--text:#e5e7eb;--muted:#94a3b8;--teal:#2dd4bf;--orange:#f59e0b;--red:#ef4444}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--text);font-family:"Microsoft YaHei",system-ui,sans-serif}
header{padding:22px 30px 16px;border-bottom:1px solid var(--border);background:#0f1a2e}
h1{margin:0;font-size:28px;letter-spacing:.5px} .sub{color:var(--muted);margin-top:7px;font-size:13px}
.wrap{display:grid;grid-template-columns:1.25fr .95fr;gap:18px;padding:18px 30px 30px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:16px;padding:14px}
.card h2{font-size:15px;margin:0 0 10px;color:var(--text)} .hint{font-size:11px;color:var(--muted);margin-top:4px}
#cloud{width:100%;height:520px;display:block;cursor:grab} #heat{width:100%;height:300px;display:block}
#section{width:100%;height:260px;display:block;margin-top:8px}
.kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}
.kpi{background:#0d1728;border:1px solid #263650;border-radius:10px;padding:9px}
.kpi .lab{font-size:10px;color:var(--muted)} .kpi .val{font-size:19px;font-weight:700;margin-top:2px}
.kpi .unit{font-size:10px;color:var(--muted);margin-left:3px}
img{max-width:100%;border-radius:10px;border:1px solid #263650}
.foot{color:var(--muted);font-size:11px;padding:0 30px 24px}
</style>
</head>
<body>
<header><h1>环形激光管道内壁检测 · 虚拟仿真</h1><div class="sub">合成管道 · DN100-like · R=50 mm · 8 帧 · Δr = r − r_fit</div></header>
<div class="wrap">
 <div class="card"><h2>3D 点云 / 拖动旋转 / 滚轮缩放</h2><canvas id="cloud"></canvas><div class="hint">颜色：蓝=凹，红=凸；灰线圈=管端。</div></div>
 <div class="card"><h2>Δr(θ,z) 热图 / 点击选截面</h2><canvas id="heat"></canvas><canvas id="section"></canvas>
  <div class="kpis">
   <div class="kpi"><div class="lab">Δr MAE</div><div class="val" id="mae"></div></div>
   <div class="kpi"><div class="lab">Δr RMSE</div><div class="val" id="rmse"></div></div>
   <div class="kpi"><div class="lab">点数</div><div class="val" id="npts"></div></div>
  </div>
  <div class="hint" id="sectionLabel">z = 118 mm · bump</div>
 </div>
 <div class="card"><img id="cam" alt="camera"><div class="hint">相机图：合成红色激光环（z=118 mm）。</div></div>
 <div class="card"><h2>如何读这张图</h2><div class="hint" style="font-size:12px;line-height:1.8">
  1. 环线中心线经射线-平面三角化变成 3D 点；<br>
  2. 以 Fourier 低阶项拟合理想椭圆/锥度，得到 r_fit；<br>
  3. Δr = r − r_fit，正值为凸、负值为凹；<br>
  4. 8 帧沿 z 拼接，得到柱面展开缺陷图。<br><br>
  本页是几何仿真，不含真实相机标定、折射、泥水与激光散斑。
 </div></div>
</div>
<div class="foot">数据：outputs/dataset（8 帧，合成） · 结果：outputs/run1/reconstruction.npz · 指标：outputs/run1/metrics.json</div>
<script>
const DATA = __DATA__;
const IMG = "data:image/jpeg;base64,__IMAGE__";
document.getElementById('cam').src = IMG;
document.getElementById('mae').textContent = DATA.metrics.delta_mae_mm.toFixed(3);
document.getElementById('rmse').textContent = DATA.metrics.delta_rmse_mm.toFixed(3);
document.getElementById('npts').textContent = DATA.metrics.n_points.toLocaleString();

const cloud = document.getElementById('cloud');
const cctx = cloud.getContext('2d');
const heat = document.getElementById('heat');
const hctx = heat.getContext('2d');
const sec = document.getElementById('section');
const sctx = sec.getContext('2d');

function fitCanvas(c){
  const r = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if(c.width !== Math.floor(w*r) || c.height !== Math.floor(h*r)){
    c.width = Math.floor(w*r); c.height = Math.floor(h*r);
  }
  const ctx = c.getContext('2d');
  ctx.setTransform(r,0,0,r,0,0);
  return {w,h,ctx};
}

const pts = DATA.points; // [x,y,z,delta]
let rot = -0.6, tilt = 0.35, zoom = 1.0, dragging=false, lx=0, ly=0;

function drawCloud(){
  const {w,h,ctx} = fitCanvas(cloud);
  ctx.clearRect(0,0,w,h);
  const cx=w/2, cy=h/2+20;
  const ca=Math.cos(rot), sa=Math.sin(rot), ct=Math.cos(tilt), st=Math.sin(tilt);
  const proj=[];
  for(const p of pts){
    const x=p[0], y=p[1], z=p[2], d=p[3];
    let X=x*ca-y*sa, Y=x*sa+y*ca;
    let sx=X, sy=-z*0.95 + Y*st;
    proj.push([sx,sy,d,Y]);
  }
  let minx=1e9,maxx=-1e9,miny=1e9,maxy=-1e9;
  for(const p of proj){minx=Math.min(minx,p[0]);maxx=Math.max(maxx,p[0]);miny=Math.min(miny,p[1]);maxy=Math.max(maxy,p[1]);}
  const s=Math.min((w-70)/(maxx-minx+1e-6),(h-70)/(maxy-miny+1e-6))*0.92*zoom;
  const ox=cx-(minx+maxx)/2*s, oy=cy-(miny+maxy)/2*s;
  // longitudinal guides
  const per = 720;
  ctx.strokeStyle='rgba(45,212,191,0.13)'; ctx.lineWidth=1;
  for(let j=0;j<per;j+=30){
    ctx.beginPath();
    for(let i=0;i<proj.length/per;i++){
      const p=proj[i*per+j]; const X=ox+p[0]*s, Y=oy+p[1]*s;
      if(i===0)ctx.moveTo(X,Y); else ctx.lineTo(X,Y);
    }
    ctx.stroke();
  }
  proj.sort((a,b)=>a[3]-b[3]);
  for(const p of proj){
    const px=ox+p[0]*s, py=oy+p[1]*s;
    if(px<0||px>w||py<0||py>h) continue;
    const t=Math.max(-1,Math.min(1,p[2]/1.5));
    let r,g,b;
    if(t<0){const u=1+t; r=37+211*u; g=99+151*u; b=235+17*u;}
    else {r=248-28*t; g=250-212*t; b=252-214*t;}
    ctx.fillStyle=`rgb(${r|0},${g|0},${b|0})`;
    ctx.beginPath(); ctx.arc(px,py,1.4,0,6.283); ctx.fill();
  }
  // axes labels
  ctx.fillStyle='#94a3b8'; ctx.font='11px Microsoft YaHei';
  ctx.fillText('Z →', w-50, 24); ctx.fillText('θ', 18, 24);
}
cloud.addEventListener('pointerdown',e=>{dragging=true;lx=e.clientX;ly=e.clientY;cloud.setPointerCapture(e.pointerId);});
cloud.addEventListener('pointermove',e=>{if(!dragging)return;rot+=(e.clientX-lx)*0.008;tilt=Math.max(-0.2,Math.min(1.1,tilt+(e.clientY-ly)*0.006));lx=e.clientX;ly=e.clientY;drawCloud();});
cloud.addEventListener('pointerup',()=>{dragging=false;});
cloud.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(0.5,Math.min(2.5,zoom*(e.deltaY>0?0.92:1.08)));drawCloud();},{passive:false});

const theta = DATA.theta_deg, zgrid = DATA.z_grid, dmap = DATA.delta_map;
let selectedZ = 118.0;
function heatIndex(x,y,w,h){
  const t=(x/w)*360, z=300-(y/h)*300; return [t,z];
}
function drawHeat(){
  const {w,h,ctx} = fitCanvas(heat);
  ctx.clearRect(0,0,w,h);
  const padL=42,padB=30,padT=12,padR=12;
  const pw=w-padL-padR, ph=h-padT-padB;
  const rows=dmap.length, cols=dmap[0].length;
  for(let i=0;i<rows;i++){
    for(let j=0;j<cols;j++){
      const v=dmap[i][j];
      const t=Math.max(-1,Math.min(1,v/1.5));
      let r,g,b;
      if(t<0){const u=1+t; r=37+211*u; g=99+151*u; b=235+17*u;}
      else {r=248-28*t; g=250-212*t; b=252-214*t;}
      ctx.fillStyle=`rgb(${r|0},${g|0},${b|0})`;
      ctx.fillRect(padL+j*pw/cols, padT+(rows-1-i)*ph/rows, pw/cols+0.6, ph/rows+0.6);
    }
  }
  ctx.strokeStyle='#263650'; ctx.strokeRect(padL,padT,pw,ph);
  ctx.fillStyle='#94a3b8'; ctx.font='10px Microsoft YaHei';
  for(const t of [0,90,180,270,360]){const x=padL+t/360*pw; ctx.fillText(t, x-8, padT+ph+16);}
  for(const z of [0,100,200,300]){const y=padT+ph-z/300*ph; ctx.fillText(z, 8, y+3);}
  // markers
  for(const [th,z,lab] of [[42,118,'bump'],[205,205,'dent'],[315,78,'step']]){
    const x=padL+th/360*pw, y=padT+ph-z/300*ph;
    ctx.strokeStyle='#fff'; ctx.lineWidth=2; ctx.beginPath(); ctx.arc(x,y,8,0,6.283); ctx.stroke();
    ctx.font='bold 11px Microsoft YaHei'; ctx.lineWidth=3; ctx.strokeStyle='#0b1220';
    ctx.strokeText(lab,x+10,y-6); ctx.fillStyle='#fff'; ctx.fillText(lab,x+10,y-6);
  }
  ctx.fillStyle='#94a3b8'; ctx.fillText('θ (deg)', padL+pw/2-24, h-6);
}
heat.addEventListener('click',e=>{
  const r=heat.getBoundingClientRect();
  const x=e.clientX-r.left, y=e.clientY-r.top;
  const padL=42,padB=30,padT=12,padR=12, w=r.width, h=r.height;
  const pw=w-padL-padR, ph=h-padT-padB;
  if(x>=padL&&x<=padL+pw&&y>=padT&&y<=padT+ph){
    selectedZ=300-(y-padT)/ph*300;
    drawSection();
  }
});

function nearestZIndex(){
  let bi=0,bd=1e9; for(let i=0;i<zgrid.length;i++){const d=Math.abs(zgrid[i]-selectedZ); if(d<bd){bd=d;bi=i;}}
  return bi;
}
function drawSection(){
  const {w,h,ctx}=fitCanvas(sec);
  ctx.clearRect(0,0,w,h);
  const i=nearestZIndex();
  const rmap=DATA.r_map[i], fmap=DATA.r_fit_map[i];
  const padL=42,padB=30,padT=10,padR=12, pw=w-padL-padR, ph=h-padT-padB;
  const lo=47, hi=53;
  ctx.strokeStyle='#263650'; ctx.strokeRect(padL,padT,pw,ph);
  ctx.strokeStyle='#1e2b42'; ctx.lineWidth=1;
  for(let k=1;k<4;k++){const y=padT+ph-k*2/(hi-lo)*ph; ctx.beginPath();ctx.moveTo(padL,y);ctx.lineTo(padL+pw,y);ctx.stroke();}
  ctx.strokeStyle='#64748b'; ctx.beginPath();
  for(let j=0;j<theta.length;j++){const x=padL+theta[j]/360*pw, y=padT+ph-(fmap[j]-lo)/(hi-lo)*ph; if(j===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);} ctx.stroke();
  ctx.strokeStyle='#2dd4bf'; ctx.lineWidth=2; ctx.beginPath();
  for(let j=0;j<theta.length;j++){const x=padL+theta[j]/360*pw, y=padT+ph-(rmap[j]-lo)/(hi-lo)*ph; if(j===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);} ctx.stroke();
  ctx.fillStyle='#94a3b8'; ctx.font='10px Microsoft YaHei';
  for(const t of [0,90,180,270,360]){ctx.fillText(t,padL+t/360*pw-8,padT+ph+15);}
  ctx.fillText('r(θ)', 8, padT+12);
  const lab = Math.abs(zgrid[i]-118)<4 ? 'bump' : Math.abs(zgrid[i]-205)<4 ? 'dent' : 'section';
  document.getElementById('sectionLabel').textContent = `z = ${zgrid[i].toFixed(0)} mm · ${lab}`;
}

window.addEventListener('resize',()=>{drawCloud();drawHeat();drawSection();});
drawCloud(); drawHeat(); drawSection();
</script>
</body>
</html>"""


def make_html(dataset_dir: Path, run_dir: Path, out_html: Path, summary, metrics, npz):
    idx = int(np.argmin([abs(f["z_mm"] - 118.0) for f in summary["frames"]]))
    rgb = np.array(Image.open(dataset_dir / "frames" / f"frame_{idx:03d}.png").convert("RGB"))
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=82, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    pts = np.round(np.column_stack([npz["points"], npz["delta_points"]]), 2)
    data = {
        "points": pts.tolist(),
        "delta_map": np.round(np.nan_to_num(npz["delta_map"], nan=0.0), 3).tolist(),
        "true_map": np.round(np.nan_to_num(npz["true_map"], nan=0.0), 3).tolist(),
        "r_map": np.round(np.nan_to_num(npz["r_map"], nan=50.0), 3).tolist(),
        "r_fit_map": np.round(np.nan_to_num(npz["r_fit_map"], nan=50.0), 3).tolist(),
        "theta_deg": np.round(np.degrees(npz["theta_grid"]), 2).tolist(),
        "z_grid": np.round(npz["z_grid"], 2).tolist(),
        "metrics": metrics,
    }
    text = HTML.replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    text = text.replace("__IMAGE__", b64)
    out_html.write_text(text, encoding="utf-8")
    return out_html


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    make_dashboard(root / "outputs" / "dataset", root / "outputs" / "run1",
                   root / "outputs" / "dashboard.png", root / "outputs" / "dashboard.html")
    print("saved", root / "outputs" / "dashboard.png", root / "outputs" / "dashboard.html")
