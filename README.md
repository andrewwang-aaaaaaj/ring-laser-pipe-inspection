# 3D scaner 2.2.1 · 管道内壁检测

**[下载 Windows x64 安装包](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/download/v2.2.1/3D-scaner-2.2.1-win-x64.msi)** · [SHA-256 校验文件](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/download/v2.2.1/3D-scaner-2.2.1-win-x64.msi.sha256) · [版本说明](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/tag/v2.2.1)

双击 MSI，按中文向导为当前用户安装。默认位置为 `%LOCALAPPDATA%\Programs\3D scaner`。桌面和开始菜单均有启动入口。开始菜单的“3D scaner 采集端文件”可打开接入指南、发送脚本和两份空白 CSV 模板。卸载请使用 Windows 设置中的“应用 → 已安装的应用”，另存的 .rscan 任务和导出文件会保留。

程序是原生 WPF 桌面应用，需要 64 位 Windows 和 .NET Framework 4.7.2 或更高版本。处理本地图片无需联网、浏览器或 Python。局域网接收只在手动启动对应任务时监听。安装包与 EXE 均未做数字签名。

## 空白启动与数据导入

每次正常启动都进入白昼分析首页。程序没有内置数据，不恢复上次任务，也不会自动建立网络连接。只有导入或接收到有效数据后才会显示检测结果。

![空白首页](docs/v2.2.1/welcome.png)

- **新建检测**（Ctrl+N）可批量读取图像、监看文件夹或手动开启 TCP 接收。位置可选给定速度、输入里程或固定帧间距，IMU 可选。请先核对相机标定和单位。
- **打开任务**（Ctrl+O）可载入 .rscan 文件。也可拖入一个任务文件或图像文件夹。拖入文件夹后仍需确认参数并启动计算。
- **关闭任务**（Ctrl+W）返回空白首页，尚未保存的任务会提示保存。关闭任务不会删除磁盘文件。
- 在检测回放页，空格播放或暂停，左右方向键逐帧移动，PageUp / PageDown 定位缺陷。按 1 至 5 切换工作区，按 H 查看帮助。

[接入与操作指南](docs/v2.2.1/接入指南.md) · [树莓派发送端](tools/send_scan.py) · [导入后的界面](docs/v2.2.1/job0.png) · [逐帧记录](docs/v2.2.1/job3.png)

## 仿真结果如何理解

本项目研究变径轮式机器人上的单目环形激光检测。软件用于离线复核，区分截面形状变化与局部径向异常。研发测试用的 4 m 仿真管段共 121 帧，每帧 720 个角度，合计 87,120 点。合并后 10 处缺陷与仿真真值匹配。另有 50 组随机工况、150 条缺陷评测明细。

算法修正了跨 0° 角段和相邻正负偏差的合并，采用稳健的二阶傅里叶基准和峰宽比分类。相同默认管段的径向偏差平均绝对误差从 0.010510 mm 降至 0.004540 mm。计算细节和两组固定种子对照见 [算法验证记录](docs/v1.5验证记录.md)。这些仿真结果仅用于验证，未打包到 EXE。

目前用仿真图像和 TCP 本机回环验证，未接实体机器人。仿真中沿用正偏差为凸起、负偏差为凹陷的约定。实机需核对内半径方向、标定、遮挡及轴向漏采。跨工况改变管径的结果不能证明连续变径通过性、壁厚或实测精度。

## 更新数据（仅研发需要）

桌面软件可直接读取 `.rscan`。EXE 可直接对导入图像进行反演。生成合成管段和重做随机工况评测使用独立的 Python 研发工具。安装 [所需依赖](requirements.txt)，如需指定解释器可设置环境变量 `PIPE_SIM_PYTHON`。以下操作在本仓库根目录进行。

- 双击 `一键生成数据.bat` 重新生成默认管段并反演，覆盖 `outputs_engineering/dataset` 和 `inspection` 中的对应输出。
- 双击 `运行50次评测.bat` 重算 `outputs_engineering/benchmark50`。评测是独立的随机试验。数据包会附带打包时已有的评测结果。
- 有管段数据时，上述脚本成功后生成 `outputs_engineering/current.rscan`。用软件右上角“打开任务”加载。重启后返回空白首页。
- 若已有工程输出，只需重新生成数据包。不会修改 EXE。

```powershell
.\tools\engineering_python.bat native\pack.py --out outputs_engineering\current.rscan
```

## 构建和验证

构建机需要 Windows x64、PowerShell 7、.NET SDK（本机用 10）、.NET Framework 4.7.2 目标包。无需仿真输出或 Python 即可编译 EXE。运行 `build_3d_scaner.bat` 编译，默认更新仓库上一层的 EXE。也可用 `.\native\build.ps1 -Output "路径"` 指定输出文件。代码结构见 [源码地图](项目源码地图.md)。

```powershell
.\tools\engineering_python.bat -B -m unittest discover -s tests -v
$qa = Join-Path $PWD 'build\native\qa'
New-Item -ItemType Directory -Path $qa -Force | Out-Null

& "..\3D scaner.exe" --verify $qa | Out-Null
Get-Content "$qa\verified.txt"
```

自检默认核对空白首页、无嵌入任务资源及空闲状态。需要回放验证时，将开发工具生成的参考仿真包放在自检目录下并命名为 sample.rscan。将默认数据集的 camera 和 imu 目录复制到自检目录的 input 文件夹后，可额外测试批量处理、TCP 回环、实时目录、任务保存与重开。

## 生成 Windows 安装包

先按上文生成 EXE，再从仓库根目录运行 `.\installer\build.ps1`。脚本从 EXE 读取版本号，首次构建会下载 WiX 5.0.2 和固定校验值的 UI 扩展。MSI 和 SHA-256 文件默认输出至仓库上一层。可用 `-AppExe` 和 `-OutputDir` 自定义输入输出路径。发布新版本前请更新程序版本，保持安装包 UpgradeCode 不变。

## 开源许可

本项目采用 [MIT 许可证](LICENSE)。
