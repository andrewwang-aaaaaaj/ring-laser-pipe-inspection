# 3D scaner 2.2 · 管道内壁检测

**[下载 Windows x64 安装包](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/download/v2.2.0/3D-scaner-2.2.0-win-x64.msi)** · [SHA-256 校验文件](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/download/v2.2.0/3D-scaner-2.2.0-win-x64.msi.sha256) · [版本说明](https://github.com/andrewwang-aaaaaaj/ring-laser-pipe-inspection/releases/tag/v2.2.0)

双击 MSI，按中文向导为当前用户安装。默认位置为 `%LOCALAPPDATA%\Programs\3D scaner`。桌面和开始菜单均有启动入口。开始菜单的“3D scaner 采集端文件”可打开接入指南、发送脚本和两份 CSV 示例。卸载请使用 Windows 设置中的“应用 → 已安装的应用”，另存的 .rscan 任务和导出文件会保留。

程序是原生 WPF 桌面应用，需要 64 位 Windows 和 .NET Framework 4.7.2 或更高版本。使用内置示例或本地图片无需联网、浏览器或 Python。局域网接收只在手动启动对应任务时监听。安装包与 EXE 均未做数字签名。

[回放截图](docs/v2.2/style2.png) · [剖面与 C 扫描](docs/v2.1/page1.png) · [缺陷台账](docs/v2.1/page2.png) · [工况评测](docs/v2.1/page3.png) · [算法与标定](docs/v2.1/page4.png) · [导出报告示例](docs/v2.1/report.pdf)

## 新建检测

点击右上角“＋ 新建检测”，选择批量图像、实时目录或局域网 TCP。三种输入都支持给定速度、输入里程或固定帧间距。IMU 按时间同步，可省略。预置标定值只适用于仿真，实机需使用自己的标定参数。

[接入与操作指南](docs/v2.2/接入指南.md) · [采集端脚本](tools/send_scan.py) · [实时接收预览](docs/v2.2/network.png) · [逐帧记录](docs/v2.2/job3.png) · [任务报告](docs/v2.2/job.pdf)

相机接入后，右侧预览显示最新一帧及环线、候选、位置、覆盖率和同步 IMU。结束后选择“查看结果”，再点击“保存任务”。图像任务的第 4 页显示逐帧记录，导出 CSV 可获取每帧的六轴数据。内置仿真保留原评测页。

## 选择界面

点击右上角“界面”或按 F6 循环切换。初次使用默认 02 白昼分析，选择后在本机用户目录 %LOCALAPPDATA%/3DScaner/layout-22.txt 记住布局。换布局时保留当前帧、播放速度、点云视角、筛选条件和真值开关。时间轴上方的短线对应缺陷位置。

![同一帧的五种布局](docs/v2.1/comparison.png)

[01 深海监测](docs/v2.1/style1.png) · [02 白昼分析](docs/v2.1/style2.png) · [03 琥珀点云](docs/v2.1/style3.png) · [04 青瓷影像](docs/v2.1/style4.png) · [05 波形研判](docs/v2.1/style5.png)

## 在仿真示例中查看一处异常

1. 点击“下一缺陷”，对照环光图像、半径偏差曲线和同步信号。拖动点云旋转，滚轮缩放，双击复位。
2. 按 `2` 进入剖面页。点击 C 扫描图或轴向趋势可定位到另一帧。用 `G` 隐藏或恢复仿真真值，用 `C` 切换点云显示范围。
3. 按 `3` 打开台账，筛选缺陷并双击记录回到对应位置。按 `4` 检查不同管径和椭圆度下的评测，按 `5` 查看反演方法和参数。
4. “导出 CSV”在台账页导出全部记录，在评测页导出全部试验明细，其他页导出当前帧完整角度剖面。表格筛选只影响屏幕显示。“导出 PDF”生成当前帧和完整台账的报告。

空格播放或暂停，方向键左右逐帧，PageUp / PageDown 跳转缺陷，Home / End 定位首尾。按 H 查看帮助。

## 仿真结果如何理解

本项目研究变径轮式机器人上的单目环形激光检测。软件用于离线复核，区分截面形状变化与局部径向异常。内置 4 m 仿真管段共 121 帧，每帧 720 个角度，合计 87,120 点。合并后 10 处缺陷与仿真真值匹配。另有 50 组随机工况、150 条缺陷评测明细。

算法修正了跨 0° 角段和相邻正负偏差的合并，采用稳健的二阶傅里叶基准和峰宽比分类。相同默认管段的径向偏差平均绝对误差从 0.010510 mm 降至 0.004540 mm。计算细节和两组固定种子对照见 [算法验证记录](docs/v1.5验证记录.md)。桌面版沿用这组算法结果，截图和操作以本页为准。

目前用仿真图像和 TCP 本机回环验证，未接实体机器人。仿真中沿用正偏差为凸起、负偏差为凹陷的约定。实机需核对内半径方向、标定、遮挡及轴向漏采。跨工况改变管径的结果不能证明连续变径通过性、壁厚或实测精度。

## 更新数据（仅研发需要）

桌面软件可直接读取 `.rscan`。EXE 可直接对导入图像进行反演。生成合成管段和重做随机工况评测使用独立的 Python 研发工具。安装 [所需依赖](requirements.txt)，如需指定解释器可设置环境变量 `PIPE_SIM_PYTHON`。以下操作在本仓库根目录进行。

- 双击 `一键生成数据.bat` 重新生成默认管段并反演，覆盖 `outputs_engineering/dataset` 和 `inspection` 中的对应输出。
- 双击 `运行50次评测.bat` 重算 `outputs_engineering/benchmark50`。评测是独立的随机试验。数据包会附带打包时已有的评测结果。
- 有管段数据时，上述脚本成功后生成 `outputs_engineering/current.rscan`。用软件右上角“打开数据”加载。直接重启 EXE 恢复内置数据。
- 若已有工程输出，只需重新生成数据包。不会修改 EXE。

```powershell
.\tools\engineering_python.bat native\pack.py --out outputs_engineering\current.rscan
```

## 构建和验证

构建机需要 Windows x64、PowerShell 7、.NET SDK（本机用 10）、.NET Framework 4.7.2 目标包及已有工程输出。全新仓库先生成管段与评测。运行 `build_3d_scaner.bat` 重新打包内置数据并编译，默认更新仓库上一层的 EXE。也可用 `.\native\build.ps1 -Output "路径"` 指定输出文件。代码结构见 [源码地图](项目源码地图.md)。

```powershell
.\tools\engineering_python.bat -B -m unittest discover -s tests -v
$qa = Join-Path $PWD 'build\native\qa'
New-Item -ItemType Directory -Path $qa -Force | Out-Null
Copy-Item .\build\native\demo.rscan "$qa\sample.rscan"
& "..\3D scaner.exe" --verify $qa | Out-Null
Get-Content "$qa\verified.txt"
```

内置自检遍历五个工作区和所有图像，验证外部同源数据包、跳转、筛选、播放开关及文件导出。输出包括界面截图、三份 CSV 和 PDF。自检时提供的 sample.rscan 必须与 EXE 内置数据来自同一次打包。

在自检目录的 input 子目录内放入默认数据集的 camera 和 imu 两个文件夹，可额外验证原生图像处理、CSV、目录监看、TCP 回环、保存与重开。以 [本机验证摘要](docs/v2.2/summary.txt) 为参考。

## 生成 Windows 安装包

先按上文生成 EXE，再从仓库根目录运行 `.\installer\build.ps1`。脚本从 EXE 读取版本号，首次构建会下载 WiX 5.0.2 和固定校验值的 UI 扩展。MSI 和 SHA-256 文件默认输出至仓库上一层。可用 `-AppExe` 和 `-OutputDir` 自定义输入输出路径。发布新版本前请更新程序版本，保持安装包 UpgradeCode 不变。
