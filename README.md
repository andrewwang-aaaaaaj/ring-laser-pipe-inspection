# 环形激光管道内壁检测 · 虚拟仿真

> **VSCode 部署**：双击 `环形激光虚拟仿真.code-workspace`，配置与源码地图见 [项目源码地图.md](项目源码地图.md)。工程版入口是 `run_engineering.py` + `src/engineering/replay_app.py`，`run_demo.py` 是早期 8 帧 demo。

> **界面主题（v1.4）**：仪器面板风格——石墨机身 `#2b2e33`、哑光面板 `#1a1c1f`、琥珀强调色 `#f2a33c`、内嵌高光 + 发丝金属底纹；配色 token 在 `assets/style.css` 的 `:root` 与 `src/engineering/replay_app.py` 的 `COL_*` / `DIVERGING`。五套候选风格稿见 `UI风格稿/`。

> **3D scaner 桌面版（v1.4）**：`build_3d_scaner.bat` 生成 `dist/3D scaner/`；双击 `3D scaner.exe` 启动（自带控制台 + Edge 独立应用窗口，无地址栏）。图标是黑底红圈，名称固定为 `3D scaner`。发布包见项目根目录 `3D scaner_v1.4_win64.zip`。启动失败会自动重试并回退到默认浏览器，日志在 `%LOCALAPPDATA%\3DScaner\3d_scaner.log`。

这是一个**不依赖 3D 软件、不依赖真实相机**的闭环 demo：程序合成管道内壁的环形激光图像，提取激光中心线，做射线-平面三角测量，重建柱面点云，最后生成静态仪表盘和可交互 HTML。

可先用这套流程验证“像素 → 毫米”的几何是否正确，再上真实相机、锥镜和标定。

## 1. 快速运行

在 `ring_laser_sim` 目录下，用 DSH 自带的 Python（已含 numpy/Pillow，不需要 pip 安装）：

```powershell
& 'C:\Users\wanga\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' run_demo.py
```

也可以直接用：

```powershell
python run_demo.py
```

运行后会重新生成：

| 文件 | 内容 |
|---|---|
| `outputs/dataset/frames/*.png` | 8 帧 1280×720 合成激光环图像 |
| `outputs/dataset/meta/*.json` | 相机内参、位姿、激光平面、缺陷真值参数 |
| `outputs/dataset/gt/*.npz` | 每帧的 `theta / r_true / r_base / points_w / uv` |
| `outputs/run1/reconstruction.npz` | 拼接后的柱面点云、`delta_map`、`true_map`、`r_map` |
| `outputs/run1/reconstruction.ply` | 可用 MeshLab / CloudCompare / Open3D 打开的点云 |
| `outputs/run1/metrics.json` | MAE、RMSE、缺陷峰值与角度误差 |
| `outputs/dashboard.png` | 1600×1000 静态四联仪表盘 |
| `outputs/dashboard.html` | 自包含交互页面（拖动/缩放/点击选截面） |

## 2. 当前结果（合成数据）

| 指标 | 结果 |
|---|---|
| Δr MAE | **0.073 mm** |
| Δr RMSE | **0.115 mm** |
| 半径拟合 RMSE | **0.103 mm** |
| 凸起（真值 +1.50 mm） | **+1.42 mm**，角度 43.0°（真值 42.0°） |
| 凹陷（真值 −1.20 mm） | **−0.82 mm**，角度 207.0°（真值 205.0°） |
| 点数 / 帧数 | 5,760 / 8 |

> 这些数字只说明**几何链路在合成数据上是通的**，不是真实样机精度。真实精度取决于相机标定、激光平面标定、锥镜装配、管壁反光/水膜和中心线算法。

## 3. 合成场景

默认 `PipeConfig`：

