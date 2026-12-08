# -*- coding: utf-8 -*-
"""Geometry helpers: pipe surface, camera model, ray-plane intersection, fitting."""
import numpy as np

from .sim_config import CameraConfig, PipeConfig


def smoothstep(x, edge0, edge1):
    x = np.clip((x - edge0) / max(edge1 - edge0, 1e-9), 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def radius_at(theta, z, pipe: PipeConfig):
    """True inner-wall radius in mm, including ovality and all defects."""
    theta = np.asarray(theta, dtype=float)
    z = np.asarray(z, dtype=float)
    r = np.full(np.broadcast(theta, z).shape, pipe.radius_mm, dtype=float)
    r = r + pipe.ovality_mm * np.cos(2.0 * theta + pipe.ovality_phase_rad)

    for d in pipe.defects:
        t0 = np.deg2rad(d.theta_deg)
        if d.kind in ("bump", "dent"):
            st = np.deg2rad(max(d.sigma_theta_deg, 0.5))
            sz = max(d.sigma_z_mm, 0.5)
            # angular distance wrapped to [-pi, pi]
            dt = np.arctan2(np.sin(theta - t0), np.cos(theta - t0))
            r = r + d.amplitude_mm * np.exp(-0.5 * (dt / st) ** 2 - 0.5 * ((z - d.z_mm) / sz) ** 2)
        elif d.kind == "step":
            half = np.deg2rad(max(d.theta_width_deg, 1.0)) / 2.0
            dt = np.arctan2(np.sin(theta - t0), np.cos(theta - t0))
            angular = smoothstep(dt, -half - np.deg2rad(3.0), -half) * (
                1.0 - smoothstep(dt, half, half + np.deg2rad(3.0))
            )
            axial = smoothstep(z, d.z_mm - 4.0, d.z_mm + 4.0)
            r = r + d.amplitude_mm * angular * axial
    return r


def baseline_radius(theta, pipe: PipeConfig):
    """Nominal + ovality, i.e. the reference without local defects."""
    theta = np.asarray(theta, dtype=float)
    return pipe.radius_mm + pipe.ovality_mm * np.cos(2.0 * theta + pipe.ovality_phase_rad)


def surface_points(theta, z, pipe: PipeConfig):
    theta = np.asarray(theta, dtype=float)
    z = np.asarray(z, dtype=float)
    z = np.broadcast_to(z, theta.shape)
    r = radius_at(theta, z, pipe)
    return np.column_stack([r * np.cos(theta), r * np.sin(theta), z]), r


def look_at(eye, target, up):
    eye = np.asarray(eye, dtype=float)
    target = np.asarray(target, dtype=float)
    up = np.asarray(up, dtype=float)
    forward = target - eye
    forward = forward / np.linalg.norm(forward)
    right = np.cross(forward, up)
    right = right / np.linalg.norm(right)
    down = np.cross(forward, right)
    down = down / np.linalg.norm(down)
    R_wc = np.column_stack([right, down, forward])  # camera axes expressed in world
    return R_wc, eye


def project_points(points_w, cam: CameraConfig, R_wc, t_wc):
    points_w = np.asarray(points_w, dtype=float)
    pc = (points_w - t_wc) @ R_wc  # == R_wc.T @ (P - t), row-wise
    z = pc[:, 2]
    valid = z > 1e-6
    uv = np.full((len(points_w), 2), np.nan)
    uv[valid, 0] = cam.fx * pc[valid, 0] / z[valid] + cam.cx
    uv[valid, 1] = cam.fy * pc[valid, 1] / z[valid] + cam.cy
    return uv, pc, valid


def plane_in_camera(point_w, normal_w, R_wc, t_wc):
    point_w = np.asarray(point_w, dtype=float)
    normal_w = np.asarray(normal_w, dtype=float)
    normal_w = normal_w / np.linalg.norm(normal_w)
    n_c = R_wc.T @ normal_w
    p_c = R_wc.T @ (point_w - t_wc)
    d_c = -float(n_c @ p_c)
    return n_c, d_c


def intersect_rays_plane(rays_c, n_c, d_c):
    """Intersect normalized camera rays with plane n.X + d = 0."""
    denom = rays_c @ n_c
    t = -d_c / np.where(np.abs(denom) < 1e-9, np.nan, denom)
    pts = rays_c * t[:, None]
    return pts, t


def normalize_rays(uv, cam: CameraConfig):
    uv = np.asarray(uv, dtype=float)
    x = (uv[:, 0] - cam.cx) / cam.fx
    y = (uv[:, 1] - cam.cy) / cam.fy
    return np.column_stack([x, y, np.ones(len(uv))])


def cartesian_to_cyl(points_w):
    points_w = np.asarray(points_w, dtype=float)
    x, y, z = points_w[:, 0], points_w[:, 1], points_w[:, 2]
    r = np.hypot(x, y)
    theta = np.arctan2(y, x)
    return r, theta, z


def fourier_baseline(theta, r, order=2, sigma=3.0, iters=4):
    """Robust low-order Fourier fit to r(theta); returns baseline and mask."""
    theta = np.asarray(theta, dtype=float)
    r = np.asarray(r, dtype=float)
    mask = np.isfinite(r)
    coef = None
    for _ in range(iters):
        th = theta[mask]
        rr = r[mask]
        cols = [np.ones_like(th)]
        for k in range(1, order + 1):
            cols.append(np.cos(k * th))
            cols.append(np.sin(k * th))
        A = np.column_stack(cols)
        coef, *_ = np.linalg.lstsq(A, rr, rcond=None)
        fit_all = _fourier_eval(theta, coef, order)
        resid = r - fit_all
        good = np.isfinite(resid)
        s = np.std(resid[good])
        if s < 1e-6:
            break
        new_mask = good & (np.abs(resid) < sigma * s)
        if new_mask.sum() < max(12, 0.5 * good.sum()):
            break
        if np.array_equal(new_mask, mask):
            break
        mask = new_mask
    fit = _fourier_eval(theta, coef, order)
    return fit, coef, mask


def _fourier_eval(theta, coef, order):
    cols = [np.ones_like(theta)]
    for k in range(1, order + 1):
        cols.append(np.cos(k * theta))
        cols.append(np.sin(k * theta))
    return np.column_stack(cols) @ coef


def angular_error_deg(a, b):
    d = np.rad2deg(np.arctan2(np.sin(a - b), np.cos(a - b)))
    return abs(float(d))
