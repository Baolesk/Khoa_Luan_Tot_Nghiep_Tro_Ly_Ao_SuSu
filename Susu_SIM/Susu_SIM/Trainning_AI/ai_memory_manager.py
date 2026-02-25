import json
import os
import re
from typing import List, Dict, Optional
import math
import requests

# ============= CẤU HÌNH EMBEDDING (TÙY CHỌN) =============
# Nếu có Ollama embeddings thì dùng, không có thì RAG fallback keyword.
EMBED_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")


def _normalize(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _cosine(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    s = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return s / (nb * na)


class MemoryManager:
    """
    Phiên bản mới cho SuSu:
    - KHÔNG dùng memory.json kiểu Q/A cũ.
    - Quản lý:
        + dtc_db.json: mô tả mã lỗi, nguyên nhân, hướng xử lý.
        + knowledge/*.txt + knowledge.json: các đoạn tài liệu kỹ thuật ô tô (RAG).
    - API:
        + get_dtc_info(code)
        + get_rag_context(query, obd_data)
        + add_dtc_entry(...)
        + add_knowledge_snippet(...)
        + add_qa_pair(...)
    """

    def __init__(self):
        base_dir = os.path.dirname(__file__)  # thư mục Trainning_AI
        self.base_dir = base_dir

        self.dtc_file = os.path.join(base_dir, "dtc_db.json")
        self.knowledge_dir = os.path.join(base_dir, "knowledge")
        self.knowledge_json = os.path.join(base_dir, "knowledge.json")

        self.dtc_db: Dict[str, Dict] = {}
        self.docs: List[Dict] = []  # [{"id": int, "text": str, "embedding": [...]/None}, ...]
        self.qa_index: Dict[str, str] = {}
        self._load_dtc()
        self._load_knowledge()

    # ================== LOAD DTC ==================

    def _load_dtc(self):
        if os.path.exists(self.dtc_file):
            try:
                with open(self.dtc_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                # chuẩn hóa key: "P0300"
                self.dtc_db = {str(k).upper(): v for k, v in raw.items()}
            except Exception as e:
                print(f"[RAG] Lỗi đọc dtc_db.json: {e}")
                self.dtc_db = {}
        else:
            self.dtc_db = {}

    # ================== LOAD KNOWLEDGE ==================

    def _norm_question(self, q: str) -> str:
        if not q:
            return ""
        q = q.lower().strip()
        q = re.sub(r"[?!.]+$", "", q)
        q = re.sub(r"\s+", " ", q)
        return q

    def _load_knowledge(self):
        """
        Nạp:
        - Các đoạn từ file .txt trong thư mục knowledge/
        - Các đoạn từ knowledge.json (các snippet được thêm động)
        """
        self.docs = []
        self.qa_index = {}
        idx = 0

        # 1) Từ file .txt
        if os.path.exists(self.knowledge_dir):
            for name in os.listdir(self.knowledge_dir):
                path = os.path.join(self.knowledge_dir, name)
                if not os.path.isfile(path):
                    continue
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        text = f.read().strip()
                    if not text:
                        continue

                    # cắt đoạn theo khoảng trắng lớn
                    chunks = re.split(r"\n{2,}", text)
                    for ch in chunks:
                        ch = ch.strip()
                        if len(ch) < 40:
                            continue
                        self.docs.append(
                            {
                                "id": idx,
                                "text": ch,
                                "embedding": None,
                            }
                        )
                        idx += 1
                except Exception as e:
                    print(f"[RAG] Lỗi đọc {path}: {e}")

        # 2) Từ knowledge.json
        if os.path.exists(self.knowledge_json):
            try:
                with open(self.knowledge_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        q = (item.get("q") or "").strip()
                        a = (item.get("a") or "").strip()
                        txt = (item.get("text") or "").strip()

                        # Nếu là bản ghi Q/A mới kiểu {"q": "...", "a": "..."}
                        if q and a:
                            norm_q = self._norm_question(q)
                            self.qa_index[norm_q] = a
                            if not txt:
                                txt = f"Hỏi: {q}\nĐáp: {a}"

                        # Hỗ trợ luôn định dạng cũ của /teach: "Hỏi: ...\nĐáp: ..."
                        if (not q) and (not a) and txt:
                            m = re.search(r"Hỏi:\s*(.+?)\nĐáp:\s*(.+)", txt, re.S)
                            if m:
                                q0 = m.group(1).strip()
                                a0 = m.group(2).strip()
                                norm_q = self._norm_question(q0)
                                self.qa_index[norm_q] = a0

                        txt = (txt or "").strip()
                        if len(txt) < 20:
                            continue

                        self.docs.append(
                            {
                                "id": idx,
                                "text": txt,
                                "embedding": None,
                            }
                        )
                        idx += 1
            except Exception as e:
                print(f"[RAG] Lỗi đọc knowledge.json: {e}")

    # ================== PHÂN LOẠI CÂU HỎI (CATEGORY) ==================

    def _classify_qa_category(self, question: str) -> str:
        """
        Đoán câu hỏi thuộc nhóm nào để lưu đúng block comment.
        Trả về đúng chuỗi comment trong knowledge.json.
        """
        qn = self._norm_question(question)

        # 1) Câu hỏi chung về SuSu / hệ thống / đề tài
        susu_kw = [
            "susu",
            "trợ lý",
            "tro ly",
            "đề tài",
            "de tai",
            "mssv",
            "câu lệnh",
            "cau lenh",
            "python",
            "obd-ii",
            "obd ii",
            "hướng dẫn",
            "huong dan",
            "chức năng",
            "chuc nang",
        ]
        for kw in susu_kw:
            if kw in qn:
                return "Câu hỏi chung về SuSu – thông tin hệ thống"

        # 2) Câu hỏi người lái / chủ xe (triệu chứng thực tế)
        driver_kw = [
            "xe ",
            "ô tô",
            "o to",
            "oto",
            "khó nổ",
            "kho no",
            "hụt ga",
            "hut ga",
            "khói đen",
            "khoi den",
            "khói trắng",
            "khoi trang",
            "khói xanh",
            "khoi xanh",
            "tốn xăng",
            "ton xang",
            "rung",
            "giật",
            "giat",
            "đèn check",
            "den check",
            "đèn ắc quy",
            "den ac quy",
            "quạt két nước",
            "quat ket nuoc",
            "smartkey",
            "smart key",
        ]
        for kw in driver_kw:
            if kw in qn:
                return "Câu hỏi người lái - chủ xe"

        # 3) Câu hỏi kỹ thuật viên – chẩn đoán (mã lỗi, đo đạc, OBD, CAN…)
        tech_kw = [
            "p0",
            "p1",
            "u0",
            "u1",
            "dtc",
            "fuel trim",
            "oscilloscope",
            "freeze frame",
            "áp suất",
            "ap suat",
            "rail",
            "can ",
            "obd",
            "kim phun",
            "bobin",
            "bô bin",
            "cam bien",
            "cảm biến",
            "dpf",
            "egr",
        ]
        for kw in tech_kw:
            if kw in qn:
                return "Câu hỏi kỹ thuật viên – chẩn đoán"

        # 4) Mặc định: kiến thức tổng quan / đồ án / giảng viên
        return "Câu hỏi kiến thức tổng quan – đồ án / giảng viên"

    def _insert_qa_with_category(
        self, data: List[Dict], record: Dict, comment_name: str
    ) -> List[Dict]:
        """
        Chèn record Q/A vào đúng block 'comment' trong danh sách data.
        Nếu không tìm thấy block thì tạo block mới ở cuối file.
        Cấu trúc knowledge.json: [ {comment:...}, {qa...}, {qa...}, {comment:...}, ... ]
        """
        idx_comment = None
        for i, item in enumerate(data):
            if isinstance(item, dict) and item.get("comment") == comment_name:
                idx_comment = i
                break

        # Nếu chưa có block => thêm mới ở cuối
        if idx_comment is None:
            data.append({"comment": comment_name})
            data.append(record)
            return data

        # Tìm vị trí chèn: sau tất cả item thuộc block này,
        # dừng lại khi gặp comment kế tiếp.
        insert_idx = idx_comment + 1
        while insert_idx < len(data) and (
            not isinstance(data[insert_idx], dict)
            or "comment" not in data[insert_idx]
        ):
            insert_idx += 1

        data.insert(insert_idx, record)
        return data

    # ================== EMBEDDINGS (TÙY CHỌN) ==================

    def _embed(self, text: str):
        """
        Lấy embedding từ Ollama.
        Nếu lỗi → None (sẽ fallback keyword).
        """
        try:
            payload = {"model": EMBED_MODEL, "prompt": text}
            r = requests.post(
                f"{EMBED_HOST}/api/embeddings", json=payload, timeout=10
            )
            r.raise_for_status()
            data = r.json()
            return data.get("embedding")
        except Exception:
            return None

    def _get_doc_embedding(self, doc):
        if doc["embedding"] is not None:
            return doc["embedding"]
        emb = self._embed(doc["text"])
        doc["embedding"] = emb
        return emb

    # ================== DTC API ==================

    def get_dtc_info(self, code: str) -> Optional[str]:
        if not code:
            return None
        key = code.strip().upper()
        info = self.dtc_db.get(key)
        if not info:
            return None

        mo_ta = info.get("mo_ta", "")
        nguyen = info.get("nguyen_nhan", "")
        xu_ly = info.get("huong_xu_ly", "")

        parts = [f"Mã lỗi {key}: {mo_ta}"]
        if nguyen:
            parts.append(f"Nguyên nhân khả dĩ: {nguyen}")
        if xu_ly:
            parts.append(f"Hướng kiểm tra/sửa chữa gợi ý: {xu_ly}")
        return " ".join(parts)

    def add_dtc_entry(
        self,
        code: str,
        mo_ta: str,
        nguyen_nhan: str = "",
        huong_xu_ly: str = "",
    ):
        code = (code or "").strip().upper()
        if not code or not mo_ta:
            return
        self.dtc_db[code] = {
            "mo_ta": mo_ta.strip(),
            "nguyen_nhan": nguyen_nhan.strip(),
            "huong_xu_ly": huong_xu_ly.strip(),
        }
        try:
            with open(self.dtc_file, "w", encoding="utf-8") as f:
                json.dump(self.dtc_db, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[RAG] Lỗi ghi dtc_db.json: {e}")

    # ================== KNOWLEDGE API ==================

    def add_knowledge_snippet(self, text: str, source: str = "user"):
        """
        Thêm kiến thức kỹ thuật (ví dụ từ /teach) vào knowledge.json.
        Sau đó reload docs để dùng ngay cho RAG.
        Các snippet này coi như thuộc nhóm "Tổng quan đề tài".
        """
        txt = (text or "").strip()
        if not txt:
            return

        data = []
        if os.path.exists(self.knowledge_json):
            try:
                with open(self.knowledge_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = []

        if not isinstance(data, list):
            data = []

        record = {"source": source, "text": txt}

        # Chèn sau comment "Tổng quan đề tài" nếu có, nếu không thì append
        comment_name = "Tổng quan đề tài"
        data = self._insert_qa_with_category(data, record, comment_name)

        try:
            with open(self.knowledge_json, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[RAG] Lỗi ghi knowledge.json: {e}")

        self._load_knowledge()

    def get_cached_answer(self, question: str) -> Optional[str]:
        """
        Trả về câu trả lời nếu câu hỏi đã từng được lưu trong knowledge.json.
        """
        if not question:
            return None
        norm_q = self._norm_question(question)
        return self.qa_index.get(norm_q)

    def add_qa_pair(self, question: str, answer: str, source: str = "llm_auto"):
        """
        Lưu một cặp Q/A vào knowledge.json rồi reload lại RAG.
        TỰ ĐỘNG phân loại vào đúng nhóm comment.
        Dùng cho câu trả lời lấy từ API (Gemini / Ollama).
        """
        q = (question or "").strip()
        a = (answer or "").strip()
        if not q or not a:
            return

        # Đọc dữ liệu hiện tại
        data: List[Dict] = []
        if os.path.exists(self.knowledge_json):
            try:
                with open(self.knowledge_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = []

        if not isinstance(data, list):
            data = []

        record = {"source": source, "q": q, "a": a}

        # Phân loại và chèn vào đúng block comment
        try:
            category = self._classify_qa_category(q)
            data = self._insert_qa_with_category(data, record, category)
        except Exception as e:
            print(f"[RAG] Lỗi phân loại QA: {e}")
            data.append(record)

        # Ghi lại file
        try:
            with open(self.knowledge_json, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[RAG] Lỗi ghi knowledge.json (QA): {e}")

        # load lại để cập nhật docs + qa_index
        self._load_knowledge()

    # ================== RAG CONTEXT ==================

    def get_rag_context(
        self, query: str, obd_data: Optional[Dict] = None, top_k: int = 6
    ) -> str:
        """
        Tạo context cho LLM:
        - Thông số OBD hiện tại (nếu có).
        - Một số trích đoạn tài liệu liên quan nhất.
        """
        pieces: List[str] = []

        # 1) Thêm dữ liệu OBD
        if obd_data:
            lines = [f"{k}: {v}" for k, v in obd_data.items()]
            if lines:
                pieces.append("Dữ liệu OBD hiện tại:\n" + "\n".join(lines))

        # 2) Nếu không có docs → trả về chỉ OBD
        if not self.docs:
            return "\n\n".join(pieces)

        # 3) Tính điểm liên quan
        q_emb = self._embed(query)
        scored: List = []

        if q_emb:
            # Dùng cosine similarity
            for d in self.docs:
                d_emb = self._get_doc_embedding(d)
                if not d_emb:
                    continue
                s = _cosine(q_emb, d_emb)
                if s > 0:
                    scored.append((s, d["text"]))
        else:
            # Fallback keyword
            q_norm = _normalize(query)
            if q_norm:
                for d in self.docs:
                    text_norm = _normalize(d["text"])
                    cnt = 0
                    for w in q_norm.split():
                        if w in text_norm:
                            cnt += 1
                    if cnt > 0:
                        scored.append((cnt, d["text"]))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = [t for _, t in scored[:top_k]]

        if top:
            pieces.append(
                "Một số trích đoạn kỹ thuật liên quan:\n" + "\n---\n".join(top)
            )

        return "\n\n".join(pieces)
