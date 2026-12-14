# -*- coding: utf-8 -*-
"""Synthetic mono camera + conical-mirror ring-laser image formation.

The camera is a calibrated mono camera looking at a 45-degree cone mirror.
For the dataset we use the paraxial cone mapping documented in
``ConeMirrorSpec``.  It keeps the geometry invertible and makes every pixel
radius correspond to a physical wall radius.  Real optical design (ray trace,
mirror thickness, diffraction) is deliberately out of scope for this demo.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from .config import CameraSpec, ConeMirrorSpec, PipeSpec
from .pipe_scene import baseline_radius, radius_at


def rho_from_radius(radius_mm, cam: CameraSpec, cone: ConeMirrorSpec):
    return cone.scale(cam) * (np.asarray(radius_mm, dtype=float) - cone.cone_radius_mm) + cone.rho_center_px


def radius_from_rho(rho_px, cam: CameraSpec, cone: ConeMirrorSpec):
    return cone.cone_radius_mm + (np.asarray(rho_px, dtype=float) - cone.rho_center_px) / cone.scale(cam)


def _background(cam: CameraSpec, rng):
    h, w = cam.height, cam.width
    yy, xx = np.mgrid[0:h, 0:w]
    dx, dy = xx - cam.cx, yy - cam.cy
    rho = np.hypot(dx, dy)
    ang = np.arctan2(dy, dx)

    # Looking down a pipe: dark bore in the middle, rough cast-iron wall
    # outside the ring, and a few circumferential tool marks.
    bore = 1.0 / (1.0 + np.exp((rho - 205.0) / 4.5))
    wall = 1.0 / (1.0 + np.exp(-(rho - 235.0) / 5.0))
    streak = 0.5 + 0.5 * np.sin(17.0 * ang + 0.7 * np.sin(5.0 * ang + 0.3))
    texture = rng.normal(0.0, 1.0, (h, w))
    texture = np.array(
        Image.fromarray(((texture - texture.min()) / (np.ptp(texture) + 1e-9) * 255).astype(np.uint8))
        .filter(ImageFilter.GaussianBlur(2.0))
    ).astype(float)
    base = (24.0 + 34.0 * wall * (0.75 + 0.25 * streak)
            + 0.20 * (texture - 128.0))
    base = base * (1.0 - 0.78 * bore)
    # Slight warm/cool shading so the bore is not a flat black disk.
    base = base + 6.0 * np.exp(-((rho - 218.0) / 9.0) ** 2)
    img = np.zeros((h, w, 3), dtype=float)
    img[..., 0] = base * 1.08 + 3.0
    img[..., 1] = base * 0.94 + 1.5
    img[..., 2] = base * 0.82
    return img


def _add_ring(img, center, rho, intensity):
    h, w = img.shape[:2]
    core = np.zeros((h, w), dtype=float)
    glow = np.zeros((h, w), dtype=float)
    cx, cy = center
    # The ring is sampled at 1440 angles; build x/y from the same angle grid.
    n = len(rho)
    theta = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    xs = cx + rho * np.cos(theta)
    ys = cy + rho * np.sin(theta)
    for x, y, a in zip(xs, ys, intensity):
        if not (np.isfinite(x) and np.isfinite(y) and np.isfinite(a)):
            continue
        x0, y0 = int(round(x)), int(round(y))
        rad = 4
        xa, xb = max(0, x0 - rad), min(w, x0 + rad + 1)
        ya, yb = max(0, y0 - rad), min(h, y0 + rad + 1)
        if xa >= xb or ya >= yb:
            continue
        gx = np.exp(-0.5 * ((np.arange(xa, xb) - x) / 0.80) ** 2)
        gy = np.exp(-0.5 * ((np.arange(ya, yb) - y) / 0.80) ** 2)
        core[np.ix_(np.arange(ya, yb), np.arange(xa, xb))] += a * np.outer(gy, gx)
        rad2 = 8
        xa2, xb2 = max(0, x0 - rad2), min(w, x0 + rad2 + 1)
        ya2, yb2 = max(0, y0 - rad2), min(h, y0 + rad2 + 1)
        if xa2 < xb2 and ya2 < yb2:
            gx2 = np.exp(-0.5 * ((np.arange(xa2, xb2) - x) / 2.4) ** 2)
            gy2 = np.exp(-0.5 * ((np.arange(ya2, yb2) - y) / 2.4) ** 2)
            glow[np.ix_(np.arange(ya2, yb2), np.arange(xa2, xb2))] += a * np.outer(gy2, gx2)
    core = np.clip(core, 0, None)
    glow = np.clip(glow, 0, None)
    img[..., 0] += 255.0 * core + 40.0 * glow
    img[..., 1] += 18.0 * core + 6.0 * glow
    img[..., 2] += 14.0 * core + 5.0 * glow
    return img


@dataclass
class RenderResult:
    image: np.ndarray
    meta: dict
    ground_truth: dict


def render_frame(pipe: PipeSpec, cam: CameraSpec, cone: ConeMirrorSpec,
                 z_mm: float, rng, frame_id: int, stamp_ns: int,
                 z_est_mm: float | None = None) -> RenderResult:
    theta = np.linspace(0.0, 2.0 * np.pi, 1440, endpoint=False)
    r_true = radius_at(theta, np.full_like(theta, z_mm), pipe)
    rho = rho_from_radius(r_true, cam, cone)

    img = _background(cam, rng)

    # Laser intensity: Gaussian beam profile, two weak wet/occluded arcs.
    inten = 0.82 + 0.18 * np.sin(3.0 * theta + 0.4) ** 2
    inten *= np.where((theta > 2.42) & (theta < 2.62), 0.22, 1.0)
    inten *= np.where((theta > 5.22) & (theta < 5.35), 0.35, 1.0)
    inten *= 0.93 + 0.07 * rng.random(len(theta))
    img = _add_ring(img, (cam.cx, cam.cy), rho, inten)

    # Sensor realism: exposure, shot/read noise, slight blur, JPEG later.
    img = img * (10.0 ** (cam.gain_db / 20.0))
    img = img + rng.normal(0.0, 2.6, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    img = np.array(Image.fromarray(img).filter(ImageFilter.GaussianBlur(0.45)))

    r_base = baseline_radius(theta, pipe)
    meta = {
        "frame_id": f"cam_{frame_id:06d}",
        "frame_index": frame_id,
        "stamp_ns": int(stamp_ns),
        "z_true_mm": float(z_mm),
        "z_est_mm": float(z_mm if z_est_mm is None else z_est_mm),
        "camera": {
            "width": cam.width, "height": cam.height,
            "fx": cam.fx, "fy": cam.fy, "cx": cam.cx, "cy": cam.cy,
            "K": cam.K(), "D": list(cam.distortion),
            "exposure_us": cam.exposure_us, "gain_db": cam.gain_db,
        },
        "cone_mirror": cone.to_dict(cam),
        "ring": {
            "center_px": [cam.cx, cam.cy],
            "rho_min_px": float(np.nanmin(rho)),
            "rho_max_px": float(np.nanmax(rho)),
            "n_angles": int(len(theta)),
        },
        "pipe": pipe.name,
    }
    gt = {
        "theta": theta,
        "r_true": r_true,
        "r_base": r_base,
        "rho_px": rho,
        "z_mm": np.full_like(theta, z_mm),
    }
    return RenderResult(img, meta, gt)
