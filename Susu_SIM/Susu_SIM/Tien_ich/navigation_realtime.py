# ============================================ #
#  Tien_ich/navigation_realtime.py
#  Real-time navigation: speak next turn at right time,
#  open Google Maps Directions UI.
#  Python 3.8 compatible
# ============================================ #
import math
import threading
import time
from typing import Optional, Dict, Tuple, List

from voice_SuSu import say_google
from Tien_ich.maps_graphhopper import (
    geocode_place, route_directions, fmt_km, fmt_min,
    open_google_maps_directions
)
from gps_module import get_current_position

# ====== TUNABLES ======
GPS_UPDATE_SEC       = 2      # tần suất đọc GPS
STEP_TRIGGER_DIST_M  = 30     # đọc hướng khi còn < 30 m đến cuối đoạn
ARRIVAL_TRIGGER_M    = 40     # coi như tới nơi khi còn < 40 m
VEHICLE_PROFILE      = "car"  # 'car', 'foot', 'bike', ...

class SuSuNavigator:
    """
    start_navigation("điểm đến ..."):
      - lấy GPS hiện tại
      - geocode điểm đến
      - tính tuyến GraphHopper
      - nói tổng quan
      - mở Google Maps Directions (UI panel trái)
      - theo dõi GPS, nói từng bước khi tới gần điểm rẽ tiếp theo
    """
    def __init__(self):
        self._running = False
        self._lock = threading.Lock()

        self.origin_ll: Optional[Tuple[float, float]] = None
        self.dest_ll:   Optional[Tuple[float, float]] = None
        self.origin_name: str = ""
        self.dest_name:   str = ""

        self.points: List[Tuple[float, float]] = []
        self.instructions: List[Dict] = []
        self.curr_step_idx: int = 0

    # ---------- public API ----------
    def start_navigation(self, dest_text: str):
        gps = get_current_position()
        if not gps:
            say_google("Không lấy được vị trí GPS hiện tại.")
            return
        self.origin_ll = gps
        self.origin_name = "vị trí hiện tại"

        g = geocode_place(dest_text)
        if not g:
            say_google(f"Không tìm thấy địa điểm {dest_text}")
            return
        self.dest_ll = (g[0], g[1])
        self.dest_name = g[2]

        route = route_directions(self.origin_ll, self.dest_ll, vehicle=VEHICLE_PROFILE, locale="vi")
        if not route:
            say_google("Không tính được tuyến đường.")
            return

        self.points = route.get("points") or []
        self.instructions = route.get("instructions") or []
        self.curr_step_idx = 0

        total_km = fmt_km(route.get("distance_m", 0))
        total_min = fmt_min(route.get("time_ms", 0))
        say_google(f"Bắt đầu hành trình đến {self.dest_name}. Quãng đường {total_km}, khoảng {total_min}.")

        # Mở giao diện Google Maps như ảnh bạn muốn
        try:
            open_google_maps_directions(self.origin_ll, self.dest_name, travelmode="driving")
        except Exception:
            pass

        self._running = True
        threading.Thread(target=self._track_loop, daemon=True).start()

    def stop(self):
        with self._lock:
            self._running = False

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    # ---------- internal ----------
    def _track_loop(self):
        announced_first = False

        while True:
            with self._lock:
                if not self._running:
                    break

            pos = get_current_position()
            if not pos:
                time.sleep(GPS_UPDATE_SEC)
                continue

            lat, lon = pos

            # đọc bước đầu tiên một lần khi bắt đầu
            if not announced_first and self.instructions:
                first_text = self.instructions[0].get("text") or "Tiếp tục đi thẳng"
                try:
                    say_google(first_text)
                except Exception:
                    pass
                announced_first = True

            # kiểm tra gần đến đích
            if self.dest_ll:
                if self._distance_m(lat, lon, self.dest_ll[0], self.dest_ll[1]) < ARRIVAL_TRIGGER_M:
                    say_google("Bạn đã đến nơi.")
                    self.stop()
                    break

            # kích hoạt đọc từng bước khi tới gần điểm cuối của bước hiện tại
            if self.curr_step_idx < len(self.instructions):
                step = self.instructions[self.curr_step_idx]
                end_idx = self._safe_end_index(step.get("interval"))
                target = self._point_at(end_idx)
                if target:
                    d2end = self._distance_m(lat, lon, target[0], target[1])
                    if d2end <= STEP_TRIGGER_DIST_M:
                        text = step.get("text") or "Tiếp tục"
                        try:
                            say_google(text)
                        except Exception:
                            pass
                        self.curr_step_idx += 1

            time.sleep(GPS_UPDATE_SEC)

    def _safe_end_index(self, interval):
        # interval = [i0, i1] (chỉ mục trong polyline 'points')
        if not isinstance(interval, list) or len(interval) < 2:
            return max(0, len(self.points) - 1)
        i1 = int(interval[1])
        if i1 < 0:
            i1 = 0
        if i1 >= len(self.points):
            i1 = len(self.points) - 1
        return i1

    def _point_at(self, idx: int) -> Optional[Tuple[float, float]]:
        if not self.points:
            return None
        if idx < 0 or idx >= len(self.points):
            return None
        return self.points[idx]

    @staticmethod
    def _distance_m(lat1, lon1, lat2, lon2) -> float:
        R = 6371000.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

