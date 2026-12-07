#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BYD DiLink 5.0 / 5.1 仪表 RCC 模拟器 - 跨平台一键编译打包脚本 (Windows x64 / macOS Apple Silicon / macOS Intel)
用法:
    python3 build_app.py [--arch arm64|x86_64|x64] [--version v1.0]
"""

import os
import sys
import shutil
import platform
import argparse
import zipfile
import subprocess

# 确保 Windows 默认控制台 (cp1252/cp936) 输出中文与 Emoji 不报 UnicodeEncodeError
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


APP_NAME = "BYD-RCC-Simulator"
DEFAULT_VERSION = "v1.2"

# 运行 BYD 5.0/5.1 QML 必需保留的 QML 模块目录；其余臃肿模块自动裁剪以减小分发体积
KEEP_QML_DIRS = {
    "Qt",
    "QtCore",
    "QtQml",
    "QtQuick",
    "QtQuick3D",
    "Qt5Compat",
    "QtWebSockets",
    "QtNetwork",
    "builtins.qmltypes",
    "jsroot.qmltypes",
}

EXCLUDE_PY_MODULES = [
    "tkinter",
    "unittest",
    "pydoc",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebView",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtLocation",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtTextToSpeech",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtHelp",
    "PySide6.QtSql",
]

HIDDEN_IMPORTS = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtWebSockets",
    "PySide6.QtOpenGL",
    "builtin_byd_schema",
    "rcc_utils",
    "mock_datasource",
    "control_panel",
    "sr_simulator",
]


def find_pyside_qml_dir() -> str:
    import PySide6
    base = os.path.dirname(PySide6.__file__)
    for rel in (os.path.join("Qt", "qml"), "qml"):
        cand = os.path.join(base, rel)
        if os.path.isdir(cand):
            return cand
    raise RuntimeError(f"未在 PySide6 目录找到 qml 文件夹: {base}")


def prune_unused_qml_dirs(dist_root: str):
    """清理打包目录中未使用的庞大 QML 模块与 Chromium WebEngine 动态库，大幅缩减压缩包体积"""
    heavy_prefixes = (
        "QtWebEngine", "QtPdf", "QtCharts", "QtDataVisualization",
        "Qt3D", "QtLocation", "QtPositioning", "QtSensors", "QtScxml",
        "QtTextToSpeech", "QtRemoteObjects", "QtVirtualKeyboard", "QtTest",
    )
    for root, dirs, files in os.walk(dist_root):
        if os.path.basename(root) == "qml" and ("QtQuick" in dirs or "QtQml" in dirs):
            for d in list(dirs):
                if d not in KEEP_QML_DIRS:
                    full_d = os.path.join(root, d)
                    if os.path.islink(full_d):
                        os.unlink(full_d)
                    else:
                        shutil.rmtree(full_d, ignore_errors=True)
                    dirs.remove(d)

        for d in list(dirs):
            base_d = d[:-10] if d.endswith(".framework") else d
            if base_d.startswith(heavy_prefixes):
                full_d = os.path.join(root, d)
                if os.path.islink(full_d):
                    os.unlink(full_d)
                else:
                    shutil.rmtree(full_d, ignore_errors=True)
                dirs.remove(d)

        for fn in list(files):
            norm_fn = fn.replace("Qt6", "Qt")
            if norm_fn.startswith(heavy_prefixes):
                full_f = os.path.join(root, fn)
                try:
                    if os.path.islink(full_f) or os.path.isfile(full_f):
                        os.unlink(full_f)
                except OSError:
                    pass


def create_zip_windows(src_dir: str, out_zip: str):
    if os.path.exists(out_zip):
        os.remove(out_zip)
    parent = os.path.dirname(os.path.abspath(src_dir))
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _, files in os.walk(src_dir):
            for fn in files:
                full = os.path.join(root, fn)
                arc = os.path.relpath(full, parent)
                zf.write(full, arc)


def build(target_arch: str = "", version: str = DEFAULT_VERSION):
    here = os.path.dirname(os.path.abspath(__file__))
    os.chdir(here)

    sys_name = platform.system().lower()
    machine = (target_arch or platform.machine()).lower()

    dist_dir = os.path.join(here, "dist")
    work_dir = os.path.join(here, "build")
    release_dir = os.path.join(here, "release_packages")
    shutil.rmtree(dist_dir, ignore_errors=True)
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(release_dir, exist_ok=True)

    pyside_qml = find_pyside_qml_dir()
    sep = ";" if sys_name == "windows" else ":"

    # 显式确保 Qt5Compat / QtQuick3D / QtWebSockets 等 QML 插件完整打入包内
    import PySide6
    pyside_base = os.path.dirname(PySide6.__file__)
    qml_rel_dest = os.path.relpath(pyside_qml, pyside_base)  # macOS: Qt/qml, Windows: qml
    dest_qml_prefix = os.path.join("PySide6", qml_rel_dest)

    add_data_args = []
    for qmod in ("Qt5Compat", "QtQuick3D", "QtWebSockets", "QtQuick", "QtQml", "QtCore"):
        src_qmod = os.path.join(pyside_qml, qmod)
        if os.path.isdir(src_qmod):
            dst_qmod = os.path.join(dest_qml_prefix, qmod)
            add_data_args.extend(["--add-data", f"{src_qmod}{sep}{dst_qmod}"])

    # 附带官方 Qt rcc 正向编译组件（仅支持正向编译桥接文件与开发者工程，不含任何解包功能）
    rcc_exe_name = "rcc.exe" if sys_name == "windows" else "rcc"
    for rcc_cand in (
        os.path.join(pyside_base, "Qt", "libexec", rcc_exe_name),
        os.path.join(pyside_base, rcc_exe_name),
    ):
        if os.path.isfile(rcc_cand):
            add_data_args.extend(["--add-binary", f"{rcc_cand}{sep}."])
            break

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name", APP_NAME,
        "--osx-bundle-identifier", "com.yuluoqingcheng.bydrccsimulator",
    ]

    if sys_name == "darwin" and target_arch in ("arm64", "x86_64"):
        cmd.extend(["--target-arch", target_arch])

    for hi in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", hi])
    for ex in EXCLUDE_PY_MODULES:
        cmd.extend(["--exclude-module", ex])
    cmd.extend(add_data_args)
    cmd.append("preview_cluster.py")

    print(">>> 正在执行 PyInstaller 打包:", " ".join(cmd[:12]), "...")
    subprocess.run(cmd, check=True)

    # 拷贝使用说明到产物旁方便用户查阅
    usage_md = os.path.join(here, "使用说明.md")

    if sys_name == "darwin":
        app_bundle = os.path.join(dist_dir, f"{APP_NAME}.app")
        if not os.path.isdir(app_bundle):
            raise RuntimeError(f"未生成 .app 包: {app_bundle}")
        prune_unused_qml_dirs(app_bundle)

        # Ad-hoc 签名所有动态库与主程序，防止 Apple Silicon 报“已损坏”
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app_bundle], check=True)

        arch_tag = "AppleSilicon-arm64" if "arm" in machine else "Intel-x64"
        stage_dir = os.path.join(dist_dir, f"BYD-RCC-Dashboard-Simulator-{version}-macOS-{arch_tag}")
        shutil.rmtree(stage_dir, ignore_errors=True)
        os.makedirs(stage_dir, exist_ok=True)
        subprocess.run(["ditto", app_bundle, os.path.join(stage_dir, f"{APP_NAME}.app")], check=True)
        if os.path.isfile(usage_md):
            shutil.copy2(usage_md, os.path.join(stage_dir, "使用说明.md"))

        # 生成一键解除首次下载隔离提示的小脚本，极大方便小白用户
        fix_cmd_path = os.path.join(stage_dir, "首次打开如提示无法验证请双击我放行.command")
        with open(fix_cmd_path, "w", encoding="utf-8") as f:
            f.write(
                '#!/bin/bash\n'
                'cd "$(dirname "$0")"\n'
                f'xattr -cr "{APP_NAME}.app"\n'
                f'open "{APP_NAME}.app"\n'
            )
        os.chmod(fix_cmd_path, 0o755)

        out_zip = os.path.join(release_dir, f"BYD-RCC-Dashboard-Simulator-{version}-macOS-{arch_tag}.zip")
        if os.path.exists(out_zip):
            os.remove(out_zip)
        subprocess.run(
            ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", stage_dir, out_zip],
            check=True,
        )
        print(f"✅ macOS ({arch_tag}) 发行包构建完成: {out_zip} ({os.path.getsize(out_zip)/1024/1024:.1f} MB)")
        return out_zip

    elif sys_name == "windows":
        app_folder = os.path.join(dist_dir, APP_NAME)
        if not os.path.isdir(app_folder):
            raise RuntimeError(f"未生成 Windows 目录: {app_folder}")
        prune_unused_qml_dirs(app_folder)
        if os.path.isfile(usage_md):
            shutil.copy2(usage_md, os.path.join(app_folder, "使用说明.md"))

        out_zip = os.path.join(release_dir, f"BYD-RCC-Dashboard-Simulator-{version}-Windows-x64.zip")
        create_zip_windows(app_folder, out_zip)
        print(f"✅ Windows x64 发行包构建完成: {out_zip} ({os.path.getsize(out_zip)/1024/1024:.1f} MB)")
        return out_zip

    else:
        raise RuntimeError(f"不支持的打包系统: {sys_name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", default="", help="目标架构 (arm64 / x86_64 / x64)")
    parser.add_argument("--version", default=DEFAULT_VERSION, help="发版版本号 (默认 v1.0)")
    args = parser.parse_args()
    build(target_arch=args.arch, version=args.version)
