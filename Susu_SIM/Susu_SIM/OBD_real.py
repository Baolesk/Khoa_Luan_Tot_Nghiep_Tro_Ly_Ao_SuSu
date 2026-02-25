# ==============================
# OBD.py
# Module đọc dữ liệu OBD-II cho SuSu
# ==============================

import time
import obd

connection = None

# ==============================
# MODE 01 – PID REALTIME
# ==============================
PID_MAP = {
    "Vehicle Speed": obd.commands.SPEED,
    "RPM": obd.commands.RPM,
    "Engine Load": obd.commands.ENGINE_LOAD,
    "Coolant Temp": obd.commands.COOLANT_TEMP,
    "Intake Air Temp": obd.commands.INTAKE_TEMP,
    "Intake Manifold Pressure": obd.commands.INTAKE_PRESSURE,
    "Throttle Position": obd.commands.THROTTLE_POS,
    "Run Time": obd.commands.RUN_TIME,
}

AMBIENT_CMD = getattr(obd.commands, "AMBIENT_AIR_TEMP", None)

# ==============================
# KẾT NỐI
# ==============================
import obd

def connect_obd(port=None):
    global connection
    if connection and connection.is_connected():
        return True

    # ưu tiên ép port nếu bạn biết (ví dụ /dev/ttyUSB0)
    if port is None:
        # tự dò port phổ biến
        candidates = ["/dev/ttyUSB0", "/dev/ttyUSB1"]
    else:
        candidates = [port]

    for p in candidates:
        try:
            print("[OBD] Trying port:", p)
            connection = obd.OBD(
                portstr=p,
                baudrate=None,          # để thư viện tự chọn nếu được
                fast=False,             # clone ELM327 hay lỗi với fast=True
                timeout=2               # tăng timeout
            )
            if connection.is_connected():
                print("[OBD] Connected:", p, "status=", connection.status())
                return True
        except Exception as e:
            print("[OBD] Connect error on", p, ":", e)

    connection = None
    return False


# ==============================
# MODE 01 – ĐỌC DATA
# ==============================
def read_live_data(auto_connect=True):
    global connection
    if auto_connect:
        connect_obd()

    if not connection or not connection.is_connected():
        return {k: "NULL" for k in list(PID_MAP.keys()) + ["Ambient Temp"]}

    data = {}
    for name, cmd in PID_MAP.items():
        try:
            r = connection.query(cmd)
            data[name] = str(r.value) if not r.is_null() else "NULL"
        except:
            data[name] = "NULL"
        time.sleep(0.05)

    if AMBIENT_CMD:
        try:
            r = connection.query(AMBIENT_CMD)
            data["Ambient Temp"] = str(r.value) if not r.is_null() else "NULL"
        except:
            data["Ambient Temp"] = "NULL"
    else:
        data["Ambient Temp"] = "NULL"

    return data

# ==============================
# MODE 03 – DTC HIỆN TẠI
# ==============================
def read_dtc(auto_connect=True):
    global connection
    if auto_connect:
        connect_obd()

    if not connection or not connection.is_connected():
        return []

    try:
        r = connection.query(obd.commands.GET_DTC)
        return [c for c, _ in r.value] if r.value else []
    except:
        return []

# ==============================
# MODE 07 – PENDING DTC
# ==============================
def read_pending_dtc():
    global connection
    if not connection or not connection.is_connected():
        return []
    try:
        r = connection.query(obd.commands.PENDING_DTC)
        return [c for c, _ in r.value] if r.value else []
    except:
        return []

# ==============================
# MODE 02 – FREEZE FRAME
# ==============================
def read_freeze_frame():
    global connection
    if not connection or not connection.is_connected():
        return {}

    freeze = {}
    cmds = {
        "RPM": obd.commands.FREEZE_RPM,
        "Speed": obd.commands.FREEZE_SPEED,
        "Coolant Temp": obd.commands.FREEZE_COOLANT_TEMP,
        "Engine Load": obd.commands.FREEZE_ENGINE_LOAD,
    }

    for k, cmd in cmds.items():
        try:
            r = connection.query(cmd)
            freeze[k] = str(r.value) if not r.is_null() else "NULL"
        except:
            freeze[k] = "NULL"

    return freeze

# ==============================
# MODE 09 – THÔNG TIN XE
# ==============================
def read_vehicle_info():
    global connection
    if not connection or not connection.is_connected():
        return {}

    info = {}
    try:
        info["VIN"] = str(connection.query(obd.commands.VIN).value)
    except:
        info["VIN"] = "NULL"

    try:
        info["ECU"] = str(connection.query(obd.commands.ECU_NAME).value)
    except:
        info["ECU"] = "NULL"

    return info

# ==============================
# GÓI DATA CHO AI
# ==============================
def get_snapshot():
    return {
        "live": read_live_data(),
        "dtc": read_dtc(),
        "pending_dtc": read_pending_dtc(),
        "freeze": read_freeze_frame(),
        "vehicle": read_vehicle_info()
    }

