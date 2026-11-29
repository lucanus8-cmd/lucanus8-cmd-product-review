"""진입 시점이 틀린 성분의 특허 줄을 좁혀 펼쳐 본다 (공개 특허·허가 자료만, 사이트에 쓰지 않음)."""
import os, re, sys, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import pandas as pd
import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import ai_patent as P
from core import ai_tools_v2 as at

pt = ss.load_patent()
print("특허 표 칸:", [c for c in pt.columns][:30])
for ing, brand in [x.split(":") for x in (os.environ.get("DBG_ING") or "다파글리플로진:포시가").split(",")]:
    print(f"\n════ {ing} ({brand})")
    keys, cores = P._cores(ing)
    codes, names, oco = P._originals(keys)
    print("성분키", keys, "· 핵심", cores, "· 오리지널", oco, sorted(names)[:6])
    # ① entry_timing 이 실제로 쓰는 줄 (단일·등재·죽지 않음·오리지널 품목)
    sub = pt[pt["_key"].isin(keys)]
    sub = sub[sub["_single"]] if "_single" in sub.columns else sub
    gone = sub["DOMESTIC_PATENT_STATUS"].astype(str).str.contains(r"무효|취하|포기|거절|각하|실효|말소|등록료", na=False)
    lm = ss.listed_patent_mask(sub)
    om = sub["품목명"].astype(str).str.replace(r"\s+", "", regex=True).isin(names)
    print(f"① 단일 줄 {len(sub)} · 등재 {int(lm.sum())} · 죽은 {int(gone.sum())} · 오리지널 품목 {int(om.sum())}")
    for no, g in sub[om].groupby("DOMESTIC_PATENT_NO", sort=False):
        t = str(g["DOMESTIC_INVN_NM"].dropna().iloc[0])[:40] if g["DOMESTIC_INVN_NM"].notna().any() else ""
        print(f"   {no} [{g['PATENT_GB_CODE'].iloc[0]}] 만료 {str(g['_exp'].max())[:10]} 상태 {sorted(set(g['DOMESTIC_PATENT_STATUS'].astype(str)))} "
              f"등재 {bool(lm[g.index].any())} 품목 {sorted(set(g['품목명'].astype(str)))[:2]} 주성분 {str(g['주성분'].iloc[0])[:40] if '주성분' in g else ''} | {t}")
    # ② 상표명 품목의 모든 특허 줄 (성분키·단일 판정과 무관하게)
    b = pt[pt["품목명"].astype(str).str.contains(brand, regex=False)]
    print(f"② '{brand}' 품목 특허 줄 {len(b)} · 성분키 {sorted(set(b['_key'].astype(str)))} · 단일 {b['_single'].value_counts().to_dict() if '_single' in b else '-'}")
    lb = ss.listed_patent_mask(b)
    for no, g in b.groupby("DOMESTIC_PATENT_NO", sort=False):
        t = str(g["DOMESTIC_INVN_NM"].dropna().iloc[0])[:40] if g["DOMESTIC_INVN_NM"].notna().any() else ""
        print(f"   {no} [{g['PATENT_GB_CODE'].iloc[0]}] {P._kinds(str(g['PATENT_GB_CODE'].iloc[0]), t)} 만료 {str(g['_exp'].max())[:10]} "
              f"상태 {sorted(set(g['DOMESTIC_PATENT_STATUS'].astype(str)))} 등재 {bool(lb[g.index].any())} 키 {sorted(set(g['_key'].astype(str)))} "
              f"단일 {sorted(set(g['_single']))} 품목 {sorted(set(g['품목명'].astype(str)))[:2]} | {t}")
