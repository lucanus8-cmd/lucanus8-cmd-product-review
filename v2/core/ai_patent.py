"""AI 분석 (v2) — 특허·허가특허연계·재심사·제네릭 진입 시점 도구.

  patent_detail   성분의 특허를 특허번호 단위로: 유형(물질·물질형태·물질기타·용도·기타)과 그 뜻, 만료일, 상태, 특허권자, 등재 구분
  patent_link     통지의약품(허가 신청 통지)·우선판매품목허가(우판권)와 판매금지 기간 — 로봇이 매일 받는 식약처 공개 목록
  pms_info        재심사(PMS) 구분·시작·종료 — 사이트 '재심사' 자료
  entry_timing    위 세 가지로 '제네릭이 가장 빨리 나올 수 있는 시점'을 규칙대로 계산(AI 가 머리로 계산하지 않게)

메모리: 특허 표는 특허 도구가 이미 올려 둔 것을 함께 쓴다. 통지·우판 표는 몇백 KB, 재심사 표는 작다.
진입 시점 규칙은 '초안' — 사용자 확인 전이므로 결과에 규칙과 근거를 항상 함께 싣는다.
"""
import re
import time
import urllib.request

import pandas as pd
import streamlit as st

import scout_sources as ss
from core import ai_tools_v2 as at
from core import data

_RAW = "https://raw.githubusercontent.com/lucanus8-cmd/lucanus8-cmd-product-review/data/plink/"
_DIR = data.SD / "plink"
_FRESH = 12 * 3600
MAXN = 15

KIND_MEANING = {
    "물질": "성분 자체를 막는 특허 — 만료 전에는 같은 성분 제네릭 불가(회피 어려움)",
    "물질기타": "물질(기타) — 항체 등에서는 성분 자체 특허일 수 있어 물질특허처럼 본다",
    "(명칭으로 판단)": "식약처 유형 칸이 비었거나 뭉뚱그려져 있어 발명의 명칭(결정형·염·화합물·조성물 등)으로 성격을 고쳐 본 것 — 확인 필요",
    "물질형태": "염·수화물·이성체·결정형 등 그 형태만 막는 특허 — 다른 염·형태로 회피 가능할 수 있음",
    "용도": "그 적응증(용도)만 막는 특허 — 그 적응증을 빼고 허가받는 방식으로 회피 가능할 수 있음",
    "기타": "조성물·제형·제법 등 — 처방·제법을 달리해 회피 가능한지 개별 검토",
}
RULES = [
    "물질특허(물질기타 포함) 만료 전에는 같은 성분 제네릭을 팔 수 없다.",
    "물질형태(염·수화물·결정형 등)·용도 특허는 회피 가능할 수 있어 진입 시점 계산에서 빼고 따로 적는다.",
    "재심사(PMS) 기간 중에는 같은 성분 제네릭 허가가 어렵다 — 재심사 종료 후로 본다(식약처 재심사 품목현황의 공식 종료일 우선).",
    "신약 자료보호 기간 중에는 그 자료를 인용한 제네릭 허가가 어렵다 — 자료보호 종료 후로 본다. "
    "효능·용법 추가 등 부분 자료보호는 그 부분만 막으므로 계산에서 빼고 따로 적는다.",
    "가장 빠른 진입 = 물질특허 만료·재심사 종료·신약 자료보호 종료 중 가장 늦은 날.",
    "우판권(우선판매품목허가)의 '동일의약품 판매금지 기간' 안에는 우판권이 없는 회사의 동일의약품 판매 불가.",
    "특허 심판(무효·회피) 결과, 존속기간 연장 사유, 염변경이 '동일의약품'에 해당하는지는 자료로 확인될 때만 말한다.",
]
RULE_NOTE = "진입 시점 규칙은 초안(사용자 확인 전)입니다. 근거와 함께 보고 판단하세요."


# ── 공통 ────────────────────────────────────────────────────────────────
def _cores(ingredient):
    """검색어 → (성분키, 성분 핵심 이름) — 그 성분의 '단일제' 품목에서만 잡는다.
    (복합제 품목의 성분키·이름까지 넣으면 다른 성분(예: 엠파글리플로진 → 아나글립틴)이 섞인다)"""
    q = str(ingredient or "").strip()
    keys = at._keys(q)
    if not keys:
        c0 = ss.ing_core(q)
        return set(), ({c0} if c0 and len(c0) >= 2 else set())
    ap = at._ap_rows(keys, ["주성분", "주성분(영문)", "품목명"])
    single = at._single(ap)
    rc = ss.ing_core_series(ap["주성분"].astype(str))
    qc = ss.ing_core(q)
    if qc and re.search(r"[가-힣]", qc):
        m = single & rc.map(lambda c: len(c) >= 2 and (c == qc or c.startswith(qc) or qc.startswith(c)))
    elif re.search(r"[A-Za-z]", q):
        m = single & (ap["_k"].astype(str) == ss.ing_key(q))
    else:
        m = pd.Series(False, index=ap.index)
    if not m.any():                       # 제품명으로 물은 경우: 그 이름이 든 품목의 성분
        nm = ap["품목명"].astype(str).str.replace(r"\s+", "", regex=True).str.contains(re.sub(r"\s+", "", q), regex=False)
        ks = set(ap.loc[nm, "_k"].astype(str))
        m = single & ap["_k"].astype(str).isin(ks)
    if not m.any():
        return keys, {c for c in rc if len(c) >= 2}
    return set(ap.loc[m, "_k"].astype(str)), {c for c in rc[m] if len(c) >= 2}


