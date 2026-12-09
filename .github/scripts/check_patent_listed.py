"""식약처 특허 자료의 '제품특허(그린리스트 등재)' vs '기타특허(미등재)' 현황 — 읽기만(사이트·시트에 쓰지 않음)."""
import re, sys, warnings, logging
from collections import Counter
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import pandas as pd
import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import ai_patent as P


def pct(a, b):
    return f"{a:,}/{b:,} ({(100 * a / b if b else 0):.1f}%)"


pt = ss.load_patent()
print("특허 자료 칸:", [c for c in pt.columns if not c.startswith("_")])
col = ss.PATENT_PAGE_COL
print(f"\n① 구분 칸({col}) 값 — 줄 수 / 서로 다른 특허 수")
for v, n in pt[col].astype(str).value_counts().items():
    print(f"   {v:<12} 줄 {n:,} · 특허 {pt.loc[pt[col].astype(str) == v, 'DOMESTIC_PATENT_NO'].nunique():,}")
pt = pt.assign(_listed=ss.listed_patent_mask(pt).values,
               _alive=ss.active_patent_mask(pt["DOMESTIC_PATENT_STATUS"]).values)
pn = pt["DOMESTIC_PATENT_NO"].astype(str)
both = set(pn[pt["_listed"]]) & set(pn[~pt["_listed"]])
print(f"   같은 특허가 어떤 품목엔 제품특허·다른 품목엔 기타특허로 붙은 경우: {len(both):,}개")

# 성분키별
g = pt[pt["_key"].astype(str).str.len() > 0].groupby("_key")
k = pd.DataFrame({"등재": g.apply(lambda d: d.loc[d["_listed"], "DOMESTIC_PATENT_NO"].nunique()),
                  "기타": g.apply(lambda d: d.loc[~d["_listed"], "DOMESTIC_PATENT_NO"].nunique()),
                  "기타_존속": g.apply(lambda d: d.loc[~d["_listed"] & d["_alive"], "DOMESTIC_PATENT_NO"].nunique())})
ap = pd.read_parquet(ss.SD / "approval.parquet", columns=["주성분", "주성분(영문)", "신약구분", "_key"])
new_keys = set(ap.loc[ap["신약구분"].astype(str).str.strip() == "신약", "_key"].astype(str)) - {""}
print(f"\n② 성분키별 (특허가 하나라도 있는 성분 {len(k):,}개)")
for lab, kk in (("전체", k), ("신약 성분", k[k.index.isin(new_keys)])):
    n = len(kk)
    print(f"   [{lab} {n:,}개] 등재만 있음 {pct(int(((kk['등재'] > 0) & (kk['기타'] == 0)).sum()), n)} · "
          f"기타만 있음 {pct(int(((kk['등재'] == 0) & (kk['기타'] > 0)).sum()), n)} · "
          f"둘 다 {pct(int(((kk['등재'] > 0) & (kk['기타'] > 0)).sum()), n)} · "
          f"존속 중 기타특허 있는 성분 {pct(int((kk['기타_존속'] > 0).sum()), n)}")
    if n:
        print(f"      기타특허 수(성분당): 중앙값 {kk['기타'].median():.0f} · 상위 10% {kk['기타'].quantile(.9):.0f} · 최대 {kk['기타'].max():,}")
print(f"   신약 성분인데 특허 자료에 아예 없는 성분: {len(new_keys - set(k.index)):,}개")

# 기타특허 성격·출원인
oth = pt[~pt["_listed"]].drop_duplicates("DOMESTIC_PATENT_NO")
kinds = Counter()
for code, t in zip(oth["PATENT_GB_CODE"].astype(str), oth.get("DOMESTIC_INVN_NM", pd.Series("", index=oth.index)).astype(str)):
    ks = [x for x in P._kinds(code, t) if not x.startswith("(")]
    kinds[ks[0] if ks else "기타"] += 1
print(f"\n③ 기타특허 {len(oth):,}개의 성격(유형 칸+발명의 명칭): " + ", ".join(f"{a} {b:,}" for a, b in kinds.most_common()))
lp = pt[pt["_listed"]].groupby("_key")["PATENTEE"].agg(lambda v: set(map(str, v)))
o2 = pt[~pt["_listed"] & pt["_key"].isin(lp.index)].drop_duplicates(["DOMESTIC_PATENT_NO", "_key"])
same = o2.apply(lambda r: str(r["PATENTEE"]) in lp.get(r["_key"], set()), axis=1)
print(f"   기타특허 중 그 성분 등재특허와 같은 특허권자(오리지널사로 보임): {pct(int(same.sum()), len(o2))} · 다른 회사: {pct(int((~same).sum()), len(o2))}")

# ④ 표본
print("\n④ 표본 성분 — 등재 / 기타(존속) · 기타특허 예")
for q in "유파다시티닙,테고프라잔,엠파글리플로진,다파글리플로진,에독사반,아픽사반,미라베그론,토파시티닙,리바록사반,세마글루티드,아토르바스타틴,비베그론".split(","):
    keys, _ = P._cores(q)
    sub = pt[pt["_key"].isin(keys) & pt["_single"]]
    L = sub[sub["_listed"]]["DOMESTIC_PATENT_NO"].nunique()
    O = sub[~sub["_listed"]].drop_duplicates("DOMESTIC_PATENT_NO")
    Oa = O[O["_alive"]]
    ex = "; ".join(f"{str(r['PATENTEE'])[:12]}·{str(r.get('DOMESTIC_INVN_NM', ''))[:22]}·{str(r['_exp'])[:4]}"
                   for _, r in Oa.sort_values("_exp", ascending=False).head(4).iterrows())
    print(f"   {q:<8} 등재 {L:>3} · 기타 {len(O):>3}(존속 {len(Oa):>3}) | {ex}")
