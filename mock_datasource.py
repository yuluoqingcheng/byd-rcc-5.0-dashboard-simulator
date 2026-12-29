# -*- coding: utf-8 -*-
"""
雨落倾城 BYD 5.1 仿智驾仪表 - 1:1 实车级全量虚拟数据源 (MockDataSource v3.0)
严格对照 TopBar / BottomBar / Warninglight / VehicleInfo / RightMenu / JourneyInfo / ChargingStatus 源码逐字段对齐。
"""

import os
import re
from PySide6.QtCore import QObject, Signal, Property, Slot


# 真实实车点火就绪默认工况（一打开就能看到完整的：方位、时间、驾驶模式、OK、ACC、限速牌、红绿灯、EV/HEV、温度、
# 近光/示宽/安全带/驻车AVH、左胎压四轮数值、中3D宋L车模、右汽水音乐封面歌名、底栏电油条+分项续航+总续航+功率+挡位+总里程！）
DATA_DEFAULTS = {
    # ================= 1. 系统、语言、昼夜、时间、方位、温度 =================
    "language": 1,                      # 1: 简体中文, 2: English
    "powerGear": 2,                     # 2: POWER_GEAR_ON, 0: OFF
    "POWER_GEAR_ON": 2,
    "POWER_GEAR_OFF": 0,
    "POWER_GEAR_ACC": 1,
    "clusterLcdStatus": 1,
    "dayNightMode": 2,                  # 1: 白天(DAY), 2: 黑夜(NIGHT), 0: 无效
    "DAY_NIGHT_MODE_DAY": 1,
    "DAY_NIGHT_MODE_NIGHT": 2,
    "sunriseTime": 600,
    "sunsetTime": 1830,
    "sceneModeBg": 0,
    "themeRccPath": "/system/lib64/cluster_newui_dynasty.rcc",
    "carNameType": 327,                 # 327: 宋L DM (SA5H)
    "screenSize": 0,
    "CLU_SIZE_8_8": 1,
    "CLU_SIZE_10_25": 2,
    "CLU_SIZE_12_3": 0,

    # 顶栏时间 (TopBar.qml: DataSource.timeDisplay && DataSource.timeFormat !== 0)
    "timeDisplay": 1,
    "timeFormat": 2,                    # 1: 12小时制(含上下午), 2: 24小时制

    # 顶栏指南针方位 (1:北, 2:东北, 3:东, 4:东南, 5:南, 6:西南, 7:西, 8:西北)
    "direction": 4,                     # 默认显示“东南”

    # 顶栏车外温度 (TopBar.qml: outsideTemperatureVal / outsideTemperatureVisible / outsideTemperatureUnit)
    "outsideTemperatureVal": 23,
    "outsideTemperatureUnit": 0,        # 0: °C, 1: °F
    "outsideTemperatureVisible": 1,

    # ================= 2. 车速、挡位、驾驶模式、里程、油电续航 =================
    "gearMode": 4,                      # 1: P, 2: R, 3: N, 4: D
    "gearDisplayState": 1,              # 顶栏5.1挡位灯常亮使能
    "driveMode": 1,                     # 1:标准, 2:经济, 3:运动, 4:雪地, 5:沙地, 6:泥泞, 7:山地, 9:智能, 10:自定义, 13(0xD):极限续航
    "speed": 68,                        # 实时车速
    "speedVisible": 1,
    "speedUnit": 0,                     # 0: km/h, 1: mph
    "engineSpeed": 0,                   # 发动机转速

    # 车型动力类型 (3: DM-i 混动，同时展示电条+油条+EV/HEV；0: EV 纯电)
    "vehicleType": 3,
    "CAR_TYPE_EV": 0,
    "CAR_TYPE_HEV": 1,
    "CAR_TYPE_DM": 2,
    "CAR_TYPE_DMI": 3,
    "CAR_TYPE_DMP": 4,

    # 底栏电池与燃油
    "powerBatterySoc": 86,
    "powerBatterySocVisible": 1,
    "batteryMileMode": 0,
    "evMileStandard": 2,                # 1: NEDC, 2: CLTC
    "socMile": 105,
    "batteryAlarm": 0,
    "lowPowerBatLight": 0,
    "lowPowerBatLightColor": 0,
    "lowPowerBatLightFlashTime": 0,

    "fuelPercent": 78,
    "fuelPercentVisible": 1,
    "fuelMile": 695,
    "fuelMileVisible": 1,
    "fuelMileUnit": 0,
    "lowFuelAlarm": 0,
    "lowFuelLight": 0,
    "lowFuelLightColor": 0,
    "lowFuelLightFlashTime": 0,

    # 底栏功率与总里程 ODO (BottomBar.qml: odoIndex 1=总里程, 2=里程1, 3=里程2, 4=HEV里程, 5=EV里程)
    "power": 21.5,
    "powerPersent": 25,
    "powerVisible": 1,
    "powerUnit": 0,                     # 0: kW, 1: HP
    "odoIndex": 1,                      # 默认显示“总里程”
    "odoValue": 18560,
    "odoUnit": 0,
    "odoEvUnit": 0,
    "totalMile": 800,
    "totalMileVisible": 1,
    "totalMileUnit": 0,
    "pemLight": 0,                      # AI 能耗灯
    "pemLightFlashTime": 0,
    "pemLightEndStatus": 1,

    # ================= 3. 顶栏与二排全部常驻指示灯 (Warninglight.qml) =================
    # LightCell freq 规则: 0或2=熄灭, 1=常亮, 5=1000ms慢闪, 6=500ms标准闪烁, 7=250ms快闪
    "leftTurnLight": 0,
    "leftTurnLightFlashTime": 0,
    "leftTurnLightColor": 4,
    "leftTurnLightEndStatus": 0,
    "rightTurnLight": 0,
    "rightTurnLightFlashTime": 0,
    "rightTurnLightColor": 4,
    "rightTurnLightEndStatus": 0,

    "okLight": 1,                       # OK Ready 绿灯
    "okLightFlashTime": 0,
    "okLightEndStatus": 1,

    "evLight": 1,                       # EV 指示灯
    "evLightColor": 0,                  # 0: 绿EV, 5: 蓝EV
    "evLightFlashTime": 0,
    "evLightEndStatus": 1,

    "hevLight": 0,                      # HEV 指示灯
    "hevLightFlashTime": 0,
    "hevLightEndStatus": 1,

    # 灯光指示灯 (同时关联 Warninglight 图标与 3D 车模灯光状态)
    "smallOrSwitchLight": 1,            # 小灯/示宽位置灯图标 (x:670, y:84)
    "smallOrSwitchLightFlashTime": 0,
    "smallOrSwitchLightEndStatus": 1,
    "lowBeamLight": 1,                  # 近光灯绿图标 (x:580, y:84)
    "lowBeamLightFlashTime": 0,
    "lowBeamLightEndStatus": 1,
    "highBeamLight": 0,                 # 远光灯蓝图标 (x:490, y:84)
    "highBeamLightFlashTime": 0,
    "highBeamLightEndStatus": 1,
    "hmaFarNearIndicatorLight": 0,      # 智能远近光灯图标 (x:400, y:84)
    "hmaFarNearIndicatorLightColor": 5, # 1:白, 2:黄, 5:蓝
    "hmaFarNearIndicatorLightFlashTime": 0,
    "hmaFarNearIndicatorLightEndStatus": 1,
    "rearFogLight": 0,                  # 后雾灯黄图标 (x:1160, y:84)
    "rearFogLightFlashTime": 0,
    "rearFogLightEndStatus": 1,
    "frontFogLight": 0,                 # 前雾灯绿图标 (轮巡灯 schedId=40)
    "frontFogLightFlashTime": 0,
    "frontFogLightEndStatus": 1,

    # 安全带、电子驻车 EPB、自动驻车 AVH、驻车制动故障、充电连接灯
    "seatBeltLight": 0,                 # 安全带未系红灯 (x:272, y:84)
    "seatBeltLightFlashTime": 0,
    "seatBeltLightEndStatus": 1,
    "epbStatusLight": 0,                # 电子驻车 EPB 红色(P)灯 (x:1760, y:13)
    "epbStatusLightFlashTime": 0,
    "epbStatusLightEndStatus": 1,
    "avhLight": 1,                      # 自动驻车 AVH 指示灯 (x:1430, y:13)
    "avhLightColor": 4,                 # 1: 白色待命, 4: 绿色激活工作
    "avhLightFlashTime": 0,
    "avhLightEndStatus": 1,
    "brakeFaultLight": 0,               # 驻车/制动系统故障红(!)灯 (x:1520, y:13)
    "brakeFaultLightFlashTime": 0,
    "brakeFaultLightEndStatus": 1,
    "chargeConnectLight": 0,            # 充电枪连接指示灯 (x:50, y:13)
    "chargeConnectLightFlashTime": 0,
    "chargeConnectLightEndStatus": 1,
    "superChargeType": 0,

    # 限速标志 TSR 与交通标志
    "limitTrafficSignRecognitionLight": 1,
    "limitTrafficSignRecognitionLightFlashTime": 0,
    "limitTrafficSignRecognitionLightEndStatus": 1,
    "limitTrafficSymbolType": 0,        # 0: 标准限速圆牌, 1: 电子眼限速牌
    "limitTrafficSymbolValue": 80,      # 限速 80
    "tsrBreathingPattern": 0,
    "camerasOverspeedWarning": 0,
    "trafficSymbolLight": 0,
    "traficSymbolDisplay": 0,

    # 悬架高度指示灯
    "suspensionHeightLight": 0,         # 0:灭, 1:LO, 2:N, 3:HI

    # ================= 4. ACC / ICC / NOA 智驾与高阶红绿灯 =================
    "cruiseMainLight": 0,
    "cruiseMainLightFlashTime": 0,
    "cruiseMainLightEndStatus": 1,
    "cruiseSetLight": 0,
    "cruiseSetLightFlashTime": 0,
    "cruiseSetLightEndStatus": 1,

    "accIndicatorLight": 1,
    "accIndicatorLightColor": 5,        # 0:灭, 1:待命(白), 2:故障(橙), 5:激活(绿/蓝)
    "accLightStatus": 1,                # 0:小图标, 1:大图标
    "accIndicatorLightFlashTime": 0,
    "accIndicatorLightEndStatus": 1,
    "accSuspendStatus": 0,
    "accSpeedLight": 1,                 # 显示巡航目标时速数字
    "accSpeedLightColor": 5,            # 1:白, 2:橙, 5:蓝
    "accSpeedValue": 80,
    "accTargetSpeed": 80,
    "carTimeDisLevel": 0,               # >0 时弹出跟车时距卡片 (1~4格)
    "lowBatteryWarningColor": 2,        # 261 低电量(0x238)颜色: 2=黄, 3=红
    "communicationAbnormality": 0,      # 1 时弹出右侧通讯异常弹窗
    "not261WarningInfoSolutiion": 0,    # 0=旧版非261(centerWarningInfo), 1=新版非261(not261WarningInfoFunctionId)
    "not261WarningInfoFunctionId": 0,   # 新版非261弹窗ID (如 320 请制动, 1001 低速紧急制动, 1601 模式切换)
    "centerWarningInfo": 0,             # 旧版非261中央弹窗ID (如 0x1/0x2/0x3/0x2B/0xF6)
    "modeSwitchType": 2,                # 驾驶模式切换弹窗列表数量: 0=3项, 1=4项, 2=6项
    "terrainModePreviewIndex": 1,       # 驾驶模式切换弹窗当前高亮索引 (0~5)
    "phonePromptNeedDisplay": 0,        # 1 时显示蓝牙电话弹窗
    "phonePromptType": 0,               # 1=呼叫中, 2=来电响铃, 3=通话中, 5=通话结束
    "callType": 2,                      # 2 时在蓝牙大卡底部显示“接听/挂断”操作键提示
    "phoneInfoString": "张经理 138****8888",
    "phoneDomain": "广东 深圳",
    "callTime": "01:28",
    "callTimeInvalid": True,

    "noaIccLkcLight": 3,                # 1:ICC待命, 2:LKC激活, 3:ICC激活, 7:NOA待命, 8:NOA激活
    "noaIccLkcLightPlan": 0,

    # 高阶红绿灯原生 SO 数据源 (注意 BYD 原生颜色定义: 0=灭, 2=黄灯, 3=红灯, 4=绿灯!)
    "leftSignalLight": 1,
    "leftSignalLightColor": 3,          # 左转红灯
    "leftSignalLightType": 1,           # 1:左转箭头, 2:掉头
    "leftLightFlashState": 0,
    "leftLightCountDown": 18,
    "straightSignalLight": 1,
    "straightSignalLightColor": 4,      # 直行绿灯
    "straightSignalLightType": 1,
    "straightLightFlashState": 0,
    "straightLightCountDown": 26,
    "rightSignalLight": 0,
    "rightSignalLightColor": 0,
    "rightSignalLightType": 1,
    "rightLightFlashState": 0,
    "rightLightCountDown": 0,

    # 3D 场景与车道线、车门、3D车灯 (宋Pro 5.1 仿智驾版实车使用 adasScene=0 即 MainADAS 管线!)
    "adasSystem": 1,
    "adasScene": 0,                     # 0: 宋Pro 5.1 仿智驾 3D 管线(支持壁纸/运镜/小蓝灯/雷达/变道框!), 1: 原厂SR管线
    "leftLine1Color": 4,
    "rightLine1Color": 4,
    "leftLine1Type": 2,                 # 内侧虚线（搭配外侧实线自动展开完整三车道！）
    "rightLine1Type": 2,
    "leftLine2Type": 1,
    "rightLine2Type": 1,
    "leftLine1Distance": 1.8,           # 左内车道线 (+1.8m -> x=-18)
    "rightLine1Distance": -1.8,         # 右内车道线 (-1.8m -> x=+18)
    "leftLine2Distance": 5.4,           # 左外车道线 (+5.4m -> x=-54)
    "rightLine2Distance": -5.4,         # 右外车道线 (-5.4m -> x=+54)
    "laneRadius": 0.0,
    "laneChangeAnimationDirection": 0,
    "leftFrontDoor": 0,
    "rightFrontDoor": 0,
    "leftBackDoor": 0,
    "rightBackDoor": 0,
    "frontHatchDoor": 0,
    "luggageDoor": 0,
    "dippedBeamState": 1,
    "highBeamState": 0,
    "posBeamState": 1,
    "brakeBeamState": 0,
    "backCarBeamState": 0,
    "rearFogBeamState": 0,
    "target_opt_count": 21,
    "target1Distance": 28.0,
    "target1Speed": 68.0,

    # ================= 5. 左侧行车卡片全套真实数据 (0~8 共9张卡片) =================
    "menuType": 0,                      # 0: 5.0左右双菜单常驻显示, 1: 4.5单菜单
    "tireInterface": 1,
    "recent50PowerInterface": 1,
    "recent50EnergyInterface": 1,
    "accAvgPowerInterface": 1,
    "accAvgEnergyInterface": 1,
    "instantFuelConsumeInterface": 1,
    "externalChargeInterface": 1,
    "fuelConsumeInterface": 1,

    # 左卡0: 胎压监测 (TirePressure.qml: FlatTire=1表示未爆胎正常, Color=1为正常白/黑字!)
    "tireInfoDisplay": 1,
    "tirePressureUnit": 1,              # 1: bar, 2: psi, 3: kPa
    "tireTempUnit": 0,                  # 0: °C, 1: °F
    "lfTireNormal": 1, "rfTireNormal": 1, "lrTireNormal": 1, "rrTireNormal": 1,
    "lfFlatTire": 1,   "rfFlatTire": 1,   "lrFlatTire": 1,   "rrFlatTire": 1,
    "lfWheelColor": 1, "rfWheelColor": 1, "lrWheelColor": 1, "rrWheelColor": 1,
    "lfTirePressureColor": 1, "rfTirePressureColor": 1, "lrTirePressureColor": 1, "rrTirePressureColor": 1,
    "lfTireTempColor": 1,     "rfTireTempColor": 1,     "lrTireTempColor": 1,     "rrTireTempColor": 1,
    "lfTirePressureValue": "2.5",
    "rfTirePressureValue": "2.5",
    "lrTirePressureValue": "2.5",
    "rrTirePressureValue": "2.5",
    "lfTireTempValue": "32",
    "rfTireTempValue": "33",
    "lrTireTempValue": "31",
    "rrTireTempValue": "31",

    # 左卡1: 近50km平均能耗 (EnergyConsumption50km.qml)
    "recent50EnergyConsumeDisplay": 1,
    "recent50PowerValueVisible": 1,
    "recent50PowerValue": "13.6",
    "recent50PowerUnit": 1,
    "recent50FuelValue": "1.2",
    "recent50EqualFuelValue": "4.3",
    "avgFuelUnit": 1,

    # 左卡2: 累计平均能耗 (CumulativeEnergyConsumption.qml)
    "accAvgPowerValueUnitVisible": 1,
    "accAvgFuelValueUnitVisible": 1,
    "accAvgPowerValue": "14.1",
    "accAvgPowerUnit": 1,
    "accAvgFuelValue": "3.8",

    # 左卡3: 瞬时油耗 (InstantFuelConsumption.qml)
    "instantFuelConsumeDisplay": 1,
    "instantFuelConsumeValue": 4.2,
    "instantFuelConsumeUnit": 1,

    # 左卡4: 累计燃油消耗与外接充电量 (ChargePower.qml)
    "fuelConsumeDisplay": 1,
    "fuelConsumeValue": "126.4",
    "fuelConsumeUnit": 1,
    "externalChargeDisplay": 1,
    "externalCharge": "385.2",
    "externalChargeUnit": 1,

    # 左卡7: 能量流 (EnergyFlow.qml)
    "energyFlowDisplay": 1,
    "energyFlowInterface": 1,
    "energyFlowWheelStatus": 1,
    "energyFlowBattery": 86,
    "engineEnergyFlowDirection": 0,
    "energyFlowDirection": 1,
    "engineEquip": 0,
    "motorConfig": 1,
    "engineColor": 0,
    "frontMotorColor": 1,
    "rearMotorColor": 0,
    "energyFeedBackLight": 1,
    "carBodyType": 1,
    "energyFlowWheelAnimDisplay": True,

    # ================= 6. 右侧菜单卡片: 多媒体、导航、限速、加速计时器 =================
    # 多媒体 (MediaInfo.qml: mediaType=0显示音乐默认封面, multimediaPlayStatus=1播放中, 2暂停)
    "mediaSourceType": 0x21,            # 0x21(33): 汽水音乐, 0x22: Apple Music, 0x23: B站, 0x15: QQ音乐, 0x14: 网易云, 0x6: 蓝牙, 0x7: FM
    "mediaType": 0,
    "mediaTitle": "晚风心里吹",
    "mediaMusicSigner": "阿细",
    "multimediaPlayStatus": 1,          # 1: 播放, 2: 暂停, 0/3: 无音乐
    "mediaPlayProgress": 45,
    "mediaImageCover": "",
    "mediaImageCoverType": 0,
    "mediaTotalTime": "03:45",
    "mediaCurTime": "01:42",

    # 导航 (NaviSimple.qml / RightMenu.qml)
    "naviType": 2,                      # 1:关闭, 2:简易导航卡片, 3:小屏地图, 4:全屏地图
    "NAVI_TYPE_CLOSE": 1,
    "NAVI_TYPE_EASY": 2,
    "NAVI_TYPE_SMALL_SCREEN": 3,
    "NAVI_TYPE_FULL_SCREEN": 4,
    "NAVI_TYPE_TIPS": 5,
    "NAVI_TYPE_TIPS_2": 6,
    "naviState": 1,
    "turnIconId": 2,                    # 1:左转, 2:右转, 0xB:直行
    "roungAboutNum": 0,
    "nextRoadDisAuto": 360,             # 下个路口距离 360 米
    "nextRoadName": "深南大道",
    "remainDis": 12600,
    "remainTimeHour": 0,
    "remainTimeMin": 18,

    # 限速提醒设置 (SpeedLimitChoose / SpeedLimitEdit)
    "speedReminder": 120,
    "speedReminderUnit": 0,
    "speedReminderSwitch": 1,

    # ================= 7. 弹窗、充电、放电、熄火本次行程总结 =================
    "commonWarningInfoId": 0,
    "centerWarningInfo": 0,
    "not261WarningInfoSolutiion": 0,
    "not261WarningInfoFunctionId": 0,
    "communicationAbnormality": 0,
    "phonePromptNeedDisplay": 0,
    "maintainDay": 7,                   # 261 保养弹窗剩余天数
    "maintainDistanceValue": 500,       # 261 保养弹窗剩余里程 (km)
    "speedWarningValue": 120,
    "powerGeneratorValue": 3.5,
    "vehicleSpeedThreshold": 120,
    "noaOddDist": 200,
    "mainBelt": 0,
    "subBelt": 0,
    "secondRowLeftBelt": 0,
    "secondRowMidBelt": 0,
    "secondRowRightBelt": 0,

    # 充电与放电
    "chargeNeedDisplay": 0,
    "chargeInterfaceIndex": 2,
    "chargeBatSoc": 68,
    "chargeBatSocDisplay": 1,
    "chargePowerDisplay": 1,
    "chargePower": 64.5,
    "chargeFullTime": 2,
    "chargeFullTimeValid": 1,
    "chargeTimeHour": 0,
    "chargeTimeMin": 26,
    "chargeRemainTimeHour": 0,
    "chargeRemainTimeMin": 26,
    "chargingTitleName": 0,
    "superChargeType": 0,               # 0:普通, 1:极速充电(绿), 2:超级闪充(双枪)
    "chargingPortLightADisplay": 2,     # 0:隐藏, 1:白枪, 2:绿枪
    "chargingPortLightBDisplay": 0,
    "superChargePower": 185.0,
    "superChargePowerDisplay": 1,
    "superChargeRemainBatSoc": 68.5,
    "superChargeRemainBatSocDisplay": 1,
    "chargeTip": 0,
    "chargePauseTip": 1,
    "reserveCountDownFlag": 2,          # 1:计划更新中, 2:显示预约开始时间
    "reserveStartDateType": 1,          # 0:月日, 1:今日, 2:明日
    "reserveStartMonth": 12,
    "reserveStartDay": 29,
    "reserveStartMouthDayDisplay": 1,
    "reserveStartHour": 23,
    "reserveStartMin": 0,
    "reserveStartHourMinDisplay": 1,
    "safetyBatterySoc": 20,
    "dischargeNeedDisplay": 0,
    "dischargeInterfaceIndex": 1,
    "dischargePower": 3.2,
    "dischargePowerDisplay": 1,
    "exterEnergyDisplay": 0,
    "externalDischargeEnergy": 1.8,
    "dischargeEnergyUnit": 0,
    "dischargeRemainTime": 1,
    "dischargeTips": 0,

    # 熄火本次行程总结 (JourneyInfo / Without_Smart_Travel_Left & Right)
    "journeyInterfaceDisplay": 0,
    "journeyMileDisplay": 1,
    "journeyMileText": 36.8,
    "journeyMileUnit": 0,
    "journeyTimeDisplay": 1,
    "journeyTimeDisplayMode": 0,        # 0: X小时Y分钟, 1: X.X小时
    "journeyTimeHourText": 0.0,
    "journeyTimeMinText": 42.0,
    "journeyTimeText": 0.7,
    "journeyPowerConsumeDisplay": 1,
    "journeyPowerConsume": 13.5,
    "journeyFuelConsumeDisplay": 1,
    "journeyFuelConsume": 1.2,
    "safetyBateryDisplay": 0,
    "usingPlanDisplay": 0,

    # 赛道模式 (ITAC) 与全屏加速计时器
    "speedUpTimerInterfaceDisplay": 0,
    "speedUpChronoDisplay": 1,
    "speedUpChronoSeconds": 0.0,
    "speedUpLoggerDisplay": 1,
    "speedUpTipDisplay": 0,
    "speedUpTipText": 1,
    "speedUpSpeedUnit": 0,
    "speedUpAnimStatus": 0,
    "speedUp50kmBestTimeSecDisplay": 1,
    "speedUp50kmBestTimeSec": 23,       # 2.3s
    "speedUp50kmLastTimeSecDisplay": 1,
    "speedUp50kmLastTimeSec": 26,       # 2.6s
    "speedUp50kmThisTimeSecDisplay": 1,
    "speedUp50kmThisTimeSec": 25,       # 2.5s
    "speedUp100kmBestTimeSecDisplay": 1,
    "speedUp100kmBestTimeSec": 65,      # 6.5s
    "speedUp100kmLastTimeSecDisplay": 1,
    "speedUp100kmLastTimeSec": 71,      # 7.1s
    "speedUp100kmThisTimeSecDisplay": 1,
    "speedUp100kmThisTimeSec": 68,      # 6.8s
    "trackModeNeedDisplay": 0,
    "itacMode": 0,                      # 0:动态速度线+G值+四轮, 1/2:四轮+功率, 3:静态G值+四轮
    "trackTireDisplay": 1,
    "trackBatTempColor": 1,             # 1:绿, 2:橙, 3:红
    "trackFMotorTempColor": 1,
    "trackRMotorTempColor": 1,
    "trackLfWheelColor": 1,             # 1:绿, 2:黄, 3:红
    "trackRfWheelColor": 1,
    "trackLrWheelColor": 1,
    "trackRrWheelColor": 1,
    "accelerateAX": 0.0,
    "accelerateAY": 0.0,
    "driftModeDisplay": 0,

    # APA 2D 泊车雷达波 (apdPopDisplayStatus: 0=关, 3=车尾后视, 4=车头前视)
    "apdPopDisplayStatus": 0,
    "apaFrontAlertDis": 65,
    "apaFrontAlertDisDisplay": 1,
    "apaRearAlertDis": 55,
    "apaRearAlertDisDisplay": 1,
    "apaLeftFrontRadar": 0,
    "apaLeftMidFrontRadar": 0,
    "apaRightMidRadar": 0,
    "apaRightFrontRadar": 0,
    "apaRangeFsl": 0,
    "apaRangeFslm": 0,
    "apaRangeFsr": 0,
    "apaRangeFsrm": 0,
    "apaLeftRearRadar": 0,
    "apaLeftMidRearRadar": 0,
    "apaRightMidRearRadar": 0,
    "apaRightRearRadar": 0,
    "apaRangeRsl": 0,
    "apaRangeRslm": 0,
    "apaRangeRsr": 0,
    "apaRangeRsrm": 0,

    # ================= 8. 方向盘按键消息枚举常量 =================
    "SEND_MSG_ID_LEFT_KEY_MENU_LONG_PRESS": 1,
    "SEND_MSG_ID_POWER_ON_ANIM": 1,
    "SEND_MSG_ID_LEFT_KEY_MENU_PRESS": 2,
    "SEND_MSG_ID_RIGHT_KEY_UP_PRESS": 3,
    "SEND_MSG_ID_RIGHT_KEY_DOWN_PRESS": 4,
    "SEND_MSG_ID_RIGHT_KEY_ENTER_PRESS": 5,
    "SEND_MSG_ID_RIGHT_KEY_ENTER_LONG_PRESS": 6,
    "SEND_MSG_ID_MEDIA_INFO_REQUEST_UPDATE": 7,
    "SEND_MSG_ID_RIGHT_KEY_MENU_PRESS": 8,
    "RECV_MSG_ID_POWER_ON_ANIM_COMPLETE": 100,
    "RECV_MSG_ID_MENU_DISPLAY_STATE": 101,
    "RECV_MSG_ID_DRIVE_INFO_RECENT_50KM_ENERGY_CONSUMP": 102,
    "RECV_MSG_ID_DRIVE_INFO_CHARGE": 103,
    "RECV_MSG_ID_MEDIA_COVER_REQUEST_UPDATE": 104,
    "RECV_MSG_ID_UI_INIT_COMPLETE": 105,
    "RECV_MSG_ID_RIGHT_MENU_INDEX": 106,
    "RECV_MSG_ID_MAP_CONTROL_STATUS": 107,

    # 轮巡灯带颜色参数的默认颜色索引 (确保点亮时立刻有有效图标)
    "aebIndicatorLightColor": 2,        # 2:黄, 3:红, 5:蓝
    "lkaIndicatorLightColor": 5,        # 2:黄, 5:绿/蓝
    "bsdIndicatorLightColor": 2,        # 1:白, 2:黄, 5:蓝
    "headLampLightColor": 2,            # 2:黄, 3:红
    "mebLightColor": 2,
    "dragLightColor": 3,
    "gpfLightColor": 2,
    "adsAmapWarnLightColor": 2,
    "asaLightColor": 4,
}