def _parts(s):
    """'[M256941]도네페질염산염수화물/[M242614]메만틴염산염' → 핵심 이름 목록."""
    t = re.sub(r"\[[^\]]*\]", "", str(s or ""))
    return [c for c in (ss.ing_core(x) for x in re.split(r"[/,+]", t)) if c]


def _hit(parts, cores):
    return [any(p == c or p.startswith(c) or c.startswith(p) for c in cores) for p in parts]


def _plink_file(name):
    p = _DIR / f"{name}.csv"
    if p.exists() and time.time() - p.stat().st_mtime < _FRESH:
        return p
    try:
        req = urllib.request.Request(_RAW + name + ".csv", headers={"User-Agent": "product-review-app"})
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
        _DIR.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(b)
        tmp.replace(p)
    except Exception:
        if not p.exists():
            raise
    return p


@st.cache_data(show_spinner=False, max_entries=8, ttl=6 * 3600)
def _plink(name, _mt):
    return pd.read_csv(_plink_file(name), dtype=str, encoding="utf-8-sig").fillna("")


def _plink_df(name):
    p = _plink_file(name)
    return _plink(name, p.stat().st_mtime)


def _d(s):
    return pd.to_datetime(s, errors="coerce", format="mixed")


def _ds(v):
    return str(pd.Timestamp(v).date()) if pd.notna(v) else "-"


# ── 1. 특허 상세 ────────────────────────────────────────────────────────
# 발명의 명칭으로 보는 특허 성격 (식약처 유형 칸은 '물질기타'처럼 뭉뚱그려지거나 비어 있는 경우가 많다)
_FORM_TITLE = re.compile(r"결정|다형|공결정|무정형|수화물|용매화물|이성질체|광학\s*분할|부가염|[가-힣]+산염|염\s*형태|염의|고체\s*상태|고체\s*상?\s*형태|"
                         r"crystal|polymorph|amorph|hydrate|solvate|solid[- ]state|\bsalts?\b", re.I)
_COMP_TITLE = re.compile(r"화합물|유도체|치환된|compound|derivative", re.I)
_OTHER_TITLE = re.compile(r"조성물|병용|(?<!억)제제|제형|제법|제조\s*방법|제조방법|용출|방출|구강붕해|주사용|정제", re.I)
_USE_TITLE = re.compile(r"치료제|치료용|치료하는\s*방법|예방|유효성분으로", re.I)
# 'C-아릴 글루코시드 SGLT2 억제제'처럼 화합물을 작용으로 부른 명칭 (조성물·병용·치료 말이 없을 때만)
_AGENT_TITLE = re.compile(r"(억제제|저해제|길항제|작용제|효능제|차단제|조절제|활성화제|inhibitors?|antagonists?|agonists?)\s*$", re.I)
_MIX_TITLE = re.compile(r"포함|조성|병용|조합|복합|치료|투여|제형|(?<!억)제제|combination|composition", re.I)


def _head(t):
    """발명의 명칭의 첫 덩어리(쉼표·'및' 앞) — 무엇에 대한 특허인지는 대개 여기서 정해진다."""
    return re.split(r",\s+|\s및\s|;", str(t or ""), maxsplit=1)[0]     # 화학명 안의 '[1,2-a]' 같은 쉼표는 자르지 않는다


def _kinds(code, title=""):
    """식약처 유형 칸 + 발명의 명칭 → 성격 목록. 명칭으로 고친 경우 '(명칭으로 판단)'을 붙인다."""
    s_ = pd.Series([code])
    ks = [k for k in ("물질", "물질기타", "물질형태", "용도") if bool(ss.gb_mask(s_, k).iat[0])]
    t, h = str(title or ""), _head(title)
    by = False
    if _FORM_TITLE.search(t) and (any(k in ks for k in ("물질", "물질기타")) or not ks):
        # 결정형·염·수화물 등: 형태 특허 (성분 자체가 아님) — 유형 칸이 '물질'이어도
        ks = [k for k in ks if k not in ("물질", "물질기타")] + ["물질형태"]
        by = True
    elif not ks:                                  # 유형 칸이 비었으면 명칭의 첫 덩어리로
        if _OTHER_TITLE.search(h):
            pass
        elif _USE_TITLE.search(h):
            ks, by = ["용도"], True
        elif _COMP_TITLE.search(h):
            ks, by = ["물질"], True
        elif _AGENT_TITLE.search(h.strip()) and not _MIX_TITLE.search(t):
            ks, by = ["물질"], True
    elif "물질" in ks and not _COMP_TITLE.search(h) and (_OTHER_TITLE.search(h) or _USE_TITLE.search(h)):
        ks = [k for k in ks if k != "물질"] + (["용도"] if _USE_TITLE.search(h) else [])   # '물질조성' 등인데 명칭이 조성물·치료용
        ks = ks or ["기타"]
        by = True
    ks = list(dict.fromkeys(ks)) or ["기타"]
    return ks + (["(명칭으로 판단)"] if by else [])


