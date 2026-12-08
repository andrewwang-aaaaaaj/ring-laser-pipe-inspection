# -*- coding: utf-8 -*-
"""Configuration objects for the virtual ring-laser pipe inspection demo."""
from dataclasses import dataclass, field, asdict
from typing import List


@dataclass
class Defect:
    kind: str              # bump, dent, step
    theta_deg: float       # circumferential center
    z_mm: float            # axial center
    amplitude_mm: float    # positive outward / negative inward
    sigma_theta_deg: float = 6.0
    sigma_z_mm: float = 10.0
    theta_width_deg: float = 18.0   # only for step

    def to_dict(self):
        return asdict(self)


@dataclass
class PipeConfig:
    name: str = "DN100-like synthetic pipe"
    radius_mm: float = 50.0
    length_mm: float = 300.0
    ovality_mm: float = 0.35
    ovality_phase_rad: float = 0.4
    defects: List[Defect] = field(default_factory=lambda: [
        Defect("bump", 42.0, 118.0, 1.50, 6.0, 9.0),
        Defect("dent", 205.0, 205.0, -1.20, 8.0, 12.0),
        Defect("step", 315.0, 78.0, 0.80, 0.0, 0.0, 24.0),
    ])


@dataclass
class CameraConfig:
    width: int = 1280
    height: int = 720
    fx: float = 1000.0
    fy: float = 1000.0
    cx: float = 640.0
    cy: float = 360.0
    eye_mm: tuple = (10.0, -8.0, -250.0)
    target_mm: tuple = (0.0, 0.0, 150.0)
    up: tuple = (0.0, -1.0, 0.0)   # keep image x to the right, y down
    laser_wavelength_nm: int = 650
    laser_power_mw: float = 30.0
    exposure_gain: float = 1.0

    def K(self):
        return [[self.fx, 0.0, self.cx],
                [0.0, self.fy, self.cy],
                [0.0, 0.0, 1.0]]

    def to_dict(self):
        d = asdict(self)
        d["K"] = self.K()
        return d