- 管径：R = 50 mm（DN100-like），长 300 mm
- 椭圆度：0.35 mm，相位 0.4 rad
- 缺陷 1：凸起，θ=42°，z=118 mm，+1.5 mm，σθ=6°，σz=9 mm
- 缺陷 2：凹陷，θ=205°，z=205 mm，−1.2 mm，σθ=8°，σz=12 mm
- 缺陷 3：台阶，θ=315°，z=78 mm，+0.8 mm，宽 24°

相机：1280×720，fx=fy=1000，cx=640，cy=360，光心 (10,−8,−250) mm，看向 (0,0,150) mm。激光平面为 z = 当前帧位置，环形光由 2048 个表面点投影后叠加高斯线宽生成。

## 4. 代码结构

```
ring_laser_sim/
├─ run_demo.py              # 一键：合成→重建→仪表盘
├─ visualize.py             # 静态 dashboard.png + 自包含 dashboard.html
├─ view_open3d.py           # Open3D 3D 视图（可选）
├─ run_open3d.bat           # Open3D 启动脚本（处理中文路径）
├─ requirements.txt
├─ src/
│  ├─ sim_config.py         # 管道、缺陷、相机参数
│  ├─ geometry.py           # 半径场、投影、射线-平面、柱坐标、Fourier 基准
│  ├─ simulate.py           # 合成图像 + meta + gt
│  └─ pipeline.py           # 环线提取→三角化→柱面拼接→缺陷图
└─ outputs/
```

### 处理链

1. **合成**：`surface_points()` 生成 `r(θ,z)`；`project_points()` 投影到像素；`_add_laser()` 画红色环线。
2. **提取**：`_laser_mask()` 用亮度+红色偏置分割；`detect_centerline()` 按角度分箱，取最亮点邻域加权质心。
3. **三角化**：`normalize_rays()` 得到像素射线；`intersect_rays_plane()` 与激光平面求交，得到相机坐标 3D 点。
4. **坐标变换**：`R_wc/t_wc` 转到机器人/管道坐标；`cartesian_to_cyl()` 得到 `(r, θ, z)`。
5. **基准**：`fourier_baseline(order=2)` 拟合理想椭圆/锥度，得到 `r_fit`；`Δr = r − r_fit`。
6. **拼接**：8 帧沿 z 拼成 `delta_map`；`write_ply()` 输出点云。
7. **可视化**：`visualize.py` 用 Pillow 画静态图，用纯 JS Canvas 画交互 3D/热图/截面。

## 5. 可视化怎么用

### 静态图 `dashboard.png`

- 左上：相机图 + 提取环线 + 局部放大
- 右上：`Δr(θ,z)` 缺陷图（蓝凹红凸）
- 左下：3D 点云（按 Δr 着色）
- 右下：z=118（凸起）与 z=205（凹陷）的截面 `r(θ)` 与 `r_fit`

### 交互页 `dashboard.html`

直接用浏览器打开，**不需要安装任何 3D 软件或前端依赖**：

- 左侧 3D 点云：鼠标拖动旋转，滚轮缩放
- 右侧热图：点击任意位置，下方截面切换到最近的 z 帧
- 指标卡：MAE / RMSE / 点数
- 所有数据已内嵌在 HTML 中，可离线打开、发给老师

### Open3D 3D 视图（可选）

Open3D 已装在项目内 `.venv-open3d`（Python 3.12 + Open3D 0.20.0）：

```powershell
# 交互窗口：鼠标旋转/缩放
.\run_open3d.bat

# 无窗口渲染一张 1600×1000 图
.\run_open3d.bat --headless
```

输出 `outputs/open3d_view.png`。脚本会把点云网格化成管壁曲面，按 Δr 着色，并标出 bump / dent / step 位置。

> 项目路径含中文时，Open3D 0.20.0 的原生资源路径会乱码；`run_open3d.bat` 和 `view_open3d.py` 已通过 `D:\o3d_link` 这个 ASCII junction 规避。若移动项目/重装环境，需要重建该 junction 或把 Open3D 包放到纯英文路径。
>
> 用户提供的 `open3d-0.20.0-cp314-cp314-win_amd64.whl` 是 Python 3.14 的包，当前 3.12 环境不能用；实际安装的是 cp312 wheel。

