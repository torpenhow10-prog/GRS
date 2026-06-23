# =============================================================================
# GRS — Government Routing System (MOEF AI Premium UI)
# 실행: poetry run streamlit run GRS.py --server.port 8502
# =============================================================================

from __future__ import annotations

import csv
import html as html_mod
import io
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

import streamlit as st
from openai import OpenAI
from PyPDF2 import PdfReader

APP_DIR = Path(__file__).resolve().parent
_CSV_DIR_LOCAL = APP_DIR / "csv"
_CSV_DIR_SIBLING = APP_DIR.parent / "캡스톤" / "csv"
CSV_DIR = _CSV_DIR_LOCAL if _CSV_DIR_LOCAL.is_dir() else _CSV_DIR_SIBLING
CSV_PATH = CSV_DIR / "소관분류본_ai 학습용.CSV"
JIKJE_PDF_PATH = CSV_DIR / "재정경제부 직제(대통령령)(제35947호)(20260102).pdf"

MAX_UPLOAD_PDF_PAGES = 9999
MAX_JIKJE_PDF_PAGES = 12
MAX_JIKJE_CHARS = 14_000
VECTOR_STORE_NAME = "GRS_재경부_참고자료"

DEFAULT_SILGUK = [
    "세제실", "경제정책국", "국고실", "공공정책국", "국제금융국",
    "대외경제국", "경제구조개혁국", "민생경제국", "혁신성장실", "공급망단",
]

# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------
WIDGET_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&family=Public+Sans:wght@400;500;600&display=swap');

