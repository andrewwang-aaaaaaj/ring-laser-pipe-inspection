# -*- coding: utf-8 -*-
"""Randomised 50-trial acceptance test for the ring-laser geometry chain.

Each trial creates a fresh pipe with one bump, one dent and one step at
different axial positions, renders one frame at each defect, extracts the
ring, reconstructs the radius and runs the same detector used by the
engineering pipeline.  The truth is never passed to the detector.

This is an acceptance test for the *synthetic geometry chain*: it measures
whether the inversion and detection logic recover known defects under
changing diameter, ovality, defect amplitude/width and sensor noise.  It is
not a substitute for a real calibration/field test.
"""
from __future__ import annotations

import csv
import json
import math
from io import BytesIO
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

from .camera_sim import render_frame
from .config import CameraSpec, ConeMirrorSpec, DefectSpec, PipeSpec
from .inspection import _fourier_baseline, detect_defects, extract_ring


def _angle_err(a, b):
    d = abs((a - b + 180.0) % 360.0 - 180.0)
    return float(d)


def _make_pipe(rng):
    radius = float(rng.uniform(40.0, 60.0))  # DN80..DN120
    ovality = float(rng.uniform(0.05, 0.32))
    phase = float(rng.uniform(0.0, 2.0 * math.pi))
    angles = np.sort(rng.uniform(0.0, 2.0 * math.pi, 3))
    # Keep the three angular defects separated by at least 65 degrees.
    while min(
        _angle_err(math.degrees(angles[0]), math.degrees(angles[1])),
        _angle_err(math.degrees(angles[1]), math.degrees(angles[2])),
        _angle_err(math.degrees(angles[2]), math.degrees(angles[0])),
    ) < 65.0:
        angles = np.sort(rng.uniform(0.0, 2.0 * math.pi, 3))

    zs = np.sort(rng.uniform(380.0, 3600.0, 3))
    while min(np.diff(zs)) < 650.0:
        zs = np.sort(rng.uniform(380.0, 3600.0, 3))

    bump = DefectSpec(
        "bump", math.degrees(angles[0]) % 360.0, float(zs[0]),
        float(rng.uniform(0.8, 1.8)), float(rng.uniform(5.0, 8.0)),
        float(rng.uniform(18.0, 40.0)), float(rng.uniform(14.0, 19.0)),
    )
    dent = DefectSpec(
        "dent", math.degrees(angles[1]) % 360.0, float(zs[1]),
        float(rng.uniform(-1.6, -0.7)), float(rng.uniform(6.0, 10.0)),
        float(rng.uniform(25.0, 50.0)), float(rng.uniform(14.0, 19.0)),
    )
    step = DefectSpec(
        "step", math.degrees(angles[2]) % 360.0, float(zs[2]),
        float(rng.uniform(0.6, 1.0)), 6.0, 8.0,
        float(rng.uniform(22.0, 28.0)),
    )
    return PipeSpec(
        name=f"benchmark-DN{2 * radius:.0f}",
        radius_mm=radius,
        length_mm=4000.0,
        ovality_mm=ovality,
        ovality_phase_rad=phase,
        defects=[bump, dent, step],
    )