## 6. 环境说明

- Python 3.10+
- 必需：`numpy`、`Pillow`
- 可选：`opencv-python`（只影响形态学闭运算和椭圆拟合；没有也能跑）
- 可选：Open3D 0.20.0（已装在 `.venv-open3d`，仅用于 3D 复核视图）
- 不需要：Jetson、ROS 2、Gazebo、Unity/Blender、matplotlib、plotly

> 项目里的 `.venv` 只有 pip，没有 numpy，不要用它。请用上面的 DSH Python，或自己建一个装了 numpy/Pillow 的 Python 3.10+ 环境。

## 7. 已知限制

- 这是**几何仿真**：没有真实镜头畸变、折射、激光散斑、泥水衰减、锥镜装调误差。
- 环线中心线用“最亮像素邻域质心”，在强反光/断线时会有 1–2 px 抖动；已用 7 点圆中值滤波抑制。
- `fourier_baseline(order=2)` 只适合椭圆度/锥度主导的管段；遇到局部大变形会把部分缺陷吸收进基准。
- 缺陷高度用“相对拟合基准”定义，和 GB/T 或厂家报告的口径可能不同。
- 真实标定后必须用环规/标准球/已知缺陷板重测，不能直接引用这里的 0.073 mm。

## 8. 下一步

1. 用真实相机拍棋盘格，替换 `meta` 里的 `K/D`，做相机内参标定。
2. 用标准环/标准球标定激光平面 `n_c/d_c` 与锥镜轴线。
3. 采集 50 组标定 + 200 组缺陷，按 `README` 的 `meta/gt` 格式组织。
4. 把 `pipeline.py` 包成 ROS 2 节点：`/image_raw` + `/encoder` → `/ring_cloud` + `/defect_markers`。
5. 在 Jetson Orin Nano 上量 1080p 端到端帧率；PC 上先做精度基线。

## 9. 工程级数据集与回放系统（v2）

这一版按“真实检测系统”的接口组织数据，而不是只做一张 demo 图。

### 一键生成

```powershell
.\run_engineering.bat
```

或：

```powershell
"C:\Users\wanga\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" run_engineering.py
```

会生成：

| 路径 | 内容 |
|---|---|
| `outputs_engineering/dataset/camera/images/*.jpg` | 121 帧 1280×720 环形激光+单目图像（5 Hz） |
| `outputs_engineering/dataset/camera/camera_info.yaml` | ROS 风格相机内参、畸变、分辨率 |
| `outputs_engineering/dataset/camera/timestamps.csv` | 帧号、曝光时间戳、`z_true/z_est` |
| `outputs_engineering/dataset/imu/imu.csv` | 200 Hz IMU：加速度、角速度、四元数 |
| `outputs_engineering/dataset/odom/wheel_odom.csv` | 50 Hz 轮式里程计：左右 ticks、轮速、vx/wz、里程 |
| `outputs_engineering/dataset/calibration/*.yaml` | 锥镜、激光平面、外参 |
| `outputs_engineering/dataset/ground_truth/*` | 位姿、缺陷真值、壁面半径图 |
| `outputs_engineering/dataset/pipe/pipe_model.ply` | 带缺陷的管道网格 |
| `outputs_engineering/inspection/pointcloud/global.ply` | 反演后的全局点云 |
| `outputs_engineering/inspection/detections/defects.json` | 缺陷判定结果 |
| `outputs_engineering/inspection/metrics.json` | MAE/RMSE/缺陷峰值/角度误差 |
| `outputs_engineering/inspection/ui_data.json` | 回放控制台数据（逐帧降采样） |

### 回放控制台

```powershell
.\run_replay.bat
```

