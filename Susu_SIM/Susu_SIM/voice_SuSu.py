"""from gtts import gTTS
import io
import pygame

def say_google(text, lang='vi'):
    # Tạo audio trong bộ nhớ
    mp3_fp = io.BytesIO()
    tts = gTTS(text=text, lang=lang)
    tts.write_to_fp(mp3_fp)
    mp3_fp.seek(0)

    # Khởi tạo pygame mixer
    pygame.mixer.init()
    pygame.mixer.music.load(mp3_fp, 'mp3')  # load từ memory
    pygame.mixer.music.play()
    
    # Chờ đến khi phát xong
    while pygame.mixer.music.get_busy():
        pygame.time.Clock().tick(15)
"""
from gtts import gTTS
import io
import pygame

_PYGAME_INIT = False
DEFAULT_SPEED = 1.25
# pydub là optional (nếu thiếu thì vẫn nói bình thường)
try:
    from pydub import AudioSegment
    from pydub.effects import speedup
    _PYDUB_OK = True
except Exception:
    _PYDUB_OK = False


def _init_mixer():
    global _PYGAME_INIT
    if not _PYGAME_INIT:
        pygame.mixer.init()
        _PYGAME_INIT = True


def _play_mp3_bytes(mp3_bytes: io.BytesIO):
    _init_mixer()
    mp3_bytes.seek(0)
    pygame.mixer.music.load(mp3_bytes, "mp3")
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        pygame.time.Clock().tick(15)


def say_google(text, lang="vi", speed=DEFAULT_SPEED):
    """
    Giữ nguyên API say_google để không phải sửa code chỗ khác.
    - Nếu có pydub+ffmpeg: tăng tốc theo speed
    - Nếu không có: phát bình thường
    """
    text = (text or "").strip()
    if not text:
        return

    # 1) gTTS -> mp3 (RAM)
    raw_fp = io.BytesIO()
    gTTS(text=text, lang=lang).write_to_fp(raw_fp)
    raw_fp.seek(0)

    # 2) nếu không có pydub thì phát luôn
    if not _PYDUB_OK or speed is None or float(speed) <= 1.01:
        _play_mp3_bytes(raw_fp)
        return

    # 3) pydub tăng tốc -> mp3 (RAM) -> phát
    try:
        audio = AudioSegment.from_file(raw_fp, format="mp3")
        audio_fast = speedup(audio, playback_speed=float(speed))

        fast_fp = io.BytesIO()
        audio_fast.export(fast_fp, format="mp3")
        fast_fp.seek(0)

        _play_mp3_bytes(fast_fp)
    except Exception as e:
        # Nếu pydub/ffmpeg trục trặc: fallback phát bình thường
        print("[TTS] speedup lỗi, fallback giọng bình thường:", e)
        _play_mp3_bytes(raw_fp)

