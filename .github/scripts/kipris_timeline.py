"""성분 1개의 국내 특허 타임라인 그림(1차본) — KIPRIS 서지상세 + 구글 특허(미국 등재 특허의 한국 패밀리) + 식약처·FDA 허가일.

  - 용도 특허만이 아니라 물질·결정형·제형·제법·복합제까지 넓게 모은다.
      ① 성분명 검색(전체 문서)  ② 그린리스트(제품특허·기타특허)  ③ 미국 Orange Book 특허의 한국 패밀리(구글 특허)
      ④ 물질특허 청구항 1항의 한글 화학명 조각으로 청구항 검색  ⑤ 같은 출원인 + 계열·적응증 낱말(발명의 명칭)
  - 넣는 기준(증거): 성분명·화학명이 명칭/초록/청구항에 있음, 또는 위 특허들의 분할·패밀리.
      같은 출원인 + 명칭에 계열·적응증 낱말만 있으면 '확인 필요' 묶음으로 따로.
  - 그림은 묶음별: 물질 / 용도 / 기타(결정형·제형·제법·복합제) / 확인 필요. 묶음 안에서 원출원 → 분할출원을 한 줄씩.
  - 막대: 등록·유효(초록), 심사 중·공개(노랑, 오늘까지 화살표), 끝난 출원(회색). 거절·취하 날짜는 아직 없음(1차본).
출력: OUT/timeline_<성분>.png, OUT/timeline_<성분>.xlsx    (공개 자료만, KIPRIS 키는 출력 안 함)
"""
import os
import re
import sys
from datetime import date

import pandas as pd

sys.path.insert(0, ".github/scripts")
sys.path.insert(0, ".")
import kipris_pilot as K  # noqa: E402

ING = os.environ.get("ING", "vibegron")
PREP = os.environ.get("PREP", "out/kipris_prep")
OUT = os.environ.get("OUT", "out/kipris_timeline")
CAND_MAX = int(os.environ.get("CAND_MAX") or "35")   # 후보 서지상세 최대 건수
TODAY = pd.Timestamp(date.today())
GENERIC = re.compile(r"^(헤테로|사이클|시클로|싸이클|아릴|알킬|알콕시|알케닐|알키닐|페닐|벤질|아미노|카르보닐|카복실|카르복실|하이드록시$|히드록시$|메틸|에틸|프로필|부틸)"
                     r"|사이클릭$|시클릭$|헤테로아릴|헤테로사이클|헤테로시클")
CATS = ["물질", "용도", "기타", "확인 필요"]
CAT_TITLE = {"물질": "물질특허", "용도": "용도·용량 특허", "기타": "기타 (결정형·제형·제법·복합제)", "확인 필요": "확인 필요 (같은 출원인·계열)"}
CAT_BG = {"물질": "#e8eef9", "용도": "#e9f4ea", "기타": "#fbf1e3", "확인 필요": "#f1f1f1"}
CAT_FG = {"물질": "#1a237e", "용도": "#2e7d32", "기타": "#a85d00", "확인 필요": "#666666"}


def d8(x):
    x = re.sub(r"\D", "", str(x or ""))
    return pd.Timestamp(f"{x[:4]}-{x[4:6]}-{x[6:8]}") if len(x) >= 8 else pd.NaT


def category(typ, title, c1):
    """물질 / 용도 / 기타 (규칙)."""
    if typ in ("물질형태(염·결정)", "제법"):
        return "기타"
    if typ == "물질" or re.search(r"(효능제|억제제|길항제|작용제)(로서|으로서)의", title or ""):
        return "물질"
    if typ == "복합제·병용":
        return "기타"
    if re.search(r"(치료|예방|개선)(용|하기 위한|하는 방법|를 위한|을 위한)|용도", (c1 or "") + " " + (title or "")):
        return "용도"
    return "기타"


def sub_kind(typ):
    return {"물질형태(염·결정)": "결정형·염", "제법": "제법", "복합제·병용": "복합제", "조성·제형": "제형"}.get(typ, "")


