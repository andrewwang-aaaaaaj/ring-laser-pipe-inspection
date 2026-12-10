3D scaner v1.2
===============

启动方式
--------
双击 3D scaner.bat。

它会用最小化的方式启动 3D scaner.exe，然后打开独立的 3D scaner 窗口。
任务栏里会保留一个最小化的黑色控制台，这是后台服务，不要关闭；
关闭 3D scaner 窗口后，控制台通常会自动退出。

也可以直接双击 3D scaner.exe，但会显示一个正常大小的控制台窗口。

不要只复制 3D scaner.exe：请保留整个文件夹（包括 _internal）。

界面（5 个页签）
----------------
1. LIVE REPLAY    相机图 + 提取环线 + 本帧 Δr(θ)，传感器快照，缺陷判定，
                  3D 管壁点云，IMU / 轮速曲线
2. PROFILE/C-SCAN 截面曲线、局部放大、轴向壁厚趋势、缺陷严重度、
                  展开 C-SCAN 热图
3. DEFECT LEDGER  10 个真值与检测的匹配台账，可一键跳到对应帧
4. BENCHMARK 50   50 组随机工况统计、误差分布、代表帧、150 行试验表
5. ALGORITHM      处理链、标定参数、数据规格、已知边界

快捷键
------
SPACE 播放/暂停    ←/→ 单帧     HOME/END 首末帧
G 真值叠加         1–5 切页签    C 点云模式
L 复制当前深链     H 快捷键帮助

导出
----
EXPORT PROFILE CSV  当前帧 360 个角度的 Δr / 真值
EXPORT REPORT       自包含 HTML 报告（离线可看）
COPY LINK           当前状态深链，例如
                    http://127.0.0.1:<port>/?tab=profile&frame=60&gt=1&cloud=window

系统要求
--------
Windows 10 / Windows 11，x64。
默认使用 Microsoft Edge 的 app 模式；如果 Edge 不可用，会回退到系统默认浏览器。

数据说明
--------
这是合成几何反演演示，不是现场实测管道。
单位 mm；3D 点云与图例：蓝色=凹（dent），灰色=正常，橙色=凸（bump）。
详细算法和数据格式见项目 README / 项目源码地图。

退出
----
关闭 3D scaner 窗口后，后台进程通常会自动退出。
如果没有退出，可在任务管理器结束“3D scaner.exe”。
