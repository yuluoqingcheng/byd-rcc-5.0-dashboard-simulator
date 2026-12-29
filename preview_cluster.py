#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BYD DiLink 5.0 / 5.1 仪表 RCC 1:1 实时仿真模拟器 v1.0 (跨平台通用版: Windows / macOS Apple Silicon / macOS Intel)
作者: 雨落倾城

核心特性：
1. 支持任意用户自由选择自己的【RCC 所在目录】（支持 .rcc 固件包纯内存直读安全预览，绝不解包落地；同时兼容开发者 QML 工程目录）
2. 支持任意用户自由选择自己的【Web 控制 HTML 页面】（内置 HTTP:8699 静态托管 + POST /ws + GET /cmd + WS:8698 双协议联动）
3. 1:1 实车 1920×720 全元素还原：方位、时间、温度、10种驾驶模式、全套常驻灯 + 43路轮巡故障灯真实调度器、
   左9张行车卡片、右4张菜单卡片、底栏电油续航与总里程ODO、智驾3D场景与壁纸/镜头/小蓝灯、本地 WS 配置持久化记忆。
"""

import os
import re
import sys
import time

# 兼容 Windows --windowed 无控制台模式 (sys.stdout is None) 及非 UTF-8 编码页
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
import json
import hashlib
import tempfile
import mimetypes
import threading
import webbrowser
from datetime import datetime
from urllib.parse import urlparse, parse_qs, unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QDockWidget, QWidget,
    QLabel, QPushButton, QComboBox, QToolBar, QPlainTextEdit,
    QSplitter, QFileDialog, QMessageBox
)
from PySide6.QtQuick import QQuickView
from PySide6.QtQuick3D import QQuick3DGeometry
from PySide6.QtCore import (
    Qt, QUrl, QResource, QObject, Property, Signal, Slot,
    QPointF, QTimer, QFileSystemWatcher, QStandardPaths,
    QAbstractListModel, QModelIndex, QMetaObject, qInstallMessageHandler
)
from PySide6.QtQml import qmlRegisterSingletonInstance, qmlRegisterType
from PySide6.QtGui import QKeySequence, QShortcut, QColor
from PySide6.QtWebSockets import QWebSocketServer
from PySide6.QtNetwork import QHostAddress

from xml.sax.saxutils import escape as xml_escape
from builtin_byd_schema import BUILTIN_TRANSLATE_KEYS
from rcc_utils import (
    run_qt_rcc_compile,
    resolve_rcc_workspace,
    discover_skins_from_qrc,
)
from mock_datasource import build_mock_datasource_class
from control_panel import ControlPanel
from sr_simulator import (
    CustomLineGeometry,
    SrTargetRenderModel,
    SrNewLineModel,
    SrAdasDataSource,
    SrTrafficSimulator,
    SrProjectionSimulator,
    build_sr_target_item_list,
)

APP_VERSION = "v2.3"


def get_app_data_dir() -> str:
    """获取跨平台可写应用配置目录 (兼容 Windows / macOS .app 沙盒外只读目录运行)"""
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".byd_rcc_simulator")
    os.makedirs(base, exist_ok=True)
    return base


def get_runtime_base_dir() -> str:
    """获取程序所在外部目录（用于检测同级默认工程目录）"""
    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        # 若在 macOS .app/Contents/MacOS/xxx 内，向上退到 .app 所在文件夹
        if ".app/Contents/MacOS" in exe_path.replace("\\", "/"):
            p = exe_path
            for _ in range(4):
                p = os.path.dirname(p)
            return p
        return os.path.dirname(exe_path)
    return os.path.dirname(os.path.abspath(__file__))


# =============================================================================
# 0. 用户工作区配置持久化 (记忆用户选择的 RCC 目录、HTML 路径与上次皮肤)
# =============================================================================

class AppWorkspaceSettings:
    def __init__(self, json_path: str):
        self.json_path = json_path
        self.rcc_dir = ""
        self.html_path = ""
        self.last_skin = ""
        self.load()

    def load(self):
        if os.path.isfile(self.json_path):
            try:
                with open(self.json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self.rcc_dir = data.get("rcc_dir", "") or ""
                    self.html_path = data.get("html_path", "") or ""
                    self.last_skin = data.get("last_skin", "") or ""
            except Exception:
                pass

        # 若尚未配置或已失效，尝试智能探测相邻默认目录（方便本地开发开箱即用，外部用户无此目录则保持空等待选择）
        base_dir = get_runtime_base_dir()
        parent_dir = os.path.abspath(os.path.join(base_dir, ".."))

        if not (self.rcc_dir and os.path.isdir(self.rcc_dir)):
            self.rcc_dir = ""
            for cand in [
                os.path.join(parent_dir, "4.雨落倾城RCC代码（编辑文件夹）"),
                os.path.join(base_dir, "RCC"),
                os.path.join(base_dir, "rcc"),
            ]:
                if os.path.isdir(cand):
                    ok, _, _, _, _ = resolve_rcc_workspace(cand)
                    if ok:
                        self.rcc_dir = os.path.abspath(cand)
                        break

        if not (self.html_path and os.path.isfile(self.html_path)):
            self.html_path = ""
            html_dir_cand = os.path.join(parent_dir, "5.仪表控制页面")
            if os.path.isdir(html_dir_cand):
                preferred = os.path.join(html_dir_cand, "261101雨落倾城仪表控制.html")
                if os.path.isfile(preferred):
                    self.html_path = os.path.abspath(preferred)
                else:
                    for fn in sorted(os.listdir(html_dir_cand)):
                        if fn.lower().endswith((".html", ".htm")):
                            self.html_path = os.path.abspath(os.path.join(html_dir_cand, fn))
                            break

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.json_path), exist_ok=True)
            with open(self.json_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "rcc_dir": self.rcc_dir,
                        "html_path": self.html_path,
                        "last_skin": self.last_skin,
                        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception as e:
            print(f"[Settings] 保存失败: {e}")


# =============================================================================
# 1. QtQuick3D 几何体与真实 6 槽位轮巡告警灯调度器 (WarningLightScheduler)
# =============================================================================

class ZebraGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(QPointF, notify=changed)
    def centerPoint(self): return QPointF(0.0, 0.0)
    @Property(int, notify=changed)
    def zebraId(self): return 0
    @zebraId.setter
    def zebraId(self, v): pass


class ParkingSpaceGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(QPointF, notify=changed)
    def centerPoint(self): return QPointF(0.0, 0.0)
    @Property(float, notify=changed)
    def distanceX(self): return 2.5
    @Property(float, notify=changed)
    def distanceY(self): return 5.0
    @Property(float, notify=changed)
    def angle(self): return 0.0
    @Property(int, notify=changed)
    def parkingId(self): return 0
    @parkingId.setter
    def parkingId(self, v): pass
    @Slot("QVariant", "QVariant")
    def refreshPoint(self, p1=None, p2=None): pass


class PackingAvailableIconGeometry(QQuick3DGeometry):
    changed = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self._w = 1.0
        self._h = 1.0
    @Property(float, notify=changed)
    def widthVal(self): return self._w
    @widthVal.setter
    def widthVal(self, v): self._w = v; self.changed.emit()
    @Property(float, notify=changed)
    def heightVal(self): return self._h
    @heightVal.setter
    def heightVal(self, v): self._h = v; self.changed.emit()


class PackingSelectedIconGeometry(PackingAvailableIconGeometry):
    pass


class LaneChangeLeaderLaneGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(float, notify=changed)
    def leaderLaneWidth(self): return 3.5
    @leaderLaneWidth.setter
    def leaderLaneWidth(self, v): pass
    @Property("QVariant", notify=changed)
    def leaderLanePoints(self): return []
    @leaderLanePoints.setter
    def leaderLanePoints(self, v): pass
    @Property(float, notify=changed)
    def maxYLimit(self): return 100.0
    @maxYLimit.setter
    def maxYLimit(self, v): pass
    @Property(float, notify=changed)
    def maxY(self): return 100.0
    @Property(float, notify=changed)
    def minY(self): return 0.0


class LaneChangeRectGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(QPointF, notify=changed)
    def centerPoint(self): return QPointF(0.0, 0.0)
    @Property(float, notify=changed)
    def distanceX(self): return 2.5
    @Property(float, notify=changed)
    def distanceY(self): return 5.0
    @Property(int, notify=changed)
    def laneChangeRectId(self): return 0
    @laneChangeRectId.setter
    def laneChangeRectId(self, v): pass


class LaneChangeBackgroundGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(float, notify=changed)
    def startY(self): return 0.0
    @Property(float, notify=changed)
    def endY(self): return 100.0
    @Property(int, notify=changed)
    def warningId(self): return 0
    @warningId.setter
    def warningId(self, v): pass


class RadarLineRectGeometry(QQuick3DGeometry):
    widthValChanged = Signal()
    heightValChanged = Signal()
    changed = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self._w = 1.0
        self._h = 1.0
    @Property(float, notify=widthValChanged)
    def widthVal(self): return self._w
    @widthVal.setter
    def widthVal(self, v):
        if self._w != v:
            self._w = v
            self.widthValChanged.emit()
    @Property(float, notify=heightValChanged)
    def heightVal(self): return self._h
    @heightVal.setter
    def heightVal(self, v):
        if self._h != v:
            self._h = v
            self.heightValChanged.emit()
    @Property(QPointF, notify=changed)
    def centerPoint(self): return QPointF(0.0, 0.0)
    @Property(float, notify=changed)
    def distanceX(self): return 2.5
    @Property(float, notify=changed)
    def distanceY(self): return 5.0
    @Property(float, notify=changed)
    def angle(self): return 0.0


class TargetShadowGeometry(QQuick3DGeometry):
    changed = Signal()
    @Property(int, notify=changed)
    def targetId(self): return 0
    @targetId.setter
    def targetId(self, v): pass


class WarningLightScheduler(QObject):
    lightPutOut = Signal(int)
    lightUp = Signal(int, int)
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lights = []
        self._active_ids = []
        self._carousel_idx = 0
        self._sync_pending = False

        self._carousel_timer = QTimer(self)
        self._carousel_timer.setInterval(1500)
        self._carousel_timer.timeout.connect(self._on_carousel_tick)

    @Property(int, constant=True)
    def maxPosition(self):
        return 6

    @Property("QVariant", notify=changed)
    def lights(self):
        return self._lights

    @lights.setter
    def lights(self, v):
        self._lights = v
        self.changed.emit()
        self._schedule_rebalance()

    @Slot(int)
    @Slot(int, int)
    def show(self, sched_id, area=0):
        sid = int(sched_id)
        if sid <= 0:
            return
        if sid not in self._active_ids:
            self._active_ids.append(sid)
            self._schedule_rebalance()

    @Slot(int)
    @Slot(int, int)
    def hide(self, sched_id, area=0):
        sid = int(sched_id)
        if sid in self._active_ids:
            self._active_ids.remove(sid)
            try:
                self.lightPutOut.emit(sid)
            except RuntimeError:
                pass
            self._schedule_rebalance()

    def _schedule_rebalance(self):
        if not self._sync_pending:
            self._sync_pending = True
            QTimer.singleShot(0, self._rebalance)

    def _rebalance(self):
        self._sync_pending = False
        try:
            for idx, sid in enumerate(self._active_ids[:5]):
                self.lightUp.emit(sid, idx + 1)

            if len(self._active_ids) == 6:
                self._carousel_timer.stop()
                self.lightUp.emit(self._active_ids[5], 6)
            elif len(self._active_ids) > 6:
                overflow = self._active_ids[5:]
                self._carousel_idx = self._carousel_idx % len(overflow)
                for sid in overflow:
                    self.lightPutOut.emit(sid)
                self.lightUp.emit(overflow[self._carousel_idx], 6)
                if not self._carousel_timer.isActive():
                    self._carousel_timer.start()
            else:
                self._carousel_timer.stop()
        except RuntimeError:
            pass

    def _on_carousel_tick(self):
        if len(self._active_ids) <= 6:
            self._carousel_timer.stop()
            return
        overflow = self._active_ids[5:]
        self._carousel_idx = (self._carousel_idx + 1) % len(overflow)
        try:
            self.lightUp.emit(overflow[self._carousel_idx], 6)
        except RuntimeError:
            pass


class HighPreciseTimer(QObject):
    triggered = Signal()
    changed = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.triggered.emit)
        self._interval = 40
        self._repeat = True
        self._running = False

    @Property(int, notify=changed)
    def interval(self): return self._interval
    @interval.setter
    def interval(self, v):
        self._interval = v
        self._timer.setInterval(max(16, int(v)))
        self.changed.emit()

    @Property(bool, notify=changed)
    def repeat(self): return self._repeat
    @repeat.setter
    def repeat(self, v):
        self._repeat = v
        self._timer.setSingleShot(not v)
        self.changed.emit()

    @Property(bool, notify=changed)
    def running(self): return self._running
    @running.setter
    def running(self, v):
        self._running = v
        if v:
            self._timer.start()
        else:
            self._timer.stop()
        self.changed.emit()

    @Slot()
    def start(self): self.running = True
    @Slot()
    def stop(self): self.running = False


# =============================================================================
# 2. 原厂级中文词典 TranslateStr / SaveSettings / CarBodyResource / CanvasBridge
# =============================================================================

ZH_TRANSLATIONS = {
    "alwyasDisplay_N_Str": "北",
    "alwyasDisplay_S_Str": "南",
    "alwyasDisplay_E_Str": "东",
    "alwyasDisplay_W_Str": "西",
    "alwyasDisplay_NE_Str": "东北",
    "alwyasDisplay_NW_Str": "西北",
    "alwyasDisplay_SE_Str": "东南",
    "alwyasDisplay_SW_Str": "西南",
    "alwyasDisplay_amStr": "上午",
    "alwyasDisplay_pmStr": "下午",
    "alwyasDisplay_totalOdoStr": "总里程",
    "alwyasDisplay_odo1Str": "里程1",
    "alwyasDisplay_odo2Str": "里程2",
    "alwyasDisplay_odoHevStr": "HEV里程",
    "alwyasDisplay_odoEvStr": "EV里程",
    "driveInfo_recent50EnergyConsumeStr": "最近50公里平均能耗",
    "driveInfo_recent50EnergyConsumeMileStr": "最近50英里平均能耗",
    "driveInfo_recent50PowerConsumeStr": "最近50公里平均电耗",
    "driveInfo_recent50PowerMileConsumeStr": "最近50英里平均电耗",
    "driveInfo_accAvgEnergyConsumeStr": "累计平均能耗",
    "driveInfo_accAvgPowerConsumeStr": "累计平均电耗",
    "driveInfo_instantFuelConsumeStr": "瞬时油耗",
    "driveInfo_fuelConsumeStr": "累计燃油消耗",
    "driveInfo_externalChargeStr": "外接充电量",
    "driveInfo_tipLongPressStr": "长按",
    "driveInfo_tipClearStr": "清零",
    "driveInfo_tireBusrtStr": "快速漏气",
    "driveInfo_tireSignalStr": "信号异常",
    "menu_okStr": "确认键",
    "menu_right_roller": "右滚轮",
    "adasTimeGapOcean": "时距",
    "mediaInfoStr_noMusic": "暂无音乐播放",
    "mediaInfoStr_noRadio": "暂无电台播放",
    "menu_closeNaviStr": "导航已关闭",
    "menu_mapTipStr": "请在中控屏开启导航",
    "menu_simpleNviTipStr": "正在获取导航路线...",
    "navi_now": "现在",
    "journey_kmStr": "公里",
    "journey_mStr": "米",
    "dayInfoToday": "今天",
    "dayInfoTomorrow": "明天",
    "dayInfoDayAfterTomorrow": "后天",
    "dayInfoMonday": "周一",
    "dayInfoTuesday": "周二",
    "dayInfoWednesday": "周三",
    "dayInfoThursday": "周四",
    "dayInfoFriday": "周五",
    "dayInfoSaturday": "周六",
    "dayInfoSunday": "周日",
    "menu_speedReminderPageStr": "超速提醒",
    "menu_right_roller_edit": "按右滚轮编辑",
    "menu_right_roller_ok": "按右滚轮确认",
    "speedLimitSettingClose": "已关闭",
    "menu_colseStr": "关闭",
    "menu_accelerationTimerPageStr": "百公里加速计时器",
    "menu_sport_right_roller": "切换至运动模式开启",
    "acceleration_timelog_best": "最佳成绩",
    "acceleration_timelog_current": "本次成绩",
    "acceleration_timelog_last": "上次成绩",
    "acceleration_timelog_speed": "0-100km/h",
    "carInfo_this_trip": "本次行程",
    "carInfo_miles_travelled": "行驶里程",
    "carInfo_miles_travelled_unit_1": "km",
    "carInfo_miles_travelled_unit_2": "miles",
    "carInfo_travel_time": "行驶时间",
    "carInfo_travel_time_hour": "小时",
    "carInfo_travel_time_minutes": "分钟",
    "journey_electricityComsumeStr": "平均电耗",
    "journey_fuelComsumeStr": "平均油耗",
    "carInfo_safety_power": "安全电量",
    "carInfo_charging_power": "充电功率",
    "carInfo_charging_power_unit0": "kW",
    "carInfo_charging_power_unit1": "HP",
    "carInfo_charging_continue_miles": "纯电续航",
    "carInfo_charging_estimated_filling_time_1": "预计充满剩余",
    "carInfo_estimated_filling_time": "预计充满时间",
    "carInfo_charging_hour": "小时",
    "carInfo_charging_minute": "分钟",
    "carInfo_charging_fast": "直流快充中",
    "carInfo_charging_super_fast": "双枪超充中",
    "carInfo_charging_interface_index_2": "正在充电",
    "carInfo_charging_please_wait": "正在连接充电桩，请稍候...",
    "carInfo_discharge_power": "放电功率",
    "carInfo_electricity_discharged": "已放出的电量",
    "carInfo_remaining_discharge_time": "预计可放电时长",
    "planToUseCarTitle": "预约用车",
    "itacPower": "功率",
    # 右侧 261 / 油电口盖 / 充电枪 / 车窗天窗 / 钥匙 / 通讯异常 / 蓝牙电话弹窗文案
    "warningInfoStr_0x234": "胎温异常，请检查轮胎",
    "warningInfoStr_0x238": "动力电池电量过低，请及时充电",
    "warningInfoStr_cumError": "通讯异常，请检查车辆系统",
    "warningInfoStr_0x165": "距离下次保养还有 500 公里",
    "warningInfoStr_0x166": "距离下次保养还有 7 天",
    "warningInfoStr_0x167": "已到保养周期，请尽快前往保养",
    "warningInfoStr_0x198": "EV 模式已到保养里程，请尽快保养",
    "warningInfoStr_0x19A": "HEV 发动机已到保养里程，请尽快保养",
    "warningInfoStr_0x228": "请定期前往服务店进行车辆保养",
    "warningInfoStr_0x162": "请检查加油口盖是否拧紧",
    "warningInfoStr_0xDE": "油箱口盖已打开",
    "warningInfoStr_0xDF": "油箱口盖已解锁",
    "warningInfoStr_0xE0": "油箱泄压中，请稍候",
    "warningInfoStr_0xE1": "油箱泄压完成，请加油",
    "warningInfoStr_0x77": "燃油量低，请及时加油",
    "warningInfoStr_0x9D": "油箱状态异常，请检查加油口盖",
    "warningInfoStr_0x5F": "充电口盖未关闭，请及时关闭",
    "warningInfoStr_0x60": "请检查充电口盖或充电连接",
    "warningInfoStr_0xC0": "充电枪已连接，请拔枪后行驶",
    "warningInfoStr_0xB6": "请拔下充电枪后启动车辆",
    "warningInfoStr_0xB7": "请拔下充电枪后挂 D 挡行驶",
    "warningInfoStr_0x169": "外接充电连接中",
    "warningInfoStr_0x16E": "充电枪电子锁闭锁失败，请重新插枪",
    "warningInfoStr_0xA9": "充电接口故障，请检查车外充电设备",
    "warningInfoStr_0xAA": "车外充电设备异常，请检查",
    "warningInfoStr_0x231": "充电接地异常，请检查供电线路",
    "warningInfoStr_0xC3": "天窗未关闭",
    "warningInfoStr_0xC4": "车窗未关闭",
    "warningInfoStr_0x7A": "未检测到智能钥匙，请确认钥匙在车内",
    "warningInfoStr_0x7B": "智能钥匙电量低，请及时更换电池",
    "warningInfoStr_0x7C": "请将智能钥匙靠近感应区启动车辆",
    "warningInfoStr_0xD8": "机油油位过低，请及时检查补充",
    "bt_inthecall_str": "正在呼叫...",
    "bt_inActive_str": "通话中",
    "bt_endcall_str": "通话结束",
    "bt_answer_str": "接听",
    "bt_hangup_str": "挂断",
    "bt_redial_str": "重拨",
    # 中央/左侧非 261 弹窗（旧版 + 新版 ACC/ICC/NOA 激活退出 / 24宋Pro 脱手 / 变道 / 序列帧 / DMS / 驾驶模式切换）
    "none261InfoStr_0x1": "请立即接管方向盘",
    "none261InfoStr_0x2": "前方碰撞预警，请注意车距",
    "none261InfoStr_0x3": "AEB 自动紧急制动触发",
    "none261InfoStr_0x4": "请轻扶方向盘",
    "none261InfoStr_0x5": "智能领航已退出，请接管车辆",
    "none261InfoStr_0x6": "请立即握紧方向盘接管车辆",
    "none261InfoStr_0x7": "手离方向盘过久，领航即将退出",
    "none261InfoStr_0x8": "前车已起步，请注意行车",
    "none261InfoStr_0x9": "请系好主驾驶安全带",
    "none261InfoStr_0x2B": "检测到重度疲劳驾驶，请尽快停车休息",
    "none261InfoStr_0x2C": "检测到疲劳驾驶，请注意休息",
    "none261InfoStr_0x2D": "请专注前方路况，切勿分心",
    "none261InfoStr_0x2E": "请勿长时间低头看手机",
    "none261InfoStr_0x2F": "请勿在驾驶中吸烟",
    "none261InfoStr_0x30": "请勿在驾驶中接打电话",
    "none261InfoStr_0x91": "人脸识别中，请正视前方",
    "none261InfoStr_0x92": "人脸识别失败，请重试",
    "none261InfoStr_0x93": "人脸识别成功，已切换专属配置",
    "none261InfoStr_0x94": "摄像头被遮挡，DMS 暂不可用",
    "none261InfoStr_0xB2": "检测到轻度疲劳，请注意休息",
    "none261InfoStr_New_1": "自适应巡航已激活，请控制方向盘",
    "none261InfoStr_New_2": "自适应巡航已激活，请控制方向盘",
    "none261InfoStr_New_3": "已退出至手动驾驶",
    "none261InfoStr_New_4": "智能领航已激活",
    "none261InfoStr_New_5": "智能领航已激活",
    "none261InfoStr_New_6": "请立即接管方向盘",
    "none261InfoStr_New_7": "智能领航暂不可用",
    "none261InfoStr_New_8": "高快领航已激活",
    "none261InfoStr_New_9": "高快领航已降级为智能领航",
    "none261InfoStr_New_10": "已退出至手动驾驶",
    "none261InfoStr_New_14": "当前条件不满足，领航无法激活",
    "none261InfoStr_New_19": "智能领航降级为自适应巡航，请控制方向盘",
    "none261InfoStr_New_21": "车速超出范围，巡航无法激活",
    "none261InfoStr_New_22": "请系好安全带后再激活巡航",
    "none261InfoStr_New_25": "巡航已取消",
    "none261InfoStr_New_26": "已退出至手动驾驶，请接管车辆",
    "none261InfoStr_New_30": "请随时准备接管车辆",
    "none261InfoStr_New_36": "前方弯道，自动减速中",
    "none261InfoStr_New_300": "正在向左变道",
    "none261InfoStr_New_301": "正在向右变道",
    "none261InfoStr_New_302": "变道已取消",
    "none261InfoStr_New_306": "前方碰撞预警，请注意车距",
    "none261InfoStr_New_307": "请轻扶方向盘",
    "none261InfoStr_New_311": "车道偏离预警，请注意修正方向",
    "none261InfoStr_New_318": "紧急车道保持已触发",
    "none261InfoStr_New_320": "请制动！",
    "none261InfoStr_New_321": "紧急制动中...",
    "none261InfoStr_New_323": "拨杆变道已开启",
    "none261InfoStr_New_324": "目标车道有车，暂无法变道",
    "none261InfoStr_New_325": "请立即握紧方向盘接管车辆",
    "none261InfoStr_New_434": "前方 %1 米高快领航即将退出，请准备接管",
    "none261InfoStr_New_435": "前方 %1 米进入匝道，请注意接管",
    "none261InfoStr_New_444": "前方 %1 米施工路段，请准备接管",
    "none261InfoStr_New_445": "前方 %1 米收费站，请准备接管",
    "none261InfoStr_New_446": "前方 %1 米隧道，请注意驾驶",
    "none261InfoStr_New_447": "前方 %1 米导航即将结束，请接管",
    "none261InfoStr_New_1001": "低速紧急制动中...",
    "none261InfoStr_New_1301": "智能泊车辅助运行中...",
    "none261InfoStr_New_3031": "前车已起步，请踩油门或拨杆恢复巡航",
    "none261InfoStr_New_3038": "已退出至手动驾驶，请接管方向盘",
    "none261InfoStr_New_3040": "前车已起步",
    "none261InfoStr_New_3053": "智能领航已退出，请立即接管方向盘",
    "none261InfoStr_New_3055": "自适应巡航已退出，请接管车辆",
    "none261InfoStr_New_4062": "请轻扶方向盘",
    "none261InfoStr_New_4063": "请轻扶方向盘",
    "none261InfoStr_New_4064": "请立即握紧方向盘！",
    "none261InfoStr_New_4065": "请立即接管方向盘！",
    "none261InfoStr_New_4066": "手离方向盘过久，领航即将退出！",
    "none261InfoStr_New_4067": "检测到手握方向盘，领航恢复正常",
    "none261InfoStr_New_4068": "智能领航已降级，请接管车辆",
    "modeEco": "ECO",
    "modeNormal": "NORMAL",
    "modeSport": "SPORT",
    "modeSnow": "雪地",
    "modeSand": "沙地",
    "modeMud": "泥地",
    # 充电 / 超充 / 预约充电 / 外放电进阶文案
    "carInfo_charging_fast": "极速充电中",
    "carInfo_charging_super_fast": "双枪超级闪充中",
    "carInfo_charging_interface_index_2": "充电连接中...",
    "carInfo_charging_interface_index_3_0": "充电中",
    "carInfo_charging_interface_index_3_1": "直流快充中",
    "carInfo_charging_interface_index_4": "充电已完成",
    "carInfo_charging_interface_index_5": "充电已暂停",
    "carInfo_charging_interface_index_6": "预计开始充电时间",
    "carInfo_charging_interface_index_7_2": "预约充电等待中",
    "carInfo_charging_interface_index_7_3": "预约充电等待中",
    "carInfo_charging_month": "月",
    "carInfo_charging_day": "日",
    "carInfo_car_use_time_day_1": "今日",
    "carInfo_car_use_time_day_2": "明日",
    "carInfo_charging_projected_countdown_display_1": "充电计划更新中",
    "carInfo_charging_please_wait": "请稍候...",
    "carInfo_charging_projected_countdown_display_tips_2": "已开启智能预约充电，到点将自动启动",
    "carInfo_charging_projected_countdown_display_tips_3": "已开启智能预约充电，到点将自动启动",
    "carInfo_charging_warm_tips_2_pure_lectricity": "电池温度偏低，正在智能预热中",
    "carInfo_charging_warm_tips_2_hybrid": "电池温度偏低，正在智能预热中",
    "carInfo_charging_warm_tips_3_pure_lectricity": "电池温度偏高，已开启冷却保护",
    "carInfo_charging_warm_tips_3_hybrid": "电池温度偏高，已开启冷却保护",
    "carInfo_charging_warm_tips_4": "充电桩功率受限，充电速度较慢",
    "carInfo_charging_pause_warm_tips_1": "已通过 App / 中控暂停充电",
    "carInfo_charging_pause_warm_tips_2": "电池温度异常，充电已自动暂停",
    "carInfo_safety_power": "安全电量",
    "carInfo_charging_power_unit0": "kW",
    "carInfo_charging_power_unit1": "HP",
    "carInfo_discharge_temperature_interface_index_1": "对外放电连接中...",
    "carInfo_discharge_temperature_interface_index_2": "对外放电中",
    "carInfo_discharge_temperature_interface_index_3": "对外放电已结束",
    "carInfo_discharge_temperature_interface_index_4": "对外放电失败",
    "carInfo_discharge_temperature_interface_index_5": "对外放电已暂停",
    # 加速计时器文案
    "acceleration_timelog_speed": "测试时速",
    "acceleration_timelog_best": "历史最佳",
    "acceleration_timelog_last": "上次记录",
    "acceleration_timelog_current": "本次成绩",
    "accelerationTip_0x1": "请在安全封闭路段测试，踩下油门自动开始计时",
    "accelerationTip_0x2": "请先将车辆完全刹停至 0 km/h",
    "accelerationTip_0x3": "请挂入 D 挡准备起步",
    "accelerationTip_0x4": "电量偏低，动力输出受限",
    "accelerationTip_0x5": "计时已中断，请重新开始",
    "accelerationTip_0x6": "请切换至 SPORT 运动模式获取最佳成绩",
    "accelerationTip_0x7": "弹射起步就绪，松开刹车即可出发",
}


def build_mock_translate_instance(extra_rcc_root: str = ""):
    all_keys = set(ZH_TRANSLATIONS.keys()) | set(BUILTIN_TRANSLATE_KEYS)
    if extra_rcc_root and os.path.isdir(extra_rcc_root):
        tr_re = re.compile(r"TranslateStr\.([A-Za-z0-9_]+)")
        for r, _, files in os.walk(extra_rcc_root):
            for fn in files:
                if fn.endswith((".qml", ".js")):
                    try:
                        with open(os.path.join(r, fn), "r", encoding="utf-8", errors="ignore") as f:
                            all_keys.update(tr_re.findall(f.read()))
                    except OSError:
                        pass

    attrs = {"changed": Signal()}
    for k in sorted(all_keys):
        if k in ("changed", "objectName", "destroyed", "objectNameChanged"):
            continue
        if k in ZH_TRANSLATIONS:
            val = ZH_TRANSLATIONS[k]
        elif "warm_tips" in k.lower():
            val = "祝您行车平安"
        elif "maintain" in k.lower() or "maintenance" in k.lower():
            val = "车辆已进入保养周期"
        elif k.startswith("warningInfoStr_"):
            val = f"261 报警提示 ({k.split('_')[-1]})"
        elif k.startswith("none261InfoStr_New_"):
            val = f"中央智驾提示 (New {k.split('_')[-1]})"
        elif k.startswith("none261InfoStr_"):
            val = f"中央提示 ({k.split('_')[-1]})"
        else:
            val = "%1"

        def _make_tr_getter(v):
            return lambda self: v

        attrs[k] = Property(str, _make_tr_getter(val), notify=attrs["changed"])

    cls = type("MockTranslateStr", (QObject,), attrs)
    return cls()


class MockImageValidator(QObject):
    @Slot(str, result=bool)
    def exist(self, p): return False
    @Slot(str, result=bool)
    def valid(self, p): return False


class MockCarBodyResource(QObject):
    """提供比亚迪原生 CarBodyResource 2D 车模贴图路径（行程总结/ITAC/APA/车门状态等）"""
    changed = Signal()

    def __init__(self, slug="sa5h_dm"):
        super().__init__()
        self._slug = slug

    def set_car_slug(self, slug):
        if slug and slug != self._slug:
            self._slug = slug
            self.changed.emit()

    @Property(bool, notify=changed)
    def isDynasty(self):
        return True

    @Property(str, notify=changed)
    def carBodyThisTrip(self):
        return f"qrc:/img_dynasty_carbody/carInfo/this_trip/trip_car_{self._slug}.png"

    @Property(str, notify=changed)
    def carBodyItac(self):
        return f"qrc:/img_dynasty_carbody/itac/car_{self._slug}.png"

    @Property(str, notify=changed)
    def carBodyApaFront(self):
        return f"qrc:/img_dynasty_carbody/apa/carFront_{self._slug}.png"

    @Property(str, notify=changed)
    def carBodyApaRear(self):
        return f"qrc:/img_dynasty_carbody/apa/carRear_{self._slug}.png"

    @Property(str, notify=changed)
    def carBodySelfCar(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/selfcar.png"

    @Property(str, notify=changed)
    def carBodyRearFogBeamLight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/rearFogBeamLight.png"

    @Property(str, notify=changed)
    def carBodyDippedbeamLight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/dippedbeamLight.png"

    @Property(str, notify=changed)
    def carBodyHighbeamLight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/highbeamLight.png"

    @Property(str, notify=changed)
    def carBodyPositionlight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/positionlight.png"

    @Property(str, notify=changed)
    def carBodyTaillightLeft(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/taillightLeft.png"

    @Property(str, notify=changed)
    def carBodyTaillightRight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/taillightRight.png"

    @Property(str, notify=changed)
    def carBodyBrakeBeamLight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/brakeBeamLight.png"

    @Property(str, notify=changed)
    def carBodyBackCarBeamLight(self):
        return f"qrc:/img_dynasty_carbody/adas/selfCar/{self._slug}/backCarBeamLight.png"

    @Property(str, notify=changed)
    def warningInfoStr_off_0xC3_img(self):
        return f"qrc:/img_dynasty_carbody/popup/popupOff/0xC3_{self._slug}.png"

    @Property(str, notify=changed)
    def warningInfoStr_off_0xC4_img(self):
        return f"qrc:/img_dynasty_carbody/popup/popupOff/0xC4_{self._slug}.png"

    @Property(str, notify=changed)
    def warningInfoStr_off_0x13F_img(self):
        return f"qrc:/img_dynasty_carbody/carInfo/carState/{self._slug}"


class MockSaveSettings(QObject):
    rootFirstLevelMenuIndexChanged = Signal()
    rootSecondLevelMenuIndexChanged = Signal()
    rootSettingInfoCurrentIndexChanged = Signal()
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._idx1 = 0
        self._idx2 = 0
        self._setting_idx = 0

    @Property(int, constant=True)
    def firstLevelMenuCountOceanSeries(self):
        return 5

    @Property(int, notify=rootFirstLevelMenuIndexChanged)
    def rootFirstLevelMenuIndex(self):
        return self._idx1

    @rootFirstLevelMenuIndex.setter
    def rootFirstLevelMenuIndex(self, val):
        v = int(val) % 5
        if self._idx1 != v:
            self._idx1 = v
            self.rootFirstLevelMenuIndexChanged.emit()
            self.changed.emit()

    @Property(int, notify=rootSecondLevelMenuIndexChanged)
    def rootSecondLevelMenuIndex(self):
        return self._idx2

    @rootSecondLevelMenuIndex.setter
    def rootSecondLevelMenuIndex(self, val):
        if self._idx2 != val:
            self._idx2 = val
            self.rootSecondLevelMenuIndexChanged.emit()
            self.changed.emit()

    @Property(int, notify=rootSettingInfoCurrentIndexChanged)
    def rootSettingInfoCurrentIndex(self):
        return self._setting_idx

    @rootSettingInfoCurrentIndex.setter
    def rootSettingInfoCurrentIndex(self, val):
        if self._setting_idx != val:
            self._setting_idx = val
            self.rootSettingInfoCurrentIndexChanged.emit()
            self.changed.emit()

    @Slot(str, "QVariant")
    def saveValue(self, key, val):
        if key == "firstLevelMenuIndex":
            self.rootFirstLevelMenuIndex = int(val)


class MockEmptyModel(QAbstractListModel):
    changed = Signal()
    @Property(int, notify=changed)
    def count(self): return 0
    @Slot(int, result="QVariant")
    def get(self, idx): return {}
    def rowCount(self, parent=QModelIndex()):
        return 0
    def data(self, index, role=Qt.DisplayRole):
        return None


class MockAdasDataSource(QObject):
    changed = Signal()
    @Property(int, notify=changed)
    def adasScene(self): return 1
    @Property(int, notify=changed)
    def speed(self): return 68
    @Slot()
    def startTimeOutTimer(self): pass
    def __getattr__(self, name): return 0


class SimUiBridge(QObject):
    """供 QML 欢迎引导页直接调起目录选择与 HTML 选择对话框"""
    pickRccRequested = Signal()
    pickHtmlRequested = Signal()
    openHtmlRequested = Signal()

    @Slot()
    def pickRccDir(self):
        self.pickRccRequested.emit()

    @Slot()
    def pickHtmlFile(self):
        self.pickHtmlRequested.emit()

    @Slot()
    def openHtmlConsole(self):
        self.openHtmlRequested.emit()


# =============================================================================
# 3. WebSocket(:8698) + HTTP(:8699) 双协议桥接网关 (兼容任意自定义 Web 控制 HTML)
# =============================================================================

HTML_TO_QML_KEY_ALIASES = {
    "车模雷达": "雷达开关",
    "icc小蓝灯": "icc蓝灯",
    "导航模式": "导航轮换",
    "外车道线模式": "车道线类型模式",
    "外车道线位置": "车道线宽度模式",
    "盲区警告": "盲区车模",
    "盲区模型位置Y": "盲区车模Y",
    "盲区触发后视镜": "左盲区电子后视镜",
    "后视镜挖孔X": "左后视镜挖孔X",
    "后视镜挖孔Y": "左后视镜挖孔Y",
    "后视镜挖孔宽": "左后视镜挖孔宽度",
    "后视镜挖孔高": "左后视镜挖孔高度",
    "后视镜挖孔圆角": "左后视镜挖孔圆角",
    "右后视镜挖孔宽": "右后视镜挖孔宽度",
    "右后视镜挖孔高": "右后视镜挖孔高度",
}

TRANSIENT_WS_KEYS = {"左侧轮换", "instrument_sr"}


def normalize_html_ws_payload(raw_obj: dict):
    if not isinstance(raw_obj, dict):
        return []
    if raw_obj.get("type") == "trafficLight":
        return [json.dumps(raw_obj, ensure_ascii=False)]

    messages = []
    for k, v in raw_obj.items():
        mapped_key = HTML_TO_QML_KEY_ALIASES.get(k, k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            mapped_val = str(v)
        else:
            mapped_val = v
        messages.append(json.dumps({mapped_key: mapped_val}, ensure_ascii=False))
    return messages


class PersistentWsConfigStore(QObject):
    """本地持久化保存 Web 控制台下发的所有 WS / CMD 配置，热重载与重启后自动按序回放"""
    countChanged = Signal(int)

    def __init__(self, json_path, parent=None):
        super().__init__(parent)
        self.json_path = json_path
        self.ws_items = {}
        self.cmd_items = {}
        self.load()

    def load(self):
        if not os.path.exists(self.json_path):
            return
        try:
            with open(self.json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                ordered_ws = data.get("ws_ordered", [])
                if isinstance(ordered_ws, list):
                    self.ws_items = {k: v for k, v in ordered_ws}
                elif isinstance(data.get("ws"), dict):
                    self.ws_items = dict(data["ws"])
                if isinstance(data.get("cmd"), dict):
                    self.cmd_items = dict(data["cmd"])
        except Exception as e:
            print(f"[WS Config] 读取本地配置失败: {e}")

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.json_path), exist_ok=True)
            payload = {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "ws_ordered": list(self.ws_items.items()),
                "cmd": self.cmd_items,
            }
            with open(self.json_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WS Config] 写入本地配置失败: {e}")
        self.countChanged.emit(self.total_count())

    def total_count(self):
        return len(self.ws_items) + len(self.cmd_items)

    def record_raw_ws(self, raw_obj: dict):
        if not isinstance(raw_obj, dict):
            return
        if raw_obj.get("type") == "trafficLight":
            return
        if "重置仪表配置" in raw_obj or "恢复默认设置" in raw_obj:
            self.clear()
            return

        changed = False
        for k, v in raw_obj.items():
            mapped_key = HTML_TO_QML_KEY_ALIASES.get(k, k)
            if mapped_key in TRANSIENT_WS_KEYS:
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                mapped_val = str(v)
            else:
                mapped_val = v
            self.ws_items.pop(mapped_key, None)
            self.ws_items[mapped_key] = mapped_val
            changed = True

        if changed:
            self.save()

    def record_cmd(self, key: str, val: str):
        self.cmd_items[key] = str(val)
        self.save()

    def clear(self):
        self.ws_items.clear()
        self.cmd_items.clear()
        if os.path.exists(self.json_path):
            try:
                os.remove(self.json_path)
            except OSError:
                pass
        self.countChanged.emit(0)

    def get_replay_messages(self):
        return [json.dumps({k: v}, ensure_ascii=False) for k, v in self.ws_items.items()]


class LocalWsBridge(QObject):
    clientCountChanged = Signal(int)
    clientConnectedSignal = Signal(object)
    externalJsonSignal = Signal(object)
    messageLogged = Signal(str)

    def __init__(self, port=8698, parent=None):
        super().__init__(parent)
        self.port = port
        self.clients = []
        self.server = QWebSocketServer("BYDClusterSimBridge", QWebSocketServer.NonSecureMode, self)
        self.server.newConnection.connect(lambda: self._on_new_connection(self.server))
        v4_ok = self.server.listen(QHostAddress.LocalHost, port)

        # 同时监听 IPv6 环回 ::1，解决 macOS 下 QML 访问 ws://localhost:8698 优先解析为 ::1 导致连不上的问题
        self.server_v6 = QWebSocketServer("BYDClusterSimBridgeV6", QWebSocketServer.NonSecureMode, self)
        self.server_v6.newConnection.connect(lambda: self._on_new_connection(self.server_v6))
        v6_ok = self.server_v6.listen(QHostAddress.LocalHostIPv6, port)

        self.started = bool(v4_ok or v6_ok)

    def _on_new_connection(self, srv=None):
        target_srv = srv if srv is not None else self.server
        sock = target_srv.nextPendingConnection()
        if not sock:
            return
        self.clients.append(sock)
        sock.textMessageReceived.connect(lambda msg, s=sock: self._on_msg(s, msg))
        sock.disconnected.connect(lambda s=sock: self._on_disconnected(s))
        self.clientCountChanged.emit(len(self.clients))
        self.messageLogged.emit(f"[WS:8698] 客户端已连接 (共 {len(self.clients)} 个)")
        self.clientConnectedSignal.emit(sock)

    def _on_msg(self, sender, msg):
        # 兼容部分用户的 Web HTML 直接连接 ws://127.0.0.1:8698 发送 JSON 指令
        forwarded = [msg]
        try:
            obj = json.loads(msg)
            if isinstance(obj, dict):
                self.externalJsonSignal.emit(obj)
                norm = normalize_html_ws_payload(obj)
                if norm:
                    forwarded = norm
        except Exception:
            pass

        for c in list(self.clients):
            if c is not sender:
                for m in forwarded:
                    try:
                        c.sendTextMessage(m)
                    except Exception:
                        pass

    def _on_disconnected(self, sock):
        if sock in self.clients:
            self.clients.remove(sock)
        try:
            sock.deleteLater()
            self.clientCountChanged.emit(len(self.clients))
        except RuntimeError:
            pass

    @Slot(str)
    def broadcast_all(self, msg):
        for c in list(self.clients):
            try:
                c.sendTextMessage(msg)
            except Exception:
                pass


FALLBACK_GATEWAY_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>BYD 仪表模拟器 Web 网关已就绪</title>
<style>
  body { background:#0b0f17; color:#e2e8f0; font-family:-apple-system,"Microsoft YaHei",sans-serif;
         display:flex; align-items:center; justify-content:center; height:100vh; margin:0; }
  .card { background:#151c28; border:1px solid #2d3b52; border-radius:14px; padding:32px 40px; max-width:560px; box-shadow:0 12px 40px rgba(0,0,0,.5); }
  h2 { margin-top:0; color:#60a5fa; }
  code { background:#0f172a; color:#38bdf8; padding:2px 6px; border-radius:4px; }
  .row { display:flex; gap:8px; margin-top:16px; }
  input { flex:1; background:#0f172a; color:#fff; border:1px solid #334155; border-radius:6px; padding:8px 12px; }
  button { background:#2563eb; color:#fff; border:none; border-radius:6px; padding:8px 16px; cursor:pointer; font-weight:bold; }
  button:hover { background:#1d4ed8; }
</style>
</head>
<body>
  <div class="card">
    <h2>🟢 BYD 仪表模拟器网关在线 (HTTP:8699 + WS:8698)</h2>
    <p>当前尚未绑定自定义控制 HTML 文件。请在模拟器顶部工具栏点击 <b>「🌐 选择控制HTML」</b> 选择您的仪表控制网页，刷新本页即可直接显示！</p>
    <p>同时，您也可以直接双击本地任意 HTML 文件（支持 <code>http://127.0.0.1:8699/ws</code> 或 <code>ws://127.0.0.1:8698</code>），所有指令均已自动跨域放行。</p>
    <div class="row">
      <input id="payload" value='{"浅色壁纸":"002"}' />
      <button onclick="sendTest()">发送测试 JSON</button>
    </div>
    <p id="res" style="color:#34d399;font-size:13px;margin-bottom:0;"></p>
  </div>
  <script>
    async function sendTest() {
      const txt = document.getElementById('payload').value;
      const r = await fetch('/ws', {method:'POST', headers:{'Content-Type':'application/json'}, body:txt});
      document.getElementById('res').textContent = '已发送: ' + txt + ' -> HTTP ' + r.status;
    }
  </script>
</body>
</html>
"""


