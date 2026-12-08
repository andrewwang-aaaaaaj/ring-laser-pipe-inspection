# -*- coding: utf-8 -*-
"""Generate a synthetic ring-laser image sequence with exact ground truth."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .geometry import (
    baseline_radius,
    look_at,
    plane_in_camera,
    project_points,
    radius_at,
    surface_points,
)
from .sim_config import CameraConfig, PipeConfig


def _background(cam: CameraConfig, pipe: PipeConfig, R_wc, t_wc, rng):
    h, w = cam.height, cam.width
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = cam.cx, cam.cy
    rad = np.hypot((xx - cx) / (0.62 * w), (yy - cy) / (0.62 * h))

    base = 26.0 + 20.0 * np.exp(-1.6 * rad ** 2)
    texture = rng.normal(0.0, 1.0, (h, w))
    texture = np.array(
        Image.fromarray(((texture - texture.min()) / (np.ptp(texture) + 1e-9) * 255).astype(np.uint8))
        .filter(ImageFilter.GaussianBlur(2.0))
    ).astype(float)
    base = base + 0.22 * (texture - 128.0)
    base = base * (0.85 + 0.25 * np.exp(-0.8 * rad ** 2))

    img = np.zeros((h, w, 3), dtype=float)
    img[..., 0] = base * 1.02 + 4.0
    img[..., 1] = base * 0.93 + 2.0
    img[..., 2] = base * 0.84

    # Faint concentric cross-sections of the pipe wall: gives depth cues.
    for z in np.linspace(0.0, pipe.length_mm, 7):
        theta = np.linspace(0, 2 * np.pi, 360, endpoint=False)
        pts, _ = surface_points(theta, np.full_like(theta, z), pipe)
        uv, _, valid = project_points(pts, cam, R_wc, t_wc)
        if valid.sum() < 3:
            continue
        pts2 = uv[valid]
        # draw a thin polygon outline by nearest-neighbour plotting
        for x, y in pts2[::2]:
            xi, yi = int(round(x)), int(round(y))
            if 1 <= xi < w - 1 and 1 <= yi < h - 1:
                img[yi - 1:yi + 2, xi - 1:xi + 2] += np.array([5.0, 4.5, 4.0])

    # Far opening: darker disk.
    theta = np.linspace(0, 2 * np.pi, 360, endpoint=False)
    pts, _ = surface_points(theta, np.full_like(theta, pipe.length_mm), pipe)
    uv, _, valid = project_points(pts, cam, R_wc, t_wc)
    if valid.sum() > 8:
        poly = [(float(x), float(y)) for x, y in uv[valid]]
        mask = Image.new("L", (w, h), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(mask).polygon(poly, fill=255)
        m = np.array(mask).astype(float) / 255.0
        img = img * (1.0 - 0.55 * m[..., None]) + np.array([4.0, 3.5, 3.0]) * (0.55 * m[..., None])

    return img


def _add_laser(img, uv, intensity, cam: CameraConfig):
    h, w = cam.height, cam.width
    laser = np.zeros((h, w), dtype=float)
    glow = np.zeros((h, w), dtype=float)
    for (u, v), a in zip(uv, intensity):
        if not np.isfinite(u) or not np.isfinite(v):
            continue
        x0, y0 = int(round(u)), int(round(v))
        rad = 4
        if x0 < -rad or x0 > w + rad or y0 < -rad or y0 > h + rad:
            continue
        xs = np.arange(max(0, x0 - rad), min(w, x0 + rad + 1))
        ys = np.arange(max(0, y0 - rad), min(h, y0 + rad + 1))
        if len(xs) == 0 or len(ys) == 0:
            continue
        gx = np.exp(-0.5 * ((xs - u) / 0.85) ** 2)
        gy = np.exp(-0.5 * ((ys - v) / 0.85) ** 2)
        laser[np.ix_(ys, xs)] += a * np.outer(gy, gx)

        rad2 = 8
        xs2 = np.arange(max(0, x0 - rad2), min(w, x0 + rad2 + 1))
        ys2 = np.arange(max(0, y0 - rad2), min(h, y0 + rad2 + 1))
        if len(xs2) and len(ys2):
            gx2 = np.exp(-0.5 * ((xs2 - u) / 2.2) ** 2)
            gy2 = np.exp(-0.5 * ((ys2 - v) / 2.2) ** 2)
            glow[np.ix_(ys2, xs2)] += a * np.outer(gy2, gx2)

    laser = np.clip(laser, 0, None)
    glow = np.clip(glow, 0, None)
    img[..., 0] += 255.0 * laser + 45.0 * glow
    img[..., 1] += 38.0 * laser + 8.0 * glow
    img[..., 2] += 28.0 * laser + 6.0 * glow
    return img


def render_frame(pipe: PipeConfig, cam: CameraConfig, z_mm: float, rng, frame_idx: int):
    R_wc, t_wc = look_at(cam.eye_mm, cam.target_mm, cam.up)
    n_c, d_c = plane_in_camera(
        np.array([0.0, 0.0, z_mm]), np.array([0.0, 0.0, 1.0]), R_wc, t_wc
    )

    theta = np.linspace(0, 2 * np.pi, 2048, endpoint=False)
    pts_w, r_true = surface_points(theta, np.full_like(theta, z_mm), pipe)
    uv, pc, valid = project_points(pts_w, cam, R_wc, t_wc)

    img = _background(cam, pipe, R_wc, t_wc, rng)

    # Laser intensity: slight angular variation + two weak segments (wet/reflective dropouts).
    inten = 0.78 + 0.22 * np.sin(3.0 * theta + 0.7) ** 2
    inten *= np.where((theta > 2.55) & (theta < 2.78), 0.18, 1.0)
    inten *= np.where((theta > 5.15) & (theta < 5.33), 0.35, 1.0)
    inten = inten * (0.92 + 0.08 * rng.random(len(theta)))
    uv_use = uv.copy()
    uv_use[~valid] = np.nan
    img = _add_laser(img, uv_use, inten, cam)

    # sensor noise, exposure, and a mild blur
    img = img * cam.exposure_gain
    img = img + rng.normal(0.0, 3.2, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    pil = Image.fromarray(img).filter(ImageFilter.GaussianBlur(0.55))
    img = np.array(pil)

    r_base = baseline_radius(theta, pipe)
    meta = {
        "frame": frame_idx,
        "image": f"frames/frame_{frame_idx:03d}.png",
        "z_mm": float(z_mm),
        "K": cam.K(),
        "D": [0.0, 0.0, 0.0, 0.0, 0.0],
        "R_wc": R_wc.tolist(),
        "t_wc": list(map(float, t_wc)),
        "laser_plane_n_c": n_c.tolist(),
        "laser_plane_d_c": float(d_c),
        "image_size": [cam.width, cam.height],
        "pipe": pipe.name,
        "radius_mm": pipe.radius_mm,
        "length_mm": pipe.length_mm,
        "ovality_mm": pipe.ovality_mm,
        "defects": [d.to_dict() for d in pipe.defects],
        "camera": {
            "fx": cam.fx, "fy": cam.fy, "cx": cam.cx, "cy": cam.cy,
            "eye_mm": list(cam.eye_mm), "target_mm": list(cam.target_mm),
        },
    }
    gt = {
        "theta": theta,
        "r_true": r_true,
        "r_base": r_base,
        "points_w": pts_w,
        "uv": uv,
    }
    return img, meta, gt


def make_dataset(root: str | Path, frames: int = 12, seed: int = 7,
                 pipe: PipeConfig | None = None, cam: CameraConfig | None = None,
                 z_values=None):
    root = Path(root)
    (root / "frames").mkdir(parents=True, exist_ok=True)
    (root / "meta").mkdir(parents=True, exist_ok=True)
    (root / "gt").mkdir(parents=True, exist_ok=True)

    pipe = pipe or PipeConfig()
    cam = cam or CameraConfig()
    rng = np.random.default_rng(seed)

    if z_values is None:
        zs = np.linspace(0.0, pipe.length_mm, frames)
    else:
        zs = np.asarray(z_values, dtype=float)
        frames = len(zs)
    index = []
    for i, z in enumerate(zs):
        img, meta, gt = render_frame(pipe, cam, float(z), rng, i)
        Image.fromarray(img).save(root / "frames" / f"frame_{i:03d}.png")
        with open(root / "meta" / f"frame_{i:03d}.json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        np.savez_compressed(root / "gt" / f"frame_{i:03d}.npz", **gt)
        index.append({"frame": i, "z_mm": float(z), "image": meta["image"]})

    summary = {
        "pipe": pipe.name,
        "radius_mm": pipe.radius_mm,
        "length_mm": pipe.length_mm,
        "ovality_mm": pipe.ovality_mm,
        "ovality_phase_rad": pipe.ovality_phase_rad,
        "frames": index,
        "defects": [d.to_dict() for d in pipe.defects],
    }
    with open(root / "dataset.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary
