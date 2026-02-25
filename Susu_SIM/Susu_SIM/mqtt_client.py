import json
import time
import paho.mqtt.client as mqtt

MQTT_BROKER = "127.0.0.1"
MQTT_PORT   = 1883

TOPIC_OBD  = "susu/obd/data"
TOPIC_DTC  = "susu/obd/dtc"
TOPIC_GPS  = "susu/gps/data"
TOPIC_CMD  = "susu/cmd"
client = None
TOPIC_STATUS = "susu/obd/status"


def init_mqtt():
    """Khởi tạo MQTT client, chỉ chạy 1 lần."""
    global client
    if client is not None:
        return client

    client = mqtt.Client(client_id="susu_jetson")
    client.connect(MQTT_BROKER, MQTT_PORT, 60)
    client.loop_start()
    print("[MQTT] Connected to broker", MQTT_BROKER, MQTT_PORT)
    return client


def publish_obd_full(data: dict):
    """
    Gửi FULL OBD lên Node-RED.
    Hỗ trợ cả key tiếng Việt (data_vn) và key tiếng Anh (MOCK/OBD).
    """
    if client is None:
        init_mqtt()

    if not isinstance(data, dict):
        return

    # map: key VN -> key EN
    key_map = {
        "Tải động cơ": "Engine Load",
        "Nhiệt độ nước làm mát": "Coolant Temp",
        "Áp suất ống nạp": "Intake Manifold Pressure",
        "Tốc độ vòng tua": "RPM",
        "Tốc độ xe": "Vehicle Speed",
        "Nhiệt độ khí nạp": "Intake Air Temp",
        "Vị trí bướm ga": "Throttle Position",
        "Thời gian chạy động cơ": "Run Time",
        "Nhiệt độ môi trường": "Ambient Temp",
    }

    def safe_get(vn_key, default="NULL"):
        # ưu tiên VN
        v = data.get(vn_key, None)
        if v is not None:
            return v
        # fallback EN
        en_key = key_map.get(vn_key)
        if en_key:
            v2 = data.get(en_key, None)
            if v2 is not None:
                return v2
        return default

    payload = {
        "engine_load":    safe_get("Tải động cơ"),
        "coolant_temp":   safe_get("Nhiệt độ nước làm mát"),
        "map_pressure":   safe_get("Áp suất ống nạp"),
        "rpm":            safe_get("Tốc độ vòng tua"),
        "speed":          safe_get("Tốc độ xe"),
        "intake_temp":    safe_get("Nhiệt độ khí nạp"),
        "throttle_pos":   safe_get("Vị trí bướm ga"),
        "run_time":       safe_get("Thời gian chạy động cơ"),
        "ambient_temp":   safe_get("Nhiệt độ môi trường"),
        "timestamp":      int(time.time() * 1000),
    }

    client.publish(TOPIC_OBD, json.dumps(payload), qos=1)
    print("[MQTT] OBD:", payload)



def publish_dtc_list(codes):
    """
    Gửi danh sách mã lỗi DTC lên Node-RED.
    Node-RED đang nghe topic susu/obd/dtc
    với dạng:
    { "code": "P0300", "status": "active", "description": "...", "timestamp": ... }
    """
    if client is None:
        init_mqtt()

    # Cố gắng lấy mô tả lỗi nếu có MemoryManager
    try:
        from Trainning_AI.ai_memory_manager import MemoryManager
        mem = MemoryManager()
    except Exception:
        mem = None

    now_ms = int(time.time() * 1000)

    for code in codes or []:
        desc = ""
        if mem is not None:
            try:
                desc = mem.get_dtc_info(code) or ""
            except Exception:
                desc = ""

        payload = {
            "code":        code,
            "status":      "active",
            "description": desc,
            "timestamp":   now_ms,
        }
        client.publish(TOPIC_DTC, json.dumps(payload), qos=1)
        print("[MQTT] DTC:", payload)


def publish_gps(pos: dict):
    """
    Gửi dữ liệu GPS lên Node-RED.
    'pos' là dict trả về từ gps_module.get_current_position()
    """
    if client is None:
        init_mqtt()

    if not isinstance(pos, dict):
        return

    payload = {
        "lat":       pos.get("lat"),
        "lon":       pos.get("lon"),
        "speed":     pos.get("speed_kmh"),
        "timestamp": pos.get("timestamp") or int(time.time() * 1000),
        "address":   pos.get("address", ""),
    }

    client.publish(TOPIC_GPS, json.dumps(payload), qos=1)
    print("[MQTT] GPS:", payload)

_cmd_callback = None
_subscribed_cmd = False
def subscribe_cmd(on_cmd):
    global client, _subscribed_cmd
    if client is None:
        init_mqtt()
        
    if _subscribed_cmd:
        return
    _subscribed_cmd = True

    def _cb(_client, _userdata, msg):
        payload = ""
        try:
            payload = msg.payload.decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
        print("[MQTT] CMD recv:", msg.topic, payload)
        try:
            on_cmd(payload)
        except Exception as e:
            print("[MQTT] CMD handler error:", e)

    client.message_callback_add(TOPIC_CMD, _cb)
    client.subscribe(TOPIC_CMD, qos=0)
    print("[MQTT] Subscribed:", TOPIC_CMD)

def publish_obd_status(connected: bool):
    if client is None:
        init_mqtt()

    payload = {
        "connected": connected,
        "timestamp": int(time.time() * 1000)
    }
    client.publish(TOPIC_STATUS, json.dumps(payload), qos=1)
    print("[MQTT] STATUS:", payload)

def subscribe_topic(topic: str, on_msg):
    """
    Subscribe 1 topic bất kỳ.
    on_msg(topic, payload_str) sẽ được gọi khi có message.
    """
    global client
    if client is None:
        init_mqtt()

    def _cb(_client, _userdata, msg):
        try:
            payload = msg.payload.decode("utf-8", errors="ignore")
        except Exception:
            payload = ""
        try:
            on_msg(msg.topic, payload)
        except Exception as e:
            print("[MQTT] topic handler error:", e)

    client.message_callback_add(topic, _cb)
    client.subscribe(topic, qos=0)
    print("[MQTT] Subscribed:", topic)