class LocalHttp8699Gateway(QObject):
    """
    监听 http://127.0.0.1:8699：
    - GET  /           -> 托管用户选择的任意控制 HTML（及其同目录静态资源 css/js/img）
    - POST /ws         -> 接收网页控制台 JSON 指令，转换并转发至 ws://127.0.0.1:8698
    - GET  /cmd?...    -> 接收如 ?仪表车模=327 等底层系统属性指令
    """
    wsForwardSignal = Signal(str)
    cmdReceivedSignal = Signal(str, str)
    rawJsonReceivedSignal = Signal(object)
    logSignal = Signal(str)

    def __init__(self, html_path="", port=8699, parent=None):
        super().__init__(parent)
        self.html_path = html_path or ""
        self.port = port
        self.httpd = None
        self.started = False
        self._start_server()

    def set_html_path(self, new_path: str):
        self.html_path = os.path.abspath(new_path) if new_path else ""

    def _start_server(self):
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send_cors(self, code=200, content_type="application/json; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def do_OPTIONS(self):
                self._send_cors(200)

            def do_GET(self):
                parsed = urlparse(self.path)
                req_path = unquote(parsed.path)

                if req_path == "/cmd":
                    qs = parse_qs(parsed.query)
                    for k, vals in qs.items():
                        if vals:
                            gateway.cmdReceivedSignal.emit(k, vals[0])
                    self._send_cors(200)
                    self.wfile.write(b'{"ok":true}')
                    return

                if req_path in ("/", "/index.html"):
                    if gateway.html_path and os.path.isfile(gateway.html_path):
                        try:
                            with open(gateway.html_path, "rb") as f:
                                body = f.read()
                            self._send_cors(200, "text/html; charset=utf-8")
                            self.wfile.write(body)
                            return
                        except OSError:
                            pass
                    self._send_cors(200, "text/html; charset=utf-8")
                    self.wfile.write(FALLBACK_GATEWAY_HTML.encode("utf-8"))
                    return

                # 支持多文件型 HTML 控制台加载同目录下的相对静态资源 (css / js / png / svg / woff2 等)
                if gateway.html_path and os.path.isfile(gateway.html_path):
                    html_dir = os.path.abspath(os.path.dirname(gateway.html_path))
                    cand = os.path.abspath(os.path.join(html_dir, req_path.lstrip("/")))
                    try:
                        if os.path.commonpath([html_dir, cand]) == html_dir and os.path.isfile(cand):
                            ctype, _ = mimetypes.guess_type(cand)
                            with open(cand, "rb") as f:
                                data = f.read()
                            self._send_cors(200, ctype or "application/octet-stream")
                            self.wfile.write(data)
                            return
                    except Exception:
                        pass

                self._send_cors(200)
                self.wfile.write(b'{"status":"BYD Cluster Sim 8699 Gateway Ready"}')

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length).decode("utf-8", errors="ignore") if length > 0 else "{}"
                try:
                    obj = json.loads(raw)
                    gateway.rawJsonReceivedSignal.emit(obj)
                    msgs = normalize_html_ws_payload(obj)
                    for m in msgs:
                        gateway.wsForwardSignal.emit(m)
                    short = raw[:100] + ("..." if len(raw) > 100 else "")
                    gateway.logSignal.emit(f"🌐 [网页控制台->仪表] {short}")
                    self._send_cors(200)
                    self.wfile.write(b'{"ok":true}')
                except Exception as e:
                    gateway.logSignal.emit(f"⚠️ [8699网关解析错误] {e}")
                    self._send_cors(400)
                    self.wfile.write(b'{"ok":false}')

        try:
            ThreadingHTTPServer.allow_reuse_address = True
            self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
            t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            t.start()
            self.started = True
        except OSError as e:
            self.started = False
            print(f"[8699 Gateway] 端口占用或启动失败: {e}")

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
            except Exception:
                pass


