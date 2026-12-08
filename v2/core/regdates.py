"""재심사 종료일(공식)·자료보호 종료일 — 식약처 의약품안전나라 공개 목록.

로봇(fetch-patentlink)이 매일 data 가지 plink/ 에 저장한다.
  · reexam.csv       재심사 품목현황 (품목기준코드 · 재심사구분 · 재심사시작일 · 재심사종료일)
  · dataprotect.csv  자료보호의약품 및 자료인용 품목현황 (품목기준코드 · 구분 · 자료보호 구분 · 시작일 · 종료일)
품목기준코드로 허가 자료와 이어 성분키(단일제 품목)별 가장 늦은 종료일을 만든다(작은 표).
자료를 못 받으면 None — 화면·AI 는 예전처럼 돈다.
"""
import pandas as pd
import streamlit as st

import scout_sources as ss
from core import data


def _plink(name):
    from core.ai_patent import _plink_df       # 통지·우판과 같은 받기(12시간마다 새로)
    return _plink_df(name)


def _code(df):
    return df["품목기준코드"].astype(str).str.strip() if "품목기준코드" in df.columns else pd.Series("", index=df.index)


def protect_whole(dp):
    """성분 자체를 막는 자료보호(신약) — '자료 인용' 품목과 효능·용법 추가 등 부분 보호는 뺀다."""
    k = dp.get("자료보호 구분", pd.Series("", index=dp.index)).astype(str)
    g = dp.get("구분", pd.Series("", index=dp.index)).astype(str)
    return k.str.contains("신약", na=False) & ~(k.str.contains("인용", na=False) | g.str.contains("인용", na=False))


def reexam_whole(df, col="재심사구분"):
    """성분 자체를 막는 재심사 — 신약(6년)·희귀의약품(10년)과 그 잔여기간 품목.
    새 효능·용법 추가 등으로 받은 4년 재심사는 그 부분만 막으므로 뺀다."""
    k = df.get(col, pd.Series("", index=df.index)).astype(str)
    return k.str.contains(r"(?:6|10)\s*년", na=False, regex=True)


def official_rows(codes):
    """품목기준코드 목록 → (재심사 줄, 자료보호 줄). 자료가 없으면 빈 표."""
    codes = {str(c).strip() for c in codes if str(c).strip()}
    out = []
    for name in ("reexam", "dataprotect"):
        try:
            df = _plink(name)
            out.append(df[_code(df).isin(codes)].copy())
        except Exception:
            out.append(pd.DataFrame())
    return out[0], out[1]


@st.cache_data(show_spinner=False, max_entries=2, ttl=6 * 3600)
def _by_key(_ap_mt, _rx_mt, _dp_mt):
    A = data.approval()
    if not A:
        return None
    ap = data.q(f'SELECT CAST("품목기준코드" AS VARCHAR) AS c, CAST("주성분" AS VARCHAR) AS i, '
                f'CAST("주성분(영문)" AS VARCHAR) AS e, _k FROM {A}')
    ap = ap[ss.is_single_series(ap["i"].fillna(""), ap["e"].fillna("")) & (ap["_k"].astype(str).str.len() > 0)]
    c2k = dict(zip(ap["c"].astype(str).str.strip(), ap["_k"].astype(str)))

    def per(df, col, mask=None):
        if df is None or df.empty or col not in df.columns:
            return pd.Series(dtype="datetime64[ns]")
        d = df if mask is None else df[mask]
        s = pd.DataFrame({"k": _code(d).map(c2k), "d": pd.to_datetime(d[col], errors="coerce")}).dropna()
        return s.groupby("k")["d"].max()

    rx, dp = _plink("reexam"), _plink("dataprotect")
    return pd.DataFrame({"재심사종료": per(rx, "재심사종료일", reexam_whole(rx)),
                         "자료보호종료": per(dp, "자료보호 종료일", protect_whole(dp))})


def by_key():
    """성분키 → 재심사종료(공식)·자료보호종료(신약 자료보호). 못 받으면 None."""
    try:
        from core.ai_patent import _plink_file
        return _by_key(data._mtime(data.FILES["approval"]), _plink_file("reexam").stat().st_mtime,
                       _plink_file("dataprotect").stat().st_mtime)
    except Exception:
        return None
