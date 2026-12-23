# -*- coding: utf-8 -*-
"""
雨落倾城 BYD 5.1 仿智驾仪表 - 1:1 全车信号与全图标总控台 (ControlPanel v3.0)
支持控制每一个顶栏/底栏元素、每一个指示灯与43路故障轮巡灯、左侧9张卡片、右侧4张卡片、智驾3D、红绿灯、弹窗与充电行程。
"""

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
        tabs.addTab(self._wrap_scroll(self._build_adas_tl_tab()), "🛣️SR车流/智驾")
        tabs.addTab(self._wrap_scroll(self._build_popup_trip_tab()), "弹窗/充电")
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
        self.cb_drive_mode.currentIndexChanged.connect(
            lambda i: self.ds.set_value("driveMode", self._drive_modes[i][1])
        )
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

        lay.addWidget(g_val)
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
        for idx, (lbl, v_prop, c_prop) in enumerate([
            ("左前 LF", "lfTirePressureValue", "lfTirePressureColor"),
            ("右前 RF", "rfTirePressureValue", "rfTirePressureColor"),
            ("左后 LR", "lrTirePressureValue", "lrTirePressureColor"),
            ("右后 RR", "rrTirePressureValue", "rrTirePressureColor"),
        ]):
            sp = QDoubleSpinBox()
            sp.setRange(1.0, 3.5)
            sp.setSingleStep(0.1)
            sp.setDecimals(1)
            sp.setValue(2.5)
            def _make_tp(vp, cp):
                def _upd(val):
                    self.ds.set_value(vp, f"{val:.1f}")
                    self.ds.set_value(cp, 3 if val < 1.8 else (2 if val < 2.1 else 1))
                return _upd
            sp.valueChanged.connect(_make_tp(v_prop, c_prop))
            tl.addWidget(QLabel(lbl), idx // 2, (idx % 2) * 2)
            tl.addWidget(sp, idx // 2, (idx % 2) * 2 + 1)
        lay.addWidget(g_tpms)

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
        cb_gap.currentIndexChanged.connect(lambda i: self.ds.set_value("carTimeDisLevel", i))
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
        for idx, (lbl, prop) in enumerate([
            ("左前门", "leftFrontDoor"), ("右前门", "rightFrontDoor"),
            ("左后门", "leftBackDoor"), ("右后门", "rightBackDoor"),
            ("前机盖", "frontHatchDoor"), ("后备箱", "luggageDoor"),
            ("踩下刹车灯", "brakeBeamState"), ("倒车灯", "backCarBeamState"),
        ]):
            cb = QCheckBox(lbl)
            cb.toggled.connect(lambda c, p=prop: self.ds.set_value(p, 1 if c else 0))
            dr.addWidget(cb, idx // 4, idx % 4)
        lay.addWidget(g_door)

        lay.addStretch()
        return w

    # =========================================================================
    # Tab 5: 弹窗 / 充电 / 放电 / 熄火行程 / 赛道模式
    # =========================================================================
    def _build_popup_trip_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)

        g_pop = QGroupBox("🔔 261 报警与保养弹窗测试")
        pl = QGridLayout(g_pop)

        self.cb_popup = QComboBox()
        self._popup_presets = [
            ("关闭弹窗 (0x0)", 0x0),
            ("🔧 黄色扳手-距离保养里程 (0x165)", 0x165),
            ("🔧 黄色扳手-距离保养天数 (0x166)", 0x166),
            ("🔧 黄色扳手-请尽快保养 (0x167)", 0x167),
            ("🔧 EV 保养提醒 (0x198)", 0x198),
            ("🔧 HEV 发动机保养提醒 (0x19A)", 0x19A),
            ("🔧 定期保养提醒 (0x228)", 0x228),
            ("🚗 车身车门状态弹窗 (0x13F)", 0x13F),
            ("🛞 胎温胎压报警弹窗 (0x13E)", 0x13E),
        ]
        for name, _ in self._popup_presets:
            self.cb_popup.addItem(name)
        pl.addWidget(self.cb_popup, 0, 0, 1, 3)

        btn_pop = QPushButton("触发弹窗")
        btn_pop.clicked.connect(self._trigger_preset_popup)
        pl.addWidget(btn_pop, 0, 3)

        self.ed_hex_pop = QLineEdit("0x165")
        btn_hex = QPushButton("按HEX触发")
        btn_hex.clicked.connect(self._trigger_hex_popup)
        btn_clr = QPushButton("清除弹窗")
        btn_clr.clicked.connect(lambda: self.ds.set_value("commonWarningInfoId", 0))
        pl.addWidget(self.ed_hex_pop, 1, 0, 1, 2)
        pl.addWidget(btn_hex, 1, 2)
        pl.addWidget(btn_clr, 1, 3)
        lay.addWidget(g_pop)

        # 全屏大界面切换：充电 / 放电 / 熄火本次行程 / 赛道模式 / 加速计时
        g_full = QGroupBox("⚡ 全屏特种界面：充电动画 / 放电 / 熄火行程 / 赛道模式")
        fl = QGridLayout(g_full)

        self.chk_chg = QCheckBox("⚡ 开启充电全屏界面")
        self.chk_chg.toggled.connect(self._on_charge_toggled)
        cb_chg_style = QComboBox()
        cb_chg_style.addItems(["经典充电动画 (0)", "全新流光快充 (1)"])
        cb_chg_style.currentIndexChanged.connect(lambda i: self.clusterPropChanged.emit("chargemod", i))
        fl.addWidget(self.chk_chg, 0, 0, 1, 2)
        fl.addWidget(cb_chg_style, 0, 2, 1, 2)

        self.chk_dischg = QCheckBox("🔌 开启 VTOL 对外放电界面")
        self.chk_dischg.toggled.connect(self._on_discharge_toggled)
        self.chk_trip = QCheckBox("🏁 开启熄火“本次行程”总结")
        self.chk_trip.toggled.connect(lambda c: self.ds.set_value("journeyInterfaceDisplay", 1 if c else 0))
        fl.addWidget(self.chk_dischg, 1, 0, 1, 2)
        fl.addWidget(self.chk_trip, 1, 2, 1, 2)

        # 充电/放电连接动画 -> 进度展示自动过渡定时器（约 2.2 秒，还原实车状态机）
        self._charge_stage_timer = QTimer(self)
        self._charge_stage_timer.setSingleShot(True)
        self._charge_stage_timer.setInterval(2200)
        self._charge_stage_timer.timeout.connect(self._enter_charging_progress)

        self._discharge_stage_timer = QTimer(self)
        self._discharge_stage_timer.setSingleShot(True)
        self._discharge_stage_timer.setInterval(2200)
        self._discharge_stage_timer.timeout.connect(self._enter_discharging_progress)

        chk_track = QCheckBox("🏎️ 开启 ITAC 赛道仪表界面")
        chk_track.toggled.connect(lambda c: self.ds.set_value("trackModeNeedDisplay", 1 if c else 0))
        chk_timer = QCheckBox("⏱️ 开启全屏加速计时器")
        chk_timer.toggled.connect(lambda c: self.ds.set_value("speedUpTimerInterfaceDisplay", 1 if c else 0))
        fl.addWidget(chk_track, 2, 0, 1, 2)
        fl.addWidget(chk_timer, 2, 2, 1, 2)

        lay.addWidget(g_full)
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

    def _trigger_preset_popup(self):
        _, pid = self._popup_presets[self.cb_popup.currentIndex()]
        self.ds.set_value("commonWarningInfoId", 0)
        QTimer.singleShot(40, lambda: self.ds.set_value("commonWarningInfoId", pid))

    def _trigger_hex_popup(self):
        txt = self.ed_hex_pop.text().strip()
        try:
            pid = int(txt, 16) if txt.lower().startswith("0x") else int(txt)
            self.ds.set_value("commonWarningInfoId", 0)
            QTimer.singleShot(40, lambda: self.ds.set_value("commonWarningInfoId", pid))
        except ValueError:
            pass

    def _clear_fullscreen_overlays(self):
        self.chk_chg.setChecked(False)
        self.chk_dischg.setChecked(False)
        self.chk_trip.setChecked(False)
        self.ds.set_value("commonWarningInfoId", 0)
        self.ds.set_value("trackModeNeedDisplay", 0)
        self.ds.set_value("speedUpTimerInterfaceDisplay", 0)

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
        self.cb_popup.setCurrentIndex(1)
        self._trigger_preset_popup()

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
