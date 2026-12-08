# -*- coding: utf-8 -*-
"""Reconstruct wall radius from the ring image and produce engineering outputs."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from .camera_sim import radius_from_rho
from .config import CameraSpec, ConeMirrorSpec, DatasetSpec
from .pipe_scene import write_mesh_ply


# ---------------------------------------------------------------------------
# Ring extraction
# ---------------------------------------------------------------------------
def _bilinear(img, x, y):
    h, w = img.shape
    x = np.clip(x, 0, w - 2)
    y = np.clip(y, 0, h - 2)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    dx = x - x0
    dy = y - y0
    v = (img[y0, x0] * (1 - dx) * (1 - dy)
         + img[y0, x0 + 1] * dx * (1 - dy)
         + img[y0 + 1, x0] * (1 - dx) * dy
         + img[y0 + 1, x0 + 1] * dx * dy)
    return v


def _circular_median(values, k=5):
    k = max(3, int(k) | 1)
    half = k // 2
    padded = np.concatenate([values[-half:], values, values[:half]])
    win = np.lib.stride_tricks.sliding_window_view(padded, k)
    return np.median(win, axis=-1)


def extract_ring(image_path: Path, cam: CameraSpec, cone: ConeMirrorSpec,
                 n_theta: int = 720, rho_min: float = 130.0, rho_max: float = 330.0):
    rgb = np.asarray(Image.open(image_path).convert("RGB"), dtype=np.float32)
    score = 0.68 * rgb[..., 0] + 0.22 * rgb[..., 1] + 0.10 * rgb[..., 2]
    theta = np.linspace(0.0, 2.0 * np.pi, n_theta, endpoint=False)
    rho_grid = np.arange(rho_min, rho_max + 0.5, 0.5)
    cos_t, sin_t = np.cos(theta), np.sin(theta)
    # (n_theta, n_rho)
    xs = cam.cx + cos_t[:, None] * rho_grid[None, :]
    ys = cam.cy + sin_t[:, None] * rho_grid[None, :]
    prof = _bilinear(score, xs, ys)
    prof = np.apply_along_axis(lambda v: np.convolve(v, np.ones(3) / 3.0, mode="same"), 1, prof)
    k = np.argmax(prof, axis=1)
    rho = rho_grid[k].astype(float)
    peak = prof[np.arange(n_theta), k]

    # Sub-pixel parabola around the peak.
    good = (k > 0) & (k < len(rho_grid) - 1)
    for i in np.nonzero(good)[0]:
        y0, y1, y2 = prof[i, k[i] - 1], prof[i, k[i]], prof[i, k[i] + 1]
        den = (y0 - 2 * y1 + y2)
        if abs(den) > 1e-6:
            rho[i] += 0.5 * (y0 - y2) / den * 0.5

    # Reject weak/dropout bins and interpolate them on the circle.
    thresh = max(12.0, float(np.percentile(peak, 20)) * 0.55)
    valid = peak >= thresh
    if valid.sum() < 30:
        raise RuntimeError("ring extraction failed: too few valid angular samples")
    kk = np.arange(n_theta)
    good_k = kk[valid]
    ext_k = np.concatenate([good_k - n_theta, good_k, good_k + n_theta])
    ext_v = np.concatenate([rho[valid], rho[valid], rho[valid]])
    rho = np.interp(kk, ext_k, ext_v)
    rho = _circular_median(rho, 5)
    radius = radius_from_rho(rho, cam, cone)
    return theta, rho, radius, valid, peak


# ---------------------------------------------------------------------------
# Baseline and defect logic
# ---------------------------------------------------------------------------
def _fourier_baseline(theta, r, order=2, sigma=3.0, iters=4):
    mask = np.isfinite(r)
    coef = None
    for _ in range(iters):
        th = theta[mask]
        rr = r[mask]
        cols = [np.ones_like(th)]
        for k in range(1, order + 1):
            cols += [np.cos(k * th), np.sin(k * th)]
        A = np.column_stack(cols)
        coef, *_ = np.linalg.lstsq(A, rr, rcond=None)
        fit = _fourier_eval(theta, coef, order)
        resid = r - fit
        s = np.std(resid[np.isfinite(resid)])
        if s < 1e-6:
            break
        new_mask = np.isfinite(resid) & (np.abs(resid) < sigma * s)
        if new_mask.sum() < max(12, 0.5 * np.isfinite(resid).sum()):
            break
        if np.array_equal(new_mask, mask):
            break
        mask = new_mask
    return _fourier_eval(theta, coef, order), coef, mask


def _fourier_eval(theta, coef, order):
    cols = [np.ones_like(theta)]
    for k in range(1, order + 1):
        cols += [np.cos(k * theta), np.sin(k * theta)]
    return np.column_stack(cols) @ coef


def detect_defects(theta, delta, z_mm, threshold_mm=0.34):
    """Connected angular groups above a robust threshold."""
    d = _circular_median(delta, 5)
    med = np.median(d)
    mad = np.median(np.abs(d - med)) + 1e-6
    noise = 1.4826 * mad
    thr = max(threshold_mm, 4.0 * noise)
    mask = np.abs(d) > thr
    if not mask.any():
        return []
    # Split the circular mask into runs; merge a run crossing 0/360.
    idx = np.nonzero(mask)[0]
    runs = []
    start = idx[0]
    prev = idx[0]
    for i in idx[1:]:
        if i == prev + 1:
            prev = i
        else:
            runs.append((start, prev))
            start, prev = i, prev
    runs.append((start, prev))
    if len(runs) >= 2 and runs[0][0] == 0 and runs[-1][1] == len(theta) - 1:
        a, b = runs[-1]
        c, e = runs[0]
        runs = [(a, e + len(theta))] + runs[1:-1]

    out = []
    for a, b in runs:
        ids = np.arange(a, b + 1) % len(theta)
        if ids.size == 0:
            continue
        vals = d[ids]
        peak_i = int(np.argmax(np.abs(vals)))
        amp = float(vals[peak_i])
        if abs(amp) < threshold_mm:
            continue
        abs_vals = np.abs(vals)
        crest = float(abs(amp) / (np.mean(abs_vals) + 1e-6))
        # Weighted centroid of the run, using |delta| as weight.
        w = np.abs(vals) ** 1.4
        ang = theta[ids]
        # Work near the run centre to avoid 0/2pi wrap.
        ref = theta[(a + (b - a) // 2) % len(theta)]
        ang = ref + np.arctan2(np.sin(ang - ref), np.cos(ang - ref))
        center = float(np.sum(ang * w) / np.sum(w))
        width = float(np.rad2deg(ang[-1] - ang[0]))
        snr = abs(amp) / max(noise, 1e-6)
        kind = "bump" if amp > 0 else "dent"
        # A step/ledge is a positive plateau, not a Gaussian bump.  Using
        # width alone mislabels broad bumps; flatness separates the two.
        if kind == "bump" and crest <= 1.25:
            kind = "step"
        out.append({
            "kind": kind,
            "theta_deg": round(math.degrees(center) % 360.0, 2),
            "z_mm": round(float(z_mm), 2),
            "amplitude_mm": round(amp, 3),
            "width_deg": round(width, 2),
            "crest": round(crest, 3),
            "snr": round(float(snr), 2),
            "confidence": round(float(min(0.99, 0.55 + 0.06 * snr)), 3),
        })
    return out


def _color(delta, vmax):
    t = np.clip(np.asarray(delta) / max(vmax, 1e-6), -1, 1)
    c = np.ones((len(t), 3), dtype=float)
    neg = t < 0
    c[neg, 0] = 0.10 + 0.90 * (1 + t[neg])
    c[neg, 1] = 0.35 + 0.65 * (1 + t[neg])
    c[neg, 2] = 0.95 + 0.05 * (1 + t[neg])
    pos = t > 0
    c[pos, 0] = 0.95 + 0.05 * (1 - t[pos])
    c[pos, 1] = 0.35 + 0.65 * (1 - t[pos])
    c[pos, 2] = 0.10 + 0.90 * (1 - t[pos])
    return np.clip(c * 255, 0, 255).astype(np.uint8)


def _write_ply(path: Path, points, colors):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write("ply\nformat ascii 1.0\n")
        f.write(f"element vertex {len(points)}\n")
        f.write("property float x\nproperty float y\nproperty float z\n")
        f.write("property uchar red\nproperty uchar green\nproperty uchar blue\n")
        f.write("end_header\n")
        for p, c in zip(points, colors):
            f.write(f"{p[0]:.4f} {p[1]:.4f} {p[2]:.4f} {c[0]} {c[1]} {c[2]}\n")


def _read_csv(path: Path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def _nearest_idx(stamps, t_ns):
    arr = np.asarray(stamps, dtype=np.int64)
    i = int(np.searchsorted(arr, int(t_ns)))
    if i <= 0:
        return 0
    if i >= len(arr):
        return len(arr) - 1
    return i if abs(arr[i] - t_ns) < abs(arr[i - 1] - t_ns) else i - 1


def _angle_diff(a, b):
    return abs(float(np.rad2deg(np.arctan2(np.sin(a - b), np.cos(a - b)))))


def _resample_circular(src_theta, values, dst_theta):
    src_theta = np.asarray(src_theta, dtype=float)
    values = np.asarray(values, dtype=float)
    order = np.argsort(src_theta)
    th = src_theta[order]
    vv = values[order]
    ext_th = np.concatenate([th - 2 * np.pi, th, th + 2 * np.pi])
    ext_v = np.concatenate([vv, vv, vv])
    return np.interp(dst_theta, ext_th, ext_v)


def run_inspection(dataset_dir: str | Path, out_dir: str | Path | None = None):
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir or dataset_dir.parent / "inspection")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pointcloud").mkdir(exist_ok=True)
    (out_dir / "detections").mkdir(exist_ok=True)

    summary = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    spec = DatasetSpec(
        name=summary["name"],
        camera=CameraSpec(**{k: v for k, v in summary["camera"].items() if k != "K"}),
        cone=ConeMirrorSpec(**{k: v for k, v in summary["cone"].items()
                               if k in {"half_angle_deg", "cone_radius_mm", "camera_to_cone_mm",
                                        "laser_plane_z_mm", "rho_center_px", "reflectivity"}}),
    )
    cam, cone = spec.camera, spec.cone
    wall = np.load(dataset_dir / "ground_truth" / "wall_maps.npz")
    gt_theta = wall["theta"]
    gt_r_true = wall["r_true"]
    gt_r_base = wall["r_base"]
    frames = summary["frames"]
    n = len(frames)
    theta = np.linspace(0.0, 2.0 * np.pi, 720, endpoint=False)

    imu_rows = _read_csv(dataset_dir / "imu" / "imu.csv")
    odom_rows = _read_csv(dataset_dir / "odom" / "wheel_odom.csv")
    imu_stamp = [int(r["stamp_ns"]) for r in imu_rows]
    odom_stamp = [int(r["stamp_ns"]) for r in odom_rows]

    r_map = np.zeros((n, len(theta)), dtype=np.float32)
    delta_map = np.zeros_like(r_map)
    rho_map = np.zeros_like(r_map)
    frame_out = []
    all_points = []
    all_delta = []
    all_detections = []

    for i, fr in enumerate(frames):
        img_path = dataset_dir / fr["image"]
        th, rho, radius, valid, peak = extract_ring(img_path, cam, cone)
        r_fit, coef, _ = _fourier_baseline(th, radius, order=2)
        delta = radius - r_fit
        z_est = float(fr["z_est_mm"])
        dets = detect_defects(th, delta, z_est)
        # Per-frame point cloud (720 points, deterministic order).
        pts = np.column_stack([radius * np.cos(th), radius * np.sin(th), np.full_like(th, z_est)])
        cols = _color(delta, 1.5)
        _write_ply(out_dir / "pointcloud" / f"frame_{i:06d}.ply", pts, cols)
        frame_out.append({
            "i": i,
            "stamp_ns": int(fr["stamp_ns"]),
            "t_s": float(fr["t_s"]),
            "image": fr["image"],
            "z_true_mm": float(fr["z_true_mm"]),
            "z_est_mm": z_est,
            "detections": dets,
        })
        r_map[i] = radius
        rho_map[i] = rho
        delta_map[i] = delta
        all_points.append(pts)
        all_delta.append(delta)
        for d in dets:
            d["frame_id"] = i
            all_detections.append(d)

    points = np.vstack(all_points)
    deltas = np.concatenate(all_delta)
    _write_ply(out_dir / "pointcloud" / "global.ply", points, _color(deltas, 1.5))
    np.savez_compressed(
        out_dir / "reconstruction.npz",
        theta=theta, z_mm=np.array([f["z_true_mm"] for f in frames], dtype=np.float32),
        r_map=r_map, rho_map=rho_map, delta_map=delta_map, points=points, delta_points=deltas,
    )

    # Metrics: compare reconstructed delta map against the simulator's ground truth.
    true_map = np.zeros_like(delta_map)
    for i in range(n):
        true_map[i] = _resample_circular(gt_theta, gt_r_true[i] - gt_r_base[i], theta)
    err = delta_map - true_map
    metrics = {
        "frame_count": n,
        "point_count": int(len(points)),
        "delta_mae_mm": round(float(np.mean(np.abs(err))), 6),
        "delta_rmse_mm": round(float(np.sqrt(np.mean(err ** 2))), 6),
        "detected_count": len(all_detections),
        "gt_defects": summary["defects"],
        "sensor_counts": summary.get("sensor_counts", {}),
    }

    # Cluster detections across frames into unique physical defects.
    clusters = []
    for d in sorted(all_detections, key=lambda x: (x["z_mm"], x["theta_deg"])):
        placed = False
        for c in clusters:
            dz = abs(d["z_mm"] - c["z_mm"])
            dth = _angle_diff(math.radians(d["theta_deg"]), math.radians(c["theta_deg"]))
            # Merge the shoulder frames of one physical defect.  Do not require
            # the same kind: a bump's low-amplitude shoulders are sometimes
            # labelled "step"; the strongest member defines the final class.
            if dz <= 80.0 and dth <= 12.0:
                c["members"].append(d)
                if abs(d["amplitude_mm"]) > abs(c["amplitude_mm"]):
                    c["kind"] = d["kind"]
                    c["theta_deg"] = d["theta_deg"]
                    c["z_mm"] = d["z_mm"]
                    c["amplitude_mm"] = d["amplitude_mm"]
                    c["confidence"] = d["confidence"]
                placed = True
                break
        if not placed:
            clusters.append({
                "kind": d["kind"], "theta_deg": d["theta_deg"], "z_mm": d["z_mm"],
                "amplitude_mm": d["amplitude_mm"], "confidence": d["confidence"],
                "members": [d],
            })
    for j, c in enumerate(clusters):
        c["id"] = f"DET-{j+1:02d}"
        c["frame_count"] = len(c["members"])
        c.pop("members", None)
    metrics["unique_detected_count"] = len(clusters)
    with open(out_dir / "detections" / "defects.json", "w", encoding="utf-8") as f:
        json.dump({"defects": clusters}, f, ensure_ascii=False, indent=2)
    with open(out_dir / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    # UI data: downsample points/theta to 360 for a responsive browser replay.
    step = 2
    th_ds = theta[::step]
    imu_series = _downsample_series(imu_rows, 25)
    odom_series = _downsample_series(odom_rows, 25)
    ui_frames = []
    for f in frame_out:
        i = f["i"]
        r = r_map[i][::step]
        d = delta_map[i][::step]
        pts = np.column_stack([r * np.cos(th_ds), r * np.sin(th_ds), np.full_like(th_ds, f["z_est_mm"])])
        imu_i = _nearest_idx(imu_stamp, f["stamp_ns"])
        odom_i = _nearest_idx(odom_stamp, f["stamp_ns"])
        ui_frames.append({
            "i": i, "t_s": f["t_s"], "stamp_ns": f["stamp_ns"], "image": f["image"],
            "z_true_mm": f["z_true_mm"], "z_est_mm": f["z_est_mm"],
            "theta_deg": np.round(np.rad2deg(th_ds), 2).tolist(),
            "delta_mm": np.round(d, 3).tolist(),
            "rho_px": np.round(rho_map[i][::step], 2).tolist(),
            "points": np.round(pts, 2).tolist(),
            "detections": f["detections"],
            "imu": {k: (float(imu_rows[imu_i][k]) if k != "stamp_ns" else int(imu_rows[imu_i][k]))
                    for k in ["stamp_ns", "ax", "ay", "az", "gx", "gy", "gz", "qx", "qy", "qz", "qw"]},
            "odom": {k: (float(odom_rows[odom_i][k]) if k != "stamp_ns" else int(odom_rows[odom_i][k]))
                     for k in ["stamp_ns", "left_ticks", "right_ticks", "left_vel_mps",
                               "right_vel_mps", "vx_mps", "wz_radps", "distance_m", "x_m", "y_m", "yaw_rad"]},
        })
    ui = {
        "meta": {
            "name": summary["name"],
            "pipe": summary["pipe"],
            "camera": summary["camera"],
            "cone": summary["cone"],
            "gt_defects": summary["defects"],
            "frame_count": n,
        },
        "frames": ui_frames,
        "imu_series": imu_series,
        "odom_series": odom_series,
        "detected_defects": clusters,
        "metrics": metrics,
    }
    with open(out_dir / "ui_data.json", "w", encoding="utf-8") as f:
        json.dump(ui, f, ensure_ascii=False, separators=(",", ":"))
    return {"summary": summary, "metrics": metrics, "defects": clusters,
            "ui_data": out_dir / "ui_data.json", "out_dir": out_dir}


def _downsample_series(rows, hz):
    if not rows:
        return {}
    t0 = int(rows[0]["stamp_ns"])
    step = max(1, int(round(200.0 / hz)))
    picked = rows[::step]
    keys = list(rows[0].keys())
    out = {}
    for k in keys:
        if k == "stamp_ns":
            out[k] = [int(r[k]) for r in picked]
        else:
            out[k] = [round(float(r[k]), 6) for r in picked]
    out["t_s"] = [round((int(r["stamp_ns"]) - t0) / 1e9, 4) for r in picked]
    return out
