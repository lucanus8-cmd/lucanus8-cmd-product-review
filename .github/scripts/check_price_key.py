"""약가 줄 중 성분키가 없는 줄이 왜 없는지 본다 — 읽기만(사이트·시트에 쓰지 않음). 금액은 적지 않는다."""
import re
import sys
import warnings
import logging
from collections import Counter

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
sys.path.insert(0, ".")
import pandas as pd  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import scout_sources as ss  # noqa: E402

P = ss.SD / "price.parquet"
cols = pq.ParquetFile(P).schema_arrow.names
print("약가 칸:", [c for c in cols if c != "금액"])
use = [c for c in ("제품코드", "제품명", "업체명", "주성분명", "제제코드", "투여", "급여구분", "분류", "적용일자", "_key", "_core") if c in cols]
pr = pd.read_parquet(P, columns=use)
key = pr["_key"].astype(str) if "_key" in pr.columns else ss.ing_key_series(pr["주성분명"])
nok = key.str.len() == 0
print(f"전체 {len(pr):,}줄 · 키 없음 {int(nok.sum()):,}줄 ({100 * nok.mean():.1f}%) · 제품코드 {pr['제품코드'].nunique():,}개 "
      f"(키 없는 줄의 제품코드 {pr.loc[nok, '제품코드'].nunique():,}개)")


def pct(a, b):
    return f"{a:,}/{b:,} ({(100 * a / b if b else 0):.1f}%)"


ing = pr["주성분명"].astype(str).str.strip()
kinds = pd.Series("기타", index=pr.index)
kinds[ing.isin(["", "nan", "None"])] = "주성분명 비어 있음"
kinds[(kinds == "기타") & ing.str.contains(r"[가-힣]") & ~ing.str.contains(r"[A-Za-z]{3,}")] = "한글만"
kinds[(kinds == "기타") & ~ing.str.contains(r"[A-Za-z]{3,}") & ing.str.contains(r"\d")] = "숫자·코드만"
kinds[(kinds == "기타") & ing.str.contains(r"[A-Za-z]{3,}")] = "영문 있음(키가 만들어져야 함)"
print("\n① 키 없는 줄의 주성분명 모양")
for k, n in kinds[nok].value_counts().items():
    print(f"   {k:<20} {pct(int(n), int(nok.sum()))}")
for k in kinds[nok].unique():
    ex = Counter(ing[nok & (kinds == k)]).most_common(12)
    print(f"   · {k} 예: " + "; ".join(f"{x[:28]}({c})" for x, c in ex))

for c in ("분류", "투여", "급여구분"):
    if c in pr.columns:
        print(f"\n② 키 없는 줄의 '{c}' (상위)")
        a = pr.loc[nok, c].astype(str).value_counts().head(12)
        t = pr[c].astype(str).value_counts()
        for v, n in a.items():
            print(f"   {v[:30]:<30} 키 없음 {n:,} / 그 값 전체 {int(t.get(v, 0)):,} ({100 * n / max(1, t.get(v, 0)):.0f}%)")

# 제품코드 앞자리(보험코드 체계: 6xxxx 약, 그 밖은 치료재료 등) 분포
pc = pr["제품코드"].astype(str).str.strip()
print("\n③ 제품코드 첫 자리 (키 없음 / 전체)")
for d, n in pc[nok].str[:1].value_counts().head(10).items():
    print(f"   '{d}'  {n:,} / {int((pc.str[:1] == d).sum()):,}")

# 최신 고시만 보면?
if "적용일자" in pr.columns:
    d = pd.to_datetime(pr["적용일자"], errors="coerce")
    last = d.max()
    cur = d == last
    print(f"\n④ 가장 최근 적용일자({str(last)[:10]}) 줄만: 키 없음 {pct(int((nok & cur).sum()), int(cur.sum()))}")
    yr = d.dt.year
    print("   연도별 키 없음 비율:", {int(y): f"{100 * nok[yr == y].mean():.0f}%" for y in sorted(yr.dropna().unique())[-8:]})

