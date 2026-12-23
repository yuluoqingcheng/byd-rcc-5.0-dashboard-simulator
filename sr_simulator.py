# -*- coding: utf-8 -*-
"""
BYD 5.0 / 5.1 仪表 SR 多车道与周围车流双管线实时仿真引擎 (SrTrafficSimulator)
同时驱动：
1. 5.1 仿智驾管线 (MainADAS.qml / ADASSetting.qml, adasScene=0)：
   - 实时驱动三车道虚实线 + 弯道曲率 + 18路周围3D车辆/骑行/行人/锥桶目标 + 左右盲区预警车
2. 原厂高阶 SR 管线 (MainADAS_SR.qml / TargetModel_HP.qml, adasScene=1)：
   - 完整实现 QAbstractListModel 驱动的 GPU Instancing 车辆模型 (Car / SUV / LargeTruck / Bus / Tricycle)
     及刹车尾灯、转向闪烁灯效，同时通过 CustomLineGeometry 实时生成 3D 曲面车道线网格！
"""

import math
import struct
from PySide6.QtCore import (
    Qt, QObject, Signal, Property, Slot, QTimer,
    QAbstractListModel, QModelIndex, QByteArray, QPointF
)
from PySide6.QtGui import QVector3D
from PySide6.QtQuick3D import QQuick3DGeometry


# 5.1 MainADAS 目标类型枚举 (对应 ADASSetting.qml target_src_paths 索引)
TARGET_TYPES_51 = [
    ("隐藏 (无车)", 0),
    ("🚗 小轿车 (Car)", 1),
    ("🚙 SUV", 11),
    ("🚚 大型货车 (Truck)", 2),
    ("🚌 大巴客车 (Bus)", 10),
    ("🏍️ 摩托车 (Motorcycle)", 8),
    ("🚲 自行车 (Bicycle)", 3),
    ("🛺 三轮车 (Tricycle)", 6),
    ("🚑 救护车 (Ambulance)", 5),
    ("🚶 行人 (Pedestrian)", 4),
    ("🚧 锥桶 (Cone)", 7),
    ("🛢️ 防撞桶 (Drum)", 12),
    ("⚠️ 施工牌 (Sign)", 13),
    ("🔺 三角牌 (Tripod)", 14),
    ("🧱 水马 (Barrier)", 15),
]


# =============================================================================
# 1. 高阶 SR (MainADAS_SR) 3D 车道线几何体生成器 CustomLineGeometry
# =============================================================================

