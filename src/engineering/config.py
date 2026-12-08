# -*- coding: utf-8 -*-
"""Configuration for the engineering-grade ring-laser inspection simulation.

The model is deliberately explicit: every number that appears in the dataset
(cone, camera, laser, wheel, IMU, pipe) is part of the calibration and can be
changed without touching the generator or the detector.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Tuple


@dataclass
class DefectSpec:
    kind: str                  # bump | dent | step
    theta_deg: float
    z_mm: float
    amplitude_mm: float
    sigma_theta_deg: float = 6.0
    sigma_z_mm: float = 12.0
    width_deg: float = 18.0

    def to_dict(self):
        return asdict(self)


@dataclass
class PipeSpec:
    name: str = "DN100 cast-iron sewer pipe"
    radius_mm: float = 50.0
    length_mm: float = 4000.0
    ovality_mm: float = 0.25
    ovality_phase_rad: float = 0.55
    defects: List[DefectSpec] = field(default_factory=lambda: [
        # z values are aligned to the 5 Hz camera grid: z = 120 + 30*k mm.
        DefectSpec("bump", 30.0, 450.0, 1.30, 7.0, 30.0),
        DefectSpec("dent", 110.0, 780.0, -1.10, 9.0, 35.0),
        DefectSpec("step", 190.0, 1110.0, 0.75, 6.0, 8.0, 22.0),
        DefectSpec("bump", 250.0, 1440.0, 0.90, 6.0, 28.0),
        DefectSpec("dent", 320.0, 1770.0, -1.40, 8.0, 40.0),
        DefectSpec("bump", 70.0, 2100.0, 1.60, 7.0, 32.0),
        DefectSpec("dent", 150.0, 2460.0, -0.85, 9.0, 38.0),
        DefectSpec("step", 280.0, 3000.0, 0.90, 6.0, 8.0, 20.0),
        DefectSpec("bump", 340.0, 3330.0, 1.15, 6.0, 30.0),
        DefectSpec("dent", 40.0, 3600.0, -1.25, 8.0, 36.0),
    ])

    def to_dict(self):
        d = asdict(self)
        d["defects"] = [x.to_dict() for x in self.defects]
        return d


@dataclass
class CameraSpec:
    width: int = 1280
    height: int = 720
    fx: float = 1500.0
    fy: float = 1500.0
    cx: float = 640.0
    cy: float = 360.0
    distortion: Tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.0)
    exposure_us: int = 8000
    gain_db: float = 0.0
    jpeg_quality: int = 92

    def K(self):
        return [[self.fx, 0.0, self.cx],
                [0.0, self.fy, self.cy],
                [0.0, 0.0, 1.0]]

    def to_dict(self):
        d = asdict(self)
        d["K"] = self.K()
        return d


@dataclass
class ConeMirrorSpec:
    """Paraxial 45-degree cone model used by the synthetic sensor.

    A point laser is expanded by the cone into a 360-degree sheet at the
    laser plane.  For the synthetic camera we use the calibrated radial
    mapping rho = a * (R - cone_radius_mm) + rho_center, where
    a = fx / (2 * camera_to_cone_mm * tan(half_angle)).
    This is the same first-order relation used to initialise a real
    cone-mirror calibration; the full ray trace is intentionally avoided in
    the demo so the dataset remains explainable.
    """
    half_angle_deg: float = 45.0
    cone_radius_mm: float = 20.0
    camera_to_cone_mm: float = 100.0
    laser_plane_z_mm: float = 0.0
    rho_center_px: float = 0.0
    reflectivity: float = 0.92

    @property
    def rho_per_mm(self) -> float:
        import math
        return self.rho_center_px or 1.0  # replaced by helper below

    def scale(self, camera: CameraSpec) -> float:
        import math
        return camera.fx / (2.0 * self.camera_to_cone_mm * math.tan(math.radians(self.half_angle_deg)))

    def offset(self, camera: CameraSpec) -> float:
        return -self.scale(camera) * self.cone_radius_mm

    def to_dict(self, camera: CameraSpec):
        d = asdict(self)
        d["rho_per_mm"] = self.scale(camera)
        d["rho_offset_px"] = self.offset(camera)
        d["model"] = "paraxial_cone_45deg"
        return d


@dataclass
class MotionSpec:
    duration_s: float = 24.0
    camera_hz: float = 5.0
    imu_hz: float = 200.0
    odom_hz: float = 50.0
    start_z_mm: float = 120.0
    speed_mm_s: float = 150.0
    wheel_radius_mm: float = 50.0
    wheel_track_mm: float = 180.0
    encoder_cpr: int = 1024
    gear_ratio: float = 20.0
    slip: float = 0.004
    epoch_ns: int = 1_767_225_600_000_000_000  # 2026-01-01T00:00:00Z

    @property
    def ticks_per_rev(self) -> float:
        return float(self.encoder_cpr) * float(self.gear_ratio)

    @property
    def wheel_circumference_mm(self) -> float:
        import math
        return 2.0 * math.pi * self.wheel_radius_mm

    def to_dict(self):
        d = asdict(self)
        d["ticks_per_rev"] = self.ticks_per_rev
        d["wheel_circumference_mm"] = self.wheel_circumference_mm
        return d


@dataclass
class DatasetSpec:
    name: str = "ring_laser_pipe_engineering_v1"
    root: str = "outputs_engineering/dataset"
    seed: int = 20261203
    camera: CameraSpec = field(default_factory=CameraSpec)
    cone: ConeMirrorSpec = field(default_factory=ConeMirrorSpec)
    pipe: PipeSpec = field(default_factory=PipeSpec)
    motion: MotionSpec = field(default_factory=MotionSpec)

    def to_dict(self):
        return {
            "name": self.name,
            "seed": self.seed,
            "camera": self.camera.to_dict(),
            "cone": self.cone.to_dict(self.camera),
            "pipe": self.pipe.to_dict(),
            "motion": self.motion.to_dict(),
        }
