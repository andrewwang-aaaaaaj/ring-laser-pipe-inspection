# -*- coding: utf-8 -*-
"""One-command demo: synthetic ring-laser dataset -> reconstruction -> dashboard."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.pipeline import run_pipeline
from src.simulate import make_dataset
from visualize import make_dashboard

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "outputs" / "dataset"
RUN = ROOT / "outputs" / "run1"


def _native(value):
    if isinstance(value, dict):
        return {k: _native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(v) for v in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


def main():
    # Put frames exactly at the three defect peaks so the metrics are meaningful.
    z_values = [0, 60, 78, 118, 180, 205, 240, 300]
    make_dataset(DATASET, z_values=z_values)
    metrics = run_pipeline(DATASET, RUN)["metrics"]
    make_dashboard(DATASET, RUN, ROOT / "outputs" / "dashboard.png", ROOT / "outputs" / "dashboard.html")
    print(json.dumps(_native(metrics), ensure_ascii=False, indent=2))
    print("dashboard:", ROOT / "outputs" / "dashboard.png")
    print("html     :", ROOT / "outputs" / "dashboard.html")


if __name__ == "__main__":
    main()