class CustomLineGeometry(QQuick3DGeometry):
    changed = Signal()

    # 全局共享弯道曲率，供所有车道线实例同步弯曲
    _global_curvature = 0.0
    _instances = []

    LINE_X_MAP = {
        1: -1.85,   # 左内侧车道线
        2: 1.85,    # 右内侧车道线
        3: -5.55,   # 左外侧车道线
        4: 5.55,    # 右外侧车道线
        5: -6.20,   # 左路沿石
        6: 6.20,    # 右路沿石
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lineId = 0
        self._leaderLaneWidth = 0.16
        self._lineType = 1
        self._lineWidth = 0.15
        self._laneRadius = 0.0
        CustomLineGeometry._instances.append(self)
        self._rebuild_mesh()

    @classmethod
    def set_global_curvature(cls, curv: float):
        if abs(cls._global_curvature - curv) < 1e-5:
            return
        cls._global_curvature = curv
        alive = []
        for inst in cls._instances:
            try:
                inst._rebuild_mesh()
                alive.append(inst)
            except RuntimeError:
                pass
        cls._instances = alive

    @Property(int, notify=changed)
    def lineId(self):
        return self._lineId

    @lineId.setter
    def lineId(self, v):
        if self._lineId != v:
            self._lineId = int(v)
            self._rebuild_mesh()
            self.changed.emit()

    @Property(float, notify=changed)
    def leaderLaneWidth(self):
        return self._leaderLaneWidth

    @leaderLaneWidth.setter
    def leaderLaneWidth(self, v):
        val = float(v)
        if abs(self._leaderLaneWidth - val) > 1e-4:
            self._leaderLaneWidth = val
            self._rebuild_mesh()
            self.changed.emit()

    @Property(int, notify=changed)
    def lineType(self):
        return self._lineType

    @lineType.setter
    def lineType(self, v):
        self._lineType = int(v)
        self.changed.emit()

    @Property(float, notify=changed)
    def lineWidth(self):
        return self._lineWidth

    @lineWidth.setter
    def lineWidth(self, v):
        self._lineWidth = float(v)
        self._rebuild_mesh()
        self.changed.emit()

    @Property(float, notify=changed)
    def laneRadius(self):
        return self._laneRadius

    @laneRadius.setter
    def laneRadius(self, v):
        self._laneRadius = float(v)
        self._rebuild_mesh()
        self.changed.emit()

    def _rebuild_mesh(self):
        """
        SingleLine.qml 对 Model 施加了 eulerRotation.x = -90，
        因此局部坐标系中：X 为左右横向（米），+Y 指向车头正前方（米），+Z 为垂直地面向上。
        顶点属性与 laneVertexshader.vert 严格对齐:
          - PositionSemantic (vec3, offset 0)
          - TexCoord0Semantic UV0 (vec2, offset 12)
          - TexCoord1Semantic UV1 (vec2, offset 20) -> stride = 28 bytes
        """
        self.clear()
        base_x = self.LINE_X_MAP.get(self._lineId, 0.0)
        half_w = max(0.06, min(0.6, self._leaderLaneWidth * 0.5))
        curv = CustomLineGeometry._global_curvature

        y_start = -12.0
        y_end = 108.0
        steps = 40
        total_len = y_end - y_start

        buf = bytearray()
        min_x, max_x = 1e9, -1e9
        for i in range(steps + 1):
            t = i / steps
            y = y_start + t * total_len
            # 二次抛物线弯道偏移 (仅对车头前方产生自然弯道延伸)
            forward_y = max(0.0, y)
            curve_dx = -curv * (forward_y ** 2) * 0.35
            slope_dx = -curv * 2.0 * forward_y * 0.35
            norm = math.hypot(slope_dx, 1.0)
            dir_x, dir_y = slope_dx / norm, 1.0 / norm

            cx = base_x + curve_dx
            lx = cx - half_w
            rx = cx + half_w
            min_x = min(min_x, lx)
            max_x = max(max_x, rx)

            buf.extend(struct.pack("<7f", lx, y, 0.02, 0.0, t, dir_x, dir_y))
            buf.extend(struct.pack("<7f", rx, y, 0.02, 1.0, t, dir_x, dir_y))

        self.setVertexData(QByteArray(bytes(buf)))
        self.setStride(28)
        self.setBounds(QVector3D(min_x - 0.5, y_start, -0.5), QVector3D(max_x + 0.5, y_end, 0.5))
        self.setPrimitiveType(QQuick3DGeometry.PrimitiveType.TriangleStrip)
        self.addAttribute(
            QQuick3DGeometry.Attribute.Semantic.PositionSemantic,
            0,
            QQuick3DGeometry.Attribute.ComponentType.F32Type,
        )
        self.addAttribute(
            QQuick3DGeometry.Attribute.Semantic.TexCoord0Semantic,
            12,
            QQuick3DGeometry.Attribute.ComponentType.F32Type,
        )
        self.addAttribute(
            QQuick3DGeometry.Attribute.Semantic.TexCoord1Semantic,
            20,
            QQuick3DGeometry.Attribute.ComponentType.F32Type,
        )
        self.update()


# =============================================================================
# 2. 高阶 SR (MainADAS_SR) QAbstractListModel 数据模型簇
# =============================================================================

class SrInstancedVehicleModel(QAbstractListModel):
    """驱动 BaseInstance.qml 的 GPU Instancing 车辆列表模型"""
    ROLE_NAMES = [
        "objectID_i",
        "shape_height_i",
        "shape_length_i",
        "shape_width_i",
        "position_x_i",
        "position_y_i",
        "position_z_i",
        "heading_i",
        "newTypeInfo",
        "crashRisk",
        "newMoveST",
        "newAbsoluteVelocity",
        "newTurnSignalLampSt",
        "newHigh_lowBeamLampsStnalLampSt",
        "newBrakeLightSt",
        "newReversingLightSt",
        "itemTargetName",
    ]

    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._role_map = {Qt.UserRole + 1 + i: name.encode("utf-8") for i, name in enumerate(self.ROLE_NAMES)}
        self._key_by_role = {Qt.UserRole + 1 + i: name for i, name in enumerate(self.ROLE_NAMES)}

    def roleNames(self):
        return self._role_map

    @Property(int, notify=countChanged)
    def count(self):
        return len(self._items)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        key = self._key_by_role.get(role)
        if not key:
            return None
        return self._items[index.row()].get(key, 0)

    def sync_items(self, new_items: list):
        if len(new_items) != len(self._items):
            self.beginResetModel()
            self._items = list(new_items)
            self.endResetModel()
            self.countChanged.emit()
        elif new_items:
            self._items = list(new_items)
            top = self.index(0, 0)
            bot = self.index(len(self._items) - 1, 0)
            self.dataChanged.emit(top, bot)


class SrTargetRenderModel(QAbstractListModel):
    """
    对应 QML 上下文中的 TargetRenderModel：
    本身作为静态障碍物空列表模型，同时挂载全部 11 类动态车辆 Instancing 子模型
    """
    changed = Signal()

    SUB_MODEL_NAMES = [
        "carModel",
        "miniCarModel",
        "suvModel",
        "largeBusModel",
        "hugeTruckModel",
        "largeTruckModel",
        "midTruckModel",
        "miniBusModel",
        "miniTruckModel",
        "tricyclist",
        "tricyclist_Manned",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sub_models = {name: SrInstancedVehicleModel(self) for name in self.SUB_MODEL_NAMES}

    def rowCount(self, parent=QModelIndex()):
        return 0

    def data(self, index, role=Qt.DisplayRole):
        return None

    def roleNames(self):
        return {Qt.UserRole + 1: b"itemTargetName"}

    def get_sub(self, name: str) -> SrInstancedVehicleModel:
        return self._sub_models[name]

    @Property(QObject, constant=True)
    def carModel(self): return self._sub_models["carModel"]
    @Property(QObject, constant=True)
    def miniCarModel(self): return self._sub_models["miniCarModel"]
    @Property(QObject, constant=True)
    def suvModel(self): return self._sub_models["suvModel"]
    @Property(QObject, constant=True)
    def largeBusModel(self): return self._sub_models["largeBusModel"]
    @Property(QObject, constant=True)
    def hugeTruckModel(self): return self._sub_models["hugeTruckModel"]
    @Property(QObject, constant=True)
    def largeTruckModel(self): return self._sub_models["largeTruckModel"]
    @Property(QObject, constant=True)
    def midTruckModel(self): return self._sub_models["midTruckModel"]
    @Property(QObject, constant=True)
    def miniBusModel(self): return self._sub_models["miniBusModel"]
    @Property(QObject, constant=True)
    def miniTruckModel(self): return self._sub_models["miniTruckModel"]
    @Property(QObject, constant=True)
    def tricyclist(self): return self._sub_models["tricyclist"]
    @Property(QObject, constant=True)
    def tricyclist_Manned(self): return self._sub_models["tricyclist_Manned"]


class SrEmptyInstanceHolder(QObject):
    changed = Signal()
    @Property(int, constant=True)
    def count(self): return 0
    @Property("QVariant", constant=True)
    def instanceData(self): return []


def build_sr_target_item_list():
    sub_names = [
        "smallSweeperModel", "adult", "adult_Walk", "adult_Run", "bicyclist",
        "motorcycle", "babycar", "babycar_Manned_Idle", "babycar_Manned_Walk",
        "babycar_Manned_Run", "cat_Idle", "cat_Walk", "cat_Run", "child_Idle",
        "child_Walk", "child_Run", "dog_Idle", "dog_Walk", "dog_Run",
        "bicyclist_Manned_Idle", "bicyclist_Manned_Move",
        "motorcycle_Manned_Idle", "motorcycle_Manned_Move",
        "shoppingTrolley", "shoppingTrolley_Manned_Idle",
        "shoppingTrolley_Manned_Walk", "shoppingTrolley_Manned_Run",
        "basement_Area", "crosswalks", "entrance_and_exit_of_basement",
        "gridlines", "ground_marching_arrow_reticle", "limitedBlock",
        "traffic_Barrier_Type_Warning_triangles_for_motor_vehicle",
        "traffic_Barrier_Type_Warnning_Triangle", "waterHorse",
        "bucket", "charging_Pile", "fence", "fire_Box", "fire_Hydrant",
        "pillar_Stone_Pier", "spherical_Stone_Pier", "square_Stone_Pier",
        "thin_Round_Pile", "traffic_Barrier_Type_Bollard_Sleeve",
        "traffic_Barrier_Type_Cone", "traffic_Barrier_Type_Parking_Lock",
        "trash_Can", "trees",
    ]
    attrs = {"changed": Signal()}

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        self._holder = SrEmptyInstanceHolder(self)
        self._vis_limit = -103.0
        self._target_array = []

    attrs["__init__"] = __init__
    attrs["visiblePosLimit"] = Property(
        float,
        lambda self: self._vis_limit,
        lambda self, v: setattr(self, "_vis_limit", float(v)),
        notify=attrs["changed"],
    )
    attrs["targetArray"] = Property("QVariant", lambda self: self._target_array, notify=attrs["changed"])

    for nm in sub_names:
        attrs[nm] = Property(QObject, lambda self: self._holder, constant=True)

    cls = type("SrTargetItemList", (QObject,), attrs)
    return cls()


class SrNewLineModel(QAbstractListModel):
    """驱动 RoadLines/MainPage.qml 的高阶 SR 3D 车道线模型"""
    ROLE_NAMES = [
        "new_LineID",
        "lineType",
        "new_LineWarningColor",
        "lineColor",
        "new_LineWidth",
        "sys_time_us",
        "lineTypeName",
        "newFieldListLen",
        "lineLength",
        "lineCenter",
        "lineAngle",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._role_map = {Qt.UserRole + 1 + i: name.encode("utf-8") for i, name in enumerate(self.ROLE_NAMES)}
        self._key_by_role = {Qt.UserRole + 1 + i: name for i, name in enumerate(self.ROLE_NAMES)}
        self._lines = []
        self.set_standard_3lanes(warning_color=1)

    def roleNames(self):
        return self._role_map

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._lines)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._lines)):
            return None
        key = self._key_by_role.get(role)
        return self._lines[index.row()].get(key) if key else None

    def set_standard_3lanes(self, warning_color: int = 1):
        """生成左外实线、左内虚线、右内虚线、右外实线 + 两侧路沿石"""
        self.beginResetModel()
        self._lines = [
            {
                "new_LineID": 1, "lineType": 2, "new_LineWarningColor": warning_color, "lineColor": 3,
                "new_LineWidth": 0.16, "sys_time_us": 0, "lineTypeName": "SingleDashedLine",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(-1.85, 40.0), "lineAngle": 0.0,
            },
            {
                "new_LineID": 2, "lineType": 2, "new_LineWarningColor": warning_color, "lineColor": 3,
                "new_LineWidth": 0.16, "sys_time_us": 0, "lineTypeName": "SingleDashedLine",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(1.85, 40.0), "lineAngle": 0.0,
            },
            {
                "new_LineID": 3, "lineType": 1, "new_LineWarningColor": 0, "lineColor": 0,
                "new_LineWidth": 0.16, "sys_time_us": 0, "lineTypeName": "SingleSolidLine",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(-5.55, 40.0), "lineAngle": 0.0,
            },
            {
                "new_LineID": 4, "lineType": 1, "new_LineWarningColor": 0, "lineColor": 0,
                "new_LineWidth": 0.16, "sys_time_us": 0, "lineTypeName": "SingleSolidLine",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(5.55, 40.0), "lineAngle": 0.0,
            },
            {
                "new_LineID": 5, "lineType": 7, "new_LineWarningColor": 0, "lineColor": 0,
                "new_LineWidth": 0.25, "sys_time_us": 0, "lineTypeName": "RoadEdge",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(-6.20, 40.0), "lineAngle": 0.0,
            },
            {
                "new_LineID": 6, "lineType": 7, "new_LineWarningColor": 0, "lineColor": 0,
                "new_LineWidth": 0.25, "sys_time_us": 0, "lineTypeName": "RoadEdge",
                "newFieldListLen": 20, "lineLength": 110.0, "lineCenter": QPointF(6.20, 40.0), "lineAngle": 0.0,
            },
        ]
        self.endResetModel()


