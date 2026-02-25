import time
import speech_recognition as sr

def record_voice():
    r = sr.Recognizer()

    # Tắt học động ngưỡng để không phải tính toán liên tục
    r.dynamic_energy_threshold = False

    # Ngưỡng năng lượng: chỉnh thấp/ca o tùy mic & môi trường (100–400 là thường gặp)
    r.energy_threshold = 250

    # Rút ngắn các ngưỡng “nghe ngừng nói” để cắt sớm
    r.pause_threshold = 0.45          # mặc định ~0.8 -> cắt sớm hơn
    r.phrase_threshold = 0.2          # thời gian tối thiểu được coi là đang nói
    r.non_speaking_duration = 0.35    # khoảng lặng tối thiểu trước/sau

    with sr.Microphone(sample_rate=16000) as source:
        # Hiệu chuẩn môi trường nhanh (0.2–0.4s)
        r.adjust_for_ambient_noise(source, duration=0.5)

        print("Đang nghe giọng nói...")
        try:
            # timeout: thời gian chờ bắt đầu nói
            # phrase_time_limit: thời gian nói tối đa cho một câu
            audio = r.listen(source, timeout=8, phrase_time_limit=8)
        except sr.WaitTimeoutError:
            print("Không phát hiện giọng nói.")
            return ""

    t0 = time.time()
    try:
        text = r.recognize_google(audio, language="vi-VN")
        print(f"Bạn nói: {text}  (API {time.time()-t0:.2f}s)")
        return text
    except sr.UnknownValueError:
        print("Không nghe rõ giọng nói")
        return ""
    except sr.RequestError as e:
        print(f"Lỗi dịch vụ: {e}")
        return ""
