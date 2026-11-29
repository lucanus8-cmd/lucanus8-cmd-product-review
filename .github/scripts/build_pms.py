"""재심사(PMS) 구글 시트(연차 보고 줄 11만여 줄)를 품목별 한 줄로 정리해 작은 CSV 로 만든다.

사이트(v2 AI 도구)는 이 파일만 읽어, 큰 시트를 통째로 읽을 때의 메모리(약 +177MB)를 쓰지 않는다.
정리 규칙은 v2/core/ai_patent.py 의 pms_summary 와 같다(로봇 대조로 확인).
공개 자료(식약처 재심사)만. 키는 GitHub 비밀값에서만 읽고 화면에 적지 않는다.

    GCP_SERVICE_ACCOUNT=… OUT=out/pms/pms_items.csv python .github/scripts/build_pms.py
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import gsheet  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.environ.get("OUT") or "out/pms/pms_items.csv"
META = os.path.splitext(OUT)[0] + "_meta.json"
KST = timezone(timedelta(hours=9))
COLS = ["ITEM_NAME", "ENTP_NAME", "ITEM_NO", "REEXAM_CODE_NM", "REEXAM_START_DATE",
        "YEAR_REPORT_DEADLINE_DATE", "RESULT_DATE", "REPORT_FLAG_NM"]


def _const(name):
    src = open(os.path.join(ROOT, "scout_sources.py"), encoding="utf-8").read()
    m = re.search(rf'^{name}\s*=\s*"([^"]+)"', src, re.M)
    if not m:
        raise RuntimeError(f"scout_sources.py 에서 {name} 을 못 찾음")
    return m.group(1)


def values_to_df(vals):
    """scout_sources._values_to_df 와 같은 규칙."""
    if not vals or len(vals) < 2:
        return pd.DataFrame()
    cols = [str(c).split("\n")[0].strip() for c in vals[0]]
    keep = [i for i, c in enumerate(cols) if c]
    cols = [cols[i] for i in keep]
    rows = [[(r[i] if i < len(r) else "") for i in keep] for r in vals[1:]]
    return pd.DataFrame(rows, columns=cols)


def _d(s):
    return pd.to_datetime(s, errors="coerce", format="mixed")


def pms_summary(rj):
    """연차 보고 줄 → 품목별 한 줄 (v2/core/ai_patent.pms_summary 와 같은 규칙)."""
    cols = [c for c in COLS if c in rj.columns]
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


def main():
    if not gsheet.available():
        print("[실패] 구글 키 없음 — 파일을 쓰지 않는다")
        return 1
    sid, tab = _const("REJDGE_SHEET_ID"), _const("REJDGE_TAB")
    api = gsheet.svc()
    vals = gsheet._call(api.spreadsheets().values().get(spreadsheetId=sid, range=tab,
                                                        valueRenderOption="FORMATTED_VALUE")).get("values", [])
    raw = values_to_df(vals)
    del vals
    print(f"재심사 시트 {len(raw):,}줄 · 칸 {len(raw.columns)}개")
    if len(raw) < 50000 or "ITEM_NAME" not in raw.columns:
        print("[실패] 줄이 너무 적거나 품목명 칸이 없다 — 시트가 바뀌었을 수 있어 파일을 쓰지 않는다")
        return 1
    s = pms_summary(raw)
    if len(s) < 1000:
        print(f"[실패] 품목이 {len(s)}개뿐 — 파일을 쓰지 않는다")
        return 1
    out = s.copy()
    for c in ("시작", "마지막 보고기한", "결과일"):
        out[c] = out[c].dt.strftime("%Y-%m-%d").fillna("")
    out = out.sort_values("_n", kind="stable")
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    out.to_csv(OUT, index=False, encoding="utf-8-sig")
    meta = {"fetched_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"), "sheet_rows": int(len(raw)),
            "items": int(len(out)), "구분": out["구분"].value_counts().head(10).to_dict()}
    with open(META, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False))
    print(f"파일 {OUT} · {os.path.getsize(OUT) / 1e3:.0f}KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