# =============================================================================
# 4. 安全双模式 RCC 内存挂载引擎 (支持 .rcc 纯内存直读预览 + QML 工程热重载，绝不解包)
# =============================================================================

class DualLayerRccEngine:
    CODE_EXTS = (".qml", ".js", ".vert", ".frag", ".qsb")

    def __init__(self):
        self.base_cache_dir = os.path.join(tempfile.gettempdir(), "byd_rcc_sim_cache_v1")
        os.makedirs(self.base_cache_dir, exist_ok=True)
        self.mode = ""          # "rcc_binary" 或 "qml_source"
        self.watch_root = ""
        self.items = []         # rcc_binary 模式下为 .rcc 文件列表；qml_source 模式下为模块目录列表
        self.mounted_rccs = []
        self.assets_rcc = ""
        self.assets_sig = ""
        self.code_rcc = ""
        self.bridge_rcc = os.path.join(self.base_cache_dir, "singleton_bridge_v2.rcc")

    def _ensure_singleton_bridge_rcc(self):
        if os.path.isfile(self.bridge_rcc):
            return
        bridge_dir = os.path.join(self.base_cache_dir, "bridge_tmp_v2")
        os.makedirs(bridge_dir, exist_ok=True)
        qmldir_file = os.path.join(bridge_dir, "qmldir")
        with open(qmldir_file, "w", encoding="utf-8") as f:
            # 仅桥接 PopupSource，绝不覆盖 Dynasty / DynastySpecial 皮肤自带的 ImageSource 与 Constants
            f.write(
                "singleton PopupSource 1.0 qrc:/platform_qml/common/PopupSource.qml\n"
            )
        qrc_file = os.path.join(bridge_dir, "bridge.qrc")
        with open(qrc_file, "w", encoding="utf-8") as f:
            f.write(
                '<RCC><qresource prefix="/common/singleton">'
                f'<file alias="qmldir">{xml_escape(qmldir_file)}</file>'
                '</qresource></RCC>'
            )
        run_qt_rcc_compile(qrc_file, self.bridge_rcc)

    def set_workspace(self, mode: str, watch_root: str, items: list):
        self.unregister_all()
        self.mode = mode
        self.watch_root = os.path.abspath(watch_root)
        self.items = [os.path.abspath(x) for x in items]
        ws_hash = hashlib.md5(f"{mode}:{self.watch_root}".encode("utf-8")).hexdigest()[:10]
        ws_cache = os.path.join(self.base_cache_dir, f"ws_{ws_hash}")
        os.makedirs(ws_cache, exist_ok=True)
        self.assets_rcc = os.path.join(ws_cache, "assets_static.rcc")
        self.assets_sig = os.path.join(ws_cache, "assets_static.sig")
        self.code_rcc = os.path.join(ws_cache, "qml_code.rcc")

    def has_workspace(self) -> bool:
        return bool(self.items)

    def unregister_all(self):
        for rcc_p in self.mounted_rccs:
            QResource.unregisterResource(rcc_p)
        self.mounted_rccs.clear()
        if self.assets_rcc:
            QResource.unregisterResource(self.assets_rcc)
        if self.code_rcc:
            QResource.unregisterResource(self.code_rcc)
        if os.path.isfile(self.bridge_rcc):
            QResource.unregisterResource(self.bridge_rcc)

    def _write_qrc(self, qrc_path: str, file_pairs: list):
        lines = ["<RCC>", '  <qresource prefix="/">']
        for alias, full in file_pairs:
            lines.append(f'    <file alias="{xml_escape(alias)}">{xml_escape(full)}</file>')
        lines.extend(["  </qresource>", "</RCC>"])
        with open(qrc_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def _collect_files(self):
        asset_files = []
        code_files = []
        seen_assets = set()
        seen_code = set()
        for mod_dir in self.items:
            if not os.path.isdir(mod_dir):
                continue
            for root, _, fnames in os.walk(mod_dir):
                for fn in sorted(fnames):
                    if fn == ".DS_Store" or fn.endswith(".qrc"):
                        continue
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, mod_dir).replace(os.sep, "/")
                    if fn.endswith(self.CODE_EXTS) or fn == "qmldir":
                        if rel not in seen_code:
                            seen_code.add(rel)
                            code_files.append((rel, full))
                    else:
                        if rel not in seen_assets:
                            seen_assets.add(rel)
                            asset_files.append((rel, full))
        return asset_files, code_files

    def ensure_static_assets(self, force_rebuild=False):
        if not self.items:
            return 0.0, False
        if self.mode == "rcc_binary":
            # 二进制 .rcc 模式下无需构建静态层，全部由 rebuild_code_layer 纯内存直读挂载
            return 0.0, False

        t0 = time.time()
        asset_files, _ = self._collect_files()
        h = hashlib.md5()
        for rel, full in asset_files:
            try:
                st = os.stat(full)
                h.update(f"{rel}:{st.st_size}:{int(st.st_mtime)}\n".encode("utf-8"))
            except OSError:
                pass
        sig = h.hexdigest()

        need_build = force_rebuild or not os.path.exists(self.assets_rcc)
        if not need_build and os.path.exists(self.assets_sig):
            try:
                with open(self.assets_sig, "r", encoding="utf-8") as f:
                    if f.read().strip() != sig:
                        need_build = True
            except OSError:
                need_build = True
        elif not os.path.exists(self.assets_sig):
            need_build = True

        if need_build:
            QResource.unregisterResource(self.assets_rcc)
            qrc_path = os.path.join(os.path.dirname(self.assets_rcc), "assets_static.qrc")
            self._write_qrc(qrc_path, asset_files)
            run_qt_rcc_compile(qrc_path, self.assets_rcc)
            with open(self.assets_sig, "w", encoding="utf-8") as f:
                f.write(sig)

        QResource.unregisterResource(self.assets_rcc)
        QResource.registerResource(self.assets_rcc)
        return (time.time() - t0) * 1000.0, need_build

    def rebuild_code_layer(self):
        if not self.items:
            return False, "尚未选择 RCC 目录", 0.0
        t0 = time.time()
        try:
            if self.mode == "rcc_binary":
                # 纯内存直读挂载所有 .rcc 二进制包（绝不解包落地任何文件！）
                for rcc_p in list(self.mounted_rccs):
                    QResource.unregisterResource(rcc_p)
                self.mounted_rccs.clear()

                # 重新扫描目录中最新的 .rcc 文件列表以支持替换热刷新
                cur_rccs = [
                    os.path.abspath(os.path.join(self.watch_root, fn))
                    for fn in sorted(os.listdir(self.watch_root))
                    if fn.lower().endswith(".rcc") and os.path.isfile(os.path.join(self.watch_root, fn))
                ] or self.items

                for rcc_p in cur_rccs:
                    if QResource.registerResource(rcc_p):
                        self.mounted_rccs.append(rcc_p)

                if not self.mounted_rccs:
                    return False, "未成功挂载任何有效的 .rcc 文件", (time.time() - t0) * 1000.0

                self._ensure_singleton_bridge_rcc()
                QResource.unregisterResource(self.bridge_rcc)
                QResource.registerResource(self.bridge_rcc)
                return True, "", (time.time() - t0) * 1000.0

            # qml_source 模式：调用官方 Qt rcc 编译内存代码层
            _, code_files = self._collect_files()
            ws_cache = os.path.dirname(self.code_rcc)
            qmldir_path = os.path.join(ws_cache, "common_singleton_qmldir")
            with open(qmldir_path, "w", encoding="utf-8") as f:
                # 仅桥接 PopupSource，绝不覆盖 Dynasty / DynastySpecial 皮肤自带的 ImageSource 与 Constants
                f.write(
                    "singleton PopupSource 1.0 PopupSource.qml\n"
                )

            platform_qml_dir = ""
            for mod_dir in self.items:
                cand = os.path.join(mod_dir, "platform_qml")
                if os.path.isdir(cand):
                    platform_qml_dir = cand
                    break

            all_pairs = list(code_files)
            if platform_qml_dir:
                extra = [
                    ("common/singleton/qmldir", qmldir_path),
                    ("common/singleton/PopupSource.qml", os.path.join(platform_qml_dir, "common/PopupSource.qml")),
                ]
                for alias, full in extra:
                    if os.path.isfile(full):
                        all_pairs.append((alias, full))

            qrc_path = os.path.join(ws_cache, "qml_code.qrc")
            self._write_qrc(qrc_path, all_pairs)
            QResource.unregisterResource(self.code_rcc)
            run_qt_rcc_compile(qrc_path, self.code_rcc)
            ok = QResource.registerResource(self.code_rcc)
            if not ok:
                return False, "QResource 注册代码层失败", (time.time() - t0) * 1000.0
            return True, "", (time.time() - t0) * 1000.0
        except Exception as e:
            return False, str(e), (time.time() - t0) * 1000.0