def patent_detail(ingredient, include_combo=False):
    keys, _ = _cores(ingredient)
    if not keys:
        return {"결과": "성분을 찾지 못함", "출처": "식약처 특허"}
    pt = ss.load_patent()
    sub = pt[pt["_key"].isin(keys)]
    if not include_combo and "_single" in sub.columns:
        sub = sub[sub["_single"]]
    if sub.empty:
        return {"결과": "식약처 특허 자료에 없음", "출처": "식약처 특허"}
    listed = ss.listed_patent_mask(sub)
    alive = ss.active_patent_mask(sub["DOMESTIC_PATENT_STATUS"])
    sub = sub.assign(_listed=listed.values, _alive=alive.values)
    rows = []
    for no, g in sub.groupby("DOMESTIC_PATENT_NO", sort=False):
        code = str(g["PATENT_GB_CODE"].iloc[0])
        title = g["DOMESTIC_INVN_NM"].dropna().astype(str).iloc[0] if "DOMESTIC_INVN_NM" in g.columns and g["DOMESTIC_INVN_NM"].notna().any() else ""
        ks = _kinds(code, title)
        exp = g["_exp"].max() if "_exp" in g.columns else pd.NaT

        def first(c):
            v = g[c].dropna().astype(str).str.strip() if c in g.columns else pd.Series(dtype=str)
            v = v[~v.isin(["", "nan", "None"])]
            return v.iloc[0] if len(v) else ""
        rows.append({"특허번호": str(no), "유형(원문)": code, "유형": "·".join(ks), "만료일": _ds(exp),
                     "상태": first("DOMESTIC_PATENT_STATUS"), "존속 중": bool(g["_alive"].any()),
                     "등재 구분": "식약처 등재(제품특허)" if g["_listed"].any() else "기타특허",
                     "특허권자": first("PATENTEE")[:40], "발명의 명칭": first("DOMESTIC_INVN_NM")[:60],
                     "품목 수": int(g["품목명"].nunique()) if "품목명" in g.columns else None,
                     "대표 품목": first("품목명")[:40], "_e": exp})
    df = pd.DataFrame(rows).sort_values(["등재 구분", "존속 중", "_e"], ascending=[False, False, False])
    out = df.drop(columns="_e").head(MAXN).to_dict("records")
    pk = ss.patent_by_key(single_only=not include_combo)
    pk = pk[pk["_key"].isin(keys)]
    summ = {}
    for lab, k in (("물질", "물질"), ("물질기타", "물질기타"), ("물질형태(염·결정형 등)", "물질형태"), ("용도", "용도")):
        c = f"특허만료_{k}"
        v = pd.to_datetime(pk[c], errors="coerce").max() if c in pk.columns and len(pk) else pd.NaT
        summ[lab] = _ds(v)
    return {"결과": {"존속 중 등재특허 최종 만료(유형별)": summ, "특허 수": int(len(df)),
                   "존속 중": int(df["존속 중"].sum()), "특허 목록(등재·존속·만료 늦은 순)": out,
                   "유형 뜻": {k: v for k, v in KIND_MEANING.items() if any(k in r["유형"] for r in rows) or k == "물질"}},
            "범위": "복합제 특허 포함" if include_combo else "단일제 품목 특허만",
            "주의": "존속기간 연장 여부·연장 사유 적응증은 이 자료에 없음. 만료일은 식약처 특허목록 존속기간 만료일.",
            "출처": "식약처 의약품 특허목록"}