for _i in range(1, 22):
    DATA_DEFAULTS.setdefault(f"target{_i}State", 0)
    DATA_DEFAULTS.setdefault(f"target{_i}PosX", 0.0)
    DATA_DEFAULTS.setdefault(f"target{_i}PosY", 0.0)
    DATA_DEFAULTS.setdefault(f"target{_i}Warning", 0)
    DATA_DEFAULTS.setdefault(f"target{_i}Direction", 0.0)


from builtin_byd_schema import BUILTIN_DATASOURCE_PROPS


def scan_qml_datasource_props(rcc_root: str):
    found = set()
    if not rcc_root or not os.path.isdir(rcc_root):
        return found
    prop_re = re.compile(r"DataSource\.([A-Za-z_][A-Za-z0-9_]*)")
    conn_re = re.compile(r"Connections\s*\{[^}]*target\s*:\s*DataSource[^}]*\}", re.S)
    sig_re = re.compile(r"on([A-Z][A-Za-z0-9_]*)Changed")
    for root, _, files in os.walk(rcc_root):
        for fn in files:
            if not fn.endswith((".qml", ".js")):
                continue
            try:
                with open(os.path.join(root, fn), "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
            except OSError:
                continue
            found.update(prop_re.findall(txt))
            for block in conn_re.findall(txt):
                for s in sig_re.findall(block):
                    found.add(s[0].lower() + s[1:])
    return found


def _infer_default(name: str):
    if name in DATA_DEFAULTS:
        return DATA_DEFAULTS[name]
    m_hex = re.search(r"_0x([0-9A-Fa-f]+)$", name)
    if m_hex:
        return int(m_hex.group(1), 16)
    if name.isupper():
        return 0
    low = name.lower()
    if low.endswith("endstatus"):
        return 1
    if any(k in low for k in ("miletext", "hourtext", "mintext", "timetext")):
        return 0.0
    if any(k in low for k in ("str", "title", "name", "signer", "cover", "path", "url")) and not any(
        k in low for k in ("type", "state", "status", "mode", "count", "index", "id", "flag")
    ):
        return ""
    if any(k in low for k in ("distance", "radius", "consume", "pressure", "voltage", "current")):
        return 0.0
    return 0


_RESERVED_NAMES = {
    "sendPluginMsg", "sendPluginMsgInt", "sendPluginMsgId", "sendPluginMsgBool",
    "sendPluginMsgReal", "sendPluginMsgString",
    "pluginMsgReceived", "setValue", "getValue", "set_value", "get_value",
    "emit_plugin_msg", "dataChanged", "objectName", "destroyed", "objectNameChanged",
}


def build_mock_datasource_class(extra_rcc_root: str = ""):
    all_props = dict(DATA_DEFAULTS)
    candidate_names = set(BUILTIN_DATASOURCE_PROPS)
    default_sibling = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "4.雨落倾城RCC代码（编辑文件夹）")
    )
    if os.path.isdir(default_sibling):
        candidate_names.update(scan_qml_datasource_props(default_sibling))
    if extra_rcc_root and os.path.isdir(extra_rcc_root):
        candidate_names.update(scan_qml_datasource_props(extra_rcc_root))

    for _prop in sorted(candidate_names):
        if _prop in _RESERVED_NAMES or _prop.startswith("on") or _prop.endswith("Changed"):
            continue
        if _prop not in all_props:
            all_props[_prop] = _infer_default(_prop)

    attrs = {
        "dataChanged": Signal(str, object),
        "pluginMsgReceived": Signal(int, "QVariant"),
        "pluginMsgSent": Signal(int, "QVariant"),
    }

    for key in all_props:
        sig_name = f"{key}Changed"
        if sig_name not in attrs:
            attrs[sig_name] = Signal()

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        self._data = dict(all_props)

    @Slot(int, "QVariant")
    @Slot(int)
    def sendPluginMsg(self, msg_id, param=0):
        self.pluginMsgSent.emit(int(msg_id), param)

    @Slot(int, int)
    @Slot(int)
    def sendPluginMsgInt(self, msg_id, param=0):
        self.pluginMsgSent.emit(int(msg_id), int(param))

    @Slot(int)
    @Slot(int, "QVariant")
    def sendPluginMsgId(self, msg_id, param=0):
        self.pluginMsgSent.emit(int(msg_id), param)

    @Slot(int, bool)
    def sendPluginMsgBool(self, msg_id, param=False):
        self.pluginMsgSent.emit(int(msg_id), bool(param))

    @Slot(int, float)
    def sendPluginMsgReal(self, msg_id, param=0.0):
        self.pluginMsgSent.emit(int(msg_id), float(param))

    @Slot(int, str)
    def sendPluginMsgString(self, msg_id, param=""):
        self.pluginMsgSent.emit(int(msg_id), str(param))

    @Slot(str, "QVariant")
    def setValue(self, key, val):
        self.set_value(key, val)

    @Slot(str, result="QVariant")
    def getValue(self, key):
        return self._data.get(key, 0)

    def set_value(self, key, value):
        old_val = self._data.get(key, None)
        if old_val == value and type(old_val) is type(value):
            return
        self._data[key] = value
        sig = getattr(self, f"{key}Changed", None)
        if sig is not None:
            try:
                sig.emit()
            except Exception:
                pass
        self.dataChanged.emit(key, value)

    def get_value(self, key, default=0):
        return self._data.get(key, default)

    def force_emit(self, key):
        """即使数值未变化也强制发射属性变更信号（用于重触发 5 秒自动隐藏的左侧车距等瞬态弹窗）"""
        sig = getattr(self, f"{key}Changed", None)
        if sig is not None:
            try:
                sig.emit()
            except Exception:
                pass
        self.dataChanged.emit(key, self._data.get(key, 0))

    def emit_plugin_msg(self, msg_id, param=0):
        self.pluginMsgReceived.emit(int(msg_id), param)

    attrs["__init__"] = __init__
    attrs["sendPluginMsg"] = sendPluginMsg
    attrs["sendPluginMsgInt"] = sendPluginMsgInt
    attrs["sendPluginMsgId"] = sendPluginMsgId
    attrs["sendPluginMsgBool"] = sendPluginMsgBool
    attrs["sendPluginMsgReal"] = sendPluginMsgReal
    attrs["sendPluginMsgString"] = sendPluginMsgString
    attrs["setValue"] = setValue
    attrs["getValue"] = getValue
    attrs["set_value"] = set_value
    attrs["get_value"] = get_value
    attrs["force_emit"] = force_emit
    attrs["emit_plugin_msg"] = emit_plugin_msg

    # 允许同时接收整数与实车字符串（例如低油量/低电量时实车 SO 下发 "---"）
    _variant_props = {"fuelMile", "socMile", "totalMile"}

    for key, def_val in all_props.items():
        if key in _variant_props:
            p_type = "QVariant"
        elif isinstance(def_val, bool):
            p_type = bool
        elif isinstance(def_val, int):
            p_type = int
        elif isinstance(def_val, float):
            p_type = float
        elif isinstance(def_val, str):
            p_type = str
        else:
            p_type = "QVariant"

        def _make_getter(k):
            return lambda self: self._data.get(k)

        def _make_setter(k):
            return lambda self, v: self.set_value(k, v)

        attrs[key] = Property(
            p_type,
            _make_getter(key),
            _make_setter(key),
            notify=attrs[f"{key}Changed"],
        )

    return type("MockDataSource", (QObject,), attrs)


MockDataSource = build_mock_datasource_class()
