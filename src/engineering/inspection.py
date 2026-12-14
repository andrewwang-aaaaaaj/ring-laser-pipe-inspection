# -*- coding: utf-8 -*-
"""环形激光图像 -> 管壁半径 -> 缺陷图 -> 工程输出。

这个模块是“像素到毫米”的核心，不依赖深度学习，也不依赖 ROS。
输入是数据集目录，输出是点云、缺陷 JSON、指标和回放 UI 数据。

处理链
------
1. ``extract_ring``：在每帧图像里找 720 个角度的激光环半径 ρ(θ)，单位 px。
2. ``radius_from_rho``：用锥镜-单目标定把 ρ 换成人可读的物理半径 R(θ)，单位 mm。
3. ``_fourier_baseline``：用 2 阶 Fourier 拟合椭圆度/偏心，得到理想基准 r_fit(θ)。
4. ``delta = R - r_fit``：正值为凸起，负值为凹陷。
5. ``detect_defects``：用稳健阈值找连续角段，输出角度、轴向、幅值、类型、置信度。
6. ``run_inspection``：逐帧执行以上步骤，拼成全局点云和 121×720 的缺陷图，
   并写出 ``global.ply``、``reconstruction.npz``、``metrics.json``、``ui_data.json``。

坐标与单位约定
--------------
- 图像坐标：x 向右、y 向下，原点在左上角；相机内参使用 ``cx, cy``。
- 角度 θ：在图像上从 +x 轴顺时针，0..2π；输出 JSON 时转成 0..360°。
- 轴向 z：沿管道轴，单位 mm；逐帧检测使用 ``z_est_mm``，NPZ 里另存 ``z_true_mm``。
- 半径 R、Δr：单位 mm；像素半径 ρ 单位 px。
- 当前数据是合成 pinhole 图像，畸变为 0；真实相机必须先做畸变校正。

重要限制
--------
- 固定 ρ 搜索范围 130..330 px，换镜头/锥镜/管径后要按 ``cone.scale`` 重算。
- 阈值里含绝对亮度，真实曝光变化大时要做亮度归一化。
- 5 点圆周中值会削弱特别窄的缺陷；720 个角度点约 0.5°/点。
- 2 阶 Fourier 适合椭圆度/偏心主导的管段，三瓣变形会被当成缺陷或吸收进基准。
- ``reconstruction.npz`` 的 ``z_mm`` 是真值，逐帧检测/UI 的 z 是估计值，报告时需统一口径。
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image

from .camera_sim import radius_from_rho
from .config import CameraSpec, ConeMirrorSpec, DatasetSpec
from .pipe_scene import radius_at


# ---------------------------------------------------------------------------
# Ring extraction
# ---------------------------------------------------------------------------
def _bilinear(img, x, y):
    """双线性插值。

    由于极坐标采样点通常落在四个像素之间，
    最近邻会带来 1 px 级的量化误差，直接进入半径反演。
    这里把所有坐标裁剪到图像内，避免越界索引。
    """
    h, w = img.shape
    x = np.clip(x, 0, w - 2)
    y = np.clip(y, 0, h - 2)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    dx = x - x0
    dy = y - y0
    v = (img[y0, x0] * (1 - dx) * (1 - dy)
         + img[y0, x0 + 1] * dx * (1 - dy)
         + img[y0 + 1, x0] * (1 - dx) * dy
         + img[y0 + 1, x0 + 1] * dx * dy)
    return v


def _circular_median(values, k=5):
    """圆周中值滤波，专门处理 0°/360° 接缝。

    普通中值滤波会在首尾各丢 half 个点；这里把尾部拼到头部、
    头部拼到尾部，再做滑动窗口中值，保证每个角度都有完整邻域。
    k 强制为奇数，默认 5 点（720 个角度下约 2.5°）。
    """
    k = max(3, int(k) | 1)
    half = k // 2
    padded = np.concatenate([values[-half:], values, values[:half]])
    win = np.lib.stride_tricks.sliding_window_view(padded, k)
    return np.median(win, axis=-1)


def extract_ring(image_path: Path | BinaryIO, cam: CameraSpec, cone: ConeMirrorSpec,
                 n_theta: int = 720, rho_min: float = 130.0, rho_max: float = 330.0):
    """从单帧图像提取 720 个角度的环线半径。

    参数
    ----
    image_path : Path
        1280×720 JPEG/PNG。
    cam : CameraSpec
        相机内参、分辨率。
    cone : ConeMirrorSpec
        锥镜半角、锥镜半径、相机到锥镜距离；用于像素半径到物理半径的换算。
    n_theta : int
        角度采样数，默认 720（0.5°/点）。
    rho_min/rho_max : float
        极坐标搜索范围，单位 px。当前相机/锥镜下环线约 225 px；
        换管径或镜头后必须按 ``cone.scale`` 重新估算。

    返回
    ----
    theta : (720,) ndarray
        0..2π。
    rho : (720,) ndarray
        亚像素环线半径，px。
    radius : (720,) ndarray
        物理半径，mm。
    valid : (720,) bool
        哪些角度是强峰，哪些是插值补出来的。
    peak : (720,) ndarray
        峰值强度，可用于诊断曝光/反光。

    算法
    ----
    1. 用 ``0.68R + 0.22G + 0.10B`` 做红色激光响应，不用单通道 R，
       是为了压住棕色铸铁背景。
    2. 在 720×401 的极坐标网格上双线性采样，ρ 步长 0.5 px。
    3. 沿 ρ 做 3 点平滑后取 argmax，再用抛物线做亚像素修正。
    4. 用 20% 分位峰值自适应剔除弱峰/断线，少于 30 个有效角度直接报错。
    5. 无效角度在圆周上线性插值，再做 5 点圆周中值。
    6. 通过 ``radius_from_rho`` 换成毫米。

    注意
    ----
    当前没有调用 ``cv2.undistort``；合成图畸变为 0 没问题，
    真实相机必须先去畸变，否则边缘角度会有系统误差。
    """
    with Image.open(image_path) as image:
        rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    # 红色激光的“红偏置”响应：纯 R 通道会把棕色管壁也当成激光
    score = 0.68 * rgb[..., 0] + 0.22 * rgb[..., 1] + 0.10 * rgb[..., 2]
    theta = np.linspace(0.0, 2.0 * np.pi, n_theta, endpoint=False)
    # 0.5 px 的径向栅格：细于 0.5 px 的环线位移不会没，但计算量是 401 列
    rho_grid = np.arange(rho_min, rho_max + 0.5, 0.5)
    cos_t, sin_t = np.cos(theta), np.sin(theta)
    # (n_theta, n_rho)
    xs = cam.cx + cos_t[:, None] * rho_grid[None, :]
    ys = cam.cy + sin_t[:, None] * rho_grid[None, :]
    prof = _bilinear(score, xs, ys)
    # 仅沿径向平滑，边界使用零填充。一次处理全部角度。
    pad = np.pad(prof, ((0, 0), (1, 1)))
    prof = (pad[:, :-2] + pad[:, 1:-1] + pad[:, 2:]) / 3.0
    k = np.argmax(prof, axis=1)
    rho = rho_grid[k].copy()
    peak = prof[np.arange(n_theta), k]
    rows = np.flatnonzero((k > 0) & (k < len(rho_grid) - 1))
    left, right = prof[rows, k[rows] - 1], prof[rows, k[rows] + 1]
    den = left - 2 * peak[rows] + right
    offset = np.divide(left - right, den, out=np.zeros_like(den), where=np.abs(den) > 1e-6)
    rho[rows] += 0.5 * (rho_grid[1] - rho_grid[0]) * offset

    # 剔除弱峰/断线：绝对下限 12 灰度，兼取 20% 分位峰的 55%。
    # 这样既有“最低信噪比”，又随整帧亮度自适应。
    thresh = max(12.0, float(np.percentile(peak, 20)) * 0.55)
    valid = peak >= thresh
    if valid.sum() < 30:
        raise RuntimeError("ring extraction failed: too few valid angular samples")
    kk = np.arange(n_theta)
    good_k = kk[valid]
    ext_k = np.concatenate([good_k - n_theta, good_k, good_k + n_theta])
    ext_v = np.concatenate([rho[valid], rho[valid], rho[valid]])
    rho = np.interp(kk, ext_k, ext_v)
    rho = _circular_median(rho, 5)
    radius = radius_from_rho(rho, cam, cone)
    return theta, rho, radius, valid, peak


# ---------------------------------------------------------------------------
# Baseline and defect logic
# ---------------------------------------------------------------------------
def _fourier_baseline(theta, r, order=2, sigma=3.5, iters=6):
    """稳健拟合偏心和椭圆度。用有效内点的 MAD 估算尺度，减少缺陷对基准的牵引。"""
    finite = np.isfinite(r) & np.isfinite(theta)
    cols = [np.ones_like(theta)]
    for k in range(1, order + 1):
        cols.extend((np.cos(k * theta), np.sin(k * theta)))
    design = np.column_stack(cols)
    mask = finite.copy()
    if mask.sum() < design.shape[1]:
        raise ValueError("insufficient samples for Fourier baseline")
    for iteration in range(max(1, iters)):
        coef = np.linalg.lstsq(design[mask], r[mask], rcond=None)[0]
        fit = design @ coef
        residual = r - fit
        center = np.median(residual[mask])
        scale = 1.4826 * np.median(np.abs(residual[mask] - center))
        candidate = finite & (np.abs(residual - center) <= max(1e-6, sigma * scale))
        if (iteration + 1 >= iters or np.array_equal(mask, candidate)
                or candidate.sum() < max(2 * order + 1, finite.sum() / 2)):
            break
        mask = candidate
    return fit, coef, mask


def _angular_runs(d, threshold):
    """在圆周上分开正负连续段，包括穿过数组首尾的特征。"""
    for sign in (1, -1):
        active = d * sign > threshold
        if not active.any():
            continue
        if active.all():
            yield np.arange(len(d))
            continue
        # 从一个非活动点展开，首尾之间不再有未合并的段。
        pivot = int(np.argmin(active))
        edges = np.diff(np.roll(active, -pivot).astype(np.int8), append=0)
        starts, stops = np.flatnonzero(edges == 1) + 1, np.flatnonzero(edges == -1) + 1
        for start, stop in zip(starts, stops):
            yield (np.arange(start, stop) + pivot) % len(d)


def _plateau_ratio(d, peak_idx):
    """以半高宽为参照测量平顶宽度，减少绝对阈值对低幅凸起的偏置。"""
    peak = d[peak_idx]
    def width(fraction):
        size = 1
        for direction in (-1, 1):
            for step in range(1, len(d) // 2 + 1):
                if d[(peak_idx + direction * step) % len(d)] < fraction * peak:
                    break
                size += 1
        return min(size, len(d))
    return width(0.8) / width(0.5)


def detect_defects(theta, delta, z_mm, threshold_mm=0.34):
    """从一帧的 Δr(θ) 中找缺陷。

    参数
    ----
    theta : (N,) 0..2π
    delta : (N,) 半径偏差，mm；正凸负凹
    z_mm : 当前帧轴向位置，mm
    threshold_mm : 绝对下限，默认 0.34 mm

    返回
    ----
    list[dict]，每个 dict 是一条缺陷：
        kind, theta_deg, z_mm, amplitude_mm, width_deg, crest, snr, confidence

    核心步骤
    --------
    1. 5 点圆周中值，压掉单角度反光/断线尖峰。
    2. median/MAD 稳健噪声：``noise = 1.4826 * MAD``。
    3. 阈值 ``max(0.34, 4*noise)``：噪声大时自动抬高，避免误报。
    4. 二值 mask 按圆周连续段切分，并合并跨 0°/360° 的段。
    5. 峰值给出幅值，按 |Δr|^1.4 加权求环向中心。
    6. 负段判凹陷。正段的 80% 峰宽与半高宽之比达 0.75 时判台阶，否则判凸起。
    7. 置信度是启发式 ``0.55 + 0.06*snr``，上限 0.99，不是校准概率。
    """
    d = _circular_median(delta, 5)
    # median/MAD 比 mean/std 抗缺陷污染；1.4826 让 MAD 与高斯 σ 同量纲。
    med = np.median(d)
    mad = np.median(np.abs(d - med)) + 1e-6
    noise = 1.4826 * mad
    # 绝对阈值以下的弱特征不参与检测。
    thr = max(threshold_mm, 4.0 * noise)
    out = []
    for ids in _angular_runs(d, thr):
        vals = d[ids]
        peak_i = int(np.argmax(np.abs(vals)))
        amp = float(vals[peak_i])
        if abs(amp) < threshold_mm:
            continue
        abs_vals = np.abs(vals)
        # crest 衡量“能量集中度”：高斯 bump 高，平台 step 低。
        crest = float(abs(amp) / (np.mean(abs_vals) + 1e-6))
        # 用 |Δr|^1.4 加权求角度中心，让峰值附近主导，边缘肩部权重低。
        w = np.abs(vals) ** 1.4
        ang = theta[ids]
        # Work near the run centre to avoid 0/2pi wrap.
        ref = theta[ids[len(ids) // 2]]
        ang = ref + np.arctan2(np.sin(ang - ref), np.cos(ang - ref))
        center = float(np.sum(ang * w) / np.sum(w))
        width = float(np.rad2deg(ang[-1] - ang[0]))
        snr = abs(amp) / max(noise, 1e-6)
        kind = "bump" if amp > 0 else "dent"
        if amp > 0 and _plateau_ratio(d, ids[peak_i]) >= 0.75:
            kind = "step"
        out.append({
            "kind": kind,
            "theta_deg": round(math.degrees(center) % 360.0, 2) % 360.0,
            "z_mm": round(float(z_mm), 2),
            "amplitude_mm": round(amp, 3),
            "width_deg": round(width, 2),
            "crest": round(crest, 3),
            "snr": round(float(snr), 2),
            "confidence": round(float(min(0.99, 0.55 + 0.06 * snr)), 3),
        })
    return out


def _color(delta, vmax):
    """Δr -> RGB：负值蓝、0 灰、正值红。

    用连续插值而不是硬分档，点云看起来不会像“三种颜色拼出来的”。
    """
    t = np.clip(np.asarray(delta) / max(vmax, 1e-6), -1, 1)
    c = np.ones((len(t), 3), dtype=float)
    neg = t < 0
    c[neg, 0] = 0.10 + 0.90 * (1 + t[neg])
    c[neg, 1] = 0.35 + 0.65 * (1 + t[neg])
    c[neg, 2] = 0.95 + 0.05 * (1 + t[neg])
    pos = t > 0
    c[pos, 0] = 0.95 + 0.05 * (1 - t[pos])
    c[pos, 1] = 0.35 + 0.65 * (1 - t[pos])
    c[pos, 2] = 0.10 + 0.90 * (1 - t[pos])
    return np.clip(c * 255, 0, 255).astype(np.uint8)


def _write_ply(path: Path, points, colors):
    """写 ASCII PLY，字段与 CloudCompare/Open3D/MeshLab 兼容。

    这里故意用 ASCII，方便老师用文本编辑器直接检查前几行；
    87k 点约 2.5 MB，代价可接受。真实大点云应换 binary_little_endian。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write("ply\nformat ascii 1.0\n")
        f.write(f"element vertex {len(points)}\n")
        f.write("property float x\nproperty float y\nproperty float z\n")
        f.write("property uchar red\nproperty uchar green\nproperty uchar blue\n")
        f.write("end_header\n")
        for p, c in zip(points, colors):
            f.write(f"{p[0]:.4f} {p[1]:.4f} {p[2]:.4f} {c[0]} {c[1]} {c[2]}\n")