section[data-testid="stSidebar"] {
    background: linear-gradient(135deg, #001e40, #003366) !important;
    color: white !important;
    min-width: 280px !important;
    max-width: 280px !important;
}
section[data-testid="stSidebar"] * {
    color: white !important;
}
section[data-testid="stSidebar"] hr {
    border-color: rgba(255,255,255,0.1) !important;
}
section[data-testid="stSidebar"] [data-testid="stFileUploader"] {
    background: rgba(255,255,255,0.06);
    border-radius: 12px;
    padding: 0.8rem;
}
section[data-testid="stSidebar"] button[kind="primary"] {
    background: rgba(167,200,255,0.15) !important;
    border: 1px solid rgba(167,200,255,0.3) !important;
    color: white !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    width: 100% !important;
}
section[data-testid="stSidebar"] button[kind="primary"]:hover {
    background: rgba(167,200,255,0.25) !important;
}
section[data-testid="stSidebar"] button[kind="secondary"] {
    background: transparent !important;
    border: 1px solid rgba(255,255,255,0.15) !important;
    color: rgba(255,255,255,0.7) !important;
    border-radius: 10px !important;
    width: 100% !important;
}

.main .block-container {
    max-width: 1100px;
    padding-top: 2rem;
    font-family: 'Public Sans', sans-serif;
}
</style>
"""

# ---------------------------------------------------------------------------
# Organization chart data (from mofe.go.kr)
# ---------------------------------------------------------------------------
ORG_DATA: dict[str, dict] = {
    "부총리": {
        "_direct": ["대변인 (홍보담당관)", "감사관 (감사담당관)", "입법심의관", "전략기획관", "장관정책보좌관"],
    },
    "제1차관": {
        "_direct": ["인사과", "운영지원과"],
        "경제정책국 (차관보)": {
            "거시경제심의관": ["종합정책과", "경제분석과", "자금시장정책과", "자금시장분석과", "부동산시장과", "재정기획과"],
        },
        "민생경제국": ["민생경제총괄과", "물가정책과", "인력정책과", "복지경제과"],
        "경제구조개혁국": ["경제구조개혁총괄과", "경제구조분석과", "노동시장경제과", "연금보건경제과", "청년정책과"],
        "혁신성장실": {
            "정책조정관": ["정책조정총괄과", "산업경제과", "서비스경제과", "지역경제정책과", "기업환경과", "녹색전환경제과"],
            "전략경제정책관": ["전략경제총괄과", "전략경제분석과", "전략투자지원과", "전략수출지원과", "인공지능경제과"],
        },
        "세제실": {
            "조세총괄정책관": ["조세정책과", "조세특례제도과", "조세추계과", "조세분석과"],
            "소득법인세정책관": ["소득세제과", "법인세제과", "금융세제과"],
            "재산소비세정책관": ["재산세제과", "부가가치세제과", "환경에너지세제과"],
            "국제조세정책관": ["국제조세제도과", "신국제조세규범과"],
            "관세정책관": ["관세제도과", "산업관세과", "관세협력과", "자유무역협정관세이행과"],
        },
        "초혁신경제추진단": ["기획총괄과", "미래산업과", "글로벌전략과"],
        "조세개혁추진단": ["총괄기획팀", "보유세개편팀"],
        "원스톱수출수주지원단": ["수출총괄팀", "수주인프라지원팀", "금융재정지원팀", "서비스수출지원팀"],
    },
    "제2차관": {
        "_direct": ["경제공급망기획관 (공급망정책담당관 · 공급망대응담당관)"],
        "기획조정실": {
            "정책기획관": ["기획재정담당관", "혁신정책담당관", "규제개혁법무담당관", "정보화담당관"],
            "비상안전기획관": ["비상안전기획팀"],
        },
        "국고실": {
            "국고정책관": ["국고총괄과", "국채정책과", "국채시장과", "출자관리과", "회계결산과"],
            "국유재산정책관": ["국유재산정책과", "국유재산개발과", "국유재산조정과", "국유재산협력과"],
            "조달계약정책관": ["조달정책과", "계약정책과", "계약분쟁심사과"],
        },
        "국제경제관리관": {
            "국제금융국 (국제금융심의관)": ["국제금융과", "외화자금과", "외환제도과", "외환분석과", "금융협력과", "다자금융과"],
            "대외경제국 (대외경제심의관)": ["대외경제총괄과", "국제경제과", "통상정책과", "신통상분석과", "경제협력과", "남북경제과"],
            "개발금융국": ["개발금융총괄과", "국제기구과", "개발전략과", "개발사업협력과", "개발정책협력과", "녹색기후기획과"],
        },
        "공공정책국": {
            "공공혁신심의관": ["공공정책총괄과", "공공제도기획과", "재무경영과", "평가분석과", "인재경영과", "공공윤리정책과", "공공혁신기획과", "경영관리과"],
        },
    },
}

# ---------------------------------------------------------------------------
# Deadline sample data
# ---------------------------------------------------------------------------
DEADLINE_DATA = [
    {
        "title": "OECD 한국경제검토보고서 회람",
        "requested": "2026-03-10",
        "sent": "2026-03-11",
        "deadline": "2026-03-28",
        "targets": ["경제정책국", "대외경제국", "혁신성장실", "세제실"],
        "pending": ["세제실"],
    },
    {
        "title": "박홍근의원 의정요구자료 (국가채무 관련)",
        "requested": "2026-03-14",
        "sent": "2026-03-14",
        "deadline": "2026-03-25",
        "targets": ["국고실", "경제정책국"],
        "pending": [],
    },
    {
        "title": "중기부 벤처창업지원대책 회람",
        "requested": "2026-03-18",
        "sent": "2026-03-19",
        "deadline": "2026-04-01",
        "targets": ["혁신성장실", "세제실", "민생경제국"],
        "pending": ["혁신성장실", "민생경제국"],
    },
    {
        "title": "2026 상반기 경제성장전략 보고서",
        "requested": "2026-03-20",
        "sent": "2026-03-21",
        "deadline": "2026-04-04",
        "targets": ["경제정책국", "혁신성장실", "경제구조개혁국", "국제금융국", "대외경제국"],
        "pending": ["경제정책국", "혁신성장실", "경제구조개혁국", "국제금융국"],
    },
    {
        "title": "관세청 FTA 이행 실태 점검 결과 검토",
        "requested": "2026-03-21",
        "sent": "2026-03-22",
        "deadline": "2026-04-07",
        "targets": ["세제실", "대외경제국"],
        "pending": ["세제실", "대외경제국"],
    },
    {
        "title": "국유재산 활용 실태 조사 보고",
        "requested": "2026-03-22",
        "sent": "2026-03-23",
        "deadline": "2026-04-10",
        "targets": ["국고실", "공공정책국"],
        "pending": ["국고실", "공공정책국"],
    },
    {
        "title": "디지털 자산 과세 체계 정비 방안",
        "requested": "2026-03-24",
        "sent": "2026-03-25",
        "deadline": "2026-04-14",
        "targets": ["세제실", "국제금융국", "혁신성장실"],
        "pending": ["세제실", "국제금융국", "혁신성장실"],
    },
]

# ---------------------------------------------------------------------------
# Backend helpers
# ---------------------------------------------------------------------------


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        rows: list[dict[str, str]] = []
        f = io.StringIO(text)
        reader = csv.DictReader(f)
        try:
            for row in reader:
                rows.append(row)
        except UnicodeDecodeError:
            continue
        if rows or reader.fieldnames:
            return rows
    raise UnicodeDecodeError("csv", b"", 0, 1, "지원 인코딩으로 읽을 수 없습니다.")


def load_classification_csv(path: Path) -> tuple[str, list[str]]:
    if not path.is_file():
        return "", list(DEFAULT_SILGUK)
    try:
        raw_rows = _read_csv_rows(path)
    except UnicodeDecodeError:
        return "", list(DEFAULT_SILGUK)
    rows = []
    for row in raw_rows:
        c = (row.get("주요 내용") or "").strip()
        d = (row.get("소관실국") or "").strip()
        if c and d:
            rows.append({"주요 내용": c, "소관실국": d})
    depts = sorted({r["소관실국"] for r in rows}) or list(DEFAULT_SILGUK)
    lines = ["[소관분류 학습 예시]"]
    for r in rows:
        lines.append(f"- 내용: {r['주요 내용']}\n  → 소관실국: {r['소관실국']}")
    body = "\n".join(lines)
    if len(body) > 18_000:
        body = body[:18_000] + "\n…(이하 생략)"
    return body, depts


def extract_pdf_text_bytes(fb: bytes, mp: int, mc: int | None = None) -> str:
    reader = PdfReader(io.BytesIO(fb))
    n = min(len(reader.pages), mp)
    parts, total = [], 0
    for i in range(n):
        t = reader.pages[i].extract_text() or ""
        parts.append(t)
        total += len(t)
        if mc and total >= mc:
            break
    text = "\n\n".join(parts)
    if mc and len(text) > mc:
        text = text[:mc] + "\n\n…(길이 제한으로 이하 생략)"
    return text


def load_jikje_reference_text() -> str:
    if not JIKJE_PDF_PATH.is_file():
        return "(직제 PDF 없음)"
    raw = JIKJE_PDF_PATH.read_bytes()
    text = extract_pdf_text_bytes(raw, MAX_JIKJE_PDF_PAGES, MAX_JIKJE_CHARS)
    return f"[재정경제부 직제(대통령령) 발췌]\n{text}"


def parse_model_json_array(content: str) -> list[dict]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if m:
        data = json.loads(m.group())
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    data = json.loads(text)
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return list(v)
    return []


def _get_or_create_vector_store(client: OpenAI) -> tuple[str, list[str]]:
    logs: list[str] = []
    for vs in client.vector_stores.list(limit=100).data:
        if vs.name == VECTOR_STORE_NAME:
            logs.append(f"기존 Vector Store 재사용: {vs.id}")
            return vs.id, logs
    vs = client.vector_stores.create(name=VECTOR_STORE_NAME)
    logs.append(f"Vector Store 생성: {vs.id}")
    fids = []
    for f in client.files.list(limit=100):
        fids.append(f.id)
        logs.append(f"파일 발견: {f.filename} ({f.purpose})")
    if not fids:
        return vs.id, logs
    ok = 0
    for fid in fids:
        try:
            client.vector_stores.files.create(vector_store_id=vs.id, file_id=fid)
            ok += 1
        except Exception as e:
            logs.append(f"연결 실패 ({fid}): {e}")
    logs.append(f"{ok}/{len(fids)}개 파일 연결")
    deadline = time.time() + 120
    while time.time() < deadline:
        s = client.vector_stores.retrieve(vs.id)
        if s.file_counts.in_progress == 0:
            logs.append(f"인덱싱 완료 (completed={s.file_counts.completed})")
            break
        time.sleep(2)
    return vs.id, logs


def build_system_prompt(csv_block: str, dept_list: list[str], jikje_block: str) -> str:
    dl = ", ".join(dept_list)
    return f"""너는 재정경제부 총괄 사무관이야.
아래 [직제·조직 참고]와 [소관분류 학습 예시], 그리고 file_search 도구로 검색한 참고 자료를
종합해서 보고서 텍스트에서 검토·조치·협조가 필요한 문장을 골라 내.
소관부서는 반드시 다음 실국·단 중 하나: {dl}

[직제·조직 참고]
{jikje_block}

{csv_block}

출력 규칙:
- JSON 배열만. 다른 설명·서문·코드펜스 금지.
- 각 원소 키 세 개: "발췌문장", "소관부서", "분류사유"
- 예: [{{ "발췌문장": "…", "소관부서": "세제실", "분류사유": "…" }}]
"""


def resolve_api_key() -> str | None:
    try:
        if "OPENAI_API_KEY" in st.secrets:
            k = str(st.secrets["OPENAI_API_KEY"]).strip()
            if k:
                return k
    except Exception:
        pass
    return (os.environ.get("OPENAI_API_KEY") or "").strip() or None


def run_analysis(client: OpenAI, doc: str, prompt: str, vs_id: str | None) -> str:
    tools = []
    if vs_id:
        tools.append({"type": "file_search", "vector_store_ids": [vs_id]})
    resp = client.responses.create(
        model="gpt-4o-mini",
        instructions=prompt,
        input="다음은 재정경제부 종합보고서에서 추출한 텍스트다. "
        "file_search 도구로 참고 자료를 검색한 뒤, 지시에 따라 JSON 배열만 출력해.\n\n---\n"
        + doc,
        tools=tools or None,
        temperature=0.2,
    )
    for b in resp.output:
        if getattr(b, "type", None) == "message":
            for p in b.content:
                if getattr(p, "type", None) == "output_text":
                    return p.text.strip()
    return ""


def generate_notice_drafts(items: list[dict], filename: str) -> list[dict[str, str]]:
    title_name = filename.rsplit(".", 1)[0] if "." in filename else filename
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in items:
        dept = str(row.get("소관부서", row.get("소관실국", "미정"))).strip()
        grouped[dept].append(row)
    drafts: list[dict[str, str]] = []
    for dept, rows in sorted(grouped.items()):
        content_lines = []
        for i, r in enumerate(rows, 1):
            q = r.get("발췌문장", "")
            reason = r.get("분류사유", "")
            content_lines.append(f"  {i}. {q}")
            if reason:
                content_lines.append(f"     → 사유: {reason}")
        body = (
            f"제목: [{title_name}] 검토 요청\n\n"
            f"안녕하세요, 재정경제부 기획재정담당관실 김사무관입니다.\n\n"
            f"'{dept}' 소관 사항으로 다음과 같은 내용이 있어 검토 요청 드립니다.\n\n"
            + "\n".join(content_lines)
            + "\n\n감사합니다.\n김사무관 올림."
        )
        drafts.append({"dept": dept, "body": body})
    return drafts


# ---------------------------------------------------------------------------
# UI — Analysis cards
# ---------------------------------------------------------------------------


def render_analysis_cards(items: list[dict]) -> None:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in items:
        dept = str(row.get("소관부서", row.get("소관실국", "미정"))).strip()
        grouped[dept].append(row)
    sorted_depts = sorted(grouped.items(), key=lambda x: -len(x[1]))
    esc = html_mod.escape
    for dept, rows in sorted_depts:
        badge_text = f"{len(rows)}건"
        quotes_html = ""
        for r in rows:
            q = esc(str(r.get("발췌문장", "")))
            reason = esc(str(r.get("분류사유", "")))
            quotes_html += (
                f'<div style="font-size:0.95rem;color:#191c1e;line-height:1.6;'
                f'margin:0.8rem 0 0 0;">"{q}"</div>'
                f'<div style="background:#f2f4f6;padding:1rem 1.2rem;'
                f'border-radius:8px;margin-top:0.6rem;">'
                f'<div style="font-size:0.82rem;font-weight:600;color:#001e40;'
                f'margin-bottom:0.3rem;">분류사유</div>'
                f'<p style="font-size:0.88rem;color:#43474f;line-height:1.65;'
                f'margin:0;">{reason}</p></div>'
            )
        st.html(
            f'<div style="background:#ffffff;border-radius:12px;padding:1.8rem;'
            f'box-shadow:0 20px 40px rgba(0,30,64,0.06);'
            f'border:1px solid rgba(195,198,209,0.15);margin-bottom:1.2rem;'
            f'font-family:Public Sans,sans-serif;">'
            f'<span style="display:inline-block;padding:4px 12px;font-size:0.65rem;'
            f'font-weight:700;text-transform:uppercase;letter-spacing:0.1em;'
            f'border-radius:4px;background:#001e40;color:#ffffff;">'
            f'{badge_text}</span>'
            f'<div style="font-family:Manrope,sans-serif;font-weight:800;'
            f'font-size:1.6rem;color:#001e40;margin:1rem 0 0.3rem 0;">'
            f'{esc(dept)}</div>'
            f'{quotes_html}</div>'
        )


def render_notice_cards(drafts: list[dict[str, str]]) -> None:
    esc = html_mod.escape
    btn_primary = (
        "display:inline-block;padding:8px 20px;font-size:0.82rem;"
        "font-weight:700;color:#ffffff;background:#001e40;"
        "border:none;border-radius:8px;cursor:pointer;margin-right:8px;"
    )
    btn_secondary = (
        "display:inline-block;padding:8px 20px;font-size:0.82rem;"
        "font-weight:700;color:#001e40;background:#ffffff;"
        "border:1px solid rgba(0,30,64,0.2);border-radius:8px;cursor:pointer;"
    )
    for d in drafts:
        st.html(
            f'<div style="background:#e8f0fe;border-left:4px solid #003366;'
            f'border-radius:8px;padding:1.5rem 1.6rem;margin-bottom:1rem;'
            f'box-shadow:0 4px 12px rgba(0,30,64,0.04);'
            f'font-family:Public Sans,sans-serif;">'
            f'<div style="white-space:pre-wrap;font-size:0.92rem;line-height:1.65;'
            f'color:#191c1e;margin-bottom:1.2rem;">{esc(d["body"])}</div>'
            f'<div style="display:flex;gap:8px;padding-top:0.8rem;'
            f'border-top:1px solid rgba(0,30,64,0.08);">'
            f'<button style="{btn_primary}" onclick="return false;">바로 전송</button>'
            f'<button style="{btn_secondary}" onclick="return false;">수정 후 전송</button>'
            f'</div></div>'
        )


# ---------------------------------------------------------------------------
# UI — Organization chart page
# ---------------------------------------------------------------------------

def _render_org_branch(data, depth: int = 0) -> str:
    esc = html_mod.escape
    html_parts: list[str] = []
    indent = depth * 24

    if isinstance(data, dict):
        for key, val in data.items():
            if key == "_direct":
                for item in val:
                    html_parts.append(
                        f'<div style="margin-left:{indent}px;padding:6px 14px;'
                        f'font-size:0.85rem;color:#43474f;">'
                        f'<span style="color:#c3c6d1;margin-right:6px;">├</span>{esc(item)}</div>'
                    )
                continue

            is_top = depth == 0
            bg = "#001e40" if is_top else ("#003366" if depth == 1 else "#f2f4f6")
            color = "#ffffff" if depth <= 1 else "#001e40"
            fw = "800" if is_top else ("700" if depth == 1 else "600")
            fs = "1.1rem" if is_top else ("0.92rem" if depth == 1 else "0.85rem")
            radius = "10px" if depth <= 1 else "8px"
            shadow = "0 8px 24px rgba(0,30,64,0.10)" if depth <= 1 else "none"
            mt = "1.2rem" if is_top else ("0.8rem" if depth == 1 else "0.5rem")
            mb = "0.3rem"
            pad = "10px 18px" if depth <= 1 else "8px 14px"

            html_parts.append(
                f'<div style="margin-left:{indent}px;margin-top:{mt};margin-bottom:{mb};'
                f'background:{bg};color:{color};font-weight:{fw};font-size:{fs};'
                f'padding:{pad};border-radius:{radius};box-shadow:{shadow};'
                f'font-family:Manrope,sans-serif;display:inline-block;">'
                f'{esc(key)}</div>'
            )
            html_parts.append(_render_org_branch(val, depth + 1))

    elif isinstance(data, list):
        for item in data:
            html_parts.append(
                f'<div style="margin-left:{indent}px;padding:5px 14px;'
                f'font-size:0.83rem;color:#43474f;line-height:1.6;">'
                f'<span style="color:#c3c6d1;margin-right:6px;">├</span>{esc(item)}</div>'
            )

    return "".join(html_parts)


def page_org_chart() -> None:
    st.html(
        '<div style="display:flex;justify-content:space-between;align-items:center;'
        'padding:0.5rem 0 1.5rem 0;border-bottom:1px solid rgba(195,198,209,0.3);'
        'margin-bottom:1.5rem;">'
        '<h1 style="font-family:Manrope,sans-serif;font-weight:800;font-size:1.35rem;'
        'color:#001e40;text-transform:uppercase;letter-spacing:-0.02em;margin:0;">'
        '🏛️ 재정경제부 조직도</h1></div>'
    )

    st.html(
        '<div style="font-size:0.82rem;color:#505f78;margin-bottom:1.5rem;line-height:1.6;">'
        '출처: <a href="https://www.mofe.go.kr/mi/orgnzt/org.do?menuNo=9040100" '
        'target="_blank" style="color:#3a5f94;text-decoration:underline;">'
        'mofe.go.kr 조직도</a></div>'
    )

    org_html = (
        '<div style="background:#ffffff;border-radius:12px;padding:2rem;'
        'box-shadow:0 20px 40px rgba(0,30,64,0.06);'
        'border:1px solid rgba(195,198,209,0.15);font-family:Public Sans,sans-serif;">'
        + _render_org_branch(ORG_DATA)
        + '</div>'
    )
    st.html(org_html)


# ---------------------------------------------------------------------------
# UI — Deadline dashboard helpers
# ---------------------------------------------------------------------------


def _build_progress_row(item: dict, today: str) -> str:
    esc = html_mod.escape
    total = len(item["targets"])
    done = total - len(item["pending"])
    pct = int(done / total * 100) if total else 0

    is_overdue = item["deadline"] < today and item["pending"]
    bar_color = "#ba1a1a" if is_overdue else ("#2e7d32" if pct == 100 else "#003366")
    label_color = "#ba1a1a" if is_overdue else "#001e40"

    short = esc(item["title"][:32] + ("…" if len(item["title"]) > 32 else ""))

    return (
        f'<div style="margin-bottom:0.9rem;">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;'
        f'margin-bottom:4px;">'
        f'<span style="font-size:0.82rem;font-weight:600;color:{label_color};">{short}</span>'
        f'<span style="font-size:0.75rem;color:#505f78;">{done}/{total} 회신 · {pct}%</span>'
        f'</div>'
        f'<div style="background:#e6e8ea;border-radius:6px;height:10px;overflow:hidden;">'
        f'<div style="width:{pct}%;height:100%;background:{bar_color};'
        f'border-radius:6px;transition:width 0.3s;"></div></div></div>'
    )


def _build_dept_stats() -> dict[str, dict[str, int]]:
    stats: dict[str, dict[str, int]] = {}
    for item in DEADLINE_DATA:
        for t in item["targets"]:
            if t not in stats:
                stats[t] = {"total": 0, "done": 0, "pending": 0}
            stats[t]["total"] += 1
            if t in item["pending"]:
                stats[t]["pending"] += 1
            else:
                stats[t]["done"] += 1
    return stats


# ---------------------------------------------------------------------------
# UI — Deadline dashboard page
# ---------------------------------------------------------------------------


def page_deadline() -> None:
    st.html(
        '<div style="display:flex;justify-content:space-between;align-items:center;'
        'padding:0.5rem 0 1.5rem 0;border-bottom:1px solid rgba(195,198,209,0.3);'
        'margin-bottom:1.5rem;">'
        '<h1 style="font-family:Manrope,sans-serif;font-weight:800;font-size:1.35rem;'
        'color:#001e40;text-transform:uppercase;letter-spacing:-0.02em;margin:0;">'
        '⏰ 데드라인 현황</h1></div>'
    )

    today = "2026-03-26"
    esc = html_mod.escape

    overdue_count = sum(1 for d in DEADLINE_DATA if d["deadline"] < today and d["pending"])
    active_count = sum(1 for d in DEADLINE_DATA if d["pending"])
    done_count = sum(1 for d in DEADLINE_DATA if not d["pending"])

    st.html(
        f'<div style="display:flex;gap:1rem;margin-bottom:1.5rem;">'
        f'<div style="background:#fff0f0;padding:1rem 1.5rem;border-radius:12px;'
        f'flex:1;text-align:center;border:1px solid rgba(186,26,26,0.1);">'
        f'<div style="font-size:1.8rem;font-weight:800;color:#ba1a1a;'
        f'font-family:Manrope,sans-serif;">{overdue_count}</div>'
        f'<div style="font-size:0.75rem;color:#93000a;">마감 초과</div></div>'
        f'<div style="background:#fff8e1;padding:1rem 1.5rem;border-radius:12px;'
        f'flex:1;text-align:center;border:1px solid rgba(115,92,0,0.1);">'
        f'<div style="font-size:1.8rem;font-weight:800;color:#735c00;'
        f'font-family:Manrope,sans-serif;">{active_count}</div>'
        f'<div style="font-size:0.75rem;color:#574500;">진행 중</div></div>'
        f'<div style="background:#e8f5e9;padding:1rem 1.5rem;border-radius:12px;'
        f'flex:1;text-align:center;border:1px solid rgba(0,100,0,0.1);">'
        f'<div style="font-size:1.8rem;font-weight:800;color:#2e7d32;'
        f'font-family:Manrope,sans-serif;">{done_count}</div>'
        f'<div style="font-size:0.75rem;color:#1b5e20;">완료</div></div></div>'
    )

    # ── Progress bar chart ──
    st.html(
        '<div style="background:#ffffff;border-radius:12px;padding:1.5rem 1.8rem;'
        'box-shadow:0 8px 24px rgba(0,30,64,0.05);'
        'border:1px solid rgba(195,198,209,0.12);margin-bottom:1.5rem;'
        'font-family:Public Sans,sans-serif;">'
        '<div style="font-family:Manrope,sans-serif;font-weight:700;font-size:1rem;'
        'color:#001e40;margin-bottom:1.2rem;">업무별 회신 진행률</div>'
        + "".join(_build_progress_row(item, today) for item in DEADLINE_DATA)
        + '</div>'
    )

    # ── Department heatmap table ──
    dept_stats = _build_dept_stats()
    all_depts = sorted(dept_stats.keys())
    header_cells = "".join(
        f'<th style="padding:8px 6px;font-size:0.68rem;font-weight:600;color:#505f78;'
        f'text-align:center;border-bottom:2px solid #e0e3e5;white-space:nowrap;'
        f'writing-mode:vertical-rl;height:90px;">'
        f'{html_mod.escape(d)}</th>' for d in all_depts
    )
    body_rows = ""
    for item in DEADLINE_DATA:
        short = html_mod.escape(item["title"][:28] + ("…" if len(item["title"]) > 28 else ""))
        is_overdue = item["deadline"] < today and item["pending"]
        name_color = "#ba1a1a" if is_overdue else "#001e40"
        cells = ""
        for d in all_depts:
            if d in item["pending"]:
                cells += ('<td style="padding:6px;text-align:center;">'
                          '<span style="display:inline-block;width:22px;height:22px;'
                          'border-radius:4px;background:#ffcdd2;color:#ba1a1a;'
                          'font-size:0.7rem;line-height:22px;font-weight:700;">✕</span></td>')
            elif d in item["targets"]:
                cells += ('<td style="padding:6px;text-align:center;">'
                          '<span style="display:inline-block;width:22px;height:22px;'
                          'border-radius:4px;background:#c8e6c9;color:#2e7d32;'
                          'font-size:0.7rem;line-height:22px;font-weight:700;">✓</span></td>')
            else:
                cells += ('<td style="padding:6px;text-align:center;">'
                          '<span style="display:inline-block;width:22px;height:22px;'
                          'border-radius:4px;background:#f5f5f5;color:#ccc;'
                          'font-size:0.65rem;line-height:22px;">—</span></td>')
        body_rows += (
            f'<tr><td style="padding:8px 10px;font-size:0.78rem;font-weight:600;'
            f'color:{name_color};white-space:nowrap;border-bottom:1px solid #f2f4f6;">'
            f'{short}</td>{cells}</tr>'
        )

    pending_totals = ""
    for d in all_depts:
        cnt = dept_stats[d]["pending"]
        bg = "#ffcdd2" if cnt >= 3 else ("#fff3e0" if cnt >= 2 else ("#e8f5e9" if cnt == 0 else "#fff8e1"))
        color = "#ba1a1a" if cnt >= 3 else ("#e65100" if cnt >= 2 else ("#2e7d32" if cnt == 0 else "#735c00"))
        pending_totals += (
            f'<td style="padding:8px 6px;text-align:center;font-size:0.78rem;'
            f'font-weight:800;color:{color};background:{bg};'
            f'border-top:2px solid #e0e3e5;">{cnt}</td>'
        )

    st.html(
        '<div style="background:#ffffff;border-radius:12px;padding:1.5rem 1.8rem;'
        'box-shadow:0 8px 24px rgba(0,30,64,0.05);'
        'border:1px solid rgba(195,198,209,0.12);margin-bottom:1.5rem;'
        'font-family:Public Sans,sans-serif;overflow-x:auto;">'
        '<div style="font-family:Manrope,sans-serif;font-weight:700;font-size:1rem;'
        'color:#001e40;margin-bottom:1rem;">실국별 회신 현황 매트릭스</div>'
        '<table style="width:100%;border-collapse:collapse;font-family:Public Sans,sans-serif;">'
        '<thead><tr>'
        '<th style="padding:8px 10px;text-align:left;font-size:0.75rem;font-weight:600;'
        'color:#505f78;border-bottom:2px solid #e0e3e5;">업무명</th>'
        f'{header_cells}</tr></thead>'
        f'<tbody>{body_rows}'
        '<tr><td style="padding:8px 10px;font-size:0.78rem;font-weight:800;'
        'color:#001e40;border-top:2px solid #e0e3e5;">미회신 합계</td>'
        f'{pending_totals}</tr>'
        '</tbody></table></div>'
    )

    st.html(
        '<div style="font-family:Manrope,sans-serif;font-weight:700;font-size:1rem;'
        'color:#001e40;margin:0.5rem 0 1rem 0;">개별 업무 상세</div>'
    )

    btn_remind = (
        "display:inline-block;padding:6px 16px;font-size:0.75rem;"
        "font-weight:700;color:#ffffff;background:#735c00;"
        "border:none;border-radius:6px;cursor:pointer;"
    )

    for item in DEADLINE_DATA:
        is_overdue = item["deadline"] < today and item["pending"]
        is_done = not item["pending"]

        if is_overdue:
            border_color = "#ba1a1a"
            status_badge = ('<span style="display:inline-block;padding:3px 10px;font-size:0.65rem;'
                            'font-weight:700;background:#ba1a1a;color:white;border-radius:4px;'
                            'letter-spacing:0.05em;">마감 초과</span>')
        elif is_done:
            border_color = "#2e7d32"
            status_badge = ('<span style="display:inline-block;padding:3px 10px;font-size:0.65rem;'
                            'font-weight:700;background:#2e7d32;color:white;border-radius:4px;'
                            'letter-spacing:0.05em;">완료</span>')
        else:
            border_color = "#735c00"
            status_badge = ('<span style="display:inline-block;padding:3px 10px;font-size:0.65rem;'
                            'font-weight:700;background:#735c00;color:white;border-radius:4px;'
                            'letter-spacing:0.05em;">진행 중</span>')

        targets_html = ""
        for t in item["targets"]:
            if t in item["pending"]:
                targets_html += (
                    f'<span style="display:inline-block;padding:4px 12px;font-size:0.75rem;'
                    f'font-weight:600;background:#fff0f0;color:#ba1a1a;'
                    f'border:1px solid rgba(186,26,26,0.2);border-radius:999px;'
                    f'margin:0 6px 6px 0;">⏳ {esc(t)}</span>'
                )
            else:
                targets_html += (
                    f'<span style="display:inline-block;padding:4px 12px;font-size:0.75rem;'
                    f'font-weight:500;background:#e8f5e9;color:#2e7d32;'
                    f'border:1px solid rgba(46,125,50,0.2);border-radius:999px;'
                    f'margin:0 6px 6px 0;">✓ {esc(t)}</span>'
                )

        pending_note = ""
        if item["pending"]:
            pending_note = (
                f'<div style="margin-top:1rem;display:flex;align-items:center;'
                f'justify-content:space-between;">'
                f'<span style="font-size:0.82rem;color:#ba1a1a;font-weight:600;">'
                f'미회신 {len(item["pending"])}개 실국</span>'
                f'<button style="{btn_remind}" onclick="return false;">'
                f'리마인드 쪽지 전송</button></div>'
            )

        st.html(
            f'<div style="background:#ffffff;border-radius:12px;padding:1.5rem 1.8rem;'
            f'box-shadow:0 8px 24px rgba(0,30,64,0.05);'
            f'border-left:4px solid {border_color};'
            f'border-top:1px solid rgba(195,198,209,0.12);'
            f'border-right:1px solid rgba(195,198,209,0.12);'
            f'border-bottom:1px solid rgba(195,198,209,0.12);'
            f'margin-bottom:1rem;font-family:Public Sans,sans-serif;">'
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;'
            f'margin-bottom:0.8rem;">'
            f'<div style="font-family:Manrope,sans-serif;font-weight:700;font-size:1.05rem;'
            f'color:#001e40;flex:1;">{esc(item["title"])}</div>'
            f'{status_badge}</div>'
            f'<div style="display:flex;gap:2rem;font-size:0.8rem;color:#505f78;'
            f'margin-bottom:1rem;">'
            f'<div>요청일 <strong style="color:#191c1e;">{item["requested"]}</strong></div>'
            f'<div>전송일 <strong style="color:#191c1e;">{item["sent"]}</strong></div>'
            f'<div>마감일 <strong style="color:{border_color};">{item["deadline"]}</strong></div>'
            f'</div>'
            f'<div style="margin-bottom:0.3rem;font-size:0.78rem;color:#505f78;'
            f'font-weight:600;">소관 실국 회신 현황</div>'
            f'<div style="display:flex;flex-wrap:wrap;">{targets_html}</div>'
            f'{pending_note}</div>'
        )


# ---------------------------------------------------------------------------
# UI — Main analysis page
# ---------------------------------------------------------------------------


def page_analysis(uploaded, analyze: bool) -> None:
    st.html(
        '<div style="display:flex;justify-content:space-between;align-items:center;'
        'padding:0.5rem 0 1.5rem 0;border-bottom:1px solid rgba(195,198,209,0.3);'
        'margin-bottom:1rem;">'
        '<h1 style="font-family:Manrope,sans-serif;font-weight:800;font-size:1.35rem;'
        'color:#001e40;text-transform:uppercase;letter-spacing:-0.02em;margin:0;">'
        '분석 결과 리포트</h1></div>'
    )

    api_key = resolve_api_key()
    if not api_key:
        st.warning("`OPENAI_API_KEY`가 설정되어 있지 않습니다.")
        return

    csv_block, dept_list = load_classification_csv(CSV_PATH)
    jikje_block = load_jikje_reference_text()
    sys_prompt = build_system_prompt(csv_block, dept_list, jikje_block)

    if analyze:
        if uploaded is None:
            st.error("분석할 PDF 파일을 먼저 업로드해 주세요.")
        else:
            fb = uploaded.getvalue()
            with st.spinner("PDF 전체 텍스트 추출 중…"):
                doc = extract_pdf_text_bytes(fb, MAX_UPLOAD_PDF_PAGES)
            if not doc.strip():
                st.error("텍스트가 추출되지 않았습니다.")
                return
            client = OpenAI(api_key=api_key)
            vs_id = None
            with st.spinner("Vector Store 준비 중…"):
                try:
                    vs_id, _ = _get_or_create_vector_store(client)
                except Exception:
                    vs_id = None
            with st.spinner("GPT-4o-mini 분석 중… (1~2분 소요될 수 있습니다)"):
                try:
                    raw = run_analysis(client, doc, sys_prompt, vs_id)
                except Exception as e:
                    st.error(f"API 오류: {e}")
                    return
            try:
                items = parse_model_json_array(raw)
            except json.JSONDecodeError:
                st.warning("JSON 파싱 실패")
                st.code(raw)
                return
            if not items:
                st.info("발췌 항목이 없습니다.")
                st.code(raw)
                return
            st.session_state["items"] = items
            st.session_state["client"] = client
            st.session_state["raw"] = raw
            st.session_state["upload_filename"] = uploaded.name
            st.session_state.pop("notice_drafts", None)
            st.session_state.pop("gen_notice", None)

    items = st.session_state.get("items")
    if not items:
        st.html(
            '<div style="text-align:center;padding:6rem 2rem;">'
            '<div style="font-family:Manrope,sans-serif;font-size:2.2rem;font-weight:800;'
            'color:#001e40;margin-bottom:0.8rem;">문서를 업로드하세요</div>'
            '<div style="font-size:1rem;color:#505f78;line-height:1.7;">'
            '좌측에서 PDF 파일을 업로드하고 <strong>새 분류 시작</strong>을 클릭하면<br>'
            'AI가 소관 실국별로 검토 사항을 발췌합니다.</div></div>'
        )
        return

    total = len(items)
    depts_found = len({r.get("소관부서", r.get("소관실국", "")) for r in items})
    st.html(
        f'<div style="display:flex;gap:1.5rem;margin-bottom:1rem;">'
        f'<div style="background:white;padding:1.2rem 1.8rem;border-radius:12px;'
        f'box-shadow:0 4px 12px rgba(0,30,64,0.05);flex:1;text-align:center;">'
        f'<div style="font-size:2rem;font-weight:800;color:#001e40;'
        f'font-family:Manrope,sans-serif;">{total}</div>'
        f'<div style="font-size:0.78rem;color:#505f78;">발췌 항목</div></div>'
        f'<div style="background:white;padding:1.2rem 1.8rem;border-radius:12px;'
        f'box-shadow:0 4px 12px rgba(0,30,64,0.05);flex:1;text-align:center;">'
        f'<div style="font-size:2rem;font-weight:800;color:#003366;'
        f'font-family:Manrope,sans-serif;">{depts_found}</div>'
        f'<div style="font-size:0.78rem;color:#505f78;">관련 실국</div></div></div>'
    )
    render_analysis_cards(items)

    with st.expander("모델 원문(JSON)"):
        st.code(st.session_state.get("raw", ""), language="json")

    if st.session_state.get("gen_notice"):
        st.session_state.pop("gen_notice", None)
        fname = st.session_state.get("upload_filename", "문서")
        drafts = generate_notice_drafts(items, fname)
        if drafts:
            st.session_state["notice_drafts"] = drafts

    drafts = st.session_state.get("notice_drafts")
    if drafts:
        st.markdown("---")
        st.html(
            '<div style="display:flex;justify-content:space-between;align-items:center;'
            'padding:0.5rem 0 1.5rem 0;border-bottom:1px solid rgba(195,198,209,0.3);'
            'margin-bottom:1rem;">'
            '<h1 style="font-family:Manrope,sans-serif;font-weight:800;font-size:1.35rem;'
            'color:#001e40;text-transform:uppercase;letter-spacing:-0.02em;margin:0;">'
            '실국별 안내 메시지 초안</h1></div>'
        )
        render_notice_cards(drafts)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    st.set_page_config(
        page_title="GRS — Government Routing System",
        page_icon="📑",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(WIDGET_CSS, unsafe_allow_html=True)

    if "page" not in st.session_state:
        st.session_state["page"] = "analysis"

    # ── Sidebar ──
    with st.sidebar:
        st.html(
            '<div style="display:flex;align-items:center;gap:12px;margin-bottom:0.5rem;">'
            '<div style="width:40px;height:40px;border-radius:8px;background:white;'
            'display:flex;align-items:center;justify-content:center;font-weight:900;'
            'font-size:16px;color:#001e40;font-family:Manrope,sans-serif;">G</div>'
            '<div>'
            '<div style="font-size:1.1rem;font-weight:800;letter-spacing:0.12em;'
            'text-transform:uppercase;color:white;font-family:Manrope,sans-serif;">GRS</div>'
            '<div style="font-size:0.6rem;color:#799dd6;font-weight:500;'
            'letter-spacing:0.02em;">Government Routing System</div>'
            '</div></div>'
        )
        st.markdown("---")

        uploaded = st.file_uploader("PDF 업로드", type=["pdf"], label_visibility="collapsed")
        analyze = st.button("새 분류 시작", type="primary", use_container_width=True)

        st.markdown("---")
        if st.button("안내 메시지 초안 생성", type="secondary", use_container_width=True):
            st.session_state["gen_notice"] = True
            st.session_state["page"] = "analysis"

        st.markdown("---")

        if st.button("🏛️  조직도 조회", use_container_width=True, type="secondary"):
            st.session_state["page"] = "org"
        if st.button("⏰  데드라인 현황", use_container_width=True, type="secondary"):
            st.session_state["page"] = "deadline"
        if st.button("📊  과거 데이터 조회", use_container_width=True, type="secondary"):
            st.session_state["page"] = "analysis"
        if st.button("📋  업무 분장표", use_container_width=True, type="secondary"):
            st.session_state["page"] = "analysis"

        st.html(
            '<div style="margin-top:2rem;padding-top:1.2rem;'
            'border-top:1px solid rgba(255,255,255,0.1);">'
            '<div style="display:flex;align-items:center;gap:10px;">'
            '<div style="width:36px;height:36px;border-radius:50%;background:#3a5f94;'
            'display:flex;align-items:center;justify-content:center;font-size:0.8rem;'
            'color:white;font-weight:700;">김</div>'
            '<div><div style="font-size:0.85rem;font-weight:600;color:white;">김사무관</div>'
            '<div style="font-size:0.7rem;color:#799dd6;">기획재정담당관실</div></div>'
            '</div></div>'
        )

    # ── Page routing ──
    if analyze:
        st.session_state["page"] = "analysis"

    page = st.session_state.get("page", "analysis")

    if page == "org":
        page_org_chart()
    elif page == "deadline":
        page_deadline()
    else:
        page_analysis(uploaded, analyze)

    st.html(
        '<div style="text-align:center;font-size:0.65rem;color:#505f78;'
        'padding:2rem 0 1rem 0;">'
        'GRS AI는 입력된 데이터를 바탕으로 분석을 제공하며, '
        '최종 결정의 책임은 담당 부서에 있습니다.</div>'
    )


if __name__ == "__main__":
    main()
