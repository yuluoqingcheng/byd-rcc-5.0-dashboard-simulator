# 🚘 BYD DiLink 5.0 / 5.1 Dashboard RCC Simulator (比亚迪仪表 1:1 实时仿真模拟器)

[![Release](https://img.shields.io/badge/Release-v1.2-2563eb?style=for-the-badge)](https://github.com/yuluoqingcheng/byd-rcc-5.0-dashboard-simulator/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%20x64%20%7C%20macOS%20Apple%20Silicon%20%7C%20macOS%20Intel-10b981?style=for-the-badge)](https://github.com/yuluoqingcheng/byd-rcc-5.0-dashboard-simulator/releases)
[![Qt](https://img.shields.io/badge/Engine-Qt6%20%2F%20QML%20%2F%20Quick3D-41cd52?style=for-the-badge)](#)

> **告别“改一行 QML -> 打包模块 -> 刷入车机 -> 重启仪表”的漫长循环！**  
> 在 Windows 与 macOS 桌面上 **1:1 实车级（1920×720）实时预览与调试** 比亚迪 DiLink 5.0 / 5.1 仪表主题，支持任意用户自由加载自己的 **RCC 目录** 与 **Web 控制 HTML 网页**，保存代码 **~50ms 极速热重载**！

---

## 📥 最新免安装客户端下载（开箱即用，无需配置环境）

直接前往 **[GitHub Releases 最新版本页面](https://github.com/yuluoqingcheng/byd-rcc-5.0-dashboard-simulator/releases/latest)** 下载对应系统的压缩包，解压即用：

| 操作系统 | 适用硬件架构 | 下载文件名 | 说明 |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11** | 64位 (`x64`) | `BYD-RCC-Dashboard-Simulator-v1.2-Windows-x64.zip` | 解压后双击 `BYD-RCC-Simulator.exe` 即可运行 |
| **macOS (M系列芯片)** | Apple Silicon (`M1 / M2 / M3 / M4`) | `BYD-RCC-Dashboard-Simulator-v1.2-macOS-AppleSilicon-arm64.zip` | 含 `.app` 主程序与首次打开一键放行脚本 |
| **macOS (英特尔芯片)** | Intel (`x86_64`) | `BYD-RCC-Dashboard-Simulator-v1.2-macOS-Intel-x64.zip` | 适用于 Intel 处理器款 MacBook / iMac / Mac mini |

📖 **详细操作指南请阅读：[《使用说明.md》](./使用说明.md)**

---

## ✨ 核心特性

- 📂 **自由选择任意 RCC 目录（纯内存安全直读预览）**
  - 支持直接选择存放 `.rcc` 固件包的目录（如模块中的 `rcc/` 文件夹，含 `cluster_newui_*.rcc`），通过 Qt 官方接口**纯内存直读挂载预览，不解包、不导出任何源码文件，严格保护作者固件版权**！
  - 同时支持拥有源码的主题开发者加载自己的 QML 工程目录，保存代码实时热重载。
  - 自动探测包内全部皮肤入口（王朝标准版、王朝异形/特别版、海洋版、腾势版、方程豹版及自定义皮肤）。
- 🌐 **自由选择自己的 Web 控制 HTML 页面（双协议实时联动）**
  - 点击顶部 `🌐 选择控制HTML` 即可挂载你自己的仪表控制 `.html` 网页（支持单文件及多文件 CSS/JS/图片资源）。
  - 内置 `HTTP :8699`（托管网页 + `/ws` + `/cmd`）与 `WebSocket :8698` 双网关，自动开启全量 CORS 跨域并处理 JS `"0"`/`0` 类型兼容。
- 💾 **WS 配置本地自动持久化记忆**
  - 在网页控制台调好的所有壁纸、开关、坐标、车型 ID 均自动保存在本地配置中，**每次 QML 热重载、切换皮肤或重启软件都会 100% 自动按序回放恢复**，支持一键清空重置。
- ⚡ **双层极速预览与热重载引擎**
  - `.rcc` 固件包纯内存零落地秒级挂载；源码开发模式下静态大图与 3D 模型缓存复用，修改 `.qml` / `.js` 按下 `Ctrl+S` / `Cmd+S` 瞬间刷新画面。
- 🛣️ **SR 多车道与周围动态车流仿真（双管线同步驱动）**
  - 默认展开完整三车道虚实线与路沿，实时渲染正前方跟车高亮轿车、左道超车 SUV、右道大型货车等动态穿梭车流。
  - 内置 **6 大实车路况一键预设**（高速三车道、旁车压线加塞、前车急刹 AEB、城市公交摩托混行、施工锥桶导流阵、纯自车模式），支持弯道曲率调节、盲区来车预警与 `#1~#8` 车位单车自由摆放，同时兼容 `5.1 仿智驾场景` 与 `原厂高阶 SR 场景`。
- 🎛️ **1:1 实车全信号仿真总控台**
  - 完整内置比亚迪 DiLink 5.0 / 5.1 底层 `786+` 个 `DataSource` 信号属性与 `953+` 条 `TranslateStr` 中文词典。
  - 全量控制：方位、时间、温度、10 种驾驶模式、P/R/N/D 挡位、DM-i/EV 电油续航、总里程 ODO、全套常驻指示灯 + **真实 6 槽位 43 路轮巡故障灯调度器**、左 9 张行车卡片、右 4 张多媒体/导航/超速/加速卡片、3D 智驾场景与三向红绿灯倒计时、保养弹窗、充电与行程总结。
- 📐 **UI 开发辅助利器**
  - 内置 `1920×720` 等比自适应视口、像素标尺网格与鼠标实时 `(X, Y)` 坐标拾取器、一键输出 `1920×720` 原生分辨率 PNG 截图。

---

## 🛠️ 从源码运行与二次开发

如果你希望直接运行 Python 源码或参与二次开发（推荐 Python `3.10` ~ `3.14`）：

```bash
# 1. 克隆仓库
git clone https://github.com/yuluoqingcheng/byd-rcc-5.0-dashboard-simulator.git
cd byd-rcc-5.0-dashboard-simulator

# 2. 安装唯一依赖 PySide6
pip install -r requirements.txt

# 3. 启动模拟器
python3 preview_cluster.py
```

### 自行编译打包桌面端应用
项目内置跨平台 PyInstaller 自动化裁剪打包脚本 `build_app.py`（自动剔除 `QtWebEngine` 等冗余库并保留 `QtQuick3D` / `Qt5Compat` / `QtWebSockets` 核心模块）：

```bash
pip install pyinstaller
python3 build_app.py --version v1.0
```
构建完成的压缩包将输出在 `release_packages/` 目录下。

---

## 📁 项目结构

```text
byd-rcc-5.0-dashboard-simulator/
├── preview_cluster.py             # 主窗口、1920x720 视口、HTTP:8699/WS:8698 网关与热重载调度
├── sr_simulator.py                # SR 多车道网格与周围动态车流双管线仿真引擎
├── control_panel.py               # 右侧 5 大分类 1:1 实车信号仿真总控台 UI
├── mock_datasource.py             # 比亚迪 DataSource 全信号仿真与动态扫描引擎
├── rcc_utils.py                   # RCC 目录智能识别与官方 Qt QResource 纯内存安全挂载模块
├── builtin_byd_schema.py          # 内置 786+ DataSource 属性与 953+ TranslateStr 词条基线
├── build_app.py                   # Windows / macOS (Apple Silicon & Intel) 一键打包脚本
├── requirements.txt               # Python 依赖声明
├── 启动仪表仿真预览器.command       # macOS 源码快捷启动脚本
├── 启动仪表仿真预览器.bat           # Windows 源码快捷启动脚本
├── 使用说明.md                     # 面向用户的详细操作手册与常见问题解答
└── README.md                      # 仓库说明文档
```

---

## 📜 License & Credits

- **Author**: [雨落倾城 (yuluoqingcheng)](https://github.com/yuluoqingcheng)
- 仅供比亚迪车友与 UI 主题爱好者学习、研究与界面预览调试使用，请勿用于任何危害行车安全或商业侵权用途。