# ── 2. 통지·우판권 ──────────────────────────────────────────────────────
def patent_link(ingredient):
    keys, cores = _cores(ingredient)
    if not cores:
        return {"결과": "성분을 찾지 못함", "출처": "식약처 통지의약품·우선판매품목허가"}
    out = {"출처": "식약처 의약품안전나라 통지의약품·우선판매품목허가 의약품 (로봇이 매일 받음)"}
    # 통지
    try:
        nt = _plink_df("notice")
        dcol = next(c for c in nt.columns if "신청" in c)
        m = nt["주성분"].map(lambda s: _hit(_parts(s), cores))
        one = m.map(lambda h: len(h) == 1 and h[0])
        combo = m.map(lambda h: len(h) > 1 and any(h))
        sel = nt[one | combo].assign(_구성=["단일제" if o else "복합제" for o in (one[one | combo])])
        sel = sel.assign(_d=_d(sel[dcol]))
        g = (sel.groupby(["_구성", "주성분", "함량", "제형", dcol]).size().rename("건수").reset_index()
             .sort_values(dcol, ascending=False))
        out["통지의약품"] = {
            "건수": int(len(sel)), "단일제": int(one.sum()), "복합제": int(combo.sum()),
            "연도별": {str(k): int(v) for k, v in sel["_d"].dt.year.value_counts().sort_index().items()},
            "함량·제형별(단일제)": {f"{r['함량']} {r['제형']}": int(r["건수"]) for _, r in
                              sel[sel["_구성"] == "단일제"].groupby(["함량", "제형"]).size().rename("건수")
                              .reset_index().iterrows()},
            "최근 신청": [{"신청일": r[dcol], "구성": r["_구성"], "주성분": r["주성분"][:40], "함량": r["함량"][:40],
                       "제형": r["제형"], "건수": int(r["건수"])} for _, r in g.head(MAXN).iterrows()],
            "뜻": "특허 등재 의약품에 대해 제네릭 등 허가(변경허가)를 신청하며 특허권자에게 통지한 건. 회사·제품명은 공개되지 않음."}
    except Exception as e:
        out["통지의약품"] = {"오류": f"{type(e).__name__}: {str(e)[:100]}"}
    # 우판권
    try:
        pr = _plink_df("priority")
        pcol = next(c for c in pr.columns if "판매금지" in c)
        m = pr["주성분"].map(lambda s: _hit(_parts(s), cores))
        one = m.map(lambda h: len(h) == 1 and h[0])
        combo = m.map(lambda h: len(h) > 1 and any(h))
        sel = pr[one | combo].copy()
        sel["_구성"] = ["단일제" if o else "복합제" for o in one[one | combo]]
        per = sel[pcol].str.extract(r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})")
        sel["_s"], sel["_e"] = _d(per[0]), _d(per[1])
        today = pd.Timestamp.now().normalize()
        sel["상태"] = ["진행 중" if (pd.notna(s) and s <= today <= e) else "예정" if (pd.notna(s) and s > today)
                     else "종료" if pd.notna(e) else "기간 모름" for s, e in zip(sel["_s"], sel["_e"])]
        co = {}
        codes = [c for c in sel.get("품목기준코드", pd.Series(dtype=str)).astype(str) if c]
        if codes:
          try:
            r = data.q(f'SELECT CAST("품목기준코드" AS VARCHAR) AS c, first("업체명") AS n FROM {at._ap()} '
                       f'WHERE list_contains(?, CAST("품목기준코드" AS VARCHAR)) GROUP BY 1', [codes])
            co = dict(zip(r["c"], r["n"]))
          except Exception:
            co = {}                       # 허가 자료가 없으면 업체명 없이
        sel["업체"] = sel.get("품목기준코드", pd.Series("", index=sel.index)).map(lambda c: co.get(c, ""))
        grp = []
        for (cg, ing, dose, form, per_), gg in sel.groupby(["_구성", "주성분", "함량", "제형", pcol], sort=False):
            grp.append({"구성": cg, "주성분": re.sub(r"\[[^\]]*\]", "", ing)[:40], "함량": dose[:40], "제형": form,
                        "판매금지 기간": per_, "상태": gg["상태"].iloc[0], "품목 수": int(len(gg)),
                        "업체(허가 자료로 이은 것)": sorted({x for x in gg["업체"] if x})[:12],
                        "_e": gg["_e"].max()})
        grp.sort(key=lambda x: (x["상태"] != "진행 중", x["상태"] != "예정", -(x["_e"].value if pd.notna(x["_e"]) else 0)))
        for x in grp:
            x.pop("_e")
        out["우판권"] = {"품목 수": int(len(sel)), "진행 중·예정 품목": int(sel["상태"].isin(["진행 중", "예정"]).sum()),
                       "묶음(성분·함량·제형·기간)": grp[:MAXN],
                       "뜻": "특허 심판에서 이기고 가장 먼저 허가 신청한 제네릭에 주는 우선판매 기간. 그 기간에는 우판권 없는 회사의 동일의약품 판매 금지."}
        if not len(sel):
            out["우판권"]["결과"] = "공식 목록에 이 성분의 우선판매품목허가 없음(오늘 기준)"
    except Exception as e:
        out["우판권"] = {"오류": f"{type(e).__name__}: {str(e)[:100]}"}
    return out


# ── 3. 재심사(PMS) ──────────────────────────────────────────────────────
_RJ_COLS = ["ITEM_NAME", "ENTP_NAME", "ITEM_NO", "REEXAM_CODE_NM", "REEXAM_START_DATE",
            "YEAR_REPORT_DEADLINE_DATE", "RESULT_DATE", "REPORT_FLAG_NM"]


def pms_summary(rj):
    """재심사 자료(연차 보고 줄이 품목마다 여러 개) → 품목별 한 줄. 로봇(build_pms.py)도 같은 규칙으로 파일을 만든다."""
    cols = [c for c in _RJ_COLS if c in rj.columns]
    rj = rj[cols].astype(str).replace({"nan": "", "None": ""})
    rj["_n"] = rj["ITEM_NAME"].str.replace(r"\s+", "", regex=True) if "ITEM_NAME" in rj.columns else ""
    g = rj.groupby("_n", sort=False)
    out = pd.DataFrame({"품목": g["ITEM_NAME"].first() if "ITEM_NAME" in rj.columns else "",
                        "업체": g["ENTP_NAME"].first() if "ENTP_NAME" in rj.columns else "",
                        "구분": g["REEXAM_CODE_NM"].agg(lambda v: v[v != ""].mode().iat[0] if (v != "").any() else "")
                        if "REEXAM_CODE_NM" in rj.columns else "",
                        "시작": g["REEXAM_START_DATE"].agg(lambda v: _d(v).min()) if "REEXAM_START_DATE" in rj.columns else pd.NaT,
                        "마지막 보고기한": g["YEAR_REPORT_DEADLINE_DATE"].agg(lambda v: _d(v).max())
                        if "YEAR_REPORT_DEADLINE_DATE" in rj.columns else pd.NaT,
                        "결과일": g["RESULT_DATE"].agg(lambda v: _d(v).max()) if "RESULT_DATE" in rj.columns else pd.NaT,
                        "보고 줄 수": g.size()})
    return out.reset_index()


