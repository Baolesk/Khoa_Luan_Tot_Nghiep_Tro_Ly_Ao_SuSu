"""
diagnostic_engine.py
=================================
ENGINE CHẨN ĐOÁN KỸ THUẬT CHO SuSu

Thực hiện:
1. Phân tích DTC / Pending DTC (Mode 03 / 07)
2. Phân tích PID realtime (Mode 01)
3. Phát hiện lỗi tiềm ẩn (chưa có DTC)
4. Suy luận nguyên nhân gốc (Root Cause Analysis)
5. Sinh checklist kiểm tra kỹ thuật theo quy trình xưởng

Không dùng AI ngôn ngữ – chỉ logic kỹ thuật
"""

from typing import Dict, List, Any, Optional


# =====================================================
# TIỆN ÍCH CHUYỂN GIÁ TRỊ OBD
# =====================================================
def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        if isinstance(val, (int, float)):
            return float(val)
        s = str(val)
        num = "".join(ch for ch in s if ch.isdigit() or ch in ".-")
        return float(num) if num else None
    except Exception:
        return None


# =====================================================
# BƯỚC 1 – PHÂN TÍCH DTC / PENDING DTC
# =====================================================
def analyze_dtc(dtc: List[str], pending: List[str]) -> List[Dict]:
    issues = []

    if dtc:
        issues.append({
            "type": "DTC",
            "system": "ECU",
            "symptom": f"ECU báo mã lỗi: {', '.join(dtc)}",
            "severity": "Nghiêm trọng",
            "confidence": 0.9,
        })

    if pending:
        issues.append({
            "type": "Pending DTC",
            "system": "ECU",
            "symptom": f"Lỗi tiềm ẩn: {', '.join(pending)}",
            "severity": "Trung bình",
            "confidence": 0.7,
        })

    return issues


# =====================================================
# BƯỚC 2 – PHÂN TÍCH PID REALTIME
# =====================================================
def analyze_pid(live: Dict) -> List[Dict]:
    issues = []

    rpm = _to_float(live.get("RPM"))
    speed = _to_float(live.get("Vehicle Speed"))
    coolant = _to_float(live.get("Coolant Temp"))
    load = _to_float(live.get("Engine Load"))

    if speed == 0 and coolant and coolant > 70:
        if rpm and rpm > 900:
            issues.append({
                "type": "PID",
                "system": "Động cơ",
                "symptom": "Vòng tua không tải cao",
                "confidence": 0.75,
            })

        if rpm and rpm < 650:
            issues.append({
                "type": "PID",
                "system": "Động cơ",
                "symptom": "Vòng tua không tải thấp",
                "confidence": 0.7,
            })

    if coolant and coolant > 105:
        issues.append({
            "type": "PID",
            "system": "Làm mát",
            "symptom": "Động cơ quá nhiệt",
            "confidence": 0.85,
        })

    if speed is not None and speed < 10 and load and load > 80:
        issues.append({
            "type": "PID",
            "system": "Động cơ",
            "symptom": "Tải động cơ cao khi xe đứng yên",
            "confidence": 0.7,
        })

    return issues


# =====================================================
# BƯỚC 3 – PHÁT HIỆN LỖI TIỀM ẨN (KHÔNG CÓ DTC)
# =====================================================
def detect_hidden_faults(live: Dict) -> List[Dict]:
    issues = []

    rpm = _to_float(live.get("RPM"))
    throttle = _to_float(live.get("Throttle Position"))
    load = _to_float(live.get("Engine Load"))

    if throttle and throttle < 5 and load and load > 60:
        issues.append({
            "type": "Hidden Fault",
            "system": "Hệ thống nạp",
            "symptom": "Dấu hiệu hở khí nạp (chưa có DTC)",
            "confidence": 0.6,
        })

    if rpm and rpm < 600:
        issues.append({
            "type": "Hidden Fault",
            "system": "Động cơ",
            "symptom": "Không tải không ổn định",
            "confidence": 0.55,
        })

    return issues


# =====================================================
# BƯỚC 4 – SUY LUẬN NGUYÊN NHÂN GỐC
# =====================================================
def infer_root_cause(dtc: List[str], live: Dict) -> List[Dict]:
    issues = []

    load = _to_float(live.get("Engine Load"))
    throttle = _to_float(live.get("Throttle Position"))
    coolant = _to_float(live.get("Coolant Temp"))

    if "P0171" in dtc and load and load > 70 and throttle and throttle < 25:
        issues.append({
            "type": "Root Cause",
            "dtc": "P0171",
            "system": "Hệ thống nạp",
            "root_cause": "Hở khí nạp sau bướm ga",
            "confidence": 0.85,
        })

    if coolant and coolant > 105:
        issues.append({
            "type": "Root Cause",
            "system": "Làm mát",
            "root_cause": "Hệ thống làm mát hoạt động kém",
            "confidence": 0.9,
        })

    return issues


# =====================================================
# BƯỚC 5 – CHECKLIST KIỂM TRA KỸ THUẬT
# =====================================================
def generate_checklist(issue: Dict) -> Dict:
    system = issue.get("system")
    root = issue.get("root_cause", issue.get("symptom"))

    checklist_map = {
        "Hệ thống nạp": [
            "Kiểm tra ống chân không",
            "Kiểm tra cổ hút và gioăng nạp",
            "Kiểm tra cảm biến MAP/MAF",
        ],
        "Động cơ": [
            "Kiểm tra bugi",
            "Kiểm tra mobin",
            "Kiểm tra kim phun",
        ],
        "Làm mát": [
            "Kiểm tra nước làm mát",
            "Kiểm tra quạt két nước",
            "Kiểm tra van hằng nhiệt",
        ],
    }

    return {
        "system": system,
        "root_cause": root,
        "checklist": checklist_map.get(system, []),
    }


# =====================================================
# HÀM CHÍNH – ENGINE CHẨN ĐOÁN
# =====================================================
def analyze_obd(snapshot: Dict[str, Any]) -> Dict:
    """
    snapshot = {
        "live": {...},
        "dtc": [...],
        "pending_dtc": [...]
    }
    """

    if not snapshot:
        return {
            "summary": "Không có dữ liệu OBD để phân tích.",
            "issues": [],
            "confidence": 0.0,
        }

    live = snapshot.get("live", {})
    dtc = snapshot.get("dtc", [])
    pending = snapshot.get("pending_dtc", [])

    issues = []
    issues.extend(analyze_dtc(dtc, pending))
    issues.extend(analyze_pid(live))
    issues.extend(detect_hidden_faults(live))
    issues.extend(infer_root_cause(dtc, live))

    if not issues:
        return {
            "summary": "Chưa phát hiện bất thường rõ ràng.",
            "issues": [],
            "confidence": 0.4,
        }

    checklists = [
        generate_checklist(i)
        for i in issues
        if i["type"] == "Root Cause"
    ]

    confidence = max(i["confidence"] for i in issues)

    return {
        "summary": "SuSu đã phân tích dữ liệu kỹ thuật từ xe và phát hiện bất thường.",
        "issues": issues,
        "checklists": checklists,
        "confidence": round(confidence, 2),
    }

