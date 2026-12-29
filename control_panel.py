# -*- coding: utf-8 -*-
"""
雨落倾城 BYD 5.1 仿智驾仪表 - 1:1 全车信号与全图标总控台 (ControlPanel v3.0)
支持控制每一个顶栏/底栏元素、每一个指示灯与43路故障轮巡灯、左侧9张卡片、右侧4张卡片、智驾3D、红绿灯、弹窗与充电行程。
"""

import json
import math
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget,
    QLabel, QSlider, QPushButton, QComboBox, QCheckBox, QGroupBox,
    QScrollArea, QLineEdit, QSpinBox, QDoubleSpinBox, QFrame
)
from PySide6.QtCore import Qt, Signal, QTimer
from sr_simulator import TARGET_TYPES_51


DARK_STYLE = """
QWidget {
    background-color: #15181e;
    color: #e2e8f0;
    font-family: "PingFang SC", "Microsoft YaHei", "Segoe UI", "Helvetica Neue", sans-serif;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #262c36;
    border-radius: 6px;
    background: #181c24;
    padding: 3px;
}
QTabBar::tab {
    background: #1e232d;
    color: #94a3b8;
    padding: 5px 8px;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}
QTabBar::tab:selected {
    background: #2563eb;
    color: #ffffff;
    font-weight: bold;
}
QGroupBox {
    border: 1px solid #28303d;
    border-radius: 6px;
    margin-top: 9px;
    padding-top: 9px;
    font-weight: bold;
    color: #93c5fd;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #242b38;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 4px 7px;
    color: #e2e8f0;
}
QPushButton:hover {
    background-color: #2f3a4d;
    border-color: #60a5fa;
}
QPushButton:pressed {
    background-color: #1d4ed8;
}
QPushButton:checked {
    background-color: #2563eb;
    border-color: #60a5fa;
    color: #ffffff;
    font-weight: bold;
}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #1e2430;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 3px 5px;
    color: #f1f5f9;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #28303d;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #3b82f6;
    border: 1px solid #93c5fd;
    width: 14px;
    margin: -4px 0;
    border-radius: 7px;
}
QSlider::sub-page:horizontal {
    background: #2563eb;
    border-radius: 3px;
}
"""