_PMS_RAW = "https://raw.githubusercontent.com/lucanus8-cmd/lucanus8-cmd-product-review/data/pms/pms_items.csv"
_PMS_FILE = data.SD / "pms" / "pms_items.csv"


def _pms_file():
    """로봇이 매일 만드는 재심사 품목 파일(수백 KB)을 받아 둔다. 못 받으면 예전 파일, 그것도 없으면 None."""
    p = _PMS_FILE
    if p.exists() and time.time() - p.stat().st_mtime < _FRESH:
        return p
    try:
        req = urllib.request.Request(_PMS_RAW, headers={"User-Agent": "product-review-app"})
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
        if len(b) < 10000:
            raise ValueError("파일이 너무 작음")
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(b)
        tmp.replace(p)
    except Exception:
        if not p.exists():
            return None
    return p


@st.cache_data(show_spinner=False, max_entries=2)
def _pms_from_file(_path, _mt):
    df = pd.read_csv(_path, dtype=str, encoding="utf-8-sig").fillna("")
    for c in ("시작", "마지막 보고기한", "결과일"):
        df[c] = pd.to_datetime(df[c], errors="coerce", format="%Y-%m-%d")
    df["보고 줄 수"] = pd.to_numeric(df["보고 줄 수"], errors="coerce").fillna(0).astype(int)
    return df


@st.cache_data(show_spinner=False, ttl=6 * 3600, max_entries=1)
def _pms_from_sheet():
    rj = ss.load_rejdge()
    if rj is None or rj.empty:
        return pd.DataFrame()
    return pms_summary(rj)


def _rejdge():
    """재심사 품목별 표: 로봇이 만든 작은 파일 → 없으면 구글 시트(무겁다)."""
    p = _pms_file()
    if p is not None:
        try:
            df = _pms_from_file(str(p), p.stat().st_mtime)
            if len(df) >= 1000:
                return df
        except Exception:
            pass
    return _pms_from_sheet()


def _pms_end(kind, start):
    """구분 칸의 기간(예: '재심사대상(6년)')으로 시작일 + n년 − 1일. '잔여'는 원 품목 기간을 따르므로 계산하지 않는다."""
    k = str(kind or "")
    if "잔여" in k:
        return pd.NaT, "잔여기간 — 원 품목 재심사 종료를 따름(확인 필요)"
    m = re.search(r"(\d+)\s*년", k)
    if m and pd.notna(start):
        return start + pd.DateOffset(years=int(m.group(1))) - pd.Timedelta(days=1), f"시작일+{m.group(1)}년"
    if m:
        return pd.NaT, "시작일 없음 — 확인 필요"
    return pd.NaT, "구분에 기간 없음 — 확인 필요"


