# sim/OBD_mock.py
import time
import random

_connection = {"connected": False}
_state = {"t": 0, "start_ts": None}

# Kịch bản 5 phút: lỗi xuất hiện theo mốc thời gian (giây)
# - pending: Mode 07
# - active : Mode 03
_FAULT_SCHEDULE = [
    {"at": 30,  "mode": 7, "code": "P0300"},  # pending misfire
    {"at": 60,  "mode": 7, "code": "P0105"},  # pending MAP
    {"at": 120, "mode": 3, "code": "P0171"},  # active lean
    {"at": 180, "mode": 3, "code": "P0115"},  # active coolant temp sensor
    {"at": 240, "mode": 7, "code": "P0420"},  # pending catalyst
]

def connect_obd(port=None):
    _connection["connected"] = True
    if _state["start_ts"] is None:
        _state["start_ts"] = time.time()
    return True

def _elapsed():
    if _state["start_ts"] is None:
        return 0
    return int(time.time() - _state["start_ts"])

def read_live_data(auto_connect=True):
    if auto_connect and not _connection["connected"]:
        connect_obd()

    if not _connection["connected"]:
        return {
            "Vehicle Speed": "NULL",
            "RPM": "NULL",
            "Engine Load": "NULL",
            "Coolant Temp": "NULL",
            "Intake Air Temp": "NULL",
            "Intake Manifold Pressure": "NULL",
            "Throttle Position": "NULL",
            "Run Time": "NULL",
            "Ambient Temp": "NULL",
        }

    _state["t"] += 1
    t = _state["t"]
    sec = _elapsed()

    # mô phỏng: 0-10s idle, sau đó chạy
    if sec < 10:
        rpm = 780 + random.randint(-30, 30)
        speed = 0
        load = 18 + random.random() * 5
    else:
        rpm = 1200 + (t % 20) * 80 + random.randint(-50, 50)
        speed = min(90, (sec - 10) * 1.2)
        load = 30 + random.random() * 25

    # nóng dần (để kích logic quá nhiệt nếu bạn muốn)
    coolant = 60 + min(55, sec * 0.35)
    throttle = 12 + random.random() * 10
    map_kpa = 95 + random.random() * 8
    intake = 35 + random.random() * 5
    runtime = sec

    return {
        "Vehicle Speed": f"{speed:.1f} km/h",
        "RPM": f"{rpm:.0f} v/ph",
        "Engine Load": f"{load:.1f} %",
        "Coolant Temp": f"{coolant:.1f} °C",
        "Intake Air Temp": f"{intake:.1f} °C",
        "Intake Manifold Pressure": f"{map_kpa:.1f} kPa",
        "Throttle Position": f"{throttle:.1f} %",
        "Run Time": f"{runtime} s",
        "Ambient Temp": "30 °C",
    }

def read_dtc(auto_connect=True):
    """Mode 03 - ACTIVE"""
    if auto_connect and not _connection["connected"]:
        connect_obd()
    sec = _elapsed()

    active = []
    for f in _FAULT_SCHEDULE:
        if f["mode"] == 3 and sec >= f["at"]:
            active.append(f["code"])
    return active

def read_pending_dtc():
    """Mode 07 - PENDING"""
    if not _connection["connected"]:
        return []
    sec = _elapsed()

    pending = []
    for f in _FAULT_SCHEDULE:
        if f["mode"] == 7 and sec >= f["at"]:
            pending.append(f["code"])
    return pending

def read_freeze_frame():
    return {
        "RPM": "2200 v/ph",
        "Speed": "45 km/h",
        "Coolant Temp": "92 °C",
        "Engine Load": "75 %",
    }

def read_vehicle_info():
    return {"VIN": "SIMULATEDVIN1234567", "ECU": "SIM_ECU"}

def get_snapshot():
    return {
        "live": read_live_data(),
        "dtc": read_dtc(),
        "pending_dtc": read_pending_dtc(),
        "freeze": read_freeze_frame(),
        "vehicle": read_vehicle_info(),
    }

