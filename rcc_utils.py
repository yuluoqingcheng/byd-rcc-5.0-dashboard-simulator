# -*- coding: utf-8 -*-
"""
BYD 仪表 RCC 目录识别与官方 Qt QResource 内存挂载辅助模块
安全设计准则：
- 仅提供纯内存直读预览（通过 Qt 官方 QResource.registerResource 挂载 .rcc）与 QML 源码目录预览；
- 严禁包含任何 .rcc 解包、提取或导出源码功能，保护固件资源知识产权。
"""

import os
import sys
import shutil
import subprocess
from PySide6.QtCore import QDir


SKIN_DISPLAY_NAMES = {
    "qml_dynasty": "🚘 王朝标准版 (Dynasty 1920×720)",
    "qml_dynasty_special": "✨ 王朝异形/特别版 (Dynasty Special)",
    "qml_ocean": "🌊 海洋标准版 (Ocean 1920×720)",
    "qml_ocean_special": "🐬 海洋异形/特别版 (Ocean Special)",
    "qml_denza": "💎 腾势标准版 (Denza)",
    "qml_tengshi": "💎 腾势版 (Tengshi)",
    "qml_fcb": "🐆 方程豹版 (FangChengBao)",
    "qml_fangchengbao": "🐆 方程豹版 (FangChengBao)",
    "qml_leopard": "🐆 方程豹版 (Leopard)",
    "qml_yangwang": "👑 仰望版 (YangWang)",
}


def find_qt_rcc_compiler() -> str:
    """查找随包附带或系统 PySide6 内置的官方 Qt rcc 资源编译器（仅用于 QML->RCC 正向编译）"""
    exe_names = ("rcc.exe", "rcc") if sys.platform == "win32" else ("rcc",)
    candidates = []

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        for base in (meipass, exe_dir, os.path.join(exe_dir, "..", "Resources")):
            if not base:
                continue
            for nm in exe_names:
                candidates.extend([
                    os.path.join(base, nm),
                    os.path.join(base, "PySide6", nm),
                    os.path.join(base, "PySide6", "Qt", "libexec", nm),
                ])

    try:
        import PySide6
        p_base = os.path.dirname(PySide6.__file__)
        for nm in exe_names:
            candidates.extend([
                os.path.join(p_base, "Qt", "libexec", nm),
                os.path.join(p_base, nm),
            ])
    except Exception:
        pass

    for nm in exe_names:
        w = shutil.which(nm)
        if w:
            candidates.append(w)

    for c in candidates:
        if c and os.path.isfile(c):
            return os.path.abspath(c)

    raise RuntimeError("未找到 Qt 官方 rcc 编译组件")