def pms_info(ingredient, company=""):
    keys, _ = _cores(ingredient)
    if not keys:
        return {"결과": "성분을 찾지 못함", "출처": "식약처 재심사"}
    ap = at._ap_rows(keys, ["품목기준코드", "품목명", "업체명", "주성분", "주성분(영문)"])
    ap = ap[at._single(ap)]
    if company:
        ap = ap[ap["업체명"].astype(str) == company]
    names = set(ap["품목명"].astype(str).str.replace(r"\s+", "", regex=True))
    today = pd.Timestamp.now().normalize()
    # ① 공식: 식약처 재심사 품목현황 (품목기준코드로 이음, 재심사종료일이 적혀 있다)
    # 성분 전체를 막는 것은 신약(6년)·희귀(10년) 재심사와 그 잔여기간 — 새 효능 추가 등 4년 재심사는 그 부분만 막는다
    _whole = re.compile(r"(?:6|10)\s*년")
    off_rows, off_ends, part_rows = [], [], []
    try:
        from core import regdates as RD
        rx, _ = RD.official_rows(ap["품목기준코드"] if "품목기준코드" in ap.columns else [])
    except Exception:
        rx = pd.DataFrame()
    for _, r in rx.iterrows():
        e = _d(r.get("재심사종료일", ""))
        row = {"품목": str(r.get("제품명", ""))[:40], "업체": str(r.get("업체명", ""))[:30],
               "구분": r.get("재심사구분", ""), "시작": _ds(_d(r.get("재심사시작일", ""))),
               "종료(공식)": _ds(e), "진행 중": bool(pd.notna(e) and e >= today)}
        if _whole.search(str(r.get("재심사구분", ""))):
            off_rows.append(row)
            if pd.notna(e):
                off_ends.append(e)
        else:
            part_rows.append(row)
    # ② 계산: 재심사 시트(시작일 + 구분의 기간) — 공식 목록에 없을 때 대신 쓴다
    rows, ends = [], []
    rj = _rejdge()
    if rj is not None and not rj.empty:
        sub = rj[rj["_n"].isin(names)]
        for _, r in sub.iterrows():
            e, how = _pms_end(r["구분"], r["시작"])
            if pd.notna(e) and _whole.search(str(r["구분"])):
                ends.append(e)
            rows.append({"품목": str(r["품목"])[:40], "업체": str(r["업체"])[:30], "구분": r["구분"], "시작": _ds(r["시작"]),
                         "종료(시작일+기간)": _ds(e) if pd.notna(e) else (how or "구분에 기간 없음 — 확인 필요"), "계산": how,
                         "마지막 보고기한": _ds(r["마지막 보고기한"]), "결과일": _ds(r["결과일"]),
                         "진행 중": bool(pd.notna(e) and e >= today)})
    if not rows and not off_rows and not part_rows:
        return {"결과": "재심사 대상 품목 없음(또는 못 찾음)", "출처": "식약처 재심사"}
    rows.sort(key=lambda x: x["시작"])
    off_rows.sort(key=lambda x: x["시작"])
    last_off = max(off_ends) if off_ends else pd.NaT
    last_calc = max(ends) if ends else pd.NaT
    last = last_off if pd.notna(last_off) else last_calc
    res = {"재심사 품목 수": max(len(off_rows), len(rows)), "가장 늦은 종료": _ds(last),
           "종료 근거": "식약처 재심사 품목현황(공식 종료일)" if pd.notna(last_off) else "계산(재심사 시작일 + 구분의 기간)",
           "공식 목록(신약 6년·희귀 10년)": off_rows[:MAXN], "목록(재심사 시트)": rows[:MAXN]}
    if part_rows:
        res["부분 재심사(새 효능·용법 추가 등 — 그 부분만, 계산에서 뺌)"] = part_rows[:MAXN]
    if pd.notna(last_off) and pd.notna(last_calc) and last_off != last_calc:
        res["공식과 계산이 다름"] = f"공식 {_ds(last_off)} · 계산 {_ds(last_calc)} — 공식 날짜를 씁니다."
    return {"결과": res,
            "계산": "종료 = 식약처 재심사 품목현황의 재심사종료일(신약 6년·희귀 10년과 그 잔여기간만). "
                    "그 목록에 없으면 재심사 시작일 + 구분의 기간(n년) − 1일. 4년 재심사(새 효능 등)는 그 부분만 막아 따로 적는다.",
            "출처": "식약처 재심사 품목현황 · 재심사(PMS) 자료"}


# ── 4. 제네릭 진입 시점 계산 ─────────────────────────────────────────────
def _originals(keys):
    """오리지널 = 단일제 '신약' 품목 중 가장 먼저 허가된 품목의 회사 — 그 회사의 신약 품목만."""
    ap = at._ap_rows(keys, ["품목기준코드", "품목명", "업체명", "허가일자", "신약구분", "주성분", "주성분(영문)"])
    ap = ap[at._single(ap) & (ap["신약구분"].astype(str).str.strip() == "신약")]
    if ap.empty:
        return set(), set(), ""
    d = pd.to_datetime(ap["허가일자"].astype(str).str.replace(r"[^0-9]", "", regex=True).str[:8], format="%Y%m%d", errors="coerce")
    first_co = ap.loc[d.idxmin(), "업체명"] if d.notna().any() else ap["업체명"].iloc[0]
    ap = ap[ap["업체명"] == first_co]
    return (set(ap["품목기준코드"].astype(str).str.strip()),
            set(ap["품목명"].astype(str).str.replace(r"\s+", "", regex=True)), str(first_co))