class SrAdasDataSource(QObject):
    """完整对齐 MainADAS_SR.qml 与 ADASSetting_DevQ.qml 所需的 ADASDataSource 属性"""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timeout = False
        self._view_angle_setted = True
        self._view_angle_req = 2   # 2: 标准行车视角, 3: 高速远景视角
        self._enable_timeout = False
        self._planning_status = True
        self._curvature = 0.0
        self._planning_pts = self._build_planning_points(0.0)

    @staticmethod
    def _build_planning_points(curvature: float):
        pts = []
        for i in range(20):
            y = 4.0 + i * 3.2
            x = curvature * (y * y) * 0.5
            pts.append(QPointF(x, y))
        return pts

    def set_curvature(self, curvature: float):
        self._curvature = float(curvature)
        self._planning_pts = self._build_planning_points(self._curvature)
        self.changed.emit()

    def set_planning_status(self, enabled: bool):
        self._planning_status = bool(enabled)
        self.changed.emit()

    @Property(bool, notify=changed)
    def dataRecieveTimeOut(self): return self._timeout

    @Property(bool, notify=changed)
    def newViewAngleSetted(self): return self._view_angle_setted
    @newViewAngleSetted.setter
    def newViewAngleSetted(self, v):
        self._view_angle_setted = bool(v)
        self.changed.emit()

    @Property(int, notify=changed)
    def newViewAngleReq(self): return self._view_angle_req
    @newViewAngleReq.setter
    def newViewAngleReq(self, v):
        self._view_angle_req = int(v)
        self.changed.emit()

    @Property(bool, notify=changed)
    def enableTimeoutFunction(self): return self._enable_timeout
    @enableTimeoutFunction.setter
    def enableTimeoutFunction(self, v):
        self._enable_timeout = bool(v)

    @Property("QVariant", notify=changed)
    def planningLinePoints(self): return self._planning_pts

    @Property(bool, notify=changed)
    def planningLineStatus(self): return self._planning_status

    @Slot()
    def startTimeOutTimer(self):
        pass


