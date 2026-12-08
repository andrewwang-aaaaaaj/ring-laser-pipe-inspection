# -*- coding: utf-8 -*-
"""Build a sensor-realistic dataset folder from the parametric pipe model."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from .camera_sim import render_frame
from .config import DatasetSpec
from .pipe_scene import baseline_radius, radius_at, write_pipe_assets
from .sensor_sim import build_sensor_tables


def _write_csv(path: Path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _write_yaml(path: Path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _camera_info_yaml(spec: DatasetSpec):
    cam = spec.camera
    K = cam.K()
    D = list(cam.distortion)
    return [
        f"image_width: {cam.width}",
        f"image_height: {cam.height}",
        "camera_name: ring_laser_mono",
        "camera_matrix:",
        "  rows: 3",
        "  cols: 3",
        f"  data: [{K[0][0]:.4f}, {K[0][1]:.4f}, {K[0][2]:.4f}, "
        f"{K[1][0]:.4f}, {K[1][1]:.4f}, {K[1][2]:.4f}, "
        f"{K[2][0]:.4f}, {K[2][1]:.4f}, {K[2][2]:.4f}]",
        "distortion_model: plumb_bob",
        "distortion_coefficients:",
        "  rows: 1",
        "  cols: 5",
        f"  data: [{D[0]:.8f}, {D[1]:.8f}, {D[2]:.8f}, {D[3]:.8f}, {D[4]:.8f}]",
        "rectification_matrix:",
        "  rows: 3",
        "  cols: 3",
        "  data: [1, 0, 0, 0, 1, 0, 0, 0, 1]",
        "projection_matrix:",
        "  rows: 3",
        "  cols: 4",
        f"  data: [{K[0][0]:.4f}, 0, {K[0][2]:.4f}, 0, 0, {K[1][1]:.4f}, {K[1][2]:.4f}, 0, 0, 0, 1, 0]",
        "frame_id: camera_optical_frame",
        "topic: /camera/image_raw",
    ]


def _cone_yaml(spec: DatasetSpec):
    c = spec.cone
    cam = spec.camera
    a = c.scale(cam)
    b = c.offset(cam)
    return [
        "model: paraxial_cone_45deg",
        f"half_angle_deg: {c.half_angle_deg}",
        f"cone_radius_mm: {c.cone_radius_mm}",
        f"camera_to_cone_mm: {c.camera_to_cone_mm}",
        f"laser_plane_z_mm: {c.laser_plane_z_mm}",
        f"reflectivity: {c.reflectivity}",
        f"rho_per_mm: {a:.6f}",
        f"rho_offset_px: {b:.6f}",
        "mapping: rho_px = rho_per_mm * (R_mm - cone_radius_mm) + rho_offset_px",
        "inverse: R_mm = cone_radius_mm + (rho_px - rho_offset_px) / rho_per_mm",
        "note: first-order model for dataset generation; replace with ray-traced LUT after real calibration",
    ]


def _dataset_yaml(spec: DatasetSpec, n_frames: int):
    m = spec.motion
    return [
        f"name: {spec.name}",
        "version: 1.0.0",
        "created: 2026-12-03",
        "time_base: nanoseconds_since_epoch",
        f"epoch_ns: {m.epoch_ns}",
        "pipe_frame: pipe_axis_z",
        "robot_frame: base_link",
        "camera_frame: camera_optical_frame",
        "imu_frame: imu_link",
        "odom_frame: odom",
        "sensors:",
        "  camera:",
        f"    topic: /camera/image_raw",
        f"    rate_hz: {m.camera_hz}",
        f"    width: {spec.camera.width}",
        f"    height: {spec.camera.height}",
        f"    encoding: bgr8",
        f"    frames: {n_frames}",
        "  imu:",
        "    topic: /imu/data_raw",
        f"    rate_hz: {m.imu_hz}",
        "    fields: [stamp_ns, ax, ay, az, gx, gy, gz, qx, qy, qz, qw]",
        "  wheel_odom:",
        "    topic: /wheel/odom",
        f"    rate_hz: {m.odom_hz}",
        "    fields: [stamp_ns, left_ticks, right_ticks, left_vel_mps, right_vel_mps, vx_mps, wz_radps, distance_m, x_m, y_m, yaw_rad]",
        "files:",
        "  camera_images: camera/images/",
        "  camera_index: camera/timestamps.csv",
        "  camera_info: camera/camera_info.yaml",
        "  imu: imu/imu.csv",
        "  wheel_odom: odom/wheel_odom.csv",
        "  cone_calibration: calibration/cone_mirror.yaml",
        "  laser_calibration: calibration/laser.yaml",
        "  extrinsics: calibration/extrinsics.yaml",
        "  ground_truth_pose: ground_truth/pose.csv",
        "  ground_truth_defects: ground_truth/defects_ground_truth.csv",
        "  ground_truth_wall: ground_truth/wall_maps.npz",
        "  pipe_mesh: pipe/pipe_model.ply",
        "topics:",
        "  /camera/image_raw: sensor_msgs/Image",
        "  /camera/camera_info: sensor_msgs/CameraInfo",
        "  /imu/data_raw: sensor_msgs/Imu",
        "  /wheel/odom: nav_msgs/Odometry",
    ]


def build_dataset(spec: DatasetSpec, root: str | Path | None = None):
    root = Path(root or spec.root)
    root.mkdir(parents=True, exist_ok=True)
    for sub in ["camera/images", "imu", "odom", "calibration", "ground_truth",
                "pipe", "frames", "pointcloud", "detections"]:
        (root / sub).mkdir(parents=True, exist_ok=True)

    tables = build_sensor_tables(spec.motion, seed=spec.seed)
    cam_tab = tables["cam"]
    n = len(cam_tab["t_s"])
    rng = np.random.default_rng(spec.seed + 101)

    # Pipe model and static calibration assets.
    write_pipe_assets(root / "pipe", spec.pipe)
    _write_csv(root / "ground_truth" / "defects_ground_truth.csv",
               ["id", "kind", "theta_deg", "z_mm", "amplitude_mm",
                "sigma_theta_deg", "sigma_z_mm", "width_deg"],
               [[f"D{i+1:02d}", d.kind, f"{d.theta_deg:.3f}", f"{d.z_mm:.3f}",
                 f"{d.amplitude_mm:.4f}", f"{d.sigma_theta_deg:.3f}",
                 f"{d.sigma_z_mm:.3f}", f"{d.width_deg:.3f}"]
                for i, d in enumerate(spec.pipe.defects)])
    _write_yaml(root / "camera" / "camera_info.yaml", _camera_info_yaml(spec))
    _write_yaml(root / "calibration" / "cone_mirror.yaml", _cone_yaml(spec))
    _write_yaml(root / "calibration" / "laser.yaml", [
        "type: line_laser_ring",
        "wavelength_nm: 650",
        "power_mw: 30",
        "beam_profile: gaussian",
        "sheet_thickness_mm: 0.35",
        "plane_normal_in_camera: [0, 0, 1]",
        "plane_offset_mm: 0",
        "safety: enclosed_path_interlock",
    ])
    _write_yaml(root / "calibration" / "extrinsics.yaml", [
        "parent_frame: base_link",
        "child_frame: camera_optical_frame",
        "translation_m: [0.0, 0.0, -0.10]",
        "rotation_quat_xyzw: [0.0, 0.0, 0.0, 1.0]",
        "note: cone/camera rigidly mounted on the inspection head",
    ])
    m = spec.motion
    _write_yaml(root / "odom" / "wheel_params.yaml", [
        f"wheel_radius_mm: {m.wheel_radius_mm}",
        f"wheel_track_mm: {m.wheel_track_mm}",
        f"encoder_cpr: {m.encoder_cpr}",
        f"gear_ratio: {m.gear_ratio}",
        f"ticks_per_rev: {m.ticks_per_rev}",
        f"wheel_circumference_mm: {m.wheel_circumference_mm:.6f}",
        f"slip_model: multiplicative_{m.slip:.4f}",
    ])
    _write_yaml(root / "imu" / "imu_info.yaml", [
        "frame_id: imu_link",
        "rate_hz: 200",
        "gyro_noise_radps: 0.00035",
        "accel_noise_mps2: 0.018",
        "gyro_bias_radps: [0.0004, -0.0003, 0.0006]",
        "accel_bias_mps2: [0.012, -0.008, 0.020]",
        "units: SI",
    ])

    imu = tables["imu"]
    _write_csv(root / "imu" / "imu.csv",
               ["stamp_ns", "ax", "ay", "az", "gx", "gy", "gz", "qx", "qy", "qz", "qw"],
               [[int(imu["stamp_ns"][i]), f"{imu['ax'][i]:.6f}", f"{imu['ay'][i]:.6f}",
                 f"{imu['az'][i]:.6f}", f"{imu['gx'][i]:.6f}", f"{imu['gy'][i]:.6f}",
                 f"{imu['gz'][i]:.6f}", f"{imu['qx'][i]:.6f}", f"{imu['qy'][i]:.6f}",
                 f"{imu['qz'][i]:.6f}", f"{imu['qw'][i]:.6f}"] for i in range(len(imu["t_s"]))])

    odom = tables["odom"]
    _write_csv(root / "odom" / "wheel_odom.csv",
               ["stamp_ns", "left_ticks", "right_ticks", "left_vel_mps", "right_vel_mps",
                "vx_mps", "wz_radps", "distance_m", "x_m", "y_m", "yaw_rad"],
               [[int(odom["stamp_ns"][i]), int(odom["left_ticks"][i]), int(odom["right_ticks"][i]),
                 f"{odom['left_vel_mps'][i]:.6f}", f"{odom['right_vel_mps'][i]:.6f}",
                 f"{odom['vx_mps'][i]:.6f}", f"{odom['wz_radps'][i]:.6f}",
                 f"{odom['distance_m'][i]:.6f}", f"{odom['x_m'][i]:.6f}",
                 f"{odom['y_m'][i]:.6f}", f"{odom['yaw_rad'][i]:.6f}"]
                for i in range(len(odom["t_s"]))])

    # Camera frames, timestamps, ground truth maps.
    frames = []
    gt_theta = None
    gt_r_true = []
    gt_r_base = []
    gt_rho = []
    pose_rows = []
    for i in range(n):
        t_s = float(cam_tab["t_s"][i])
        z_true = float(cam_tab["z_true_mm"][i])
        z_est = float(cam_tab["z_est_mm"][i])
        stamp = int(cam_tab["stamp_ns"][i])
        res = render_frame(spec.pipe, spec.camera, spec.cone, z_true, rng, i, stamp, z_est)
        image_rel = f"camera/images/frame_{i:06d}.jpg"
        Image.fromarray(res.image).save(root / image_rel, quality=spec.camera.jpeg_quality)
        frames.append({
            "frame_id": i,
            "stamp_ns": stamp,
            "t_s": t_s,
            "image": image_rel,
            "z_true_mm": z_true,
            "z_est_mm": z_est,
        })
        gt_theta = res.ground_truth["theta"]
        gt_r_true.append(res.ground_truth["r_true"].astype(np.float32))
        gt_r_base.append(res.ground_truth["r_base"].astype(np.float32))
        gt_rho.append(res.ground_truth["rho_px"].astype(np.float32))
        pose_rows.append([stamp, f"{t_s:.6f}", "0.000000", "0.000000", f"{z_true/1000.0:.6f}",
                          f"{cam_tab['roll'][i]:.6f}", f"{cam_tab['pitch'][i]:.6f}",
                          f"{cam_tab['yaw'][i]:.6f}", "0.000000", "0.000000", "0.000000", "1.000000"])

    _write_csv(root / "camera" / "timestamps.csv",
               ["frame_id", "stamp_ns", "image", "z_true_mm", "z_est_mm", "exposure_us"],
               [[f["frame_id"], f["stamp_ns"], f["image"], f"{f['z_true_mm']:.4f}",
                 f"{f['z_est_mm']:.4f}", spec.camera.exposure_us] for f in frames])
    _write_csv(root / "frames" / "index.csv",
               ["frame_id", "stamp_ns", "image", "z_true_mm", "z_est_mm"],
               [[f["frame_id"], f["stamp_ns"], f["image"], f"{f['z_true_mm']:.4f}",
                 f"{f['z_est_mm']:.4f}"] for f in frames])
    _write_csv(root / "ground_truth" / "pose.csv",
               ["stamp_ns", "t_s", "x_m", "y_m", "z_m", "roll", "pitch", "yaw",
                "qx", "qy", "qz", "qw"], pose_rows)
    np.savez_compressed(root / "ground_truth" / "wall_maps.npz",
                        theta=gt_theta,
                        z_mm=np.array([f["z_true_mm"] for f in frames], dtype=np.float32),
                        r_true=np.stack(gt_r_true),
                        r_base=np.stack(gt_r_base),
                        rho_px=np.stack(gt_rho))

    _write_yaml(root / "dataset.yaml", _dataset_yaml(spec, n))
    summary = {
        "name": spec.name,
        "pipe": spec.pipe.to_dict(),
        "camera": spec.camera.to_dict(),
        "cone": spec.cone.to_dict(spec.camera),
        "motion": spec.motion.to_dict(),
        "frames": frames,
        "defects": [d.to_dict() for d in spec.pipe.defects],
        "sensor_counts": {"camera": n, "imu": int(len(imu["t_s"])), "odom": int(len(odom["t_s"]))},
        "paths": {
            "camera_info": "camera/camera_info.yaml",
            "cone": "calibration/cone_mirror.yaml",
            "imu": "imu/imu.csv",
            "odom": "odom/wheel_odom.csv",
            "wall_maps": "ground_truth/wall_maps.npz",
        },
    }
    with open(root / "dataset.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary, tables