def entry_timing(ingredient):
    keys, _ = _cores(ingredient)
    if not keys:
        return {"결과": "성분을 찾지 못함"}
    pt = ss.load_patent()
    sub = pt[pt["_key"].isin(keys)]
    if "_single" in sub.columns:
        sub = sub[sub["_single"]]
    stt = sub["DOMESTIC_PATENT_STATUS"].astype(str)
    gone = stt.str.contains(r"무효|취하|포기|거절|각하|실효|말소|등록료", na=False)   # 저절로 끝난 것(존속기간만료)만 남긴다
    sub = sub[ss.listed_patent_mask(sub) & ~gone & sub["_exp"].notna()]
    codes, names, oco = _originals(keys)
    om = (sub["품목기준코드"].astype(str).str.strip().isin(codes) if "품목기준코드" in sub.columns else False) | \
         sub["품목명"].astype(str).str.replace(r"\s+", "", regex=True).isin(names)
    basis = f"오리지널({oco}) 품목의 등재 특허"
    if om.any():
        sub = sub[om]
    else:
        basis = "등재 특허 전체(오리지널 품목을 못 찾음)"
    block, avoid, other = [], [], []
    for no, g in sub.groupby("DOMESTIC_PATENT_NO", sort=False):
        code = str(g["PATENT_GB_CODE"].iloc[0])
        title = str(g["DOMESTIC_INVN_NM"].dropna().iloc[0]) if "DOMESTIC_INVN_NM" in g.columns and g["DOMESTIC_INVN_NM"].notna().any() else ""
        ks = _kinds(code, title)
        item = {"특허번호": str(no), "유형": "·".join(ks), "유형(원문)": code, "만료": g["_exp"].max(),
                "상태": str(g["DOMESTIC_PATENT_STATUS"].iloc[0])[:20],
                "발명의 명칭": title[:50], "특허권자": str(g["PATENTEE"].iloc[0])[:30] if "PATENTEE" in g.columns else ""}
        if "물질" in ks or "물질기타" in ks:
            block.append(item)
        elif "물질형태" in ks and not any(k in ks for k in ("물질", "물질기타")):
            avoid.append(item)
        elif "물질형태" in ks or "용도" in ks:
            avoid.append(item)
        else:
            other.append(item)
    # 같은 특허가 다른 성분의 단일제 품목에도 붙어 있으면(예: 다파글리플로진 품목에 삭사글립틴 물질특허)
    # 그 성분의 특허일 가능성이 커서, 이 성분에만 붙은 물질특허가 있으면 계산에서 뺀다.
    elsewhere = []
    if block and "_single" in pt.columns:
        nos = [x["특허번호"] for x in block]
        oth = pt[pt["DOMESTIC_PATENT_NO"].astype(str).isin(nos) & pt["_single"] & ~pt["_key"].isin(keys)]
        okeys = {}
        # 그 성분의 '오리지널(신약) 품목'에 붙은 경우만 — 자료 잡음(복제약 품목에 잘못 붙은 줄)으로는 빼지 않는다
        for ok in sorted(set(oth["_key"].astype(str)))[:6]:
            _, onames, _ = _originals({ok})
            if not onames:
                continue
            hit = oth[(oth["_key"].astype(str) == ok) &
                      oth["품목명"].astype(str).str.replace(r"\s+", "", regex=True).isin(onames)]
            for no in set(hit["DOMESTIC_PATENT_NO"].astype(str)):
                okeys.setdefault(no, []).append(ok)
        own = [x for x in block if x["특허번호"] not in okeys]
        if own and len(own) < len(block):
            elsewhere = [{**x, "다른 성분 품목": okeys[x["특허번호"]]} for x in block if x["특허번호"] in okeys]
            block = own
    sub_d = max((x["만료"] for x in block), default=pd.NaT)
    pms = pms_info(ingredient, company=oco)          # 오리지널 회사 품목의 재심사만 (다른 회사 개량품 재심사는 빼고)
    pr_ = pms.get("결과")
    pms_end = _d(pr_["가장 늦은 종료"]) if isinstance(pr_, dict) else pd.NaT
    # 신약 자료보호(오리지널 품목) — 식약처 자료보호의약품 목록. 효능·용법 추가 등 부분 보호는 따로 적는다.
    dp_whole, dp_part = [], []
    try:
        from core import regdates as RD
        _, dp = RD.official_rows(codes)
        if not dp.empty:
            whole = RD.protect_whole(dp)
            for (_, r), w in zip(dp.iterrows(), whole):
                (dp_whole if w else dp_part).append(
                    {"품목": str(r.get("제품명", ""))[:40], "자료보호 구분": str(r.get("자료보호 구분", ""))[:40],
                     "시작": _ds(_d(r.get("자료보호 시작일", ""))), "종료": _ds(_d(r.get("자료보호 종료일", "")))})
    except Exception:
        pass
    dp_end = max([_d(x["종료"]) for x in dp_whole if x["종료"] != "-"], default=pd.NaT)
    link = patent_link(ingredient)
    today = pd.Timestamp.now().normalize()
    parts = [d for d in (sub_d, pms_end, dp_end) if pd.notna(d)]
    earliest = max(parts) if parts else pd.NaT
    why = ("물질특허 만료" if pd.notna(earliest) and earliest == sub_d else
           "재심사 종료" if pd.notna(earliest) and earliest == pms_end else
           "신약 자료보호 종료" if pd.notna(earliest) else "막는 물질특허·재심사·자료보호 없음(자료 기준)")

    def fmt(lst):
        return [{**{k: v for k, v in x.items() if k != "만료"}, "만료": _ds(x["만료"])}
                for x in sorted(lst, key=lambda x: x["만료"], reverse=True)[:6]]
    res = {"가장 빠른 진입(제네릭, 규칙 계산)": _ds(earliest) if pd.notna(earliest) else "지금 가능(자료 기준)",
           "정해진 이유": why, "계산에 쓴 특허": basis,
           "막는 특허(물질·물질기타, 이미 끝난 것 포함)": fmt(block),
           "재심사 종료(오리지널 품목)": _ds(pms_end) if pd.notna(pms_end) else (pr_ if isinstance(pr_, str) else "기간 정보 없음"),
           "재심사 종료 근거": pr_.get("종료 근거", "") if isinstance(pr_, dict) else "",
           "신약 자료보호 종료(오리지널 품목)": _ds(dp_end) if pd.notna(dp_end) else "목록에 없음(식약처 자료보호의약품 목록 기준)",
           "회피 가능할 수 있는 특허(계산에서 뺌: 염·결정형·용도)": fmt(avoid),
           "그 밖의 특허(조성·제법·제형 등 — 개별 검토)": fmt(other)}
    if elsewhere:
        res["다른 성분 특허로 보여 계산에서 뺀 물질특허"] = fmt(elsewhere)
    if dp_whole:
        res["신약 자료보호(오리지널 품목)"] = dp_whole[:6]
    if dp_part:
        res["부분 자료보호(효능·용법 추가 등 — 그 부분만, 계산에서 뺌)"] = dp_part[:6]
    pr = link.get("우판권", {})
    # 우판권(단일제)이 이미 시작됐다면 실제로 제네릭이 나온 날 — 계산보다 빠르면 특허 심판 등으로 넘은 것
    starts = [_d(re.findall(r"\d{4}-\d{2}-\d{2}", g["판매금지 기간"])[0]) for g in pr.get("묶음(성분·함량·제형·기간)", [])
              if g.get("구성") == "단일제" and re.findall(r"\d{4}-\d{2}-\d{2}", g.get("판매금지 기간", ""))]
    starts = [d for d in starts if pd.notna(d)]
    if starts and min(starts) <= today:
        first = min(starts)
        res["실제 첫 제네릭 판매(우판권 시작)"] = _ds(first)
        if pd.notna(earliest) and first < earliest:
            late = [x["특허번호"] for x in block if x["만료"] > first]
            res["계산과 실제가 다름"] = (f"우판권 제네릭이 {_ds(first)}에 계산({_ds(earliest)})보다 먼저 나왔습니다. "
                                    f"그 뒤에 끝나는 막는 특허({', '.join(late) or '재심사'})는 특허 심판(무효·회피)·존속기간 연장 무효 등으로 "
                                    "넘었을 수 있습니다(심판 결과는 이 자료에 없음 — 확인 필요). 실제 진입은 우판권 날짜를 근거로 말하세요.")
    live = [g for g in pr.get("묶음(성분·함량·제형·기간)", []) if g.get("구성") == "단일제" and g.get("상태") in ("진행 중", "예정")]
    if live:
        ends = [_d(re.findall(r"\d{4}-\d{2}-\d{2}", g["판매금지 기간"])[-1]) for g in live
                if re.findall(r"\d{4}-\d{2}-\d{2}", g["판매금지 기간"])]
        e = max(ends) if ends else pd.NaT
        res["우판권 판매금지(진행 중·예정)"] = [{k: g[k] for k in ("함량", "제형", "판매금지 기간", "상태", "업체(허가 자료로 이은 것)")}
                                       for g in live[:6]]
        if pd.notna(e):
            later = max([d for d in (earliest, e) if pd.notna(d)])
            res["우판권 없는 회사의 동일의약품 진입"] = _ds(later + pd.Timedelta(days=1)) if later == e else _ds(later)
    nt = link.get("통지의약품", {})
    if isinstance(nt, dict) and "건수" in nt:
        res["경쟁 신호: 통지(허가 신청) 건수"] = {"단일제": nt["단일제"], "최근": nt["최근 신청"][:3]}
    if pd.notna(earliest) and earliest < today:
        res["참고"] = (f"계산된 날짜({_ds(earliest)})가 이미 지났습니다 — 지금은 물질특허·재심사가 막지 않는 상태(자료 기준). "
                     "실제 제네릭 발매 여부는 약가 조회(제네릭 등재 시점)로 확인.")
    return {"결과": res, "규칙(초안)": RULES, "주의": RULE_NOTE + " 존속기간 연장 여부·심판 결과는 이 계산에 없음.",
            "출처": "식약처 특허목록 · 재심사 품목현황 · 자료보호의약품 목록 · 우선판매품목허가 · 통지의약품"}