浏览器打开 `http://127.0.0.1:8050/?v=33`。**如果之前开过旧页面，先关掉旧标签再打开**；页面使用 Waitress，不是 Flask 开发服务器。暂停时定时器会自动关闭，不会每 200 ms 重绘。界面包含 5 个页签：

- **LIVE REPLAY**：相机图 + 提取环线 + 本帧 Δr(θ) 曲线；传感器原始数据快照；缺陷判定；3D 管壁点云（cumulative / 最近 24 帧 / 单帧）；IMU 与左右轮速；
- **PROFILE / C-SCAN**：截面 r(θ) 与 Δr(θ)、局部特征放大、轴向壁厚损失趋势、缺陷严重度分级（按幅值/半径）、展开 C-SCAN 热图；
- **DEFECT LEDGER**：10 个真值与检测的匹配台账（Δθ、Δ幅值、置信度、帧号），可跳转到对应帧；
- **BENCHMARK 50**：50 组随机工况的总览、分类型检出率、幅值/角度误差分布、真值-测量散点、代表帧、150 行试验表（筛选 + 导出）；
- **ALGORITHM**：7 步处理链、标定参数表、传感器与数据集规格、已知边界。

交互与导出：

| 操作 | 说明 |
|---|---|
| `SPACE` | 播放 / 暂停 |
| `←` / `→` | 上一帧 / 下一帧（`HOME` / `END` 到首末帧） |
| `G` | 显示 / 隐藏真值叠加 |
| `1`–`5` | 切换页签 |
| `C` | 切换点云模式（cumulative → 最近 24 帧 → 单帧） |
| `L` / `H` | 复制当前视图深链 / 打开快捷键帮助 |
| `?tab=profile&frame=60&gt=1&cloud=window` | 深链参数，可直接定位到页签、帧、真值开关、点云模式 |
| `EXPORT PROFILE CSV` | 导出当前帧 360 个角度的 Δr / 真值 |
| `EXPORT REPORT` | 导出自包含 HTML 报告（内联 plotly.js，离线可看） |
| `COPY LINK` | 复制当前状态深链 |

打包版（`dist/3D scaner/`）内置同一套界面，数据来自 `_internal/outputs_engineering/`；`build_3d_scaner.bat` 会一并打入 `ui_data.json`、`metrics.json`、`benchmark50` 与 121 帧图像。

![回放控制台](docs/ui_english2.png)



### 当前合成结果

- 121 帧、4801 IMU、1201 odom；
- Δr MAE **0.0105 mm**、RMSE **0.0213 mm**；
- 10 个物理缺陷（4 bump / 4 dent / 2 step），密度 2.5 个/m：
  - bump：4 处，+0.84 ~ +1.45 mm；
  - dent：4 处，−0.74 ~ −1.23 mm；
  - step：2 处，+0.75 / +0.90 mm。
- 50 组随机工况：整组通过 96.0%，缺陷检出 98.7%，幅值 MAE 0.127 mm。

> 这些是**合成几何链路**指标，不是真实样机精度。真实标定、锥镜装调、反光/水膜/泥水、镜头畸变都会改变结果。

### 代码结构（工程版）

```
ring_laser_sim/
├─ run_engineering.py        # 数据集 + 反演 + UI 数据
├─ run_replay.bat            # 启动 Dash 回放控制台
├─ src/engineering/
│  ├─ config.py              # 管道/缺陷/相机/锥镜/运动参数
│  ├─ pipe_scene.py          # 参数化管道、网格、真值
│  ├─ camera_sim.py          # 锥镜-单目环形激光成像
│  ├─ sensor_sim.py          # IMU / 轮式里程计
│  ├─ dataset.py             # 工程数据格式输出
│  ├─ inspection.py          # 环线提取、反演、缺陷判定
│  └─ replay_app.py          # Dash 回放控制台
├─ assets/style.css
└─ outputs_engineering/
```

