# ============================================ #
#  gps_module.py
#  Read real GPS position from NMEA over serial
#  Python 3.8 compatible
# ============================================ #
from typing import Optional, Tuple
import serial
import pynmea2

# ====== CONFIGURE YOUR PORT/BAUD HERE ======
GPS_PORT: str = "/dev/ttyACM0"   # theo dmesg: ttyACM0
BAUDRATE: int = 9600             # thử 9600; nếu không có dữ liệu hãy thử 115200
READ_LINES: int = 40             # số dòng NMEA quét mỗi lần gọi

def get_current_position() -> Optional[Tuple[float, float]]:
    """
    Đọc NMEA từ module GPS và trả (lat, lon) dạng thập phân.
    Trả None nếu chưa lấy được fix hợp lệ.
    """
    try:
        with serial.Serial(GPS_PORT, BAUDRATE, timeout=1) as ser:
            for _ in range(READ_LINES):
                line = ser.readline().decode("ascii", errors="ignore").strip()
                if not line or (not line.startswith("$GPRMC") and not line.startswith("$GPGGA")):
                    continue
                try:
                    msg = pynmea2.parse(line)
                    lat = getattr(msg, "latitude", None)
                    lon = getattr(msg, "longitude", None)
                    # có thể kiểm tra thêm status/fix_quality nếu muốn chặt chẽ hơn
                    if lat and lon:
                        return (float(lat), float(lon))
                except Exception:
                    pass  # đọc tiếp các dòng sau
    except Exception as e:
        print("GPS error:", e)
    return None

