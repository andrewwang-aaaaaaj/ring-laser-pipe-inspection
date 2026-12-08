# -*- coding: utf-8 -*-
"""Ring extraction -> ray/plane triangulation -> cylindrical baseline -> defect map."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

from .geometry import (
    angular_error_deg,
    cartesian_to_cyl,
    fourier_baseline,
    intersect_rays_plane,
    normalize_rays,
)


def _laser_mask(rgb):
    r = rgb[..., 0].astype(np.float32)
    g = rgb[..., 1].astype(np.float32)
    b = rgb[..., 2].astype(np.float32)
    # The synthetic laser core is saturated (near white).  Use brightness and a
    # red bias instead of a strict R/G ratio, which fails on saturated pixels.
    score = 0.40 * r + 0.40 * g + 0.20 * b
    mask = (score > 95) & (r > 90) & (r > b + 10)
    if mask.sum() > 0.12 * r.size:
        mask = score > np.percentile(score, 99.0)
    if mask.sum() < 80:
        thr = np.percentile(score, 99.5)
        mask = score >= thr
    if cv2 is not None and mask.sum() > 30:
        m = (mask.astype(np.uint8) * 255)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        mask = m > 0
    return mask, score


def detect_centerline(rgb, bins: int = 720):
    """Return (uv[N,2], center, mask). Works with or without OpenCV."""
    h, w = rgb.shape[:2]
    mask, score = _laser_mask(rgb)
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        raise RuntimeError("laser mask too small; check image or threshold")

    center = None
    if cv2 is not None and len(xs) >= 8:
        pts = np.column_stack([xs, ys]).astype(np.float32).reshape(-1, 1, 2)
        try:
            ellipse = cv2.fitEllipse(pts)
            center = np.array(ellipse[0], dtype=float)
        except Exception:
            center = None
    if center is None:
        center = np.array([(xs.min() + xs.max()) / 2.0, (ys.min() + ys.max()) / 2.0])

    ang = np.arctan2(ys - center[1], xs - center[0])
    idx = np.floor((ang + np.pi) / (2 * np.pi) * bins).astype(int) % bins
    uv = np.full((bins, 2), np.nan)
    for k in range(bins):
        sel = np.nonzero(idx == k)[0]
        if len(sel) == 0:
            continue
        # strongest pixel in this angular bin, then weighted centroid of its neighbourhood
        j = sel[np.argmax(score[ys[sel], xs[sel]])]
        x0, y0 = xs[j], ys[j]
        near = sel[(np.abs(xs[sel] - x0) <= 2.5) & (np.abs(ys[sel] - y0) <= 2.5)]
        wgt = np.maximum(score[ys[near], xs[near]], 1.0) ** 2
        uv[k, 0] = np.sum(xs[near] * wgt) / np.sum(wgt)
        uv[k, 1] = np.sum(ys[near] * wgt) / np.sum(wgt)

    # circular interpolation for gaps
    good = np.isfinite(uv[:, 0])
    if good.sum() < 16:
        raise RuntimeError("not enough angular samples")
    kk = np.arange(bins)
    good_k = kk[good]
    ext_k = np.concatenate([good_k - bins, good_k, good_k + bins])
    for c in range(2):
        ext_v = np.concatenate([uv[good, c], uv[good, c], uv[good, c]])
        uv[:, c] = np.interp(kk, ext_k, ext_v)
    return uv, center, mask


def _circular_median(values, k: int = 7):
    """Median filter around the circular theta axis to reject edge-picking spikes."""
    k = max(3, int(k) | 1)
    half = k // 2
    padded = np.concatenate([values[-half:], values, values[:half]])
    windows = np.lib.stride_tricks.sliding_window_view(padded, k)
    return np.median(windows, axis=-1)


def reconstruct_frame(image_path: Path, meta_path: Path):
    rgb = np.array(Image.open(image_path).convert("RGB"))
    meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    K = np.array(meta["K"], dtype=float)
    uv, center, mask = detect_centerline(rgb)

    cam = type("Cam", (), {})()
    cam.fx, cam.fy, cam.cx, cam.cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    rays = normalize_rays(uv, cam)
    n_c = np.array(meta["laser_plane_n_c"], dtype=float)
    d_c = float(meta["laser_plane_d_c"])
    pts_c, t = intersect_rays_plane(rays, n_c, d_c)
    valid = np.isfinite(pts_c).all(axis=1) & (t > 0)
    uv, rays, pts_c, t = uv[valid], rays[valid], pts_c[valid], t[valid]

    R_wc = np.array(meta["R_wc"], dtype=float)
    t_wc = np.array(meta["t_wc"], dtype=float)
    pts_w = pts_c @ R_wc.T + t_wc

    r, theta, z = cartesian_to_cyl(pts_w)
    order = np.argsort(theta)
    theta, r, z = theta[order], r[order], z[order]
    pts_w = pts_w[order]
    uv = uv[order]
    # A single angular bin can jump to the inner/outer edge where the ring is
    # occluded; a short circular median keeps the physical ring shape.
    r = _circular_median(r, 7)
    r_fit, coef, fit_mask = fourier_baseline(theta, r, order=2)
    delta = r - r_fit
    return {
        "rgb": rgb,
        "meta": meta,
        "center": center,
        "mask": mask,
        "uv": uv,
        "theta": theta,
        "r": r,
        "r_fit": r_fit,
        "delta": delta,
        "z": z,
        "points_w": pts_w,
    }


def _resample(theta, values, grid):
    order = np.argsort(theta)
    th = theta[order]
    vv = values[order]
    th_ext = np.concatenate([th - 2 * np.pi, th, th + 2 * np.pi])
    vv_ext = np.concatenate([vv, vv, vv])
    return np.interp(grid, th_ext, vv_ext)


def _colors(delta, vmax):
    t = np.clip(delta / max(vmax, 1e-6), -1, 1)
    c = np.ones((len(t), 3), dtype=float)
    neg = t < 0
    c[neg] = np.column_stack([
        0.10 + 0.90 * (1 + t[neg]),
        0.35 + 0.65 * (1 + t[neg]),
        0.95 + 0.05 * (1 + t[neg]),
    ])
    pos = t > 0
    c[pos] = np.column_stack([
        0.95 + 0.05 * (1 - t[pos]),
        0.35 + 0.65 * (1 - t[pos]),
        0.10 + 0.90 * (1 - t[pos]),
    ])
    return np.clip(c * 255, 0, 255).astype(np.uint8)


def write_ply(path: Path, points, colors):
    points = np.asarray(points, dtype=float)
    colors = np.asarray(colors, dtype=np.uint8)
    with open(path, "w", encoding="ascii") as f:
        f.write("ply\nformat ascii 1.0\n")
        f.write(f"element vertex {len(points)}\n")
        f.write("property float x\nproperty float y\nproperty float z\n")
        f.write("property uchar red\nproperty uchar green\nproperty uchar blue\n")
        f.write("end_header\n")
        for p, c in zip(points, colors):
            f.write(f"{p[0]:.4f} {p[1]:.4f} {p[2]:.4f} {c[0]} {c[1]} {c[2]}\n")


def run_pipeline(dataset_dir: str | Path, out_dir: str | Path, bins: int = 720):
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    n = len(summary["frames"])
    theta_grid = np.linspace(0, 2 * np.pi, bins, endpoint=False)

    delta_map = np.zeros((n, bins), dtype=float)
    true_map = np.zeros((n, bins), dtype=float)
    r_map = np.zeros((n, bins), dtype=float)
    rfit_map = np.zeros((n, bins), dtype=float)
    z_list = []
    all_points = []
    all_delta = []
    all_uv = []
    frame_cache = []

    for i, item in enumerate(summary["frames"]):
        rec = reconstruct_frame(
            dataset_dir / "frames" / f"frame_{i:03d}.png",
            dataset_dir / "meta" / f"frame_{i:03d}.json",
        )
        meta = rec["meta"]
        z_list.append(float(meta["z_mm"]))
        delta_map[i] = _resample(rec["theta"], rec["delta"], theta_grid)
        r_map[i] = _resample(rec["theta"], rec["r"], theta_grid)
        rfit_map[i] = _resample(rec["theta"], rec["r_fit"], theta_grid)

        gt = np.load(dataset_dir / "gt" / f"frame_{i:03d}.npz")
        true_delta = gt["r_true"] - gt["r_base"]
        true_map[i] = _resample(gt["theta"], true_delta, theta_grid)

        all_points.append(rec["points_w"])
        all_delta.append(rec["delta"])
        all_uv.append(rec["uv"])
        frame_cache.append({
            "i": i,
            "z_mm": float(meta["z_mm"]),
            "theta": rec["theta"],
            "r": rec["r"],
            "r_fit": rec["r_fit"],
            "delta": rec["delta"],
            "uv": rec["uv"],
            "image": f"frames/frame_{i:03d}.png",
        })

    points = np.vstack(all_points)
    delta_pts = np.concatenate(all_delta)
    vmax = max(0.5, float(np.percentile(np.abs(delta_map), 99)))
    colors = _colors(delta_pts, vmax)
    write_ply(out_dir / "reconstruction.ply", points, colors)
    np.savez_compressed(
        out_dir / "reconstruction.npz",
        theta_grid=theta_grid,
        z_grid=np.array(z_list),
        delta_map=delta_map,
        true_map=true_map,
        r_map=r_map,
        r_fit_map=rfit_map,
        points=points,
        delta_points=delta_pts,
        colors=colors,
    )

    metrics = _metrics(summary, z_list, theta_grid, delta_map, true_map, rfit_map)
    metrics["n_points"] = int(len(points))
    metrics["vmax_mm"] = float(vmax)
    with open(out_dir / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    return {
        "summary": summary,
        "theta_grid": theta_grid,
        "z_grid": np.array(z_list),
        "delta_map": delta_map,
        "true_map": true_map,
        "r_map": r_map,
        "r_fit_map": rfit_map,
        "points": points,
        "delta_points": delta_pts,
        "colors": colors,
        "metrics": metrics,
        "frames": frame_cache,
        "vmax": vmax,
    }


def _metrics(summary, z_list, theta_grid, delta_map, true_map, rfit_map):
    err = delta_map - true_map
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    r_base = summary["radius_mm"] + summary.get("ovality_mm", 0.0) * np.cos(
        2.0 * theta_grid[None, :] + summary.get("ovality_phase_rad", 0.0)
    )
    radius_rmse = float(np.sqrt(np.mean((rfit_map - r_base) ** 2)))

    peaks = []
    for d in summary["defects"]:
        if d["kind"] not in ("bump", "dent"):
            continue
        t0 = np.deg2rad(d["theta_deg"])
        z0 = float(d["z_mm"])
        iz = int(np.argmin(np.abs(np.array(z_list) - z0)))
        dth = np.rad2deg(np.arctan2(np.sin(theta_grid - t0), np.cos(theta_grid - t0)))
        sel = np.abs(dth) <= 22.0
        row = delta_map[iz]
        idx = np.argmax(row[sel]) if d["kind"] == "bump" else np.argmin(row[sel])
        rec_val = float(row[sel][idx])
        rec_th = float(theta_grid[sel][idx])
        peaks.append({
            "kind": d["kind"],
            "z_true_mm": z0,
            "z_frame_mm": float(z_list[iz]),
            "height_true_mm": float(d["amplitude_mm"]),
            "height_rec_mm": rec_val,
            "height_error_mm": float(rec_val - d["amplitude_mm"]),
            "theta_true_deg": float(d["theta_deg"]),
            "theta_rec_deg": float(np.rad2deg(rec_th) % 360.0),
            "theta_error_deg": angular_error_deg(rec_th, t0),
        })
    return {
        "frame_count": len(z_list),
        "delta_mae_mm": mae,
        "delta_rmse_mm": rmse,
        "radius_fit_rmse_mm": radius_rmse,
        "defect_peaks": peaks,
    }