# 허가 보험코드(EDI)로는 이어지나
ap = ss.load_approval()
if "보험코드(EDI)" in ap.columns:
    edi = set()
    for v in ap["보험코드(EDI)"].dropna().astype(str):
        edi |= set(re.findall(r"\d{9}", v))
    on = pc.isin(edi)
    print(f"\n⑤ 허가 자료의 보험코드(EDI)와 제품코드가 같은 줄: 키 없음 줄 중 {pct(int((nok & on).sum()), int(nok.sum()))} · "
          f"키 있는 줄 중 {pct(int((~nok & on).sum()), int((~nok).sum()))}")
    # 보험코드로 이은 허가 품목의 영문 성분 → 키가 만들어지나
    ap2 = ap[["보험코드(EDI)", "주성분(영문)", "_key"]].dropna(subset=["보험코드(EDI)"]).copy()
    ap2["c"] = ap2["보험코드(EDI)"].astype(str).str.findall(r"\d{9}")
    ap2 = ap2.explode("c")
    m = dict(zip(ap2["c"], ap2["_key"].astype(str)))
    got = pc[nok].map(m).fillna("")
    print(f"   보험코드로 허가 성분키를 받아 오면 키가 생기는 줄: {pct(int((got.str.len() > 0).sum()), int(nok.sum()))}")
print("\n⑥ 키 없는 줄의 제품명 예 (줄 수 많은 순)")
print("   " + "; ".join(f"{x[:24]}({c})" for x, c in Counter(pr.loc[nok, '제품명'].astype(str)).most_common(25)))

# ⑦ 메울 수 있나: 주성분코드 · 같은 제품코드의 다른 줄
print("\n⑦ 키 없는 줄을 메울 수 있나")
code = pr["주성분코드"].astype(str).str.strip() if "주성분코드" in pr.columns else pd.Series("", index=pr.index)
has_code = ~code.isin(["", "nan", "None"])
print(f"   주성분코드가 있는 줄: 키 없음 중 {pct(int((nok & has_code).sum()), int(nok.sum()))}")
c2key = (pd.DataFrame({"c": code[~nok & has_code], "k": key[~nok & has_code]}).drop_duplicates("c").set_index("c")["k"])
by_code = code[nok].map(c2key).fillna("")
p2key = (pd.DataFrame({"p": pc[~nok], "k": key[~nok]}).drop_duplicates("p").set_index("p")["k"])
by_prod = pc[nok].map(p2key).fillna("")
either = (by_code.str.len() > 0) | (by_prod.str.len() > 0)
print(f"   같은 주성분코드의 다른 줄에서 키를 받으면: {pct(int((by_code.str.len() > 0).sum()), int(nok.sum()))}")
print(f"   같은 제품코드의 다른 줄에서 키를 받으면: {pct(int((by_prod.str.len() > 0).sum()), int(nok.sum()))}")
print(f"   둘 중 하나라도: {pct(int(either.sum()), int(nok.sum()))} → 남는 줄 {int((~either).sum()):,}")
rest = nok.copy(); rest[nok] = ~either.values
print("   그래도 남는 줄 제품코드 첫 자리:", dict(pc[rest].str[:1].value_counts().head(8)))
print("   그래도 남는 줄 급여구분:", dict(pr.loc[rest, "급여구분"].astype(str).value_counts().head(5)))
print("   그래도 남는 줄 제품명 예: " + "; ".join(f"{x[:22]}({c})" for x, c in Counter(pr.loc[rest, '제품명'].astype(str)).most_common(15)))
# 어떤 원본 파일(적용일자)에서 주성분명이 빠졌나
if "적용일자" in pr.columns:
    dd = pd.to_datetime(pr["적용일자"], errors="coerce").dt.strftime("%Y-%m")
    t = pd.DataFrame({"m": dd, "nok": nok}).groupby("m")["nok"].agg(["sum", "count"])
    t = t[t["count"] > 0]
    print("   적용 월별 키 없음(최근 24개월): " + ", ".join(f"{m}:{int(r['sum'])}/{int(r['count'])}" for m, r in t.tail(24).iterrows()))
