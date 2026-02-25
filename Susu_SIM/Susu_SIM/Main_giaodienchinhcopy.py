import tkinter as tk
from PIL import Image, ImageTk
import threading
import webbrowser
from urllib.parse import quote_plus
import re
import pygame  # dùng để stop TTS khi bấm TTS Off
import time
import subprocess
# ====== GPIO cho Jetson Nano ======
try:
    import Jetson.GPIO as GPIO
    HAS_GPIO = True
except ImportError:
    GPIO = None
    HAS_GPIO = False
    print("[GPIO] Không tìm thấy Jetson.GPIO, bỏ qua nút cứng.")

from Tien_ich.media_dialogs import extract_after_keyword, play_youtube
from Tien_ich.weather import *
from OBD import *
from diagnostic_engine import analyze_obd
from voice import record_voice
from OBD import get_snapshot
from voice_SuSu import say_google
from Main_giaodienxecopy import open_car_window
from Trainning_AI.ai_brain import SuSuAI
from Trainning_AI.ai_memory_manager import *
from Tien_ich.navigation_realtime import SuSuNavigator
from mqtt_client import init_mqtt, publish_obd_full, publish_dtc_list, publish_gps, subscribe_cmd, publish_obd_status

# Định nghĩa chân & tham số debounce
GPIO_MIC  = 37   # bật mic
GPIO_STOP = 35   # ngắt AI đang nói
GPIO_CAR  = 33   # chuyển giao diện xe / chính
GPIO_EXIT = 31   # thoát chương trình

DEBOUNCE_MS   = 30   # thời gian chống dội (ms)
PRESSED_LEVEL = 1    # mức logic khi NHẤN nút (vì bạn đang dùng điện trở kéo xuống → nhấn = 3.3V = 1)


class ChatApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Chat SuSu")
        self.geometry("900x500")
        self.configure(bg="white")

        # Navigator dẫn đường (dùng cho chức năng 5)
        self.navigator = SuSuNavigator()
        self.memory = MemoryManager()
        # thử kết nối OBD sớm (không bắt buộc, nếu lỗi thì chỉ log)
        try:
            self.obd_connected = connect_obd()
        except Exception as e:
            print("[OBD] Không thể kết nối khi khởi động:", e)
            self.obd_connected = False

        try:
            self.state("zoomed")
        except Exception:
            pass

        # === Não AI ===
        self.ai = SuSuAI()
        # MQTT: setup sau khi UI đã dựng xong (không block giao diện)
        self.after(300, self._setup_mqtt_cmd)
        self.browser_proc= None
        # === Trạng thái hội thoại ===
        self.pending_action = None          # "youtube", "weather_city", "nav_dest_realtime"
        self.tts_enabled = True
        self._tts_lock = threading.Lock()
        self._is_speaking = False           # True khi SuSu đang nói (TTS)
        self.mic_busy = False               # tránh bấm mic liên tục
        self.car_window_ref = None          # tham chiếu cửa sổ tình trạng xe
        # === GPIO buttons ===
        self.gpio_enabled = False
        self._gpio_thread = None

        if HAS_GPIO:
            self._init_gpio_buttons()

        # Bắt sự kiện đóng cửa sổ (nhấn X)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # === Header / Tiêu đề ===
        title_frame = tk.Frame(self, bg="#f9f9f9", height=45)
        title_frame.pack(fill="x", side="top")
        title_label = tk.Label(
            title_frame,
            text="SuSu",
            font=("Helvetica", 20, "bold"),
            fg="#e67e22",
            bg="#f9f9f9",
        )
        title_label.pack(pady=6)

        # === Icon bot & user ===
        self.bot_icon = None
        self.user_icon = None
        try:
            img_bot = Image.open("/home/jetson/Tkinter/icon/ai.jpg").resize((36, 36))
            self.bot_icon = ImageTk.PhotoImage(img_bot)
        except Exception:
            pass
        try:
            img_user = Image.open("/home/jetson/Tkinter/icon/user.jpg").resize((36, 36))
            self.user_icon = ImageTk.PhotoImage(img_user)
        except Exception:
            pass

        # === Khung chat ===
        chat_frame = tk.Frame(self, bg="white")
        chat_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 0))

        self.chat_text = tk.Text(
            chat_frame,
            state="disabled",
            wrap="word",
            bg="white",
            font=("Arial", 12),
            height=12,
            padx=5,
            pady=5,
        )
        self.chat_text.pack(fill=tk.BOTH, expand=True, anchor="n")


        # === Thanh điều khiển dưới ===
        bottom_frame = tk.Frame(self, bg="white")
        bottom_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=5, pady=5)

        self.entry = tk.Entry(bottom_frame, font=("Arial", 12))
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.entry.bind("<Return>", self.send_message_event)

        self.mic_btn = tk.Button(
            bottom_frame,
            text="Mic",
            font=("Arial", 11),
            command=self.use_mic,
        )
        self.mic_btn.pack(side=tk.LEFT, padx=2)

        self.tts_btn = tk.Button(
            bottom_frame,
            text="TTS On",
            font=("Arial", 11),
            bg="#efefef",
            relief="groove",
            command=self._toggle_tts,
        )
        self.tts_btn.pack(side=tk.LEFT, padx=2)

        # ĐÃ BỎ nút thông tin sinh viên – chỉ còn nút Tình Trạng Xe
        self.car_status_btn = tk.Button(
            bottom_frame,
            text="Tình Trạng Xe",
            font=("Arial", 11),
            bg="#efefef",
            relief="groove",
            command=self.show_car_status,
        )
        self.car_status_btn.pack(side=tk.LEFT, padx=2)

        # Lời chào ban đầu
        self.after(
            400,
            lambda: self.insert_message(
                "Tôi là SuSu, trợ lý ảo phân tích kỹ thuật xe.", bot=True
            ),
        )

    # =========================
    # Phát giọng nói (TTS)
    # =========================
    def _toggle_tts(self):
        """
        Nút TTS:
        - Tắt/bật giọng nói.
        - Nếu đang nói mà bấm TTS Off → ngắt tiếng ngay (không phải lỗi).
        """
        # Nếu đang nói và đang bật → người dùng muốn NGẮT tiếng
        if self._is_speaking and self.tts_enabled:
            self.tts_enabled = False
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        else:
            self.tts_enabled = not self.tts_enabled

        self.tts_btn.config(text=("TTS On" if self.tts_enabled else "TTS Off"))

    def _speak_async(self, text: str):
        """ĐA LUỒNG: phát voice trên thread riêng để không đứng UI."""
        if not self.tts_enabled or not text:
            return
        if self._is_speaking:
            return
        threading.Thread(target=self._do_tts, args=(text,), daemon=True).start()

    def _do_tts(self, text: str):
        with self._tts_lock:
            try:
                self._is_speaking = True
                say_google(text)
            except Exception as e:
                print("TTS error:", e)
            finally:
                self._is_speaking = False

    # =========================
    # Giao diện chat
    # =========================
    def insert_message(self, msg: str, bot: bool = False, speak_text: str = None):
        """Chèn tin nhắn vào khung chat.
        - msg: text hiển thị
        - speak_text: text để SuSu đọc (nếu None thì đọc msg)
        """
        self.chat_text.config(state="normal")
        self.chat_text.insert(tk.END, "\n\n")

        if bot:
            if self.bot_icon:
                self.chat_text.image_create(tk.END, image=self.bot_icon)
                self.chat_text.insert(tk.END, "  " + msg + "\n", "bot")
            else:
                self.chat_text.insert(tk.END, msg + "\n", "bot")

            self.chat_text.tag_config(
                "bot", justify="left", lmargin1=10, lmargin2=50
            )

            # Dùng speak_text nếu có, không thì dùng msg
            speak = speak_text if speak_text is not None else msg
            self._speak_async(speak)
        else:
            self.chat_text.insert(tk.END, "\n", "user")
            self.chat_text.tag_config("user", justify="right", rmargin=10)
            self.chat_text.insert(tk.END, msg + "  ", "user")
            if self.user_icon:
                self.chat_text.image_create(tk.END, image=self.user_icon)

        self.chat_text.config(state="disabled")
        self.chat_text.yview(tk.END)

    def send_message_event(self, event):
        self.send_message()

    def send_message(self):
        msg = self.entry.get().strip()
        if not msg:
            return
        self.entry.delete(0, tk.END)
        self.insert_message(msg, bot=False)
        self._process_text(msg)

    # =========================
    # Quản lý cửa sổ xe
    # =========================
    def close_car_window_if_open(self):
        if self.car_window_ref is not None:
            try:
                if self.car_window_ref.winfo_exists():
                    self.car_window_ref.destroy()
            except Exception:
                pass
            self.car_window_ref = None

    def _ai_thread(self, text: str):
        resp = ""  # tránh UnboundLocalError nếu có exception sớm
        try:
            snapshot = None
            diagnostic_result = None

            if self.obd_connected:
                try:
                    snapshot = get_snapshot()

                    # === PHÂN TÍCH KỸ THUẬT (KHÔNG AI) ===
                    diagnostic_result = analyze_obd(snapshot)

                except Exception as e:
                    print("[DIAG] Lỗi phân tích OBD:", e)

            # === GỌI AI (AI chỉ giải thích – không tự chẩn đoán) ===
            # LƯU Ý: SuSuAI.get_response hiện không có tham số diagnostic
            resp = self.ai.get_response(
                text,
                obd_data=snapshot,
                diagnostic=diagnostic_result
            )
            print("[AI] len=",len(resp), "tail=", resp[-60:])

            # Nếu có lỗi kỹ thuật → hiển thị trước
            if diagnostic_result and diagnostic_result.get("issues"):
                diag_text = diagnostic_result.get("summary", "")
                if diag_text:
                    self.after(0, lambda: self.insert_message(diag_text, bot=True))

        except Exception as e:
            resp = f"Lỗi AI: {e}"

        self.after(0, lambda: self.insert_message(resp, bot=True))


    # =========================
    # Danh sách chức năng 0–7
    # =========================
    def show_function_list(self):
        text = (
            "SuSu có các chức năng:\n"
            "0. Thông tin sinh viên\n"
            "1. Ngày và giờ\n"
            "2. Thời tiết\n"
            "3. Tin tức\n"
            "4. Phát nhạc\n"
            "5. Dẫn đường\n"
            "6. Tình trạng xe\n"
            "7. Tạm biệt"
        )
        self.insert_message(text, bot=True)

    # =========================
    # Xử lý chuỗi tiện ích
    # =========================
    def _extract_after_any(self, text, keywords):
        low = text.lower()
        for key in keywords:
            idx = low.find(key)
            if idx != -1:
                rest = text[idx + len(key) :].strip(" :,-")
                return rest
        return ""

    def _normalize_city_name(self, raw: str) -> str:
        """Lọc bớt từ thừa (ở, khu vực, thủ đô, thành phố, ...) và map alias → tên tỉnh/thành chuẩn."""
        if not raw:
            return ""

        # đưa về chữ thường, bỏ nội dung trong ngoặc
        s = raw.lower()
        s = re.sub(r"\(.*?\)", " ", s)

        # các cụm từ thừa thường gặp trong câu nói
        fillers = [
            "tôi",
            "toi",
            "muốn",
            "muon",
            "xem",
            "xem thời tiết",
            "coi",
            "muon xem",
            "thời tiết",
            "thoi tiet",
            "dự báo",
            "du bao",
            "ở",
            "o",
            "tại",
            "tai",
            "khu vực",
            "khu vuc",
            "thủ đô",
            "thu do",
            "thành phố",
            "thanh pho",
            "tp.",
            "tp",
        ]

        # xóa lần lượt các cụm filler theo dạng từ nguyên
        for f in sorted(fillers, key=len, reverse=True):
            pattern = r"\b" + re.escape(f) + r"\b"
            s = re.sub(pattern, " ", s)

        # gom khoảng trắng, cắt dấu thừa
        s = re.sub(r"\s+", " ", s).strip(" ,.;:-").strip()
        if not s:
            return ""

        # alias phổ biến
        alias = {
            # TP.HCM
            "hcm": "TP Hồ Chí Minh",
            "tphcm": "TP Hồ Chí Minh",
            "tp hcm": "TP Hồ Chí Minh",
            "tp. hcm": "TP Hồ Chí Minh",
            "sai gon": "TP Hồ Chí Minh",
            "sài gòn": "TP Hồ Chí Minh",
            "ho chi minh": "TP Hồ Chí Minh",
            "tp ho chi minh": "TP Hồ Chí Minh",
            # Hà Nội
            "ha noi": "Hà Nội",
            "hà nội": "Hà Nội",
        }

        if s in alias:
            return alias[s]

        for k, v in alias.items():
            if k in s:
                return v

        return s[:1].upper() + s[1:]

    def _want_all_63(self, text_lower):
        triggers = [
            "63",
            "liệt kê",
            "liet ke",
            "tất cả",
            "tat ca",
            "toàn quốc",
            "toan quoc",
            "hết",
            "het",
        ]
        return any(t in text_lower for t in triggers)
    def _greeting_by_time(self):
        h = time.localtime().tm_hour
        if 5 <= h < 11:
            buoi = "sáng"
        elif 11 <= h < 13:
            buoi = "trưa"
        elif 13 <= h < 18:
            buoi = "chiều"
        else:
            buoi = "tối"
        return f"Chào buổi {buoi}. Hôm nay tôi có thể giúp gì cho bạn đây?"

    def _is_time_question(self, text_lower):
        keys = [
            "mấy giờ",
            "may gio",
            "bây giờ là mấy giờ",
            "bay gio la may gio",
            "hôm nay là ngày",
            "hom nay la ngay",
            "ngày bao nhiêu",
            "ngay bao nhieu",
            "hôm nay thứ mấy",
            "hom nay thu may",
            "time",
            "date"
        ]
        return any(k in text_lower for k in keys)

    # =========================
    # Logic hiểu lệnh chính
    # =========================
    def _process_text(self, text: str):
        if not text:
            return
        lower_text = text.lower().strip()
        # === Lệnh đóng/tắt/thoát tiện ích (tin tức / youtube / dẫn đường) ===
        if any(k in lower_text for k in [
            "đóng", "dong",
            "tắt", "tat",
            "thoát", "thoat",
            "dừng", "dung",
            "quay về tiện ích", "quay ve tien ich",
            "về tiện ích", "ve tien ich",
            "đóng tiện ích", "dong tien ich",
            "tắt tiện ích", "tat tien ich",
        ]):
            self._close_utilities_and_back()
            return
        # === Tắt dẫn đường bằng giọng nói ===
        if any(k in lower_text for k in ["tắt dẫn đường", "tat dan duong", "dừng dẫn đường", "dung dan duong", "thoát dẫn đường", "đóng dẫn đường", "dong dan duong", "thoat dan duong"]):
            if self.navigator.is_running():
                self.navigator.stop()
                self.insert_message("Đã tắt dẫn đường và quay về giao diện tiện ích.", bot=True)
            else:
                self.insert_message("Hiện không có dẫn đường đang chạy.", bot=True)
            self.pending_action = None
            return

        # 0 → QUAY VỀ TIỆN ÍCH (đóng cửa sổ xe)
        if any(k in lower_text for k in [
            "quay về tiện ích", "quay ve tien ich",
            "trở về tiện ích", "tro ve tien ich",
            "về tiện ích", "ve tien ich",
            "thoát tình trạng xe", "thoat tinh trang xe",
        ]):
            self.close_car_window_if_open()
            self.insert_message("Đã quay về giao diện tiện ích.", bot=True)
            return
        # ====== CHÀO HỎI (ưu tiên trước Knowledge/AI) ======
        if any(k in lower_text for k in [
            "xin chào", "xin chao",
            "chào", "chao",
            "hello", "hi", "hey"
        ]):
            self.insert_message(self._greeting_by_time(), bot=True)
            return

        # DANH SÁCH CHỨC NĂNG 0–7
        if any(k in lower_text for k in ["chức năng", "chuc nang", "tiện ích"]):
            self.insert_message(
                "SuSu có các chức năng:\n"
                "0. Thông tin sinh viên\n"
                "1. Ngày và giờ\n"
                "2. Thời tiết\n"
                "3. Tin tức\n"
                "4. Phát nhạc\n"
                "5. Dẫn đường\n"
                "6. Tình trạng xe\n"
                "7. Tạm biệt",
                bot=True,
            )
            return

        # XỬ LÝ PENDING (youtube / thời tiết / dẫn đường hỏi lại đích đến)
        if self.pending_action == "youtube":
            query = text.strip()
            if not query:
                self.insert_message("Bạn muốn tìm gì trên YouTube?", bot=True)
                return
            self.insert_message(f"Mở YouTube: {query}", bot=True)
            play_youtube(query)
            self.pending_action = None
            return

        if self.pending_action == "weather_city":
            city = text.strip()
            if not city:
                self.insert_message("Bạn muốn xem thời tiết tỉnh/thành nào?", bot=True)
                return

            def _wx_city_bg():
                ans = get_weather_by_city(city)
                self.after(0, lambda: self.insert_message(ans, bot=True))

            threading.Thread(target=_wx_city_bg, daemon=True).start()
            self.pending_action = None
            return

        # === CHỨC NĂNG 0–7 THEO THỨ TỰ ===

        # 0. THÔNG TIN SINH VIÊN
        if any(k in lower_text for k in [
            "thông tin sinh viên", "thong tin sinh vien",
            "họ tên sinh viên", "ho ten sinh vien",
            "họ và tên sinh viên", "ho va ten sinh vien",
            "họ và tên", "ho va ten",
            "họ & tên", "ho & ten",
            "số 0",
        ]):
            self.show_info()
            return

        # 1. NGÀY VÀ GIỜ
        if "số 1" in lower_text or self._is_time_question(lower_text):
            self.insert_message(get_time_report(), bot=True)
            return

        # 2. THỜI TIẾT
        if any(k in lower_text for k in ["số 2", "thời tiết", "thoi tiet", "dự báo"]):

            city = self._extract_after_any(
                text, ["ở", "tại", "thời tiết", "thoi tiet"]
            )

            if not city:
                self.insert_message("Bạn muốn xem thời tiết ở tỉnh/thành phố nào", bot=True)
                self.pending_action = "weather_city"
                return

            def _wx_bg():
                ans = get_weather_by_city(city)
                self.after(0, lambda: self.insert_message(ans, bot=True))

            threading.Thread(target=_wx_bg, daemon=True).start()
            return



        # 3. TIN TỨC
        if any(k in lower_text for k in [
            "số 3", "số ba",
            "tin tức", "tin tuc",
            "đọc báo", "doc bao",
            "báo chính phủ", "bao chinh phu",
        ]):
            after = self._extract_after_any(
                text, ["3", "ba", "tin tức", "tin tuc", "đọc báo", "doc bao", "báo chính phủ", "bao chinh phu"]
            )
            if after:
                self.insert_message(f"Đang mở tin tức về: {after}", bot=True)
                q = quote_plus(after)
                self.active_utility = "news"
                self._open_url_managed(f"https://baochinhphu.vn/tim-kiem.htm?search={q}")
            else:
                self.insert_message("Đang mở Báo Chính Phủ Việt Nam...", bot=True)
                self.active_utility = "news"
                self._open_url_managed("https://baochinhphu.vn")

            return

        # 4. PHÁT NHẠC / YOUTUBE
        if any(k in lower_text for k in [
            "số 4", "số bốn",
            "youtube", "xem phim", "video",
            "phát nhạc", "phat nhac", "mở nhạc", "mo nhac",
        ]):
            phrase = extract_after_keyword(text)
            if phrase:
                self.insert_message(f"Mở YouTube: {phrase}", bot=True)
                self.active_utility = "youtube"
                q = quote_plus(phrase)
                self._open_url_managed(f"https://www.youtube.com/results?search_query={q}")

            else:
                self.insert_message("Bạn muốn tìm gì trên YouTube?", bot=True)
                self.pending_action = "youtube"
            return

        # 5. DẪN ĐƯỜNG
        if any(
            k in lower_text
            for k in ["dẫn đường", "dan duong", "chỉ đường", "chi duong", "maps", "bản đồ", "ban do", "5", "năm","tìm đường"]
        ):
            dest = self._extract_after_any(text, ["đến", "den", "tới", "toi"])
            if not dest:
                self.insert_message("Bạn muốn đi đến đâu?", bot=True)
                self.pending_action = "nav_dest_realtime"
                return
            self.insert_message(f"Bắt đầu dẫn đường đến {dest}", bot=True)
            self.navigator.start_navigation(dest)
            return

        if self.pending_action == "nav_dest_realtime":
            self.insert_message(f"Bắt đầu dẫn đường đến {text}", bot=True)
            self.navigator.start_navigation(text)
            self.pending_action = None
            return
        # 6. TÌNH TRẠNG XE
        if any(k in lower_text for k in [
            "số 6", "số sáu",
            "tình trạng xe", "tinh trang xe",
            "kết nối obd", "ket noi obd",
        ]):
            self.insert_message("Mở giao diện tình trạng xe...", bot=True)
            try:
                if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                    self.car_window_ref.lift()
                    self.car_window_ref.focus_force()
                else:
                    win = open_car_window(self)
                    self.car_window_ref = win
                    
                    # sync trạng thái connect
                    try:
                        if hasattr(self, "obd_connected") and hasattr(self.car_window_ref, "set_connected"):
                            self.car_window_ref.set_connected(bool(self.obd_connected))
                    except Exception as e:
                        print("[SYNC] set_connected error:", e)

                    # sync dtc đã đọc trước đó (nếu có)
                    try:
                        active = getattr(self, "latest_dtc_active", [])
                        pending = getattr(self, "latest_dtc_pending", [])
                        if hasattr(self.car_window_ref, "update_dtc"):
                            self.car_window_ref.update_dtc(active, pending)
                    except Exception as e:
                        print("[SYNC] update_dtc error:", e)

                    # sync payload OBD gần nhất
                    try:
                        payload = getattr(self, "latest_obd_payload", None)
                        if payload and hasattr(self.car_window_ref, "update_from_payload"):
                            self.car_window_ref.update_from_payload(payload)
                    except Exception as e:
                        print("[SYNC] update_from_payload error:", e)

            except Exception as e:
                self.insert_message(f"Lỗi khi mở giao diện xe: {e}", bot=True)
            return

        # 7. TẠM BIỆT
        if any(k in lower_text for k in [
            "số 7", "số bảy", "số bẩy",
            "tạm biệt", "tam biet",
            "kết thúc", "ket thuc",
            "bye", "bye bye", "goodbye",
            "hẹn gặp lại", "hen gap lai",
        ]):
            farewell = "SuSu tạm biệt bạn, chúc bạn có một ngày tốt lành!"
            prev_tts = self.tts_enabled
            self.tts_enabled = False
            self.insert_message(farewell, bot=True)
            self.tts_enabled = prev_tts

            def _speak_then_exit():
                try:
                    if self.tts_enabled and farewell:
                        with self._tts_lock:
                            self._is_speaking = True
                            say_google(farewell)
                except Exception:
                    pass
                finally:
                    self._is_speaking = False
                    self.after(0, self.destroy)

            threading.Thread(target=_speak_then_exit, daemon=True).start()
            return
        # ====== FALLBACK: không khớp tiện ích nào thì hỏi AI ======
        # ====== FALLBACK: ƯU TIÊN KNOWLEDGE → SAU ĐÓ MỚI AI ======

        # 1️⃣ hỏi Knowledge.json trước
        cached = None
        try:
            cached = self.ai.memory.get_cached_answer(text)
        except Exception as e:
            print("[KB] error:", e)

        if cached:
            self.insert_message(cached, bot=True)
            return

        # 2️⃣ chưa có → gọi AI + học lại
        def _ai_then_learn():
            answer = self.ai.get_response(text)

            self.after(0, lambda: self.insert_message(answer, bot=True))

            try:
                self.ai.memory.add_qa_pair(text, answer, source="llm_auto")
            except Exception as e:
                print("[KB] save qa error:", e)

        threading.Thread(target=_ai_then_learn, daemon=True).start()
        return



    # =========================
    # Voice input
    # =========================
    def use_mic(self):
        # KHÓA MIC: khi SuSu đang nói thì không cho dùng mic
        if self._is_speaking:
            self.insert_message("Đợi SuSu nói xong rồi hãy dùng mic nhé.", bot=True)
            return

        if self.mic_busy:
            return

        self.mic_busy = True
        threading.Thread(target=self._voice_thread, daemon=True).start()  # ĐA LUỒNG: ghi âm trên thread riêng

    def _voice_thread(self):
        # Tắt TTS tạm để tránh loa phát đè lên mic gây hú/lag
        prev_tts = self.tts_enabled
        self.tts_enabled = False
        try:
            heard = record_voice()
        finally:
            self.tts_enabled = prev_tts
            self.mic_busy = False

        if not heard:
            return

        # Đưa cập nhật UI & xử lý text về main thread
        def _update():
            self.insert_message(heard, bot=False)
            self._process_text(heard)

        self.after(0, _update)

    def _spell_digits(self, s: str) -> str:
        """Chuyển '21075561' -> '2 1 0 7 5 5 6 1' để TTS đọc từng số."""
        s = str(s)
        return " ".join(list(s))
    # =========================
    # Nút tiện ích
    # =========================
    def show_info(self):
        # Text HIỂN THỊ trên giao diện
        ui_text = (
            "Thông Tin Sinh Viên\n\n"
            "Sinh viên 1: Lê Quốc Bảo - MSSV: 21075561\n\n"
            "Sinh viên 2: Lâm Gia Phú - MSSV: 21078651"
        )

        # Text ĐỌC bằng TTS
        speak_text = (
            "Thông tin sinh viên. "
            "Sinh viên một: Lê Quốc Bảo, mã số sinh viên: "
            f"{self._spell_digits('21075561')}. "
            "Sinh viên hai: Lâm Gia Phú, mã số sinh viên: "
            f"{self._spell_digits('21078651')}."
        )

        # Hiển thị một kiểu, đọc một kiểu
        self.insert_message(ui_text, bot=True, speak_text=speak_text)

    def show_car_status(self):
        self.insert_message("Mở giao diện tình trạng xe...", bot=True)
        try:
            if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                self.car_window_ref.lift()
                self.car_window_ref.focus_force()
            else:
                win = open_car_window(self)
                self.car_window_ref = win
                
                # sync trạng thái connect
                try:
                    if hasattr(self, "obd_connected") and hasattr(self.car_window_ref, "set_connected"):
                        self.car_window_ref.set_connected(bool(self.obd_connected))
                except Exception as e:
                    print("[SYNC] set_connected error:", e)

                # sync dtc đã đọc trước đó (nếu có)
                try:
                    active = getattr(self, "latest_dtc_active", [])
                    pending = getattr(self, "latest_dtc_pending", [])
                    if hasattr(self.car_window_ref, "update_dtc"):
                        self.car_window_ref.update_dtc(active, pending)
                except Exception as e:
                    print("[SYNC] update_dtc error:", e)

                # sync payload OBD gần nhất
                try:
                    payload = getattr(self, "latest_obd_payload", None)
                    if payload and hasattr(self.car_window_ref, "update_from_payload"):
                        self.car_window_ref.update_from_payload(payload)
                except Exception as e:
                    print("[SYNC] update_from_payload error:", e)

                
        except Exception as e:
            self.insert_message(f"Lỗi khi mở giao diện xe: {e}", bot=True)
    def _setup_mqtt_cmd(self):
        try:
            init_mqtt()

            def _on_cmd(payload: str):
                cmd = (payload or "").strip().upper()
                print("[APP] CMD:", cmd)

                if cmd == "MIC":
                    self.after(0, self.use_mic)

                elif cmd == "STOP_TTS":
                    self.after(0, self._gpio_stop_tts)

                elif cmd == "CAR_VIEW":
                    def _toggle_car():
                        if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                            self.close_car_window_if_open()
                            self.insert_message("Đã quay về giao diện tiện ích.", bot=True)
                        else:
                            self.show_car_status()
                    self.after(0, _toggle_car)

                # ✅ THÊM: KẾT NỐI OBD
                elif cmd == "OBD_CONNECT":
                    def _do_connect():
                        try:
                            from OBD import connect_obd, read_live_data
                            ok = connect_obd()
                            self.obd_connected = bool(ok)

                            try:
                                publish_obd_status(self.obd_connected)
                            except Exception:
                                pass

                            # ✅ SYNC TRẠNG THÁI SANG GUI XE (QUAN TRỌNG)
                            try:
                                if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                                    if hasattr(self.car_window_ref, "set_connected"):
                                        self.car_window_ref.set_obd_connected(self.obd_connected)
                            except Exception as e:
                                print("[GUI sync] set_obd_connected error:", e)

                            # ===== Sau khi connect OK thì stream =====
                            if self.obd_connected:
                                # tránh start nhiều thread
                                if not hasattr(self, "_obd_stream_running"):
                                    self._obd_stream_running = False

                                if not self._obd_stream_running:
                                    self._obd_stream_running = True

                                    def _stream():
                                        import time
                                        from OBD import read_live_data
                                        from mqtt_client import publish_obd_full

                                        while getattr(self, "_obd_stream_running", False):
                                            try:
                                                live = read_live_data(auto_connect=False)

                                                # 1️⃣ publish Node-RED
                                                publish_obd_full(live)

                                                # 2️⃣ push sang UI xe
                                                payload = self._normalize_live_to_payload(live)
                                                self.latest_obd_payload = payload
                                                self.after(
                                                    0,
                                                    lambda p=payload: self._push_payload_to_car_ui(p)
                                                )

                                            except Exception as e:
                                                print("[OBD stream error]:", e)

                                            time.sleep(1.0)

                                    threading.Thread(target=_stream, daemon=True).start()

                            else:
                                self.insert_message("❌ Không kết nối được OBD-II.", bot=True)

                        except Exception as e:
                            self.obd_connected = False
                            try:
                                publish_obd_status(False)
                            except Exception:
                                pass

                            # sync GUI khi lỗi
                            try:
                                if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                                    if hasattr(self.car_window_ref, "set_connected"):
                                        self.car_window_ref.set_obd_connected(False)
                            except Exception:
                                pass

                            self.insert_message(f"❌ Lỗi kết nối OBD-II: {e}", bot=True)

                    self.after(0, _do_connect)


                # ✅ THÊM: ĐỌC DTC
                elif cmd == "DTC_READ":
                    def _do_read_dtc():
                        try:
                            # 1) nếu chưa connect thì connect trước
                            if not getattr(self, "obd_connected", False):
                                from OBD import connect_obd
                                ok = connect_obd()
                                self.obd_connected = bool(ok)
                                try:
                                    publish_obd_status(self.obd_connected)
                                except Exception:
                                    pass

                                # ✅ sync status sang GUI xe nếu đang mở
                                try:
                                    if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                                        if hasattr(self.car_window_ref, "set_connected"):
                                            self.car_window_ref.set_obd_connected(self.obd_connected)
                                except Exception as e:
                                    print("[GUI sync] set_obd_connected error:", e)

                            if not self.obd_connected:
                                self.insert_message("❌ Chưa kết nối OBD-II nên không đọc được DTC.", bot=True)
                                return

                            # 2) đọc DTC: ACTIVE + PENDING (MOCK của bạn có pending)
                            from OBD import read_dtc, read_pending_dtc

                            active = read_dtc(auto_connect=False) or []
                            try:
                                pending = read_pending_dtc() or []
                            except Exception:
                                pending = []

                            # 3) lưu lại (để mở GUI sau vẫn thấy)
                            self.latest_dtc_active = active
                            self.latest_dtc_pending = pending

                            # 4) thông báo chat
                            if not active and not pending:
                                self.insert_message("✅ Không có mã lỗi DTC hiện tại.", bot=True)
                            else:
                                msg = []
                                if active:
                                    msg.append("ACTIVE: " + ", ".join(active))
                                if pending:
                                    msg.append("PENDING: " + ", ".join(pending))
                                self.insert_message("⚠️ Mã lỗi DTC: " + " | ".join(msg), bot=True)

                            # 5) đẩy sang GUI xe nếu đang mở
                            try:
                                if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                                    if hasattr(self.car_window_ref, "update_dtc"):
                                        self.car_window_ref.render_dtc(active, pending)
                            except Exception as e:
                                print("[GUI sync] render_dtc error:", e)

                            # 6) gửi lên Node-RED (topic susu/obd/dtc) – giữ như cũ (active)
                            try:
                                publish_dtc_list(active)
                            except Exception as e:
                                print("[MQTT] publish_dtc_list error:", e)

                        except Exception as e:
                            self.insert_message(f"❌ Lỗi đọc DTC: {e}", bot=True)

                    self.after(0, _do_read_dtc)


                elif cmd == "EXIT":
                    def _say_then_exit():
                        farewell = "SuSu tạm biệt bạn nhé. Chúc bạn thượng lộ bình an!"
                        try:
                            if self._is_speaking:
                                try:
                                    pygame.mixer.music.stop()
                                except Exception:
                                    pass

                            self.after(0, lambda: self.insert_message(farewell, bot=True))

                            try:
                                say_google(farewell)
                            except Exception as e:
                                print("[TTS goodbye error]:", e)
                        finally:
                            self.after(0, self._cleanup_and_quit)

                    threading.Thread(target=_say_then_exit, daemon=True).start()

            subscribe_cmd(_on_cmd)
            print("[MQTT] Node-RED command listener ready")

        except Exception as e:
            print("[MQTT] subscribe_cmd error:", e)

    # =========================
    # GPIO Buttons (Jetson Nano)
    # =========================
    # Đảm bảo có hằng số
    DEBOUNCE_MS = 30
    PRESSED_LEVEL = 0  # 0 = nhấn nếu bạn dùng kéo xuống ngoài


    def _init_gpio_buttons(self):
        if not HAS_GPIO:
            return

        try:
            GPIO.setmode(GPIO.BOARD)
            GPIO.setwarnings(False)

            for pin in (GPIO_MIC, GPIO_STOP, GPIO_CAR, GPIO_EXIT):
                GPIO.setup(pin, GPIO.IN)  # bạn đang dùng điện trở kéo ngoài

            self.gpio_enabled = True
            self._gpio_running = True    # <--- thêm cờ

            # Khởi động thread đọc nút (polling + debounce)
            t = threading.Thread(target=self._gpio_loop, daemon=True)
            t.start()
            self._gpio_thread = t

            print("[GPIO] Đã bật lắng nghe nút nhấn:", [GPIO_MIC, GPIO_STOP, GPIO_CAR, GPIO_EXIT])
        except Exception as e:
            print("[GPIO] Lỗi khởi tạo GPIO:", e)
            self.gpio_enabled = False
            self._gpio_running = False

    def _normalize_live_to_payload(self, live: dict) -> dict:
        """
        Chuẩn hoá dữ liệu OBD live (MOCK key EN) về payload chung
        để UI xe và MQTT dùng chung.
        """
        if not isinstance(live, dict):
            live = {}

        def g(k, default="NULL"):
            v = live.get(k, None)
            return default if v is None else v

        return {
            "engine_load":   g("Engine Load"),
            "coolant_temp":  g("Coolant Temp"),
            "map_pressure":  g("Intake Manifold Pressure"),
            "rpm":           g("RPM"),
            "speed":         g("Vehicle Speed"),
            "intake_temp":   g("Intake Air Temp"),
            "throttle_pos":  g("Throttle Position"),
            "run_time":      g("Run Time"),
            "ambient_temp":  g("Ambient Temp"),
        }


    def _push_payload_to_car_ui(self, payload: dict):
        """
        Đẩy payload sang cửa sổ xe nếu đang mở.
        Cửa sổ xe có thể:
          A) có method update_from_payload(payload)
          B) hoặc bạn tự set các label ở đây (mình sẽ hướng dẫn dưới)
        """
        try:
            if self.car_window_ref is None:
                return
            if not self.car_window_ref.winfo_exists():
                return

            # ✅ Nếu cửa sổ xe có hàm update_from_payload thì gọi luôn
            if hasattr(self.car_window_ref, "update_from_payload"):
                self.car_window_ref.update_from_payload(payload)
                return

            # ✅ Nếu chưa có update_from_payload, vẫn lưu payload để window tự đọc (nếu bạn có timer)
            self.car_latest_payload = payload

        except Exception as e:
            print("[CAR UI push error]:", e)

    def _open_url_managed(self, url: str):
        """
        Mở URL bằng trình duyệt theo kiểu có thể đóng được.
        Ưu tiên chromium-browser (Jetson hay có), fallback webbrowser.open.
        """
        self._last_open_url = url

        # Nếu đang có browser_proc cũ thì đóng trước (tránh mở quá nhiều)
        self._close_browser_proc()

        # Thử mở bằng chromium-browser để giữ handle process
        candidates = ["chromium-browser", "chromium", "google-chrome", "firefox"]
        for cmd in candidates:
            try:
                self.browser_proc = subprocess.Popen(
                    [cmd, "--new-window", url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
                return
            except Exception:
                pass

        # Fallback: không quản lý được process tab
        try:
            import webbrowser
            webbrowser.open(url)
            self.browser_proc = None
        except Exception as e:
            print("[BROWSER] Không mở được URL:", e)
    def _close_browser_proc(self):
        if self.browser_proc is None:
            return
        try:
            self.browser_proc.terminate()
            # chờ nhẹ rồi kill nếu cần
            try:
                self.browser_proc.wait(timeout=1.5)
            except Exception:
                self.browser_proc.kill()
        except Exception:
            pass
        finally:
            self.browser_proc = None
    def _close_utilities_and_back(self):
        """
        Đóng/dừng các tiện ích đang chạy:
        - Dẫn đường: stop navigator
        - Tin tức/YouTube: đóng browser nếu mở theo managed
        - Pending action: reset
        - TTS: stop nói hiện tại (nếu có)
        """
        # 1) ngắt TTS nếu đang nói
        if self._is_speaking:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

        # 2) dừng dẫn đường nếu đang chạy
        try:
            if self.navigator and self.navigator.is_running():
                self.navigator.stop()
        except Exception:
            pass

        # 3) đóng trình duyệt nếu mình mở theo kiểu managed
        self._close_browser_proc()

        # 4) reset trạng thái hội thoại tiện ích
        self.pending_action = None
        self.active_utility = None

        self.insert_message("Đã đóng các tiện ích đang mở và quay về giao diện tiện ích.", bot=True)

    def _gpio_loop(self):
        """
        Vòng lặp nền đọc 4 nút:
        - Chống dội theo thời gian (DEBOUNCE_MS).
        - Khi trạng thái ổn định thay đổi → gọi _handle_gpio_event.
        """
        if not getattr(self, "gpio_enabled", False):
            return

        pins = (GPIO_MIC, GPIO_STOP, GPIO_CAR, GPIO_EXIT)

        raw_last = {}
        stable_state = {}
        last_change_time = {}

        now = time.monotonic()
        for p in pins:
            try:
                v = GPIO.input(p)
            except Exception as e:
                print("[GPIO] Lỗi đọc ban đầu:", e)
                return
            raw_last[p] = v
            stable_state[p] = v
            last_change_time[p] = now

        while getattr(self, "_gpio_running", False):
            now = time.monotonic()
            for p in pins:
                try:
                    v = GPIO.input(p)
                except Exception as e:
                    print("[GPIO] Lỗi đọc GPIO (có thể do cleanup):", e)
                    self._gpio_running = False
                    break

                if v != raw_last[p]:
                    raw_last[p] = v
                    last_change_time[p] = now

                if (now - last_change_time[p]) * 1000 >= DEBOUNCE_MS and v != stable_state[p]:
                    stable_state[p] = v
                    # Đưa về main thread của Tkinter
                    self.after(0, self._handle_gpio_event, p, v)

            time.sleep(0.002)  # 2 ms

        print("[GPIO] Thoát vòng lặp GPIO")


    def _handle_gpio_event(self, pin, level):
        """
        pin: GPIO_MIC / GPIO_STOP / GPIO_CAR / GPIO_EXIT
        level: 0 hoặc 1, tùy wiring
        Chỉ xử lý khi NHẤN (level == PRESSED_LEVEL).
        """
        if level != PRESSED_LEVEL:
            return

        if pin == GPIO_MIC:
            print("[GPIO] MIC pressed")
            # chạy mic ở thread riêng để không treo Tkinter
            threading.Thread(target=self.use_mic, daemon=True).start()

        elif pin == GPIO_STOP:
            print("[GPIO] STOP TTS pressed")
            self._gpio_stop_tts()

        elif pin == GPIO_CAR:
            print("[GPIO] CAR VIEW pressed")
            threading.Thread(target=self._gpio_toggle_car_view, daemon=True).start()

        elif pin == GPIO_EXIT:
            print("[GPIO] EXIT pressed")
            self._gpio_exit_app()


    def _gpio_stop_tts(self):
        """GPIO STOP: ngắt tiếng hiện tại nhưng KHÔNG tắt TTS về sau."""
        if not self._is_speaking:
            return
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        # _is_speaking sẽ được set False trong _do_tts (finally)


    def _gpio_toggle_car_view(self):
        """GPIO CAR: chuyển qua lại giữa giao diện xe và giao diện chính."""
        # HÀM NÀY ĐANG CHẠY TRONG THREAD PHỤ – KHÔNG ĐƯỢC ĐỤNG TKINTER TRỰC TIẾP
        # nên mình đẩy việc thao tác UI lại vào main thread bằng after
        def _ui():
            if self.car_window_ref is not None and self.car_window_ref.winfo_exists():
                try:
                    self.car_window_ref.destroy()
                except Exception:
                    pass
                self.car_window_ref = None
                self.insert_message("Đã đóng giao diện tình trạng xe.", bot=True)
            else:
                self.show_car_status()

        self.after(0, _ui)


    def _gpio_exit_app(self):
        """GPIO EXIT: SuSu nói tạm biệt rồi thoát."""
        def _worker():
            try:
                # Ngắt tiếng hiện tại nếu đang nói
                if self._is_speaking:
                    try:
                        pygame.mixer.music.stop()
                    except Exception:
                        pass
                    time.sleep(0.1)

                farewell = "SuSu tạm biệt bạn nhé."

                try:
                    say_google(farewell)
                except Exception as e:
                    print("TTS goodbye error:", e)
            finally:
                # yêu cầu thoát UI trên main thread
                self.after(0, self._cleanup_and_quit)

        threading.Thread(target=_worker, daemon=True).start()


    def _cleanup_and_quit(self):
        """Dọn dẹp trước khi thoát."""
        # báo cho thread GPIO dừng
        self._gpio_running = False

        if HAS_GPIO:
            try:
                GPIO.cleanup()
            except Exception as e:
                print("[GPIO] cleanup error:", e)

        try:
            pygame.mixer.music.stop()
        except Exception:
            pass

        self.destroy()


    def _on_close(self):
        """Được gọi khi bấm nút X trên cửa sổ."""
        self._cleanup_and_quit()



if __name__ == "__main__":
    app = ChatApp()
    app.mainloop()