def summarize(title, c1, typ):
    """줄 요약: 청구항 1항의 용량·환자군 등 (규칙)."""
    s = re.sub(r"\s+", " ", c1 or "")
    bits = []
    doses = re.findall(r"(\d+(?:\.\d+)?)\s*(?:mg|밀리그램)", s)
    if doses:
        ds = sorted({float(v) for v in doses})
        bits.append(f"{ds[0]:g}mg" if len(ds) == 1 else f"{ds[0]:g}–{ds[-1]:g}mg")
    for w, lab in [("전립선", "BPH 환자"), ("디곡신", "디곡신 병용"), ("치료 경험", "치료 경험 환자"), ("방광출구", "방광출구폐쇄"),
                   ("결정", "결정형"), ("제조", "제조 방법")]:
        if w in s and lab not in bits:
            bits.append(lab)
            if len(bits) >= 3:
                break
    if not bits and sub_kind(typ):
        bits.append(sub_kind(typ))
    return ", ".join(bits) if bits else (title or "")[:24]


def main():
    os.makedirs(OUT, exist_ok=True)
    rd = lambda f: pd.read_csv(os.path.join(PREP, f), dtype=str).fillna("")
    terms, green, ob, rel = rd("terms.csv"), rd("greenlist.csv"), rd("orangebook.csv"), rd("relevance.csv")
    t = terms[terms["성분"] == ING]
    kor = K.KOR.get(ING, ING)
    names = [ING, kor] + [v for v in t.loc[t["종류"].str.contains("염|한글명"), "값"] if 3 <= len(v) <= 60]
    nnames = [K.norm(n) for n in names if len(K.norm(n)) >= 4]
    r_ = rel[rel["성분"] == ING]
    cls_w = [w for w in r_.loc[r_["종류"] == "계열·기전", "단어"] if re.search(r"[가-힣]", w)]
    cls_w += [w.replace("-", " ") for w in cls_w if "-" in w]
    ind_w = [w for w in r_.loc[r_["종류"] == "적응증", "단어"] if re.search(r"[가-힣]", w)]
    words = list(dict.fromkeys(cls_w[:3] + ind_w[:2]))       # 출원인마다 검색 1번씩이라 5개까지
    nwords = [K.norm(w) for w in words]
    g = green[green["성분"] == ING]
    gl = g[g["구분"] == "제품특허"]
    gl_reg = {K.reg9(x): x for x in gl["특허번호"] if K.reg9(x)}

    apps, cand = {}, {}          # 출원번호 → 자료 (넣을 것 / 후보)

    def put(dst, row, how):
        an = re.sub(r"\D", "", row.get("applicationNumber", ""))
        if an:
            r = dst.setdefault(an, dict(row))
            r.setdefault("찾은방법", set()).add(how)
        return an

    def has_name(txt):
        n = K.norm(txt)
        return any(x in n for x in nnames)

    def detail(an, r):
        """서지상세: 원출원·패밀리·청구항·날짜. 실패하면 False."""
        if r.get("_detail"):
            return True
        root = K.call(ING, "getBibliographyDetailInfoSearch", {"applicationNumber": an})
        if root is None:
            return False
        f = lambda tag: (root.findtext(f".//{tag}") or "").strip()
        o, fams = K.biblio_links(root)
        r["원출원"], r["패밀리"] = o, fams
        r["최종처분"] = f("finalDisposal")
        r["국제출원일"] = f("internationalApplicationDate")
        cl = [re.sub(r"\s+", " ", y.text or "") for y in root.iter("claim")]
        r["청구항1"] = cl[0] if cl else ""
        r["청구항전체"] = " ".join(cl)
        for k2 in ("registerStatus", "registerNumber", "registerDate", "applicationDate", "openDate", "applicantName", "inventionTitle", "astrtCont"):
            if not r.get(k2):
                r[k2] = f(k2)
        r["유형"] = K.claim_type(r["청구항1"], r.get("inventionTitle", ""))
        r["_detail"] = True
        return True

    # ① 이름 검색 (모든 상태) — 명칭·초록에 성분명이면 바로, 아니면 후보(청구항 확인)
    for w in [ING, kor]:
        for page in (1, 2):
            rows, tc = K.items(K.call(ING, "getAdvancedSearch", {"word": w, "numOfRows": 500, "pageNo": page}))
            if page == 1:
                print(f"검색 '{w}': {tc}건")
            for r in rows:
                if has_name(r.get("inventionTitle", "") + r.get("astrtCont", "")):
                    put(apps, r, "이름(명칭·초록)")
                else:
                    put(cand, r, "이름(본문)")
            if tc <= 500 * page:
                break
    # ② 그린리스트 (제품특허 + 기타특허)
    for _, x in g.iterrows():
        rn = K.reg13(x["특허번호"])
        if rn:
            rows, _ = K.items(K.call(ING, "getAdvancedSearch", {"registerNumber": rn, "numOfRows": 5}))
            for r in rows[:1]:
                put(apps, r, "그린리스트" if x["구분"] == "제품특허" else "식약처 기타특허")
    # ③ 미국 Orange Book 특허 → 구글 특허 한국 패밀리
    ob_i = ob[ob["성분"] == ING]
    us_of = {}
    for no in ob_i["미국 특허"]:
        info = K.google_patent(re.sub(r"\D", "", no))
        for a in info["kr_app"]:
            us_of.setdefault(a, []).append(no)
            if a not in apps:
                rows, _ = K.items(K.call(ING, "getAdvancedSearch", {"applicationNumber": a, "numOfRows": 5}))
                for r in rows[:1]:
                    put(apps, r, "미국 등재 특허 패밀리")
    print("이름·그린리스트·미국 패밀리로 모은 한국 출원:", len(apps))

    # 서지상세 (넣을 것 전부)
    for an, r in apps.items():
        detail(an, r)
    # 물질특허 청구항 1항의 한글 화학명 조각, 출원인
    chem = ""
    owners = []
    # 화학명 조각은 그린리스트 물질특허 → 그 밖의 물질특허 순으로. 흔한 화학 낱말(헤테로사이클릭 등)은 버린다.
    srt = sorted(apps.items(), key=lambda kv: ("그린리스트" not in kv[1].get("찾은방법", set()), kv[0]))
    for an, r in srt:
        if not chem and category(r.get("유형", ""), r.get("inventionTitle", ""), r.get("청구항1", "")) == "물질":
            c = K.chem_fragment(r.get("청구항1", ""))
            if c and not GENERIC.search(c):
                chem = c
    for an, r in apps.items():
        for part in (r.get("applicantName", "") or "").split("|"):
            b = K.owner_base(part)
            if b and b not in owners:
                owners.append(b)
    owners = owners[:3]
    print("화학명 조각:", chem or "(없음)", "· 출원인:", owners, "· 계열·적응증 낱말:", words)

    # ④ 화학명 조각으로 청구항 검색  ⑤ 출원인 + 명칭 낱말
    if chem:
        rows, tc = K.items(K.call(ING, "getAdvancedSearch", {"claimScope": chem, "numOfRows": 200}))
        print(f"청구항 '{chem}': {tc}건")
        if tc > 150:
            print("   → 너무 많음(흔한 낱말) — 화학명 검색 결과는 쓰지 않음")
        else:
            for r in rows:
                if K.PHARMA_IPC.search(r.get("ipcNumber", "")):      # 의약 분류(A61K·A61P·C07…)만
                    put(cand, r, f"화학명:{chem}")
    for o in owners:
        for w in words:
            rows, tc = K.items(K.call(ING, "getAdvancedSearch", {"applicant": o, "inventionTitle": w, "numOfRows": 100}))
            for r in rows:
                put(cand, r, f"출원인+명칭:{o}/{w}")

    # 후보 확인 (서지상세) — 살아있는 것 → 화학명 → 이름 → 출원인 순
    links = set(apps)
    for r in apps.values():
        links |= {r.get("원출원", "")} | set(r.get("패밀리", set()))
    links.discard("")
    pend = [a for a in cand if a not in apps]
    prio = lambda a: (cand[a].get("registerStatus") not in K.ALIVE,
                      not any(h.startswith("화학명") for h in cand[a]["찾은방법"]),
                      not any(h.startswith("이름") for h in cand[a]["찾은방법"]), a)
    pend.sort(key=prio)
    print(f"후보 {len(pend)}건 중 {min(len(pend), CAND_MAX)}건 청구항 확인")
    ref = []
    for a in pend[:CAND_MAX]:
        r = cand[a]
        if not detail(a, r):
            continue
        ttl = r.get("inventionTitle", "") + " " + r.get("astrtCont", "")
        c1, c_all = r.get("청구항1", ""), r.get("청구항전체", "")
        why = ""
        if has_name(ttl) or has_name(c1):
            why = "성분명이 명칭·초록·청구항 1항에"
        elif chem and chem in c1:
            why = f"화학명 '{chem}'이 청구항 1항에"
        elif a in links or r.get("원출원") in apps or (r.get("패밀리", set()) & set(apps)):
            why = "위 특허의 분할·패밀리"
        elif has_name(c_all):
            why = "성분명이 종속 청구항에"
        same = any(o and K.norm(o) in K.norm(r.get("applicantName", "")) for o in owners)
        if why:
            r["증거"] = why
            # 다른 물질의 특허인데 종속 청구항에만 성분명이 있으면 '확인 필요'
            if why == "성분명이 종속 청구항에" and r.get("유형") in ("물질", "물질형태(염·결정)"):
                r["묶음"] = "확인 필요"
            apps[a] = r
        elif same and any(w in K.norm(ttl) for w in nwords):
            r["증거"], r["묶음"] = "같은 출원인 + 명칭에 계열·적응증 낱말", "확인 필요"
            apps[a] = r
        else:
            ref.append({"출원번호": a, "상태": r.get("registerStatus", ""), "출원인": r.get("applicantName", ""),
                        "발명의 명칭": r.get("inventionTitle", ""), "찾은 방법": ", ".join(sorted(r["찾은방법"])), "청구항1": c1[:200]})
    print("최종 한국 출원:", len(apps), "· 뺀 후보(참고):", len(ref))

    # 같은 계열로 묶기 (분할 → 원출원 따라 올라감)
    def root_of(a, seen=None):
        seen = seen or set()
        o = apps.get(a, {}).get("원출원", "")
        if o and o in apps and o not in seen:
            seen.add(a)
            return root_of(o, seen)
        return a
    groups = {}
    for an in apps:
        groups.setdefault(root_of(an), []).append(an)

    rows = []
    for rt, members in groups.items():
        members.sort()                 # 출원번호 순 = 원출원 → 분할
        for a in members:
            r = apps[a]
            ad, rg = d8(r.get("applicationDate")), d8(r.get("registerDate"))
            if r.get("원출원"):
                # 분할출원은 출원일이 원출원 날짜로 나온다 → 실제 낸 해는 출원번호의 연도(10-2025-…)
                yr = int(a[2:6]) if a[2:6].isdigit() else None
                if yr and pd.notna(ad) and yr > ad.year:
                    od = d8(r.get("openDate"))
                    ad = max(pd.Timestamp(f"{yr}-01-01"), od - pd.DateOffset(months=1)) if pd.notna(od) and od.year == yr else pd.Timestamp(f"{yr}-06-01")
            st = r.get("registerStatus", "")
            exp = pd.NaT
            gm = gl_reg.get(K.reg9(r.get("registerNumber", "")))
            if gm is not None:
                e = gl.loc[gl["특허번호"] == gm, "만료일"]
                exp = pd.to_datetime(e.iloc[0], errors="coerce") if len(e) else pd.NaT
            if pd.isna(exp) and st == "등록":
                ref_d = d8(r.get("국제출원일")) if r.get("국제출원일") else ad
                exp = ref_d + pd.DateOffset(years=20) if pd.notna(ref_d) else pd.NaT
            typ = r.get("유형", "")
            cat = r.get("묶음") or category(typ, r.get("inventionTitle", ""), r.get("청구항1", ""))
            rows.append({"계열": rt, "출원번호": f"{a[:2]}-{a[2:6]}-{a[6:]}", "상태": st, "최종처분": r.get("최종처분", ""),
                         "출원일": ad, "등록일": rg, "만료(그린리스트 또는 추정)": exp, "원출원": r.get("원출원", ""),
                         "유형": typ, "묶음": cat, "요약": summarize(r.get("inventionTitle", ""), r.get("청구항1", ""), typ),
                         "출원인": r.get("applicantName", ""), "발명의 명칭": r.get("inventionTitle", ""),
                         "그린리스트": "예" if gm is not None else "", "미국 등재 특허": ", ".join(us_of.get(a, [])),
                         "찾은 방법": ", ".join(sorted(r.get("찾은방법", set()))), "증거": r.get("증거", ""),
                         "청구항1": (r.get("청구항1", "") or "")[:250]})
    df = pd.DataFrame(rows)
    if df.empty:
        print("자료 없음")
        return 1

    # 계열 묶음: 물질이 하나라도 있으면 물질, 아니면 살아있는 출원(없으면 원출원)의 묶음. 확인 필요는 계열 전체가 그럴 때만.
    def fam_cat(s):
        cs = list(s["묶음"])
        if all(c == "확인 필요" for c in cs):
            return "확인 필요"
        if "물질" in cs:
            return "물질"
        s2 = s[s["묶음"] != "확인 필요"]
        alive = s2[s2["상태"].isin(K.ALIVE)]
        return (alive if len(alive) else s2).sort_values("출원번호")["묶음"].iloc[0]
    fc = {k: fam_cat(s) for k, s in df.groupby("계열")}
    df["계열 묶음"] = df["계열"].map(fc)
    first = df.groupby("계열")["출원일"].min()
    order = sorted(first.index, key=lambda k: (CATS.index(fc[k]), first[k], k))

    # 제품 사건
    ev = []
    try:
        import key_rules
        apv = pd.read_parquet("scout_data/approval.parquet")
        apv["_k"] = key_rules.ing_key_series(apv["주성분(영문)"])
        a = apv[apv["_k"] == key_rules.ing_key(ING)]
        if len(a):
            a = a.assign(_d=pd.to_datetime(a["허가일자"], errors="coerce")).sort_values("_d")
            x = a.iloc[0]
            ev.append((x["_d"], f"국내 {str(x['품목명'])[:10]} 허가"))
    except Exception as e:  # noqa: BLE001
        print("국내 허가일 못 읽음:", e)
    try:
        import io
        import zipfile
        import build_kipris_prep
        raw = build_kipris_prep.get("https://www.fda.gov/media/76860/download", timeout=300)
        z = zipfile.ZipFile(io.BytesIO(raw))
        n = next(v for v in z.namelist() if v.lower().endswith("products.txt"))
        pr = pd.read_csv(io.BytesIO(z.read(n)), sep="~", dtype=str, encoding="latin-1").fillna("")
        pr = pr[pr["Ingredient"].str.upper().str.contains(ING.upper()) & (pr["Appl_Type"] == "N")]
        if len(pr):
            d = pd.to_datetime(pr["Approval_Date"], errors="coerce").min()
            ev.append((d, f"美 {pr['Trade_Name'].iloc[0].title()} 허가"))
    except Exception as e:  # noqa: BLE001
        print("미국 허가일 못 읽음:", e)
    sub_exp = df.loc[(df["그린리스트"] == "예") & (df["계열 묶음"] == "물질"), "만료(그린리스트 또는 추정)"].max()

    # 그림
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for fp in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"]:
        if os.path.exists(fp):
            font_manager.fontManager.addfont(fp)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=fp).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False
    GREEN, YEL, GRAY, RED, BLUE = "#2e7d32", "#f0b400", "#a6a6a6", "#c62828", "#1a237e"
    cats_used = [c for c in CATS if c in fc.values()]
    H = 2.0 + 0.62 * len(df) + 0.5 * len(order) + 0.8 * len(cats_used)
    fig, ax = plt.subplots(figsize=(15, max(5, H)))
    yt, yl = [], []
    dmin = df["출원일"].min()
    xmin = min([dmin] + [e[0] for e in ev if pd.notna(e[0])]) - pd.DateOffset(years=1)
    emax = df["만료(그린리스트 또는 추정)"].max()
    xmax = max(emax if pd.notna(emax) else TODAY, TODAY + pd.DateOffset(years=3)) + pd.DateOffset(years=1)
    y = -1
    for i, (d, lab) in enumerate(sorted([e for e in ev if pd.notna(e[0])])):
        ax.plot(d, y, "o", color="#333", ms=7)
        ax.annotate(f"{lab}\n({d:%Y.%m.%d})", (d, y), textcoords="offset points", xytext=(0, 9 if i % 2 == 0 else -26), ha="center", fontsize=8)
    yt.append(y); yl.append("제품·허가")
    y -= 0.9
    for cat in cats_used:
        keys = [k for k in order if fc[k] == cat]
        n_app = int((df["계열 묶음"] == cat).sum())
        y -= 0.55
        ytop = y + 0.35
        ax.text(xmin, y, f"  {CAT_TITLE[cat]}  ·  {len(keys)}계열 {n_app}건", fontsize=10.5, fontweight="bold", color=CAT_FG[cat], va="center")
        for k in keys:
            sub = df[df["계열"] == k].sort_values("출원일")
            top = y
            for _, r in sub.iterrows():
                y -= 0.62
                a, rg, ex, st = r["출원일"], r["등록일"], r["만료(그린리스트 또는 추정)"], r["상태"]
                if pd.isna(a):
                    continue
                alpha = 0.55 if r["묶음"] == "확인 필요" else 1
                if st == "등록":
                    if pd.notna(rg):
                        ax.barh(y, (rg - a).days, left=a, height=0.36, color=YEL, alpha=0.4 * alpha)
                        ax.barh(y, ((ex if pd.notna(ex) else xmax) - rg).days, left=rg, height=0.36, color=GREEN, alpha=alpha)
                        ax.plot(rg, y, "o", color=BLUE, ms=6)
                        ax.annotate(f"등록 {rg:%Y-%m}", (rg, y), xytext=(0, -12), textcoords="offset points", fontsize=7, color=GREEN, ha="center")
                    else:
                        ax.barh(y, ((ex if pd.notna(ex) else xmax) - a).days, left=a, height=0.36, color=GREEN, alpha=alpha)
                    if pd.notna(ex):
                        ax.annotate(f"{ex:%Y-%m-%d} 만료", (ex, y), xytext=(4, -3), textcoords="offset points", fontsize=7, color=GREEN)
                elif st == "공개":
                    ax.barh(y, (TODAY - a).days, left=a, height=0.36, color=YEL, alpha=alpha)
                    ax.annotate("", xy=(TODAY + pd.DateOffset(months=14), y), xytext=(TODAY, y),
                                arrowprops=dict(arrowstyle="->", color=YEL, lw=1.6))
                    ax.annotate("심사 중", (TODAY + pd.DateOffset(months=15), y), xytext=(0, -3), textcoords="offset points", fontsize=8, color="#8a6d00")
                else:
                    # 끝난 출원: 끝난 날짜는 2차본에서(행정처리 이력). 지금은 분할출원일 또는 출원+3년까지 회색.
                    kids = df[df["원출원"] == re.sub(r"\D", "", r["출원번호"])]
                    end = kids["출원일"].max() if len(kids) else min(a + pd.DateOffset(years=3), TODAY)
                    ax.barh(y, (end - a).days, left=a, height=0.36, color=GRAY, alpha=alpha)
                    ax.plot(end, y, "X", color=RED, ms=8)
                    ax.annotate(f"{st or r['최종처분'] or '종료'} (날짜 확인 중)", (end, y), xytext=(6, -3), textcoords="offset points", fontsize=7, color=RED)
                note = "분할 " if r["원출원"] else ""
                ax.annotate(f"{note}{r['출원번호']} · 출원 {a:%Y-%m}", (a, y), xytext=(0, 7), textcoords="offset points", fontsize=7, color="#444")
            mid = (top + y) / 2 - 0.3
            alive = sub[sub["상태"].isin(K.ALIVE)]
            pick = alive if len(alive) else sub
            best = max(pick["요약"], key=lambda v: (("mg" in v), len(v)))
            if cat == "물질" and chem and "mg" not in best:
                best = f"{chem} (화합물)"
            who = K.owner_base(str(sub.iloc[0]["출원인"]).split("|")[0])[:10]
            kind = sub_kind(pick.iloc[-1]["유형"]) if cat == "기타" else ""
            lab = f"{best}" + (f" [{kind}]" if kind and kind not in best else "") + f"\n{who} · {len(sub)}건" + \
                  (" · 그린리스트" if (sub["그린리스트"] == "예").any() else "")
            yt.append(mid); yl.append(lab)
            y -= 0.45
        ax.axhspan(y + 0.2, ytop, color=CAT_BG[cat], zorder=-2)
        y -= 0.15
    if pd.notna(sub_exp):
        ax.axvline(sub_exp, ls="--", color="#555", lw=1)
        ax.annotate(f"물질특허 만료 {sub_exp:%Y-%m-%d}", (sub_exp, 0), xytext=(4, -2), textcoords="offset points", fontsize=8, color=GREEN)
    ax.axvline(TODAY, ls=":", color="#999", lw=0.8)
    ax.set_yticks(yt)
    ax.set_yticklabels(yl, fontsize=8)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(y, -0.3)
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(axis="x", color="#e5e5e5")
    ax.set_axisbelow(True)
    for s_ in ("top", "right", "left"):
        ax.spines[s_].set_visible(False)
    ax.set_title(f"{kor} 국내 특허 타임라인 (전체 {len(df)}건 · {len(order)}계열)", fontsize=16, loc="left", color=BLUE, fontweight="bold")
    fig.text(0.99, 0.005, "1차본 · 거절·취하 날짜는 2차본에서 채움 · 자료: KIPRIS·구글 특허·식약처·FDA", ha="right", fontsize=7, color="#777")
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=GREEN, label="등록·유효"), Patch(color=YEL, label="심사 중·공개"), Patch(color=GRAY, label="끝난 출원"),
                       Line2D([], [], marker="X", ls="", color=RED, label="거절·취하 등"), Line2D([], [], marker="o", ls="", color=BLUE, label="등록")],
              loc="upper center", bbox_to_anchor=(0.5, -0.03), ncol=5, frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, f"timeline_{ING}.png"), dpi=150)
    out_df = df.assign(_o=df["계열 묶음"].map(CATS.index)).sort_values(["_o", "계열", "출원번호"]).drop(columns="_o")
    with pd.ExcelWriter(os.path.join(OUT, f"timeline_{ING}.xlsx")) as xw:
        out_df.to_excel(xw, sheet_name="타임라인", index=False)
        pd.DataFrame(ref or [{"출원번호": ""}]).to_excel(xw, sheet_name="뺀 후보(관련 근거 없음)", index=False)
    print(out_df[["계열 묶음", "출원번호", "상태", "출원일", "등록일", "유형", "요약", "출원인", "증거", "찾은 방법"]].to_string(index=False))
    print("사건:", ev, "· KIPRIS 호출:", K.TOTAL["n"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
