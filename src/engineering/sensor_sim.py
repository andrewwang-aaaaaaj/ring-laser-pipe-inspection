# -*- coding: utf-8 -*-
"""Motion, IMU and differential-drive wheel odometry synthesis."""
from __future__ import annotations

import math

import numpy as np

from .config import MotionSpec


def _quat_from_euler(roll, pitch, yaw):
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        cr * cp * cy + sr * sp * sy,
    )


def pose_at(t, motion: MotionSpec):
    """Analytic robot pose.  Small oscillations make IMU/odom non-trivial."""
    t = np.asarray(t, dtype=float)
    w = 2.0 * np.pi
    z_mm = motion.start_z_mm + motion.speed_mm_s * t + 0.004 * np.sin(w * 0.35 * t)
    v_mm_s = motion.speed_mm_s + 0.004 * w * 0.35 * np.cos(w * 0.35 * t)
    a_mm_s2 = -0.004 * (w * 0.35) ** 2 * np.sin(w * 0.35 * t)
    roll = 0.0040 * np.sin(w * 0.23 * t)
    pitch = 0.0030 * np.sin(w * 0.31 * t + 0.5)
    yaw = 0.0120 * np.sin(w * 0.17 * t)
    return {
        "z_mm": z_mm,
        "v_mm_s": v_mm_s,
        "a_mm_s2": a_mm_s2,
        "roll": roll,
        "pitch": pitch,
        "yaw": yaw,
    }


def build_sensor_tables(motion: MotionSpec, seed: int = 7):
    rng = np.random.default_rng(seed)
    g = 9.80665

    # ---- IMU: 200 Hz -----------------------------------------------------
    dt_imu = 1.0 / motion.imu_hz
    t_imu = np.arange(0.0, motion.duration_s + 1e-9, dt_imu)
    p = pose_at(t_imu, motion)
    roll, pitch, yaw = p["roll"], p["pitch"], p["yaw"]
    # Angular velocity from finite differences of the analytic attitude.
    gyro = np.column_stack([
        np.gradient(roll, dt_imu),
        np.gradient(pitch, dt_imu),
        np.gradient(yaw, dt_imu),
    ])
    # Specific force in the sensor frame (gravity + small vibration).
    ax = -g * np.sin(pitch) + 0.018 * np.sin(2 * np.pi * 7.3 * t_imu)
    ay = g * np.sin(roll) * np.cos(pitch) + 0.014 * np.sin(2 * np.pi * 5.1 * t_imu + 0.7)
    az = g * np.cos(roll) * np.cos(pitch) + 0.020 * np.sin(2 * np.pi * 9.7 * t_imu + 1.2)
    acc = np.column_stack([ax, ay, az])
    # Constant bias + white noise: realistic low-cost MEMS.
    acc = acc + np.array([0.012, -0.008, 0.020]) + rng.normal(0, 0.018, acc.shape)
    gyro = gyro + np.array([0.0004, -0.0003, 0.0006]) + rng.normal(0, 0.00035, gyro.shape)
    quat = np.array([_quat_from_euler(roll[i], pitch[i], yaw[i]) for i in range(len(t_imu))])
    imu = {
        "stamp_ns": (motion.epoch_ns + np.round(t_imu * 1e9)).astype(np.int64),
        "t_s": t_imu,
        "ax": acc[:, 0], "ay": acc[:, 1], "az": acc[:, 2],
        "gx": gyro[:, 0], "gy": gyro[:, 1], "gz": gyro[:, 2],
        "qx": quat[:, 0], "qy": quat[:, 1], "qz": quat[:, 2], "qw": quat[:, 3],
        "frame_id": "imu_link",
    }

    # ---- Wheel odometry: 50 Hz -------------------------------------------
    dt_odom = 1.0 / motion.odom_hz
    t_odom = np.arange(0.0, motion.duration_s + 1e-9, dt_odom)
    p_odom = pose_at(t_odom, motion)
    v_mps = p_odom["v_mm_s"] / 1000.0
    # Small yaw rate from the attitude model (rad/s).
    wz = np.gradient(p_odom["yaw"], dt_odom)
    left_v = v_mps - 0.5 * motion.wheel_track_mm / 1000.0 * wz
    right_v = v_mps + 0.5 * motion.wheel_track_mm / 1000.0 * wz
    # Wheel slip and quantization: multiplicative, then integrate ticks.
    left_v = left_v * (1.0 + motion.slip * np.sin(2 * np.pi * 0.9 * t_odom) + rng.normal(0, 0.0015, len(t_odom)))
    right_v = right_v * (1.0 - motion.slip * np.sin(2 * np.pi * 0.9 * t_odom + 0.4) + rng.normal(0, 0.0015, len(t_odom)))
    ticks_per_m = motion.ticks_per_rev / (motion.wheel_circumference_mm / 1000.0)
    left_ticks = np.round(np.cumsum(left_v) * dt_odom * ticks_per_m).astype(np.int64)
    right_ticks = np.round(np.cumsum(right_v) * dt_odom * ticks_per_m).astype(np.int64)
    left_ticks -= left_ticks[0]
    right_ticks -= right_ticks[0]
    distance = 0.5 * (left_ticks + right_ticks) / ticks_per_m
    # Re-integrate a noisy yaw/pose from wheel speeds for odometry output.
    yaw_odom = np.cumsum(wz) * dt_odom + rng.normal(0, 0.0008, len(t_odom))
    yaw_odom -= yaw_odom[0]
    x_odom = np.cumsum(v_mps * np.cos(yaw_odom)) * dt_odom
    y_odom = np.cumsum(v_mps * np.sin(yaw_odom)) * dt_odom
    odom = {
        "stamp_ns": (motion.epoch_ns + np.round(t_odom * 1e9)).astype(np.int64),
        "t_s": t_odom,
        "left_ticks": left_ticks,
        "right_ticks": right_ticks,
        "left_vel_mps": left_v,
        "right_vel_mps": right_v,
        "vx_mps": v_mps,
        "wz_radps": wz,
        "distance_m": distance,
        "x_m": x_odom,
        "y_m": y_odom,
        "yaw_rad": yaw_odom,
        "frame_id": "odom",
    }

    # ---- Camera trigger: 5 Hz -------------------------------------------
    n_cam = int(math.floor(motion.duration_s * motion.camera_hz)) + 1
    t_cam = np.arange(n_cam, dtype=float) / motion.camera_hz
    t_cam = t_cam[t_cam <= motion.duration_s + 1e-9]
    cam_pose = pose_at(t_cam, motion)
    z_est = motion.start_z_mm + np.interp(t_cam, t_odom, distance) * 1000.0
    cam = {
        "stamp_ns": (motion.epoch_ns + np.round(t_cam * 1e9)).astype(np.int64),
        "t_s": t_cam,
        "z_true_mm": cam_pose["z_mm"],
        "z_est_mm": z_est,
        "v_mm_s": cam_pose["v_mm_s"],
        "roll": cam_pose["roll"],
        "pitch": cam_pose["pitch"],
        "yaw": cam_pose["yaw"],
        "exposure_us": np.full(len(t_cam), 8000, dtype=np.int32),
    }
    return {"imu": imu, "odom": odom, "cam": cam}