# =============================================================================
# 2.5 天神之眼 SR 投屏握手状态机模拟器 (严格对齐 v27 SO 0x6D00 ↔ 0x6D01 协议)
# =============================================================================

class SrProjectionSimulator(QObject):
    """
    模拟 libBydDataSourceForDi51Qt.so (v27) 的天神之眼 SR 投屏双向握手：
      - 监听 QML 发来的 sendPluginMsgInt(0x6D00, pageToken * 2 + eligible)
      - 当 config_enabled && auto_ready && eligible==1 时，延迟 180ms 回复
        pluginMsgReceived(0x6D01, pageToken * 2 + 1) 表示 C010=1 / C019=0 就绪
      - 支持手动触发就绪、显式停止/降级回退、发送旧 Token 迟到回执（验证防误切）
    """
    MSG_QML_PAGE_ELIGIBLE = 0x6D00
    MSG_SO_READY_REPLY = 0x6D01

    stateChanged = Signal()
    logMessage = Signal(str)

    def __init__(self, ds, parent=None):
        super().__init__(parent)
        self.ds = ds
        self.config_enabled = False
        self.auto_ready = True
        self.force_preview = False

        self.last_token = 0
        self.last_eligible = 0
        self.projection_ready = False
        self.handshake_count = 0
        self.last_event_text = "未收到 QML 0x6D00 上报（待适配或未切入智驾页）"

        self._reply_timer = QTimer(self)
        self._reply_timer.setSingleShot(True)
        self._reply_timer.setInterval(180)
        self._reply_timer.timeout.connect(self._on_auto_ready_timeout)

    def set_config_enabled(self, enabled: bool):
        self.config_enabled = bool(enabled)
        self._reply_timer.stop()
        if not self.config_enabled:
            if self.projection_ready and self.last_token > 0:
                self._emit_reply(self.last_token, False, "配置关闭，撤销投屏显示")
            self.projection_ready = False
            self.last_event_text = "cluster_config.json: adas_sr_projection=false（已关闭）"
        else:
            self.last_event_text = "cluster_config.json: adas_sr_projection=true（等待 0x6D00）"
            if self.auto_ready and self.last_token > 0 and self.last_eligible == 1:
                self._reply_timer.start()
        self.stateChanged.emit()

    def set_auto_ready(self, enabled: bool):
        self.auto_ready = bool(enabled)
        if self.config_enabled and self.auto_ready and self.last_token > 0 and self.last_eligible == 1 and not self.projection_ready:
            self._reply_timer.start()
        self.stateChanged.emit()

    def set_force_preview(self, enabled: bool):
        self.force_preview = bool(enabled)
        self.stateChanged.emit()

    @Slot(int, "QVariant")
    def on_plugin_msg_sent(self, msg_id, value):
        if int(msg_id) != self.MSG_QML_PAGE_ELIGIBLE:
            return
        try:
            raw = int(value)
        except Exception:
            return
        token = raw >> 1
        eligible = raw & 1
        self.last_token = token
        self.last_eligible = eligible
        self.handshake_count += 1
        self._reply_timer.stop()

        if not self.config_enabled:
            self.projection_ready = False
            self.last_event_text = f"收到 0x6D00(token={token}, eligible={eligible}) | 配置关闭不响应"
            self.logMessage.emit(f"👁️ [SR投屏] {self.last_event_text}")
            self.stateChanged.emit()
            return

        if eligible == 0:
            self.projection_ready = False
            self.last_event_text = f"收到 0x6D00(token={token}, eligible=0) → 撤销本轮资格，回退本地三车道"
            self.logMessage.emit(f"👁️ [SR投屏] {self.last_event_text}")
            self.stateChanged.emit()
            return

        # eligible == 1
        self.projection_ready = False
        if self.auto_ready:
            self.last_event_text = f"收到 0x6D00(token={token}, eligible=1) → 请求 B010=1，等待 C010=1/C019=0..."
            self.logMessage.emit(f"👁️ [SR投屏] {self.last_event_text}")
            self._reply_timer.start()
        else:
            self.last_event_text = f"收到 0x6D00(token={token}, eligible=1) | 手动模式：等待点击【发送就绪】"
            self.logMessage.emit(f"👁️ [SR投屏] {self.last_event_text}")
        self.stateChanged.emit()

    def _on_auto_ready_timeout(self):
        if self.config_enabled and self.last_eligible == 1 and self.last_token > 0:
            self._emit_reply(self.last_token, True, "自动就绪(C010=1/C019=0)")

    def _emit_reply(self, token: int, ready: bool, reason: str):
        payload = (int(token) * 2) + (1 if ready else 0)
        self.projection_ready = bool(ready)
        self.last_event_text = f"回复 0x6D01(token={token}, ready={1 if ready else 0}) · {reason}"
        self.logMessage.emit(f"👁️ [SR投屏] {self.last_event_text}")
        self.ds.emit_plugin_msg(self.MSG_SO_READY_REPLY, payload)
        self.stateChanged.emit()

    def send_ready_now(self):
        self._reply_timer.stop()
        if not self.config_enabled:
            self.config_enabled = True
        token = self.last_token if self.last_token > 0 else 1
        self._emit_reply(token, True, "手动触发就绪(C010=1/C019=0)")

    def send_stop_now(self):
        self._reply_timer.stop()
        token = self.last_token if self.last_token > 0 else 1
        self._emit_reply(token, False, "显式停止/降级 → 恢复三车道")

    def send_stale_token(self):
        stale = max(1, (self.last_token - 1) if self.last_token > 1 else 999)
        payload = stale * 2 + 1
        self.last_event_text = f"测试旧 Token 迟到回执 0x6D01(token={stale}, ready=1)（当前={self.last_token}）"
        self.logMessage.emit(f"🧪 [SR投屏] {self.last_event_text}")
        self.ds.emit_plugin_msg(self.MSG_SO_READY_REPLY, payload)
        self.stateChanged.emit()

    def summary_text(self) -> str:
        cfg = "🟢 开" if self.config_enabled else "⚪ 关"
        rdy = "🟢 投屏就绪" if self.projection_ready else "🟡 本地三车道"
        tok = str(self.last_token) if self.last_token > 0 else "--"
        return f"配置:{cfg} | 状态:{rdy} | Token:{tok} (elig={self.last_eligible}) | 次数:{self.handshake_count}\n{self.last_event_text}"