class ControlPanel(QWidget):
    reloadRequested = Signal()
    componentChanged = Signal(str)
    leftCardChanged = Signal(int)
    rightCardChanged = Signal(int)
    clusterPropChanged = Signal(str, object)
    wsBroadcastRequested = Signal(str)
    builtinSrCamChanged = Signal(int)
    srForceCutoutChanged = Signal(bool)

    def __init__(self, ds, save_settings, parent=None, sr_sim=None, sr_proj_sim=None, adas_ds=None):
        super().__init__(parent)
        self.ds = ds
        self.save_settings = save_settings
        self.sr_sim = sr_sim
        self.sr_proj_sim = sr_proj_sim
        self.adas_ds = adas_ds
        self.setStyleSheet(DARK_STYLE)

        self._sim_tick = 0
        self._polling_cbs = []

        self._drive_timer = QTimer(self)
        self._drive_timer.setInterval(200)
        self._drive_timer.timeout.connect(self._on_drive_sim_tick)

        self._tl_timer = QTimer(self)
        self._tl_timer.setInterval(1000)
        self._tl_timer.timeout.connect(self._on_tl_tick)

        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(5, 5, 5, 5)
        root.setSpacing(5)

        # 1. 一键实车场景
        scene_box = QGroupBox("🚗 一键上车实车工况")
        sg = QGridLayout(scene_box)
        sg.setSpacing(4)

        presets = [
            ("🌃 夜间智驾(默认)", self.preset_night_elevated),
            ("☀️ 白天城市巡航", self.preset_day_city),
            ("🔥 SPORT运动模式", self.preset_sport_hev),
            ("⚡ 直流快充界面", self.preset_charging),
            ("🔧 黄色扳手保养", self.preset_maintenance_popup),
            ("🏁 熄火行程总结", self.preset_power_off_trip),
        ]
        for idx, (label, fn) in enumerate(presets):
            b = QPushButton(label)
            b.clicked.connect(fn)
            sg.addWidget(b, idx // 3, idx % 3)

        self.btn_auto_drive = QPushButton("▶️ 启动实车动态行驶演示 (车速/功率/转速/红绿灯自动联动)")
        self.btn_auto_drive.setCheckable(True)
        self.btn_auto_drive.toggled.connect(self._toggle_auto_drive)
        sg.addWidget(self.btn_auto_drive, 2, 0, 1, 3)

        btn_boot_full = QPushButton("🎬 OK开机+入场")
        btn_boot_full.setToolTip("播放原厂 75 帧 OK 上电动画，结束后自动衔接主界面分层入场动效")
        btn_boot_full.clicked.connect(self.demo_power_on_anim)
        btn_boot_fast = QPushButton("⚡ 仅看上电入场")
        btn_boot_fast.setToolTip("跳过 75 帧开机 LOGO，直接演示上电结束后的主界面分层入场动效")
        btn_boot_fast.clicked.connect(self.demo_power_on_entry_only)
        btn_off_trip = QPushButton("🌙 熄火→行程总结")
        btn_off_trip.setToolTip("从行车状态一键熄火下电，演示行车界面退场 + 本次行程总结入场动效")
        btn_off_trip.clicked.connect(self.demo_power_off_summary)
        sg.addWidget(btn_boot_full, 3, 0)
        sg.addWidget(btn_boot_fast, 3, 1)
        sg.addWidget(btn_off_trip, 3, 2)

        btn_map_simple = QPushButton("🧭 简易导航")
        btn_map_simple.setToolTip("一键切到右侧简易导航卡片（可在【左右菜单】页切换有引导/无引导提示态）")
        btn_map_simple.clicked.connect(lambda: self.apply_navi_preview(2))
        btn_map_small = QPushButton("🗺️ 小屏地图")
        btn_map_small.setToolTip("一键切到右侧小屏地图模式（透过真实 OpacityMask 显示底层仿真地图）")
        btn_map_small.clicked.connect(lambda: self.apply_navi_preview(3))
        btn_map_full = QPushButton("🌍 全屏地图")
        btn_map_full.setToolTip("一键切到全屏地图模式（带右侧独立信息卡片，可在【左右菜单】页切换巡航/引导态）")
        btn_map_full.clicked.connect(lambda: self.apply_navi_preview(4))
        sg.addWidget(btn_map_simple, 4, 0)
        sg.addWidget(btn_map_small, 4, 1)
        sg.addWidget(btn_map_full, 4, 2)
        root.addWidget(scene_box)

        # 2. 五大分页总控
        tabs = QTabWidget()
        tabs.addTab(self._wrap_scroll(self._build_core_tab()), "核心表盘")
        tabs.addTab(self._wrap_scroll(self._build_lights_tab()), "全套指示灯")
        tabs.addTab(self._wrap_scroll(self._build_menus_tab()), "左右菜单")
        tabs.addTab(self._wrap_scroll(self._build_adas_tl_tab()), "🛣️SR/智驾")
        tabs.addTab(self._wrap_scroll(self._build_popup_trip_tab()), "🔔全区弹窗")
        tabs.addTab(self._wrap_scroll(self._build_fullscreen_tab()), "⚡特种全屏")
        root.addWidget(tabs, 1)
        self._sync_sr_slot_ui()

    def _wrap_scroll(self, widget):
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(widget)
        return sc

    # =========================================================================
    # Tab 1: 核心表盘 (方位、时间、温度、驾驶模式、挡位、车速、电油续航、总里程)
    # =========================================================================
    def _build_core_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # 1. 电源、昼夜、驾驶模式、车型
        g_top = QGroupBox("🧭 顶栏状态：电源 / 昼夜 / 驾驶模式 / 方位 / 时间 / 温度")
        gl = QGridLayout(g_top)

        self.cb_power = QComboBox()
        self.cb_power.addItems(["ON 点火上电", "OFF 熄火下电"])
        self.cb_power.currentIndexChanged.connect(self._on_power_changed)
        gl.addWidget(QLabel("电源:"), 0, 0)
        gl.addWidget(self.cb_power, 0, 1)

        self.cb_day_night = QComboBox()
        self.cb_day_night.addItems(["🌙 黑夜模式 (Night)", "☀️ 白天模式 (Day)"])
        self.cb_day_night.currentIndexChanged.connect(
            lambda i: self.ds.set_value("dayNightMode", 2 if i == 0 else 1)
        )
        gl.addWidget(QLabel("昼夜:"), 0, 2)
        gl.addWidget(self.cb_day_night, 0, 3)

        self.cb_drive_mode = QComboBox()
        self._drive_modes = [
            ("标准 (NORMAL)", 1), ("经济 (ECO)", 2), ("运动 (SPORT)", 3),
            ("雪地 (SNOW)", 4), ("沙地 (SAND)", 5), ("泥泞 (MUD)", 6),
            ("山地 (MOUNTAIN)", 7), ("智能 (SMART)", 9), ("自定义 (CUSTOM)", 10),
            ("极限续航 (MAX)", 13),
        ]
        for txt, _ in self._drive_modes:
            self.cb_drive_mode.addItem(txt)
        self.cb_drive_mode.currentIndexChanged.connect(self._on_drive_mode_combo_changed)
        gl.addWidget(QLabel("驾驶模式:"), 1, 0)
        gl.addWidget(self.cb_drive_mode, 1, 1)

        self.cb_veh_type = QComboBox()
        self.cb_veh_type.addItems(["DM-i 混动 (电+油)", "EV 纯电 (单电表)"])
        self.cb_veh_type.currentIndexChanged.connect(
            lambda i: self.ds.set_value("vehicleType", 3 if i == 0 else 0)
        )
        gl.addWidget(QLabel("动力类型:"), 1, 2)
        gl.addWidget(self.cb_veh_type, 1, 3)

        # 东南西北方位
        self.cb_dir = QComboBox()
        self._dirs = [
            ("隐藏 (0)", 0), ("北 (1)", 1), ("东北 (2)", 2), ("东 (3)", 3), ("东南 (4)", 4),
            ("南 (5)", 5), ("西南 (6)", 6), ("西 (7)", 7), ("西北 (8)", 8),
        ]
        for txt, _ in self._dirs:
            self.cb_dir.addItem(txt)
        self.cb_dir.setCurrentIndex(4)
        self.cb_dir.currentIndexChanged.connect(
            lambda i: self.ds.set_value("direction", self._dirs[i][1])
        )
        gl.addWidget(QLabel("指南针方位:"), 2, 0)
        gl.addWidget(self.cb_dir, 2, 1)

        # 时间制式
        self.cb_time_fmt = QComboBox()
        self.cb_time_fmt.addItems(["24小时制", "12小时制(上下午)", "隐藏时间"])
        self.cb_time_fmt.currentIndexChanged.connect(self._on_time_fmt_changed)
        gl.addWidget(QLabel("顶栏时间:"), 2, 2)
        gl.addWidget(self.cb_time_fmt, 2, 3)

        # 车外温度
        self.sp_temp = QSpinBox()
        self.sp_temp.setRange(-40, 60)
        self.sp_temp.setValue(23)
        self.sp_temp.setSuffix(" °C")
        self.sp_temp.valueChanged.connect(lambda v: self.ds.set_value("outsideTemperatureVal", int(v)))
        chk_temp = QCheckBox("显示温度")
        chk_temp.setChecked(True)
        chk_temp.toggled.connect(lambda c: self.ds.set_value("outsideTemperatureVisible", 1 if c else 0))
        gl.addWidget(QLabel("车外温度:"), 3, 0)
        gl.addWidget(self.sp_temp, 3, 1)
        gl.addWidget(chk_temp, 3, 2, 1, 2)

        lay.addWidget(g_top)

        # 2. 挡位与驻车联动
        g_gear = QGroupBox("⚙️ 挡位控制 (P / R / N / D) & 样式切换")
        gr = QGridLayout(g_gear)
        gear_row = QHBoxLayout()
        self._gear_btns = {}
        for label, gval in [("P 驻车", 1), ("R 倒车", 2), ("N 空挡", 3), ("D 前进", 4)]:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(gval == 4)
            b.clicked.connect(lambda checked, v=gval: self._set_gear(v))
            self._gear_btns[gval] = b
            gear_row.addWidget(b)
        gr.addLayout(gear_row, 0, 0, 1, 4)

        cb_gear_style = QComboBox()
        cb_gear_style.addItems(["7.0 底栏 PRND 横排挡位", "5.1 顶栏独立挡位图标"])
        cb_gear_style.currentIndexChanged.connect(
            lambda i: self.clusterPropChanged.emit("dangwei", 1 if i == 0 else 0)
        )
        gr.addWidget(QLabel("挡位样式:"), 1, 0)
        gr.addWidget(cb_gear_style, 1, 1, 1, 3)
        lay.addWidget(g_gear)

        # 2.5 油门 / 刹车踏板深浅实时仿真
        g_pedal = QGroupBox("🦶 油门 / 刹车踏板深浅仿真（实时联动车速 / 功率 / 转速 / 刹车灯 / 能量流）")
        pdl = QGridLayout(g_pedal)
        pdl.setSpacing(5)

        self._pedal_speed_f = float(self.ds.get_value("speed") or 68.0)
        self._pedal_power_f = float(self.ds.get_value("power") or 22.0)
        self._pedal_throttle_hold = False
        self._pedal_brake_hold = False
        self._pedal_rebounding = False
        self._pedal_active_brake_light = False

        self.lb_throttle = QLabel("油门深浅: 0%")
        self.sl_throttle = QSlider(Qt.Horizontal)
        self.sl_throttle.setRange(0, 100)
        self.sl_throttle.setValue(0)
        self.sl_throttle.setStyleSheet(
            "QSlider::groove:horizontal { height: 6px; background: #1e293b; border-radius: 3px; }"
            "QSlider::sub-page:horizontal { background: #10b981; border-radius: 3px; }"
            "QSlider::handle:horizontal { width: 14px; margin: -4px 0; background: #34d399; border-radius: 7px; }"
        )
        self.sl_throttle.valueChanged.connect(self._on_throttle_changed)
        self.sl_throttle.sliderPressed.connect(lambda: setattr(self, "_pedal_throttle_hold", True))
        self.sl_throttle.sliderReleased.connect(self._on_throttle_released)
        pdl.addWidget(self.lb_throttle, 0, 0, 1, 1)
        pdl.addWidget(self.sl_throttle, 0, 1, 1, 3)

        self.lb_brake = QLabel("刹车深浅: 0%")
        self.sl_brake = QSlider(Qt.Horizontal)
        self.sl_brake.setRange(0, 100)
        self.sl_brake.setValue(0)
        self.sl_brake.setStyleSheet(
            "QSlider::groove:horizontal { height: 6px; background: #1e293b; border-radius: 3px; }"
            "QSlider::sub-page:horizontal { background: #ef4444; border-radius: 3px; }"
            "QSlider::handle:horizontal { width: 14px; margin: -4px 0; background: #f87171; border-radius: 7px; }"
        )
        self.sl_brake.valueChanged.connect(self._on_brake_changed)
        self.sl_brake.sliderPressed.connect(lambda: setattr(self, "_pedal_brake_hold", True))
        self.sl_brake.sliderReleased.connect(self._on_brake_released)
        pdl.addWidget(self.lb_brake, 1, 0, 1, 1)
        pdl.addWidget(self.sl_brake, 1, 1, 1, 3)

        # 快捷点踩/长按按钮（按住踩下，松手若开启自动回弹则自动归零）
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        for txt, kind, val in [
            ("⚡ 轻踩35%", "throttle", 35),
            ("🚀 地板油", "throttle", 100),
            ("🛑 轻刹30%", "brake", 30),
            ("🚨 急刹100%", "brake", 100),
        ]:
            b = QPushButton(txt)
            b.pressed.connect(lambda k=kind, v=val: self._press_pedal_preset(k, v))
            b.released.connect(lambda k=kind: self._release_pedal_preset(k))
            btn_row.addWidget(b)
        pdl.addLayout(btn_row, 2, 0, 1, 4)

        opt_row = QHBoxLayout()
        self.chk_pedal_rebound = QCheckBox("松手自动回弹")
        self.chk_pedal_rebound.setChecked(True)
        self.chk_pedal_coast = QCheckBox("松油滑行减速")
        self.chk_pedal_coast.setChecked(False)
        self.chk_pedal_coast.toggled.connect(self._ensure_pedal_timer)
        self.lb_pedal_state = QLabel("待命（手动滑块自由控制）")
        self.lb_pedal_state.setStyleSheet("color: #94a3b8; font-size: 11px;")
        opt_row.addWidget(self.chk_pedal_rebound)
        opt_row.addWidget(self.chk_pedal_coast)
        opt_row.addStretch()
        opt_row.addWidget(self.lb_pedal_state)
        pdl.addLayout(opt_row, 3, 0, 1, 4)

        lay.addWidget(g_pedal)

        # 20Hz 踏板物理联动定时器
        self._pedal_timer = QTimer(self)
        self._pedal_timer.setInterval(50)
        self._pedal_timer.timeout.connect(self._pedal_physics_tick)

        # 3. 车速、功率、转速、SOC、油量、总里程
        g_val = QGroupBox("📊 速度 / 功率 / 转速 / 油电续航 / 总里程 ODO")
        vl = QGridLayout(g_val)
        self.sl_speed, self.lb_speed = self._add_slider(
            vl, 0, "车速(km/h)", 0, 220, 68, self._on_manual_speed_changed
        )
        self.sl_power, self.lb_power = self._add_slider(
            vl, 1, "瞬时功率(kW)", -60, 160, 22, self._on_kw_changed
        )
        self.sl_motor_rpm, self.lb_motor_rpm = self._add_slider(
            vl, 2, "电机转速(RPM)", 0, 18000, 4680, lambda v: self.clusterPropChanged.emit("frontMotorRpm", int(v))
        )
        self.sl_eng_rpm, self.lb_eng_rpm = self._add_slider(
            vl, 3, "发动机转速", 0, 6000, 0, self._on_eng_rpm_changed
        )
        self.sl_soc, _ = self._add_slider(
            vl, 4, "电量 SOC(%)", 0, 100, 86,
            lambda v: (self.ds.set_value("powerBatterySoc", int(v)), self.ds.set_value("energyFlowBattery", int(v)))
        )
        self.sl_soc_mile, _ = self._add_slider(
            vl, 5, "纯电续航(km)", 0, 600, 105, lambda v: self.ds.set_value("socMile", int(v))
        )
        self.sl_fuel_pct, _ = self._add_slider(
            vl, 6, "燃油百分比(%)", 0, 100, 78, lambda v: self.ds.set_value("fuelPercent", int(v))
        )
        self.sl_fuel_mile, _ = self._add_slider(
            vl, 7, "燃油续航(km)", 0, 1200, 695, lambda v: self.ds.set_value("fuelMile", int(v))
        )

        cb_licheng = QCheckBox("底栏同时显示分项续航/油百分比 (licheng=1)")
        cb_licheng.toggled.connect(lambda c: self.clusterPropChanged.emit("licheng", 1 if c else 0))
        vl.addWidget(cb_licheng, 8, 0, 1, 4)

        self.cb_odo_type = QComboBox()
        self.cb_odo_type.addItems(["总里程 (1)", "里程1 (2)", "里程2 (3)", "HEV里程 (4)", "EV里程 (5)", "隐藏 (0)"])
        odo_vals = [1, 2, 3, 4, 5, 0]
        self.cb_odo_type.currentIndexChanged.connect(lambda i: self.ds.set_value("odoIndex", odo_vals[i]))
        self.sp_odo = QSpinBox()
        self.sp_odo.setRange(0, 999999)
        self.sp_odo.setValue(18560)
        self.sp_odo.setSuffix(" km")
        self.sp_odo.valueChanged.connect(lambda v: self.ds.set_value("odoValue", int(v)))
        vl.addWidget(QLabel("右下里程:"), 9, 0)
        vl.addWidget(self.cb_odo_type, 9, 1)
        vl.addWidget(self.sp_odo, 9, 2, 1, 2)

        # 底栏低电量 / 低油量告警（还原 DM-i 实车低油橙黄常亮 + 红条 + "---"）
        self.chk_low_bat_alarm = QCheckBox("🪫 底栏低电量红条+闪灯")
        self.chk_low_bat_alarm.toggled.connect(self._on_low_bat_alarm_toggled)
        self.chk_low_fuel_alarm = QCheckBox("⛽ 底栏低油量(橙黄常亮+---)")
        self.chk_low_fuel_alarm.toggled.connect(self._on_low_fuel_alarm_toggled)
        vl.addWidget(self.chk_low_bat_alarm, 10, 0, 1, 2)
        vl.addWidget(self.chk_low_fuel_alarm, 10, 2, 1, 2)

        lay.addWidget(g_val)

        # 4. 🌐 语言与计量单位切换
        g_unit = QGroupBox("🌐 语言与计量单位 (中/英 · km/mph · kW/HP · °C/°F · 胎压)")
        ul = QGridLayout(g_unit)
        ul.setSpacing(4)

        cb_lang = QComboBox()
        cb_lang.addItems(["简体中文 (1)", "English (2)"])
        cb_lang.currentIndexChanged.connect(lambda i: self.ds.set_value("language", 1 if i == 0 else 2))
        ul.addWidget(QLabel("语言:"), 0, 0)
        ul.addWidget(cb_lang, 0, 1)

        cb_spd_u = QComboBox()
        cb_spd_u.addItems(["km/h · km (0)", "mph · miles (1)"])
        cb_spd_u.currentIndexChanged.connect(self._on_speed_unit_changed)
        ul.addWidget(QLabel("车速/里程:"), 0, 2)
        ul.addWidget(cb_spd_u, 0, 3)

        cb_pwr_u = QComboBox()
        cb_pwr_u.addItems(["kW (0)", "HP (1)"])
        cb_pwr_u.currentIndexChanged.connect(lambda i: self.ds.set_value("powerUnit", int(i)))
        ul.addWidget(QLabel("功率单位:"), 1, 0)
        ul.addWidget(cb_pwr_u, 1, 1)

        cb_tmp_u = QComboBox()
        cb_tmp_u.addItems(["°C 摄氏 (0)", "°F 华氏 (1)"])
        cb_tmp_u.currentIndexChanged.connect(
            lambda i: (self.ds.set_value("outsideTemperatureUnit", int(i)), self.ds.set_value("tireTempUnit", int(i)))
        )
        ul.addWidget(QLabel("温度单位:"), 1, 2)
        ul.addWidget(cb_tmp_u, 1, 3)

        cb_tp_u = QComboBox()
        cb_tp_u.addItems(["bar (1)", "psi (2)", "kPa (3)"])
        cb_tp_u.currentIndexChanged.connect(lambda i: self.ds.set_value("tirePressureUnit", i + 1))
        ul.addWidget(QLabel("胎压单位:"), 2, 0)
        ul.addWidget(cb_tp_u, 2, 1)

        lay.addWidget(g_unit)
        lay.addStretch()
        return w

    # =========================================================================
    # Tab 2: 全套指示灯 (所有常驻灯 + 驻车EPB/AVH + 安全带 + 近远光 + 轮巡故障灯)
    # =========================================================================
    def _build_lights_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # 1. 转向、EV/HEV、OK、驻车、安全带、近远光
        g_perm = QGroupBox("💡 常驻指示灯 (转向 / 近远光 / EV·HEV / 安全带 / 驻车情况)")
        pl = QGridLayout(g_perm)

        self.btn_lturn = QPushButton("⬅️ 左转向灯")
        self.btn_lturn.setCheckable(True)
        self.btn_lturn.toggled.connect(self._on_left_turn)
        self.btn_rturn = QPushButton("➡️ 右转向灯")
        self.btn_rturn.setCheckable(True)
        self.btn_rturn.toggled.connect(self._on_right_turn)
        self.btn_hazard = QPushButton("⚠️ 双闪应急灯")
        self.btn_hazard.setCheckable(True)
        self.btn_hazard.toggled.connect(self._on_hazard)
        pl.addWidget(self.btn_lturn, 0, 0)
        pl.addWidget(self.btn_rturn, 0, 1)
        pl.addWidget(self.btn_hazard, 0, 2)

        # 常用常驻图标独立开关
        perm_switches = [
            ("OK Ready灯", "okLight", True, None),
            ("绿 EV 灯", "evLight", True, None),
            ("HEV 混动灯", "hevLight", False, None),
            ("示宽小灯", "smallOrSwitchLight", True, "posBeamState"),
            ("近光灯", "lowBeamLight", True, "dippedBeamState"),
            ("远光灯", "highBeamLight", False, "highBeamState"),
            ("智能远近光", "hmaFarNearIndicatorLight", False, None),
            ("后雾灯", "rearFogLight", False, "rearFogBeamState"),
            ("充电枪连接灯", "chargeConnectLight", False, None),
            ("安全带未系(红)", "seatBeltLight", False, None),
            ("EPB电子驻车(P)", "epbStatusLight", False, None),
            ("制动系统故障(!)", "brakeFaultLight", False, None),
        ]
        self._perm_checkboxes = {}
        for idx, (label, prop, def_on, beam_prop) in enumerate(perm_switches):
            cb = QCheckBox(label)
            cb.setChecked(def_on)
            def _make_handler(p, bp):
                def _h(checked):
                    self.ds.set_value(p, 1 if checked else 0)
                    if bp:
                        self.ds.set_value(bp, 1 if checked else 0)
                return _h
            cb.toggled.connect(_make_handler(prop, beam_prop))
            self._perm_checkboxes[prop] = cb
            pl.addWidget(cb, 1 + idx // 3, idx % 3)

        # 自动驻车 AVH 状态 (灭 / 白色待命 / 绿色激活) + 安全带闪烁模式 + 限速牌
        row_avh = 5
        cb_avh = QComboBox()
        cb_avh.addItems(["AVH 绿色激活", "AVH 白色待命", "AVH 关闭"])
        cb_avh.currentIndexChanged.connect(self._on_avh_changed)
        pl.addWidget(QLabel("自动驻车AVH:"), row_avh, 0)
        pl.addWidget(cb_avh, row_avh, 1, 1, 2)

        chk_tsr = QCheckBox("限速牌识别")
        chk_tsr.setChecked(True)
        chk_tsr.toggled.connect(lambda c: self.ds.set_value("limitTrafficSignRecognitionLight", 1 if c else 0))
        sp_tsr = QSpinBox()
        sp_tsr.setRange(20, 140)
        sp_tsr.setSingleStep(10)
        sp_tsr.setValue(80)
        sp_tsr.valueChanged.connect(lambda v: self.ds.set_value("limitTrafficSymbolValue", int(v)))
        pl.addWidget(chk_tsr, row_avh + 1, 0)
        pl.addWidget(QLabel("限速值:"), row_avh + 1, 1)
        pl.addWidget(sp_tsr, row_avh + 1, 2)

        chk_force_ev = QCheckBox("强制 EV (蓝)")
        chk_force_ev.setChecked(False)
        def _on_force_ev(checked):
            self.ds.set_value("evLightColor", 5 if checked else 0)
            if checked:
                self.ds.set_value("evLight", 1)
                self.ds.set_value("hevLight", 0)
                if "evLight" in self._perm_checkboxes:
                    self._perm_checkboxes["evLight"].blockSignals(True)
                    self._perm_checkboxes["evLight"].setChecked(True)
                    self._perm_checkboxes["evLight"].blockSignals(False)
                if "hevLight" in self._perm_checkboxes:
                    self._perm_checkboxes["hevLight"].blockSignals(True)
                    self._perm_checkboxes["hevLight"].setChecked(False)
                    self._perm_checkboxes["hevLight"].blockSignals(False)
        chk_force_ev.toggled.connect(_on_force_ev)
        self._chk_force_ev = chk_force_ev
        pl.addWidget(chk_force_ev, row_avh + 2, 0, 1, 2)

        lay.addWidget(g_perm)

        # 2. 43路故障与功能轮巡指示灯 (左右 B1~B6 槽位真实轮巡)
        g_poll = QGroupBox("⚠️ 故障与状态轮巡灯 (真实6槽位B1~B6自动排布/轮播)")
        ql = QGridLayout(g_poll)

        btn_all_on = QPushButton("🔆 一键全亮自检 (检视全部图标)")
        btn_all_on.clicked.connect(lambda: self._set_all_polling(True))
        btn_all_off = QPushButton("🌑 一键全部熄灭")
        btn_all_off.clicked.connect(lambda: self._set_all_polling(False))
        ql.addWidget(btn_all_on, 0, 0, 1, 2)
        ql.addWidget(btn_all_off, 0, 2)

        polling_items = [
            ("前雾灯", "frontFogLight"),
            ("主警告三角!", "masterAlert"),
            ("胎压故障", "tireFaultLight"),
            ("ABS防抱死", "absLight"),
            ("ESP车身稳定", "espFaultLight"),
            ("ESP OFF", "espOffLight"),
            ("安全气囊SRS", "srsLight"),
            ("发动机故障", "engineLight"),
            ("动力系统故障", "powerSysFaultLight"),
            ("动力电池故障", "powerBattaryFaultLight"),
            ("动力电池过热", "powerBattaryOverheatLight"),
            ("电机过热", "motorOverheatLight"),
            ("低压蓄电池", "lvpsLight"),
            ("转向助力EPS", "epsFaultLight"),
            ("水温过高", "coolantLight"),
            ("功率受限龟灯", "powerLimitLight"),
            ("陡坡缓降HDC", "steepDescentLight"),
            ("AEB紧急制动", "aebIndicatorLight"),
            ("LKA车道保持", "lkaIndicatorLight"),
            ("BSD盲区监测", "bsdIndicatorLight"),
            ("DMS疲劳监测", "dmsLight"),
            ("智能钥匙故障", "smartKeyLight"),
            ("对外放电灯", "dischargeLight"),
            ("儿童遗忘提醒", "childMonitorLight"),
        ]
        self._polling_cbs.clear()
        for idx, (label, prop) in enumerate(polling_items):
            cb = QCheckBox(label)
            cb.toggled.connect(lambda c, p=prop: self.ds.set_value(p, 1 if c else 0))
            self._polling_cbs.append(cb)
            ql.addWidget(cb, 1 + idx // 3, idx % 3)

        lay.addWidget(g_poll)
        lay.addStretch()
        return w

    # =========================================================================
    # Tab 3: 左右菜单卡片 & 胎压 & 音乐 & 导航
    # =========================================================================
    def _build_menus_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # 1. 左侧 10 张卡片切换 + 方向盘按键
        g_left = QGroupBox("⬅️ 左侧行车信息菜单 (10张卡片直达)")
        ll = QGridLayout(g_left)

        self.cb_left_card = QComboBox()
        self.cb_left_card.addItems([
            "0 - 胎压监测 (四轮胎压+胎温)",
            "1 - 最近50公里平均能耗",
            "2 - 累计平均能耗",
            "3 - 瞬时油耗圆弧表",
            "4 - 累计燃油消耗 & 外接充电量",
            "5 - 左侧多媒体小卡",
            "6 - 实时功率动态曲线 (7.0卡片)",
            "7 - 全景动态能量流小车",
            "8 - 电机/发动机转速表卡片",
            "9 - 悬浮琉璃双环转速表 (电机18000+发动机6000)",
        ])
        self.cb_left_card.currentIndexChanged.connect(lambda i: self.leftCardChanged.emit(i))
        ll.addWidget(QLabel("选择左卡:"), 0, 0)
        ll.addWidget(self.cb_left_card, 0, 1, 1, 3)

        chk_left_vis = QCheckBox("显示左侧卡片")
        chk_left_vis.setChecked(True)
        chk_left_vis.toggled.connect(lambda c: self.clusterPropChanged.emit("leftinfoEnabled", 1 if c else 0))
        ll.addWidget(chk_left_vis, 1, 0, 1, 2)

        btn_l_roll = QPushButton("🔄 模拟左菜单键轮换")
        btn_l_roll.clicked.connect(
            lambda: self.ds.emit_plugin_msg(self.ds.get_value("SEND_MSG_ID_LEFT_KEY_MENU_PRESS", 2), 1)
        )
        ll.addWidget(btn_l_roll, 1, 2, 1, 2)
        lay.addWidget(g_left)

        # 2. 右侧 5 张卡片切换
        g_right = QGroupBox("➡️ 右侧多媒体 / 导航 / 设置 / 加速计时 / 功率双环菜单")
        rl = QGridLayout(g_right)

        self.cb_right_card = QComboBox()
        self.cb_right_card.addItems([
            "0 - 多媒体卡片 (专辑封面/汽水音乐/歌名)",
            "1 - 导航卡片 (路口转向箭头+路名+距离)",
            "2 - 超速提醒设置卡片",
            "3 - 百公里加速计时器卡片",
            "4 - 悬浮琉璃双环功率表 (功率-60~160kW+油耗)",
        ])
        self.cb_right_card.currentIndexChanged.connect(lambda i: self.rightCardChanged.emit(i))
        rl.addWidget(QLabel("选择右卡:"), 0, 0)
        rl.addWidget(self.cb_right_card, 0, 1, 1, 3)

        # 多媒体控制
        self.cb_media_src = QComboBox()
        self._media_sources = [
            ("汽水音乐 (0x21)", 0x21), ("Apple Music (0x22)", 0x22),
            ("Bilibili (0x23)", 0x23), ("QQ音乐 (0x15)", 0x15),
            ("网易云音乐 (0x14)", 0x14), ("酷狗音乐 (0xD)", 0xD),
            ("蓝牙音乐 (0x6)", 0x6), ("FM收音机 (0x7)", 0x7),
        ]
        for lbl, _ in self._media_sources:
            self.cb_media_src.addItem(lbl)
        self.cb_media_src.currentIndexChanged.connect(
            lambda i: self.ds.set_value("mediaSourceType", self._media_sources[i][1])
        )
        rl.addWidget(QLabel("音乐音源:"), 1, 0)
        rl.addWidget(self.cb_media_src, 1, 1, 1, 3)

        ed_song = QLineEdit("晚风心里吹")
        ed_song.textChanged.connect(lambda t: self.ds.set_value("mediaTitle", t))
        ed_singer = QLineEdit("阿细")
        ed_singer.textChanged.connect(lambda t: self.ds.set_value("mediaMusicSigner", t))
        rl.addWidget(QLabel("歌曲:"), 2, 0)
        rl.addWidget(ed_song, 2, 1)
        rl.addWidget(QLabel("歌手:"), 2, 2)
        rl.addWidget(ed_singer, 2, 3)

        chk_btm_music = QCheckBox("底栏同步显示歌名图标 (meiti=1)")
        chk_btm_music.toggled.connect(lambda c: self.clusterPropChanged.emit("meiti", 1 if c else 0))
        chk_pause = QCheckBox("音乐暂停态")
        chk_pause.toggled.connect(lambda c: self.ds.set_value("multimediaPlayStatus", 2 if c else 1))
        rl.addWidget(chk_btm_music, 3, 0, 1, 2)
        rl.addWidget(chk_pause, 3, 2, 1, 2)

        # 导航参数控制
        self.cb_navi_mode = QComboBox()
        self.cb_navi_mode.addItems(["简易导航卡片 (2)", "关闭导航 (1)", "小屏地图 (3)", "全屏地图 (4)"])
        self._navi_vals = [2, 1, 3, 4]
        self.cb_navi_mode.currentIndexChanged.connect(self._on_navi_mode_combo_changed)
        rl.addWidget(QLabel("导航模式:"), 4, 0)
        rl.addWidget(self.cb_navi_mode, 4, 1)

        self.sp_nav_dis = QSpinBox()
        self.sp_nav_dis.setRange(0, 50000)
        self.sp_nav_dis.setSingleStep(50)
        self.sp_nav_dis.setValue(360)
        self.sp_nav_dis.setSuffix(" m")
        self.sp_nav_dis.valueChanged.connect(lambda v: self.ds.set_value("nextRoadDisAuto", int(v)))
        rl.addWidget(QLabel("路口距离:"), 4, 2)
        rl.addWidget(self.sp_nav_dis, 4, 3)

        self.ed_road = QLineEdit("深南大道")
        self.ed_road.textChanged.connect(lambda t: self.ds.set_value("nextRoadName", t))
        self.cb_turn_icon = QComboBox()
        self._turn_icons = [("右转 (2)", 2), ("左转 (1)", 1), ("直行 (11)", 11), ("左前方 (4)", 4), ("右前方 (6)", 6), ("无转向 (0)", 0)]
        for txt, _ in self._turn_icons:
            self.cb_turn_icon.addItem(txt)
        self.cb_turn_icon.currentIndexChanged.connect(
            lambda i: self.ds.set_value("turnIconId", self._turn_icons[i][1])
        )
        rl.addWidget(QLabel("下个路名:"), 5, 0)
        rl.addWidget(self.ed_road, 5, 1)
        rl.addWidget(QLabel("转向标:"), 5, 2)
        rl.addWidget(self.cb_turn_icon, 5, 3)

        self.cb_navi_state = QComboBox()
        self.cb_navi_state.addItems(["0 - 待机/巡航(全屏带右卡)", "1 - 导航巡航(全屏带右卡)", "2 - 引导中(全屏右侧挖孔)"])
        self.cb_navi_state.setCurrentIndex(0)
        self.cb_navi_state.currentIndexChanged.connect(lambda i: self.ds.set_value("naviState", int(i)))
        rl.addWidget(QLabel("导航状态:"), 6, 0)
        rl.addWidget(self.cb_navi_state, 6, 1)

        self.cb_full_right_card = QComboBox()
        self.cb_full_right_card.addItems(["0 - 多媒体卡片", "1 - 胎压卡片", "2 - 50km能耗", "3 - 累计能耗", "4 - 行程功率"])
        self.cb_full_right_card.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("navirightInfo", int(i)))
        rl.addWidget(QLabel("全屏右卡:"), 6, 2)
        rl.addWidget(self.cb_full_right_card, 6, 3)

        btn_simple_empty = QPushButton("🧪 测简易导航无引导态(显示提示卡)")
        btn_simple_empty.clicked.connect(self._test_simple_navi_empty)
        btn_simple_guided = QPushButton("🧭 恢复简易导航引导数据")
        btn_simple_guided.clicked.connect(self._test_simple_navi_guided)
        rl.addWidget(btn_simple_empty, 7, 0, 1, 2)
        rl.addWidget(btn_simple_guided, 7, 2, 1, 2)

        lay.addWidget(g_right)

        # 3. 四轮胎压实时调节
        g_tpms = QGroupBox("🛞 四轮胎压数值 (bar) 与低压告警模拟")
        tl = QGridLayout(g_tpms)
        self._tpms_spins = {}
        for idx, (lbl, v_prop, c_prop, w_prop, f_prop) in enumerate([
            ("左前 LF", "lfTirePressureValue", "lfTirePressureColor", "lfWheelColor", "lfFlatTire"),
            ("右前 RF", "rfTirePressureValue", "rfTirePressureColor", "rfWheelColor", "rfFlatTire"),
            ("左后 LR", "lrTirePressureValue", "lrTirePressureColor", "lrWheelColor", "lrFlatTire"),
            ("右后 RR", "rrTirePressureValue", "rrTirePressureColor", "rrWheelColor", "rrFlatTire"),
        ]):
            sp = QDoubleSpinBox()
            sp.setRange(0.5, 3.5)
            sp.setSingleStep(0.1)
            sp.setDecimals(1)
            sp.setValue(2.5)
            self._tpms_spins[v_prop] = sp
            def _make_tp(vp, cp, wp, fp):
                def _upd(val):
                    self.ds.set_value(vp, f"{val:.1f}")
                    clr = 3 if val < 1.5 else (2 if val < 2.1 else 1)
                    self.ds.set_value(cp, clr)
                    self.ds.set_value(wp, clr)
                    self.ds.set_value(fp, 0 if val < 1.2 else 1)
                return _upd
            sp.valueChanged.connect(_make_tp(v_prop, c_prop, w_prop, f_prop))
            tl.addWidget(QLabel(lbl), idx // 2, (idx % 2) * 2)
            tl.addWidget(sp, idx // 2, (idx % 2) * 2 + 1)
        lay.addWidget(g_tpms)

        # 4. 📊 左侧能耗卡片实时数据 / 能量流工况 / 右侧超速提醒值
        g_ecard = QGroupBox("📊 左侧能耗卡片数据 / 能量流工况 / 右侧超速提醒")
        el = QGridLayout(g_ecard)
        el.setSpacing(4)

        sp_r50_p = QDoubleSpinBox()
        sp_r50_p.setRange(0.0, 99.9); sp_r50_p.setSingleStep(0.5); sp_r50_p.setValue(13.6)
        sp_r50_p.valueChanged.connect(lambda v: self.ds.set_value("recent50PowerValue", f"{v:.1f}"))
        el.addWidget(QLabel("50km电耗:"), 0, 0); el.addWidget(sp_r50_p, 0, 1)

        sp_r50_f = QDoubleSpinBox()
        sp_r50_f.setRange(0.0, 50.0); sp_r50_f.setSingleStep(0.2); sp_r50_f.setValue(1.2)
        sp_r50_f.valueChanged.connect(lambda v: self.ds.set_value("recent50FuelValue", f"{v:.1f}"))
        el.addWidget(QLabel("50km油耗:"), 0, 2); el.addWidget(sp_r50_f, 0, 3)

        sp_inst_f = QDoubleSpinBox()
        sp_inst_f.setRange(0.0, 50.0); sp_inst_f.setSingleStep(0.5); sp_inst_f.setValue(4.2)
        sp_inst_f.valueChanged.connect(lambda v: self.ds.set_value("instantFuelConsumeValue", round(v, 1)))
        el.addWidget(QLabel("瞬时油耗:"), 1, 0); el.addWidget(sp_inst_f, 1, 1)

        sp_acc_p = QDoubleSpinBox()
        sp_acc_p.setRange(0.0, 99.9); sp_acc_p.setSingleStep(0.5); sp_acc_p.setValue(14.1)
        sp_acc_p.valueChanged.connect(lambda v: self.ds.set_value("accAvgPowerValue", f"{v:.1f}"))
        el.addWidget(QLabel("累计电耗:"), 1, 2); el.addWidget(sp_acc_p, 1, 3)

        sp_ext_chg = QDoubleSpinBox()
        sp_ext_chg.setRange(0.0, 9999.9); sp_ext_chg.setSingleStep(10.0); sp_ext_chg.setValue(385.2)
        sp_ext_chg.valueChanged.connect(lambda v: self.ds.set_value("externalCharge", f"{v:.1f}"))
        el.addWidget(QLabel("外接充电:"), 2, 0); el.addWidget(sp_ext_chg, 2, 1)

        sp_spd_rem = QSpinBox()
        sp_spd_rem.setRange(0, 180); sp_spd_rem.setSingleStep(10); sp_spd_rem.setValue(120)
        sp_spd_rem.setSpecialValueText("关闭 (0)"); sp_spd_rem.setSuffix(" km/h")
        sp_spd_rem.valueChanged.connect(lambda v: self.ds.set_value("speedReminder", int(v)))
        el.addWidget(QLabel("超速提醒:"), 2, 2); el.addWidget(sp_spd_rem, 2, 3)

        ef_row = QHBoxLayout()
        ef_row.setSpacing(3)
        for lbl, key in [
            ("⚡纯电驱动", "ev"),
            ("🔥混动直驱", "hev"),
            ("♻️动能回收", "regen"),
            ("🔋驻车发电", "idle_chg"),
            ("🏔️四驱双驱", "awd"),
        ]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, k=key: self._apply_energy_flow_preset(k))
            ef_row.addWidget(b)
        el.addLayout(ef_row, 3, 0, 1, 4)

        lay.addWidget(g_ecard)
        lay.addStretch()
        return w

    # =========================================================================
    # Tab 4: 智驾 3D & 高阶红绿灯 & 车门
    # =========================================================================
    def _build_adas_tl_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # -1. 天神之眼 SR 投屏握手 (0x6D00/0x6D01) & RCC 内置天神 SR 预览工作台
        g_proj = QGroupBox("👁️ 天神之眼 SR 投屏 (0x6D00/0x6D01) & RCC 内置天神预览")
        pl = QGridLayout(g_proj)
        pl.setSpacing(5)

        btn_mode_lane = QPushButton("🛣️ 5.1三车道(Scene 0)")
        btn_mode_proj = QPushButton("👁️ 天神SR投屏(Scene 0)")
        btn_mode_builtin = QPushButton("🌌 RCC内置SR(Scene 1)")
        btn_mode_lane.clicked.connect(lambda: self._switch_sr_workbench_mode(0))
        btn_mode_proj.clicked.connect(lambda: self._switch_sr_workbench_mode(1))
        btn_mode_builtin.clicked.connect(lambda: self._switch_sr_workbench_mode(2))
        pl.addWidget(btn_mode_lane, 0, 0)
        pl.addWidget(btn_mode_proj, 0, 1)
        pl.addWidget(btn_mode_builtin, 0, 2)

        self.chk_sr_proj_cfg = QCheckBox("开启 cluster_config.json (adas_sr_projection=true)")
        self.chk_sr_proj_cfg.setToolTip("模拟 v27 libBydDataSourceForDi51Qt.so 读取 /cluster/cluster_config.json 开启投屏")
        self.chk_sr_proj_cfg.toggled.connect(self._on_sr_proj_cfg_toggled)
        pl.addWidget(self.chk_sr_proj_cfg, 1, 0, 1, 3)

        self.chk_sr_proj_auto = QCheckBox("自动握手回复 0x6D01 就绪")
        self.chk_sr_proj_auto.setChecked(True)
        self.chk_sr_proj_auto.toggled.connect(lambda c: self.sr_proj_sim.set_auto_ready(c) if self.sr_proj_sim else None)
        self.chk_sr_force_cutout = QCheckBox("强制透视底层 SR 预览")
        self.chk_sr_force_cutout.setToolTip("未修改 RCC 时也可临时透明化壁纸与三车道，提前预览 1920×720 底层天神 SR 效果")
        self.chk_sr_force_cutout.toggled.connect(lambda c: self.srForceCutoutChanged.emit(bool(c)))
        pl.addWidget(self.chk_sr_proj_auto, 2, 0, 1, 2)
        pl.addWidget(self.chk_sr_force_cutout, 2, 2, 1, 1)

        btn_proj_rdy = QPushButton("🟢 发送就绪(0x6D01=1)")
        btn_proj_stop = QPushButton("🔴 模拟停止/降级")
        btn_proj_stale = QPushButton("🧪 旧Token防误切")
        btn_proj_rdy.clicked.connect(lambda: self.sr_proj_sim.send_ready_now() if self.sr_proj_sim else None)
        btn_proj_stop.clicked.connect(lambda: self.sr_proj_sim.send_stop_now() if self.sr_proj_sim else None)
        btn_proj_stale.clicked.connect(lambda: self.sr_proj_sim.send_stale_token() if self.sr_proj_sim else None)
        pl.addWidget(btn_proj_rdy, 3, 0)
        pl.addWidget(btn_proj_stop, 3, 1)
        pl.addWidget(btn_proj_stale, 3, 2)

        self.lb_sr_proj_status = QLabel(
            self.sr_proj_sim.summary_text() if self.sr_proj_sim else "投屏模拟器未初始化"
        )
        self.lb_sr_proj_status.setWordWrap(True)
        self.lb_sr_proj_status.setStyleSheet(
            "background:#0f172a; color:#7dd3fc; border:1px solid #1e3a5f; border-radius:4px; padding:4px 6px; font-size:11px;"
        )
        pl.addWidget(self.lb_sr_proj_status, 4, 0, 1, 3)
        if self.sr_proj_sim is not None:
            self.sr_proj_sim.stateChanged.connect(self._refresh_sr_proj_status)

        # RCC 内置天神 SR (adasScene=1 / MainADAS_SR) 视角与规划线控制
        self.cb_builtin_sr_cam = QComboBox()
        self.cb_builtin_sr_cam.addItems([
            "0 - 默认低速视角", "1 - 俯视视角", "2 - 标准行车视角", "3 - 高速远景视角",
            "4 - 顶视图视角", "5 - 变道视角", "6 - 路口视角", "7 - P挡静止视角",
        ])
        self.cb_builtin_sr_cam.setCurrentIndex(2)
        self.cb_builtin_sr_cam.currentIndexChanged.connect(lambda i: self.builtinSrCamChanged.emit(int(i)))
        pl.addWidget(QLabel("内置SR视角:"), 5, 0)
        pl.addWidget(self.cb_builtin_sr_cam, 5, 1)

        chk_sr_plan = QCheckBox("内置SR领航轨迹")
        chk_sr_plan.setChecked(True)
        chk_sr_plan.toggled.connect(lambda c: self.adas_ds.set_planning_status(c) if self.adas_ds else None)
        pl.addWidget(chk_sr_plan, 5, 2)

        # 知途 W381 / 远境 WS 通道一键测试 ({"instrument_sr": 0/1} 5秒心跳 + 旧版 WS 红绿灯)
        self.btn_ws_sr_hb = QPushButton('📡 远境WS {"instrument_sr":1}')
        self.btn_ws_sr_hb.setCheckable(True)
        self.btn_ws_sr_hb.setToolTip("模拟知途 W381 每 5 秒通过 ws://localhost:8698 发送 {\"instrument_sr\":1}，松开立即发 0")
        self.btn_ws_sr_hb.toggled.connect(self._on_ws_sr_hb_toggled)
        self._ws_sr_hb_timer = QTimer(self)
        self._ws_sr_hb_timer.setInterval(5000)
        self._ws_sr_hb_timer.timeout.connect(self._send_ws_sr_heartbeat)
        self._ws_tl_seq = 0

        btn_ws_tl = QPushButton("🚦 发WS红绿灯包")
        btn_ws_tl.setToolTip("向 ws://localhost:8698 推送一帧旧版红绿灯 JSON（会同步切到 WS 源）")
        btn_ws_tl.clicked.connect(self._send_ws_traffic_light_packet)

        self.chk_ws_tl_mode = QCheckBox("WS红绿灯源")
        self.chk_ws_tl_mode.setToolTip("发送 {\"红绿灯数据源\": 1/0} 切换 WS 或原生 SO 红绿灯")
        self.chk_ws_tl_mode.toggled.connect(
            lambda c: self.wsBroadcastRequested.emit(json.dumps({"红绿灯数据源": 1 if c else 0}, ensure_ascii=False))
        )
        pl.addWidget(self.btn_ws_sr_hb, 6, 0)
        pl.addWidget(btn_ws_tl, 6, 1)
        pl.addWidget(self.chk_ws_tl_mode, 6, 2)
        lay.addWidget(g_proj)

        # 0. SR 多车道与周围车流模拟工作台 (同时驱动 5.1 仿智驾与原厂高阶 SR 管线!)
        g_sr = QGroupBox("🛣️ SR 车道与周围车流模拟 (轿车/SUV/货车/大巴/摩托/锥桶)")
        srl = QGridLayout(g_sr)
        srl.setSpacing(5)

        sr_presets = [
            ("🛣️ 高速三车道(默认)", "highway"),
            ("🔀 旁车压线加塞", "cut_in"),
            ("🚨 前车急刹AEB", "aeb"),
            ("🏙️ 城市公交摩托混行", "urban"),
            ("🚧 施工锥桶导流阵", "cones"),
            ("🧹 清空周围车辆", "clear"),
        ]
        for idx, (lbl, p_key) in enumerate(sr_presets):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, k=p_key: self._apply_sr_preset(k))
            srl.addWidget(b, idx // 3, idx % 3)

        self.btn_sr_flow = QPushButton("🎬 SR 动态车流穿梭动画: 运行中")
        self.btn_sr_flow.setCheckable(True)
        self.btn_sr_flow.setChecked(True)
        self.btn_sr_flow.toggled.connect(self._on_sr_flow_toggled)
        srl.addWidget(self.btn_sr_flow, 2, 0, 1, 3)

        # 车道曲率与车道线颜色、盲区来车
        self._add_slider(
            srl, 3, "弯道曲率(左/右弯)", -25, 25, 0,
            lambda v: (
                self.sr_sim.set_curvature(v / 1000.0) if self.sr_sim else self.ds.set_value("laneRadius", v / 1000.0),
                self.adas_ds.set_curvature(v / 1000.0) if self.adas_ds else None,
            ),
        )

        cb_lane_clr = QComboBox()
        cb_lane_clr.addItems(["🔵 领航蓝车道线(4)", "🟢 智驾绿车道线(2)", "⚪ 普通灰白车道线(1)", "🔴 压线告警红线(3)"])
        lane_clr_vals = [4, 2, 1, 3]
        cb_lane_clr.currentIndexChanged.connect(
            lambda i: (
                self.ds.set_value("leftLine1Color", lane_clr_vals[i]),
                self.ds.set_value("rightLine1Color", lane_clr_vals[i]),
            )
        )
        srl.addWidget(QLabel("车道线色:"), 4, 0)
        srl.addWidget(cb_lane_clr, 4, 1, 1, 2)

        chk_bsd_l = QCheckBox("👈 左后盲区黄车+雷达")
        chk_bsd_l.toggled.connect(lambda c: self.ds.set_value("leftRearRadarStatus", 2 if c else 0))
        chk_bsd_r = QCheckBox("👉 右后盲区黄车+雷达")
        chk_bsd_r.toggled.connect(lambda c: self.ds.set_value("rightRearRadarStatus", 2 if c else 0))
        srl.addWidget(chk_bsd_l, 5, 0, 1, 2)
        srl.addWidget(chk_bsd_r, 5, 2, 1, 1)

        # 单车自由摆放器
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #28303d;")
        srl.addWidget(sep, 6, 0, 1, 3)

        ed_row = QHBoxLayout()
        self.cb_sr_slot = QComboBox()
        for s_i in range(1, 9):
            self.cb_sr_slot.addItem(f"车位 #{s_i}", s_i)
        self.cb_sr_slot.currentIndexChanged.connect(self._sync_sr_slot_ui)

        self.cb_sr_type = QComboBox()
        for t_lbl, t_val in TARGET_TYPES_51:
            self.cb_sr_type.addItem(t_lbl, t_val)
        self.cb_sr_type.setCurrentIndex(1)
        self.cb_sr_type.currentIndexChanged.connect(self._push_single_sr_slot)

        self.cb_sr_warn = QComboBox()
        self.cb_sr_warn.addItems(["⚪ 普通白(0)", "🔵 领航蓝(1)", "🟡 变道黄(2)", "🔴 急刹红(3)"])
        self.cb_sr_warn.currentIndexChanged.connect(self._push_single_sr_slot)

        ed_row.addWidget(self.cb_sr_slot)
        ed_row.addWidget(self.cb_sr_type)
        ed_row.addWidget(self.cb_sr_warn)
        srl.addLayout(ed_row, 7, 0, 1, 3)

        self.sl_sr_x, self.lb_sr_x = self._add_slider(
            srl, 8, "横向车道X(分米,左+右-)", -60, 60, 0, lambda _: self._push_single_sr_slot()
        )
        self.sl_sr_y, self.lb_sr_y = self._add_slider(
            srl, 9, "前后距离Y(米)", -8, 68, 24, lambda _: self._push_single_sr_slot()
        )

        lay.addWidget(g_sr)

        g_adas = QGroupBox("🤖 ACC / ICC / NOA 智驾状态与跟车时距")
        al = QGridLayout(g_adas)

        cb_acc = QComboBox()
        cb_acc.addItems(["激活-绿/蓝 (5)", "待命-白 (1)", "故障-橙 (2)", "关闭 (0)"])
        acc_vals = [5, 1, 2, 0]
        cb_acc.currentIndexChanged.connect(
            lambda i: (
                self.ds.set_value("accIndicatorLight", 0 if acc_vals[i] == 0 else 1),
                self.ds.set_value("accIndicatorLightColor", acc_vals[i]),
                self.ds.set_value("accSpeedLight", 0 if acc_vals[i] == 0 else 1),
            )
        )
        al.addWidget(QLabel("ACC状态:"), 0, 0)
        al.addWidget(cb_acc, 0, 1)

        cb_noa = QComboBox()
        cb_noa.addItems(["ICC 激活 (3)", "NOA 领航激活 (8)", "ICC 待命 (1)", "NOA 待命 (7)", "关闭 (0)"])
        noa_vals = [3, 8, 1, 7, 0]
        cb_noa.currentIndexChanged.connect(lambda i: self.ds.set_value("noaIccLkcLight", noa_vals[i]))
        al.addWidget(QLabel("领航图标:"), 0, 2)
        al.addWidget(cb_noa, 0, 3)

        self._add_slider(al, 1, "ACC巡航时速", 30, 150, 80,
            lambda v: (self.ds.set_value("accSpeedValue", int(v)), self.ds.set_value("accTargetSpeed", int(v))))

        cb_gap = QComboBox()
        cb_gap.addItems(["关闭弹窗 (0)", "1格时距", "2格时距", "3格时距", "4格时距"])
        cb_gap.currentIndexChanged.connect(lambda i: self._trigger_left_distance_popup(i, from_tab4=True))
        self.cb_gap_tab4 = cb_gap
        al.addWidget(QLabel("跟车时距:"), 2, 0)
        al.addWidget(cb_gap, 2, 1)

        cb_lchg = QComboBox()
        cb_lchg.addItems(["无变道", "向左变道", "向右变道"])
        cb_lchg.currentIndexChanged.connect(lambda i: self.ds.set_value("laneChangeAnimationDirection", i))
        al.addWidget(QLabel("变道动画:"), 2, 2)
        al.addWidget(cb_lchg, 2, 3)

        lay.addWidget(g_adas)

        # 3D 自车模型与视角
        g_3d = QGroupBox("🚘 3D 车模 / 视角 / 环绕雷达")
        dl = QGridLayout(g_3d)
        cb_carmod = QComboBox()
        cb_carmod.addItems([
            "SA5H (纯白宋L默认)", "HA3H (汉)", "SA3H (宋Pro)",
            "ST (唐)", "SC2E (海豚)", "SC3E (海豹)", "HXH (夏)"
        ])
        cb_carmod.currentTextChanged.connect(lambda t: self.clusterPropChanged.emit("carmod", t.split(" ")[0]))
        dl.addWidget(QLabel("3D车模:"), 0, 0)
        dl.addWidget(cb_carmod, 0, 1, 1, 3)

        cb_cam = QComboBox()
        cb_cam.addItems(["0 - 预设固定", "1 - 自定义镜头", "2 - 动态追随(默认)", "3 - 智驾远景"])
        cb_cam.setCurrentIndex(2)
        cb_cam.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("cammod", i))
        dl.addWidget(QLabel("镜头视角:"), 1, 0)
        dl.addWidget(cb_cam, 1, 1, 1, 3)

        chk_radar = QCheckBox("开启 3D 环绕雷达探测线")
        chk_radar.toggled.connect(lambda c: self.clusterPropChanged.emit("carmodradar", 1 if c else 0))
        chk_blue = QCheckBox("智驾小蓝灯")
        chk_blue.setChecked(True)
        chk_blue.toggled.connect(lambda c: self.clusterPropChanged.emit("blueight", 1 if c else 0))
        dl.addWidget(chk_radar, 2, 0, 1, 2)
        dl.addWidget(chk_blue, 2, 2, 1, 2)

        self.cb_scene = QComboBox()
        self.cb_scene.addItems(["0 - 5.1仿智驾管线 (支持壁纸/运镜/小蓝灯/雷达)", "1 - 原厂/内置天神SR管线 (MainADAS_SR)"])
        self.cb_scene.currentIndexChanged.connect(lambda i: self.ds.set_value("adasScene", 0 if i == 0 else 1))
        dl.addWidget(QLabel("3D管线:"), 3, 0)
        dl.addWidget(self.cb_scene, 3, 1, 1, 3)
        lay.addWidget(g_3d)

        # 高阶红绿灯 (严格按 BYD 原生色值: 0=灭, 3=红灯, 2=黄灯, 4=绿灯!)
        g_tl = QGroupBox("🚦 高阶悬浮胶囊红绿灯 (原生 3红 / 2黄 / 4绿 编码)")
        tl = QGridLayout(g_tl)
        self._tl_color_vals = [0, 3, 2, 4]  # 0:灭, 3:红, 2:黄, 4:绿

        self.cb_tl_left = QComboBox()
        self.cb_tl_left.addItems(["灭", "🔴 红灯", "🟡 黄灯", "🟢 绿灯"])
        self.cb_tl_left.setCurrentIndex(1)
        self.cb_tl_left.currentIndexChanged.connect(self._apply_tl_now)

        self.cb_tl_str = QComboBox()
        self.cb_tl_str.addItems(["灭", "🔴 红灯", "🟡 黄灯", "🟢 绿灯"])
        self.cb_tl_str.setCurrentIndex(3)
        self.cb_tl_str.currentIndexChanged.connect(self._apply_tl_now)

        self.cb_tl_right = QComboBox()
        self.cb_tl_right.addItems(["灭", "🔴 红灯", "🟡 黄灯", "🟢 绿灯"])
        self.cb_tl_right.setCurrentIndex(0)
        self.cb_tl_right.currentIndexChanged.connect(self._apply_tl_now)

        self.sp_tl_sec = QSpinBox()
        self.sp_tl_sec.setRange(0, 99)
        self.sp_tl_sec.setValue(26)
        self.sp_tl_sec.valueChanged.connect(self._apply_tl_now)

        tl.addWidget(QLabel("左转:"), 0, 0)
        tl.addWidget(self.cb_tl_left, 0, 1)
        tl.addWidget(QLabel("直行:"), 0, 2)
        tl.addWidget(self.cb_tl_str, 0, 3)
        tl.addWidget(QLabel("右转:"), 1, 0)
        tl.addWidget(self.cb_tl_right, 1, 1)
        tl.addWidget(QLabel("秒数:"), 1, 2)
        tl.addWidget(self.sp_tl_sec, 1, 3)

        self.btn_tl_run = QPushButton("⏱️ 开启红绿灯实时读秒循环")
        self.btn_tl_run.setCheckable(True)
        self.btn_tl_run.toggled.connect(lambda c: self._tl_timer.start() if c else self._tl_timer.stop())
        tl.addWidget(self.btn_tl_run, 2, 0, 1, 4)
        lay.addWidget(g_tl)

        # 四门两盖与刹车灯
        g_door = QGroupBox("🚪 3D 车门 / 机盖 / 制动灯状态")
        dr = QGridLayout(g_door)
        self._door_cbs_by_prop = {
            "leftFrontDoor": [], "rightFrontDoor": [],
            "leftBackDoor": [], "rightBackDoor": [],
            "frontHatchDoor": [], "luggageDoor": [],
        }
        for idx, (lbl, prop) in enumerate([
            ("左前门", "leftFrontDoor"), ("右前门", "rightFrontDoor"),
            ("左后门", "leftBackDoor"), ("右后门", "rightBackDoor"),
            ("前机盖", "frontHatchDoor"), ("后备箱", "luggageDoor"),
            ("踩下刹车灯", "brakeBeamState"), ("倒车灯", "backCarBeamState"),
        ]):
            cb = QCheckBox(lbl)
            if prop in self._door_cbs_by_prop:
                self._door_cbs_by_prop[prop].append(cb)
                cb.toggled.connect(lambda c, p=prop: self._on_door_checkbox_toggled(p, c, from_popup_panel=False))
            else:
                cb.toggled.connect(lambda c, p=prop: self.ds.set_value(p, 1 if c else 0))
            dr.addWidget(cb, idx // 4, idx % 4)
        lay.addWidget(g_door)

        # 📷 电子后视镜 / 盲区侧视挖孔模拟
        g_mir = QGroupBox("📷 左右电子后视镜 / 盲区侧视挖孔模拟")
        ml = QGridLayout(g_mir)
        ml.setSpacing(4)

        self.cb_mir_mode = QComboBox()
        self.cb_mir_mode.addItems(["1 - 原厂信号模式 (mirrorStatus)", "2 - 自定义转向灯/BSD模式"])
        self.cb_mir_mode.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("mirrorMode", 1 if i == 0 else 2))
        ml.addWidget(QLabel("后视镜模式:"), 0, 0)
        ml.addWidget(self.cb_mir_mode, 0, 1, 1, 3)

        mir_btn_row = QHBoxLayout()
        mir_btn_row.setSpacing(4)
        for lbl, st in [("关闭(0)", 0), ("👈 左挖孔(1)", 1), ("👉 右挖孔(2)", 2), ("↔️ 双侧(3)", 3)]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, s=st: self._set_mirror_status(s))
            mir_btn_row.addWidget(b)
        ml.addLayout(mir_btn_row, 1, 0, 1, 4)

        cb_umir = QComboBox()
        cb_umir.addItems(["0-转向灯双侧", "1-仅转向对应侧", "2-仅响应左灯", "3-仅响应右灯"])
        cb_umir.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("userMirrorMode", int(i)))
        chk_bsd_mir = QCheckBox("BSD盲区触发后视镜")
        chk_bsd_mir.toggled.connect(lambda c: self.clusterPropChanged.emit("bsdMirror", 1 if c else 0))
        ml.addWidget(QLabel("自定义规则:"), 2, 0)
        ml.addWidget(cb_umir, 2, 1)
        ml.addWidget(chk_bsd_mir, 2, 2, 1, 2)
        lay.addWidget(g_mir)

        # 🅿️ APA 2D 泊车雷达波模拟 (Apa2D.qml)
        g_apa = QGroupBox("🅿️ APA 2D 泊车雷达波与距离预警模拟")
        apl = QGridLayout(g_apa)
        apl.setSpacing(4)

        self.cb_apa_view = QComboBox()
        self.cb_apa_view.addItems(["关闭 APA 2D (0)", "🔙 车尾后视+后雷达波 (3)", "🔝 车头前视+前雷达波 (4)"])
        self._apa_vals = [0, 3, 4]
        self.cb_apa_view.currentIndexChanged.connect(self._on_apa_view_changed)
        apl.addWidget(QLabel("泊车视图:"), 0, 0)
        apl.addWidget(self.cb_apa_view, 0, 1, 1, 3)

        self.sl_apa_dist, self.lb_apa_dist = self._add_slider(
            apl, 1, "障碍物距离(cm)", 15, 150, 55, self._on_apa_dist_changed
        )
        lay.addWidget(g_apa)

        lay.addStretch()
        return w

    # =========================================================================
    # Tab 5: 全区域弹窗（左 / 右 / 中央 / 蓝牙 / 紧急边框）& 全屏特种界面
    # =========================================================================
    def _build_popup_trip_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # 1. ⬅️ 左侧弹窗：ACC/ICC 巡航车间时距 (InterVehicleDistance) + 极限续航左侧 DMS
        g_left_pop = QGroupBox("⬅️ 左侧弹窗：定速/ACC 巡航车间时距 (1~4格)")
        lpl = QGridLayout(g_left_pop)
        lpl.setSpacing(4)

        self._gap_btns = {}
        for idx, (lbl, lv) in enumerate([
            ("关闭", 0), ("1格", 1), ("2格", 2), ("3格", 3), ("4格", 4),
        ]):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, v=lv: self._trigger_left_distance_popup(v))
            self._gap_btns[lv] = b
            lpl.addWidget(b, 0, idx)

        self.chk_gap_pin = QCheckBox("📌 常驻锁定（每4.4s续期，不5秒自动消失）")
        self.chk_gap_pin.setToolTip("实车车间时距弹窗 5 秒后自动隐藏；勾选后自动续期常驻方便调试左侧 UI")
        self.chk_gap_pin.toggled.connect(self._on_gap_pin_toggled)
        lpl.addWidget(self.chk_gap_pin, 1, 0, 1, 4)

        self._gap_pin_timer = QTimer(self)
        self._gap_pin_timer.setInterval(4400)
        self._gap_pin_timer.timeout.connect(self._on_gap_pin_tick)
        self._last_gap_level = 2
        self._saved_drive_mode = None

        self.btn_left_dms = QPushButton("😴 左侧DMS")
        self.btn_left_dms.setCheckable(True)
        self.btn_left_dms.setToolTip("极限续航 (driveMode=0xD) 下 DMS 疲劳弹窗显示在左侧 x=78；再次点击或点左侧“关闭”立即退出并恢复驾驶模式")
        self.btn_left_dms.toggled.connect(self._on_left_dms_toggled)
        lpl.addWidget(self.btn_left_dms, 1, 4)
        lay.addWidget(g_left_pop)

        # 2. ➡️ 右侧弹窗：全部 5 类 261 报警 + 油电口盖 / 充电枪 / 车窗天窗 + 通讯异常 + 蓝牙电话
        g_pop = QGroupBox("➡️ 右侧弹窗：261报警 / 油电口盖 / 充电枪 / 低电量 / 蓝牙电话")
        pl = QGridLayout(g_pop)
        pl.setSpacing(4)

        self.cb_popup = QComboBox()
        self._popup_presets = [
            ("关闭右侧261弹窗 (0x0)", 0x0),
            ("⛽ 请检查加油口盖是否拧紧 (0x162)", 0x162),
            ("⛽ 油箱口盖已打开 (0xDE)", 0xDE),
            ("🔓 油箱口盖已解锁 (0xDF)", 0xDF),
            ("💨 油箱泄压中 (0xE0)", 0xE0),
            ("⛽ 油箱泄压完成，请加油 (0xE1)", 0xE1),
            ("⛽ 燃油量低，请及时加油 (0x77)", 0x77),
            ("🔌 充电口盖未关闭，请及时关闭 (0x5F)", 0x5F),
            ("🔌 请检查充电口盖或充电连接 (0x60)", 0x60),
            ("⚡ 请拔下充电枪后挂 D 挡行驶 (0xB7)", 0xB7),
            ("⚡ 充电枪已连接，请拔枪后行驶 (0xC0)", 0xC0),
            ("⚡ 请拔下充电枪后启动车辆 (0xB6)", 0xB6),
            ("🔒 充电枪电子锁闭锁失败 (0x16E)", 0x16E),
            ("🚨 充电接口故障，请检查充电设备 (0xA9)", 0xA9),
            ("⚠️ 充电接地异常，请检查线路 (0x231)", 0x231),
            ("🪟 天窗未关闭 (0xC3 · 车型实景)", 0xC3),
            ("🪟 车窗未关闭 (0xC4 · 车型实景)", 0xC4),
            ("🔑 未检测到智能钥匙 (0x7A)", 0x7A),
            ("🔑 智能钥匙电量低 (0x7B)", 0x7B),
            ("🛢️ 机油油位过低 (0xD8)", 0xD8),
            ("🔧 黄色扳手-距离保养里程 (0x165)", 0x165),
            ("🔧 黄色扳手-距离保养天数 (0x166)", 0x166),
            ("🔧 黄色扳手-请尽快保养 (0x167)", 0x167),
            ("🔧 EV 保养提醒 (0x198)", 0x198),
            ("🔧 HEV 发动机保养提醒 (0x19A)", 0x19A),
            ("🔧 定期保养提醒 (0x228)", 0x228),
            ("⚡ 低电量警告-黄 (0x238)", 0x238),
            ("🪫 低电量严重警告-红 (0x238 红)", -0x238),
            ("🚗 车身车门状态弹窗 (0x13F)", 0x13F),
            ("🛞 胎压报警弹窗 (0x13E)", 0x13E),
            ("🌡️ 胎温过高报警弹窗 (0x234)", 0x234),
        ]
        for name, _ in self._popup_presets:
            self.cb_popup.addItem(name)
        pl.addWidget(self.cb_popup, 0, 0, 1, 3)

        btn_pop = QPushButton("触发弹窗")
        btn_pop.clicked.connect(self._trigger_preset_popup)
        pl.addWidget(btn_pop, 0, 3)

        # 高频实车口盖 / 充电枪 / 车窗一键快捷按钮
        row_cap = QHBoxLayout()
        row_cap.setSpacing(4)
        for txt, cid in [
            ("⛽ 查加油口盖", 0x162),
            ("🔌 忘关充电盖", 0x5F),
            ("⚡ 忘拔充电枪", 0xB7),
            ("🪟 忘关车窗", 0xC4),
            ("🪟 忘关天窗", 0xC3),
        ]:
            b_cap = QPushButton(txt)
            b_cap.setStyleSheet("padding: 3px 5px; font-size: 11px;")
            b_cap.clicked.connect(lambda _=False, p=cid: self._trigger_261_by_id(p))
            row_cap.addWidget(b_cap)
        pl.addLayout(row_cap, 1, 0, 1, 4)

        self.ed_hex_pop = QLineEdit("0x162")
        btn_hex = QPushButton("按HEX触发")
        btn_hex.clicked.connect(self._trigger_hex_popup)
        btn_clr = QPushButton("清除261")
        btn_clr.clicked.connect(self._clear_right_261_popups)
        pl.addWidget(self.ed_hex_pop, 2, 0, 1, 2)
        pl.addWidget(btn_hex, 2, 2)
        pl.addWidget(btn_clr, 2, 3)

        self.chk_comm_err = QCheckBox("📡 通讯异常弹窗 (communicationAbnormality=1)")
        self.chk_comm_err.toggled.connect(self._on_comm_err_toggled)
        pl.addWidget(self.chk_comm_err, 3, 0, 1, 4)

        self.cb_bt_popup = QComboBox()
        self._bt_presets = [
            ("关闭蓝牙电话弹窗", 0),
            ("📞 蓝牙来电响铃 (右侧大卡 → 5s缩顶栏胶囊)", 2),
            ("📲 蓝牙正在呼叫 (右侧大卡 → 5s缩顶栏胶囊)", 1),
            ("🗣️ 蓝牙通话中 (右侧大卡 → 2s缩顶栏胶囊)", 3),
            ("📵 蓝牙通话结束 (右侧提示)", 5),
        ]
        for lbl, _ in self._bt_presets:
            self.cb_bt_popup.addItem(lbl)
        self.cb_bt_popup.currentIndexChanged.connect(self._on_bt_popup_changed)
        pl.addWidget(QLabel("蓝牙电话:"), 4, 0)
        pl.addWidget(self.cb_bt_popup, 4, 1, 1, 2)
        btn_bt_re = QPushButton("重发蓝牙")
        btn_bt_re.setToolTip("蓝牙大卡 5s/2s 缩小为右上角胶囊后，点此可重新弹出右侧大卡")
        btn_bt_re.clicked.connect(lambda: self._on_bt_popup_changed(self.cb_bt_popup.currentIndex()))
        pl.addWidget(btn_bt_re, 4, 3)

        # 261 保养天数/里程动态参数 & OFF挡大弹窗预览开关
        self.sp_maint_dist = QSpinBox()
        self.sp_maint_dist.setRange(0, 20000); self.sp_maint_dist.setSingleStep(100); self.sp_maint_dist.setValue(500)
        self.sp_maint_dist.setSuffix(" km")
        self.sp_maint_dist.valueChanged.connect(lambda v: self.ds.set_value("maintainDistanceValue", int(v)))

        self.sp_maint_day = QSpinBox()
        self.sp_maint_day.setRange(0, 365); self.sp_maint_day.setValue(7); self.sp_maint_day.setSuffix(" 天")
        self.sp_maint_day.valueChanged.connect(lambda v: self.ds.set_value("maintainDay", int(v)))

        pl.addWidget(QLabel("保养里程:"), 5, 0)
        pl.addWidget(self.sp_maint_dist, 5, 1)
        pl.addWidget(QLabel("保养天数:"), 5, 2)
        pl.addWidget(self.sp_maint_day, 5, 3)

        self.sp_noa_dist = QSpinBox()
        self.sp_noa_dist.setRange(0, 5000); self.sp_noa_dist.setSingleStep(50); self.sp_noa_dist.setValue(200)
        self.sp_noa_dist.setSuffix(" m")
        self.sp_noa_dist.valueChanged.connect(lambda v: self.ds.set_value("noaOddDist", int(v)))

        self.chk_allow_off_popup = QCheckBox("允许 OFF 挡居中大弹窗")
        self.chk_allow_off_popup.setToolTip("勾选后在 OFF 挡触发 261 弹窗不会强制切回 ON 挡，可预览 OFF 挡居中放大样式")
        pl.addWidget(QLabel("NOA距离:"), 6, 0)
        pl.addWidget(self.sp_noa_dist, 6, 1)
        pl.addWidget(self.chk_allow_off_popup, 6, 2, 1, 2)
        lay.addWidget(g_pop)

        # 2.5 🚪 车身车门 / 前机盖 / 后备箱 / 安全带未系弹窗联动 (0x13F，同步驱动 3D 车模与右侧弹窗)
        g_door_pop = QGroupBox("🚪 车门 / 机盖 / 后备箱提示模拟 (0x13F · 同步3D车模)")
        dpl = QVBoxLayout(g_door_pop)
        dpl.setSpacing(4)

        dp_grid = QGridLayout()
        dp_grid.setSpacing(4)
        for idx, (lbl, prop) in enumerate([
            ("左前门", "leftFrontDoor"), ("右前门", "rightFrontDoor"),
            ("左后门", "leftBackDoor"), ("右后门", "rightBackDoor"),
            ("前机盖", "frontHatchDoor"), ("后备箱", "luggageDoor"),
        ]):
            cb = QCheckBox(lbl)
            self._door_cbs_by_prop[prop].append(cb)
            cb.toggled.connect(lambda c, p=prop: self._on_door_checkbox_toggled(p, c, from_popup_panel=True))
            dp_grid.addWidget(cb, idx // 4, idx % 4)

        self.chk_door_belts = QCheckBox("主副安全带")
        self.chk_door_belts.setToolTip("勾选后在 0x13F 车身状态图中点亮主/副驾未系安全带红色小人")
        self.chk_door_belts.toggled.connect(self._on_door_belts_toggled)
        dp_grid.addWidget(self.chk_door_belts, 1, 2)

        self.chk_door_auto_13f = QCheckBox("联动弹0x13F")
        self.chk_door_auto_13f.setChecked(True)
        self.chk_door_auto_13f.setToolTip("勾选后开关任意车门/机盖/后备箱自动弹出或收回 0x13F 车身状态弹窗")
        dp_grid.addWidget(self.chk_door_auto_13f, 1, 3)

        self._rear_belt_cbs = {}
        for col, (lbl, bprop) in enumerate([
            ("二排左带", "secondRowLeftBelt"),
            ("二排中带", "secondRowMidBelt"),
            ("二排右带", "secondRowRightBelt"),
        ]):
            cb = QCheckBox(lbl)
            cb.toggled.connect(lambda c, p=bprop: self._on_rear_belt_toggled(p, c))
            self._rear_belt_cbs[bprop] = cb
            dp_grid.addWidget(cb, 2, col)
        dpl.addLayout(dp_grid)

        dp_btns = QHBoxLayout()
        dp_btns.setSpacing(4)
        for lbl, preset_key in [
            ("🚪 四门全开", "four_doors"),
            ("🔓 全车六开", "all_six"),
            ("🔧 机盖开", "hood"),
            ("🧳 后备箱开", "trunk"),
            ("✅ 全部关闭", "close_all"),
        ]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, k=preset_key: self._apply_door_preset(k))
            dp_btns.addWidget(b)
        dpl.addLayout(dp_btns)
        lay.addWidget(g_door_pop)

        # 2.6 🛞 胎压 / 胎温异常模拟 (联动 0x13E / 0x234 弹窗与左卡胎压)
        g_tp_pop = QGroupBox("🛞 胎压 / 胎温异常弹窗模拟 (0x13E / 0x234 · 同步左卡)")
        tpl = QGridLayout(g_tp_pop)
        tpl.setSpacing(4)

        self.cb_tp_wheel = QComboBox()
        self.cb_tp_wheel.addItems(["左前轮 LF", "右前轮 RF", "左后轮 LR", "右后轮 RR", "四轮同时"])
        tpl.addWidget(QLabel("异常轮胎:"), 0, 0)
        tpl.addWidget(self.cb_tp_wheel, 0, 1, 1, 3)

        tp_row = QHBoxLayout()
        tp_row.setSpacing(4)
        for lbl, mode in [
            ("🟡 低压黄警", "low"),
            ("🔴 爆胎红警", "flat"),
            ("🌡️ 胎温过高", "hot"),
            ("✅ 恢复正常", "normal"),
        ]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, m=mode: self._apply_tire_alarm_preset(m))
            tp_row.addWidget(b)
        tpl.addLayout(tp_row, 1, 0, 1, 4)
        lay.addWidget(g_tp_pop)

        # 3. ⬆️ 中央弹窗（非261：ACC/ICC/NOA激活退出 / 24宋Pro脱手 / 文字 / 图文 / DMS / 序列帧 / 模式切换）+ 全屏红边呼吸警示
        g_center = QGroupBox("⬆️ 中央弹窗 (ACC/ICC/NOA激活退出 · 脱手接管 · 图文/DMS/序列帧) & 红框")
        cl = QGridLayout(g_center)
        cl.setSpacing(4)

        self.cb_center_pop = QComboBox()
        # (显示名, solution[0旧/1新], id)
        self._center_presets = [
            ("关闭中央非261弹窗", 0, 0x0),
            ("🟢 自适应巡航已激活，请控制方向盘 (New 3036)", 1, 3036),
            ("⚪ 已退出至手动驾驶 (New 3037)", 1, 3037),
            ("🔵 智能领航(ICC)已激活 (New 3039)", 1, 3039),
            ("🔴 已退出至手动驾驶，请接管方向盘-红手 (New 3038)", 1, 3038),
            ("🟡 智能领航降级为自适应巡航，请控制方向盘 (New 3025)", 1, 3025),
            ("🔴 智能领航已退出，请立即接管方向盘-红手 (New 3053)", 1, 3053),
            ("🔴 自适应巡航已退出，请接管车辆-红手 (New 3055)", 1, 3055),
            ("🟣 NOA 高快领航已激活 (New 8)", 1, 8),
            ("🟣 NOA 降级为智能领航 (New 9)", 1, 9),
            ("⚪ NOA 已退出至手动驾驶 (New 10)", 1, 10),
            ("📏 前方 X 米 NOA 即将退出 (New 434 · 联动距离)", 1, 434),
            ("🚗 前车已起步恢复巡航 (New 3031)", 1, 3031),
            ("🚫 巡航已取消 (New 3051)", 1, 3051),
            ("⚠️ 条件不满足，领航无法激活 (New 3052)", 1, 3052),
            ("🖐️ 24宋Pro 脱手阶段一-白手轻扶 (New 4062)", 1, 4062),
            ("🚨 24宋Pro 脱手阶段二-红手接管 (New 4064)", 1, 4064),
            ("🚨 请立即握紧方向盘-红手红框 (New 3065)", 1, 3065),
            ("⬅️ 正在向左变道 (New 300)", 1, 300),
            ("➡️ 正在向右变道 (New 301)", 1, 301),
            ("⚠️ 车道偏离预警 (New 3011 · 红框)", 1, 3011),
            ("⚠️ 紧急车道保持触发 (New 3008 · 红框)", 1, 3008),
            ("📝 旧版纯文字 - 请立即接管方向盘 (0x1 · 红框)", 0, 0x1),
            ("📝 旧版纯文字 - 请系好安全带 (0x9)", 0, 0x9),
            ("🖼️ 旧版图文 - 前方碰撞预警 (0x2)", 0, 0x2),
            ("🖼️ 旧版图文 - AEB 自动紧急制动 (0x3)", 0, 0x3),
            ("🖼️ 旧版图文 - 请轻扶方向盘 (0x4 · 红框)", 0, 0x4),
            ("🖼️ 旧版图文 - 智能领航已退出 (0x5 · 红框)", 0, 0x5),
            ("😴 DMS - 重度疲劳驾驶红警 (0x2B)", 0, 0x2B),
            ("😴 DMS - 疲劳驾驶黄警 (0x2C)", 0, 0x2C),
            ("👀 DMS - 请专注驾驶勿分心 (0x2D)", 0, 0x2D),
            ("🎛️ 驾驶模式切换转盘弹窗 (0xF6)", 0, 0xF6),
            ("🎬 新版序列帧 - 请制动 (New 320)", 1, 320),
            ("🎬 新版序列帧 - 紧急制动中 (New 321)", 1, 321),
            ("🎬 新版序列帧 - 低速紧急制动中 (New 1001)", 1, 1001),
            ("🎬 新版序列帧 - 智能泊车辅助 (New 1301)", 1, 1301),
        ]
        for lbl, _, _ in self._center_presets:
            self.cb_center_pop.addItem(lbl)
        cl.addWidget(self.cb_center_pop, 0, 0, 1, 3)

        btn_cp = QPushButton("触发中央")
        btn_cp.clicked.connect(self._trigger_center_popup)
        cl.addWidget(btn_cp, 0, 3)

        # 高频智驾中央弹窗一键按钮栏（ACC激活控方向盘 / 退出至手动驾驶 / ICC激活 / 红手接管 / 24宋Pro脱手）
        row_adas_pop = QHBoxLayout()
        row_adas_pop.setSpacing(4)
        for txt, sol, pid in [
            ("🟢 ACC激活", 1, 3036),
            ("⚪ 退手动驾驶", 1, 3037),
            ("🔵 ICC激活", 1, 3039),
            ("🔴 退手动红手", 1, 3038),
            ("🖐️ 白手轻扶", 1, 4062),
            ("🚨 红手接管", 1, 4064),
        ]:
            b_ap = QPushButton(txt)
            b_ap.setStyleSheet("padding: 3px 4px; font-size: 11px;")
            b_ap.clicked.connect(lambda _=False, s=sol, p=pid: self._trigger_center_by_id(s, p))
            row_adas_pop.addWidget(b_ap)
        cl.addLayout(row_adas_pop, 1, 0, 1, 4)

        # 中央自定义 ID 触发（支持新版十进制与旧版 HEX）
        self.cb_center_sol = QComboBox()
        self.cb_center_sol.addItems(["新版 New (sol=1)", "旧版 (sol=0)"])
        self.ed_center_id = QLineEdit("3039")
        self.ed_center_id.setPlaceholderText("如 3036 / 4062 / 0x5")
        btn_c_id = QPushButton("按ID触发")
        btn_c_id.clicked.connect(self._trigger_center_custom_id)
        btn_c_clr = QPushButton("清除中央")
        btn_c_clr.clicked.connect(lambda: self._trigger_center_by_id(0, 0))
        cl.addWidget(self.cb_center_sol, 2, 0)
        cl.addWidget(self.ed_center_id, 2, 1)
        cl.addWidget(btn_c_id, 2, 2)
        cl.addWidget(btn_c_clr, 2, 3)

        self.chk_emerg_border = QCheckBox("🚨 全屏红色呼吸报警边框")
        self.chk_emerg_border.toggled.connect(lambda c: self.ds.set_value("camerasOverspeedWarning", 3 if c else 0))
        btn_clr_all_pop = QPushButton("🧹 一键清空全部左右中弹窗")
        btn_clr_all_pop.clicked.connect(self._clear_all_popups)
        cl.addWidget(self.chk_emerg_border, 3, 0, 1, 2)
        cl.addWidget(btn_clr_all_pop, 3, 2, 1, 2)
        lay.addWidget(g_center)

        lay.addStretch()
        return w

    # =========================================================================
    # Tab 6: ⚡ 特种全屏界面（充电/超充/预约 · 外放电 · 熄火行程 · ITAC赛道 · 加速计时 · 情景模式）
    # =========================================================================
    def _build_fullscreen_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        # 1. ⚡ 充电 / 超充 / 预约充电 / 暂停
        g_chg = QGroupBox("⚡ 充电 / 双枪超充 / 预约倒计时 / 充电暂停")
        cl = QGridLayout(g_chg)
        cl.setSpacing(4)

        self.chk_chg = QCheckBox("⚡ 开启充电全屏界面")
        self.chk_chg.toggled.connect(self._on_charge_toggled)
        cb_chg_style = QComboBox()
        cb_chg_style.addItems(["经典充电动画 (0)", "全新流光快充 (1)"])
        cb_chg_style.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("chargemod", i))
        cl.addWidget(self.chk_chg, 0, 0, 1, 2)
        cl.addWidget(cb_chg_style, 0, 2, 1, 2)

        self.cb_chg_stage = QComboBox()
        self._chg_stages = [
            ("2 - 充电连接中", 2),
            ("3 - 正在充电中", 3),
            ("4 - 充电已完成", 4),
            ("5 - 充电已暂停", 5),
            ("7 - 预约充电倒计时", 7),
        ]
        for lbl, _ in self._chg_stages:
            self.cb_chg_stage.addItem(lbl)
        self.cb_chg_stage.setCurrentIndex(1)
        self.cb_chg_stage.currentIndexChanged.connect(self._on_chg_stage_changed)
        cl.addWidget(QLabel("充电阶段:"), 1, 0)
        cl.addWidget(self.cb_chg_stage, 1, 1)

        self.cb_super_chg = QComboBox()
        self.cb_super_chg.addItems(["0 - 普通快/慢充", "1 - 极速充电(绿)", "2 - 双枪超级闪充"])
        self.cb_super_chg.currentIndexChanged.connect(self._on_super_chg_changed)
        cl.addWidget(QLabel("超充模式:"), 1, 2)
        cl.addWidget(self.cb_super_chg, 1, 3)

        self.sl_chg_kw, _ = self._add_slider(
            cl, 2, "充电功率(kW)", 1, 250, 65,
            lambda v: (self.ds.set_value("chargePower", float(v)), self.ds.set_value("superChargePower", float(v)))
        )

        cb_chg_tip = QComboBox()
        self._chg_tips = [
            ("无底部提示 (0)", 0),
            ("电池低温预热中 (2)", 2),
            ("电池高温冷却中 (3)", 3),
            ("充电桩功率受限 (4)", 4),
        ]
        for lbl, _ in self._chg_tips:
            cb_chg_tip.addItem(lbl)
        cb_chg_tip.currentIndexChanged.connect(lambda i: self.ds.set_value("chargeTip", self._chg_tips[i][1]))
        chk_safe_bat = QCheckBox("显示安全电量")
        chk_safe_bat.toggled.connect(lambda c: self.ds.set_value("safetyBateryDisplay", 1 if c else 0))
        cl.addWidget(QLabel("充电提示:"), 3, 0)
        cl.addWidget(cb_chg_tip, 3, 1, 1, 2)
        cl.addWidget(chk_safe_bat, 3, 3)

        self._charge_stage_timer = QTimer(self)
        self._charge_stage_timer.setSingleShot(True)
        self._charge_stage_timer.setInterval(2200)
        self._charge_stage_timer.timeout.connect(self._enter_charging_progress)
        lay.addWidget(g_chg)

        # 2. 🔌 VTOL 对外放电 & 🏁 熄火行程 & 🌙 情景模式
        g_dis = QGroupBox("🔌 VTOL 对外放电 / 🏁 熄火行程 / 🌙 情景模式")
        dl = QGridLayout(g_dis)
        dl.setSpacing(4)

        self.chk_dischg = QCheckBox("🔌 开启 VTOL 对外放电")
        self.chk_dischg.toggled.connect(self._on_discharge_toggled)
        self.cb_dis_stage = QComboBox()
        self._dis_stages = [("1 - 连接中", 1), ("2 - 放电中", 2), ("3 - 放电结束", 3), ("4 - 放电失败", 4)]
        for lbl, _ in self._dis_stages:
            self.cb_dis_stage.addItem(lbl)
        self.cb_dis_stage.setCurrentIndex(1)
        self.cb_dis_stage.currentIndexChanged.connect(self._on_dis_stage_changed)
        dl.addWidget(self.chk_dischg, 0, 0, 1, 2)
        dl.addWidget(self.cb_dis_stage, 0, 2, 1, 2)

        self._add_slider(
            dl, 1, "放电功率(0.1kW)", 1, 66, 33,
            lambda v: self.ds.set_value("dischargePower", round(v / 10.0, 1))
        )

        self.chk_dis_energy = QCheckBox("显示已放出电量(1.8kWh)")
        self.chk_dis_energy.toggled.connect(lambda c: self.ds.set_value("exterEnergyDisplay", 1 if c else 0))
        self.chk_trip = QCheckBox("🏁 熄火“本次行程”总结")
        self.chk_trip.toggled.connect(lambda c: self.ds.set_value("journeyInterfaceDisplay", 1 if c else 0))
        dl.addWidget(self.chk_dis_energy, 2, 0, 1, 2)
        dl.addWidget(self.chk_trip, 2, 2, 1, 2)

        self.chk_scene_bg = QCheckBox("🌙 情景模式黑底 (露营/小憩 sceneModeBg=1)")
        self.chk_scene_bg.toggled.connect(lambda c: self.ds.set_value("sceneModeBg", 1 if c else 0))
        dl.addWidget(self.chk_scene_bg, 3, 0, 1, 4)

        self._discharge_stage_timer = QTimer(self)
        self._discharge_stage_timer.setSingleShot(True)
        self._discharge_stage_timer.setInterval(2200)
        self._discharge_stage_timer.timeout.connect(self._enter_discharging_progress)
        lay.addWidget(g_dis)

        # 3. 🏎️ ITAC 赛道仪表模式（四轮/电机/电池温度 + 实时 G 值球）
        g_itac = QGroupBox("🏎️ ITAC 赛道仪表模式 (四轮/电机/电池温度 & G值球)")
        il = QGridLayout(g_itac)
        il.setSpacing(4)

        self.chk_track = QCheckBox("🏎️ 开启 ITAC 赛道仪表")
        self.chk_track.toggled.connect(self._on_track_toggled)
        self.cb_itac_mode = QComboBox()
        self.cb_itac_mode.addItems(["0 - 动态速度线+G值", "1 - 四轮温度+功率表", "3 - 静态G值+四轮"])
        self._itac_modes = [0, 1, 3]
        self.cb_itac_mode.currentIndexChanged.connect(lambda i: self.ds.set_value("itacMode", self._itac_modes[i]))
        il.addWidget(self.chk_track, 0, 0, 1, 2)
        il.addWidget(self.cb_itac_mode, 0, 2, 1, 2)

        itac_row = QHBoxLayout()
        itac_row.setSpacing(4)
        for lbl, tmode in [("🟢 全绿正常", "green"), ("🟡 轮胎/电机升温", "warm"), ("🔴 全车过热红警", "hot")]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, m=tmode: self._apply_itac_temp_preset(m))
            itac_row.addWidget(b)
        il.addLayout(itac_row, 1, 0, 1, 4)

        self.sl_g_ax, self.lb_g_ax = self._add_slider(
            il, 2, "横向G值 AX(0.1G)", -20, 20, 0, lambda v: self.ds.set_value("accelerateAX", round(v / 10.0, 1))
        )
        self.sl_g_ay, self.lb_g_ay = self._add_slider(
            il, 3, "纵向G值 AY(0.1G)", -20, 20, 0, lambda v: self.ds.set_value("accelerateAY", round(v / 10.0, 1))
        )
        self.btn_g_demo = QPushButton("🌀 G值球自动过弯绕圈演示")
        self.btn_g_demo.setCheckable(True)
        self.btn_g_demo.toggled.connect(self._on_g_demo_toggled)
        self._g_demo_timer = QTimer(self)
        self._g_demo_timer.setInterval(60)
        self._g_demo_timer.timeout.connect(self._on_g_demo_tick)
        self._g_demo_angle = 0.0
        il.addWidget(self.btn_g_demo, 4, 0, 1, 4)
        lay.addWidget(g_itac)

        # 4. ⏱️ 全屏加速计时器（大秒表 / 0-50 & 0-100 成绩板 / 提示语 / 弹射读秒）
        g_acc = QGroupBox("⏱️ 全屏加速计时器 (0-50 / 0-100 成绩板 & 弹射读秒)")
        acl = QGridLayout(g_acc)
        acl.setSpacing(4)

        self.chk_acc_timer = QCheckBox("⏱️ 开启全屏加速计时器")
        self.chk_acc_timer.toggled.connect(self._on_acc_timer_toggled)
        self.chk_acc_chrono = QCheckBox("大秒表")
        self.chk_acc_chrono.setChecked(True)
        self.chk_acc_chrono.toggled.connect(lambda c: self.ds.set_value("speedUpChronoDisplay", 1 if c else 0))
        self.chk_acc_log = QCheckBox("成绩记录表")
        self.chk_acc_log.setChecked(True)
        self.chk_acc_log.toggled.connect(lambda c: self.ds.set_value("speedUpLoggerDisplay", 1 if c else 0))
        acl.addWidget(self.chk_acc_timer, 0, 0, 1, 2)
        acl.addWidget(self.chk_acc_chrono, 0, 2)
        acl.addWidget(self.chk_acc_log, 0, 3)

        self.cb_acc_tip = QComboBox()
        self.cb_acc_tip.addItems([
            "不显示提示语 (0)", "1 - 请在安全路段测试", "2 - 请先刹停至 0",
            "3 - 请挂入 D 挡", "4 - 电量低动力受限", "5 - 计时已中断",
            "6 - 建议切 SPORT 模式", "7 - 弹射起步就绪",
        ])
        self.cb_acc_tip.currentIndexChanged.connect(self._on_acc_tip_changed)
        acl.addWidget(QLabel("提示语:"), 1, 0)
        acl.addWidget(self.cb_acc_tip, 1, 1, 1, 3)

        self.btn_acc_launch = QPushButton("🚀 模拟 0→100 km/h 弹射读秒冲刺")
        self.btn_acc_launch.setCheckable(True)
        self.btn_acc_launch.toggled.connect(self._on_acc_launch_toggled)
        self._acc_launch_timer = QTimer(self)
        self._acc_launch_timer.setInterval(50)
        self._acc_launch_timer.timeout.connect(self._on_acc_launch_tick)
        self._acc_launch_sec = 0.0
        acl.addWidget(self.btn_acc_launch, 2, 0, 1, 4)
        lay.addWidget(g_acc)

        lay.addStretch()
        return w

    # =========================================================================
    # 内部逻辑与联动槽函数
    # =========================================================================
    def _add_slider(self, layout, row, title, min_v, max_v, init_v, on_change):
        lbl = QLabel(f"{title}: {init_v}")
        sl = QSlider(Qt.Horizontal)
        sl.setRange(min_v, max_v)
        sl.setValue(init_v)

        def _changed(v):
            lbl.setText(f"{title}: {v}")
            on_change(v)

        sl.valueChanged.connect(_changed)
        layout.addWidget(lbl, row, 0, 1, 2)
        layout.addWidget(sl, row, 2, 1, 2)
        return sl, lbl

    def _on_time_fmt_changed(self, idx):
        if idx == 0:
            self.ds.set_value("timeDisplay", 1)
            self.ds.set_value("timeFormat", 2)
        elif idx == 1:
            self.ds.set_value("timeDisplay", 1)
            self.ds.set_value("timeFormat", 1)
        else:
            self.ds.set_value("timeDisplay", 0)

    def _set_gear(self, gval):
        for k, btn in self._gear_btns.items():
            btn.setChecked(k == gval)
        self.ds.set_value("gearMode", gval)
        # P挡自动点亮红色电子驻车(P)灯，挂入R/N/D自动解除（仍可在指示灯页手动开关）
        is_p = (gval == 1)
        self.ds.set_value("epbStatusLight", 1 if is_p else 0)
        if "epbStatusLight" in self._perm_checkboxes:
            self._perm_checkboxes["epbStatusLight"].blockSignals(True)
            self._perm_checkboxes["epbStatusLight"].setChecked(is_p)
            self._perm_checkboxes["epbStatusLight"].blockSignals(False)
        self.ds.set_value("backCarBeamState", 1 if gval == 2 else 0)

    def _on_manual_speed_changed(self, v):
        self._pedal_speed_f = float(v)
        self.ds.set_value("speed", int(v))

    def _on_throttle_changed(self, v):
        self.lb_throttle.setText(f"油门深浅: {v}%")
        if v > 0 and self.sl_brake.value() > 0:
            self.sl_brake.blockSignals(True)
            self.sl_brake.setValue(0)
            self.sl_brake.blockSignals(False)
            self.lb_brake.setText("刹车深浅: 0%")
        if v > 0:
            self._pedal_speed_f = float(self.ds.get_value("speed") or 0)
            self._pedal_power_f = float(self.ds.get_value("power") or 0)
        self._ensure_pedal_timer()

    def _on_brake_changed(self, v):
        self.lb_brake.setText(f"刹车深浅: {v}%")
        if v > 0 and self.sl_throttle.value() > 0:
            self.sl_throttle.blockSignals(True)
            self.sl_throttle.setValue(0)
            self.sl_throttle.blockSignals(False)
            self.lb_throttle.setText("油门深浅: 0%")
        if v > 0:
            self._pedal_speed_f = float(self.ds.get_value("speed") or 0)
            self._pedal_power_f = float(self.ds.get_value("power") or 0)
        self._ensure_pedal_timer()

    def _on_throttle_released(self):
        self._pedal_throttle_hold = False
        if self.chk_pedal_rebound.isChecked() and self.sl_throttle.value() > 0:
            self._pedal_rebounding = True
            self._ensure_pedal_timer()

    def _on_brake_released(self):
        self._pedal_brake_hold = False
        if self.chk_pedal_rebound.isChecked() and self.sl_brake.value() > 0:
            self._pedal_rebounding = True
            self._ensure_pedal_timer()

    def _press_pedal_preset(self, kind, val):
        self._pedal_rebounding = False
        self._pedal_speed_f = float(self.ds.get_value("speed") or 0)
        self._pedal_power_f = float(self.ds.get_value("power") or 0)
        if kind == "throttle":
            self._pedal_throttle_hold = True
            self._pedal_brake_hold = False
            self.sl_throttle.setValue(val)
        else:
            self._pedal_brake_hold = True
            self._pedal_throttle_hold = False
            self.sl_brake.setValue(val)
        self._ensure_pedal_timer()

    def _release_pedal_preset(self, kind):
        if kind == "throttle":
            self._on_throttle_released()
        else:
            self._on_brake_released()

    def _ensure_pedal_timer(self, _=None):
        need_run = (
            self.sl_throttle.value() > 0
            or self.sl_brake.value() > 0
            or self._pedal_rebounding
            or self.chk_pedal_coast.isChecked()
        )
        if need_run and not self._pedal_timer.isActive():
            self._pedal_speed_f = float(self.ds.get_value("speed") or 0)
            self._pedal_power_f = float(self.ds.get_value("power") or 0)
            self._pedal_timer.start()

    def _sync_slider_ui(self, sl, lbl, title, val):
        iv = int(round(val))
        iv = max(sl.minimum(), min(sl.maximum(), iv))
        if sl.value() != iv:
            sl.blockSignals(True)
            sl.setValue(iv)
            sl.blockSignals(False)
        lbl.setText(f"{title}: {iv}")

    def _pedal_physics_tick(self):
        dt = 0.05  # 20Hz
        thr = self.sl_throttle.value()
        brk = self.sl_brake.value()

        # 松手自动平滑回弹归零
        if self._pedal_rebounding:
            changed = False
            if not self._pedal_throttle_hold and thr > 0:
                thr = max(0, thr - 18)
                self.sl_throttle.blockSignals(True)
                self.sl_throttle.setValue(thr)
                self.sl_throttle.blockSignals(False)
                self.lb_throttle.setText(f"油门深浅: {thr}%")
                changed = True
            if not self._pedal_brake_hold and brk > 0:
                brk = max(0, brk - 18)
                self.sl_brake.blockSignals(True)
                self.sl_brake.setValue(brk)
                self.sl_brake.blockSignals(False)
                self.lb_brake.setText(f"刹车深浅: {brk}%")
                changed = True
            if not changed:
                self._pedal_rebounding = False

        gear = int(self.ds.get_value("gearMode") or 4)
        veh_type = int(self.ds.get_value("vehicleType") or 3)
        is_hev_car = (veh_type != 0)
        spd = self._pedal_speed_f

        # 1. 刹车灯联动 (刹车深度 > 3% 即点亮 3D 自车红色刹车尾灯与反光)
        brake_on = (brk > 3)
        if brake_on != self._pedal_active_brake_light:
            self._pedal_active_brake_light = brake_on
            self.ds.set_value("brakeBeamState", 1 if brake_on else 0)

        # 2. 速度与瞬时功率物理计算
        if brk > 0:
            brk_norm = brk / 100.0
            decel = (brk_norm ** 1.1) * 32.0 + 2.0
            spd = max(0.0, spd - decel * dt)
            # 行驶中刹车触发强动能回收负功率，刹停后回零
            target_kw = -(10.0 + brk_norm * 48.0) * min(1.0, spd / 12.0) if spd > 1.0 else 0.0
            state_txt = f"🛑 制动回收 ({brk}%)" if spd > 1.0 else f"🛑 已刹停 ({brk}%)"
            state_color = "#f87171"
        elif thr > 0:
            thr_norm = thr / 100.0
            if gear == 4:  # D 前进挡
                accel = (thr_norm ** 1.15) * 14.0 - (0.00025 * spd * spd)
                spd = max(0.0, min(200.0, spd + accel * dt))
                target_kw = 6.0 + (thr_norm ** 1.25) * 148.0
                if is_hev_car and thr >= 62:
                    state_txt = f"🔥 混动全力加速 ({thr}%)"
                    state_color = "#fb923c"
                else:
                    state_txt = f"⚡ 纯电加速 ({thr}%)"
                    state_color = "#34d399"
            elif gear == 2:  # R 倒车挡（限速 35 km/h）
                accel = (thr_norm ** 1.1) * 7.5
                spd = max(0.0, min(35.0, spd + accel * dt))
                target_kw = 4.0 + thr_norm * 26.0
                state_txt = f"↩️ 倒车加速 ({thr}%)"
                state_color = "#38bdf8"
            else:  # P / N 挡踩油门：车速锁定 0，微弱怠速/发电反馈
                spd = 0.0
                target_kw = thr_norm * 12.0 if is_hev_car else 0.0
                state_txt = f"🅿️ 空/驻车挡踩油门 ({thr}%)"
                state_color = "#94a3b8"
        else:
            # 双踏板均松开
            if self.chk_pedal_coast.isChecked() and spd > 0.2:
                coast_decel = 2.2 + 0.018 * spd
                spd = max(0.0, spd - coast_decel * dt)
                target_kw = -(4.0 + min(10.0, spd * 0.12)) if spd > 2.0 else 0.0
                state_txt = "🍃 松油滑行回收中"
                state_color = "#38bdf8"
            else:
                target_kw = 0.0
                state_txt = "待命（手动滑块自由控制）"
                state_color = "#94a3b8"

        self._pedal_speed_f = spd
        # 一阶低通阻尼让功率曲线 (TripPowerCard) 更加丝滑真实
        self._pedal_power_f += (target_kw - self._pedal_power_f) * 0.28
        if abs(self._pedal_power_f) < 0.2 and thr == 0 and brk == 0:
            self._pedal_power_f = 0.0

        kw_val = round(self._pedal_power_f, 1)
        spd_int = int(round(spd))

        # 3. 写入车速、功率、能量流、电机/发动机转速
        self.ds.set_value("speed", spd_int)
        self._sync_slider_ui(self.sl_speed, self.lb_speed, "车速(km/h)", spd_int)

        self._on_kw_changed(kw_val)
        self._sync_slider_ui(self.sl_power, self.lb_power, "瞬时功率(kW)", kw_val)

        motor_rpm = int(min(18000, spd * 90.0))
        self.clusterPropChanged.emit("frontMotorRpm", motor_rpm)
        self._sync_slider_ui(self.sl_motor_rpm, self.lb_motor_rpm, "电机转速(RPM)", motor_rpm)

        # 混动急加速 (>62% 油门) 自动触发 DM-i 发动机点火介入，回落 (<45%) 自动熄火
        cur_eng = int(self.ds.get_value("engineSpeed") or 0)
        if is_hev_car and thr >= 62 and gear in (2, 4):
            target_eng = int(1600 + ((thr - 62) / 38.0) * 3400 + spd * 8.0)
            target_eng = min(6000, target_eng)
            self._on_eng_rpm_changed(target_eng)
            self.ds.set_value("engineEnergyFlowDirection", 3)
            self._sync_slider_ui(self.sl_eng_rpm, self.lb_eng_rpm, "发动机转速", target_eng)
        elif cur_eng > 0 and thr < 45:
            self._on_eng_rpm_changed(0)
            self.ds.set_value("engineEnergyFlowDirection", 0)
            self._sync_slider_ui(self.sl_eng_rpm, self.lb_eng_rpm, "发动机转速", 0)

        self.lb_pedal_state.setText(state_txt)
        self.lb_pedal_state.setStyleSheet(f"color: {state_color}; font-size: 11px;")

        # 4. 全部静止且无需滑行时自动停表，不占 CPU 也不干扰手动滑块
        if (
            thr == 0
            and brk == 0
            and not self._pedal_rebounding
            and abs(self._pedal_power_f) < 0.1
            and (not self.chk_pedal_coast.isChecked() or spd <= 0.1)
        ):
            self._pedal_timer.stop()

    def _on_kw_changed(self, kw):
        self.ds.set_value("power", float(kw))
        pct = int(round((kw / 160.0) * 100)) if kw >= 0 else int(round((kw / 60.0) * 100))
        self.ds.set_value("powerPersent", max(-99, min(99, pct)))
        if kw < 0:
            self.ds.set_value("energyFlowDirection", 4)
            self.ds.set_value("energyFlowWheelStatus", 2)
        else:
            self.ds.set_value("energyFlowDirection", 1)
            self.ds.set_value("energyFlowWheelStatus", 1)

    def _on_eng_rpm_changed(self, rpm):
        self.ds.set_value("engineSpeed", int(rpm))
        self.clusterPropChanged.emit("engineRpm", int(rpm))
        is_hev = rpm > 0
        self.ds.set_value("engineColor", 1 if is_hev else 0)
        self.ds.set_value("hevLight", 1 if is_hev else 0)
        self.ds.set_value("evLight", 0 if is_hev else 1)
        if "hevLight" in self._perm_checkboxes:
            self._perm_checkboxes["hevLight"].blockSignals(True)
            self._perm_checkboxes["hevLight"].setChecked(is_hev)
            self._perm_checkboxes["hevLight"].blockSignals(False)
        if "evLight" in self._perm_checkboxes:
            self._perm_checkboxes["evLight"].blockSignals(True)
            self._perm_checkboxes["evLight"].setChecked(not is_hev)
            self._perm_checkboxes["evLight"].blockSignals(False)

    def _on_power_changed(self, idx):
        if idx == 0:
            # OFF -> ON：清除熄火行程总结，恢复电源挡位并触发上电入场动效
            if self.chk_trip.isChecked():
                self.chk_trip.blockSignals(True)
                self.chk_trip.setChecked(False)
                self.chk_trip.blockSignals(False)
            self.ds.set_value("journeyInterfaceDisplay", 0)
            self.ds.set_value("powerGear", 2)
            self.clusterPropChanged.emit("isOnDisplayFlag", True)
        else:
            self.ds.set_value("powerGear", 0)

    def _trigger_boot_sequence(self, anim_param: int):
        """演示 OK 上电动画结束 -> 主界面入场（anim_param=-1 完整75帧开机动画；0 跳过LOGO直看入场）"""
        self._clear_fullscreen_overlays()
        self.cb_power.blockSignals(True)
        self.cb_power.setCurrentIndex(1)
        self.cb_power.blockSignals(False)
        self.ds.set_value("journeyInterfaceDisplay", 0)
        self.ds.set_value("powerGear", 0)
        self.clusterPropChanged.emit("isOnDisplayFlag", False)

        def _start_on():
            self.cb_power.blockSignals(True)
            self.cb_power.setCurrentIndex(0)
            self.cb_power.blockSignals(False)
            self.ds.set_value("powerGear", 2)
            msg_id = int(self.ds.get_value("SEND_MSG_ID_POWER_ON_ANIM") or 1)
            self.ds.emit_plugin_msg(msg_id, int(anim_param))

        QTimer.singleShot(90, _start_on)

    def demo_power_on_anim(self):
        self._trigger_boot_sequence(-1)

    def demo_power_on_entry_only(self):
        self._trigger_boot_sequence(0)

    def demo_power_off_summary(self):
        """演示 行车界面退场 -> 熄火行程总结分层入场"""
        if self.chk_chg.isChecked():
            self.chk_chg.setChecked(False)
        if self.chk_dischg.isChecked():
            self.chk_dischg.setChecked(False)
        self.ds.set_value("journeyMileDisplay", 1)
        self.ds.set_value("journeyMileText", 28.6)
        self.ds.set_value("journeyTimeDisplay", 1)
        self.ds.set_value("journeyTimeHourText", 0.0)
        self.ds.set_value("journeyTimeMinText", 42.0)
        self.ds.set_value("journeyPowerConsumeDisplay", 1)
        self.ds.set_value("journeyPowerConsume", 6.8)
        self.ds.set_value("journeyFuelConsumeDisplay", 1)
        self.ds.set_value("journeyFuelConsume", 0.5)

        def _do_off():
            self._set_gear(1)
            self.sl_speed.setValue(0)
            self.cb_power.blockSignals(True)
            self.cb_power.setCurrentIndex(1)
            self.cb_power.blockSignals(False)
            self.ds.set_value("powerGear", 0)
            self.chk_trip.blockSignals(True)
            self.chk_trip.setChecked(True)
            self.chk_trip.blockSignals(False)
            self.ds.set_value("journeyInterfaceDisplay", 1)

        # 若当前已在熄火总结页，先瞬切回 ON 120ms 再演示完整下电过渡
        if self.ds.get_value("journeyInterfaceDisplay") == 1 or self.ds.get_value("powerGear") != 2:
            self.chk_trip.blockSignals(True)
            self.chk_trip.setChecked(False)
            self.chk_trip.blockSignals(False)
            self.ds.set_value("journeyInterfaceDisplay", 0)
            self.cb_power.blockSignals(True)
            self.cb_power.setCurrentIndex(0)
            self.cb_power.blockSignals(False)
            self.ds.set_value("powerGear", 2)
            self.clusterPropChanged.emit("isOnDisplayFlag", True)
            QTimer.singleShot(260, _do_off)
        else:
            _do_off()

    def _on_charge_toggled(self, on):
        self._charge_stage_timer.stop()
        if on:
            if self.chk_dischg.isChecked():
                self.chk_dischg.setChecked(False)
            if self.chk_trip.isChecked():
                self.chk_trip.setChecked(False)
            soc = int(self.ds.get_value("powerBatterySoc") or 68)
            soc = max(5, min(99, soc))
            self.ds.set_value("chargeBatSoc", soc)
            self.ds.set_value("chargeBatSocDisplay", 1)
            self.ds.set_value("chargePowerDisplay", 1)
            self.ds.set_value("chargeFullTime", 2)
            self.ds.set_value("chargeFullTimeValid", 1)
            self.ds.set_value("chargeTimeHour", 0)
            self.ds.set_value("chargeTimeMin", 26)
            # 先展示充电连接中动画 (index=2)，2.2s 后自动切入充电进度展示 (index=3)
            self.ds.set_value("chargeInterfaceIndex", 2)
            self.ds.set_value("chargeNeedDisplay", 1)
            self._charge_stage_timer.start()
        else:
            self.ds.set_value("chargeNeedDisplay", 0)
            self.ds.set_value("chargeInterfaceIndex", 2)

    def _enter_charging_progress(self):
        if self.chk_chg.isChecked():
            self.ds.set_value("chargeInterfaceIndex", 3)

    def _on_discharge_toggled(self, on):
        self._discharge_stage_timer.stop()
        if on:
            if self.chk_chg.isChecked():
                self.chk_chg.setChecked(False)
            if self.chk_trip.isChecked():
                self.chk_trip.setChecked(False)
            soc = int(self.ds.get_value("powerBatterySoc") or 68)
            soc = max(15, min(100, soc))
            self.ds.set_value("chargeBatSoc", soc)
            self.ds.set_value("chargeBatSocDisplay", 1)
            self.ds.set_value("dischargePowerDisplay", 1)
            self.ds.set_value("exterEnergyDisplay", 0)
            self.ds.set_value("dischargeRemainTime", 1)
            self.ds.set_value("chargeTimeHour", 4)
            self.ds.set_value("chargeTimeMin", 20)
            # 先展示对外放电连接中动画 (index=1)，2.2s 后自动切入对外放电进度展示 (index=2)
            self.ds.set_value("dischargeInterfaceIndex", 1)
            self.ds.set_value("dischargeNeedDisplay", 1)
            self._discharge_stage_timer.start()
        else:
            self.ds.set_value("dischargeNeedDisplay", 0)
            self.ds.set_value("dischargeInterfaceIndex", 1)

    def _enter_discharging_progress(self):
        if self.chk_dischg.isChecked():
            self.ds.set_value("dischargeInterfaceIndex", 2)

    def _on_left_turn(self, on):
        # LightCell 需要 leftTurnLightColor === 4 (绿色) 且 freq=6 (500ms 硬件级闪烁)
        self.ds.set_value("leftTurnLightColor", 4)
        self.ds.set_value("leftTurnLight", 6 if on else 0)
        self.clusterPropChanged.emit("leftTurnLightActive", bool(on))

    def _on_right_turn(self, on):
        # LightCell 需要 rightTurnLightColor === 4 (绿色) 且 freq=6 (500ms 硬件级闪烁)
        self.ds.set_value("rightTurnLightColor", 4)
        self.ds.set_value("rightTurnLight", 6 if on else 0)
        self.clusterPropChanged.emit("rightTurnLightActive", bool(on))

    def _on_hazard(self, on):
        self.btn_lturn.setChecked(on)
        self.btn_rturn.setChecked(on)

    def _on_avh_changed(self, idx):
        if idx == 0:
            self.ds.set_value("avhLight", 1)
            self.ds.set_value("avhLightColor", 4)  # 绿
        elif idx == 1:
            self.ds.set_value("avhLight", 1)
            self.ds.set_value("avhLightColor", 1)  # 白
        else:
            self.ds.set_value("avhLight", 0)

    def _set_all_polling(self, turn_on):
        for cb in self._polling_cbs:
            cb.setChecked(turn_on)

    def _apply_tl_now(self):
        lc = self._tl_color_vals[self.cb_tl_left.currentIndex()]
        sc = self._tl_color_vals[self.cb_tl_str.currentIndex()]
        rc = self._tl_color_vals[self.cb_tl_right.currentIndex()]
        sec = self.sp_tl_sec.value()

        self.ds.set_value("leftSignalLight", 1 if lc > 0 else 0)
        self.ds.set_value("leftSignalLightColor", lc)
        self.ds.set_value("leftLightCountDown", max(1, sec - 6) if lc > 0 else 0)

        self.ds.set_value("straightSignalLight", 1 if sc > 0 else 0)
        self.ds.set_value("straightSignalLightColor", sc)
        self.ds.set_value("straightLightCountDown", sec if sc > 0 else 0)

        self.ds.set_value("rightSignalLight", 1 if rc > 0 else 0)
        self.ds.set_value("rightSignalLightColor", rc)
        self.ds.set_value("rightLightCountDown", sec if rc > 0 else 0)

    def _on_tl_tick(self):
        cur = self.sp_tl_sec.value()
        if cur > 1:
            self.sp_tl_sec.setValue(cur - 1)
        else:
            # 绿(idx 3) -> 黄(idx 2, 3s) -> 红(idx 1, 25s) -> 绿(idx 3, 26s)
            idx = self.cb_tl_str.currentIndex()
            if idx == 3:
                self.cb_tl_str.setCurrentIndex(2)
                self.sp_tl_sec.setValue(3)
            elif idx == 2:
                self.cb_tl_str.setCurrentIndex(1)
                self.sp_tl_sec.setValue(25)
            else:
                self.cb_tl_str.setCurrentIndex(3)
                self.sp_tl_sec.setValue(26)

    # ---------- 左侧 / 右侧 / 中央 / 蓝牙 全区域弹窗控制 ----------
    def _ensure_on_for_popup(self, allow_off: bool = False):
        """触发弹窗时清除会遮挡弹窗的全屏特种界面；allow_off=True 且用户勾选“允许OFF挡居中大弹窗”时保留 OFF 挡"""
        for chk in (self.chk_chg, self.chk_dischg, self.chk_trip, self.chk_track, self.chk_acc_timer):
            if hasattr(self, "chk_chg") and chk.isChecked():
                chk.setChecked(False)
        self.ds.set_value("journeyInterfaceDisplay", 0)
        self.ds.set_value("chargeNeedDisplay", 0)
        self.ds.set_value("dischargeNeedDisplay", 0)
        self.ds.set_value("trackModeNeedDisplay", 0)
        self.ds.set_value("speedUpTimerInterfaceDisplay", 0)
        if allow_off and hasattr(self, "chk_allow_off_popup") and self.chk_allow_off_popup.isChecked():
            return
        if int(self.ds.get_value("powerGear") or 0) != 2:
            self.cb_power.blockSignals(True)
            self.cb_power.setCurrentIndex(0)
            self.cb_power.blockSignals(False)
            self.ds.set_value("powerGear", 2)
            self.clusterPropChanged.emit("isOnDisplayFlag", True)

    def _set_drive_mode_synced(self, dm_val: int):
        """设置 driveMode 并同步第 1 页驾驶模式下拉框，避免界面与数据源脱节"""
        dm_val = int(dm_val)
        self.ds.set_value("driveMode", dm_val)
        if hasattr(self, "cb_drive_mode") and hasattr(self, "_drive_modes"):
            for i, (_, v) in enumerate(self._drive_modes):
                if v == dm_val:
                    if self.cb_drive_mode.currentIndex() != i:
                        self.cb_drive_mode.blockSignals(True)
                        self.cb_drive_mode.setCurrentIndex(i)
                        self.cb_drive_mode.blockSignals(False)
                    break

    def _on_drive_mode_combo_changed(self, idx: int):
        dm_val = self._drive_modes[idx][1]
        self.ds.set_value("driveMode", dm_val)
        if dm_val != 0xD:
            self._saved_drive_mode = None
            if hasattr(self, "btn_left_dms") and self.btn_left_dms.isChecked():
                self.btn_left_dms.blockSignals(True)
                self.btn_left_dms.setChecked(False)
                self.btn_left_dms.setText("😴 左侧DMS")
                self.btn_left_dms.blockSignals(False)
                if int(self.ds.get_value("centerWarningInfo") or 0) == 0x2B:
                    self.ds.set_value("centerWarningInfo", 0)

    def _exit_left_dms_if_active(self, clear_warning: bool = True):
        """退出左侧 DMS（恢复进入前的驾驶模式，必要时清除 0x2B 疲劳弹窗）"""
        was_active = hasattr(self, "btn_left_dms") and self.btn_left_dms.isChecked()
        if was_active:
            self.btn_left_dms.blockSignals(True)
            self.btn_left_dms.setChecked(False)
            self.btn_left_dms.setText("😴 左侧DMS")
            self.btn_left_dms.blockSignals(False)
        if clear_warning and (was_active or int(self.ds.get_value("centerWarningInfo") or 0) == 0x2B):
            self.ds.set_value("centerWarningInfo", 0)
        if self._saved_drive_mode is not None:
            restore = self._saved_drive_mode
            self._saved_drive_mode = None
            self._set_drive_mode_synced(restore)
        elif was_active and int(self.ds.get_value("driveMode") or 1) == 0xD:
            self._set_drive_mode_synced(1)

    def _trigger_left_distance_popup(self, level: int, from_tab4: bool = False):
        """触发左侧 ACC/ICC 定速巡航车间时距弹窗 (1~4格；重复点击同一档位也会强制重发信号)"""
        lv = max(0, min(4, int(level)))
        # 若此前处于极限续航左侧 DMS，先退出并恢复驾驶模式，否则 CentralArea 处于隐藏态看不到车距弹窗
        self._exit_left_dms_if_active(clear_warning=True)

        if not from_tab4 and hasattr(self, "cb_gap_tab4"):
            self.cb_gap_tab4.blockSignals(True)
            self.cb_gap_tab4.setCurrentIndex(lv)
            self.cb_gap_tab4.blockSignals(False)

        if lv == 0:
            self._gap_pin_timer.stop()
            if self.chk_gap_pin.isChecked():
                self.chk_gap_pin.blockSignals(True)
                self.chk_gap_pin.setChecked(False)
                self.chk_gap_pin.blockSignals(False)
            self.ds.set_value("carTimeDisLevel", 0)
            self.ds.force_emit("carTimeDisLevel")
            return

        self._ensure_on_for_popup()
        self._last_gap_level = lv
        # 同步点亮 ACC 图标（若此前被关闭），确保顶部圆环车距徽章也联动显示
        if int(self.ds.get_value("accIndicatorLight") or 0) == 0:
            self.ds.set_value("accIndicatorLight", 1)
            self.ds.set_value("accIndicatorLightColor", 5)
        self.ds.set_value("carTimeDisLevel", lv)
        # 关键修复：5 秒自动隐藏后数值仍为 lv，必须 force_emit 才能再次唤醒 CentralArea.onCarTimeDisLevelChanged
        self.ds.force_emit("carTimeDisLevel")
        if self.chk_gap_pin.isChecked() and not self._gap_pin_timer.isActive():
            self._gap_pin_timer.start()

    def _on_gap_pin_toggled(self, checked: bool):
        if checked:
            cur = int(self.ds.get_value("carTimeDisLevel") or 0)
            lv = cur if 1 <= cur <= 4 else self._last_gap_level
            self._trigger_left_distance_popup(lv)
            self._gap_pin_timer.start()
        else:
            self._gap_pin_timer.stop()

    def _on_gap_pin_tick(self):
        if not self.chk_gap_pin.isChecked():
            self._gap_pin_timer.stop()
            return
        cur = int(self.ds.get_value("carTimeDisLevel") or 0)
        if 1 <= cur <= 4:
            self.ds.force_emit("carTimeDisLevel")
        else:
            self._gap_pin_timer.stop()

    def _on_left_dms_toggled(self, checked: bool):
        """切换 极限续航 (driveMode=0xD) 左侧 DMS 疲劳弹窗：开启 / 再次点击退出并恢复原驾驶模式"""
        if checked:
            self._ensure_on_for_popup()
            self.btn_left_dms.setText("❌ 退出左侧DMS")
            cur_dm = int(self.ds.get_value("driveMode") or 1)
            if cur_dm != 0xD:
                self._saved_drive_mode = cur_dm
            self._set_drive_mode_synced(0xD)
            self.ds.set_value("not261WarningInfoSolutiion", 0)
            self.ds.set_value("not261WarningInfoFunctionId", 0)
            self.ds.set_value("centerWarningInfo", 0x2B)
            self.ds.force_emit("centerWarningInfo")
        else:
            self.btn_left_dms.setText("😴 左侧DMS")
            self.ds.set_value("centerWarningInfo", 0)
            restore = self._saved_drive_mode if self._saved_drive_mode is not None else 1
            self._saved_drive_mode = None
            self._set_drive_mode_synced(restore)

    def _trigger_left_dms_popup(self):
        self.btn_left_dms.setChecked(not self.btn_left_dms.isChecked())

    def _trigger_261_by_id(self, pid: int):
        """按 261 ID 触发右侧弹窗，并同步下拉框与 HEX 输入框"""
        for idx, (_, p) in enumerate(self._popup_presets):
            if p == pid:
                self.cb_popup.setCurrentIndex(idx)
                break
        if pid > 0:
            self.ed_hex_pop.setText(hex(pid))
        if pid == 0:
            self._clear_right_261_popups()
            return
        self._ensure_on_for_popup(allow_off=True)
        if self.chk_comm_err.isChecked():
            self.chk_comm_err.blockSignals(True)
            self.chk_comm_err.setChecked(False)
            self.chk_comm_err.blockSignals(False)
        self.ds.set_value("communicationAbnormality", 0)

        real_pid = pid
        if pid == 0x238:
            self.ds.set_value("lowBatteryWarningColor", 2)
            self.ds.set_value("powerBatterySoc", 12)
        elif pid == -0x238:
            real_pid = 0x238
            self.ds.set_value("lowBatteryWarningColor", 3)
            self.ds.set_value("powerBatterySoc", 6)
        elif pid == 0x13F:
            if not self._any_door_or_belt_open():
                self._set_doors_state({"leftFrontDoor": 1}, trigger_13f=False)

        self.ds.set_value("commonWarningInfoId", 0)
        QTimer.singleShot(40, lambda p=real_pid: self.ds.set_value("commonWarningInfoId", p))

    def _trigger_preset_popup(self):
        _, pid = self._popup_presets[self.cb_popup.currentIndex()]
        self._trigger_261_by_id(pid)

    # ---------- 车门 / 机盖 / 后备箱 0x13F 联动控制 ----------
    def _any_door_or_belt_open(self) -> bool:
        for prop in self._door_cbs_by_prop:
            if int(self.ds.get_value(prop) or 0) != 0:
                return True
        for bprop in ("mainBelt", "subBelt", "secondRowLeftBelt", "secondRowMidBelt", "secondRowRightBelt"):
            if int(self.ds.get_value(bprop) or 0) != 0:
                return True
        return False

    def _sync_door_cb_ui(self, prop: str, is_open: bool):
        for cb in self._door_cbs_by_prop.get(prop, []):
            if cb.isChecked() != is_open:
                cb.blockSignals(True)
                cb.setChecked(is_open)
                cb.blockSignals(False)

    def _show_or_hide_13f_from_doors(self):
        if self._any_door_or_belt_open():
            if self.chk_comm_err.isChecked():
                self.chk_comm_err.blockSignals(True)
                self.chk_comm_err.setChecked(False)
                self.chk_comm_err.blockSignals(False)
            self.ds.set_value("communicationAbnormality", 0)
            # 清除全屏遮挡（保留当前 ON/OFF 挡，OFF 挡下 0x13F 也能自动居中放大显示）
            for chk in (self.chk_chg, self.chk_dischg, self.chk_trip):
                if chk.isChecked():
                    chk.setChecked(False)
            self.ds.set_value("journeyInterfaceDisplay", 0)
            self.ds.set_value("chargeNeedDisplay", 0)
            self.ds.set_value("dischargeNeedDisplay", 0)
            self.ds.set_value("trackModeNeedDisplay", 0)
            self.ds.set_value("speedUpTimerInterfaceDisplay", 0)
            if int(self.ds.get_value("commonWarningInfoId") or 0) != 0x13F:
                self.ds.set_value("commonWarningInfoId", 0x13F)
                # 同步右侧弹窗下拉框显示为 0x13F
                for idx, (_, pid) in enumerate(self._popup_presets):
                    if pid == 0x13F:
                        self.cb_popup.blockSignals(True)
                        self.cb_popup.setCurrentIndex(idx)
                        self.cb_popup.blockSignals(False)
                        break
        else:
            if int(self.ds.get_value("commonWarningInfoId") or 0) == 0x13F:
                self._clear_right_261_popups()

    def _on_door_checkbox_toggled(self, prop: str, checked: bool, from_popup_panel: bool = True):
        self.ds.set_value(prop, 1 if checked else 0)
        self._sync_door_cb_ui(prop, bool(checked))
        if hasattr(self, "chk_door_auto_13f") and self.chk_door_auto_13f.isChecked():
            self._show_or_hide_13f_from_doors()

    def _on_door_belts_toggled(self, checked: bool):
        val = 1 if checked else 0
        self.ds.set_value("mainBelt", val)
        self.ds.set_value("subBelt", val)
        if hasattr(self, "chk_door_auto_13f") and self.chk_door_auto_13f.isChecked():
            self._show_or_hide_13f_from_doors()

    def _on_rear_belt_toggled(self, prop: str, checked: bool):
        self.ds.set_value(prop, 1 if checked else 0)
        if hasattr(self, "chk_door_auto_13f") and self.chk_door_auto_13f.isChecked():
            self._show_or_hide_13f_from_doors()

    def _set_doors_state(self, overrides: dict, belts: bool = None, trigger_13f: bool = True):
        for prop in self._door_cbs_by_prop:
            v = 1 if overrides.get(prop, 0) else 0
            self.ds.set_value(prop, v)
            self._sync_door_cb_ui(prop, bool(v))
        if belts is not None:
            bv = 1 if belts else 0
            for bprop in ("mainBelt", "subBelt", "secondRowLeftBelt", "secondRowMidBelt", "secondRowRightBelt"):
                self.ds.set_value(bprop, bv)
            if hasattr(self, "chk_door_belts") and self.chk_door_belts.isChecked() != bool(bv):
                self.chk_door_belts.blockSignals(True)
                self.chk_door_belts.setChecked(bool(bv))
                self.chk_door_belts.blockSignals(False)
            for cb in getattr(self, "_rear_belt_cbs", {}).values():
                if cb.isChecked() != bool(bv):
                    cb.blockSignals(True)
                    cb.setChecked(bool(bv))
                    cb.blockSignals(False)
        if trigger_13f:
            self._show_or_hide_13f_from_doors()

    def _apply_door_preset(self, preset_key: str):
        if preset_key == "four_doors":
            self._set_doors_state({
                "leftFrontDoor": 1, "rightFrontDoor": 1,
                "leftBackDoor": 1, "rightBackDoor": 1,
                "frontHatchDoor": 0, "luggageDoor": 0,
            }, trigger_13f=True)
        elif preset_key == "all_six":
            self._set_doors_state({
                "leftFrontDoor": 1, "rightFrontDoor": 1,
                "leftBackDoor": 1, "rightBackDoor": 1,
                "frontHatchDoor": 1, "luggageDoor": 1,
            }, trigger_13f=True)
        elif preset_key == "hood":
            self._set_doors_state({"frontHatchDoor": 1}, trigger_13f=True)
        elif preset_key == "trunk":
            self._set_doors_state({"luggageDoor": 1}, trigger_13f=True)
        elif preset_key == "close_all":
            self._set_doors_state({}, belts=False, trigger_13f=True)

    def _trigger_hex_popup(self):
        txt = self.ed_hex_pop.text().strip()
        try:
            pid = int(txt, 16) if txt.lower().startswith("0x") else int(txt)
            if pid == 0:
                self._clear_right_261_popups()
                return
            self._ensure_on_for_popup(allow_off=True)
            if self.chk_comm_err.isChecked():
                self.chk_comm_err.blockSignals(True)
                self.chk_comm_err.setChecked(False)
                self.chk_comm_err.blockSignals(False)
            self.ds.set_value("communicationAbnormality", 0)
            self.ds.set_value("commonWarningInfoId", 0)
            QTimer.singleShot(40, lambda p=pid: self.ds.set_value("commonWarningInfoId", p))
        except ValueError:
            pass

    def _clear_right_261_popups(self):
        self.ds.set_value("commonWarningInfoId", 0)
        self.ds.set_value("communicationAbnormality", 0)
        if self.chk_comm_err.isChecked():
            self.chk_comm_err.blockSignals(True)
            self.chk_comm_err.setChecked(False)
            self.chk_comm_err.blockSignals(False)
        if self.cb_popup.currentIndex() != 0:
            self.cb_popup.blockSignals(True)
            self.cb_popup.setCurrentIndex(0)
            self.cb_popup.blockSignals(False)

    def _on_comm_err_toggled(self, checked: bool):
        if checked:
            self._ensure_on_for_popup(allow_off=True)
            # CommonCommunicationAbnormality 仅在 commonWarningInfoId === 0 时显示
            self.ds.set_value("commonWarningInfoId", 0)
            self.ds.set_value("communicationAbnormality", 1)
        else:
            self.ds.set_value("communicationAbnormality", 0)

    def _on_bt_popup_changed(self, idx: int):
        if not (0 <= idx < len(self._bt_presets)):
            return
        _, ptype = self._bt_presets[idx]
        if ptype == 0:
            self.ds.set_value("phonePromptNeedDisplay", 0)
            self.ds.set_value("phonePromptType", 0)
            return

        self._ensure_on_for_popup()
        # 蓝牙大卡要求无 261/通讯异常且非全屏导航，否则会自动缩小到右上角胶囊
        self._clear_right_261_popups()
        if int(self.ds.get_value("naviType") or 0) == 4:
            self.ds.set_value("naviType", 2)
        self.ds.set_value("callType", 2)
        self.ds.set_value("phoneInfoString", "张经理 138****8888")
        self.ds.set_value("phoneDomain", "广东 深圳")
        self.ds.set_value("callTime", "01:28")
        self.ds.set_value("callTimeInvalid", True)
        self.ds.set_value("phonePromptType", ptype)
        self.ds.set_value("phonePromptNeedDisplay", 1)
        # 强制触发 onPhonePromptTypeChanged 复位 layoutMode="normal" 并重启 5s/2s 缩小计时器
        self.ds.force_emit("phonePromptType")

    def _trigger_center_by_id(self, sol: int, pid: int):
        """按 (sol, pid) 触发中央非 261 弹窗（兼容旧版 sol=0 与新版 sol=1），并同步下拉框与输入框"""
        for idx, (_, s, p) in enumerate(self._center_presets):
            if s == sol and p == pid:
                self.cb_center_pop.setCurrentIndex(idx)
                break
        if pid == 0:
            self._exit_left_dms_if_active(clear_warning=True)
            self.ds.set_value("centerWarningInfo", 0)
            self.ds.set_value("not261WarningInfoFunctionId", 0)
            return

        self.cb_center_sol.setCurrentIndex(0 if sol == 1 else 1)
        self.ed_center_id.setText(str(pid) if sol == 1 else hex(pid))

        self._ensure_on_for_popup()
        # 若此前点过“左侧DMS”切到了极限续航，触发普通中央弹窗时恢复正常驾驶模式以居中展示
        self._exit_left_dms_if_active(clear_warning=False)

        self.ds.set_value("not261WarningInfoSolutiion", sol)
        if sol == 0:
            self.ds.set_value("not261WarningInfoFunctionId", 0)
            if pid == 0xF6:
                self.ds.set_value("modeSwitchType", 2)
                nxt = (int(self.ds.get_value("terrainModePreviewIndex") or 0) + 1) % 6
                self.ds.set_value("terrainModePreviewIndex", nxt)
            self.ds.set_value("centerWarningInfo", pid)
            self.ds.force_emit("centerWarningInfo")
        else:
            self.ds.set_value("centerWarningInfo", 0)
            self.ds.set_value("not261WarningInfoFunctionId", pid)
            self.ds.force_emit("not261WarningInfoFunctionId")

    def _trigger_center_popup(self):
        idx = self.cb_center_pop.currentIndex()
        if not (0 <= idx < len(self._center_presets)):
            return
        _, sol, pid = self._center_presets[idx]
        self._trigger_center_by_id(sol, pid)

    def _trigger_center_custom_id(self):
        txt = self.ed_center_id.text().strip()
        if not txt:
            return
        try:
            pid = int(txt, 16) if txt.lower().startswith("0x") else int(txt, 10)
        except ValueError:
            return
        sol = 1 if self.cb_center_sol.currentIndex() == 0 else 0
        self._trigger_center_by_id(sol, pid)

    def _clear_all_popups(self):
        self._gap_pin_timer.stop()
        for chk in (self.chk_gap_pin, self.chk_comm_err, self.chk_emerg_border):
            if chk.isChecked():
                chk.blockSignals(True)
                chk.setChecked(False)
                chk.blockSignals(False)
        for cb in (self.cb_popup, self.cb_bt_popup, self.cb_center_pop):
            if cb.currentIndex() != 0:
                cb.blockSignals(True)
                cb.setCurrentIndex(0)
                cb.blockSignals(False)
        if hasattr(self, "cb_gap_tab4") and self.cb_gap_tab4.currentIndex() != 0:
            self.cb_gap_tab4.blockSignals(True)
            self.cb_gap_tab4.setCurrentIndex(0)
            self.cb_gap_tab4.blockSignals(False)

        self.ds.set_value("carTimeDisLevel", 0)
        self.ds.force_emit("carTimeDisLevel")
        self.ds.set_value("commonWarningInfoId", 0)
        self.ds.set_value("communicationAbnormality", 0)
        self.ds.set_value("phonePromptNeedDisplay", 0)
        self.ds.set_value("phonePromptType", 0)
        self.ds.set_value("centerWarningInfo", 0)
        self.ds.set_value("not261WarningInfoFunctionId", 0)
        self.ds.set_value("camerasOverspeedWarning", 0)
        self._exit_left_dms_if_active(clear_warning=True)

    def _clear_fullscreen_overlays(self):
        self.chk_chg.setChecked(False)
        self.chk_dischg.setChecked(False)
        self.chk_trip.setChecked(False)
        if hasattr(self, "chk_track"):
            self.chk_track.setChecked(False)
        if hasattr(self, "chk_acc_timer"):
            self.chk_acc_timer.setChecked(False)
        if hasattr(self, "chk_scene_bg"):
            self.chk_scene_bg.setChecked(False)
        if hasattr(self, "_g_demo_timer"):
            self._g_demo_timer.stop()
        if hasattr(self, "_acc_launch_timer"):
            self._acc_launch_timer.stop()
        self._clear_all_popups()
        self.ds.set_value("trackModeNeedDisplay", 0)
        self.ds.set_value("speedUpTimerInterfaceDisplay", 0)
        self.ds.set_value("sceneModeBg", 0)

    # ---------- 一键预设场景 ----------
    def preset_night_elevated(self):
        self._clear_fullscreen_overlays()
        self.cb_power.setCurrentIndex(0)
        self.cb_day_night.setCurrentIndex(0)  # 黑夜
        self.cb_drive_mode.setCurrentIndex(0)  # 标准
        self._set_gear(4)
        self.sl_speed.setValue(68)
        self.sl_power.setValue(22)
        self.sl_eng_rpm.setValue(0)

    def preset_day_city(self):
        self._clear_fullscreen_overlays()
        self.cb_power.setCurrentIndex(0)
        self.cb_day_night.setCurrentIndex(1)  # 白天
        self.cb_drive_mode.setCurrentIndex(1)  # ECO
        self._set_gear(4)
        self.sl_speed.setValue(54)
        self.sl_power.setValue(15)
        self.sl_eng_rpm.setValue(0)

    def preset_sport_hev(self):
        self._clear_fullscreen_overlays()
        self.cb_power.setCurrentIndex(0)
        self.cb_day_night.setCurrentIndex(0)
        self.cb_drive_mode.setCurrentIndex(2)  # SPORT 运动
        self._set_gear(4)
        self.sl_speed.setValue(108)
        self.sl_power.setValue(78)
        self.sl_eng_rpm.setValue(2850)  # 自动点亮 HEV 灯
        self.cb_left_card.setCurrentIndex(8)  # 左卡切到转速表

    def preset_charging(self):
        self._clear_fullscreen_overlays()
        self._set_gear(1)
        self.sl_speed.setValue(0)
        self.chk_chg.setChecked(True)

    def preset_maintenance_popup(self):
        self._clear_fullscreen_overlays()
        self._trigger_261_by_id(0x165)

    def preset_power_off_trip(self):
        self.demo_power_off_summary()

    # ---------- 动态巡航演示 ----------
    def _toggle_auto_drive(self, on):
        if on:
            self.btn_auto_drive.setText("⏸️ 暂停实车动态行驶演示")
            self._drive_timer.start()
            if not self.btn_tl_run.isChecked():
                self.btn_tl_run.setChecked(True)
        else:
            self.btn_auto_drive.setText("▶️ 启动实车动态行驶演示 (车速/功率/转速/红绿灯自动联动)")
            self._drive_timer.stop()

    def _on_drive_sim_tick(self):
        self._sim_tick += 1
        t = self._sim_tick * 0.2
        spd = int(round(65.0 + 30.0 * math.sin(t * 0.22)))
        kw = int(round(18.0 + 48.0 * math.cos(t * 0.22)))
        mrpm = int(spd * 68)

        self.sl_speed.setValue(max(0, spd))
        self.sl_power.setValue(max(-60, min(160, kw)))
        self.sl_motor_rpm.setValue(mrpm)

    # ---------- SR 车道与周围车流模拟控制 ----------
    def _apply_sr_preset(self, preset_key: str):
        if self.sr_sim:
            self.sr_sim.apply_preset(preset_key)
            self._sync_sr_slot_ui()

    def _on_sr_flow_toggled(self, checked: bool):
        self.btn_sr_flow.setText("🎬 SR 动态车流穿梭动画: 运行中" if checked else "⏸️ SR 动态车流穿梭动画: 已定格")
        if self.sr_sim:
            self.sr_sim.set_dynamic_flow(checked)

    def _sync_sr_slot_ui(self):
        if not self.sr_sim or not hasattr(self, "cb_sr_slot"):
            return
        slot_idx = self.cb_sr_slot.currentData() or 1
        info = self.sr_sim.get_slot(int(slot_idx))
        for w in (self.cb_sr_type, self.cb_sr_warn, self.sl_sr_x, self.sl_sr_y):
            w.blockSignals(True)
        for i in range(self.cb_sr_type.count()):
            if self.cb_sr_type.itemData(i) == info["type51"]:
                self.cb_sr_type.setCurrentIndex(i)
                break
        self.cb_sr_warn.setCurrentIndex(max(0, min(3, int(info["warning"]))))
        x_dm = int(round(info["pos_x"] * 10))
        y_m = int(round(info["pos_y"]))
        self.sl_sr_x.setValue(max(-60, min(60, x_dm)))
        self.lb_sr_x.setText(f"横向车道X(分米,左+右-): {x_dm}")
        self.sl_sr_y.setValue(max(-8, min(68, y_m)))
        self.lb_sr_y.setText(f"前后距离Y(米): {y_m}")
        for w in (self.cb_sr_type, self.cb_sr_warn, self.sl_sr_x, self.sl_sr_y):
            w.blockSignals(False)

    def _push_single_sr_slot(self):
        if not self.sr_sim or not hasattr(self, "cb_sr_slot"):
            return
        slot_idx = int(self.cb_sr_slot.currentData() or 1)
        tp = int(self.cb_sr_type.currentData() or 0)
        warn = int(self.cb_sr_warn.currentIndex())
        pos_x = self.sl_sr_x.value() / 10.0
        pos_y = float(self.sl_sr_y.value())
        self.lb_sr_x.setText(f"横向车道X(分米,左+右-): {self.sl_sr_x.value()}")
        self.lb_sr_y.setText(f"前后距离Y(米): {self.sl_sr_y.value()}")
        self.sr_sim.update_single_slot(slot_idx, tp, pos_x, pos_y, warning=warn)

    # ---------- 地图/导航一键预览控制 ----------
    def _on_navi_mode_combo_changed(self, idx: int):
        if 0 <= idx < len(self._navi_vals):
            self.apply_navi_preview(self._navi_vals[idx], from_combo=True)

    def apply_navi_preview(self, mode: int, from_combo: bool = False):
        # 切到正常行车 ON 态 (POWER_GEAR_ON = 2)，清掉会遮挡地图的充放电/行程/弹窗状态
        self.ds.set_value("powerGear", 2)
        if hasattr(self, "cb_power") and self.cb_power.currentIndex() != 0:
            self.cb_power.blockSignals(True)
            self.cb_power.setCurrentIndex(0)
            self.cb_power.blockSignals(False)
        self.ds.set_value("chargeNeedDisplay", 0)
        self.ds.set_value("dischargeNeedDisplay", 0)
        self.ds.set_value("journeyInterfaceDisplay", 0)
        self.ds.set_value("commonWarningInfoId", 0)
        self.ds.set_value("speedUpTimerInterfaceDisplay", 0)
        self.ds.set_value("trackModeNeedDisplay", 0)

        # 确保右侧切到导航菜单页 (rootFirstLevelMenuIndex = 1)
        if hasattr(self, "cb_right_card"):
            if self.cb_right_card.currentIndex() != 1:
                self.cb_right_card.setCurrentIndex(1)
            else:
                self.rightCardChanged.emit(1)

        if not from_combo and hasattr(self, "cb_navi_mode") and mode in self._navi_vals:
            self.cb_navi_mode.blockSignals(True)
            self.cb_navi_mode.setCurrentIndex(self._navi_vals.index(mode))
            self.cb_navi_mode.blockSignals(False)

        if mode == 2:
            # 简易导航默认带一条清晰引导数据，方便直接看到完整卡片；可点“测简易导航无引导态”看提示卡兜底
            if self.ds.get_value("turnIconId", 0) == 0 and not self.ds.get_value("nextRoadName", ""):
                self._test_simple_navi_guided(switch_mode=False)
        elif mode == 4:
            self.clusterPropChanged.emit("xinxi", 1)

        self.ds.set_value("naviType", int(mode))
        self.clusterPropChanged.emit("navimod", int(mode))

    def _test_simple_navi_empty(self):
        self.cb_turn_icon.blockSignals(True)
        self.cb_turn_icon.setCurrentIndex(len(self._turn_icons) - 1)  # 无转向 (0)
        self.cb_turn_icon.blockSignals(False)
        self.sp_nav_dis.blockSignals(True)
        self.sp_nav_dis.setValue(0)
        self.sp_nav_dis.blockSignals(False)
        self.ed_road.blockSignals(True)
        self.ed_road.setText("")
        self.ed_road.blockSignals(False)
        self.ds.set_value("turnIconId", 0)
        self.ds.set_value("nextRoadDisAuto", 0)
        self.ds.set_value("nextRoadName", "")
        self.ds.set_value("naviState", 0)
        self.apply_navi_preview(2)

    def _test_simple_navi_guided(self, switch_mode: bool = True):
        self.cb_turn_icon.blockSignals(True)
        self.cb_turn_icon.setCurrentIndex(0)  # 右转 (2)
        self.cb_turn_icon.blockSignals(False)
        self.sp_nav_dis.blockSignals(True)
        self.sp_nav_dis.setValue(360)
        self.sp_nav_dis.blockSignals(False)
        self.ed_road.blockSignals(True)
        self.ed_road.setText("深南大道")
        self.ed_road.blockSignals(False)
        self.ds.set_value("turnIconId", 2)
        self.ds.set_value("nextRoadDisAuto", 360)
        self.ds.set_value("nextRoadName", "深南大道")
        self.ds.set_value("naviState", 1)
        if switch_mode:
            self.apply_navi_preview(2)

    # =========================================================================
    # 天神之眼 SR 投屏 (0x6D00/0x6D01) & RCC 内置天神 SR 预览联动
    # =========================================================================
    def _on_sr_proj_cfg_toggled(self, checked: bool):
        if self.sr_proj_sim is not None:
            self.sr_proj_sim.set_config_enabled(bool(checked))

    def _refresh_sr_proj_status(self):
        if self.sr_proj_sim is None:
            return
        if hasattr(self, "lb_sr_proj_status"):
            self.lb_sr_proj_status.setText(self.sr_proj_sim.summary_text())
        if hasattr(self, "chk_sr_proj_cfg") and self.chk_sr_proj_cfg.isChecked() != self.sr_proj_sim.config_enabled:
            self.chk_sr_proj_cfg.blockSignals(True)
            self.chk_sr_proj_cfg.setChecked(self.sr_proj_sim.config_enabled)
            self.chk_sr_proj_cfg.blockSignals(False)

    def _switch_sr_workbench_mode(self, mode: int):
        """0=5.1默认三车道(Scene 0), 1=天神之眼SR投屏(Scene 0 + 0x6D00/0x6D01), 2=RCC内置天神SR(Scene 1)"""
        if mode == 0:
            if hasattr(self, "chk_sr_force_cutout") and self.chk_sr_force_cutout.isChecked():
                self.chk_sr_force_cutout.setChecked(False)
            if self.sr_proj_sim is not None:
                self.sr_proj_sim.set_config_enabled(False)
            self.ds.set_value("adasScene", 0)
            if hasattr(self, "cb_scene"):
                self.cb_scene.blockSignals(True)
                self.cb_scene.setCurrentIndex(0)
                self.cb_scene.blockSignals(False)
        elif mode == 1:
            self.ds.set_value("adasScene", 0)
            if hasattr(self, "cb_scene"):
                self.cb_scene.blockSignals(True)
                self.cb_scene.setCurrentIndex(0)
                self.cb_scene.blockSignals(False)
            if self.sr_proj_sim is not None:
                self.sr_proj_sim.set_config_enabled(True)
                if self.sr_proj_sim.last_token == 0:
                    # 若当前加载的 RCC 尚未适配 0x6D00 握手，自动开启强制透视预览方便直接看到底层天神 SR
                    if hasattr(self, "chk_sr_force_cutout") and not self.chk_sr_force_cutout.isChecked():
                        self.chk_sr_force_cutout.setChecked(True)
                else:
                    self.sr_proj_sim.send_ready_now()
        elif mode == 2:
            if hasattr(self, "chk_sr_force_cutout") and self.chk_sr_force_cutout.isChecked():
                self.chk_sr_force_cutout.setChecked(False)
            if self.sr_proj_sim is not None:
                self.sr_proj_sim.set_config_enabled(False)
            self.ds.set_value("adasScene", 1)
            if hasattr(self, "cb_scene"):
                self.cb_scene.blockSignals(True)
                self.cb_scene.setCurrentIndex(1)
                self.cb_scene.blockSignals(False)
            if hasattr(self, "cb_builtin_sr_cam"):
                self.builtinSrCamChanged.emit(int(self.cb_builtin_sr_cam.currentIndex()))

    # =========================================================================
    # 新增全量仿真槽函数（底栏低电/低油 · 单位语言 · 能量流 · 胎压胎温 · 电子后视镜 · WS远境 · APA 2D · 特种全屏）
    # =========================================================================
    def _on_low_bat_alarm_toggled(self, checked: bool):
        if checked:
            self.ds.set_value("batteryAlarm", 1)
            self.ds.set_value("lowPowerBatLightColor", 2)
            self.ds.set_value("lowPowerBatLight", 6)
            self.sl_soc.setValue(10)
        else:
            self.ds.set_value("batteryAlarm", 0)
            self.ds.set_value("lowPowerBatLightColor", 0)
            self.ds.set_value("lowPowerBatLight", 0)
            if self.sl_soc.value() <= 12:
                self.sl_soc.setValue(86)

    def _on_low_fuel_alarm_toggled(self, checked: bool):
        if checked:
            self.ds.set_value("lowFuelAlarm", 1)
            self.ds.set_value("lowFuelLightColor", 2)
            # 实车 DM-i 低油量常态为橙黄油标常亮 (1) + 燃油续航显示 "---"
            self.ds.set_value("lowFuelLight", 1)
            self.sl_fuel_pct.setValue(8)
            self.ds.set_value("fuelMile", "---")
        else:
            self.ds.set_value("lowFuelAlarm", 0)
            self.ds.set_value("lowFuelLightColor", 0)
            self.ds.set_value("lowFuelLight", 0)
            if self.sl_fuel_pct.value() <= 10:
                self.sl_fuel_pct.setValue(78)
            self.ds.set_value("fuelMile", int(self.sl_fuel_mile.value()))

    def _on_speed_unit_changed(self, idx: int):
        u = int(idx)
        for k in ("speedUnit", "odoUnit", "fuelMileUnit", "totalMileUnit", "speedUpSpeedUnit", "speedReminderUnit"):
            self.ds.set_value(k, u)

    def _apply_energy_flow_preset(self, key: str):
        # 切到左侧能量流卡片 (idx=7) 方便直观查看动态光流
        if hasattr(self, "cb_left_card") and self.cb_left_card.currentIndex() != 7:
            self.cb_left_card.setCurrentIndex(7)
        if key == "ev":
            self._set_gear(4)
            self.ds.set_value("motorConfig", 1)
            self.ds.set_value("frontMotorColor", 1)
            self.ds.set_value("rearMotorColor", 0)
            self.ds.set_value("instantFuelConsumeValue", 0.0)
            self.sl_speed.setValue(62)
            self.sl_power.setValue(24)
            self.sl_eng_rpm.setValue(0)
            self.ds.set_value("engineEnergyFlowDirection", 0)
            self.ds.set_value("energyFlowDirection", 1)
        elif key == "hev":
            self._set_gear(4)
            self.ds.set_value("motorConfig", 1)
            self.ds.set_value("instantFuelConsumeValue", 5.8)
            self.sl_speed.setValue(96)
            self.sl_power.setValue(58)
            self.sl_eng_rpm.setValue(2600)
            self.ds.set_value("engineEnergyFlowDirection", 3)
            self.ds.set_value("energyFlowDirection", 1)
        elif key == "regen":
            self._set_gear(4)
            self.ds.set_value("motorConfig", 1)
            self.ds.set_value("instantFuelConsumeValue", 0.0)
            self.sl_speed.setValue(55)
            self.sl_power.setValue(-32)
            self.sl_eng_rpm.setValue(0)
            self.ds.set_value("engineEnergyFlowDirection", 0)
            self.ds.set_value("energyFlowDirection", 4)
        elif key == "idle_chg":
            self._set_gear(1)
            self.ds.set_value("motorConfig", 1)
            self.ds.set_value("instantFuelConsumeValue", 2.4)
            self.sl_speed.setValue(0)
            self.sl_power.setValue(-8)
            self.sl_eng_rpm.setValue(1800)
            self.ds.set_value("engineEnergyFlowDirection", 6)
            self.ds.set_value("energyFlowDirection", 4)
        elif key == "awd":
            self._set_gear(4)
            self.ds.set_value("motorConfig", 3)
            self.ds.set_value("frontMotorColor", 1)
            self.ds.set_value("rearMotorColor", 1)
            self.ds.set_value("instantFuelConsumeValue", 6.5)
            self.sl_speed.setValue(118)
            self.sl_power.setValue(125)
            self.sl_eng_rpm.setValue(3200)
            self.ds.set_value("engineEnergyFlowDirection", 3)
            self.ds.set_value("energyFlowDirection", 3)

    def _apply_tire_alarm_preset(self, mode: str):
        wheels = ["lf", "rf", "lr", "rr"]
        sel = self.cb_tp_wheel.currentIndex() if hasattr(self, "cb_tp_wheel") else 0
        targets = wheels if sel == 4 else [wheels[max(0, min(3, sel))]]

        # 先把四轮复原为正常值，再对目标轮施加异常
        for w in wheels:
            self.ds.set_value(f"{w}TireNormal", 1)
            self.ds.set_value(f"{w}FlatTire", 1)
            self.ds.set_value(f"{w}WheelColor", 1)
            self.ds.set_value(f"{w}TirePressureColor", 1)
            self.ds.set_value(f"{w}TireTempColor", 1)
            self.ds.set_value(f"{w}TirePressureValue", "2.5")
            self.ds.set_value(f"{w}TireTempValue", "32")
            sp = getattr(self, "_tpms_spins", {}).get(f"{w}TirePressureValue")
            if sp is not None:
                sp.blockSignals(True)
                sp.setValue(2.5)
                sp.blockSignals(False)

        if mode == "normal":
            cur_id = int(self.ds.get_value("commonWarningInfoId") or 0)
            if cur_id in (0x13E, 0x234):
                self._clear_right_261_popups()
            return

        self._ensure_on_for_popup()
        pop_id = 0x13E
        for w in targets:
            sp = getattr(self, "_tpms_spins", {}).get(f"{w}TirePressureValue")
            if mode == "low":
                self.ds.set_value(f"{w}TirePressureValue", "1.7")
                self.ds.set_value(f"{w}WheelColor", 2)
                self.ds.set_value(f"{w}TirePressureColor", 2)
                self.ds.set_value(f"{w}FlatTire", 1)
                if sp is not None:
                    sp.blockSignals(True); sp.setValue(1.7); sp.blockSignals(False)
            elif mode == "flat":
                self.ds.set_value(f"{w}TirePressureValue", "0.8")
                self.ds.set_value(f"{w}WheelColor", 3)
                self.ds.set_value(f"{w}TirePressureColor", 3)
                self.ds.set_value(f"{w}FlatTire", 0)
                if sp is not None:
                    sp.blockSignals(True); sp.setValue(0.8); sp.blockSignals(False)
            elif mode == "hot":
                pop_id = 0x234
                self.ds.set_value(f"{w}TireTempValue", "86")
                self.ds.set_value(f"{w}WheelColor", 3)
                self.ds.set_value(f"{w}TireTempColor", 3)

        self.ds.set_value("communicationAbnormality", 0)
        self.ds.set_value("commonWarningInfoId", 0)
        QTimer.singleShot(40, lambda p=pop_id: self.ds.set_value("commonWarningInfoId", p))

    # ---------- 知途 W381 / 远境 WS 通道测试 ----------
    def _on_ws_sr_hb_toggled(self, checked: bool):
        if checked:
            self.btn_ws_sr_hb.setText('🛑 停止 {"instrument_sr":1}')
            self._send_ws_sr_heartbeat()
            self._ws_sr_hb_timer.start()
        else:
            self._ws_sr_hb_timer.stop()
            self.btn_ws_sr_hb.setText('📡 远境WS {"instrument_sr":1}')
            self.wsBroadcastRequested.emit(json.dumps({"instrument_sr": 0}))

    def _send_ws_sr_heartbeat(self):
        self.wsBroadcastRequested.emit(json.dumps({"instrument_sr": 1}))

    def _send_ws_traffic_light_packet(self):
        if not self.chk_ws_tl_mode.isChecked():
            self.chk_ws_tl_mode.setChecked(True)
        self._ws_tl_seq += 1
        sec = self.sp_tl_sec.value() if hasattr(self, "sp_tl_sec") else 22
        payload = {
            "type": "trafficLight",
            "command": 1,
            "version": 1,
            "sequence": self._ws_tl_seq,
            "source": 1,
            "left": [2, "红灯", 1, 0, max(1, sec - 5), 0, 0],
            "straight": [1, "绿灯", 2, 0, sec, 0, 0],
            "right": [0, "", 0, 0, 0, 0, 0],
        }
        self.wsBroadcastRequested.emit(json.dumps(payload, ensure_ascii=False))

    # ---------- 电子后视镜挖孔控制 ----------
    def _set_mirror_status(self, status: int):
        if hasattr(self, "cb_mir_mode") and self.cb_mir_mode.currentIndex() != 0:
            self.cb_mir_mode.blockSignals(True)
            self.cb_mir_mode.setCurrentIndex(0)
            self.cb_mir_mode.blockSignals(False)
        self.clusterPropChanged.emit("mirrorMode", 1)
        self.clusterPropChanged.emit("mirrorStatus", int(status))

    # ---------- APA 2D 泊车雷达波 ----------
    def _on_apa_view_changed(self, idx: int):
        val = self._apa_vals[idx] if 0 <= idx < len(self._apa_vals) else 0
        if val in (3, 4):
            self._ensure_on_for_popup()
            self.ds.set_value("adasScene", 0)
            if int(self.ds.get_value("naviType") or 0) == 4:
                self.ds.set_value("naviType", 2)
        self.ds.set_value("apdPopDisplayStatus", val)
        self._on_apa_dist_changed(self.sl_apa_dist.value())

    def _on_apa_dist_changed(self, dist_cm: int):
        d = max(15, min(150, int(dist_cm)))
        # 距离越近，雷达波档位越高 (1..12 主雷达, 1..7 侧雷达)；颜色 1绿 / 2黄 / 3红
        lvl_main = max(1, min(12, int(round((155 - d) / 11.5))))
        lvl_side = max(1, min(7, int(round((155 - d) / 19.5))))
        disp_clr = 3 if d <= 40 else (2 if d <= 80 else 1)
        st = int(self.ds.get_value("apdPopDisplayStatus") or 0)

        self.ds.set_value("apaFrontAlertDis", d)
        self.ds.set_value("apaRearAlertDis", d)
        self.ds.set_value("apaFrontAlertDisDisplay", disp_clr if st == 4 else 0)
        self.ds.set_value("apaRearAlertDisDisplay", disp_clr if st == 3 else 0)

        f_val = lvl_main if st == 4 else 0
        fs_val = lvl_side if st == 4 else 0
        r_val = lvl_main if st == 3 else 0
        rs_val = lvl_side if st == 3 else 0
        for k in ("apaLeftFrontRadar", "apaLeftMidFrontRadar", "apaRightMidRadar", "apaRightFrontRadar"):
            self.ds.set_value(k, f_val)
        for k in ("apaRangeFsl", "apaRangeFslm", "apaRangeFsr", "apaRangeFsrm"):
            self.ds.set_value(k, fs_val)
        for k in ("apaLeftRearRadar", "apaLeftMidRearRadar", "apaRightMidRearRadar", "apaRightRearRadar"):
            self.ds.set_value(k, r_val)
        for k in ("apaRangeRsl", "apaRangeRslm", "apaRangeRsr", "apaRangeRsrm"):
            self.ds.set_value(k, rs_val)

    # ---------- 特种全屏：充电/超充/预约 · 放电 · ITAC 赛道 · 加速计时 ----------
    def _on_chg_stage_changed(self, idx: int):
        _, st = self._chg_stages[idx]
        self._charge_stage_timer.stop()
        if not self.chk_chg.isChecked():
            self.chk_chg.blockSignals(True)
            self.chk_chg.setChecked(True)
            self.chk_chg.blockSignals(False)
            self.ds.set_value("chargeNeedDisplay", 1)
        self.ds.set_value("chargeInterfaceIndex", st)
        if st == 7:
            self.ds.set_value("reserveCountDownFlag", 2)
            self.ds.set_value("reserveStartHourMinDisplay", 1)
            self.ds.set_value("reserveStartHour", 23)
            self.ds.set_value("reserveStartMin", 0)
            self.ds.set_value("reserveStartDateType", 1)
        elif st == 5:
            self.ds.set_value("chargePauseTip", 1)

    def _on_super_chg_changed(self, idx: int):
        self.ds.set_value("superChargeType", int(idx))
        self.ds.set_value("chargingPortLightADisplay", 2)
        self.ds.set_value("chargingPortLightBDisplay", 2 if idx == 2 else 0)
        self.ds.set_value("superChargePowerDisplay", 1)
        self.ds.set_value("superChargeRemainBatSocDisplay", 1)
        soc = float(self.ds.get_value("powerBatterySoc") or 68)
        self.ds.set_value("superChargeRemainBatSoc", soc + 0.5)
        if idx == 1:
            self.sl_chg_kw.setValue(120)
        elif idx == 2:
            self.sl_chg_kw.setValue(230)

    def _on_dis_stage_changed(self, idx: int):
        _, st = self._dis_stages[idx]
        self._discharge_stage_timer.stop()
        if not self.chk_dischg.isChecked():
            self.chk_dischg.blockSignals(True)
            self.chk_dischg.setChecked(True)
            self.chk_dischg.blockSignals(False)
            self.ds.set_value("dischargeNeedDisplay", 1)
        self.ds.set_value("dischargeInterfaceIndex", st)
        if st in (3, 4):
            self.chk_dis_energy.setChecked(True)

    def _on_track_toggled(self, checked: bool):
        if checked:
            self.chk_chg.setChecked(False)
            self.chk_dischg.setChecked(False)
            self.chk_trip.setChecked(False)
            self.chk_acc_timer.setChecked(False)
            self.ds.set_value("trackTireDisplay", 1)
            self.ds.set_value("trackModeNeedDisplay", 1)
        else:
            if self.btn_g_demo.isChecked():
                self.btn_g_demo.setChecked(False)
            self.ds.set_value("trackModeNeedDisplay", 0)

    def _apply_itac_temp_preset(self, mode: str):
        if not self.chk_track.isChecked():
            self.chk_track.setChecked(True)
        if mode == "green":
            w, b, m = 1, 1, 1
        elif mode == "warm":
            w, b, m = 2, 2, 2
        else:
            w, b, m = 3, 3, 3
        for k in ("trackLfWheelColor", "trackRfWheelColor", "trackLrWheelColor", "trackRrWheelColor"):
            self.ds.set_value(k, w)
        self.ds.set_value("trackBatTempColor", b)
        self.ds.set_value("trackFMotorTempColor", m)
        self.ds.set_value("trackRMotorTempColor", m)

    def _on_g_demo_toggled(self, checked: bool):
        if checked:
            if not self.chk_track.isChecked():
                self.chk_track.setChecked(True)
            self.btn_g_demo.setText("⏹️ 停止 G 值球演示")
            self._g_demo_timer.start()
        else:
            self._g_demo_timer.stop()
            self.btn_g_demo.setText("🌀 G值球自动过弯绕圈演示")
            self.sl_g_ax.setValue(0)
            self.sl_g_ay.setValue(0)

    def _on_g_demo_tick(self):
        self._g_demo_angle += 0.14
        ax = int(round(12.0 * math.cos(self._g_demo_angle)))
        ay = int(round(10.0 * math.sin(self._g_demo_angle * 1.3)))
        self.sl_g_ax.setValue(ax)
        self.sl_g_ay.setValue(ay)

    def _on_acc_timer_toggled(self, checked: bool):
        if checked:
            self.chk_chg.setChecked(False)
            self.chk_dischg.setChecked(False)
            self.chk_trip.setChecked(False)
            self.chk_track.setChecked(False)
            self.ds.set_value("speedUpChronoDisplay", 1 if self.chk_acc_chrono.isChecked() else 0)
            self.ds.set_value("speedUpLoggerDisplay", 1 if self.chk_acc_log.isChecked() else 0)
            self.ds.set_value("speedUpTimerInterfaceDisplay", 1)
        else:
            if self.btn_acc_launch.isChecked():
                self.btn_acc_launch.setChecked(False)
            self.ds.set_value("speedUpTimerInterfaceDisplay", 0)

    def _on_acc_tip_changed(self, idx: int):
        if idx == 0:
            self.ds.set_value("speedUpTipDisplay", 0)
        else:
            self.ds.set_value("speedUpTipText", int(idx))
            self.ds.set_value("speedUpTipDisplay", 1)

    def _on_acc_launch_toggled(self, checked: bool):
        if checked:
            if not self.chk_acc_timer.isChecked():
                self.chk_acc_timer.setChecked(True)
            self._acc_launch_sec = 0.0
            self.ds.set_value("speedUpChronoDisplay", 1)
            self.ds.set_value("speedUpChronoSeconds", 0.0)
            self.ds.set_value("speedUpAnimStatus", 1)
            self.btn_acc_launch.setText("⏹️ 停止弹射读秒")
            self._acc_launch_timer.start()
        else:
            self._acc_launch_timer.stop()
            self.ds.set_value("speedUpAnimStatus", 0)
            self.btn_acc_launch.setText("🚀 模拟 0→100 km/h 弹射读秒冲刺")

    def _on_acc_launch_tick(self):
        self._acc_launch_sec += 0.05
        # 模拟 6.45 秒 0->100 km/h 加速曲线
        progress = min(1.0, self._acc_launch_sec / 6.45)
        spd = int(round(100.0 * (progress ** 0.85)))
        self.ds.set_value("speedUpChronoSeconds", round(self._acc_launch_sec, 2))
        self.sl_speed.setValue(spd)
        if 49 <= spd <= 52:
            self.ds.set_value("speedUp50kmThisTimeSec", int(round(self._acc_launch_sec * 10)))
        if self._acc_launch_sec >= 6.45:
            self.ds.set_value("speedUp100kmThisTimeSec", int(round(self._acc_launch_sec * 10)))
            self.btn_acc_launch.setChecked(False)
