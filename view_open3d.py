"""Open3D viewer for the engineering ring-laser reconstruction.

Examples:
    python view_open3d.py                 # interactive window
    python view_open3d.py --headless      # save outputs_engineering/open3d_view.png
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Open3D 0.20.0's native resource lookup does not handle non-ASCII paths.
# D:\o3d_link is an ASCII junction to the installed open3d package.
_ASCII_LINK = Path(r"D:\o3d_link")
if _ASCII_LINK.exists():
    sys.path.insert(0, str(_ASCII_LINK))

import numpy as np
import open3d as o3d

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "outputs_engineering" / "inspection"
DATASET = ROOT / "outputs_engineering" / "dataset" / "dataset.json"


def _circle(z: float, radius: float, n: int = 180):
    th = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    pts = np.column_stack([radius * np.cos(th), radius * np.sin(th), np.full(n, z)])
    lines = np.column_stack([np.arange(n), (np.arange(n) + 1) % n]).astype(np.int32)
    ls = o3d.geometry.LineSet()
    ls.points = o3d.utility.Vector3dVector(pts)
    ls.lines = o3d.utility.Vector2iVector(lines)
    ls.colors = o3d.utility.Vector3dVector(np.tile([0.25, 0.75, 0.85], (n, 1)))
    return ls


def _axis(length: float):
    ls = o3d.geometry.LineSet()
    ls.points = o3d.utility.Vector3dVector([[0, 0, 0], [0, 0, length]])
    ls.lines = o3d.utility.Vector2iVector([[0, 1]])
    ls.colors = o3d.utility.Vector3dVector([[0.95, 0.75, 0.2]])
    return ls


def _delta_colors(delta, limit=1.5):
    t = np.clip(np.asarray(delta, dtype=float) / limit, -1.0, 1.0)
    base = np.array([0.92, 0.94, 0.96])
    red = np.array([0.95, 0.20, 0.15])
    blue = np.array([0.15, 0.45, 0.95])
    out = np.empty((t.size, 3))
    pos = t >= 0
    out[pos] = base * (1 - t[pos, None]) + red * t[pos, None]
    out[~pos] = base * (1 + t[~pos, None]) + blue * (-t[~pos, None])
    return out


def _tube_mesh():
    data = np.load(RUN / "reconstruction.npz")
    nt = len(data["theta"])
    nz = len(data["z_mm"])
    pts = data["points"].reshape(nz, nt, 3)
    delta = data["delta_map"].reshape(nz, nt) if "delta_map" in data else data["delta_points"].reshape(nz, nt)
    vertices = pts.reshape(-1, 3)
    colors = _delta_colors(delta.reshape(-1), limit=0.8)
    triangles = []
    for i in range(nz - 1):
        for j in range(nt):
            j2 = (j + 1) % nt
            a = i * nt + j
            b = i * nt + j2
            c = (i + 1) * nt + j
            d = (i + 1) * nt + j2
            triangles.append([a, c, d])
            triangles.append([a, d, b])
    mesh = o3d.geometry.TriangleMesh()
    mesh.vertices = o3d.utility.Vector3dVector(vertices)
    mesh.triangles = o3d.utility.Vector3iVector(np.asarray(triangles, dtype=np.int32))
    mesh.vertex_colors = o3d.utility.Vector3dVector(colors)
    mesh.compute_vertex_normals()
    return mesh


def _marker(xyz, color, radius=4.0):
    sphere = o3d.geometry.TriangleMesh.create_sphere(radius=radius, resolution=16)
    sphere.translate(xyz)
    sphere.paint_uniform_color(color)
    sphere.compute_vertex_normals()
    return sphere


def build_scene():
    ply_path = RUN / "pointcloud" / "global.ply"
    pcd = o3d.io.read_point_cloud(str(ply_path))
    if len(pcd.points) == 0:
        raise FileNotFoundError(f"empty point cloud: {ply_path}")

    meta = json.loads(DATASET.read_text(encoding="utf-8"))
    pipe = meta["pipe"]
    radius = float(pipe["radius_mm"])
    length = float(pipe["length_mm"])

    mesh = _tube_mesh()
    geoms = [mesh, _axis(length), _circle(0.0, radius), _circle(length, radius)]
    geoms.append(o3d.geometry.TriangleMesh.create_coordinate_frame(size=25.0))

    print(f"points : {len(pcd.points)}")
    print(f"colors : {pcd.has_colors()}")
    print(f"radius : {radius:.1f} mm, length: {length:.1f} mm")
    print("defect markers:")
    for d in meta["defects"]:
        th = np.deg2rad(float(d["theta_deg"]))
        r = radius + float(d["amplitude_mm"]) + 3.0
        xyz = [r * np.cos(th), r * np.sin(th), float(d["z_mm"])]
        kind = d["kind"]
        color = [0.95, 0.25, 0.20] if d["amplitude_mm"] > 0 else [0.20, 0.55, 0.95]
        geoms.append(_marker(xyz, color))
        print(f"  {kind:4s} theta={d['theta_deg']:6.1f} deg  z={d['z_mm']:6.1f} mm  "
              f"amp={d['amplitude_mm']:+.2f} mm  xyz=({xyz[0]:.1f}, {xyz[1]:.1f}, {xyz[2]:.1f})")
    return pcd, mesh, geoms


def render_headless(pcd, geoms, out_path: Path):
    width, height = 1600, 1000
    renderer = o3d.visualization.rendering.OffscreenRenderer(width, height)
    renderer.scene.set_background([0.035, 0.055, 0.09, 1.0])

    mat_points = o3d.visualization.rendering.MaterialRecord()
    mat_points.shader = "defaultUnlit"
    mat_points.point_size = 2.0

    mat_line = o3d.visualization.rendering.MaterialRecord()
    mat_line.shader = "defaultUnlit"

    renderer.scene.scene.set_sun_light([0.5, 0.6, -0.8], [1.0, 0.95, 0.9], 100000)
    renderer.scene.add_geometry("cloud", pcd, mat_points)
    # geoms[0] is a mesh; skip it, but keep the axis, end circles and frame.
    for i, geom in enumerate(geoms[1:5], start=1):
        renderer.scene.add_geometry(f"g{i}", geom, mat_line)

    bbox = pcd.get_axis_aligned_bounding_box()
    center = bbox.get_center()
    renderer.scene.camera.look_at(
        center, center + np.array([2500.0, -4000.0, 1800.0]), [0.0, 0.0, 1.0]
    )
    renderer.scene.camera.set_projection(
        45.0, width / height, 1.0, 20000.0,
        o3d.visualization.rendering.Camera.FovType.Vertical,
    )
    image = renderer.render_to_image()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    o3d.io.write_image(str(out_path), image)
    print(f"saved  : {out_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--headless", action="store_true", help="render to PNG instead of opening a window")
    parser.add_argument("--out", default=str(ROOT / "outputs_engineering" / "open3d_view.png"))
    args = parser.parse_args()

    pcd, mesh, geoms = build_scene()
    if args.headless:
        render_headless(pcd, geoms, Path(args.out))
    else:
        o3d.visualization.draw_geometries(
            geoms,
            window_name="Ring laser reconstruction - Open3D",
            width=1600,
            height=1000,
            point_show_normal=False,
        )


if __name__ == "__main__":
    main()