def _read_csv(path: Path):
    """读 CSV；``utf-8-sig`` 兼容 Excel 导出的 BOM。"""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def _nearest_idx(stamps, t_ns):
    """在有序时间戳里找离 ``t_ns`` 最近的样本。

    相机 5 Hz、IMU 200 Hz、odom 50 Hz，三者不同步；
    这里按时间戳做最近邻，而不是按数组下标硬对齐。
    """
    arr = np.asarray(stamps, dtype=np.int64)
    i = int(np.searchsorted(arr, int(t_ns)))
    if i <= 0:
        return 0
    if i >= len(arr):
        return len(arr) - 1
    return i if abs(arr[i] - t_ns) < abs(arr[i - 1] - t_ns) else i - 1


def _angle_diff(a, b):
    """两个角度的最小圆周差，单位度；输入弧度。"""
    return abs(float(np.rad2deg(np.arctan2(np.sin(a - b), np.cos(a - b)))))


def _resample_circular(src_theta, values, dst_theta):
    """把真值角度网格重采样到检测角度网格。

    真值来自 ``wall_maps.npz``，角度数可能与 720 不同；
    先按 2π 周期拼接再线性插值，避免 0/360 处断崖。
    """
    src_theta = np.asarray(src_theta, dtype=float)
    values = np.asarray(values, dtype=float)
    order = np.argsort(src_theta)
    th = src_theta[order]
    vv = values[order]
    ext_th = np.concatenate([th - 2 * np.pi, th, th + 2 * np.pi])
    ext_v = np.concatenate([vv, vv, vv])
    return np.interp(dst_theta, ext_th, ext_v)


