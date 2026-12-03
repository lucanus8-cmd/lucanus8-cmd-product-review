"""성분키 규칙 1판(지금) vs 2판(key_rules.py) 비교 — 읽기만(사이트·시트에 쓰지 않음). 금액은 적지 않는다.

보는 것
  ① 예전에 다른 약이 섞이던 키가 2판에서 어떻게 갈라지나
  ② 2판에서 '새로 합쳐지는' 키 (동의어표가 잘못 합치지 않았나 — 가장 중요)
  ③ 자료끼리 연결률 1판 → 2판
  ④ 2판에서도 허가와 안 이어지는 매출 성분
  ⑤ 표본 성분
"""
import os
import re
import sys
import warnings
import logging
from collections import Counter, defaultdict
from pathlib import Path

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
sys.path.insert(0, ".")
import pandas as pd  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import scout_sources as ss  # noqa: E402
import key_rules as KR  # noqa: E402

ss._ensure = lambda *a, **k: None
SD, SAVED = ss.SD, Path("saved_data")
OLD = ss.ing_key_series          # 1판
NEW = KR.ing_key_series          # 2판


def pct(a, b):
    return f"{a:,}/{b:,} ({(100 * a / b if b else 0):.1f}%)"


def read(name, cols):
    p = SD / f"{name}.parquet"
    have = pq.ParquetFile(p).schema_arrow.names
    return pd.read_parquet(p, columns=[c for c in cols if c in have])


ap = read("approval", ["주성분", "주성분(영문)", "품목명", "신약구분", "상태", "취소/취하구분"])
pt = read("patent", ["INGR_NAME", "INGR_ENG_NAME", "DOMESTIC_PATENT_NO"])
pr = read("price", ["주성분명", "제품코드"])
cl = read("clinical", ["성분명"])


def kmap(fn):
    """한글 핵심 이름 → 키 (사이트와 같은 방법, 키 함수만 바꿔서)."""
    keep = ss.ing_key_series
    ss.ing_key_series = fn
    try:
        return ss.build_kor_core_key_map([(ap["주성분"], ap["주성분(영문)"]), (pt["INGR_NAME"], pt["INGR_ENG_NAME"])])
    finally:
        ss.ing_key_series = keep


def keyed(sr_eng, fn, c2k, sr_kor=None):
    k = fn(sr_eng.fillna("").astype(str))
    blank = k.str.len() == 0
    src = sr_kor if sr_kor is not None else sr_eng
    if blank.any():
        k = k.copy()
        k.loc[blank] = ss.ing_core_series(src[blank].fillna("").astype(str)).map(c2k).fillna("")
    return k


c_old, c_new = kmap(OLD), kmap(NEW)
st_col = next((c for c in ("상태", "취소/취하구분") if c in ap.columns), None)
live = ~ap[st_col].astype(str).str.contains("취소|취하", na=False) if st_col else pd.Series(True, index=ap.index)
single = ss.is_single_series(ap["주성분"], ap["주성분(영문)"])
A = {"old": OLD(ap["주성분(영문)"].fillna("")), "new": NEW(ap["주성분(영문)"].fillna(""))}
core = ss.ing_core_series(ap["주성분"])
P = {"old": keyed(pt["INGR_ENG_NAME"], OLD, c_old, pt["INGR_NAME"]), "new": keyed(pt["INGR_ENG_NAME"], NEW, c_new, pt["INGR_NAME"])}
R = {"old": OLD(pr["주성분명"].fillna("")), "new": NEW(pr["주성분명"].fillna(""))}
C = {"old": keyed(cl["성분명"].astype(str), OLD, c_old), "new": keyed(cl["성분명"].astype(str), NEW, c_new)}
S = {}
for nm, f, col in (("IQVIA", "iqvia.pkl", "성분명"), ("UBIST", "ubist.pkl", "성분")):
    p = SAVED / f
    if p.exists():
        d = pd.read_pickle(p)
        if col in d.columns:
            s = d[col].astype(str)
            S[nm] = (s, keyed(s, OLD, c_old), keyed(s, NEW, c_new))
        del d
base = live & single
print(f"허가 정상 단일제 {int(base.sum()):,}품목 · 성분키 1판 {A['old'][base].nunique():,}개 → 2판 {A['new'][base].nunique():,}개")

# ① 예전에 섞이던 키가 어떻게 갈라지나
print("\n① 예전에 다른 약이 섞이던 키 → 2판에서")
for ok in ["SODIUM", "CALCIUM", "MAGNESIUM", "POTASSIUM", "ZINC", "HUMAN", "RECOMBINANT", "PURIFIED", "ANHYDROUS",
           "DILUTE", "ETHYL", "FERRIC", "FRESH", "RED", "INSULIN", "TENOFOVIR", "AMLODIPINE", "CHOLINE", "ISOSORBIDE"]:
    m = base & (A["old"] == ok)
    if not m.any():
        continue
    g = pd.DataFrame({"k": A["new"][m], "c": core[m]}).groupby("k")["c"].agg(lambda v: (len(v), Counter(v).most_common(1)[0][0]))
    g = sorted(g.items(), key=lambda x: -x[1][0])
    print(f"   {ok} ({int(m.sum())}품목) → {len(g)}개: " + ", ".join(f"{k}[{c}]({n})" for k, (n, c) in g[:10])
          + (" …" if len(g) > 10 else ""))