def run_benchmark(n_trials: int = 50, out_dir: str | Path | None = None, seed: int = 20261207):
    if n_trials < 1:
        raise ValueError("trials must be positive")
    out = Path(out_dir or "outputs_engineering/benchmark50")
    out.mkdir(parents=True, exist_ok=True)
    case_dir = out / "cases"
    case_dir.mkdir(exist_ok=True)

    cam0 = CameraSpec()
    cone0 = ConeMirrorSpec()
    rng = np.random.default_rng(seed)

    trials = []
    for ti in range(n_trials):
        pipe = _make_pipe(rng)
        # Vary the effective sensor geometry slightly, as a real build would.
        cam = replace(
            cam0,
            fx=float(cam0.fx * rng.uniform(0.985, 1.015)),
            fy=float(cam0.fy * rng.uniform(0.985, 1.015)),
            gain_db=float(rng.uniform(-1.5, 1.5)),
        )
        cone = replace(
            cone0,
            camera_to_cone_mm=float(rng.uniform(95.0, 105.0)),
            cone_radius_mm=float(rng.uniform(19.5, 20.5)),
        )
        rows = []
        for di, d in enumerate(pipe.defects):
            rr = np.random.default_rng(int(rng.integers(0, 2**31 - 1)))
            z = float(d.z_mm)
            result = render_frame(
                pipe, cam, cone, z, rr, frame_id=ti * 10 + di,
                stamp_ns=1_767_225_600_000_000_000 + int(z * 1e6),
            )
            # A little trial-to-trial shot/read noise beyond the generator.
            img = np.clip(
                result.image.astype(np.float32) + rr.normal(0.0, float(rng.uniform(0.5, 2.5)), result.image.shape),
                0, 255,
            ).astype(np.uint8)
            stream = BytesIO()
            Image.fromarray(img).save(stream, format="JPEG", quality=92)
            stream.seek(0)
            theta, _, radius, _, _ = extract_ring(stream, cam, cone)
            fit, _, _ = _fourier_baseline(theta, radius)
            dets = detect_defects(theta, radius - fit, z)

            # One labelled feature per frame. Associate by geometry alone so a
            # wrong class cannot be hidden by picking a more distant candidate.
            nearest = min(dets, key=lambda q: _angle_err(q["theta_deg"], d.theta_deg), default=None)
            located = nearest is not None and _angle_err(nearest["theta_deg"], d.theta_deg) <= 12.0
            match = nearest if located and nearest["kind"] == d.kind else None
            err = "" if match else ("wrong type" if located else "outside 12 deg" if nearest else "no candidate")

            row = {
                "trial": ti,
                "defect": d.kind,
                "radius_mm": pipe.radius_mm,
                "ovality_mm": pipe.ovality_mm,
                "theta_true": round(float(d.theta_deg), 2),
                "z_true": round(float(d.z_mm), 2),
                "amp_true": round(float(d.amplitude_mm), 3),
                "detected": int(match is not None),
                "located": int(located),
                "kind_detected": match["kind"] if match else (nearest["kind"] if nearest else ""),
                "theta_det": match["theta_deg"] if match else (nearest["theta_deg"] if nearest else None),
                "amp_det": match["amplitude_mm"] if match else (nearest["amplitude_mm"] if nearest else None),
                "n_det": len(dets),
                "error": err,
            }
            if match:
                row["theta_err"] = round(_angle_err(match["theta_deg"], d.theta_deg), 2)
                row["amp_err"] = round(abs(float(match["amplitude_mm"]) - float(d.amplitude_mm)), 3)
            rows.append(row)

            # Save a handful of representative cases for the deck.
            if ti < 6 and di in (0, 1, 2):
                name = f"t{ti:02d}_{d.kind}.jpg"
                Image.fromarray(img).save(case_dir / name, quality=92)

        trials.append({"trial": ti, "pipe": pipe.name, "radius_mm": pipe.radius_mm,
                       "ovality_mm": pipe.ovality_mm, "rows": rows})
        print(f"trial {ti + 1}/{n_trials} done", flush=True)

    flat = [r for t in trials for r in t["rows"]]
    detected = [r for r in flat if r["detected"]]
    located_rows = [r for r in flat if r["located"]]
    matched_trials = sum(1 for t in trials if all(r["detected"] for r in t["rows"]))
    by_kind = {}
    for kind in ("bump", "dent", "step"):
        part = [r for r in flat if r["defect"] == kind]
        by_kind[kind] = {
            "n": len(part),
            "detected": sum(r["detected"] for r in part),
            "rate": round(sum(r["detected"] for r in part) / max(1, len(part)), 4),
        }
    metrics = {
        "seed": seed,
        "located": len(located_rows),
        "trials": n_trials,
        "defect_instances": len(flat),
        "all_three_correct_trials": matched_trials,
        "trial_accuracy": round(matched_trials / max(1, n_trials), 4),
        "detected": len(detected),
        "detection_rate": round(len(detected) / max(1, len(flat)), 4),
        "type_accuracy": round(len(detected) / len(located_rows), 4) if located_rows else None,
        "amplitude_mae_mm": round(float(np.mean([r["amp_err"] for r in detected])), 4) if detected else None,
        "angle_mae_deg": round(float(np.mean([r["theta_err"] for r in detected])), 4) if detected else None,
        "false_positives_per_frame": round(float(np.mean([r["n_det"] - r["located"] for r in flat])), 3),
        "by_kind": by_kind,
    }
    (out / "summary.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "trials.json").write_text(json.dumps(trials, ensure_ascii=False, indent=2), encoding="utf-8")
    fieldnames = []
    for r in flat:
        for k in r:
            if k not in fieldnames:
                fieldnames.append(k)
    with (out / "trials.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(flat)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run randomized ring-laser benchmark.")
    parser.add_argument("--trials", type=int, default=50)
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument("--out", default="outputs_engineering/benchmark50")
    args = parser.parse_args()
    run_benchmark(n_trials=args.trials, out_dir=args.out, seed=args.seed)
