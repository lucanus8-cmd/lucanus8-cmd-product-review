"""진입 시점이 틀린 성분의 특허 줄을 그대로 펼쳐 본다 (공개 특허·허가 자료만, 사이트에 쓰지 않음)."""
import os, sys, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import pandas as pd
import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import ai_patent as P
from core import ai_tools_v2 as at

for ing in (os.environ.get("DBG_ING") or "다파글리플로진").split(","):
    print(f"\n════ {ing}")
    keys, cores = P._cores(ing)
    print("성분키", keys, "· 핵심", cores)
    codes, names, oco = P._originals(keys)
    print("오리지널 회사", oco, "· 품목", sorted(names)[:8], "· 코드", sorted(codes)[:8])
    ap = at._ap_rows(keys, ["품목기준코드", "품목명", "업체명", "허가일자", "신약구분", "주성분"])
    ap = ap[ap["신약구분"].astype(str).str.strip() == "신약"]
    print("신약 품목:")
    for _, r in ap.sort_values("허가일자").head(12).iterrows():
        print("   ", r["허가일자"], r["업체명"], r["품목명"][:30], "|", str(r["주성분"])[:60], "| 단일", bool(at._single(ap.loc[[_]]).iloc[0]))
    pt = ss.load_patent()
    sub = pt[pt["_key"].isin(keys)].copy()
    sub["_listed"] = ss.listed_patent_mask(sub).values
    cols = [c for c in ("품목명", "품목기준코드", "주성분", "_single", "_key") if c in sub.columns]
    print(f"특허 줄 {len(sub)} · 칸 {list(pt.columns)[:40]}")
    for no, g in sub.groupby("DOMESTIC_PATENT_NO", sort=False):
        t = str(g["DOMESTIC_INVN_NM"].dropna().iloc[0])[:45] if g["DOMESTIC_INVN_NM"].notna().any() else ""
        print(f" ▸ {no} [{g['PATENT_GB_CODE'].iloc[0]}] {P._kinds(str(g['PATENT_GB_CODE'].iloc[0]), t)} 만료 {g['_exp'].max()} "
              f"상태 {set(g['DOMESTIC_PATENT_STATUS'].astype(str))} 등재 {g['_listed'].any()} | {t}")
        for _, r in g.head(4).iterrows():
            print("      ", " | ".join(str(r[c])[:50] for c in cols))
