"""종합분석 → 매출 '동일성분' 찾기: 예전(영문 첫 단어 SQL) vs 고친 것(key_rules 성분명 목록) 대조.
읽기만(사이트·시트에 쓰지 않음). 매출 금액은 적지 않는다 — 줄 수·성분명만."""
import os, re, sys, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import pandas as pd
import scout_sources as ss
ss._ensure = lambda *a, **k: None
import key_rules as KR
from core import data

def old_key(s):
    m = re.search(r"[A-Za-z]{3,}", str(s or ""))
    return m.group(0).upper() if m else ""

ap = pd.read_parquet(ss.SD / "approval.parquet", columns=["주성분", "주성분(영문)"])
core = ss.ing_core_series(ap["주성분"])

def keys_for(q, fn):
    """search.py 와 같은 순서: 검색어가 든 허가 성분 + 같은 한글 핵심 이름의 허가 성분 → 키."""
    ks = set()
    if re.search(r"[A-Za-z]", q) and fn(q):
        ks.add(fn(q))
    hit = ap[ap["주성분"].astype(str).str.contains(q, regex=False) |
             ap["주성분(영문)"].astype(str).str.lower().str.contains(q.lower(), regex=False)]
    ks |= {fn(x) for x in hit["주성분(영문)"].dropna() if fn(x)}
    c = ss.ing_core(q)
    if len(c) >= 2:
        ks |= {fn(x) for x in ap.loc[core == c, "주성분(영문)"].dropna() if fn(x)}
    return {k for k in ks if k}

Q = (os.environ.get("MATCH_SAMPLE") or "인슐린글라진,인슐린아스파트,아세트아미노펜,히알루론산나트륨,알렌드론산나트륨,"
     "테노포비르알라페나미드,테노포비르디소프록실,에스암로디핀,암로디핀,아질사르탄,아토르바스타틴,로수바스타틴,"
     "에스오메프라졸,다파글리플로진,콜린알포세레이트,발프로산,폴리카르보필,트라스투주맙").split(",")
bad = 0
for src in ("IQVIA", "UBIST"):
    S, cfg, yr = data.sales(src)
    if not S:
        print(f"{src}: 자료 없음"); continue
    col = cfg["ing"]; I_ = f'CAST("{col}" AS VARCHAR)'
    print(f"\n══ {src} (동일성분 찾기: 줄 수 · 성분명 수) ══")
    for q in Q:
        q = q.strip()
        ko, kn = keys_for(q, old_key), keys_for(q, KR.ing_key)
        o = data.q(f"SELECT {I_} AS n FROM {S} WHERE list_contains(?, upper(regexp_extract({I_}, '([A-Za-z]{{3,}})', 1)))",
                   [sorted(ko)]) if ko else pd.DataFrame({"n": []})
        names = data.names_for_keys(src.lower(), col, kn)
        n = data.q(f"SELECT {I_} AS n FROM {S} WHERE list_contains(?, {I_})", [names]) if names else pd.DataFrame({"n": []})
        on, nn = set(o["n"].dropna()), set(n["n"].dropna())
        gain, lost = sorted(nn - on), sorted(on - nn)
        print(f"  {q:<14} 예전 {len(o):>5}줄/{len(on):>3}성분 {sorted(ko)[:3]} → 고침 {len(n):>5}줄/{len(nn):>3}성분 {sorted(kn)[:3]}")
        if gain:
            print(f"      + 새로 찾음: " + "; ".join(x[:40] for x in gain[:8]) + (" …" if len(gain) > 8 else ""))
        if lost:
            print(f"      − 이제 안 찾음: " + "; ".join(x[:40] for x in lost[:8]) + (" …" if len(lost) > 8 else ""))
print("\n끝")
