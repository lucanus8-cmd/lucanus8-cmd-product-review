"""자료끼리 성분 연결(매칭)이 얼마나 맞는지 잰다 — 읽기만 한다(사이트·시트에 쓰지 않음).

사이트와 같은 연결 규칙을 그대로 쓴다.
  · 성분키 = 영문 성분명의 첫 단어(3자 이상, 대문자)                      scout_sources.ing_key
  · 한글 성분명 → 영문 키 = 허가·특허 단일제의 한글↔영문 짝(core.keys)    kor2engkey

적는 것: 개수·비율·성분 이름뿐. 매출 금액·약가 금액은 적지 않는다(매출은 '줄 수'로만 센다).
"""
import os
import re
import sys
import warnings
import logging
from collections import Counter

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
sys.path.insert(0, "v2")
sys.path.insert(0, ".")
import pandas as pd  # noqa: E402

import scout_sources as ss  # noqa: E402
ss._ensure = lambda *a, **k: None
from core import keys as K  # noqa: E402

from pathlib import Path  # noqa: E402
SD = ss.SD
SAVED = Path("saved_data")


def pct(a, b):
    return f"{a:,}/{b:,} ({(100 * a / b if b else 0):.1f}%)"


def eng_or_kor_key(sr, c2k):
    """사이트와 같은 순서: 영문 첫 단어 → 없으면 한글 핵심 이름을 대응표로."""
    k = ss.ing_key_series(sr.fillna(""))
    blank = k.str.len() == 0
    if blank.any():
        k.loc[blank] = ss.ing_core_series(sr[blank].fillna("")).map(c2k).fillna("")
    return k


print("═" * 70)
ap = ss.load_approval()
pt = ss.load_patent()
cl = ss.load_clinical()
import pyarrow.parquet as _pq  # noqa: E402
_pc = _pq.ParquetFile(SD / "price.parquet").schema_arrow.names
pr = pd.read_parquet(SD / "price.parquet", columns=[c for c in ("주성분명", "제품명", "_key") if c in _pc])
c2k, b2k = K.kor2engkey()
print(f"허가 {len(ap):,}줄 · 특허 {len(pt):,}줄 · 임상 {len(cl):,}줄 · 약가 {len(pr):,}줄 · 한글→영문 대응 {len(c2k):,}개")

# 허가: 정상(취소·취하 아닌) 단일제
st_col = next((c for c in ("상태", "취소/취하구분") if c in ap.columns), None)
live = ~ap[st_col].astype(str).str.contains("취소|취하", na=False) if st_col else pd.Series(True, index=ap.index)
single = ss.is_single_series(ap["주성분"], ap["주성분(영문)"])
apk = ap["_key"].astype(str)
base = ap[live & single & (apk.str.len() > 0)]
print(f"허가 정상·단일제 {len(base):,}품목 · 성분키 {base['_key'].nunique():,}개 · 영문 성분명이 비어 키가 없는 정상 단일제 "
      f"{int((live & single & (apk.str.len() == 0)).sum()):,}품목")

# ── ① 키 충돌: 한 키에 서로 다른 성분이 묶였나 ─────────────────────────────
print("\n① 키 충돌 — 같은 키(영문 첫 단어)에 서로 다른 성분이 묶인 경우")
SALTWORDS = set("""hydrochloride hcl sodium potassium calcium magnesium sulfate sulphate besylate besilate mesylate mesilate
maleate fumarate succinate tartrate citrate acetate phosphate bromide hydrobromide chloride hydrate monohydrate dihydrate
trihydrate hemihydrate sesquihydrate anhydrous tosylate tosilate nitrate lactate gluconate malate oxalate propanediol
dimethyl and with the micronized micronised as free base salt ester disodium dipotassium arginine lysine tromethamine
zinc l d dl""".split())


def second_word(e):
    toks = [t for t in re.split(r"[^a-z0-9]+", str(e).lower()) if t]
    rest = [t for t in toks[1:] if t not in SALTWORDS and not t.isdigit() and len(t) >= 3]
    return rest[0] if rest else ""


