"""Build a portable .rscan data bundle. Only the build PC needs Python."""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np


def bundle(root, output):
    inspection = root / "inspection"
    dataset = root / "dataset"
    bench = root / "benchmark50"
    raw = (inspection / "ui_data.json").read_bytes()
    ui = json.loads(raw)
    frames = ui["frames"]
    rec = np.load(inspection / "reconstruction.npz")
    wall = np.load(dataset / "ground_truth" / "wall_maps.npz")
    theta = rec["theta"]
    n = len(theta)
    if not np.allclose(theta, np.arange(n) * 2*np.pi/n):
        raise ValueError("Expected uniform angular sampling")
    truth = np.stack([np.interp(theta, wall["theta"], row, period=2*np.pi)
                      for row in wall["r_true"] - wall["r_base"]])
    arrays = np.stack([rec["r_map"], rec["rho_map"], rec["delta_map"], truth], axis=1)
    if arrays.shape != (len(frames), 4, n) or not np.isfinite(arrays).all():
        raise ValueError("Invalid reconstruction")
    if not np.allclose([f["z_true_mm"] for f in frames], rec["z_mm"]):
        raise ValueError("Mismatched frame positions")
    trial_file = bench / "trials.json"
    trials = json.loads(trial_file.read_bytes()) if trial_file.exists() else []
    manifest = dict(version=2, rays=n, name=ui["meta"]["pipe"]["name"],
                    fingerprint=hashlib.sha256(raw).hexdigest(), meta=ui["meta"],
                    metrics=ui["metrics"], defects=ui["detected_defects"],
                    frames=[{k: f[k] for k in ("t_s", "z_est_mm", "z_true_mm", "peak_mm",
                                               "detections", "imu", "odom")} for f in frames],
                    trials=[r for t in trials for r in t["rows"]],
                    imu=ui["imu_series"], odom=ui["odom_series"])
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(".rscan.tmp")
    with zipfile.ZipFile(temp, "w") as z:
        z.writestr("scan.json", json.dumps(manifest, ensure_ascii=False, allow_nan=False,
                                           separators=(",", ":")).encode(), zipfile.ZIP_DEFLATED)
        z.writestr("profiles.bin", arrays.astype("<f4").tobytes(), zipfile.ZIP_DEFLATED)
        for k, f in enumerate(frames):
            path = (dataset / f["image"]).resolve()
            if not path.is_relative_to(dataset.resolve()):
                raise ValueError("Frame outside dataset")
            z.write(path, f"frames/{k}.jpg")
    temp.replace(output)
    print(f"{len(frames)} frames | {n} rays | {len(manifest['trials'])} trials | {output}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="outputs_engineering", type=Path)
    ap.add_argument("--out", default="build/native/demo.rscan", type=Path)
    args = ap.parse_args()
    bundle(args.root, args.out)