def run_inspection(dataset_dir: str | Path, out_dir: str | Path | None = None):
    """对工程数据集逐帧反演，输出点云/缺陷/指标/UI 数据。

    参数
    ----
    dataset_dir : 数据集根目录，需包含 ``dataset.json``、
        ``camera/images``、``imu/imu.csv``、``odom/wheel_odom.csv``、
        ``ground_truth/wall_maps.npz``。
    out_dir : 输出目录；默认 ``dataset_dir.parent / "inspection"``。

    输出
    ----
    pointcloud/frame_%06d.ply : 每帧 720 点
    pointcloud/global.ply     : 121×720 = 87,120 点
    reconstruction.npz        : theta/z_mm/r_map/rho_map/delta_map/points/delta_points
    detections/frame_*.json   : 逐帧检测
    detections/defects.json   : 跨帧聚类后的唯一缺陷
    metrics.json              : MAE/RMSE/检测数
    ui_data.json              : 回放 UI 数据（每帧降到 360 点）

    注意
    ----
    - ``reconstruction.npz`` 的 ``z_mm`` 用真值 ``z_true_mm``；
      逐帧检测和 UI 的 z 用 ``z_est_mm``。做定量报告时要明确用哪一套。
    - 指标是拿合成真值算的，不是真实样机精度。
    """
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir or dataset_dir.parent / "inspection")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pointcloud").mkdir(exist_ok=True)
    (out_dir / "detections").mkdir(exist_ok=True)

    # dataset.json 是“这次数据集的快照”，不要在这里改参数；
    # 要改管径/缺陷/相机，应回到 config.py 重新生成数据。
    summary = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    spec = DatasetSpec(
        name=summary["name"],
        camera=CameraSpec(**{k: v for k, v in summary["camera"].items() if k != "K"}),
        cone=ConeMirrorSpec(**{k: v for k, v in summary["cone"].items()
                               if k in {"half_angle_deg", "cone_radius_mm", "camera_to_cone_mm",
                                        "laser_plane_z_mm", "rho_center_px", "reflectivity"}}),
    )
    cam, cone = spec.camera, spec.cone
    # 真值壁面：r_true 是含缺陷半径，r_base 是无缺陷基准；
    # 两者相减才是与 delta_map 同口径的“缺陷真值”。
    wall = np.load(dataset_dir / "ground_truth" / "wall_maps.npz")
    gt_theta = wall["theta"]
    gt_r_true = wall["r_true"]
    gt_r_base = wall["r_base"]
    frames = summary["frames"]
    n = len(frames)
    theta = np.linspace(0.0, 2.0 * np.pi, 720, endpoint=False)

    imu_rows = _read_csv(dataset_dir / "imu" / "imu.csv")
    odom_rows = _read_csv(dataset_dir / "odom" / "wheel_odom.csv")
    imu_stamp = [int(r["stamp_ns"]) for r in imu_rows]
    odom_stamp = [int(r["stamp_ns"]) for r in odom_rows]

    r_map = np.zeros((n, len(theta)), dtype=np.float32)
    delta_map = np.zeros_like(r_map)
    rho_map = np.zeros_like(r_map)
    frame_out = []
    all_points = []
    all_delta = []
    all_detections = []

    for i, fr in enumerate(frames):
        img_path = dataset_dir / fr["image"]
        # 1) 图像 -> 环线半径（px）
        th, rho, radius, valid, peak = extract_ring(img_path, cam, cone)
        # 2) 理想截面基准（椭圆度/偏心），残差才是缺陷
        r_fit, coef, _ = _fourier_baseline(th, radius, order=2)
        delta = radius - r_fit
        # 3) 轴向位置用“估计值”，因为真实系统只有编码器/IMU，不知道真值。
        z_est = float(fr["z_est_mm"])
        dets = detect_defects(th, delta, z_est)
        # 4) 每帧 720 点：按角度顺序固定，便于后续 reshape。
        pts = np.column_stack([radius * np.cos(th), radius * np.sin(th), np.full_like(th, z_est)])
        cols = _color(delta, 1.5)
        _write_ply(out_dir / "pointcloud" / f"frame_{i:06d}.ply", pts, cols)
        frame_out.append({
            "i": i,
            "stamp_ns": int(fr["stamp_ns"]),
            "t_s": float(fr["t_s"]),
            "image": fr["image"],
            "z_true_mm": float(fr["z_true_mm"]),
            "z_est_mm": z_est,
            "detections": dets,
        })
        r_map[i] = radius
        rho_map[i] = rho
        delta_map[i] = delta
        all_points.append(pts)
        all_delta.append(delta)
        for d in dets:
            d["frame_id"] = i
            all_detections.append(d)

    points = np.vstack(all_points)
    deltas = np.concatenate(all_delta)
    # 全局点云：121 帧 × 720 点 = 87,120 点；顺序是帧优先、角度次之。
    _write_ply(out_dir / "pointcloud" / "global.ply", points, _color(deltas, 1.5))
    # 同时保存数组版本，Open3D 网格/原生回放/二次分析都从这里读，避免反复解析 PLY。
    np.savez_compressed(
        out_dir / "reconstruction.npz",
        theta=theta, z_mm=np.array([f["z_true_mm"] for f in frames], dtype=np.float32),
        r_map=r_map, rho_map=rho_map, delta_map=delta_map, points=points, delta_points=deltas,
    )

    # 指标：把反演 delta_map 与仿真真值逐点比较。
    # 这不是“与 CAD 比”，而是“与生成图像时用的解析 r(θ,z) 比”，
    # 所以只能证明几何链路闭合，不能证明真实样机精度。
    true_map = np.zeros_like(delta_map)
    for i in range(n):
        true_map[i] = _resample_circular(gt_theta, gt_r_true[i] - gt_r_base[i], theta)
    err = delta_map - true_map
    metrics = {
        "frame_count": n,
        "point_count": int(len(points)),
        "delta_mae_mm": round(float(np.mean(np.abs(err))), 6),
        "delta_rmse_mm": round(float(np.sqrt(np.mean(err ** 2))), 6),
        "detected_count": len(all_detections),
        "gt_defects": summary["defects"],
        "sensor_counts": summary.get("sensor_counts", {}),
    }

    # 跨帧聚类：同一物理缺陷在相邻帧会出现多次，甚至被标成不同 kind
    # （bump 的肩部可能被误判成 step）。这里按空间邻近合并，
    # 再用幅值最强的成员定最终类型，比“逐帧计数”更接近真实缺陷数。
    clusters = []
    for d in sorted(all_detections, key=lambda x: (x["z_mm"], x["theta_deg"])):
        placed = False
        for c in clusters:
            dz = abs(d["z_mm"] - c["z_mm"])
            dth = _angle_diff(math.radians(d["theta_deg"]), math.radians(c["theta_deg"]))
            # Merge the shoulder frames of one physical defect.  Do not require
            # the same kind: a bump's low-amplitude shoulders are sometimes
            # labelled "step"; the strongest member defines the final class.
            if dz <= 80.0 and dth <= 12.0:
                c["members"].append(d)
                if abs(d["amplitude_mm"]) > abs(c["amplitude_mm"]):
                    c["kind"] = d["kind"]
                    c["theta_deg"] = d["theta_deg"]
                    c["z_mm"] = d["z_mm"]
                    c["amplitude_mm"] = d["amplitude_mm"]
                    c["confidence"] = d["confidence"]
                placed = True
                break
        if not placed:
            clusters.append({
                "kind": d["kind"], "theta_deg": d["theta_deg"], "z_mm": d["z_mm"],
                "amplitude_mm": d["amplitude_mm"], "confidence": d["confidence"],
                "members": [d],
            })
    for j, c in enumerate(clusters):
        c["id"] = f"DET-{j+1:02d}"
        c["frame_count"] = len(c["members"])
        c.pop("members", None)
    metrics["unique_detected_count"] = len(clusters)
    with open(out_dir / "detections" / "defects.json", "w", encoding="utf-8") as f:
        json.dump({"defects": clusters}, f, ensure_ascii=False, indent=2)
    with open(out_dir / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    # 兼容旧版 JSON 摘要。桌面数据包直接读取 reconstruction.npz 中的全分辨率剖面。
    step = 2
    th_ds = theta[::step]
    imu_series = _downsample_series(imu_rows, 25)
    odom_series = _downsample_series(odom_rows, 25)
    ui_frames = []
    for f in frame_out:
        i = f["i"]
        r = r_map[i][::step]
        d = delta_map[i][::step]
        pts = np.column_stack([r * np.cos(th_ds), r * np.sin(th_ds), np.full_like(th_ds, f["z_est_mm"])])
        imu_i = _nearest_idx(imu_stamp, f["stamp_ns"])
        odom_i = _nearest_idx(odom_stamp, f["stamp_ns"])
        ui_frames.append({
            "i": i, "t_s": f["t_s"], "stamp_ns": f["stamp_ns"], "image": f["image"],
            "z_true_mm": f["z_true_mm"], "z_est_mm": f["z_est_mm"],
            "peak_mm": round(float(np.max(np.abs(delta_map[i]))), 5),
            "radius_mm": np.round(r.astype(float), 5).tolist(),
            "theta_deg": np.round(np.rad2deg(th_ds), 2).tolist(),
            "delta_mm": np.round(d.astype(float), 5).tolist(),
            "rho_px": np.round(rho_map[i][::step].astype(float), 4).tolist(),
            "points": np.round(pts, 2).tolist(),
            "detections": f["detections"],
            "imu": {k: (float(imu_rows[imu_i][k]) if k != "stamp_ns" else int(imu_rows[imu_i][k]))
                    for k in ["stamp_ns", "ax", "ay", "az", "gx", "gy", "gz", "qx", "qy", "qz", "qw"]},
            "odom": {k: (float(odom_rows[odom_i][k]) if k != "stamp_ns" else int(odom_rows[odom_i][k]))
                     for k in ["stamp_ns", "left_ticks", "right_ticks", "left_vel_mps",
                               "right_vel_mps", "vx_mps", "wz_radps", "distance_m", "x_m", "y_m", "yaw_rad"]},
        })
    ui = {
        "meta": {
            "name": summary["name"],
            "pipe": summary["pipe"],
            "camera": summary["camera"],
            "cone": summary["cone"],
            "gt_defects": summary["defects"],
            "frame_count": n,
        },
        "frames": ui_frames,
        "imu_series": imu_series,
        "odom_series": odom_series,
        "detected_defects": clusters,
        "metrics": metrics,
    }
    with open(out_dir / "ui_data.json", "w", encoding="utf-8") as f:
        json.dump(ui, f, ensure_ascii=False, separators=(",", ":"))
    return {"summary": summary, "metrics": metrics, "defects": clusters,
            "ui_data": out_dir / "ui_data.json", "out_dir": out_dir}


def _downsample_series(rows, hz):
    """把 200 Hz 的 IMU/50 Hz 的 odom 降到 UI 用的统一频率。

    不是重采样，只是等间隔抽点；对画曲线足够，
    但如果要做频谱/积分，应该用原始 CSV。
    """
    if not rows:
        return {}
    t0 = int(rows[0]["stamp_ns"])
    if len(rows) < 2:
        step = 1
    else:
        dt_ns = np.median(np.diff([int(row["stamp_ns"]) for row in rows]))
        step = max(1, round(1e9 / (hz * dt_ns)))
    picked = rows[::step]
    keys = list(rows[0].keys())
    out = {}
    for k in keys:
        if k == "stamp_ns":
            out[k] = [int(r[k]) for r in picked]
        else:
            out[k] = [round(float(r[k]), 6) for r in picked]
    out["t_s"] = [round((int(r["stamp_ns"]) - t0) / 1e9, 4) for r in picked]
    return out


def surface_points(theta, z, pipe):
    r = radius_at(theta, z, pipe)
    return np.column_stack([
        r * np.cos(theta),
        r * np.sin(theta),
        np.full_like(theta, float(z)),
    ]), r