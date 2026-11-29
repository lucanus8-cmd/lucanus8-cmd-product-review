"""AI 분석 (v2) — 임상 검색 도구: 임상 분석 화면의 '검색'·'분석' 조건을 그대로 AI 에게.

화면(views/clinical.py)은 임상 표 전체를 메모리에 올려 거른다. 여기서는 표를 올리지 않는다.
  ① SQL 로 '넉넉히' 먼저 거른다(화면 조건에 맞는 줄은 반드시 포함되게 — 띄어쓰기는 더 많이 지우고, 날짜는 넓게)
  ② 꺼낸 줄에 화면과 똑같은 코드로 한 번 더 정확히 거른다
  → 화면과 같은 줄, 메모리는 꺼낸 줄만큼만.
"""
import re

import pandas as pd

import scout_sources as ss
from core import data

DIS_COLS = ["TRGT_DISS_NM", "TRGT_DISS_CD_NM", "TRGT_DISS_DTL_CD_NM", "TRGT_DISS_DTL_ETC",
            "CLNC_TEST_TITLE", "IVSGT_PURPS"]
STEP_ORDER = ["생동", "1상", "1/2상", "2상", "2/3상", "3상", "4상"]
PERIODS = {"1주": 7, "1달": 30, "3달": 90, "1년": 365, "3년": 1095, "전체": None}
LIST_N, RANK_N, DEV_N = 15, 15, 10

# 파이썬 \s 가 지우는 글자를 모두 포함(조금 더 넓게) — SQL 에서 더 많이 지우면 '넉넉한' 거르기가 된다
_WS = r"[\s\x{0085}\x{00A0}\x{1680}\x{180E}\x{2000}-\x{200B}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}\x{FEFF}\x{001C}-\x{001F}]"

# ── 화면과 같은 규칙 (views/clinical.py 에서 그대로) ─────────────────────────
_STEP_ONE = re.compile(r"(\d)[ab]?상")
_STEP_MIX = re.compile(r"\d[ab]?/\d[ab]?상")


def step_bucket(v):
    t = str(v).strip()
    if "생동" in t:
        return "생동"
    if "연구자" in t or "연장" in t:
        return "제외"
    m = _STEP_ONE.fullmatch(t)
    if m:
        return m.group(1) + "상"
    if _STEP_MIX.fullmatch(t):
        return re.sub(r"[ab]", "", t)
    return "미분류"


def _terms(kw):
    return [re.sub(r"\s+", "", t).lower() for t in re.split(r"[,;\s]+", str(kw or "")) if t.strip()]


def _nospace(sr):
    return sr.astype(str).str.replace(r"\s+", "", regex=True)


def _dates(sr):
    """승인일 → 날짜. 꺼낸 줄의 첫 값 모양에 따라 결과가 바뀌지 않게: YYYYMMDD 먼저, 못 읽으면 다른 모양."""
    raw = sr.astype(object).where(sr.notna(), None)
    d = pd.to_datetime(raw, format="%Y%m%d", errors="coerce")
    rest = d.isna() & raw.notna()
    if rest.any():
        d[rest] = pd.to_datetime(raw[rest].astype(str), errors="coerce", format="mixed")
    return d


# ── SQL 조각 ────────────────────────────────────────────────────────────────
def _src():
    p = data.ensure("clinical")
    return f"read_parquet('{p.as_posix()}', file_row_number=true)" if p else None


def _loose(col):
    return f"lower(regexp_replace(coalesce(CAST(\"{col}\" AS VARCHAR), ''), '{_WS}', '', 'g'))"


def _date_loose(col, since):
    """since(YYYYMMDD) 이후로 '보이는' 줄 + 날짜 모양을 모르는 줄(정확한 판단은 꺼낸 뒤에)."""
    dg = f"regexp_replace(coalesce(CAST(\"{col}\" AS VARCHAR), ''), '[^0-9]', '', 'g')"
    return f"(length({dg}) < 8 OR length({dg}) > 14 OR left({dg}, 8) >= ?)", [since]


