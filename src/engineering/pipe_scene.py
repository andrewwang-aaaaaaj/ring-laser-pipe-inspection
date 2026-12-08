# -*- coding: utf-8 -*-
"""Parametric pipe wall, mesh export and defect ground truth."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from .config import PipeSpec


def smoothstep(x, edge0, edge1):
    x = np.clip((x - edge0) / max(edge1 - edge0, 1e-9), 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def radius_at(theta, z, pipe: PipeSpec):
    """True inner-wall radius [mm] at angle theta [rad] and axial z [mm]."""
    theta = np.asarray(theta, dtype=float)
    z = np.asarray(z, dtype=float)
    shape = np.broadcast(theta, z).shape
    r = np.full(shape, pipe.radius_mm, dtype=float)
    r = r + pipe.ovality_mm * np.cos(2.0 * theta + pipe.ovality_phase_rad)
    for d in pipe.defects:
        t0 = np.deg2rad(d.theta_deg)
        dt = np.arctan2(np.sin(theta - t0), np.cos(theta - t0))
        if d.kind in ("bump", "dent"):
            st = np.deg2rad(max(d.sigma_theta_deg, 0.5))
            sz = max(d.sigma_z_mm, 0.5)
            r = r + d.amplitude_mm * np.exp(
                -0.5 * (dt / st) ** 2 - 0.5 * ((z - d.z_mm) / sz) ** 2
            )
        elif d.kind == "step":
            half = np.deg2rad(max(d.width_deg, 1.0)) / 2.0
            angular = smoothstep(dt, -half - np.deg2rad(2.0), -half) * (
                1.0 - smoothstep(dt, half, half + np.deg2rad(2.0))
            )
            # A joint step is an axial band, not a half-space: it must not
            # persist for every later frame.
            axial = smoothstep(z, d.z_mm - 8.0, d.z_mm - 3.0) * (
                1.0 - smoothstep(z, d.z_mm + 3.0, d.z_mm + 8.0)
            )
            r = r + d.amplitude_mm * angular * axial
    return r


def baseline_radius(theta, pipe: PipeSpec):
    theta = np.asarray(theta, dtype=float)
    return pipe.radius_mm + pipe.ovality_mm * np.cos(2.0 * theta + pipe.ovality_phase_rad)


def surface_points(theta, z, pipe: PipeSpec):
    theta = np.asarray(theta, dtype=float)
    z = np.broadcast_to(np.asarray(z, dtype=float), theta.shape)
    r = radius_at(theta, z, pipe)
    return np.column_stack([r * np.cos(theta), r * np.sin(theta), z]), r


def write_mesh_ply(path: Path, pipe: PipeSpec, n_theta: int = 720, n_z: int = 240):
    """ASCII PLY of the inner wall (normals are not required for viewing)."""
    theta = np.linspace(0.0, 2.0 * np.pi, n_theta, endpoint=False)
    z = np.linspace(0.0, pipe.length_mm, n_z)
    tt, zz = np.meshgrid(theta, z, indexing="ij")
    rr = radius_at(tt, zz, pipe)
    verts = np.column_stack([(rr * np.cos(tt)).ravel(), (rr * np.sin(tt)).ravel(), zz.ravel()])
    faces = []
    for i in range(n_theta):
        i2 = (i + 1) % n_theta
        for j in range(n_z - 1):
            a = i * n_z + j
            b = i2 * n_z + j
            c = i2 * n_z + j + 1
            d = i * n_z + j + 1
            faces.append((a, b, c))
            faces.append((a, c, d))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write("ply\nformat ascii 1.0\n")
        f.write(f"element vertex {len(verts)}\n")
        f.write("property float x\nproperty float y\nproperty float z\n")
        f.write(f"element face {len(faces)}\n")
        f.write("property list uchar int vertex_indices\n")
        f.write("end_header\n")
        for p in verts:
            f.write(f"{p[0]:.4f} {p[1]:.4f} {p[2]:.4f}\n")
        for tri in faces:
            f.write(f"3 {tri[0]} {tri[1]} {tri[2]}\n")


def write_pipe_assets(out_dir: Path, pipe: PipeSpec):
    out_dir.mkdir(parents=True, exist_ok=True)
    write_mesh_ply(out_dir / "pipe_model.ply", pipe)
    with open(out_dir / "pipe_params.json", "w", encoding="utf-8") as f:
        json.dump(pipe.to_dict(), f, ensure_ascii=False, indent=2)
    with open(out_dir / "defects_ground_truth.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "kind", "theta_deg", "z_mm", "amplitude_mm",
                    "sigma_theta_deg", "sigma_z_mm", "width_deg"])
        for i, d in enumerate(pipe.defects):
            w.writerow([f"D{i+1:02d}", d.kind, d.theta_deg, d.z_mm,
                        d.amplitude_mm, d.sigma_theta_deg, d.sigma_z_mm, d.width_deg])
