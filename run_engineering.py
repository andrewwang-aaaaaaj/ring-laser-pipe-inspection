# -*- coding: utf-8 -*-
"""Build the engineering dataset and run the inspection pipeline end to end."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[0]
sys.path.insert(0, str(ROOT))

from src.engineering.config import DatasetSpec
from src.engineering.dataset import build_dataset
from src.engineering.inspection import run_inspection

DATASET = ROOT / "outputs_engineering" / "dataset"
INSPECTION = ROOT / "outputs_engineering" / "inspection"


def main():
    spec = DatasetSpec()
    t0 = time.time()
    summary, _ = build_dataset(spec, str(DATASET))
    print(f"dataset: {len(summary['frames'])} frames, "
          f"{summary['sensor_counts']['imu']} imu, {summary['sensor_counts']['odom']} odom, "
          f"{time.time() - t0:.1f}s")

    t1 = time.time()
    result = run_inspection(str(DATASET), str(INSPECTION))
    m = result["metrics"]
    print(f"inspection: {m['detected_count']} detections, "
          f"delta_mae={m['delta_mae_mm']:.4f} mm, "
          f"delta_rmse={m['delta_rmse_mm']:.4f} mm, "
          f"{time.time() - t1:.1f}s")
    print("defects:", json.dumps(result["defects"], ensure_ascii=False, indent=2))
    print("inspection metadata:", INSPECTION / "ui_data.json")


if __name__ == "__main__":
    main()
