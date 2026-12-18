"""성분 1개의 국내 특허 타임라인 그림(1차본) — KIPRIS 서지상세 + 구글 특허(미국 등재 특허의 한국 패밀리) + 식약처·FDA 허가일.

  - 같은 계열(원출원 → 분할출원)을 한 줄로 묶는다.
  - 막대: 등록·유효(초록), 심사 중·공개(노랑, 오늘까지 화살표), 끝난 출원(회색). 거절·취하 등 사건 날짜는 아직 없음(1차본).
  - 위쪽: 국내 허가일·미국 허가일. 점선: 그린리스트 물질특허 만료.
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
TODAY = pd.Timestamp(date.today())


def d8(x):
    x = re.sub(r"\D", "", str(x or ""))
    return pd.Timestamp(f"{x[:4]}-{x[4:6]}-{x[6:8]}") if len(x) >= 8 else pd.NaT


def summarize(title, c1, typ):
    """줄 이름: 유형 + 청구항 1항의 용량·환자군 요약 (규칙)."""
    s = re.sub(r"\s+", " ", c1 or "")
    bits = []
    doses = re.findall(r"(\d+(?:\.\d+)?)\s*(?:mg|밀리그램)", s)
    if doses:
        ds = sorted({float(v) for v in doses})
        bits.append(f"{ds[0]:g}mg" if len(ds) == 1 else f"{ds[0]:g}–{ds[-1]:g}mg")
    for w, lab in [("전립선", "BPH 환자"), ("디곡신", "디곡신 병용"), ("치료 경험", "치료 경험 환자"), ("방광출구", "방광출구폐쇄"),
                   ("결정", "결정형")]:
        if w in s and lab not in bits:
            bits.append(lab)
            if len(bits) >= 3:
                break
    if re.search(r"(효능제|억제제|길항제|작용제)(로서|으로서)의", title or "") or re.search(r"화합물\s*$", title or ""):
        typ = "물질"
    head = {"물질": "물질특허", "물질형태(염·결정)": "물질형태", "용도": "용도/용량특허", "조성·제형": "조성·제형",
            "복합제·병용": "복합제", "제법": "제법"}.get(typ, typ or "특허")
    return head, ", ".join(bits) if bits else (title or "")[:22]


def main():
    os.makedirs(OUT, exist_ok=True)
    rd = lambda f: pd.read_csv(os.path.join(PREP, f), dtype=str).fillna("")
    terms, green, ob = rd("terms.csv"), rd("greenlist.csv"), rd("orangebook.csv")
    t = terms[terms["성분"] == ING]
    kor = K.KOR.get(ING, ING)
    names = [ING, kor] + [v for v in t.loc[t["종류"].str.contains("염|한글명"), "값"] if 3 <= len(v) <= 60]
    g = green[green["성분"] == ING]
    gl = g[g["구분"] == "제품특허"]
    gl_reg = {K.reg9(x): x for x in gl["특허번호"] if K.reg9(x)}

    apps = {}       # 출원번호 → 자료

    def put(row, how):
        an = re.sub(r"\D", "", row.get("applicationNumber", ""))
        if an:
            r = apps.setdefault(an, dict(row))
            r.setdefault("찾은방법", set()).add(how)

    # 1) 이름 검색 (모든 상태) — 제목·초록에 성분명
    for w in [ING, kor]:
        rows, tc = K.items(K.call(ING, "getAdvancedSearch", {"word": w, "numOfRows": 500}))
        print(f"검색 '{w}': {tc}건")
        for r in rows:
            txt = K.norm(r.get("inventionTitle", "") + r.get("astrtCont", ""))
            if any(K.norm(n) in txt for n in names):
                put(r, "이름")
    # 2) 그린리스트 특허
    for x in gl["특허번호"]:
        rn = K.reg13(x)
        if rn:
            rows, _ = K.items(K.call(ING, "getAdvancedSearch", {"registerNumber": rn, "numOfRows": 5}))
            for r in rows[:1]:
                put(r, "그린리스트")
    # 3) 미국 Orange Book 특허 → 구글 특허 한국 패밀리
    ob_i = ob[ob["성분"] == ING]
    us_of = {}
    for no in ob_i["미국 특허"]:
        info = K.google_patent(re.sub(r"\D", "", no))
        for a in info["kr_app"]:
            us_of.setdefault(a, []).append(no)
            if a not in apps:
                rows, _ = K.items(K.call(ING, "getAdvancedSearch", {"applicationNumber": a, "numOfRows": 5}))
                for r in rows[:1]:
                    put(r, "미국 등재 특허 패밀리")
    print("모은 한국 출원:", len(apps))

    # 4) 서지상세: 원출원·청구항·날짜
    for an, r in apps.items():
        root = K.call(ING, "getBibliographyDetailInfoSearch", {"applicationNumber": an})
        if root is None:
            continue
        f = lambda tag: (root.findtext(f".//{tag}") or "").strip()
        r["원출원"] = re.sub(r"\D", "", f("originalApplicationNumber"))
        r["최종처분"] = f("finalDisposal")
        r["국제출원일"] = f("internationalApplicationDate")
        cl = [y.text or "" for y in root.iter("claim")]
        r["청구항1"] = re.sub(r"\s+", " ", cl[0]) if cl else ""
        r["유형"] = K.claim_type(r["청구항1"], r.get("inventionTitle", ""))
        for k2 in ("registerStatus", "registerNumber", "registerDate", "applicationDate", "openDate", "applicantName", "inventionTitle"):
            if not r.get(k2):
                r[k2] = f(k2)

    # 5) 같은 계열로 묶기 (분할 → 원출원 따라 올라감)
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
        members.sort(key=lambda a: a)                 # 출원번호 순 = 원출원 → 분할
        claims_all = " ".join(apps[a].get("청구항1", "") for a in members)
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
                ref = d8(r.get("국제출원일")) if r.get("국제출원일") else ad
                exp = ref + pd.DateOffset(years=20) if pd.notna(ref) else pd.NaT
            head, sub = summarize(r.get("inventionTitle", ""), r.get("청구항1", "") or claims_all, r.get("유형", ""))
            rows.append({"계열": rt, "출원번호": f"{a[:2]}-{a[2:6]}-{a[6:]}", "상태": st, "최종처분": r.get("최종처분", ""),
                         "출원일": ad, "등록일": rg, "만료(그린리스트 또는 추정)": exp, "원출원": r.get("원출원", ""),
                         "유형": r.get("유형", ""), "줄 이름": head, "요약": sub, "출원인": r.get("applicantName", ""),
                         "발명의 명칭": r.get("inventionTitle", ""), "그린리스트": "예" if gm is not None else "",
                         "미국 등재 특허": ", ".join(us_of.get(a, [])), "청구항1": (r.get("청구항1", "") or "")[:250]})
    df = pd.DataFrame(rows)
    if df.empty:
        print("자료 없음")
        return 1
    # 계열 순서: 물질 먼저, 그다음 첫 출원일 순
    first = df.groupby("계열")["출원일"].min()
    isub = df.groupby("계열")["유형"].apply(lambda s: 0 if any("물질" == x for x in s) or any(df.loc[s.index, "그린리스트"] == "예") else 1)
    order = sorted(first.index, key=lambda k: (isub[k], first[k], k))

    # 6) 제품 사건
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
    sub_exp = df.loc[(df["그린리스트"] == "예") & df["유형"].str.contains("물질"), "만료(그린리스트 또는 추정)"].max()

    # 7) 그림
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
    lanes = []
    for k in order:
        sub = df[df["계열"] == k].sort_values("출원일")
        lanes.append(sub)
    H = 1.6 + 0.55 * sum(len(s) for s in lanes) + 0.45 * len(lanes)
    fig, ax = plt.subplots(figsize=(15, max(5, H)))
    y = 0
    yt, yl = [], []
    xmin = min(df["출원일"].min(), *(e[0] for e in ev if pd.notna(e[0]))) - pd.DateOffset(years=1)
    xmax = max(df["만료(그린리스트 또는 추정)"].max() if df["만료(그린리스트 또는 추정)"].notna().any() else TODAY, TODAY) + pd.DateOffset(years=1)
    # 제품 사건 줄
    y -= 1
    for i, (d, lab) in enumerate(sorted([e for e in ev if pd.notna(e[0])])):
        ax.plot(d, y, "o", color="#333", ms=7)
        ax.annotate(f"{lab}\n({d:%Y.%m.%d})", (d, y), textcoords="offset points", xytext=(0, 9 if i % 2 == 0 else -26), ha="center", fontsize=8)
    yt.append(y); yl.append("제품·허가")
    y -= 0.8
    for sub in lanes:
        top = y
        for _, r in sub.iterrows():
            y -= 0.62
            a, rg, ex, st = r["출원일"], r["등록일"], r["만료(그린리스트 또는 추정)"], r["상태"]
            if pd.isna(a):
                continue
            if st == "등록":
                if pd.notna(rg):
                    ax.barh(y, (rg - a).days, left=a, height=0.36, color=YEL, alpha=0.45)
                    ax.barh(y, ((ex if pd.notna(ex) else xmax) - rg).days, left=rg, height=0.36, color=GREEN)
                    ax.plot(rg, y, "o", color=BLUE, ms=7)
                    ax.annotate(f"등록 {rg:%Y-%m}", (rg, y), xytext=(0, 7), textcoords="offset points", fontsize=7, color=GREEN, ha="center")
                else:
                    ax.barh(y, ((ex if pd.notna(ex) else xmax) - a).days, left=a, height=0.36, color=GREEN)
                if pd.notna(ex):
                    ax.annotate(f"{ex:%Y-%m-%d} 만료", (ex, y), xytext=(4, -3), textcoords="offset points", fontsize=7, color=GREEN)
            elif st == "공개":
                ax.barh(y, (TODAY - a).days, left=a, height=0.36, color=YEL)
                ax.annotate("", xy=(TODAY + pd.DateOffset(months=14), y), xytext=(TODAY, y),
                            arrowprops=dict(arrowstyle="->", color=YEL, lw=1.6))
                ax.annotate("심사 중", (TODAY + pd.DateOffset(months=15), y), xytext=(0, -3), textcoords="offset points", fontsize=8, color="#8a6d00")
            else:
                # 끝난 출원: 끝난 날짜는 2차본에서(법적 상태 이력). 지금은 분할출원일 또는 출원+3년까지 회색.
                kids = df[df["원출원"] == re.sub(r"\D", "", r["출원번호"])]
                end = kids["출원일"].max() if len(kids) else min(a + pd.DateOffset(years=3), TODAY)
                ax.barh(y, (end - a).days, left=a, height=0.36, color=GRAY)
                ax.plot(end, y, "X", color=RED, ms=9)
                ax.annotate(f"{st or r['최종처분'] or '종료'} (날짜 확인 중)", (end, y), xytext=(6, -3), textcoords="offset points", fontsize=7, color=RED)
            note = "분할 " if r["원출원"] else ""
            ax.annotate(f"{note}{r['출원번호']} · 출원 {a:%Y-%m}", (a, y), xytext=(0, 7), textcoords="offset points", fontsize=7, color="#444")
        mid = (top + y) / 2 - 0.3
        f0 = sub.iloc[0]
        best = max(sub["요약"], key=lambda v: (("mg" in v), len(v)))
        nums = ", ".join(sub["출원번호"])
        lab = f"{f0['줄 이름']}\n{best}\n({nums})" + ("\n· 그린리스트" if (sub["그린리스트"] == "예").any() else "")
        yt.append(mid); yl.append(lab)
        ax.axhspan(y - 0.4, top - 0.1, color="#f3f4f8" if len(yt) % 2 else "white", zorder=-1)
        y -= 0.5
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
    for s_ in ("top", "right", "left"):
        ax.spines[s_].set_visible(False)
    ax.set_title(f"{kor} 국내 특허 타임라인", fontsize=16, loc="left", color=BLUE, fontweight="bold")
    fig.text(0.99, 0.005, "1차본 · 거절·취하 날짜는 2차본에서 채움 · 자료: KIPRIS·구글 특허·식약처·FDA", ha="right", fontsize=7, color="#777")
    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D
    ax.legend(handles=[Patch(color=GREEN, label="등록·유효"), Patch(color=YEL, label="심사 중·공개"), Patch(color=GRAY, label="끝난 출원"),
                       Line2D([], [], marker="X", ls="", color=RED, label="거절·취하 등"), Line2D([], [], marker="o", ls="", color=BLUE, label="등록")],
              loc="upper center", bbox_to_anchor=(0.5, -0.04), ncol=5, frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, f"timeline_{ING}.png"), dpi=150)
    df.to_excel(os.path.join(OUT, f"timeline_{ING}.xlsx"), index=False)
    print(df[["계열", "출원번호", "상태", "최종처분", "출원일", "등록일", "만료(그린리스트 또는 추정)", "유형", "요약", "그린리스트", "미국 등재 특허"]].to_string(index=False))
    print("사건:", ev, "· KIPRIS 호출:", K.TOTAL["n"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
