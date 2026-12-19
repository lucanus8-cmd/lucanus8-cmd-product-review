"""data 가지 kipris_timeline/ 정리: 사이트가 읽는 목록(index.csv)과 이번 달 KIPRIS 사용량(usage.json).
사용: python kipris_index.py <kipris_timeline 폴더> [이번 실행 정보 json]
  · index.csv  — 새 형식(요약 시트가 있는) 결과만: 성분, 한글명, 만든 날, 국내 출원 수
  · usage.json — {"2026-12": 사용 건수, ...}  이번 실행의 KIPRIS 호출 수를 더한다(저장본 사용은 세지 않음)
"""
import glob
import json
import os
import sys
from datetime import date

import pandas as pd

d = sys.argv[1]
rows = []
for p in sorted(glob.glob(os.path.join(d, "timeline_*.xlsx"))):
    try:
        x = pd.read_excel(p, sheet_name=None)
    except Exception as e:  # noqa: BLE001
        print("못 읽음:", os.path.basename(p), type(e).__name__)
        continue
    if "요약" not in x or "타임라인" not in x:
        continue                                        # 예전 형식은 사이트에 올리지 않는다
    info = {str(k): ("" if pd.isna(v) else str(v)) for k, v in x["요약"][["항목", "값"]].itertuples(index=False)}
    ing = os.path.basename(p)[len("timeline_"):-len(".xlsx")]
    lab = info.get("성분", ing)
    kor = lab.split(" (")[0] if " (" in lab else ing
    rows.append({"성분": ing, "한글명": kor, "만든 날": info.get("만든 날", ""), "국내 출원 수": len(x["타임라인"])})
pd.DataFrame(rows, columns=["성분", "한글명", "만든 날", "국내 출원 수"]).to_csv(os.path.join(d, "index.csv"), index=False, encoding="utf-8-sig")
print("index.csv:", len(rows), "성분")

up = os.path.join(d, "usage.json")
try:
    use = json.load(open(up, encoding="utf-8"))
except Exception:  # noqa: BLE001
    use = {}
mon = date.today().strftime("%Y-%m")
if mon not in use:
    # 사용량 기록을 시작한 달(2026-12)은 그 전까지 쓴 양(약 800건)을 넣어 둔다
    use[mon] = 800 if mon == "2026-12" else 0
by = use.get(f"{mon}_by_key")
if not isinstance(by, dict):
    by = {"1": int(use[mon])}                      # 키별 기록 전에는 전부 첫 번째 키 몫
meta = {}
if len(sys.argv) > 2 and os.path.exists(sys.argv[2]):
    try:
        meta = json.load(open(sys.argv[2], encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("사용량 못 더함:", type(e).__name__)
mk = meta.get("by_key") or ({"1": int(meta.get("calls", 0))} if meta.get("calls") else {})
for k, v in mk.items():
    by[str(k)] = int(by.get(str(k), 0)) + int(v)
use[f"{mon}_by_key"] = by
use[mon] = sum(int(v) for v in by.values())
if meta.get("nkeys"):
    use["nkeys"] = int(meta["nkeys"])
use["limit"] = 1000 * int(use.get("nkeys", 1) or 1)      # 키마다 무료 월 1,000건
json.dump(use, open(up, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("usage.json:", mon, use[mon], "· 키", use.get("nkeys", 1), "개 · 한도", use["limit"])