b = base.assign(_core=ss.ing_core_series(base["주성분"]), _w2=base["주성분(영문)"].map(second_word))
g = b.groupby("_key")
nc = g["_core"].nunique()
multi = nc[nc >= 2].index
print(f"   한글 핵심 이름이 2개 이상인 키: {len(multi):,} / {len(nc):,}")
# 영문 둘째 단어(염·수화물 말 뺀 것)가 서로 다른 키 = 다른 약일 가능성이 큰 것
w2 = g["_w2"].agg(lambda v: sorted({x for x in v if x}))
real = [k for k in multi if len(w2[k]) >= 2]
print(f"   그중 영문 둘째 단어까지 서로 다른 키(다른 약이 섞였을 가능성 큼): {len(real):,}")
rows = []
for k in real:
    sub = b[b["_key"] == k]
    rows.append((k, sub["_core"].nunique(), len(sub), sorted(Counter(sub["_core"]).items(), key=lambda x: -x[1])[:6]))
rows.sort(key=lambda x: -x[2])
for k, n, n_items, cores in rows[:45]:
    print(f"     {k:<14} 성분 {n}개 · 품목 {n_items:,}: " + ", ".join(f"{c}({m})" for c, m in cores))
affected = b[b["_key"].isin(real)]
print(f"   섞인 키에 걸린 정상 단일제 품목: {pct(len(affected), len(b))}")

# ── ② 연결률: 허가 성분키가 다른 자료에서도 잡히나 ───────────────────────────
print("\n② 연결률 — 허가 정상 단일제 성분키가 다른 자료에도 있나")
keys_all = set(base["_key"])
orig = base[base["신약구분"].astype(str).str.strip() == "신약"] if "신약구분" in base.columns else base.iloc[:0]
keys_new = set(orig["_key"])
pr_key = (pr["_key"].astype(str) if "_key" in pr.columns else ss.ing_key_series(pr["주성분명"]))
pt_key = pt["_key"].astype(str)
cl_name = next((c for c in ("성분명", "INGR_NAME") if c in cl.columns), None)
cl_key = eng_or_kor_key(cl[cl_name].astype(str), c2k) if cl_name else pd.Series(dtype=str)
SRC = {"약가": set(pr_key), "특허": set(pt_key), "임상": set(cl_key)}

sales = {}
for nm, f, ing in (("IQVIA", "iqvia.pkl", "성분명"), ("UBIST", "ubist.pkl", "성분")):
    p = SAVED / f
    if not p.exists():
        print(f"   {nm}: 파일 없음 — 건너뜀")
        continue
    d = pd.read_pickle(p)
    if ing not in d.columns:
        print(f"   {nm}: '{ing}' 칸 없음 — 건너뜀 (칸: {list(d.columns)[:12]})")
        continue
    s = d[ing].astype(str)
    del d
    kk = eng_or_kor_key(s, c2k)
    sales[nm] = (s, kk)
    SRC[nm] = set(kk)

for lab, ks in (("허가 정상 단일제 전체", keys_all), ("그중 신약(오리지널)", keys_new)):
    print(f"   [{lab}] 성분키 {len(ks):,}개")
    for nm, s_ in SRC.items():
        print(f"      {nm:<5} 에도 있음: {pct(len(ks & s_), len(ks))}")

# 반대로: 다른 자료의 성분이 허가와 이어지나
print("\n③ 반대 방향 — 다른 자료의 줄이 허가 성분키와 이어지나 (줄 수 기준)")
ap_keys = set(ap.loc[apk.str.len() > 0, "_key"].astype(str))
for nm, kser in (("약가", pr_key), ("특허", pt_key), ("임상", cl_key)):
    ok = kser.isin(ap_keys)
    print(f"   {nm:<5} 키 있음 {pct(int((kser.str.len() > 0).sum()), len(kser))} · 허가와 이어짐 {pct(int(ok.sum()), len(kser))}")