FUNCS = {f.__name__: f for f in (patent_detail, patent_link, pms_info, entry_timing)}
_S = {"type": "string"}
TOOLS = [
    {"name": "patent_detail", "description": "성분의 식약처 특허를 특허번호마다: 유형(물질·물질기타·물질형태(염·결정형)·용도·기타)과 그 뜻, 만료일, 존속 여부, 등재 구분(제품특허/기타특허), 특허권자, 발명의 명칭, 유형별 최종 만료. 물질특허와 염·결정형 특허를 구분해 말할 때 쓴다.",
     "parameters": {"type": "object", "properties": {"ingredient": _S, "include_combo": {"type": "boolean"}}, "required": ["ingredient"]}},
    {"name": "patent_link", "description": "성분의 허가특허연계 공개 목록: 통지의약품(제네릭 허가 신청 통지 — 건수·함량·제형·신청일, 회사명 비공개)과 우선판매품목허가(우판권 — 품목·업체·동일의약품 판매금지 기간·진행 중 여부).",
     "parameters": {"type": "object", "properties": {"ingredient": _S}, "required": ["ingredient"]}},
    {"name": "pms_info", "description": "성분 단일제 품목의 재심사(PMS) 구분·시작일·종료일(식약처 재심사 품목현황의 공식 종료일, 없으면 시작일+기간 계산)·진행 중 여부. 재심사 중에는 같은 성분 제네릭 허가가 어렵다.",
     "parameters": {"type": "object", "properties": {"ingredient": _S, "company": _S}, "required": ["ingredient"]}},
    {"name": "entry_timing", "description": "제네릭이 가장 빨리 나올 수 있는 시점을 규칙대로 계산: 물질특허(물질기타 포함) 만료·재심사 종료(공식)·신약 자료보호 종료 중 가장 늦은 날 + 우판권 판매금지 기간. 회피 가능할 수 있는 염·결정형·용도 특허와 부분 자료보호는 따로. 진입 시점은 직접 계산하지 말고 이 도구로.",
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
