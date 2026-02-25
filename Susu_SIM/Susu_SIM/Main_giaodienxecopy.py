import tkinter as tk
from tkinter import ttk
import re
from diagnostic_engine import analyze_obd
from OBD import connect_obd, get_snapshot
import voice_SuSu

def open_car_window(root):
    # Khởi tạo cửa sổ Toplevel
    car_window = tk.Toplevel(root)
    car_window.title("HỆ THỐNG CHẨN ĐOÁN THÔNG MINH SuSu")
    car_window.configure(bg="#0F172A") 

    # --- SỬA LỖI GEOMETRY & THIẾT LẬP KÍCH THƯỚC ---
    W, H = 1000, 700 
    car_window.resizable(False, False)
    sw, sh = car_window.winfo_screenwidth(), car_window.winfo_screenheight()
    x = int((sw - W) / 2)
    y = int((sh - H) / 2)
    # Sửa lỗi: Đảm bảo toàn bộ chuỗi được định dạng chính xác WxH+X+Y
    car_window.geometry(f"{W}x{H}+{x}+{y}")

    # --- STYLE NÂNG CAO ---
    style = ttk.Style()
    style.theme_use('clam')
    style.configure("Custom.Treeview", 
                    background="#1E293B", 
                    foreground="#F8FAFC", 
                    fieldbackground="#1E293B", 
                    borderwidth=0, 
                    font=("Segoe UI", 10))
    style.configure("Custom.Treeview.Heading", 
                    background="#334155", 
                    foreground="#38BDF8", 
                    font=("Segoe UI", 10, "bold"))
    style.map("Custom.Treeview", background=[("selected", "#3B82F6")])

    # Container chính chứa nội dung
    main_container = tk.Frame(car_window, bg="#0F172A", padx=20, pady=10)
    main_container.pack(fill="both", expand=True)

    # ==========================================
    # PHẦN 1: DASHBOARD CẢM BIẾN (Giao diện thẻ hiện đại)
    # ==========================================
    sensor_group = tk.LabelFrame(main_container, text=" THÔNG SỐ VẬN HÀNH THỜI GIAN THỰC ", 
                                 bg="#0F172A", fg="#38BDF8", font=("Segoe UI", 10, "bold"), padx=10, pady=10)
    sensor_group.pack(fill="x", side="top", pady=(0, 15))

    # Ánh xạ key chuẩn từ payload của Main_giaodienchinhcopy.py
    sensor_map = [
        ("Vòng tua", "rpm", "v/ph"), ("Vận tốc", "speed", "km/h"),
        ("Nhiệt độ nước", "coolant_temp", "°C"), ("Tải động cơ", "engine_load", "%"),
        ("Áp suất nạp", "map_pressure", "kPa"), ("Bướm ga", "throttle_pos", "%"),
        ("Khí nạp", "intake_temp", "°C"), ("Nhiệt độ MT", "ambient_temp", "°C"),
        ("Thời gian", "run_time", "s")
    ]
    
    sensor_labels = {}
    for i, (name, key, unit) in enumerate(sensor_map):
        r, c = divmod(i, 5) # Sắp xếp 5 cột để cân đối
        tile = tk.Frame(sensor_group, bg="#1E293B", highlightbackground="#334155", highlightthickness=1)
        tile.grid(row=r, column=c, sticky="nsew", padx=3, pady=3)
        sensor_group.grid_columnconfigure(c, weight=1)

        tk.Label(tile, text=name.upper(), bg="#1E293B", fg="#94A3B8", font=("Segoe UI", 8, "bold")).pack(pady=(5, 0))
        val_lbl = tk.Label(tile, text="--", bg="#1E293B", fg="#FBBF24", font=("Impact", 24))
        val_lbl.pack()
        tk.Label(tile, text=unit, bg="#1E293B", fg="#64748B", font=("Segoe UI", 8)).pack(pady=(0, 5))
        sensor_labels[key] = val_lbl

    # ==========================================
    # PHẦN 2: TRUNG TÂM CHẨN ĐOÁN KỸ THUẬT
    # ==========================================
    diag_group = tk.LabelFrame(main_container, text=" PHÂN TÍCH HỆ THỐNG CHUYÊN SÂU ", 
                               bg="#0F172A", fg="#38BDF8", font=("Segoe UI", 10, "bold"), padx=15, pady=10)
    diag_group.pack(fill="both", expand=True)

    diag_split = tk.Frame(diag_group, bg="#0F172A")
    diag_split.pack(fill="both", expand=True)

    # 2.1. Bảng mã lỗi (Bên trái)
    error_frame = tk.Frame(diag_split, bg="#0F172A")
    error_frame.pack(side="left", fill="both", expand=True, padx=(0, 10))
    
    tk.Label(error_frame, text="DANH SÁCH LỖI (DTC):", bg="#0F172A", fg="#94A3B8", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    tree = ttk.Treeview(error_frame, columns=("sys", "detail", "sev"), show="headings", style="Custom.Treeview")
    tree.heading("sys", text="Hệ thống"); tree.heading("detail", text="Chi tiết lỗi"); tree.heading("sev", text="Mức độ")
    tree.column("sys", width=120); tree.column("detail", width=250); tree.column("sev", width=100, anchor="center")
    tree.pack(fill="both", expand=True, pady=5)

    # 2.2. Hướng dẫn sửa chữa (Bên phải)
    guide_frame = tk.Frame(diag_split, bg="#0F172A")
    guide_frame.pack(side="right", fill="both", expand=True)
    
    tk.Label(guide_frame, text="QUY TRÌNH KIỂM TRA & XỬ LÝ:", bg="#0F172A", fg="#94A3B8", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    checklist_text = tk.Text(guide_frame, bg="#1E293B", fg="#E2E8F0", font=("Consolas", 11), 
                             padx=12, pady=12, borderwidth=0, relief="flat")
    checklist_text.pack(fill="both", expand=True, pady=5)

    # Tóm tắt trạng thái tổng quát
    summary_box = tk.Label(diag_group, text="Đang đợi dữ liệu từ hệ thống...", 
                           bg="#1E293B", fg="#10B981", font=("Segoe UI", 10, "italic"), pady=5)
    summary_box.pack(fill="x", pady=(10, 0))

    # ==========================================
    # LOGIC ĐỒNG BỘ VÀ XỬ LÝ DỮ LIỆU
    # ==========================================
    def render_dtc(active, pending):
        """Cập nhật bảng mã lỗi từ Main_giaodienchinhcopy.py"""
        for item in tree.get_children(): tree.delete(item)
        if not active and not pending:
            tree.insert("", "end", values=("Hệ thống", "Không phát hiện lỗi", "AN TOÀN"))
            return
        for code in pending: tree.insert("", "end", values=(code, "Cần theo dõi thêm", "CẢNH BÁO"))
        for code in active: tree.insert("", "end", values=(code, "Yêu cầu kiểm tra ngay", "NGUY HIỂM"))

    def update_from_payload(payload):
        """Hàm nhận dữ liệu liên tục từ MQTT"""
        car_window.after(0, lambda: _process_and_display(payload))

    def _process_and_display(payload):
        # Cập nhật các ô số cảm biến
        for key, lbl in sensor_labels.items():
            if key in payload:
                raw_val = str(payload[key]).split(' ')[0]
                lbl.config(text=raw_val)
        
        # Chạy phân tích kỹ thuật thông qua engine
        snapshot = get_snapshot()
        result = analyze_obd(snapshot)
        summary_box.config(text=f"PHÂN TÍCH: {result.get('summary', '')}")
        
        # Cập nhật danh sách checklist sửa chữa
        checklist_text.config(state="normal")
        checklist_text.delete("1.0", tk.END)
        for cl in result.get("checklists", []):
            checklist_text.insert(tk.END, f"■ NGUYÊN NHÂN: {cl.get('root_cause')}\n", "header")
            for step in cl.get('checklist', []):
                checklist_text.insert(tk.END, f"  [ ] {step}\n")
            checklist_text.insert(tk.END, "-"*40 + "\n")
        checklist_text.config(state="disabled")

    # ĐĂNG KÝ CÁC PHƯƠNG THỨC ĐỂ APP CHÍNH TRUY CẬP
    car_window.update_from_payload = update_from_payload
    car_window.render_dtc = render_dtc
    car_window.set_obd_connected = lambda status: status_var.set("KẾT NỐI: ĐÃ THIẾT LẬP" if status else "KẾT NỐI: ĐÃ NGẮT")

    # ==========================================
    # FOOTER: THANH ĐIỀU KHIỂN CHỨC NĂNG
    # ==========================================
    footer = tk.Frame(car_window, bg="#1E293B", pady=15)
    footer.pack(fill="x", side="bottom")

    status_var = tk.StringVar(value="KẾT NỐI: ĐANG ĐỢI...")
    tk.Label(footer, textvariable=status_var, fg="#38BDF8", bg="#1E293B", font=("Segoe UI", 10, "bold")).pack(side="left", padx=25)

    btn_opt = {"font": ("Segoe UI", 10, "bold"), "fg": "white", "padx": 20, "pady": 8, "borderwidth": 0, "cursor": "hand2"}

    # Nút 1: Kết nối lại
    tk.Button(footer, text="KẾT NỐI OBD-II", bg="#059669", **btn_opt, 
              command=lambda: [connect_obd(), car_window.set_obd_connected(True)]).pack(side="left", padx=5)
    
    # Nút 2: Quét lỗi thủ công
    tk.Button(footer, text="QUÉT MÃ LỖI", bg="#2563EB", **btn_s, 
              command=lambda: _process_and_display(get_snapshot().get("live", {}))).pack(side="left", padx=5)

    # Nút 3: Thoát
    def close_app():
        root.car_window_ref = None
        car_window.destroy()

    tk.Button(footer, text="QUAY VỀ TIỆN ÍCH", bg="#DC2626", **btn_opt, command=close_app).pack(side="right", padx=25)
    car_window.protocol("WM_DELETE_WINDOW", close_app)

    return car_window