def run_qt_rcc_compile(qrc_path: str, out_rcc_path: str):
    """调用官方 Qt rcc 工具将 .qrc 编译为临时无压缩 .rcc（Windows 下静默无黑框）"""
    rcc_bin = find_qt_rcc_compiler()
    kwargs = {"capture_output": True, "text": True}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    res = subprocess.run(
        [rcc_bin, "-binary", "--no-compress", "-o", out_rcc_path, qrc_path],
        **kwargs,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Qt rcc 编译失败: {res.stderr.strip()}")


def _looks_like_direct_qml_module(folder: str) -> bool:
    if not os.path.isdir(folder):
        return False
    try:
        entries = set(os.listdir(folder))
    except OSError:
        return False
    if "platform_qml" in entries or "platform_images" in entries or "qml_adas_common" in entries:
        return True
    for e in entries:
        if (e.startswith("qml_") or e.startswith("img_")) and os.path.isdir(os.path.join(folder, e)):
            return True
    return False


def resolve_rcc_workspace(selected_dir: str):
    """
    智能解析用户选择的目录（仅预览，绝不解包 .rcc！），返回:
      (ok: bool, mode: str, watch_root: str, items: list[str], note_msg: str)
    其中 mode:
      - "rcc_binary": items 为目录下所有 .rcc 二进制文件路径列表（直接通过 QResource 内存挂载预览）
      - "qml_source": items 为 QML 源码模块目录列表
    """
    if not selected_dir or not os.path.isdir(selected_dir):
        return False, "", "", [], "目录不存在"

    selected_dir = os.path.abspath(selected_dir)
    ignore_dirs = {"__pycache__", ".git", ".idea", ".vscode"}

    # 优先检查：目录下是否直接包含 .rcc 二进制包（或下属 rcc/ 子目录包含 .rcc 文件）
    rcc_files = []
    for search_dir in [selected_dir, os.path.join(selected_dir, "rcc")]:
        if os.path.isdir(search_dir):
            for fn in sorted(os.listdir(search_dir)):
                if fn.lower().endswith(".rcc") and os.path.isfile(os.path.join(search_dir, fn)):
                    rcc_files.append(os.path.abspath(os.path.join(search_dir, fn)))
            if rcc_files:
                watch_dir = os.path.dirname(rcc_files[0])
                return (
                    True,
                    "rcc_binary",
                    watch_dir,
                    rcc_files,
                    f"🔒 已纯内存直读挂载 {len(rcc_files)} 个 .rcc 固件包 (安全预览模式): {watch_dir}",
                )

    # 情况 2：用户选中了已有的单个 QML 源码子模块，自动关联同级模块
    if _looks_like_direct_qml_module(selected_dir):
        parent_dir = os.path.dirname(selected_dir)
        if parent_dir and os.path.isdir(parent_dir):
            qml_siblings = [
                d for d in sorted(os.listdir(parent_dir))
                if not d.startswith(".") and d not in ignore_dirs
                and os.path.isdir(os.path.join(parent_dir, d))
                and _looks_like_direct_qml_module(os.path.join(parent_dir, d))
            ]
            if len(qml_siblings) >= 2:
                all_sibling_mods = [
                    os.path.join(parent_dir, d)
                    for d in sorted(os.listdir(parent_dir))
                    if not d.startswith(".") and d not in ignore_dirs
                    and os.path.isdir(os.path.join(parent_dir, d))
                ]
                return (
                    True,
                    "qml_source",
                    parent_dir,
                    all_sibling_mods,
                    f"💡 检测到子模块，已自动关联上级完整工程目录 ({len(all_sibling_mods)} 个模块): {parent_dir}",
                )
        return True, "qml_source", selected_dir, [selected_dir], f"✅ 已加载单层 QML 源码目录: {selected_dir}"

    # 情况 3：多模块 QML 源码总目录
    has_qml_submod = False
    all_sub_dirs = []
    for d in sorted(os.listdir(selected_dir)):
        if d.startswith(".") or d in ignore_dirs:
            continue
        full_d = os.path.join(selected_dir, d)
        if os.path.isdir(full_d):
            all_sub_dirs.append(full_d)
            if _looks_like_direct_qml_module(full_d):
                has_qml_submod = True
    if has_qml_submod and all_sub_dirs:
        return (
            True,
            "qml_source",
            selected_dir,
            all_sub_dirs,
            f"✅ 已加载 QML 工程目录 ({len(all_sub_dirs)} 个子模块): {selected_dir}",
        )

    # 再向下扫描一层查找 .rcc 文件（例如用户直接选了刷机包解压后的根目录）
    for root, _, files in os.walk(selected_dir):
        rel_depth = os.path.relpath(root, selected_dir).count(os.sep)
        if rel_depth > 2:
            continue
        found = [os.path.abspath(os.path.join(root, fn)) for fn in sorted(files) if fn.lower().endswith(".rcc")]
        if found:
            return (
                True,
                "rcc_binary",
                root,
                found,
                f"🔒 已纯内存直读挂载 {len(found)} 个 .rcc 固件包 (安全预览模式): {root}",
            )

    return (
        False,
        "",
        "",
        [],
        "⚠️ 所选目录中未找到有效的 .rcc 仪表资源文件（如 cluster_newui_*.rcc）或工程目录！",
    )


def discover_skins_from_qrc():
    """直接从当前已挂载到内存的 Qt qrc:/ 虚拟根目录自动探测可用皮肤入口与 imports 路径"""
    root_dir = QDir(":/")
    entries = root_dir.entryList(QDir.Dirs | QDir.NoDotAndDotDot)
    skin_dirs = []
    import_paths = ["qrc:/platform_qml/imports", "qrc:/"]

    for entry in sorted(entries):
        if entry in ("qt", "qt-project.org", "common"):
            continue
        if QDir(f":/{entry}/imports").exists():
            imp_qrc = f"qrc:/{entry}/imports"
            if imp_qrc not in import_paths:
                import_paths.insert(-1, imp_qrc)
        if QDir(f":/{entry}").exists("cluster.qml"):
            skin_dirs.append(entry)

    priority = ["qml_dynasty", "qml_ocean", "qml_dynasty_special", "qml_ocean_special", "qml_denza", "qml_tengshi"]
    skin_dirs.sort(key=lambda s: (priority.index(s) if s in priority else 99, s))

    skins = []
    for s in skin_dirs:
        label = SKIN_DISPLAY_NAMES.get(s, f"🎨 仪表皮肤 ({s})")
        skins.append((label, f"qrc:/{s}/cluster.qml"))

    return skins, import_paths