# ② 2판에서 새로 합쳐진 키 (여러 1판 키가 한 2판 키로) — 모든 자료를 합쳐 본다
print("\n② 2판에서 '새로 합쳐진' 키 — 서로 다른 1판 키가 한 키로 모인 경우 (잘못 합쳤는지 눈으로 확인)")
pairs = defaultdict(Counter)
for o, n in [(A["old"], A["new"]), (P["old"], P["new"]), (R["old"], R["new"]), (C["old"], C["new"])] + \
        [(v[1], v[2]) for v in S.values()]:
    df = pd.DataFrame({"o": o, "n": n})
    df = df[(df["o"].str.len() > 0) & (df["n"].str.len() > 0)]
    for (oo, nn), c in df.value_counts().items():
        pairs[nn][oo] += int(c)
merged = {n: c for n, c in pairs.items() if len(c) >= 2}
print(f"   {len(merged):,}개")
for n, c in sorted(merged.items(), key=lambda x: -sum(x[1].values()))[:70]:
    print(f"     {n:<24} ← " + ", ".join(f"{o}({v:,})" for o, v in c.most_common(6)))

# ③ 연결률
print("\n③ 연결률 1판 → 2판")
for lab, msk in (("허가 정상 단일제", base),
                 ("그중 신약", base & (ap["신약구분"].astype(str).str.strip() == "신약") if "신약구분" in ap.columns else base)):
    ko, kn = set(A["old"][msk]) - {""}, set(A["new"][msk]) - {""}
    line = f"   [{lab}] 성분키 {len(ko):,} → {len(kn):,} · 다른 자료에도 있음:"
    for nm, d in (("약가", R), ("특허", P), ("임상", C)):
        line += f" {nm} {100 * len(ko & set(d['old'])) / len(ko):.1f}→{100 * len(kn & set(d['new'])) / len(kn):.1f}%"
    for nm, (s, o, n) in S.items():
        line += f" {nm} {100 * len(ko & set(o)) / len(ko):.1f}→{100 * len(kn & set(n)) / len(kn):.1f}%"
    print(line)
ao, an = set(A["old"]) - {""}, set(A["new"]) - {""}
print("   다른 자료의 줄 → 허가와 이어짐 (줄 수):")
for nm, d in (("약가", R), ("특허", P), ("임상", C)):
    print(f"      {nm:<5} {pct(int(d['old'].isin(ao).sum()), len(d['old']))} → {pct(int(d['new'].isin(an).sum()), len(d['new']))}")
for nm, (s, o, n) in S.items():
    print(f"      {nm:<5} {pct(int(o.isin(ao).sum()), len(o))} → {pct(int(n.isin(an).sum()), len(n))}")

# ④ 2판에서도 안 이어지는 매출 성분
print("\n④ 2판에서도 허가와 안 이어지는 매출 성분 (줄 수 많은 순)")
for nm, (s, o, n) in S.items():
    miss = s[~n.isin(an)]
    print(f"   {nm}: " + "; ".join(f"{x[:30]}({c})" for x, c in Counter(miss).most_common(30)))

# ⑤ 표본
print("\n⑤ 표본 — 2판 키와 자료별 수 (괄호 안은 1판)")
SAMPLE = (os.environ.get("MATCH_SAMPLE") or "유파다시티닙,테고프라잔,엠파글리플로진,다파글리플로진,에독사반,아픽사반,미라베그론,비베그론,"
          "토파시티닙,아토르바스타틴,로수바스타틴,암로디핀,에스암로디핀,메트포르민,시타글립틴,인슐린글라진,인슐린아스파트,"
          "테노포비르디소프록실,테노포비르알라페나미드,에스오메프라졸,세마글루티드,리바록사반,텔미사르탄,아세트아미노펜,"
          "히알루론산나트륨,알렌드론산나트륨,콜린알포세레이트").split(",")
for q in SAMPLE:
    q = q.strip()
    qc = ss.ing_core(q)
    m = base & (core == qc)
    if not m.any():
        m = base & core.str.startswith(qc)
    if not m.any():
        print(f"   {q:<14} 허가에서 못 찾음")
        continue
    kn = A["new"][m].mode().iat[0]
    ko = A["old"][m].mode().iat[0]
    line = f"   {q:<14} {ko}→{kn:<22} 허가 {int((base & (A['new'] == kn)).sum())}({int((base & (A['old'] == ko)).sum())})"
    for nm, d in (("약가", R), ("특허", P), ("임상", C)):
        line += f" · {nm} {int((d['new'] == kn).sum())}({int((d['old'] == ko).sum())})"
    for nm, (s, o, n) in S.items():
        line += f" · {nm} {int((n == kn).sum())}({int((o == ko).sum())})"
    print(line)
