"""Small deterministic checks for the engineering pipeline. No dataset required."""
import io
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout

import numpy as np
from PIL import Image

from src.engineering.camera_sim import radius_from_rho, rho_from_radius, render_frame
from src.engineering.config import CameraSpec, ConeMirrorSpec, PipeSpec
from src.engineering.inspection import (
    _downsample_series, _fourier_baseline, detect_defects, extract_ring,
)
from src.engineering.benchmark import run_benchmark


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.deg = np.arange(720) / 2
        self.th = np.deg2rad(self.deg)

    def distance(self, center):
        return (self.deg - center + 180) % 360 - 180

    def test_wrap_and_multiple_runs(self):
        d = np.where(abs(self.distance(348)) <= 13, .79, 0)
        d += np.where(abs(self.distance(140)) <= 8, .65, 0)
        results = sorted(detect_defects(self.th, d, 100), key=lambda x: x["theta_deg"])
        self.assertEqual([x["theta_deg"] for x in results], [140, 348])
        self.assertEqual(results[1]["width_deg"], 26)
        self.assertEqual(results[1]["kind"], "step")

    def test_bump_width_invariant_across_seam(self):
        for center in [0, 7, 112, 359.5]:
            for amp in [.55, .82, 1.65]:
                d = amp * np.exp(-.5 * (self.distance(center) / 7)**2)
                result, = detect_defects(self.th, d, 0)
                self.assertEqual(result["kind"], "bump")
                self.assertAlmostEqual(result["theta_deg"], center, places=1)

    def test_adjacent_signs(self):
        d = np.zeros(720)
        d[90:112], d[112:140] = .75, -.9
        results = detect_defects(self.th, d, 0)
        self.assertEqual({x["kind"] for x in results}, {"dent", "step"})

    def test_robust_baseline(self):
        nominal = 50 + .26 * np.cos(2 * self.th + .55) + .12 * np.cos(self.th)
        r = nominal - 1.2 * np.exp(-.5 * (self.distance(359) / 9)**2)
        r += np.random.default_rng(66).normal(0, .006, len(r))
        fitted, _, _ = _fourier_baseline(self.th, r)
        self.assertLess(np.max(abs(fitted - nominal)), .01)
        self.assertEqual(detect_defects(self.th, r - fitted, 100)[0]["kind"], "dent")

    def test_calibration_offset(self):
        cam = CameraSpec()
        for bias in [-5, 0, 3.4]:
            cone = ConeMirrorSpec(rho_center_px=bias)
            radii = np.array([40, 50, 60])
            rho = rho_from_radius(radii, cam, cone)
            np.testing.assert_allclose(rho, cone.scale(cam) * radii + cone.offset(cam))
            np.testing.assert_allclose(radius_from_rho(rho, cam, cone), radii)

    def test_yaml_uses_intercept_once(self):
        from src.engineering.config import DatasetSpec
        from src.engineering.dataset import _cone_yaml
        spec = DatasetSpec(cone=ConeMirrorSpec(rho_center_px=3.4))
        data = dict(line.split(": ", 1) for line in _cone_yaml(spec))
        self.assertEqual(data["mapping"], "rho_px = rho_per_mm * R_mm + rho_offset_px")
        self.assertAlmostEqual(float(data["rho_per_mm"]) * 50 + float(data["rho_offset_px"]),
                               rho_from_radius(50, spec.camera, spec.cone))

    def test_sensor_rates(self):
        for rate in (50, 200):
            rows = [{"stamp_ns": i * (10**9 // rate)} for i in range(rate + 1)]
            result = _downsample_series(rows, 25)
            np.testing.assert_allclose(result["t_s"], np.arange(26) / 25)

    def test_no_defect_jpeg(self):
        cam, cone = CameraSpec(), ConeMirrorSpec()
        for radius in (40, 50, 60):
            pipe = PipeSpec(radius_mm=radius, defects=[])
            frame = render_frame(pipe, cam, cone, 780, np.random.default_rng(radius), 0, 0)
            stream = io.BytesIO()
            Image.fromarray(frame.image).save(stream, format="JPEG", quality=92)
            theta, _, r, _, _ = extract_ring(stream, cam, cone)
            residual = r - _fourier_baseline(theta, r)[0]
            self.assertEqual(detect_defects(theta, residual, 780), [])

    def test_blank_frame_rejected(self):
        stream = io.BytesIO()
        Image.new("RGB", (1280, 720)).save(stream, format="PNG")
        with self.assertRaisesRegex(RuntimeError, "too few valid"):
            extract_ring(stream, CameraSpec(), ConeMirrorSpec())

    def test_empty_benchmark_does_not_claim_zero_error(self):
        with TemporaryDirectory() as out, redirect_stdout(io.StringIO()), patch(
            "src.engineering.benchmark.detect_defects", return_value=[]
        ):
            summary = run_benchmark(1, out)
        self.assertEqual(summary["detected"], 0)
        for key in ("amplitude_mae_mm", "angle_mae_deg", "type_accuracy"):
            self.assertIsNone(summary[key])


if __name__ == "__main__":
    unittest.main()