# =============================================================================
# 3. 双引擎统一 SR 车道与周围车流控制器 (SrTrafficSimulator)
# =============================================================================

class SrTrafficSimulator(QObject):
    """
    统一管理周围最多 18 个交通参与者 + 车道曲率 + 动态车流穿梭动画，
    同时向 5.1 MainADAS (DataSource.target1..18) 与 高阶 SR (TargetRenderModel) 实时同步！
    """
    stateChanged = Signal()

    def __init__(self, ds, target_render_model: SrTargetRenderModel, new_line_model: SrNewLineModel, parent=None):
        super().__init__(parent)
        self.ds = ds
        self.tr_model = target_render_model
        self.line_model = new_line_model

        self.current_preset = "highway"
        self.dynamic_enabled = True
        self._tick = 0.0

        # 每个槽位字典: {slot: 1..18, type51: int, pos_x: float(左正右负,m), pos_y: float(前方正,m),
        #               dir_deg: float, warning: int, rel_speed: float(m/s), turn_lamp: int, brake: int}
        self.targets = [self._empty_slot(i) for i in range(1, 19)]

        self._timer = QTimer(self)
        self._timer.setInterval(50)  # 20 FPS 丝滑车流推进
        self._timer.timeout.connect(self._on_anim_tick)

        # 默认即刻加载“高速三车道车流”并开启穿梭动画，一打开就能看到生动的 SR 车道车流！
        self.apply_preset("highway")
        self.set_dynamic_flow(True)

    @staticmethod
    def _empty_slot(slot_idx: int) -> dict:
        return {
            "slot": slot_idx,
            "type51": 0,
            "pos_x": 0.0,
            "pos_y": 0.0,
            "dir_deg": 0.0,
            "warning": 0,
            "rel_speed": 0.0,
            "turn_lamp": 0,
            "brake": 0,
        }

    def set_dynamic_flow(self, enabled: bool):
        self.dynamic_enabled = bool(enabled)
        if self.dynamic_enabled:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.stateChanged.emit()

    def set_curvature(self, radius_val: float):
        r = max(-0.028, min(0.028, float(radius_val)))
        self.ds.set_value("laneRadius", r)
        CustomLineGeometry.set_global_curvature(r)

    def apply_preset(self, preset_name: str):
        self.current_preset = preset_name
        self.targets = [self._empty_slot(i) for i in range(1, 19)]
        self.ds.set_value("alertTargetIndex", 0)
        self.ds.set_value("targetAlertStatus", 0)

        # 确保三车道虚实线正常开启
        if preset_name != "clear":
            self.ds.set_value("leftLine1Distance", 1.8)
            self.ds.set_value("rightLine1Distance", -1.8)
            self.ds.set_value("leftLine2Distance", 5.4)
            self.ds.set_value("rightLine2Distance", -5.4)
            self.ds.set_value("leftLine1Type", 2)
            self.ds.set_value("rightLine1Type", 2)
            self.ds.set_value("leftLine2Type", 1)
            self.ds.set_value("rightLine2Type", 1)

        if preset_name == "highway":
            # 🛣️ 高速三车道标准领航车流：前车跟车蓝标 + 左道超车 SUV + 右道大货车 + 远近伴行轿车
            self._set_slot(1, type51=1,  pos_x=0.0,  pos_y=24.0, warning=1, rel_speed=0.0)     # 自车道领航跟车轿车
            self._set_slot(2, type51=11, pos_x=3.6,  pos_y=12.0, warning=0, rel_speed=4.2)     # 左车道加速超车 SUV
            self._set_slot(3, type51=2,  pos_x=-3.6, pos_y=32.0, warning=0, rel_speed=-3.5)    # 右车道慢速大型货车
            self._set_slot(4, type51=1,  pos_x=3.6,  pos_y=46.0, warning=0, rel_speed=3.2)     # 左车道远端轿车
            self._set_slot(5, type51=1,  pos_x=-3.6, pos_y=8.0,  warning=0, rel_speed=-2.5)    # 右车道近侧轿车
            self._set_slot(6, type51=11, pos_x=0.0,  pos_y=56.0, warning=0, rel_speed=0.5)     # 自车道远端 SUV

        elif preset_name == "cut_in":
            # 🔀 旁车打灯压线变道加塞：左前轿车斜切压线 + 黄色预警 + 右转向闪烁
            self._set_slot(1, type51=1,  pos_x=0.0,  pos_y=36.0, warning=1, rel_speed=0.0)
            self._set_slot(5, type51=1,  pos_x=1.55, pos_y=14.5, dir_deg=-14.0, warning=2, rel_speed=1.2, turn_lamp=2, brake=1)
            self._set_slot(2, type51=11, pos_x=-3.6, pos_y=20.0, warning=0, rel_speed=-2.2)
            self._set_slot(3, type51=2,  pos_x=3.6,  pos_y=42.0, warning=0, rel_speed=2.8)

        elif preset_name == "aeb":
            # 🚨 前车急刹碰撞高危告警 (AEB)：近距离红色高亮车模 + 急刹尾灯 + 告警图标
            self._set_slot(1, type51=1,  pos_x=0.0,  pos_y=9.2,  warning=3, rel_speed=-1.5, brake=1)
            self._set_slot(2, type51=11, pos_x=3.6,  pos_y=18.0, warning=0, rel_speed=3.0)
            self._set_slot(3, type51=10, pos_x=-3.6, pos_y=22.0, warning=0, rel_speed=-2.0)
            self.ds.set_value("alertTargetIndex", 5)  # target_alert_type_01 对应 alertTargetIndex===5
            self.ds.set_value("targetAlertStatus", 2)

        elif preset_name == "urban":
            # 🏙️ 城市复杂道路混行：公交大巴 + SUV + 摩托车 + 骑行自行车 + 行人 + 救护车
            self._set_slot(1, type51=10, pos_x=0.0,  pos_y=26.0, warning=1, rel_speed=0.0)     # 正前方公交大巴
            self._set_slot(2, type51=11, pos_x=3.6,  pos_y=16.0, warning=0, rel_speed=2.6)     # 左道 SUV
            self._set_slot(5, type51=8,  pos_x=-2.5, pos_y=13.0, warning=2, rel_speed=1.8)     # 右侧穿行摩托车
            self._set_slot(6, type51=3,  pos_x=-4.3, pos_y=21.0, warning=0, rel_speed=-2.2)    # 非机动车道自行车
            self._set_slot(7, type51=4,  pos_x=-5.1, pos_y=10.5, warning=0, rel_speed=-3.0)    # 路侧行人
            self._set_slot(8, type51=5,  pos_x=3.6,  pos_y=44.0, warning=0, rel_speed=4.5)     # 远端救护车

        elif preset_name == "cones":
            # 🚧 右侧车道施工锥桶导流阵 + 左道通行车流
            self._set_slot(1, type51=1,  pos_x=0.0,  pos_y=25.0, warning=1, rel_speed=0.0)
            self._set_slot(2, type51=11, pos_x=3.6,  pos_y=15.0, warning=0, rel_speed=3.5)
            # 6个渐变收窄导流锥桶 + 施工牌 + 防撞桶
            cone_positions = [(-4.4, 10.0), (-3.9, 15.0), (-3.4, 20.0), (-2.9, 25.0), (-2.5, 30.0), (-2.3, 35.0)]
            for idx, (cx, cy) in enumerate(cone_positions, start=5):
                self._set_slot(idx, type51=7, pos_x=cx, pos_y=cy, warning=2, rel_speed=0.0)
            self._set_slot(11, type51=13, pos_x=-3.6, pos_y=40.0, warning=2, rel_speed=0.0)    # 施工标牌
            self._set_slot(12, type51=12, pos_x=-4.8, pos_y=8.0,  warning=2, rel_speed=0.0)    # 防撞桶

        elif preset_name == "clear":
            # 🧹 清空全部周围目标物，仅保留自车
            pass

        self._flush_to_both_pipelines()
        self.stateChanged.emit()

    def _set_slot(self, slot_idx: int, type51: int, pos_x: float, pos_y: float,
                  dir_deg: float = 0.0, warning: int = 0, rel_speed: float = 0.0,
                  turn_lamp: int = 0, brake: int = 0):
        self.targets[slot_idx - 1] = {
            "slot": slot_idx,
            "type51": int(type51),
            "pos_x": float(pos_x),
            "pos_y": float(pos_y),
            "dir_deg": float(dir_deg),
            "warning": int(warning),
            "rel_speed": float(rel_speed),
            "turn_lamp": int(turn_lamp),
            "brake": int(brake),
        }

    def update_single_slot(self, slot_idx: int, type51: int, pos_x: float, pos_y: float,
                           dir_deg: float = 0.0, warning: int = 0):
        old = self.targets[slot_idx - 1]
        self._set_slot(
            slot_idx,
            type51=type51,
            pos_x=pos_x,
            pos_y=pos_y,
            dir_deg=dir_deg,
            warning=warning,
            rel_speed=old.get("rel_speed", 0.0),
            turn_lamp=old.get("turn_lamp", 0),
            brake=1 if warning == 3 else 0,
        )
        self._flush_to_both_pipelines()

    def get_slot(self, slot_idx: int) -> dict:
        return dict(self.targets[slot_idx - 1])

    def _on_anim_tick(self):
        self._tick += 0.05
        ego_speed_kmh = float(self.ds.get_value("speed", 68))
        speed_factor = max(0.25, ego_speed_kmh / 70.0) if ego_speed_kmh > 0 else 0.0
        if speed_factor == 0.0:
            return

        for idx, t in enumerate(self.targets):
            tp = t["type51"]
            if tp == 0:
                continue

            # 1号领航前车：围绕安全跟车距离做真实柔和呼吸波动
            if t["slot"] == 1 and self.current_preset in ("highway", "urban", "cones"):
                base_y = 24.0 if self.current_preset == "highway" else 25.5
                t["pos_y"] = base_y + 2.8 * math.sin(self._tick * 0.9)
            elif t["slot"] == 1 and self.current_preset == "aeb":
                # AEB 急刹前车从 22m 逼近到 8.5m 循环演示
                y = t["pos_y"] - 0.28 * speed_factor
                if y < 8.2:
                    y = 24.0
                t["pos_y"] = y
            elif t["slot"] == 5 and self.current_preset == "cut_in":
                # 旁车压线加塞循环演示：从左车道 x=3.6 平滑斜切变道至自车道 x=0.1
                phase = (self._tick * 0.35) % 1.0
                if phase < 0.65:
                    p = phase / 0.65
                    t["pos_x"] = 3.6 * (1.0 - p) + 0.15 * p
                    t["pos_y"] = 12.0 + 7.0 * p
                    t["dir_deg"] = -15.0 * math.sin(p * math.pi)
                    t["warning"] = 2 if t["pos_x"] < 2.3 else 0
                else:
                    t["pos_x"] = 0.15
                    t["pos_y"] = 19.0 + (phase - 0.65) * 18.0
                    t["dir_deg"] = 0.0
                    t["warning"] = 1
            elif tp in (7, 12, 13, 14, 15):
                # 施工锥桶/路障随自车前进而向后掠过并循环出现
                y = t["pos_y"] - 0.38 * speed_factor
                if y < -4.0:
                    y += 46.0
                t["pos_y"] = y
            else:
                # 两侧相邻车道车辆按相对速度真实超车或退后循环
                rel_v = t["rel_speed"]
                if abs(rel_v) > 0.05:
                    y = t["pos_y"] + rel_v * 0.05 * speed_factor
                    if y > 68.0:
                        y = -8.0
                    elif y < -8.0:
                        y = 66.0
                    t["pos_y"] = y

        self._flush_to_both_pipelines()

    def _flush_to_both_pipelines(self):
        """将当前 18 个槽位同步写入 5.1 DataSource 与高阶 SR QAbstractListModel"""
        # 1. 写入 5.1 MainADAS (DataSource.target1..18)
        for t in self.targets:
            i = t["slot"]
            tp = t["type51"]
            self.ds.set_value(f"target{i}State", tp)
            if tp != 0:
                self.ds.set_value(f"target{i}PosX", round(t["pos_x"], 3))
                self.ds.set_value(f"target{i}PosY", round(t["pos_y"], 3))
                self.ds.set_value(f"target{i}Direction", round(t["dir_deg"], 2))
                self.ds.set_value(f"target{i}Warning", t["warning"])
            else:
                self.ds.set_value(f"target{i}PosX", 0.0)
                self.ds.set_value(f"target{i}PosY", 0.0)
                self.ds.set_value(f"target{i}Direction", 0.0)
                self.ds.set_value(f"target{i}Warning", 0)

        # 2. 写入原厂高阶 SR (TargetRenderModel 各 Instancing 子模型)
        buckets = {name: [] for name in SrTargetRenderModel.SUB_MODEL_NAMES}
        type51_to_sr_bucket = {
            1: ("carModel", 1, "LargeCar"),
            5: ("suvModel", 2, "SUV"),
            11: ("suvModel", 2, "SUV"),
            2: ("largeTruckModel", 6, "LargeTruck"),
            10: ("largeBusModel", 21, "LargeBus"),
            6: ("tricyclist_Manned", 35, "Tricyclist_Manned"),
            8: ("tricyclist_Manned", 35, "Tricyclist_Manned"),
            3: ("tricyclist_Manned", 35, "Tricyclist_Manned"),
        }

        for t in self.targets:
            tp = t["type51"]
            if tp == 0 or tp not in type51_to_sr_bucket:
                continue
            b_name, new_type_info, item_name = type51_to_sr_bucket[tp]
            # SR 场景坐标系：X 左负右正（与 pos_x 符号相反），Z 车头前方为负米数
            sr_x = -float(t["pos_x"])
            sr_z = -float(t["pos_y"]) - 3.5
            # BaseInstance.qml: eulerRotation.y = heading_i * 180 / Math.PI - 180 -> 同向时 heading_i = Math.PI
            heading_rad = math.pi + math.radians(t["dir_deg"])
            crash_risk = 4 if t["warning"] == 3 else (2 if t["warning"] == 2 else (1 if t["warning"] == 1 else 0))

            buckets[b_name].append({
                "objectID_i": t["slot"],
                "shape_height_i": 1.6,
                "shape_length_i": 4.8,
                "shape_width_i": 1.9,
                "position_x_i": sr_x,
                "position_y_i": 0.0,
                "position_z_i": sr_z,
                "heading_i": heading_rad,
                "newTypeInfo": new_type_info,
                "crashRisk": crash_risk,
                "newMoveST": 1,
                "newAbsoluteVelocity": 68.0,
                "newTurnSignalLampSt": t["turn_lamp"],
                "newHigh_lowBeamLampsStnalLampSt": 1,
                "newBrakeLightSt": t["brake"],
                "newReversingLightSt": 0,
                "itemTargetName": item_name,
            })

        for b_name, items in buckets.items():
            self.tr_model.get_sub(b_name).sync_items(items)
