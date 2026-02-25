# ============================================ #
#  Tien_ich/media_dialogs.py
#  Hỗ trợ phát YouTube hoặc hỏi người dùng bằng Tkinter
#  Tương thích Python 3.8 (Jetson Nano)
# ============================================ #

import threading
import pywhatkit
from urllib.parse import quote_plus
import webbrowser
import tkinter as tk
from tkinter import messagebox
from typing import Optional  # dùng Optional[str] thay cho str | None trên py<3.10
from voice_SuSu import say_google   # sử dụng TTS TTS của bạn


# Các từ khóa gợi ý người dùng đang yêu cầu YouTube
YOUTUBE_KEYS = ["youtube", "xem phim", "video", "phát nhạc", "phat nhac", "mở nhạc", "mo nhac"]


# ======================= Helper ======================= #
def extract_after_keyword(text: str, keywords=YOUTUBE_KEYS) -> Optional[str]:
    """
    Trích phần nội dung sau từ khóa (vd: 'youtube nhạc lofi' -> 'nhạc lofi').
    Nếu người dùng chỉ nói 'mở youtube' mà không nói gì sau đó thì trả về None.
    """
    if not text:
        return None

    t = text.lower()
    for key in keywords:
        idx = t.find(key)
        if idx != -1:
            # Lấy phần text TRONG CÂU SAU keyword
            after = text[idx + len(key):].strip(" :,-")
            if after:
                return after
            else:
                return None

    return None


# ======================= Trình phát YouTube ======================= #
def _play_yt_background(query: str):
    """
    Thực sự mở YouTube ở luồng riêng để không làm đơ Tkinter.
    - Ưu tiên pywhatkit.playonyt() (mở thẳng video gợi ý đầu tiên)
    - Nếu lỗi (ví dụ không có trình duyệt mặc định), fallback mở tab kết quả tìm kiếm.
    """
    try:
        pywhatkit.playonyt(query)
        say_google(f"Đang mở YouTube với nội dung {query}")
    except Exception:
        # fallback: tự mở trang kết quả YouTube
        try:
            url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
            webbrowser.open(url)
            say_google(f"Không phát trực tiếp được, đang mở YouTube cho {query}")
        except Exception:
            say_google("Không thể mở YouTube. Kiểm tra lại kết nối mạng.")


def play_youtube(query: str):
    """
    API công khai:
    - Gọi hàm này để mở YouTube theo nội dung người dùng yêu cầu.
    - Hàm sẽ tự chạy thread nên không làm đứng UI.
    """
    q = (query or "").strip()
    if not q:
        say_google("Bạn chưa nói nội dung cần mở.")
        return

    threading.Thread(
        target=_play_yt_background,
        args=(q,),
        daemon=True
    ).start()


# ======================= Hộp thoại hỏi người dùng ======================= #
def open_youtube_dialog(root):
    """
    Hiển thị hộp thoại Tkinter để hỏi người dùng muốn mở gì trên YouTube.
    Dùng khi người dùng chỉ nói 'youtube' nhưng không nói cụ thể.
    """
    win = tk.Toplevel(root)
    win.title("Phát YouTube")
    win.geometry("520x200")
    win.configure(bg="white")
    win.transient(root)   # nổi trên cửa sổ chính
    win.grab_set()        # chặn tương tác ngoài khi hộp thoại đang mở

    # Tiêu đề
    tk.Label(
        win,
        text="Bạn muốn tìm gì trên YouTube?",
        font=("Arial", 13, "bold"),
        bg="white"
    ).pack(pady=(14, 6))

    # Ô nhập
    wrap = tk.Frame(win, bg="white")
    wrap.pack(fill="x", padx=16)
    var = tk.StringVar()
    entry = tk.Entry(wrap, textvariable=var, font=("Arial", 12))
    entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
    entry.focus_set()

    # Nút mở
    def do_play():
        q = var.get().strip()
        if not q:
            messagebox.showwarning("Thiếu từ khóa", "Vui lòng nhập nội dung cần mở.")
            return
        play_youtube(q)
        win.destroy()

    tk.Button(
        wrap,
        text="Mở",
        width=8,
        command=do_play
    ).pack(side="right")

    # Gợi ý nhanh (preset buttons)
    sugg = tk.Frame(win, bg="white")
    sugg.pack(fill="x", padx=16, pady=(10, 8))

    for s in ["Nhạc Lo-fi", "Nhạc không lời", "Remix 2024", "Acoustic Việt"]:
        tk.Button(
            sugg,
            text=s,
            relief="groove",
            command=lambda x=s: var.set(x)
        ).pack(side="left", padx=4)

    # Đọc lời nhắc bằng giọng (TTS)
    try:
        say_google("Bạn muốn tìm gì trên YouTube?")
    except Exception:
        # Nếu TTS lỗi (ví dụ mic/loa đang bận), không sao, bỏ qua
        pass