def clinical_search(disease_keywords="", keyword_mode="any", product_or_ingredient="", developer="",
                    steps=None, status=None, period="전체", _rows_out=None):
    """임상 분석 화면과 같은 조건으로 식약처 임상시험 승인 찾기 → 작은 요약.
    _rows_out(목록)을 주면 맞은 줄 번호(파일 안 순서)와 작년 같은 기간 줄 번호를 담는다 — 로봇 대조용."""
    S = _src()
    if S is None:
        return {"결과": "임상 자료 없음", "출처": "식약처 임상시험 승인"}
    have = set(data.cols("clinical"))
    dcol = "CLST_APRV_DT" if "CLST_APRV_DT" in have else None
    scol = "CLINIC_STEP_NM" if "CLINIC_STEP_NM" in have else None
    dis = [c for c in DIS_COLS if c in have]
    show = [c for c in ("CLST_APRV_DT", "CLINIC_STEP_NM", "STATUS", "제품명", "성분명", "TRGT_DISS_NM",
                        "TRGT_DISS_CD_NM", "원개발사", "CLNC_TEST_TITLE") if c in have]
    mode_all = str(keyword_mode or "").lower() in ("all", "and", "모두", "모두 포함(and)")
    period = period if period in PERIODS else "전체"
    days = PERIODS[period]
    steps = [s for s in (steps or []) if s in STEP_ORDER + ["미분류"]]
    status = [str(s) for s in (status or []) if str(s).strip()]

    # ① 넉넉히 거르기
    conds, prm = [], []
    terms = _terms(disease_keywords)
    if terms and dis:
        blob = "concat_ws(' ', " + ", ".join(_loose(c) for c in dis) + ")"
        parts = [f"contains({blob}, ?)" for _ in terms]
        conds.append("(" + (" AND " if mode_all else " OR ").join(parts) + ")")
        prm += terms
    pq = re.sub(r"\s+", "", str(product_or_ingredient or "")).lower()
    pcols = [c for c in ("제품명", "성분명") if c in have]
    if pq and pcols:
        conds.append("(" + " OR ".join(f"contains({_loose(c)}, ?)" for c in pcols) + ")")
        prm += [pq] * len(pcols)
    dev = str(developer or "").strip()
    if dev and "원개발사" in have:
        conds.append("contains(lower(coalesce(CAST(\"원개발사\" AS VARCHAR), '')), lower(?))")
        prm.append(dev)
    if status and "STATUS" in have:
        conds.append('list_contains(?, CAST("STATUS" AS VARCHAR))')
        prm.append(status)
    if scol and steps:
        vals = data.q(f'SELECT DISTINCT CAST("{scol}" AS VARCHAR) AS v FROM {S}')["v"]
        allst = set(steps) >= set(STEP_ORDER)       # 화면 '분석'에서 단계를 다 고른 것 = 연구자·연장만 뺌(미분류는 둠)
        keep = [v for v in vals.dropna() if step_bucket(v) != "제외" and (allst or step_bucket(v) in steps)]
        null_ok = allst or "미분류" in steps            # 빈 칸은 화면에서 '미분류'
        conds.append(f'(list_contains(?, CAST("{scol}" AS VARCHAR))' + (f' OR "{scol}" IS NULL)' if null_ok else ")"))
        prm.append(keep)
    if dcol and days is not None:
        since = (pd.Timestamp.now().normalize() - pd.Timedelta(days=365 + days + 2)).strftime("%Y%m%d")
        c, p = _date_loose(dcol, since)        # 작년 같은 기간까지 꺼낸다(비교용)
        conds.append(c)
        prm += p
    need = sorted(set(show) | set(dis) | {c for c in (scol, dcol) if c})
    sel = ", ".join(f'"{c}"' for c in need)
    df = data.q(f"SELECT file_row_number AS _r, {sel} FROM {S} WHERE {' AND '.join(conds) or 'TRUE'} ORDER BY _r", prm)
    df = df.set_index("_r")

    # ② 화면과 같은 코드로 정확히
    m = pd.Series(True, index=df.index)
    if terms and dis:
        # 빈 칸은 빈 글자로 (화면은 pandas 3 에서 빈 칸이 하나라도 있으면 그 줄 전체가 비어 버려 못 찾는다 — 그건 따라 하지 않음)
        b = df[dis[0]].fillna("").astype(str)
        for c in dis[1:]:
            b = b + " " + df[c].fillna("").astype(str)
        b = b.str.replace(r"\s+", "", regex=True).str.lower()
        hits = [b.str.contains(t, regex=False, na=False) for t in terms]
        h = hits[0]
        for x in hits[1:]:
            h = (h & x) if mode_all else (h | x)
        m &= h
    if pq and pcols:
        qn = re.sub(r"\s+", "", str(product_or_ingredient))
        pm = pd.Series(False, index=df.index)
        for c in pcols:
            pm |= _nospace(df[c]).str.contains(qn, case=False, na=False, regex=False)
        m &= pm
    if dev and "원개발사" in df.columns:
        m &= df["원개발사"].astype(str).str.contains(dev, case=False, na=False, regex=False)
    if status and "STATUS" in df.columns:
        m &= df["STATUS"].astype(str).isin(status)
    bk = df[scol].astype(str).map(step_bucket) if scol else pd.Series("미분류", index=df.index)
    if steps:
        m &= bk.ne("제외") & (bk.isin(steps) if not set(steps) >= set(STEP_ORDER) else True)
    d = _dates(df[dcol]) if dcol else pd.Series(pd.NaT, index=df.index)
    now = pd.Timestamp.now().normalize()
    if days is None:
        cur, prev = m, None
    else:
        cur = m & (d >= now - pd.Timedelta(days=days)) & (d <= now)
        prev = m & (d >= now - pd.Timedelta(days=365 + days)) & (d < now - pd.Timedelta(days=365))
    r = df[cur]
    rb, rd = bk[cur], d[cur]
    if _rows_out is not None:
        _rows_out += [list(map(int, r.index)), list(map(int, df.index[prev])) if prev is not None else None]

    out = {"검색 조건": {"적응증 키워드": terms, "키워드 조건": "모두 포함" if mode_all else "하나라도 포함",
                       "성분/제품/코드명": product_or_ingredient or "", "개발사": dev, "단계": steps or "전체",
                       "상태": status or "전체", "승인일 기간": period},
           "찾는 범위": "적응증 키워드는 대상질환명·분류·세부·기타 + 임상시험 제목·시험 목적을 합쳐 찾음(띄어쓰기 무시)",
           "건수": int(len(r))}
    if prev is not None:
        np_ = int(prev.sum())
        out["작년 같은 기간 건수"] = np_
        if np_ >= 5:
            out["작년 대비"] = f"{(len(r) - np_) / np_ * 100:+.0f}%"
    if r.empty:
        out["결과"] = "조건에 맞는 임상 없음 — 동의어를 쉼표로 더 넣고 '하나라도 포함'으로, 또는 기간을 넓혀 보세요"
        out["출처"] = "식약처 임상시험 승인"
        return out
    out["단계별"] = {k: int(v) for k, v in rb.replace({"제외": "연구자·연장"}).value_counts().items()}
    if "원개발사" in r.columns:
        dv = r["원개발사"].astype(str).str.strip()
        dv = dv[~dv.isin(["", "nan", "None"])]
        out["개발사 수"] = int(dv.nunique())
        out["개발사 상위"] = {k: int(v) for k, v in dv.value_counts().head(DEV_N).items()}
    if "성분명" in r.columns:
        named = r["성분명"].astype(str).str.contains("[가-힣]", regex=True, na=False)
        core = ss.ing_core_series(r["성분명"])
        rk = pd.DataFrame({"성분": core[named].values, "단계": rb[named].values})
        rk = rk[rk["성분"].astype(str).str.len() > 0]
        if not rk.empty:
            tot = rk["성분"].value_counts()
            out["성분별 상위"] = [{"성분": s, "건수": int(n),
                               "단계별": " · ".join(f"{k} {v}" for k, v in rk.loc[rk["성분"] == s, "단계"]
                                                 .replace({"제외": "연구자·연장"}).value_counts().items())}
                              for s, n in tot.head(RANK_N).items()]
        code = r[~named.values]
        out["코드명(성분 미확인) 건수"] = int(len(code))
        if len(code) and "TRGT_DISS_CD_NM" in code.columns:
            cls = code["TRGT_DISS_CD_NM"].astype(str).str.strip()
            cls = cls.mask(cls.isin(["", "nan", "None"]), "분류 미확인")
            out["코드명 질환 분류별"] = {k: int(v) for k, v in cls.value_counts().head(10).items()}
    lst = r.assign(_d=rd, _b=rb).sort_values("_d", ascending=False, kind="stable").head(LIST_N)

    def _s(v, n=None):
        t = "" if v is None or (isinstance(v, float) and v != v) else str(v).strip()
        t = "" if t in ("nan", "None", "NaT") else t
        return t if n is None or len(t) <= n else t[:n] + "…"
    out["최근 승인"] = [{"승인일": str(x["_d"].date()) if pd.notna(x["_d"]) else _s(x.get(dcol)),
                     "단계": _s(x.get(scol)), "제품/코드명": _s(x.get("제품명"), 40), "성분": _s(x.get("성분명"), 40),
                     "대상질환": _s(x.get("TRGT_DISS_NM"), 50), "개발사": _s(x.get("원개발사"), 30),
                     "시험 제목": _s(x.get("CLNC_TEST_TITLE"), 80)} for _, x in lst.iterrows()]
    out["출처"] = "식약처 임상시험 승인"
    return out


