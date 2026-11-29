"""AI 분석 (v2) — '사이트 + 외부 공식 자료'를 고른 때만 쓰는 외부 도구.

밖으로 보내는 것은 약 이름·질환 이름(영문)뿐이다. 매출·약가 등 사이트 숫자는 보내지 않는다.
  · ClinicalTrials.gov (미국 국립보건원 임상 등록)   · PubMed (논문)
  · Open Targets (작용 표적·적응증 개발 단계)       · FDA·EMA 허가 (로봇이 공식 자료로 만든 표 — data 가지)
FDA·EMA 표는 몇 MB 라서 한 번 받아 두고(12시간마다 새로) 필요한 줄만 DuckDB 로 꺼낸다.
"""
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

import ctgov
import repurpose
from core import data

_RAW = "https://raw.githubusercontent.com/lucanus8-cmd/lucanus8-cmd-product-review/data/"
_BASE = {"fda": os.environ.get("FDA_SITE_BASE", _RAW + "fda_site/"),
         "ema": os.environ.get("EMA_SITE_BASE", _RAW + "ema_site/")}
_DIR = data.SD / "ext"
_FRESH = 12 * 3600
_UA = {"User-Agent": "product-review-app"}


def _file(kind, name):
    """FDA/EMA 표 하나를 받아 두고 경로를 돌려준다. 받기에 실패하면 예전 파일이라도 쓴다."""
    p = _DIR / f"{kind}_{name}.parquet"
    if p.exists() and time.time() - p.stat().st_mtime < _FRESH:
        return p
    base = _BASE[kind]
    try:
        if base.startswith("http"):
            req = urllib.request.Request(base + name + ".parquet", headers=_UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read()
        else:
            b = Path(base, name + ".parquet").read_bytes()
        _DIR.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(b)
        tmp.replace(p)
    except Exception:
        if not p.exists():
            raise
    return p


def _rp(kind, name):
    return f"read_parquet('{_file(kind, name).as_posix()}')"


def _cut(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


# ── ClinicalTrials.gov ───────────────────────────────────────────────────
_CT_FIELDS = "NCTId,BriefTitle,Phase,OverallStatus,StartDate,Condition,HasResults"


def ctgov_trials(drug, condition=""):
    base = {"query.intr": drug, "pageSize": 100, "format": "json", "countTotal": "true",
            "fields": _CT_FIELDS, "sort": "StartDate:desc"}
    if (condition or "").strip():
        base["query.cond"] = condition.strip()
    try:
        j = json.loads(ctgov._get(ctgov.API, base, 20))
    except Exception:
        base.pop("sort")                      # 정렬 칸을 못 쓰면 빼고 다시
        j = json.loads(ctgov._get(ctgov.API, base, 20))
    studies = j.get("studies", [])
    rows, by_ph, by_st = [], {}, {}
    for s in studies:
        ps = s.get("protocolSection", {})
        idm, sm, dm = ps.get("identificationModule", {}), ps.get("statusModule", {}), ps.get("designModule", {})
        ph = "/".join(dm.get("phases") or ["NA"])
        stt = sm.get("overallStatus", "")
        by_ph[ph] = by_ph.get(ph, 0) + 1
        by_st[stt] = by_st.get(stt, 0) + 1
        rows.append({"NCT": idm.get("nctId", ""), "제목": _cut(idm.get("briefTitle"), 110), "단계": ph, "상태": stt,
                     "시작": (sm.get("startDateStruct") or {}).get("date", ""),
                     "질환": _cut(", ".join((ps.get("conditionsModule") or {}).get("conditions") or []), 60),
                     "결과공개": bool(s.get("hasResults"))})
    return {"출처": "ClinicalTrials.gov", "검색": {"약": drug, "질환": condition}, "전체 건수": j.get("totalCount", len(rows)),
            "아래 집계 기준": f"시작일 최근 {len(rows)}건", "단계별": by_ph, "상태별": by_st, "최근 목록": rows[:15]}


# ── PubMed ───────────────────────────────────────────────────────────────
def pubmed_papers(query, rct_only=False):
    total, rows = ctgov.pubmed_search(query, top_only=False, rct_only=bool(rct_only), n=10)
    return {"출처": "PubMed", "검색어": query, "무작위배정 임상만": bool(rct_only), "전체 건수": total,
            "최근 논문": [{"PMID": r["pmid"], "연도": r["year"], "학술지": r["journal"], "제목": _cut(r["title"], 160)}
                       for r in rows]}


# ── Open Targets ─────────────────────────────────────────────────────────
def open_targets(drug):
    hits = repurpose.find_drug(drug)
    if not hits:
        return {"출처": "Open Targets", "결과": f"'{drug}' 를 찾지 못함 (영문 성분명으로 다시)"}
    d = repurpose.fetch_drug(hits[0][0], max_targets=6, per_target=1)
    if not d:
        return {"출처": "Open Targets", "결과": "자료 없음"}
    ind = sorted(d["ind"].values(), key=lambda x: -repurpose.stage_rank(x["stage"]))
    return {"출처": "Open Targets", "약": d["name"], "ChEMBL": d["id"], "최고 개발 단계": repurpose.stage_ko(d["stage"]),
            "작용 표적": [{"표적": t["symbol"], "이름": t["name"], "작용": repurpose.action_ko(t["action"]), "기전": t["moa"]}
                      for t in d["targets"]],
            "적응증(개발 단계 높은 순)": [{"질환": x["name"], "단계": repurpose.stage_ko(x["stage"])} for x in ind[:25]],
            "적응증 수": len(ind),
            "경고": [f'{w.get("warningType", "")} {w.get("toxicityClass") or ""} {w.get("country") or ""} {w.get("year") or ""}'.strip()
                   for w in d["warnings"][:5]]}


# ── FDA·EMA (로봇이 공식 자료로 만든 표) ───────────────────────────────────
def fda_info(ingredient):
    t = (ingredient or "").strip().lower()
    if not t:
        return {"오류": "영문 성분명이 비었음"}
    ing = data.q(f"""SELECT "주성분", "단일/복합", "국내 상황", "미국 상표", "미국 첫 허가", "오리지널 허가 수", "제네릭 허가 수",
                       "미국 제형", "국내에 없는 미국 제형", "국내 제형", "신청번호"
                     FROM {_rp('fda', 'ing')} WHERE contains(lower("주성분"), ?)
                     ORDER BY lower("주성분") <> ?, length("주성분") LIMIT 6""", [t, t])
    if ing.empty:
        return {"출처": "FDA", "결과": f"'{ingredient}' 가 FDA 표에 없음"}
    apps = sorted({a for s in ing["신청번호"] for a in str(s).split() if a})[:12]
    lab = data.q(f"""SELECT "신청번호", "상표", "적응증" FROM {_rp('fda', 'ind')} WHERE list_contains(?, "신청번호")""", [apps])
    labels = {r["신청번호"]: (r["상표"], _cut(r["적응증"], 700)) for _, r in lab.iterrows()}
    out = []
    for _, r in ing.iterrows():
        row = {k: (v.item() if hasattr(v, "item") else v) for k, v in r.items() if k != "신청번호"}
        row["라벨 적응증"] = [{"상표": labels[a][0], "적응증": labels[a][1]} for a in str(r["신청번호"]).split() if a in labels][:2]
        out.append(row)
    return {"출처": "FDA (Orange Book·라벨)", "성분": out}


def ema_info(ingredient):
    t = (ingredient or "").strip().lower()
    if not t:
        return {"오류": "영문 성분명이 비었음"}
    df = data.q(f"""SELECT "성분", "제품", "상태", "허가일", "구분", "희귀", "조건부", "국내 상황", "적응증", "주소"
                    FROM {_rp('ema', 'prod')}
                    WHERE contains(lower("성분"), ?) OR contains(lower(CAST("INN" AS VARCHAR)), ?) OR contains(lower("제품"), ?)
                    ORDER BY lower("성분") <> ?, "허가일" LIMIT 8""", [t, t, t, t])
    if df.empty:
        return {"출처": "EMA", "결과": f"'{ingredient}' 가 EMA 표에 없음"}
    rows = []
    for _, r in df.iterrows():
        d = {k: str(v) for k, v in r.items()}
        d["적응증"] = _cut(d["적응증"], 500)
        rows.append(d)
    return {"출처": "EMA (유럽 중앙 허가)", "제품": rows}


FUNCS = {f.__name__: f for f in (ctgov_trials, pubmed_papers, open_targets, fda_info, ema_info)}
_S = {"type": "string"}
TOOLS = [
    {"name": "ctgov_trials", "description": "[외부: ClinicalTrials.gov] 영문 성분명(INN)으로 전 세계 임상 등록: 전체 건수, 단계·상태별(최근 100건), 최근 목록. condition 에 영문 질환명을 넣으면 그 질환만.",
     "parameters": {"type": "object", "properties": {"drug": _S, "condition": _S}, "required": ["drug"]}},
    {"name": "pubmed_papers", "description": "[외부: PubMed] 영문 검색어(성분명, 필요하면 질환명)로 논문 전체 건수와 최근 논문 10편. rct_only=true 면 무작위배정 임상 논문만.",
     "parameters": {"type": "object", "properties": {"query": _S, "rct_only": {"type": "boolean"}}, "required": ["query"]}},
    {"name": "open_targets", "description": "[외부: Open Targets] 영문 성분명으로 작용 표적·기전, 적응증별 최고 개발 단계(승인·3상 등), 안전성 경고. 새 적응증(재창출) 검토에 쓴다.",
     "parameters": {"type": "object", "properties": {"drug": _S}, "required": ["drug"]}},
    {"name": "fda_info", "description": "[외부: FDA] 영문 성분명으로 미국 허가: 상표, 첫 허가일, 오리지널·제네릭 허가 수, 미국 제형과 국내에 없는 제형, 라벨 적응증 문구.",
     "parameters": {"type": "object", "properties": {"ingredient": _S}, "required": ["ingredient"]}},
    {"name": "ema_info", "description": "[외부: EMA] 영문 성분명으로 유럽 중앙 허가 제품: 상태(허가·철회), 허가일, 구분, 희귀의약품, 국내 상황, 적응증.",
     "parameters": {"type": "object", "properties": {"ingredient": _S}, "required": ["ingredient"]}},
]


def call(name, args):
    f = FUNCS.get(name)
    if not f:
        return {"오류": f"없는 도구: {name}"}
    try:
        return f(**(args or {}))
    except Exception as e:
        return {"오류": f"{type(e).__name__}: {str(e)[:150]}"}
