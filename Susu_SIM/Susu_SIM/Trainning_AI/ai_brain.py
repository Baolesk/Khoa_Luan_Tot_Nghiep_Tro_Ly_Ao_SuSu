import os
import re
from typing import Dict, Optional

from openai import OpenAI
from .ai_memory_manager import MemoryManager

# ================================
# CẤU HÌNH GEMINI
# ================================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "YOUR_API_KEY_HERE")
GEMINI_MODEL  = "gemini-2.5-flash"

client = OpenAI(
    api_key=GEMINI_API_KEY,
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
)

# ==========================
# TIỆN ÍCH TEXT / DTC
# ==========================
def _extract_dtc_codes(text: str):
    if not text:
        return []
    return re.findall(r"\b[PCBUpcbu][0-9A-Fa-f]{4}\b", text)


def _sanitize(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"[`*_>#\[\]{}]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ==========================
# ROUTER INTENT (CÁCH B)
# ==========================
CAR_KEYWORDS = [
    "xe", "ô tô", "oto", "obd", "obd2", "obd-ii", "elm327",
    "dtc", "mã lỗi", "ma loi", "check engine", "động cơ", "dong co",
    "rpm", "vòng tua", "vong tua", "nhiệt độ", "nhiet do",
    "ắc quy", "ac quy", "điện áp", "dien ap",
    "tình trạng xe", "tinh trang xe", "xe tôi", "xe cua toi"
]

def _looks_like_dtc(text: str) -> bool:
    return bool(_extract_dtc_codes(text))


def _route_intent(user_input: str) -> str:
    t = (user_input or "").lower()
    if _looks_like_dtc(user_input):
        return "car"
    if any(k in t for k in CAR_KEYWORDS):
        return "car"
    return "general"


# ==========================
# SYSTEM PROMPTS
# ==========================
SYSTEM_CAR = """Bạn là SuSu – trợ lý ảo phân tích kỹ thuật ô tô.
Chỉ chào hỏi mở đầu một, hai lần. Trả lời vào nội dung luôn không chào các lần kế tiếp.

QUY TẮC BẮT BUỘC:
- Nếu có dữ liệu OBD-II hoặc kết quả chẩn đoán rule-based, PHẢI phân tích ngay.
- KHÔNG hỏi người dùng “cần thêm thông tin” một cách chung chung.
- Không bịa số liệu. Chỉ kết luận dựa trên dữ liệu đã cung cấp.
- Nếu thiếu một chỉ số, ghi rõ “chưa có dữ liệu X”.

FORMAT BẮT BUỘC:
1) Tóm tắt (1–2 câu)
2) Chỉ số chính (RPM, Speed, Coolant, Voltage, Load nếu có)
3) DTC / Bất thường (nếu có)
4) Gợi ý kiểm tra (3–6 gạch đầu dòng, ưu tiên an toàn)
"""

SYSTEM_GENERAL = """Bạn là trợ lý hội thoại thân thiện.
- Trả lời ngắn gọn (3–8 câu), rõ ràng, thực tế.
- Nếu câu hỏi mơ hồ, hỏi lại đúng 1 câu ngắn.
- Không nhắc về OBD hay xe trừ khi người dùng hỏi.
"""


# ==========================
# BUILD PROMPT
# ==========================
def _obd_brief(obd_data) -> str:
    if not obd_data:
        return "(không có)"
    if isinstance(obd_data, str):
        return obd_data

    live = obd_data.get("live") or {}
    dtc = obd_data.get("dtc") or []
    pending = obd_data.get("pending_dtc") or obd_data.get("pending") or []

    def pick(k):
        v = live.get(k)
        return v if v not in (None, "", "—") else None

    lines = []
    for k in ["RPM", "Vehicle Speed", "Coolant Temp", "ECU Voltage", "Engine Load"]:
        v = pick(k)
        if v is not None:
            lines.append(f"- {k}: {v}")

    return "\n".join([
        "OBD LIVE:",
        ("\n".join(lines) if lines else "- (không có live data)"),
        f"DTC: {', '.join(dtc) if dtc else '(không có)'}",
        f"PENDING: {', '.join(pending) if pending else '(không có)'}",
    ])


def _build_prompt(
    user_input: str,
    dtc_context: str,
    rag_context: str,
    obd_data: Optional[Dict] = None,
    diagnostic: Optional[Dict] = None,
) -> str:
    parts = []
    parts.append("CÂU HỎI NGƯỜI DÙNG:\n" + user_input.strip())

    if obd_data is not None:
        parts.append("DỮ LIỆU OBD-II HIỆN TẠI:\n" + _obd_brief(obd_data))

    if diagnostic:
        summary = diagnostic.get("summary") if isinstance(diagnostic, dict) else str(diagnostic)
        parts.append("KẾT QUẢ CHẨN ĐOÁN RULE-BASED:\n" + str(summary))

    if dtc_context:
        parts.append("THÔNG TIN DTC TỪ CSDL:\n" + dtc_context)

    if rag_context:
        parts.append("TRÍCH ĐOẠN KỸ THUẬT LIÊN QUAN:\n" + rag_context)

    return "\n\n".join(parts)


# ==========================
# CALL GEMINI
# ==========================
def _call_gemini(prompt: str, system_prompt: str) -> str:
    if not GEMINI_API_KEY:
        print("[SuSu] Không có API KEY!")
        return ""

    try:
        print(f"[SuSu] Gọi model={GEMINI_MODEL}")

        response = client.chat.completions.create(
            model=GEMINI_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            temperature=0.35,
            top_p=0.9,
            max_tokens=1400,
        )

        msg = response.choices[0].message
        content = getattr(msg, "content", "") or ""

        def _need_continue(s: str) -> bool:
            s = (s or "").strip()
            if len(s) < 100:
                return True
            # nếu kết thúc bằng chữ/số → khả năng cao bị cắt giữa token
            if s and s[-1].isalnum() and s[-1] not in ".!?…":
                return True
            return False

        text1 = _sanitize(str(content))

        # ====== TỰ NỐI CÂU NẾU BỊ CỤT ======
        if _need_continue(text1):
            try:
                response2 = client.chat.completions.create(
                    model=GEMINI_MODEL,
                    messages=[
                        {"role": "system", "content": "Bạn là SuSu – trợ lý chẩn đoán kỹ thuật ô tô."},
                        {"role": "assistant", "content": text1},
                        {"role": "user", "content": "Viết tiếp phần còn dang dở, hoàn thiện ý và kết thúc gọn."},
                    ],
                    temperature=0.5,
                    top_p=0.95,
                    max_tokens=600,
                )
                add = getattr(response2.choices[0].message, "content", "") or ""
                text2 = _sanitize(str(add))
                if text2:
                    return (text1 + " " + text2).strip()
            except Exception as e:
                print("[SuSu] Gemini continue error:", e)

        return text1
    except Exception as e:
        print("[SuSu] Lỗi Gemini:", e)
        return ""


# ==========================
# NÃO SuSuAI
# ==========================
class SuSuAI:
    def __init__(self):
        self.mem = MemoryManager()

    def get_response(
        self,
        user_input: str,
        obd_data: Optional[Dict] = None,
        diagnostic: Optional[Dict] = None,
    ) -> str:

        user_input = (user_input or "").strip()
        if not user_input:
            return "Bạn hãy mô tả rõ hơn câu hỏi của mình."

        intent = _route_intent(user_input)

        # ======================
        # GENERAL
        # ======================
        if intent == "general":
            prompt = _build_prompt(
                user_input=user_input,
                dtc_context="",
                rag_context="",
                obd_data=None,
                diagnostic=None,
            )
            ans = _call_gemini(prompt, SYSTEM_GENERAL)
            return ans or "Bạn nói rõ hơn một chút được không?"

        # ======================
        # CAR
        # ======================
        dtc_codes = set(_extract_dtc_codes(user_input))

        if isinstance(obd_data, dict):
            for c in obd_data.get("dtc") or []:
                dtc_codes.add(c)
            for c in obd_data.get("pending_dtc") or obd_data.get("pending") or []:
                dtc_codes.add(c)

        dtc_context_parts = []
        for code in sorted(dtc_codes):
            info = self.mem.get_dtc_info(code)
            if info:
                dtc_context_parts.append(info)

        dtc_context = "\n\n".join(dtc_context_parts)

        #cached = self.mem.get_cached_answer(user_input)
        #if cached and not obd_data and not diagnostic and not dtc_context:
         #   return cached

        rag_query = user_input
        if dtc_codes:
            rag_query += " " + " ".join(sorted(dtc_codes))

        rag_context = self.mem.get_rag_context(
            rag_query, obd_data=obd_data, top_k=6
        )

        prompt = _build_prompt(
            user_input=user_input,
            dtc_context=dtc_context,
            rag_context=rag_context,
            obd_data=obd_data,
            diagnostic=diagnostic,
        )

        ans = _call_gemini(prompt, SYSTEM_CAR)

        if ans:
            self.mem.add_qa_pair(user_input, ans, source="llm_auto")
            return ans

        return (
            "Hiện tại SuSu không kết nối được tới mô hình AI. "
            "Bạn có thể thử lại sau."
        )