FUNCS = {"clinical_search": clinical_search}
_S = {"type": "string"}
TOOLS = [
    {"name": "clinical_search",
     "description": ("식약처 임상시험 승인을 조건으로 찾는다(임상 분석 화면과 같은 조건). 질환·적응증, 성분·제품·개발코드명, 개발사, "
                     "단계, 상태, 승인일 기간으로 거르고 건수·작년 같은 기간 대비·단계별·개발사 상위·성분별 상위·코드명(성분 미확인) 건수·"
                     "최근 승인 목록을 준다. 적응증 키워드는 대상질환·분류·세부·기타·시험 제목·시험 목적에서 띄어쓰기 무시로 찾는다. "
                     "같은 병의 다른 표현(예: 과민성방광, 요절박, 요실금)은 쉼표로 함께 넣고 keyword_mode='any'. "
                     "성분 하나의 요약만 필요하면 clinical_summary."),
     "parameters": {"type": "object", "properties": {
         "disease_keywords": {"type": "string", "description": "적응증 키워드, 쉼표로 여러 개 (예: '과민성방광, 요실금')"},
         "keyword_mode": {"type": "string", "enum": ["any", "all"], "description": "any=하나라도 포함(기본), all=모두 포함"},
         "product_or_ingredient": {"type": "string", "description": "성분명·제품명·개발코드 일부"},
         "developer": {"type": "string", "description": "개발사 이름 일부"},
         "steps": {"type": "array", "items": {"type": "string", "enum": STEP_ORDER + ["미분류"]},
                   "description": "볼 단계 (비우면 전체 — 연구자 임상·연장 포함. 7개 단계를 모두 고르면 연구자 임상·연장만 뺌)"},
         "status": {"type": "array", "items": _S, "description": "상태 값 (비우면 전체)"},
         "period": {"type": "string", "enum": list(PERIODS), "description": "승인일 기간 (기본 전체)"}}}},
]


def call(name, args):
    f = FUNCS.get(name)
    if not f:
        return {"오류": f"없는 도구: {name}"}
    try:
        return f(**(args or {}))
    except Exception as e:
        return {"오류": f"{type(e).__name__}: {str(e)[:150]}"}