# =============================================================================
# 5. 1920×720 等比自适应画布容器
# =============================================================================

class AspectRatioCanvas(QWidget):
    def __init__(self, quick_view, parent=None):
        super().__init__(parent)
        self.quick_view = quick_view
        self.setStyleSheet("background-color: #06080c;")
        self.container = QWidget.createWindowContainer(quick_view, self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = self.width()
        h = self.height()
        target_ratio = 1920.0 / 720.0
        if w / max(1, h) > target_ratio:
            ch = h
            cw = int(ch * target_ratio)
        else:
            cw = w
            ch = int(cw / target_ratio)
        x = (w - cw) // 2
        y = (h - ch) // 2
        self.container.setGeometry(x, y, cw, ch)


# =============================================================================
# 6. 主窗口
# =============================================================================

class ClusterPreviewWindow(QMainWindow):
    logSignal = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.app_data_dir = get_app_data_dir()
        self.settings = AppWorkspaceSettings(os.path.join(self.app_data_dir, "app_settings.json"))
        self.ws_config_path = os.path.join(self.app_data_dir, "sim_ws_config.json")
        self.ws_store = PersistentWsConfigStore(self.ws_config_path, self)

        self.setWindowTitle(f"🚘 BYD DiLink 5.0 / 5.1 仪表 RCC 实时仿真模拟器 {APP_VERSION} — by 雨落倾城")
        self.resize(1680, 880)
        self.setStyleSheet("QMainWindow { background-color: #0d1015; color: #e2e8f0; }")

        # 构建包含内置 786+ 属性及用户当前 RCC 目录属性的虚拟数据源
        ds_cls = build_mock_datasource_class(self.settings.rcc_dir)
        self.ds = ds_cls()
        self.save_settings = MockSaveSettings()
        self.translate_str = build_mock_translate_instance(self.settings.rcc_dir)
        self.carbody_res = MockCarBodyResource()
        self.image_validator = MockImageValidator()
        self.empty_model = MockEmptyModel()
        self.adas_ds = SrAdasDataSource(self)
        self.sr_render_model = SrTargetRenderModel(self)
        self.sr_line_model = SrNewLineModel(self)
        self.sr_target_item_list = build_sr_target_item_list()
        self.sr_sim = SrTrafficSimulator(self.ds, self.sr_render_model, self.sr_line_model, self)
        self.sr_proj_sim = SrProjectionSimulator(self.ds, self)
        self.ds.pluginMsgSent.connect(self.sr_proj_sim.on_plugin_msg_sent)
        self.sr_proj_sim.logMessage.connect(lambda m: self._append_log(m, False))
        self.sr_proj_sim.stateChanged.connect(self._sync_sr_projection_viewport)
        self.ui_bridge = SimUiBridge(self)
        self.ui_bridge.pickRccRequested.connect(self._choose_rcc_directory)
        self.ui_bridge.pickHtmlRequested.connect(lambda: self._choose_html_file(auto_open=False))
        self.ui_bridge.openHtmlRequested.connect(self._open_html_console)

        self.rcc_code_dir = self.settings.rcc_dir
        self.html_ctrl_path = self.settings.html_path
        self.current_qml_source = ""
        self.auto_reload_enabled = True
        self.show_grid = False
        self._registered_import_paths = set()

        self.rcc_engine = DualLayerRccEngine()
        self._wrapper_qml_path = os.path.join(self.rcc_engine.base_cache_dir, "SimViewportWrapperUniversal.qml")
        self._write_viewport_wrapper()

        # 启动 WS(:8698) + HTTP(:8699) 网页联动双网关
        self.ws_bridge = LocalWsBridge(8698, self)
        self.ws_bridge.clientCountChanged.connect(self._update_ws_badge)
        self.ws_bridge.clientConnectedSignal.connect(self._replay_saved_ws_to_client)
        self.ws_bridge.externalJsonSignal.connect(self._on_html_json_side_effects)
        self.ws_bridge.messageLogged.connect(lambda m: self._append_log(m, False))

        self.http_gateway = LocalHttp8699Gateway(self.html_ctrl_path, 8699, self)
        self.http_gateway.wsForwardSignal.connect(self.ws_bridge.broadcast_all)
        self.http_gateway.cmdReceivedSignal.connect(self._on_http_cmd)
        self.http_gateway.rawJsonReceivedSignal.connect(self._on_html_json_side_effects)
        self.http_gateway.logSignal.connect(lambda m: self._append_log(m, False))
        self.ws_store.countChanged.connect(self._update_ws_store_btn)

        self._register_qml_types(ds_cls)
        self._setup_toolbar()
        self._setup_ui()
        self._setup_shortcuts()
        self._setup_file_watcher()

        self.logSignal.connect(self._append_log)
        qInstallMessageHandler(self._qt_msg_handler)

        if "仪表车模" in self.ws_store.cmd_items:
            try:
                self.ds.set_value("carNameType", int(self.ws_store.cmd_items["仪表车模"]))
            except ValueError:
                pass

        self._refresh_path_badges()

        # 若已有默认或上次记忆的 RCC 目录，自动加载；否则显示欢迎引导页
        if self.rcc_code_dir and os.path.isdir(self.rcc_code_dir):
            self._apply_rcc_directory(self.rcc_code_dir, preferred_skin=self.settings.last_skin)
        else:
            self._show_welcome_screen()
            self._append_log(
                "👋 欢迎使用 BYD 仪表 RCC 模拟器！请点击上方【📂 选择RCC目录】（支持源码目录或 .rcc 文件夹）开始实时预览。",
                False,
            )

    def closeEvent(self, event):
        self.http_gateway.stop()
        super().closeEvent(event)

    # =========================================================================
    # 用户自定义选择 RCC 目录 & 选择 Web 控制 HTML
    # =========================================================================

    def _choose_rcc_directory(self):
        start_dir = self.rcc_code_dir if (self.rcc_code_dir and os.path.isdir(self.rcc_code_dir)) else os.path.expanduser("~")
        chosen = QFileDialog.getExistingDirectory(
            self,
            "选择 BYD 仪表 RCC 所在目录（存放 .rcc 文件的目录 或 QML 工程目录）",
            start_dir,
        )
        if not chosen:
            return
        self._apply_rcc_directory(chosen)

    def _apply_rcc_directory(self, folder_path: str, preferred_skin: str = "") -> bool:
        ok, mode, watch_root, items, note_msg = resolve_rcc_workspace(folder_path)
        if not ok:
            self._append_log(note_msg, True)
            QMessageBox.warning(
                self,
                "未识别到有效的 BYD 仪表 RCC 资源",
                f"{note_msg}\n\n"
                "请选择存放仪表 .rcc 固件文件的文件夹（例如包含 cluster_newui_platform_common.rcc、cluster_newui_dynasty.rcc 等），\n"
                "或您自己的 QML 开发工程目录。\n"
                "（注：本模拟器采用纯内存安全挂载技术，仅提供画面预览，不提供任何 .rcc 解包服务）",
            )
            self._show_welcome_screen()
            return False

        self.rcc_code_dir = os.path.abspath(folder_path)
        self.settings.rcc_dir = self.rcc_code_dir
        self.settings.save()

        if mode == "qml_source":
            self.translate_str = build_mock_translate_instance(watch_root)
            self.quick_view.engine().rootContext().setContextProperty("TranslateStr", self.translate_str)

        self.rcc_engine.set_workspace(mode, watch_root, items)
        asset_ms, rebuilt = self.rcc_engine.ensure_static_assets()
        code_ok, err, code_ms = self.rcc_engine.rebuild_code_layer()

        if not code_ok:
            self._append_log(f"❌ RCC 资源挂载失败:\n{err}", True)
            return False

        skins, import_paths = discover_skins_from_qrc()
        engine = self.quick_view.engine()
        for imp in import_paths:
            if imp not in self._registered_import_paths:
                engine.addImportPath(imp)
                self._registered_import_paths.add(imp)

        # 刷新顶部皮肤下拉框
        self.cb_view.blockSignals(True)
        self.cb_view.clear()
        if skins:
            for label, qrc_url in skins:
                self.cb_view.addItem(label, qrc_url)
        else:
            self.cb_view.addItem("🚘 默认王朝入口 (qrc:/qml_dynasty/cluster.qml)", "qrc:/qml_dynasty/cluster.qml")

        target_idx = 0
        if preferred_skin:
            for idx in range(self.cb_view.count()):
                if self.cb_view.itemData(idx) == preferred_skin:
                    target_idx = idx
                    break
        self.cb_view.setCurrentIndex(target_idx)
        self.cb_view.blockSignals(False)

        self._rewatch_directory(watch_root)
        self._refresh_path_badges()

        if mode == "rcc_binary":
            detail_line = f"   └─ 纯内存挂载耗时: {code_ms:.0f}ms | 识别到 {len(skins)} 套仪表皮肤"
        else:
            detail_line = f"   └─ 静态资源({'新建' if rebuilt else '缓存'}): {asset_ms:.0f}ms | QML构建: {code_ms:.0f}ms | 识别到 {len(skins)} 套仪表皮肤"

        self._append_log(f"{note_msg}\n{detail_line}", False)

        chosen_skin_url = self.cb_view.currentData()
        self.quick_view.engine().clearComponentCache()
        self.quick_view.setSource(QUrl())
        self.load_component(chosen_skin_url)
        return True

    def _choose_html_file(self, auto_open=True):
        start_dir = (
            os.path.dirname(self.html_ctrl_path)
            if (self.html_ctrl_path and os.path.isfile(self.html_ctrl_path))
            else (self.rcc_code_dir if self.rcc_code_dir else os.path.expanduser("~"))
        )
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "选择仪表 Web 控制 HTML 页面",
            start_dir,
            "HTML 网页文件 (*.html *.htm);;所有文件 (*)",
        )
        if not chosen:
            return
        self.html_ctrl_path = os.path.abspath(chosen)
        self.settings.html_path = self.html_ctrl_path
        self.settings.save()
        self.http_gateway.set_html_path(self.html_ctrl_path)
        self._refresh_path_badges()
        self._append_log(f"🌐 已切换 Web 控制 HTML 页面为: {self.html_ctrl_path}", False)
        if auto_open:
            self._open_html_console()

    def _refresh_path_badges(self):
        rcc_short = os.path.basename(self.rcc_code_dir.rstrip("/\\")) if self.rcc_code_dir else "未选择"
        html_short = os.path.basename(self.html_ctrl_path) if (self.html_ctrl_path and os.path.isfile(self.html_ctrl_path)) else "未选择"
        if hasattr(self, "btn_pick_rcc"):
            self.btn_pick_rcc.setText(f"📂 选择RCC目录 ({rcc_short})")
            self.btn_pick_rcc.setToolTip(
                f"当前 RCC 目录: {self.rcc_code_dir or '未选择'}\n点击可自由切换其他已解包源码目录或 .rcc 文件夹"
            )
        if hasattr(self, "btn_pick_html"):
            self.btn_pick_html.setText(f"🌐 选择控制HTML ({html_short})")
            self.btn_pick_html.setToolTip(
                f"当前绑定 Web 控制 HTML: {self.html_ctrl_path or '未选择'}\n点击可选择任意自己的仪表控制 .html 文件"
            )
        vp = self.quick_view.rootObject() if hasattr(self, "quick_view") else None
        if vp:
            vp.setProperty("currentRccPath", self.rcc_code_dir or "尚未选择 RCC 目录")
            vp.setProperty("currentHtmlPath", self.html_ctrl_path or "尚未选择（可选）")

    def _show_welcome_screen(self):
        if self.quick_view.source().isEmpty():
            self.quick_view.setSource(QUrl.fromLocalFile(self._wrapper_qml_path))
        vp = self.quick_view.rootObject()
        if vp:
            vp.setProperty("targetSource", "")
            vp.setProperty("currentRccPath", self.rcc_code_dir or "尚未选择 RCC 目录")
            vp.setProperty("currentHtmlPath", self.html_ctrl_path or "尚未选择（可选）")
        self.statusBar().showMessage("👋 请先点击顶部工具栏或画布中央的【📂 选择RCC目录】载入您的仪表资源")

    # =========================================================================
    # Web / WS 消息处理与本地配置自动回放
    # =========================================================================

    def _on_http_cmd(self, key, val):
        self.ws_store.record_cmd(key, val)
        if key == "仪表车模":
            try:
                self.ds.set_value("carNameType", int(val))
                self._append_log(f"🚘 [8699/cmd] 底层车型 ID 已切换并保存为: {val}", False)
            except ValueError:
                pass

    def _apply_wallpaper_day_night_sync(self, obj, silent=False):
        if "浅色壁纸" in obj or "自定义壁纸" in obj:
            if self.ds.get_value("adasScene") != 0:
                self.ds.set_value("adasScene", 0)
            if self.ds.get_value("dayNightMode") != 1:
                self.ds.set_value("dayNightMode", 1)
                if hasattr(self, "ctrl_panel"):
                    self.ctrl_panel.cb_day_night.blockSignals(True)
                    self.ctrl_panel.cb_day_night.setCurrentIndex(1)
                    self.ctrl_panel.cb_day_night.blockSignals(False)
                if not silent:
                    self._append_log("☀️ 已自动切换至【白天模式】以预览浅色壁纸", False)
        elif "深色壁纸" in obj or "自定义壁纸N" in obj:
            if self.ds.get_value("adasScene") != 0:
                self.ds.set_value("adasScene", 0)
            if self.ds.get_value("dayNightMode") != 2:
                self.ds.set_value("dayNightMode", 2)
                if hasattr(self, "ctrl_panel"):
                    self.ctrl_panel.cb_day_night.blockSignals(True)
                    self.ctrl_panel.cb_day_night.setCurrentIndex(0)
                    self.ctrl_panel.cb_day_night.blockSignals(False)
                if not silent:
                    self._append_log("🌙 已自动切换至【黑夜模式】以预览深色壁纸", False)

    def _on_html_json_side_effects(self, obj):
        if not isinstance(obj, dict):
            return
        self.ws_store.record_raw_ws(obj)
        self._apply_wallpaper_day_night_sync(obj, silent=False)

    @Slot(str)
    def _on_panel_ws_broadcast(self, raw_msg):
        try:
            obj = json.loads(raw_msg)
            if isinstance(obj, dict):
                self.ws_store.record_raw_ws(obj)
                self._apply_wallpaper_day_night_sync(obj, silent=True)
        except Exception:
            pass
        self.ws_bridge.broadcast_all(raw_msg)

    def _replay_saved_ws_to_client(self, sock):
        if self.ws_store.total_count() == 0:
            return

        if "仪表车模" in self.ws_store.cmd_items:
            try:
                self.ds.set_value("carNameType", int(self.ws_store.cmd_items["仪表车模"]))
            except ValueError:
                pass

        if self.ws_store.ws_items.get("壁纸模式") != "0":
            last_wp_key = None
            for k in self.ws_store.ws_items.keys():
                if k in ("浅色壁纸", "自定义壁纸", "深色壁纸", "自定义壁纸N"):
                    last_wp_key = k
            if last_wp_key:
                self._apply_wallpaper_day_night_sync({last_wp_key: "1"}, silent=True)

        msgs = self.ws_store.get_replay_messages()
        total = self.ws_store.total_count()

        def _do_replay():
            if sock not in self.ws_bridge.clients:
                return
            for m in msgs:
                try:
                    sock.sendTextMessage(m)
                except Exception:
                    pass
            self._append_log(f"💾 已自动恢复本地保存的 {total} 项 WS 配置", False)

        QTimer.singleShot(50, _do_replay)

    def _update_ws_store_btn(self, count):
        if hasattr(self, "btn_ws_store"):
            self.btn_ws_store.setText(f"💾 WS记忆:{count}项")

    def _clear_ws_store(self):
        self.ws_bridge.broadcast_all(json.dumps({"重置仪表配置": "1"}, ensure_ascii=False))
        self.ws_store.clear()
        self._append_log("🧹 已清空本地保存的 WS 配置并恢复默认", False)
        if self.current_qml_source:
            self.reload_qml()

    def _qt_msg_handler(self, msg_type, ctx, msg):
        if "Populating font family aliases" in msg or "targetName is not defined" in msg:
            return
        if "Error:" in msg or "SyntaxError" in msg:
            self.logSignal.emit(f"🔴 {msg}", True)
        elif "WebSocket message received" in msg or "WebSocket connected" in msg:
            self.logSignal.emit(f"🟢 {msg}", False)

    # =========================================================================
    # QML 类型注册、工具栏、主界面与热重载监控
    # =========================================================================

    def _register_qml_types(self, ds_cls):
        qmlRegisterType(CustomLineGeometry, "CustomLineGeometry", 1, 0, "CustomLineGeometry")
        qmlRegisterType(WarningLightScheduler, "com.byd.WarningLight", 1, 0, "WarningLightScheduler")
        qmlRegisterType(HighPreciseTimer, "com.byd.HighPreciseTimer", 1, 0, "HighPreciseTimer")
        for g in [
            ZebraGeometry, ParkingSpaceGeometry, PackingAvailableIconGeometry,
            PackingSelectedIconGeometry, LaneChangeLeaderLaneGeometry,
            LaneChangeRectGeometry, LaneChangeBackgroundGeometry,
            RadarLineRectGeometry, TargetShadowGeometry,
        ]:
            qmlRegisterType(g, "com.sr.geometry", 1, 0, g.__name__)
        qmlRegisterSingletonInstance(ds_cls, "com.byd.DataSource", 1, 0, "DataSource", self.ds)

    def _setup_toolbar(self):
        tb = QToolBar("主工具栏", self)
        tb.setMovable(False)
        tb.setStyleSheet("""
            QToolBar { background: #141820; border-bottom: 1px solid #262c36; spacing: 6px; padding: 4px 8px; }
            QPushButton { background: #222834; color: #e2e8f0; border: 1px solid #334155; border-radius: 5px; padding: 4px 9px; font-size: 12px; }
            QPushButton:hover { background: #2c3547; border-color: #60a5fa; }
            QPushButton:checked { background: #2563eb; border-color: #93c5fd; color: #fff; font-weight: bold; }
            QComboBox { background: #1e2430; color: #f1f5f9; border: 1px solid #334155; border-radius: 4px; padding: 4px 8px; min-width: 170px; }
            QLabel { color: #94a3b8; font-size: 12px; }
        """)
        self.addToolBar(Qt.TopToolBarArea, tb)

        self.btn_pick_rcc = QPushButton("📂 选择RCC目录")
        self.btn_pick_rcc.setStyleSheet("background: #1e3a8a; border-color: #3b82f6; color: #ffffff; font-weight: bold;")
        self.btn_pick_rcc.clicked.connect(self._choose_rcc_directory)
        tb.addWidget(self.btn_pick_rcc)

        self.cb_view = QComboBox()
        self.cb_view.addItem("等待加载 RCC 目录...", "")
        self.cb_view.currentIndexChanged.connect(self._on_skin_combo_changed)
        tb.addWidget(QLabel("皮肤:"))
        tb.addWidget(self.cb_view)

        self.btn_pick_html = QPushButton("🌐 选择控制HTML")
        self.btn_pick_html.setStyleSheet("background: #312e81; border-color: #818cf8; color: #ffffff; font-weight: bold;")
        self.btn_pick_html.clicked.connect(lambda: self._choose_html_file(auto_open=True))
        tb.addWidget(self.btn_pick_html)

        btn_html = QPushButton("🚀 打开网页控制台")
        btn_html.setStyleSheet("background: #1d4ed8; border-color: #60a5fa; color: #ffffff; font-weight: bold;")
        btn_html.clicked.connect(self._open_html_console)
        tb.addWidget(btn_html)

        btn_reload = QPushButton("⚡ 热重载 (F5)")
        btn_reload.clicked.connect(self.reload_qml)
        tb.addWidget(btn_reload)

        self.btn_auto_reload = QPushButton("🟢 自动热重载:开")
        self.btn_auto_reload.setCheckable(True)
        self.btn_auto_reload.setChecked(True)
        self.btn_auto_reload.toggled.connect(self._toggle_auto_reload)
        tb.addWidget(self.btn_auto_reload)

        self.btn_ws_store = QPushButton(f"💾 WS记忆:{self.ws_store.total_count()}项")
        self.btn_ws_store.setToolTip("所有网页 WS / 车型设置均自动持久化保存，热重载与重启后自动恢复；点击可一键清空重置")
        self.btn_ws_store.setStyleSheet("background: #064e3b; border-color: #10b981; color: #ecfdf5; font-weight: bold;")
        self.btn_ws_store.clicked.connect(self._clear_ws_store)
        tb.addWidget(self.btn_ws_store)

        self.btn_sr_quick = QPushButton("🛣️ SR车流:开")
        self.btn_sr_quick.setCheckable(True)
        self.btn_sr_quick.setChecked(True)
        self.btn_sr_quick.setToolTip("一键开关三车道 SR 周围车辆模拟（更多 6 大路况预设与单车摆放见右侧【🛣️SR车流/智驾】页）")
        self.btn_sr_quick.toggled.connect(self._on_toolbar_sr_toggled)
        tb.addWidget(self.btn_sr_quick)

        self.btn_grid = QPushButton("📐 标尺")
        self.btn_grid.setCheckable(True)
        self.btn_grid.toggled.connect(self._toggle_grid)
        tb.addWidget(self.btn_grid)

        btn_shot = QPushButton("📸 截图")
        btn_shot.clicked.connect(self._take_screenshot)
        tb.addWidget(btn_shot)

        btn_rebuild_assets = QPushButton("🖼️ 刷图片缓存")
        btn_rebuild_assets.clicked.connect(self._rebuild_assets_cache)
        tb.addWidget(btn_rebuild_assets)

        self.lb_ws = QLabel(
            f"8698/8699 {'🟢在线' if (self.ws_bridge.started and self.http_gateway.started) else '🔴占用'}"
        )
        self.lb_ws.setStyleSheet("color: #34d399; font-weight: bold; padding-left: 4px;")
        tb.addWidget(self.lb_ws)

    def _on_skin_combo_changed(self, idx):
        url = self.cb_view.itemData(idx)
        if url:
            self.settings.last_skin = url
            self.settings.save()
            self.load_component(url)

    def _setup_ui(self):
        self.quick_view = QQuickView()
        self.quick_view.setResizeMode(QQuickView.SizeRootObjectToView)
        self.quick_view.setColor(QColor("#05070a"))

        engine = self.quick_view.engine()
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            for rel in (os.path.join("PySide6", "Qt", "qml"), os.path.join("PySide6", "qml")):
                cand_qml = os.path.join(sys._MEIPASS, rel)
                if os.path.isdir(cand_qml):
                    engine.addImportPath(cand_qml)
        for base_imp in ["qrc:/platform_qml/imports", "qrc:/qml_dynasty/imports", "qrc:/qml_dynasty_special/imports", "qrc:/"]:
            engine.addImportPath(base_imp)
            self._registered_import_paths.add(base_imp)

        root_ctx = engine.rootContext()
        root_ctx.setContextProperty("DataSource", self.ds)
        root_ctx.setContextProperty("SaveSettings", self.save_settings)
        root_ctx.setContextProperty("TranslateStr", self.translate_str)
        root_ctx.setContextProperty("CarBodyResource", self.carbody_res)
        root_ctx.setContextProperty("imageValidator", self.image_validator)
        root_ctx.setContextProperty("TargetItemList", self.sr_target_item_list)
        root_ctx.setContextProperty("ADASDataSource", self.adas_ds)
        root_ctx.setContextProperty("TargetRenderModel", self.sr_render_model)
        root_ctx.setContextProperty("NewLineModel", self.sr_line_model)
        root_ctx.setContextProperty("SimBridge", self.ui_bridge)
        for model_name in [
            "TLAModel", "TSRModel",
            "ParkingModel", "LaneChangeWarningModel",
        ]:
            root_ctx.setContextProperty(model_name, self.empty_model)

        self.canvas = AspectRatioCanvas(self.quick_view, self)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(135)
        self.log_box.setStyleSheet(
            "background-color: #0b0e14; color: #94a3b8; font-family: Menlo, Consolas, 'Microsoft YaHei', monospace; "
            "font-size: 11px; border-top: 1px solid #262c36;"
        )

        splitter = QSplitter(Qt.Vertical, self)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.log_box)
        splitter.setStretchFactor(0, 9)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([690, 105])
        self.setCentralWidget(splitter)

        dock = QDockWidget("🎛️ 1:1 全车信号与菜单总控台", self)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.ctrl_panel = ControlPanel(
            self.ds, self.save_settings, self,
            sr_sim=self.sr_sim, sr_proj_sim=self.sr_proj_sim, adas_ds=self.adas_ds,
        )
        self.ctrl_panel.reloadRequested.connect(self.reload_qml)
        self.ctrl_panel.componentChanged.connect(self.load_component)
        self.ctrl_panel.leftCardChanged.connect(self.set_left_card_index)
        self.ctrl_panel.rightCardChanged.connect(self.set_right_card_index)
        self.ctrl_panel.clusterPropChanged.connect(self.set_cluster_property)
        self.ctrl_panel.wsBroadcastRequested.connect(self._on_panel_ws_broadcast)
        self.ctrl_panel.builtinSrCamChanged.connect(self.set_builtin_sr_cam_mode)
        self.ctrl_panel.srForceCutoutChanged.connect(self.set_sr_force_cutout)
        dock.setWidget(self.ctrl_panel)
        dock.setMinimumWidth(430)
        dock.setMaximumWidth(490)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

        self.statusBar().setStyleSheet("background: #141820; color: #94a3b8; border-top: 1px solid #262c36;")

    def _setup_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+R"), self).activated.connect(self.reload_qml)
        QShortcut(QKeySequence("F5"), self).activated.connect(self.reload_qml)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self._choose_rcc_directory)

    def _setup_file_watcher(self):
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_fs_changed)
        self._watcher.fileChanged.connect(self._on_fs_changed)

        self._reload_debounce = QTimer(self)
        self._reload_debounce.setSingleShot(True)
        self._reload_debounce.setInterval(300)
        self._reload_debounce.timeout.connect(self._do_auto_reload)

    def _rewatch_directory(self, watch_root: str):
        old_dirs = self._watcher.directories()
        if old_dirs:
            self._watcher.removePaths(old_dirs)
        old_files = self._watcher.files()
        if old_files:
            self._watcher.removePaths(old_files)

        if not watch_root or not os.path.isdir(watch_root):
            return
        watch_dirs = []
        for root, _, _ in os.walk(watch_root):
            if not os.path.basename(root).startswith("."):
                watch_dirs.append(root)
        if watch_dirs:
            self._watcher.addPaths(watch_dirs)

    def _on_fs_changed(self, path):
        if self.auto_reload_enabled and self.current_qml_source:
            self._reload_debounce.start()

    def _do_auto_reload(self):
        self._append_log("📝 检测到源码保存，正在极速热重载...", False)
        self.reload_qml()

    def _toggle_auto_reload(self, checked):
        self.auto_reload_enabled = checked
        self.btn_auto_reload.setText("🟢 自动热重载:开" if checked else "⚪ 自动热重载:关")

    def _on_toolbar_sr_toggled(self, checked: bool):
        self.btn_sr_quick.setText("🛣️ SR车流:开" if checked else "🛣️ SR车流:关")
        if checked:
            self.sr_sim.apply_preset("highway")
            self.sr_sim.set_dynamic_flow(True)
        else:
            self.sr_sim.set_dynamic_flow(False)
            self.sr_sim.apply_preset("clear")
        if hasattr(self, "ctrl_panel"):
            self.ctrl_panel.btn_sr_flow.blockSignals(True)
            self.ctrl_panel.btn_sr_flow.setChecked(checked)
            self.ctrl_panel.btn_sr_flow.setText("🎬 SR 动态车流穿梭动画: 运行中" if checked else "⏸️ SR 动态车流穿梭动画: 已定格")
            self.ctrl_panel.btn_sr_flow.blockSignals(False)
            self.ctrl_panel._sync_sr_slot_ui()

    def _update_ws_badge(self, count):
        self.lb_ws.setText(f"WS:8698(连{count}) | HTTP:8699 🟢")

    def _append_log(self, msg, is_err=False):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{ts}] {msg}")
        sb = self.log_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _write_viewport_wrapper(self):
        os.makedirs(os.path.dirname(self._wrapper_qml_path), exist_ok=True)
        wrapper_code = """import QtQuick
import QtQuick3D

Rectangle {
    id: simViewport
    color: "#05070a"
    property string targetSource: ""
    property bool showGrid: false
    property bool srProjectionUnderlayVisible: false
    property string currentRccPath: "尚未选择 RCC 目录"
    property string currentHtmlPath: "尚未选择（可选）"
    readonly property var clusterRoot: clusterLoader.item
    // 供底层 3D 自车 Selfcar_XXXX.qml 复用主仪表 rootItemId（车模/小蓝灯/自定义贴图实时同步）
    readonly property var rootItemId: clusterLoader.item ? clusterLoader.item : _fallbackRootItem
    QtObject {
        id: _fallbackRootItem
        property string carmod: "SA5H"
        property int cammod: 2
        property int blueight: 1
        property int icclight: 2
        property int usercarmapEnabled: 0
        property string usercarmap: ""
        property int carmodradar: 0
        property int carradardistance: 0
    }

    Item {
        id: scaledStage
        width: 1920
        height: 720
        anchors.centerIn: parent
        scale: Math.min(parent.width / 1920.0, parent.height / 720.0)
        clip: true

        // 首次启动 / 未选择 RCC 目录时的车载风交互引导画面
        Rectangle {
            id: welcomeOverlay
            anchors.fill: parent
            visible: simViewport.targetSource === ""
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#0b1120" }
                GradientStop { position: 1.0; color: "#05070c" }
            }

            Rectangle {
                width: 1080
                height: 520
                anchors.centerIn: parent
                radius: 24
                color: "#cc111827"
                border.color: "#334155"
                border.width: 2

                Column {
                    anchors.centerIn: parent
                    spacing: 22
                    width: 920

                    Text {
                        text: "🚘 BYD DiLink 5.0 / 5.1 仪表 RCC 1:1 实时仿真模拟器"
                        color: "#f8fafc"
                        font.pixelSize: 36
                        font.bold: true
                        anchors.horizontalCenter: parent.horizontalCenter
                    }

                    Text {
                        text: "支持王朝 / 海洋 / 腾势 / 方程豹全系 1920×720 仪表实时预览 · 支持源码毫秒级保存热重载 · 支持自定义 Web 网页联动"
                        color: "#94a3b8"
                        font.pixelSize: 19
                        anchors.horizontalCenter: parent.horizontalCenter
                    }

                    Rectangle { width: 860; height: 1; color: "#1e293b"; anchors.horizontalCenter: parent.horizontalCenter }

                    Row {
                        spacing: 28
                        anchors.horizontalCenter: parent.horizontalCenter

                        Rectangle {
                            width: 420; height: 150; radius: 16
                            color: rccMouse.containsMouse ? "#1e40af" : "#1e3a8a"
                            border.color: "#60a5fa"; border.width: 2
                            Column {
                                anchors.centerIn: parent; spacing: 10; width: 380
                                Text { text: "📂 第一步：选择 RCC 所在目录"; color: "#ffffff"; font.pixelSize: 23; font.bold: true; anchors.horizontalCenter: parent.horizontalCenter }
                                Text { text: "支持 .rcc 文件夹纯内存安全直读预览 / QML 工程目录"; color: "#bfdbfe"; font.pixelSize: 15; anchors.horizontalCenter: parent.horizontalCenter }
                                Text { text: simViewport.currentRccPath; color: "#93c5fd"; font.pixelSize: 13; elide: Text.ElideMiddle; width: 360; horizontalAlignment: Text.AlignHCenter; anchors.horizontalCenter: parent.horizontalCenter }
                            }
                            MouseArea {
                                id: rccMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: SimBridge.pickRccDir()
                            }
                        }

                        Rectangle {
                            width: 420; height: 150; radius: 16
                            color: htmlMouse.containsMouse ? "#3730a3" : "#312e81"
                            border.color: "#818cf8"; border.width: 2
                            Column {
                                anchors.centerIn: parent; spacing: 10; width: 380
                                Text { text: "🌐 第二步：选择 Web 控制 HTML (可选)"; color: "#ffffff"; font.pixelSize: 23; font.bold: true; anchors.horizontalCenter: parent.horizontalCenter }
                                Text { text: "内置 HTTP:8699 与 WS:8698 网关，配置自动本地保存"; color: "#c7d2fe"; font.pixelSize: 15; anchors.horizontalCenter: parent.horizontalCenter }
                                Text { text: simViewport.currentHtmlPath; color: "#a5b4fc"; font.pixelSize: 13; elide: Text.ElideMiddle; width: 360; horizontalAlignment: Text.AlignHCenter; anchors.horizontalCenter: parent.horizontalCenter }
                            }
                            MouseArea {
                                id: htmlMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: SimBridge.pickHtmlFile()
                            }
                        }
                    }

                    Text {
                        text: "💡 提示：加载后使用 VS Code / 记事本修改任意 .qml 文件按下 Ctrl+S / Cmd+S，画面将在 50ms 内自动无感热重载！"
                        color: "#38bdf8"
                        font.pixelSize: 16
                        anchors.horizontalCenter: parent.horizontalCenter
                    }
                }
            }
        }

        // 底层高德风格仿真矢量导航地图（全屏地图 / 小屏地图通过真实 OpacityMask 挖孔直接透出此层，昼夜自动联动）
        Canvas {
            id: simNaviMapUnderlay
            anchors.fill: parent
            z: -2
            visible: simViewport.targetSource !== ""
            property bool isLightMap: (typeof DataSource !== "undefined" && DataSource.dayNightMode === 1)
            onIsLightMapChanged: requestPaint()
            Component.onCompleted: requestPaint()

            onPaint: {
                var ctx = getContext("2d");
                var light = isLightMap;
                ctx.clearRect(0, 0, width, height);

                function drawPark(cx, cy, rx, ry, rot) {
                    ctx.save();
                    ctx.translate(cx, cy);
                    ctx.rotate(rot);
                    ctx.scale(rx, ry);
                    ctx.beginPath();
                    ctx.arc(0, 0, 1, 0, Math.PI * 2, false);
                    ctx.fill();
                    ctx.restore();
                }

                function drawPillRect(x, y, w, h, r) {
                    ctx.beginPath();
                    ctx.moveTo(x + r, y);
                    ctx.lineTo(x + w - r, y);
                    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
                    ctx.lineTo(x + w, y + h - r);
                    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
                    ctx.lineTo(x + r, y + h);
                    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
                    ctx.lineTo(x, y + r);
                    ctx.quadraticCurveTo(x, y, x + r, y);
                    ctx.closePath();
                }

                // 1. 地图底色
                ctx.fillStyle = light ? "#eef2f6" : "#111a28";
                ctx.fillRect(0, 0, width, height);

                // 2. 城市街区地块
                ctx.fillStyle = light ? "#e3e9f0" : "#162234";
                var blocks = [
                    [60, 50, 260, 170], [360, 70, 240, 140], [650, 40, 220, 160],
                    [1040, 60, 230, 150], [1340, 50, 210, 140], [1610, 70, 240, 150],
                    [90, 290, 230, 190], [380, 260, 210, 180], [660, 280, 200, 160],
                    [1050, 270, 220, 170], [1360, 260, 190, 180], [1640, 270, 220, 170],
                    [120, 530, 260, 150], [430, 500, 240, 170], [720, 510, 180, 160],
                    [1060, 510, 210, 160], [1350, 500, 220, 170], [1650, 500, 220, 160]
                ];
                for (var bi = 0; bi < blocks.length; bi++) {
                    var b = blocks[bi];
                    ctx.fillRect(b[0], b[1], b[2], b[3]);
                }

                // 3. 绿化公园
                ctx.fillStyle = light ? "#ccebd4" : "#13312b";
                drawPark(480, 360, 130, 82, -0.2);
                drawPark(1210, 165, 110, 68, 0.15);
                drawPark(1770, 385, 125, 85, -0.15);

                // 4. 河道 / 港湾水域
                ctx.strokeStyle = light ? "#a8d8fa" : "#123252";
                ctx.lineWidth = 48;
                ctx.lineCap = "round";
                ctx.beginPath();
                ctx.moveTo(-40, 610);
                ctx.bezierCurveTo(320, 540, 560, 660, 840, 595);
                ctx.bezierCurveTo(1160, 520, 1480, 670, 1960, 575);
                ctx.stroke();

                // 5. 次干道网格
                ctx.strokeStyle = light ? "#ffffff" : "#223249";
                ctx.lineWidth = 7;
                for (var gx = 120; gx < 1920; gx += 190) {
                    ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx - 35, 720); ctx.stroke();
                }
                for (var gy = 110; gy < 720; gy += 155) {
                    ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(1920, gy + 18); ctx.stroke();
                }

                // 6. 城市主干道 & 高架快速路（描边 + 亮心）
                function drawArterial(pts, w, borderCol, fillCol) {
                    ctx.lineJoin = "round";
                    ctx.lineCap = "round";
                    ctx.beginPath();
                    ctx.moveTo(pts[0][0], pts[0][1]);
                    for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
                    ctx.strokeStyle = borderCol; ctx.lineWidth = w + 4; ctx.stroke();
                    ctx.strokeStyle = fillCol; ctx.lineWidth = w; ctx.stroke();
                }
                var hwyBorder = light ? "#e2b25c" : "#3a4d68";
                var hwyFill   = light ? "#fde29c" : "#2a3c55";
                drawArterial([[0, 210], [640, 245], [1260, 218], [1920, 252]], 15, hwyBorder, hwyFill);
                drawArterial([[0, 465], [580, 440], [1320, 472], [1920, 442]], 13, hwyBorder, hwyFill);
                drawArterial([[960, 720], [956, 470], [975, 240], [942, 0]], 16, hwyBorder, hwyFill);
                drawArterial([[1605, 720], [1612, 465], [1586, 235], [1632, 0]], 14, hwyBorder, hwyFill);

                // 7. 导航蓝色规划路线 + 白色方向箭头（同时覆盖中央全屏区与右侧小屏地图区）
                function drawGuidedRoute(pts, carX, carY, w) {
                    ctx.save();
                    ctx.lineJoin = "round";
                    ctx.lineCap = "round";
                    ctx.beginPath();
                    ctx.moveTo(pts[0][0], pts[0][1]);
                    for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
                    ctx.strokeStyle = light ? "rgba(14, 165, 233, 0.28)" : "rgba(56, 189, 248, 0.34)";
                    ctx.lineWidth = w + 12; ctx.stroke();
                    ctx.strokeStyle = light ? "#0369a1" : "#0284c7";
                    ctx.lineWidth = w + 3; ctx.stroke();
                    ctx.strokeStyle = light ? "#10b981" : "#22d3ee";
                    ctx.lineWidth = w - 2; ctx.stroke();

                    ctx.strokeStyle = "#ffffff";
                    ctx.lineWidth = 2.4;
                    for (var k = 1; k < pts.length - 1; k++) {
                        var ax = (pts[k][0] + pts[k + 1][0]) * 0.5;
                        var ay = (pts[k][1] + pts[k + 1][1]) * 0.5;
                        ctx.beginPath();
                        ctx.moveTo(ax - 6, ay + 5); ctx.lineTo(ax, ay - 4); ctx.lineTo(ax + 6, ay + 5);
                        ctx.stroke();
                    }

                    ctx.fillStyle = light ? "rgba(37, 99, 235, 0.20)" : "rgba(56, 189, 248, 0.25)";
                    ctx.beginPath(); ctx.arc(carX, carY, 28, 0, Math.PI * 2, false); ctx.fill();
                    ctx.fillStyle = "#ffffff";
                    ctx.beginPath();
                    ctx.moveTo(carX, carY - 20);
                    ctx.lineTo(carX + 15, carY + 14);
                    ctx.lineTo(carX, carY + 7);
                    ctx.lineTo(carX - 15, carY + 14);
                    ctx.closePath();
                    ctx.fill();
                    ctx.fillStyle = "#2563eb";
                    ctx.beginPath();
                    ctx.moveTo(carX, carY - 15);
                    ctx.lineTo(carX + 11, carY + 10);
                    ctx.lineTo(carX, carY + 5);
                    ctx.lineTo(carX - 11, carY + 10);
                    ctx.closePath();
                    ctx.fill();
                    ctx.restore();
                }

                drawGuidedRoute([[960, 700], [958, 520], [966, 355], [975, 225], [1085, 195], [1160, 70]], 960, 515, 15);
                drawGuidedRoute([[1612, 690], [1614, 505], [1602, 355], [1586, 232], [1720, 210], [1765, 90]], 1614, 505, 13);

                // 8. 路名 & POI 标签
                function drawTag(x, y, txt, pill) {
                    ctx.save();
                    ctx.font = "bold 18px sans-serif";
                    var tw = ctx.measureText(txt).width;
                    if (pill) {
                        ctx.fillStyle = light ? "rgba(255,255,255,0.88)" : "rgba(15,23,42,0.84)";
                        ctx.strokeStyle = light ? "rgba(100,116,139,0.35)" : "rgba(96,165,250,0.45)";
                        ctx.lineWidth = 1.2;
                        drawPillRect(x - tw / 2 - 10, y - 14, tw + 20, 28, 7);
                        ctx.fill(); ctx.stroke();
                    }
                    ctx.fillStyle = light ? "#1e293b" : "#cbd5e1";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    ctx.fillText(txt, x, y);
                    ctx.restore();
                }
                drawTag(815, 228, "深南大道", true);
                drawTag(1110, 456, "滨海大道", true);
                drawTag(1465, 215, "深南大道", true);
                drawTag(1760, 385, "深圳湾公园", false);
                drawTag(1500, 466, "科苑南路", true);
                drawTag(480, 360, "人才公园", false);
            }
        }

        // 底层天神之眼 SR 投屏仿真渲染层（真 QtQuick3D View3D + 实车 BYD 3D 车模网格 + 3D 道路感知与 NOA 蓝毯）
        Item {
            id: simSrProjectionUnderlay
            anchors.fill: parent
            z: -1.5
            property bool isNaviMapActive: (typeof DataSource !== "undefined" && (DataSource.naviType === 3 || DataSource.naviType === 4) &&
                                            typeof SaveSettings !== "undefined" && SaveSettings.rootFirstLevelMenuIndex === 1)
            visible: simViewport.targetSource !== "" &&
                     (simViewport.srProjectionUnderlayVisible ||
                      (clusterLoader.item && clusterLoader.item.wsInstrumentSrActive === true)) &&
                     !isNaviMapActive
            property bool isLightSr: (typeof DataSource !== "undefined" && DataSource.dayNightMode === 1)
            property real animDist: 0.0
            property real pulsePhase: 0.0
            readonly property real laneCurve: {
                var c = (typeof DataSource !== "undefined" && DataSource.laneRadius !== undefined) ? Number(DataSource.laneRadius) : 0.0;
                return isFinite(c) ? Math.max(-0.025, Math.min(0.025, c)) : 0.0;
            }
            function curveX(zPos) {
                var d = Math.max(0.0, -zPos);
                return laneCurve * d * d * 0.42;
            }

            Timer {
                interval: 25
                repeat: true
                running: simSrProjectionUnderlay.visible
                onTriggered: {
                    var spd = (typeof DataSource !== "undefined" && DataSource.speed !== undefined) ? Number(DataSource.speed) : 68;
                    if (!isFinite(spd) || spd < 0) spd = 0;
                    // 真实米/秒换算推进 3D 道路与车流
                    var mps = Math.max(2.0, spd / 3.6);
                    simSrProjectionUnderlay.animDist = (simSrProjectionUnderlay.animDist + mps * 0.025) % 10000.0;
                    simSrProjectionUnderlay.pulsePhase = (simSrProjectionUnderlay.pulsePhase + 0.065) % (Math.PI * 2);
                }
            }

            // 1. 远景天空大气渐变底色（与 3D 深度雾无缝衔接）
            Rectangle {
                anchors.fill: parent
                gradient: Gradient {
                    GradientStop { position: 0.00; color: simSrProjectionUnderlay.isLightSr ? "#b6cbe0" : "#050b16" }
                    GradientStop { position: 0.28; color: simSrProjectionUnderlay.isLightSr ? "#d7e4f2" : "#0c182c" }
                    GradientStop { position: 0.52; color: simSrProjectionUnderlay.isLightSr ? "#c5d1df" : "#101e33" }
                    GradientStop { position: 1.00; color: simSrProjectionUnderlay.isLightSr ? "#aebbc9" : "#09111f" }
                }
            }

            // 2. 真 3D 道路感知视口（实车 .mesh 3D 模型 + PBR 金属材质 + 深度雾 + 三点棚灯光照）
            View3D {
                id: sr3dView
                anchors.fill: parent
                visible: simSrProjectionUnderlay.visible

                environment: SceneEnvironment {
                    clearColor: "transparent"
                    backgroundMode: SceneEnvironment.Transparent
                    antialiasingMode: SceneEnvironment.MSAA
                    antialiasingQuality: SceneEnvironment.High
                    fog: Fog {
                        enabled: true
                        color: simSrProjectionUnderlay.isLightSr ? "#d2dfed" : "#0c172a"
                        depthEnabled: true
                        depthNear: 38.0
                        depthFar: 112.0
                        depthCurve: 1.15
                    }
                }

                // 3D 棚拍三点布光（高光塑形车身立体曲面）
                DirectionalLight {
                    eulerRotation: Qt.vector3d(-46, -28, 0)
                    brightness: simSrProjectionUnderlay.isLightSr ? 1.55 : 1.15
                    ambientColor: simSrProjectionUnderlay.isLightSr ? "#7c8fa6" : "#22344d"
                    color: simSrProjectionUnderlay.isLightSr ? "#ffffff" : "#cfe6ff"
                }
                DirectionalLight {
                    eulerRotation: Qt.vector3d(-26, 138, 0)
                    brightness: simSrProjectionUnderlay.isLightSr ? 0.65 : 0.72
                    color: simSrProjectionUnderlay.isLightSr ? "#dbeafe" : "#60a5fa"
                }
                PointLight {
                    position: Qt.vector3d(0, 3.8, -5.5)
                    brightness: simSrProjectionUnderlay.isLightSr ? 0.55 : 1.35
                    color: "#38bdf8"
                    quadraticFade: 0.04
                }

                // 天神之眼 SR 经典高俯角广角追随镜头
                PerspectiveCamera {
                    id: sr3dCam
                    position: Qt.vector3d(0, 5.4, 12.2)
                    eulerRotation: Qt.vector3d(-15.5, 0, 0)
                    fieldOfView: 34.0
                    clipNear: 0.5
                    clipFar: 220.0
                }

                // ====== 共享 PBR 材质库 ======
                PrincipledMaterial {
                    id: matRoad
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#bcc7d4" : "#162336"
                    roughness: 0.88
                    metalness: 0.04
                }
                PrincipledMaterial {
                    id: matShoulder
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#cfd8e3" : "#111b2c"
                    roughness: 0.92
                    metalness: 0.02
                }
                PrincipledMaterial {
                    id: matCurb
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#e4ecf5" : "#293d59"
                    roughness: 0.55
                    metalness: 0.12
                }
                PrincipledMaterial {
                    id: matLaneWhite
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#ffffff" : "#cde2fa"
                    emissiveFactor: simSrProjectionUnderlay.isLightSr ? Qt.vector3d(0.28, 0.28, 0.28) : Qt.vector3d(0.45, 0.60, 0.80)
                    roughness: 0.4
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matLaneSoft
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#edf3fa" : "#89a8cc"
                    opacity: simSrProjectionUnderlay.isLightSr ? 0.85 : 0.62
                    roughness: 0.5
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matNoaCarpet
                    baseColor: "#1d82f5"
                    emissiveFactor: Qt.vector3d(0.18, 0.52, 1.0)
                    opacity: simSrProjectionUnderlay.isLightSr ? 0.72 : 0.64
                    roughness: 0.25
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matNoaEdge
                    baseColor: "#7dd3fc"
                    emissiveFactor: Qt.vector3d(0.48, 0.85, 1.0)
                    opacity: 0.92
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matNoaChevron
                    baseColor: "#e0f2fe"
                    emissiveFactor: Qt.vector3d(0.70, 0.94, 1.0)
                    opacity: 0.85
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matEgoBody
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#f3f7fc" : "#cdd9e8"
                    metalness: 0.36
                    roughness: 0.20
                }
                PrincipledMaterial {
                    id: matLockedBlueCar
                    baseColor: "#2b86f6"
                    emissiveFactor: Qt.vector3d(0.06, 0.18, 0.42)
                    metalness: 0.26
                    roughness: 0.24
                }
                PrincipledMaterial {
                    id: matTrafficWhite
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#e8eef5" : "#8ba0b8"
                    metalness: 0.22
                    roughness: 0.30
                }
                PrincipledMaterial {
                    id: matTrafficSilver
                    baseColor: simSrProjectionUnderlay.isLightSr ? "#d5dfe9" : "#6d829c"
                    metalness: 0.28
                    roughness: 0.28
                }
                PrincipledMaterial {
                    id: matTailLight
                    baseColor: "#ff2a3c"
                    emissiveFactor: Qt.vector3d(1.6, 0.14, 0.16)
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matHaloRing
                    baseColor: "#2596ff"
                    emissiveFactor: Qt.vector3d(0.25, 0.70, 1.25)
                    opacity: 0.46 + 0.14 * Math.sin(simSrProjectionUnderlay.pulsePhase)
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matHaloOuter
                    baseColor: "#60c4ff"
                    baseColorMap: Texture {
                        source: "qrc:/qml_adas_common/adas/adas_sr/asset_imports/Quick3DAssets/ADAS/model/selfcar/img/noaAperture/breath/huxi_0045.png"
                    }
                    emissiveFactor: Qt.vector3d(0.45, 0.88, 1.35)
                    alphaMode: PrincipledMaterial.Blend
                    opacity: 0.78 + 0.18 * Math.sin(simSrProjectionUnderlay.pulsePhase)
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matShadow
                    baseColor: "#040812"
                    opacity: simSrProjectionUnderlay.isLightSr ? 0.28 : 0.56
                    lighting: PrincipledMaterial.NoLighting
                }
                PrincipledMaterial {
                    id: matConeOrange
                    baseColor: "#f97316"
                    emissiveFactor: Qt.vector3d(0.35, 0.12, 0.02)
                    roughness: 0.45
                }

                // ====== 3D 宽幅五车道路面 + 路肩 + 两侧立体路沿石 ======
                Model {
                    source: "#Rectangle"
                    position: Qt.vector3d(0, -0.02, -55)
                    eulerRotation.x: -90
                    scale: Qt.vector3d(0.65, 1.55, 1.0)
                    materials: [matShoulder]
                }
                Model {
                    source: "#Rectangle"
                    position: Qt.vector3d(0, 0.0, -55)
                    eulerRotation.x: -90
                    scale: Qt.vector3d(0.20, 1.55, 1.0)
                    materials: [matRoad]
                }
                // 两侧立体路沿石护栏（分段贴合弯道）
                Repeater3D {
                    model: 24
                    Node {
                        readonly property real segZ: 6.0 - index * 5.0
                        readonly property real cx: simSrProjectionUnderlay.curveX(segZ)
                        Model {
                            source: "#Cube"
                            position: Qt.vector3d(cx - 9.4, 0.16, segZ)
                            scale: Qt.vector3d(0.0045, 0.0032, 0.052)
                            materials: [matCurb]
                        }
                        Model {
                            source: "#Cube"
                            position: Qt.vector3d(cx + 9.4, 0.16, segZ)
                            scale: Qt.vector3d(0.0045, 0.0032, 0.052)
                            materials: [matCurb]
                        }
                    }
                }

                // ====== 3D 动态虚线车道线（-5.55, -1.85, +1.85, +5.55） + 外侧实线 ======
                Repeater3D {
                    model: 18
                    Node {
                        readonly property real zDash: 8.0 - (((index * 6.5) - (simSrProjectionUnderlay.animDist % 6.5) + 6.5) % 117.0)
                        readonly property real cx: simSrProjectionUnderlay.curveX(zDash)
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx - 1.85, 0.015, zDash)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0014, 0.028, 1.0)
                            materials: [matLaneWhite]
                        }
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx + 1.85, 0.015, zDash)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0014, 0.028, 1.0)
                            materials: [matLaneWhite]
                        }
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx - 5.55, 0.015, zDash)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0012, 0.026, 1.0)
                            materials: [matLaneSoft]
                        }
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx + 5.55, 0.015, zDash)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0012, 0.026, 1.0)
                            materials: [matLaneSoft]
                        }
                    }
                }

                // ====== 3D 动态循环斑马线（展现天神之眼完整道路语义） ======
                Node {
                    id: zebraGroup
                    readonly property real zebraZ: 12.0 - ((98.0 - (simSrProjectionUnderlay.animDist % 98.0)))
                    readonly property real zCx: simSrProjectionUnderlay.curveX(zebraZ)
                    visible: zebraZ < 6.0 && zebraZ > -88.0
                    Repeater3D {
                        model: 11
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(zebraGroup.zCx + (index - 5) * 1.45, 0.012, zebraGroup.zebraZ)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0072, 0.036, 1.0)
                            materials: [matLaneSoft]
                        }
                    }
                }

                // ====== 3D NOA / ICC 领航立体蓝毯（分段跟随弯道曲率 + 流动脉冲光条） ======
                Repeater3D {
                    model: 14
                    Node {
                        readonly property real zSeg: -3.2 - index * 1.55
                        readonly property real cx: simSrProjectionUnderlay.curveX(zSeg)
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx, 0.024, zSeg)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0205, 0.0162, 1.0)
                            materials: [matNoaCarpet]
                        }
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx - 1.04, 0.028, zSeg)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0010, 0.0162, 1.0)
                            materials: [matNoaEdge]
                        }
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx + 1.04, 0.028, zSeg)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0010, 0.0162, 1.0)
                            materials: [matNoaEdge]
                        }
                    }
                }
                // 蓝毯内向前滑行的发光脉冲引导条
                Repeater3D {
                    model: 4
                    Node {
                        readonly property real pFrac: ((index * 0.25) + (simSrProjectionUnderlay.animDist * 0.045)) % 1.0
                        readonly property real zP: -3.6 - pFrac * 19.5
                        readonly property real cx: simSrProjectionUnderlay.curveX(zP)
                        Model {
                            source: "#Rectangle"
                            position: Qt.vector3d(cx, 0.032, zP)
                            eulerRotation.x: -90
                            scale: Qt.vector3d(0.0155, 0.0022, 1.0)
                            materials: [matNoaChevron]
                        }
                    }
                }

                // ====== 自车：直接复用当前仪表真实 3D 自车模型 (Selfcar_SA5H / SA3H / HA3H 等，跟随 carmod 实时切换) ======
                Node {
                    id: egoCar3d
                    position: Qt.vector3d(0, 0, 0)

                    // 标志性天神之眼 3D 蓝光能量底盘
                    Model {
                        source: "#Cylinder"
                        position: Qt.vector3d(0, 0.014, 0.0)
                        scale: Qt.vector3d(0.046, 0.0004, 0.060)
                        materials: [matHaloRing]
                    }
                    // 蓝光能量圆盘高亮外环（原厂 noaAperture 立体光环与呼吸贴图）
                    Model {
                        source: "qrc:/qml_adas_common/adas/adas_sr/asset_imports/Quick3DAssets/ADAS/model/selfcar/mesh/noaAperture/noaAperture.mesh"
                        position: Qt.vector3d(0, 0.032, -0.02)
                        scale: Qt.vector3d(0.0135, 0.0135, 0.0135)
                        materials: [matHaloOuter]
                    }
                    // 直接加载现有真实比亚迪自车 3D QML 模型（真漆面/玻璃/轮毂/灯光/车门全联动）
                    Loader3D {
                        id: srSelfCarLoader
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/qml_adas_common/adas/adas_sr/asset_imports/Quick3DAssets/ADAS/model/selfcar/Selfcar_" +
                                (simViewport.rootItemId && simViewport.rootItemId.carmod ? simViewport.rootItemId.carmod : "SA5H") + ".qml"
                        scale: Qt.vector3d(1.0, 1.0, 1.0)
                    }
                }

                // ====== 前方领航锁定 3D 蓝车（直接复用原厂带贴图 Car.qml，warning_type=1 即官方领航蓝车） ======
                Node {
                    readonly property real zLead: -24.0 + Math.sin(simSrProjectionUnderlay.pulsePhase * 0.5) * 1.2
                    position: Qt.vector3d(simSrProjectionUnderlay.curveX(zLead), 0, zLead)
                    Model {
                        source: "#Cylinder"
                        position: Qt.vector3d(0, 0.018, 0)
                        scale: Qt.vector3d(0.036, 0.0003, 0.056)
                        materials: [matHaloRing]
                    }
                    Loader3D {
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Car.qml"
                        scale: Qt.vector3d(0.157, 0.157, 0.157)
                        onLoaded: {
                            if (item && item.hasOwnProperty("warning_type")) item.warning_type = 1;
                        }
                    }
                }

                // ====== 左车道 3D 货车（直接复用原厂带贴图 Truck.qml） ======
                Node {
                    readonly property real zTruck: 6.0 - ((82.0 - ((simSrProjectionUnderlay.animDist * 0.42) % 82.0)))
                    position: Qt.vector3d(simSrProjectionUnderlay.curveX(zTruck) - 3.7, 0, zTruck)
                    Loader3D {
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Truck.qml"
                        scale: Qt.vector3d(0.157, 0.157, 0.157)
                        onLoaded: {
                            if (item && item.hasOwnProperty("warning_type")) item.warning_type = 0;
                        }
                    }
                }

                // ====== 右车道 3D 轿车（直接复用原厂带贴图 Car.qml） ======
                Node {
                    readonly property real zRightCar: -10.0 - ((simSrProjectionUnderlay.animDist * 0.28 + 18.0) % 72.0)
                    position: Qt.vector3d(simSrProjectionUnderlay.curveX(zRightCar) + 3.7, 0, zRightCar)
                    Loader3D {
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Car.qml"
                        scale: Qt.vector3d(0.157, 0.157, 0.157)
                        onLoaded: {
                            if (item && item.hasOwnProperty("warning_type")) item.warning_type = 0;
                        }
                    }
                }

                // ====== 远左车道 3D 轿车 & 远右车道 3D 轿车 ======
                Node {
                    readonly property real zFarLeft: 2.0 - ((90.0 - ((simSrProjectionUnderlay.animDist * 0.34 + 34.0) % 90.0)))
                    position: Qt.vector3d(simSrProjectionUnderlay.curveX(zFarLeft) - 7.3, 0, zFarLeft)
                    Loader3D {
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Car.qml"
                        scale: Qt.vector3d(0.157, 0.157, 0.157)
                        onLoaded: {
                            if (item && item.hasOwnProperty("warning_type")) item.warning_type = 0;
                        }
                    }
                }
                Node {
                    readonly property real zFarRight: -16.0 - ((simSrProjectionUnderlay.animDist * 0.22 + 46.0) % 76.0)
                    position: Qt.vector3d(simSrProjectionUnderlay.curveX(zFarRight) + 7.3, 0, zFarRight)
                    Loader3D {
                        active: simSrProjectionUnderlay.visible
                        source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Truck.qml"
                        scale: Qt.vector3d(0.157, 0.157, 0.157)
                        onLoaded: {
                            if (item && item.hasOwnProperty("warning_type")) item.warning_type = 0;
                        }
                    }
                }

                // ====== 路侧 3D 反光锥桶（直接复用原厂带贴图 Zhuitong.qml） ======
                Repeater3D {
                    model: 4
                    Node {
                        readonly property real zCone: 8.0 - ((76.0 - ((simSrProjectionUnderlay.animDist + index * 6.0) % 76.0)))
                        position: Qt.vector3d(simSrProjectionUnderlay.curveX(zCone) + 8.6, 0.0, zCone)
                        Loader3D {
                            active: simSrProjectionUnderlay.visible
                            source: "qrc:/platform_qml/adas/asset_imports/Quick3DAssets/ADAS/model/Zhuitong.qml"
                            scale: Qt.vector3d(0.16, 0.16, 0.16)
                        }
                    }
                }
            }

            // 3. 左右边缘柔和融合暗角（让左右菜单卡片与双环琉璃表盘自然悬浮叠加）
            Rectangle {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 520
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: simSrProjectionUnderlay.isLightSr ? "#88dae4f0" : "#aa050b16" }
                    GradientStop { position: 1.0; color: "#00000000" }
                }
            }
            Rectangle {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 520
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "#00000000" }
                    GradientStop { position: 1.0; color: simSrProjectionUnderlay.isLightSr ? "#88dae4f0" : "#aa050b16" }
                }
            }
        }

        // 底层流媒体电子后视镜仿真画面（仅在电子后视镜挖孔实际激活时显示，不遮挡底层仿真地图）
        Item {
            id: simMirrorUnderlay
            anchors.fill: parent
            visible: simViewport.targetSource !== ""
            z: -1
            Rectangle {
                visible: clusterLoader.item && clusterLoader.item.leftMirrorHoleVisible === true
                x: clusterLoader.item && clusterLoader.item.leftMirrorHoleX !== undefined ? clusterLoader.item.leftMirrorHoleX : 36
                y: clusterLoader.item && clusterLoader.item.leftMirrorHoleY !== undefined ? clusterLoader.item.leftMirrorHoleY : 167
                width: clusterLoader.item && clusterLoader.item.leftMirrorHoleWidth !== undefined ? clusterLoader.item.leftMirrorHoleWidth : 650
                height: clusterLoader.item && clusterLoader.item.leftMirrorHoleHeight !== undefined ? clusterLoader.item.leftMirrorHoleHeight : 386
                radius: clusterLoader.item && clusterLoader.item.leftMirrorHoleRadius !== undefined ? clusterLoader.item.leftMirrorHoleRadius : 35
                color: "#0b2239"
                border.color: "#38bdf8"
                border.width: 2
                Text {
                    anchors.centerIn: parent
                    text: "📷 左电子后视镜流媒体透传区"
                    color: "#38bdf8"
                    font.pixelSize: 22
                    font.bold: true
                }
            }
            Rectangle {
                visible: clusterLoader.item && clusterLoader.item.rightMirrorHoleVisible === true
                x: clusterLoader.item && clusterLoader.item.rightMirrorHoleX !== undefined ? clusterLoader.item.rightMirrorHoleX : 1234
                y: clusterLoader.item && clusterLoader.item.rightMirrorHoleY !== undefined ? clusterLoader.item.rightMirrorHoleY : 167
                width: clusterLoader.item && clusterLoader.item.rightMirrorHoleWidth !== undefined ? clusterLoader.item.rightMirrorHoleWidth : 650
                height: clusterLoader.item && clusterLoader.item.rightMirrorHoleHeight !== undefined ? clusterLoader.item.rightMirrorHoleHeight : 386
                radius: clusterLoader.item && clusterLoader.item.rightMirrorHoleRadius !== undefined ? clusterLoader.item.rightMirrorHoleRadius : 35
                color: "#0b2239"
                border.color: "#38bdf8"
                border.width: 2
                Text {
                    anchors.centerIn: parent
                    text: "📷 右电子后视镜流媒体透传区"
                    color: "#38bdf8"
                    font.pixelSize: 22
                    font.bold: true
                }
            }
        }

        Loader {
            id: clusterLoader
            width: 1920
            height: 720
            source: simViewport.targetSource
            asynchronous: false
            onLoaded: {
                if (item) {
                    if (item.hasOwnProperty("isOnDisplayFlag")) {
                        item.isOnDisplayFlag = true
                    }
                    if (item.hasOwnProperty("frontMotorRpm") && item.frontMotorRpm === 0) {
                        item.frontMotorRpm = 4680
                    }
                }
            }
        }

        // 1920×720 标尺网格与实时像素坐标拾取
        Item {
            id: gridLayer
            anchors.fill: parent
            z: 99999
            visible: simViewport.showGrid

            Canvas {
                anchors.fill: parent
                onPaint: {
                    var ctx = getContext("2d");
                    ctx.clearRect(0, 0, width, height);
                    ctx.strokeStyle = "rgba(56, 189, 248, 0.28)";
                    ctx.lineWidth = 1;
                    for (var x = 0; x <= 1920; x += 100) {
                        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 720); ctx.stroke();
                    }
                    for (var y = 0; y <= 720; y += 100) {
                        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(1920, y); ctx.stroke();
                    }
                    ctx.strokeStyle = "rgba(250, 204, 21, 0.7)";
                    ctx.lineWidth = 2;
                    ctx.beginPath(); ctx.moveTo(960, 0); ctx.lineTo(960, 720); ctx.stroke();
                    ctx.beginPath(); ctx.moveTo(0, 360); ctx.lineTo(1920, 360); ctx.stroke();
                }
            }

            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.NoButton
                onPositionChanged: function(mouse) {
                    coordLabel.text = "1920×720 坐标: (" + Math.round(mouse.x) + ", " + Math.round(mouse.y) + ")"
                }
            }

            Rectangle {
                x: 16; y: 12
                width: coordLabel.implicitWidth + 20
                height: 30
                radius: 6
                color: "#e00f172a"
                border.color: "#38bdf8"
                border.width: 1
                Text {
                    id: coordLabel
                    anchors.centerIn: parent
                    text: "1920×720 坐标: (0, 0)"
                    color: "#38bdf8"
                    font.pixelSize: 14
                    font.bold: true
                }
            }
        }
    }
}
"""
        with open(self._wrapper_qml_path, "w", encoding="utf-8") as f:
            f.write(wrapper_code)

    def _get_cluster_root(self):
        vp = self.quick_view.rootObject()
        if not vp:
            return None
        return vp.property("clusterRoot")

    @Slot(str, object)
    def set_cluster_property(self, prop_name, val):
        root_obj = self._get_cluster_root()
        if root_obj and hasattr(root_obj, "setProperty"):
            root_obj.setProperty(prop_name, val)
            if prop_name == "isOnDisplayFlag" and bool(val):
                try:
                    QMetaObject.invokeMethod(root_obj, "changeDriveImageNoAnim")
                except Exception:
                    pass

    @Slot(int)
    def set_left_card_index(self, page_num):
        root_obj = self._get_cluster_root()
        if not root_obj:
            return
        for child in root_obj.findChildren(QObject):
            if child.property("internalIndex") is not None and child.property("tireInterface") is None:
                parent = child.parent()
                pname = parent.metaObject().className() if parent else ""
                if "VehicleInfo" in pname:
                    child.setProperty("internalIndex", int(page_num))
                    child.setProperty("visible", True)
                    return

    @Slot(int)
    def set_right_card_index(self, menu_idx):
        self.save_settings.rootFirstLevelMenuIndex = int(menu_idx)
        root_obj = self._get_cluster_root()
        if not root_obj:
            return
        for child in root_obj.findChildren(QObject):
            if child.property("internalIndex") is not None:
                parent = child.parent()
                pname = parent.metaObject().className() if parent else ""
                if "RightMenu" in pname:
                    child.setProperty("internalIndex", int(menu_idx))
                    return

    def _sync_sr_projection_viewport(self):
        vp = self.quick_view.rootObject() if hasattr(self, "quick_view") else None
        if vp is not None:
            show_underlay = bool(self.sr_proj_sim.projection_ready or self.sr_proj_sim.force_preview)
            vp.setProperty("srProjectionUnderlayVisible", show_underlay)
        if self.sr_proj_sim.force_preview:
            self._apply_force_cutout_to_loaded_cluster(True)

    @Slot(bool)
    def set_sr_force_cutout(self, enabled):
        self.sr_proj_sim.set_force_preview(bool(enabled))
        self._apply_force_cutout_to_loaded_cluster(bool(enabled))
        self._sync_sr_projection_viewport()
        self._append_log(
            "👁️ 已开启【强制透视预览天神 SR 底层】（不改 RCC 临时透明化壁纸与三车道）"
            if enabled else
            "👁️ 已关闭强制透视预览，恢复由 RCC 自身控制背景与三车道",
            False,
        )

    def _apply_force_cutout_to_loaded_cluster(self, enabled: bool):
        root_obj = self._get_cluster_root()
        if not root_obj:
            return
        target_opacity = 0.0 if enabled else 1.0
        for child in root_obj.findChildren(QObject):
            cname = child.metaObject().className()
            # 临时隐藏壁纸底图 & 本地 2D ADAS 场景以便未修改 RCC 时预览底层天神 SR 投屏
            if "MainADAS" in cname and "MainADAS_SR" not in cname:
                child.setProperty("opacity", target_opacity)
            elif child.property("currentBgSrc") is not None:
                # SkyLineAnimation
                child.setProperty("opacity", target_opacity)
            elif "QQuickImage" in cname:
                src = str(child.property("source") or "")
                if any(k in src for k in ("driveMode", "wallpaper", "dy_bg_", "light_drive", "dark_drive", "maskday", "masknight")):
                    child.setProperty("opacity", target_opacity)

    @Slot(int)
    def set_builtin_sr_cam_mode(self, cam_mode: int):
        cam = int(cam_mode)
        self.adas_ds.newViewAngleReq = cam
        root_obj = self._get_cluster_root()
        if root_obj:
            for child in root_obj.findChildren(QObject):
                if child.property("srAdasCamMode") is not None:
                    child.setProperty("srAdasCamMode", cam)
                elif child.property("cam_mode") is not None and child.property("skyLineLimit") is not None:
                    child.setProperty("cam_mode", cam)
        self._append_log(f"🌌 [RCC内置SR] 已切换内置天神 SR 视角 cam_mode = {cam}", False)

    def _toggle_grid(self, checked):
        self.show_grid = checked
        vp = self.quick_view.rootObject()
        if vp:
            vp.setProperty("showGrid", checked)

    def _take_screenshot(self):
        img = self.quick_view.grabWindow()
        if img.isNull():
            self._append_log("⚠️ 截图失败：画布尚未就绪", True)
            return
        scaled = img.scaled(1920, 720, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        desktop = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or os.path.expanduser("~")
        out_path = os.path.join(desktop, f"BYD_Cluster_{ts}.png")
        scaled.save(out_path)
        self._append_log(f"📸 已保存 1920×720 原图截图: {out_path}", False)
        self.statusBar().showMessage(f"📸 截图已保存: {out_path}")

    def _open_html_console(self):
        if not (self.html_ctrl_path and os.path.isfile(self.html_ctrl_path)):
            reply = QMessageBox.question(
                self,
                "尚未绑定 Web 控制 HTML",
                "您当前还没有选择自己的 Web 控制 HTML 文件。\n\n是否现在选择一个本地 .html 控制网页并立即打开？\n（选“否”将打开内置网关测试页）",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self._choose_html_file(auto_open=True)
                return

        if self.http_gateway.started:
            webbrowser.open("http://127.0.0.1:8699/")
            self._append_log(
                f"🌐 已在浏览器打开 http://127.0.0.1:8699/ ({os.path.basename(self.html_ctrl_path) if self.html_ctrl_path else '内置测试页'})",
                False,
            )
        elif self.html_ctrl_path and os.path.isfile(self.html_ctrl_path):
            webbrowser.open(QUrl.fromLocalFile(self.html_ctrl_path).toString())

    def _rebuild_assets_cache(self):
        if not self.rcc_engine.has_workspace():
            self._choose_rcc_directory()
            return
        self.statusBar().showMessage("🖼️ 正在刷新静态资源...")
        QApplication.processEvents()
        ms, _ = self.rcc_engine.ensure_static_assets(force_rebuild=True)
        self._append_log(f"🖼️ 静态资源已刷新 ({ms:.0f}ms)，正在重载画布...", False)
        self.reload_qml()

    @Slot(str)
    def load_component(self, qml_url):
        if not qml_url:
            self._show_welcome_screen()
            return
        t0 = time.time()
        self.current_qml_source = qml_url
        if self.quick_view.source().isEmpty():
            self.quick_view.setSource(QUrl.fromLocalFile(self._wrapper_qml_path))
        vp = self.quick_view.rootObject()
        if not vp:
            err_msg = "\n".join([e.toString() for e in self.quick_view.errors()])
            self._append_log(f"❌ 视口加载出错:\n{err_msg}", True)
            return

        vp.setProperty("currentRccPath", self.rcc_code_dir or "")
        vp.setProperty("currentHtmlPath", self.html_ctrl_path or "")
        vp.setProperty("targetSource", "")
        vp.setProperty("targetSource", qml_url)
        vp.setProperty("showGrid", self.show_grid)

        root_obj = self._get_cluster_root()
        if root_obj:
            if root_obj.property("isOnDisplayFlag") is not None:
                root_obj.setProperty("isOnDisplayFlag", True)
            try:
                self.ds.straightSignalLightColorChanged.emit()
            except Exception:
                pass

        cost = (time.time() - t0) * 1000.0
        self.statusBar().showMessage(
            f"✅ 已载入 {qml_url} ({cost:.0f}ms) | RCC: {os.path.basename(self.rcc_code_dir.rstrip('/\\\\'))} | 网关 http://127.0.0.1:8699"
        )

    @Slot()
    def reload_qml(self):
        if not self.rcc_engine.has_workspace():
            self._choose_rcc_directory()
            return
        ok, err, code_ms = self.rcc_engine.rebuild_code_layer()
        if "仪表车模" in self.ws_store.cmd_items:
            try:
                self.ds.set_value("carNameType", int(self.ws_store.cmd_items["仪表车模"]))
            except ValueError:
                pass

        if not ok:
            self._append_log(f"❌ 资源重载失败 ({code_ms:.0f}ms):\n{err}", True)
            self.statusBar().showMessage("❌ 热重载失败，请查看底部日志")
            return
        self.quick_view.engine().clearComponentCache()
        self.quick_view.setSource(QUrl())
        self.load_component(self.current_qml_source)
        self._append_log(f"⚡ 热重载完成 ({code_ms:.0f}ms)", False)


def main():
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("BYDRccDashboardSimulator")
    app.setOrganizationName("YuLuoQingCheng")

    window = ClusterPreviewWindow()
    window.show()
    if "--self-test" in sys.argv:
        def _check_and_exit():
            c_root = window._get_cluster_root()
            print(
                "SELF_TEST_OK:",
                "http_started=", window.http_gateway.started,
                "ws_started=", window.ws_bridge.started,
                "cluster_loaded=", c_root is not None,
            )
            window.close()
            app.quit()
        QTimer.singleShot(1200, _check_and_exit)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