for nm, (s, kk) in sales.items():
    ok = kk.isin(ap_keys)
    print(f"   {nm:<5} 키 있음 {pct(int((kk.str.len() > 0).sum()), len(kk))} · 허가와 이어짐 {pct(int(ok.sum()), len(kk))}")
    miss = s[~ok]
    top = Counter(miss).most_common(25)
    print(f"      허가와 안 이어진 성분(줄 수 많은 순): " + "; ".join(f"{n[:30]}({c})" for n, c in top))

# ── ④ 특허: 다른 성분 오리지널에도 붙은 물질특허 ────────────────────────────
print("\n④ 특허 — 한 특허가 서로 다른 성분 단일제에 붙은 경우")
pts = pt[pt["_single"] & (pt_key.str.len() > 0)]
sub_m = ss.gb_mask(pts["PATENT_GB_CODE"], "물질")
pk = pts.groupby(pts["DOMESTIC_PATENT_NO"].astype(str))["_key"].nunique()
print(f"   특허 {len(pk):,}개 중 2개 이상 성분키에 붙은 특허: {pct(int((pk >= 2).sum()), len(pk))}")
pkm = pts[sub_m].groupby(pts.loc[sub_m, "DOMESTIC_PATENT_NO"].astype(str))["_key"].agg(lambda v: sorted(set(map(str, v))))
mm = pkm[pkm.map(len) >= 2]
print(f"   그중 물질특허(유형 칸 기준): {pct(len(mm), len(pkm))}")
codes, names, basis = ss.original_items()
on = pts["품목명"].astype(str).str.replace(r"\s+", "", regex=True).isin(names)
po = pts[on & sub_m].groupby(pts.loc[on & sub_m, "DOMESTIC_PATENT_NO"].astype(str))["_key"].agg(lambda v: sorted(set(map(str, v))))
mo = po[po.map(len) >= 2]
print(f"   오리지널 품목끼리 같은 물질특허를 나눠 가진 경우: {pct(len(mo), len(po))}")
for no, ks in list(mo.items())[:25]:
    t = pts.loc[pts["DOMESTIC_PATENT_NO"].astype(str) == no, "DOMESTIC_INVN_NM"].dropna().astype(str)
    print(f"     {no} {ks[:5]} | {(t.iloc[0] if len(t) else '')[:40]}")

# ── ⑤ 표본: 자주 보는 성분 ─────────────────────────────────────────────────
print("\n⑤ 표본 성분 — 자료별로 잡힌 수 (품목·줄 수만)")
SAMPLE = os.environ.get("MATCH_SAMPLE") or ("유파다시티닙,테고프라잔,엠파글리플로진,다파글리플로진,에독사반,아픽사반,미라베그론,비베그론,"
                                          "토파시티닙,아토르바스타틴,로수바스타틴,암로디핀,메트포르민,시타글립틴,인슐린글라진,"
                                          "테노포비르,에소메프라졸,세마글루타이드,리바록사반,텔미사르탄")
for q in SAMPLE.split(","):
    q = q.strip()
    k = c2k.get(ss.ing_core(q), "")
    if not k:
        hit = base[base["주성분"].astype(str).str.replace(r"\s+", "", regex=True).str.contains(q, regex=False)]
        k = hit["_key"].mode().iat[0] if len(hit) else ""
    if not k:
        print(f"   {q:<10} → 키 못 찾음")
        continue
    n_ap = int((base["_key"] == k).sum())
    cores = sorted(set(b.loc[b["_key"] == k, "_core"]))[:4]
    line = (f"   {q:<10} → {k:<14} 허가 단일제 {n_ap:>4} · 약가 {int((pr_key == k).sum()):>5} · 특허 {int((pt_key == k).sum()):>5}"
            f" · 임상 {int((cl_key == k).sum()):>4}")
    for nm, (s, kk) in sales.items():
        line += f" · {nm} {int((kk == k).sum()):>4}"
    print(line + (f"   ⚠ 같은 키 성분: {cores}" if len(cores) >= 2 else ""))
print("═" * 70)
