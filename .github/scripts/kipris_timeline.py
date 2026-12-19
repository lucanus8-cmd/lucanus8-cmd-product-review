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


_call, _call_open = K.call, K.call_open
STOPPED = {"why": ""}


def _safe(fn):
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except K.OutOfCalls:
            STOPPED["why"] = ("이번 달 KIPRIS 한도를 다 써서(모든 키) 일부만 확인함 — 다음 달 다시 만들기로 채울 수 있음"
                              if K._pick()[0] is None else "한 번에 부를 수 있는 KIPRIS 호출 상한에 닿아 일부만 확인함")
            return None
    return w


K.call, K.call_open = _safe(_call), _safe(_call_open)

# ── 정해진 형식: 유형 | 적응증 | 핵심 조건 (규칙·정해진 낱말만) ─────────────────
TYPE_ORDER = ["물질", "염·결정형", "제법", "제형", "복합제", "용도-병용", "용도-환자군", "용도-용량", "용도-투여법", "용도-적응증"]
FULL = {"류마티스": "류마티스 관절염", "류머티스": "류마티스 관절염", "류머티즘": "류마티스 관절염", "아토피": "아토피 피부염", "크론": "크론병",
        "건선성": "건선성 관절염"}
GEN_DIS = ["과민성 방광", "제2형 당뇨", "요실금", "야간뇨", "류마티스", "류머티스", "류머티즘", "건선성 관절염", "강직성 척추염", "아토피", "궤양성 대장염", "크론",
           "역류성 식도염", "위궤양", "심부전", "만성 신장", "심방세동", "고혈압", "고지혈증", "비만", "천식", "건선", "탈모", "백반"]
PATIENT = [(lambda c: "남성" in c and "전립선" in c, "BPH 치료 중 남성"), (lambda c: "치료 경험" in c, "기존 치료 경험자"),
           (lambda c: "TNF" in c and re.search(r"부적절|실패|불충분|불내", c), "TNF 억제제 실패 환자"),
           (lambda c: "생물학적" in c and re.search(r"부적절|실패|불충분|불내", c), "생물학적 제제 실패 환자"),
           (lambda c: "청소년" in c, "청소년"), (lambda c: "소아" in c, "소아"), (lambda c: "고령" in c, "고령자")]
PARTNER = [("디곡신", "+디곡신 (혈중농도 확인)"), ("β2", "+β2 작용제"), ("데스모프레신", "+데스모프레신"), ("메토트렉세이트", "+메토트렉세이트"),
           ("MTX", "+메토트렉세이트"), ("코르티코스테로이드", "+스테로이드"), ("아스피린", "+아스피린"),
           ("CYP3A4 억제제", "+CYP3A4 억제제 (용량 조절)"), ("CYP3A4 유도제", "+CYP3A4 유도제 (용량 조절)")]
DOSING = [(lambda c: "제2 투약량" in c or "제2 치료학적으로 유효한 양" in c, "단계적 증량"), (lambda c: "유도" in c and "유지" in c, "유도→유지 용량"),
          (lambda c: "1일 1회" in c, "1일 1회"), (lambda c: "1일 2회" in c, "1일 2회")]


def first_claim(cl):
    for c in cl:
        if c.strip() and not re.match(r"^\s*\d+\.\s*삭제", c):
            return c
    return cl[0] if cl else ""


def classify(c, title, ct, cat, ev, kor, dis_words, core=True):
    """→ (유형, 적응증, 핵심 조건). TYPE_ORDER 순서대로 처음 맞는 유형 하나. 모르면 '(청구항 확인)'."""
    c = re.sub(r"\s+", " ", c or "")
    c = re.sub(r"청구항 \d+은\(는\) 설정등록료 납부시 포기되었습니다\.?", "", c)
    head = c[:160]
    dw = list(dict.fromkeys(dis_words + GEN_DIS))
    dis = next((w for w in dw if w in c), None) or next((w for w in dw if w in (title or "")), None)
    if not dis:
        m_ = re.search(r"([가-힣A-Za-z0-9\-]{2,14}\s?(?:관절염|피부염|대장염|척추염|질환|감염증|증후군|병|증|염|암))(?:의|을|를)?\s*(?:치료|예방)", c)
        dis = m_.group(1) if m_ else "—"
    dis = FULL.get(dis, dis)
    m = sorted({float(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*(?:mg|밀리그램)", c)})
    dose = (f"{m[0]:g}mg/일" if len(m) == 1 else f"{m[0]:g}–{m[-1]:g}mg/일") if m else ""
    pat = [lab for f, lab in PATIENT if f(c)]
    part = list(dict.fromkeys(lab for k, lab in PARTNER if k in c))
    dosing = [lab for f, lab in DOSING if f(c)]
    dep = f" ({kor}은 종속항)" if "종속" in (ev or "") else ""
    j = lambda xs: " · ".join(x for x in xs if x) or "(청구항 확인)"
    treat = "치료" in c and dis != "—"
    is_method = bool(re.search(r"(방법|공정)\s*[.:]?\s*$", c[:400])) or "하는 방법" in head
    is_mfg = bool(re.search(r"제조\s*(방법|공정)|제조를 위한 (방법|공정)|제조하는 방법|의 제조 공정", head))
    is_cpd = bool(re.match(r"^\s*\d+\.\s*(하기\s*|구조\s*)?화학식\s*\S*\s*(의|로 표시되는|으로 표시되는)?\s*(화합물|접합체)", c)) or \
        (bool(re.match(r"^\s*\d+\.\s*[^,]{0,40}화합물", c)) and not re.search(r"조성물|제형|방법", head))
    formul = re.search(r"w/w|중량\s?%|\d\s?%|부형제|붕해제|활택제", head)
    solid = None if formul else re.search(r"결정|비정질|무정형|공결정|수화물|용매화물|[가-힣]산\s*염|[가-힣]산염|레이트\)?\s*(또는|의)?", head)
    if cat == "물질" and not (is_mfg or solid) or (ct == "물질" or is_cpd) and not (is_mfg or solid or treat):
        return "물질", "—", f"{kor} 화합물" if core else "다른 화합물일 수 있음 (청구항 확인)"
    if solid and not is_mfg and not treat and not re.search(r"조성물|제형|정제", head):
        bits = [f"결정형 {x}" for x in re.findall(r"결정(?:질)?\s*(?:형태|형)\s*([A-Z]|[IVX]+|\d+)\b", head)[:1]]
        bits += [f"결정형 {x}" for x in re.findall(r"\b([A-Z][A-Z0-9]{1,6})\s*결정형", head)[:1]]
        bits += re.findall(r"(비정질|무정형|공결정)", head)[:1] + re.findall(r"(무수물|반수화물|수화물|용매화물)", head)[:1]
        bits += re.findall(r"([가-힣]{2,10}산\s?염)", head)[:1] + re.findall(r"(타르트레이트|말레산|석신산|숙신산)", head)[:1]
        return "염·결정형", "—", j(list(dict.fromkeys(bits)))
    if is_mfg:
        xs = re.findall(r"결정형\s*([A-Z]|[IVX]+|\d+)\b", head)[:1]
        return "제법", "—", ("중간체 이용" if "중간체" in c else "제조 방법") + (f" (결정형 {xs[0]})" if xs else "")
    if part:
        return ("용도-병용" if is_method or treat else "복합제"), dis, j(part + ([dose] if dose else [])) + dep
    if ct == "복합제·병용":
        return "복합제", dis, "(청구항 확인)" + dep
    use = cat == "용도" or treat
    if pat and use:
        return "용도-환자군", dis, j(pat + [dose])
    if dose and use:
        return "용도-용량", dis, dose
    if dosing and use:
        return "용도-투여법", dis, j(dosing)
    if use:
        return "용도-적응증", dis, "—" + dep
    kind = ["서방형"] if re.search(r"서방|방출 ?조절|제어 ?방출|연장 ?방출|지속 ?방출|extended release", c) else []
    kind += ["액제"] if re.search(r"경구 ?용액|액제|현탁", c) else []
    kind += ["정제"] if "정제" in c and not kind else []
    return "제형", dis, j(kind + [dose])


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
    COLS = {"terms.csv": ["성분", "종류", "값"],
            "greenlist.csv": ["성분", "구분", "특허번호", "특허권자", "명칭으로 본 관련성", "만료일", "상태", "유형코드", "발명의 명칭", "품목 수"],
            "orangebook.csv": ["성분", "미국 특허", "만료", "물질(DS)", "제품(DP)", "용도코드", "제품명", "성분(원문)", "회사", "소아 독점 연장"],
            "relevance.csv": ["성분", "종류", "단어"]}

    def rd(f):
        try:
            d_ = pd.read_csv(os.path.join(PREP, f), dtype=str).fillna("")
        except (pd.errors.EmptyDataError, FileNotFoundError):
            d_ = pd.DataFrame()
        for c in COLS[f]:
            if c not in d_.columns:
                d_[c] = ""
        return d_
    terms, green, ob, rel = rd("terms.csv"), rd("greenlist.csv"), rd("orangebook.csv"), rd("relevance.csv")
    if os.path.exists(os.path.join(PREP, "ob_failed.txt")):
        STOPPED["why"] = "미국 Orange Book을 받지 못해 '국내 미등록(미국)'과 미국 허가일이 빠짐 — 다시 만들기로 채울 수 있음"
    t = terms[terms["성분"] == ING]
    kv = list(t.loc[t["종류"] == "한글 성분명", "값"])
    kor = K.KOR.get(ING) or (kv[0] if kv else ING)
    names = [ING, kor] + [v for v in t.loc[t["종류"].str.contains("염|한글명"), "값"] if 3 <= len(v) <= 60]
    nnames = [K.norm(n) for n in names if len(K.norm(n)) >= 4]
    r_ = rel[rel["성분"] == ING]
    cls_w = [w for w in r_.loc[r_["종류"] == "계열·기전", "단어"] if re.search(r"[가-힣]", w)]
    cls_w += [w.replace("-", " ") for w in cls_w if "-" in w]
    ind_w = [w for w in r_.loc[r_["종류"] == "적응증", "단어"] if re.search(r"[가-힣]", w)]
    words = list(dict.fromkeys(cls_w[:2] + ind_w[:2]))       # 출원인마다 검색 1번씩이라 4개까지
    nwords = [K.norm(w) for w in words]
    dis_words = [w for w in r_.loc[r_["종류"] == "적응증", "단어"] if re.search(r"[가-힣]", w)]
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
        r["청구항1"] = first_claim(cl)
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
    us_of, ob_info = {}, {}
    import time as _t
    for no in ob_i["미국 특허"]:
        info = K.google_patent(no)
        ob_info[no] = info
        _t.sleep(1)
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
    for an, r in srt:
        for part in (r.get("applicantName", "") or "").split("|"):
            b = K.owner_base(part)
            if b and b not in owners:
                owners.append(b)
    owners = owners[:2]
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
        alive = r.get("registerStatus", "") in K.ALIVE
        topical = any(w in K.norm(ttl) for w in nwords)
        if why == "성분명이 종속 청구항에" and not same and not topical:
            # 다른 회사·다른 주제 특허의 종속 청구항에만 성분명 → '확인 필요'(살아있는 것만)
            why, chk = ("성분명이 종속 청구항에만(다른 회사·다른 주제)", True) if alive else ("", False)
        else:
            chk = False
        if why:
            r["증거"] = why
            if chk or (why == "성분명이 종속 청구항에" and r.get("유형") in ("물질", "물질형태(염·결정)")):
                r["묶음"] = "확인 필요"
            apps[a] = r
        elif same and topical and alive:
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
            f_t, f_d, f_c = classify(r.get("청구항1", ""), r.get("inventionTitle", ""), typ, cat if cat != "확인 필요" else category(typ, r.get("inventionTitle", ""), r.get("청구항1", "")),
                                     r.get("증거", ""), kor, dis_words, core=r.get("묶음") != "확인 필요")
            rows.append({"계열": rt, "출원번호": f"{a[:2]}-{a[2:6]}-{a[6:]}", "상태": st, "최종처분": r.get("최종처분", ""),
                         "출원일": ad, "등록일": rg, "만료(그린리스트 또는 추정)": exp, "원출원": r.get("원출원", ""),
                         "유형": typ, "묶음": cat, "형식 유형": f_t, "적응증": f_d, "핵심 조건": f_c, "요약": summarize(r.get("inventionTitle", ""), r.get("청구항1", ""), typ),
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
        """계열 묶음 = 원출원(가장 앞 출원번호)의 '형식 유형'으로: 물질 / 용도-* → 용도 / 나머지 → 기타. 계열 전체가 확인 필요면 확인 필요."""
        if all(c == "확인 필요" for c in s["묶음"]):
            return "확인 필요"
        s2 = s[s["묶음"] != "확인 필요"].sort_values("출원번호")
        if "물질" in set(s2["형식 유형"]) and (s2["형식 유형"].iloc[0] == "물질" or (s2["그린리스트"] == "예").any()):
            return "물질"
        t0 = s2["형식 유형"].iloc[0]
        return "물질" if t0 == "물질" else "용도" if t0.startswith("용도") else "기타"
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
            ev.append((x["_d"], f"국내 {re.split(r'[0-9(]', str(x['품목명']))[0][:8]} 허가"))
    except Exception as e:  # noqa: BLE001
        print("국내 허가일 못 읽음:", e)
    try:
        import io
        import zipfile
        import build_kipris_prep
        obz = os.environ.get("OB_ZIP", "out/orangebook.zip")
        raw = open(obz, "rb").read() if os.path.exists(obz) else build_kipris_prep.get("https://www.fda.gov/media/76860/download", timeout=300)
        z = zipfile.ZipFile(io.BytesIO(raw))
        n = next(v for v in z.namelist() if v.lower().endswith("products.txt"))
        pr = pd.read_csv(io.BytesIO(z.read(n)), sep="~", dtype=str, encoding="latin-1").fillna("")
        pr = pr[pr["Ingredient"].str.upper().str.contains(ING.upper()) & (pr["Appl_Type"] == "N")]
        if len(pr):
            pr = pr.assign(_d=pd.to_datetime(pr["Approval_Date"], errors="coerce")).sort_values("_d")
            ev.append((pr["_d"].iloc[0], f"美 {pr['Trade_Name'].iloc[0].title()} 허가"))
    except Exception as e:  # noqa: BLE001
        print("미국 허가일 못 읽음:", e)
    sub_exp = df.loc[(df["그린리스트"] == "예") & (df["계열 묶음"] == "물질"), "만료(그린리스트 또는 추정)"].max()

    # 그림 — PPT 슬라이드처럼 16:9, 큰 글씨. 묶음(물질/용도/기타/확인 필요)마다 한 장, 많으면 나눠서.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    for fp in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"]:
        if os.path.exists(fp):
            font_manager.fontManager.addfont(fp)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=fp).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False
    GREEN, YEL, GRAY, RED, BLUE, INK = "#2e7d32", "#e0a800", "#b0b0b0", "#c62828", "#1a237e", "#222222"
    dmin = df["출원일"].min()
    xmin = min([dmin] + [e[0] for e in ev if pd.notna(e[0])]) - pd.DateOffset(years=1)
    emax = df["만료(그린리스트 또는 추정)"].max()
    xmax = max(emax if pd.notna(emax) else TODAY, TODAY + pd.DateOffset(years=3)) + pd.DateOffset(years=3)
    ROWS_PER_SLIDE = 9

    def fam_title(sub, cat):
        alive = sub[sub["상태"].isin(K.ALIVE)]
        pick = alive if len(alive) else sub
        best = max(pick["요약"], key=lambda v: (("mg" in v), len(v)))
        if cat == "물질" and chem and "mg" not in best:
            best = f"{chem} (화합물)"
        if cat == "물질" and "mg" not in best and not chem:
            best = "물질 (화합물)"
        kind = sub_kind(pick.iloc[-1]["유형"]) if cat == "기타" else ""
        if kind and kind not in best:
            best += f" [{kind}]"
        who = K.owner_base(str(sub.iloc[0]["출원인"]).split("|")[0])[:6]
        f0 = pick.iloc[-1]
        best = f"{f0['형식 유형']} | {f0['핵심 조건']}"
        best = best[:20] + ("…" if len(best) > 20 else "")
        return f"{best} ({who})" + (" ★그린" if (sub["그린리스트"] == "예").any() else "")

    def end_of(r):
        kids = df[df["원출원"] == re.sub(r"\D", "", r["출원번호"])]
        return kids["출원일"].max() if len(kids) else min(r["출원일"] + pd.DateOffset(years=3), TODAY)

    def draw(keys, cat, page, pages, path):
        n = sum(int((df["계열"] == k).sum()) for k in keys)
        fig = plt.figure(figsize=(13.33, 7.5))
        ax = fig.add_axes([0.30, 0.15, 0.66, 0.66])
        fig.text(0.03, 0.93, f"{kor} 국내 특허  |  {CAT_TITLE[cat]}" + (f"  ({page}/{pages})" if pages > 1 else ""),
                 fontsize=24, fontweight="bold", color=CAT_FG[cat])
        fig.text(0.03, 0.885, f"{len(keys)}계열 · {n}건   ·   같은 줄 묶음 = 원출원과 그 분할출원", fontsize=13, color="#555")
        fig.add_artist(Line2D([0.03, 0.97], [0.87, 0.87], color=CAT_FG[cat], lw=2))
        yt, yl, ywt = [], [], []
        y = 0
        # 제품 사건
        evs = sorted([e for e in ev if pd.notna(e[0])])
        for i, (d, lab) in enumerate(evs):
            ax.plot(d, y, "D", color=INK, ms=9)
            left = len(evs) > 1 and i % 2 == 0          # 가까운 사건끼리 안 겹치게 왼쪽/오른쪽 번갈아
            ax.annotate(f"{lab}\n{d:%Y.%m.%d}", (d, y), textcoords="offset points", xytext=(-10 if left else 10, 0),
                        ha="right" if left else "left", va="center", fontsize=11, color=INK)
        yt.append(y); yl.append("제품 허가"); ywt.append("bold")
        y -= 1.2
        for j, k in enumerate(keys):
            sub = df[df["계열"] == k].sort_values("출원일")
            top = y + 0.5
            for i, (_, r) in enumerate(sub.iterrows()):
                a, rg, ex, st = r["출원일"], r["등록일"], r["만료(그린리스트 또는 추정)"], r["상태"]
                num = r["출원번호"]
                me = f"{r['형식 유형']} | {r['핵심 조건']}"
                me = me[:24] + ("…" if len(me) > 24 else "")
                if i == 0:
                    who = K.owner_base(str(r["출원인"]).split("|")[0])[:6]
                    star = " ★그린" if (sub["그린리스트"] == "예").any() else ""
                    yl.append(f"{me} ({who}){star}\n{num}"); ywt.append("bold")
                else:
                    yl.append(f"└ 분할 · {me}\n{num}"); ywt.append("normal")
                yt.append(y)
                if pd.notna(a):
                    al = 0.55 if r["묶음"] == "확인 필요" else 1
                    if st == "등록":
                        rs = rg if pd.notna(rg) else a
                        ee = ex if pd.notna(ex) else xmax
                        ax.barh(y, (rs - a).days, left=a, height=0.5, color=YEL, alpha=0.35 * al)
                        ax.barh(y, (ee - rs).days, left=rs, height=0.5, color=GREEN, alpha=al)
                        ax.plot(rs, y, "o", color=BLUE, ms=9, zorder=3)
                        txt = f"등록 {rs:%Y.%m} ~ {ex:%Y.%m.%d} 만료" if pd.notna(ex) else f"등록 {rs:%Y.%m}"
                        if (ee - rs).days > 365 * 9:      # 막대가 길면 막대 안에 흰 글씨
                            ax.text(rs + (ee - rs) / 2, y, txt, fontsize=12, color="white", va="center", ha="center", fontweight="bold")
                        else:
                            ax.annotate(txt, (ee, y), xytext=(8, 0), textcoords="offset points", fontsize=12, color=GREEN, va="center", fontweight="bold")
                    elif st == "공개":
                        ax.barh(y, (TODAY - a).days, left=a, height=0.5, color=YEL, alpha=al)
                        ax.annotate("", xy=(TODAY + pd.DateOffset(months=18), y), xytext=(TODAY, y), arrowprops=dict(arrowstyle="-|>", color=YEL, lw=2.5))
                        ax.annotate("심사 중", (TODAY + pd.DateOffset(months=19), y), xytext=(4, 0), textcoords="offset points",
                                    fontsize=12, color="#8a6d00", va="center", fontweight="bold")
                    else:
                        e_ = end_of(r)
                        ax.barh(y, (e_ - a).days, left=a, height=0.5, color=GRAY, alpha=al)
                        ax.plot(e_, y, "X", color=RED, ms=12, zorder=3)
                        ax.annotate(st or r["최종처분"] or "종료", (e_, y), xytext=(10, 0), textcoords="offset points", fontsize=12, color=RED, va="center")
                y -= 1
            if j % 2 == 0:
                ax.axhspan(y + 0.5, top, color="#f4f5f8", zorder=-2)
            y -= 0.15
        if pd.notna(sub_exp):
            ax.axvline(sub_exp, ls="--", color="#444", lw=1.3)
            ax.text(sub_exp, 0.6, f" 물질특허 만료 {sub_exp:%Y.%m.%d}", fontsize=11, color=INK, va="bottom")
        ax.axvline(TODAY, ls=":", color="#888", lw=1.2)
        ax.text(TODAY, y + 0.4, " 오늘", fontsize=10, color="#888", va="bottom")
        ax.set_yticks(yt)
        ax.set_yticklabels(yl, fontsize=12)
        for tl, w in zip(ax.get_yticklabels(), ywt):
            tl.set_fontweight(w)
        ax.tick_params(axis="y", length=0, pad=10)
        ax.tick_params(axis="x", labelsize=13)
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(min(y + 0.4, -3), 1.4)
        ax.xaxis.set_major_locator(mdates.YearLocator(2 if (xmax - xmin).days < 365 * 26 else 4))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        ax.grid(axis="x", color="#e3e3e3")
        ax.set_axisbelow(True)
        for s_ in ("top", "right", "left"):
            ax.spines[s_].set_visible(False)
        fig.legend(handles=[Patch(color=GREEN, label="등록·유효"), Patch(color=YEL, label="심사 중"), Patch(color=GRAY, label="끝난 출원"),
                            Line2D([], [], marker="o", ls="", color=BLUE, ms=9, label="등록일"),
                            Line2D([], [], marker="X", ls="", color=RED, ms=10, label="거절·취하·소멸")],
                   loc="lower center", bbox_to_anchor=(0.5, 0.02), ncol=5, frameon=False, fontsize=12)
        fig.text(0.97, 0.005, "1차본 · 끝난 출원의 날짜는 2차본에서 채움 · 자료: KIPRIS·구글 특허·식약처·FDA", ha="right", fontsize=9, color="#888")
        fig.savefig(path, dpi=150)
        plt.close(fig)

    slides = []
    for cat in [c for c in CATS if c in fc.values()]:
        keys = [k for k in order if fc[k] == cat]
        chunks, cur, cnt = [], [], 0
        for k in keys:
            m = int((df["계열"] == k).sum())
            if cur and cnt + m > ROWS_PER_SLIDE:
                chunks.append(cur); cur, cnt = [], 0
            cur.append(k); cnt += m
        if cur:
            chunks.append(cur)
        for i, ch in enumerate(chunks, 1):
            path = os.path.join(OUT, f"timeline_{ING}_{len(slides) + 1:02d}.png")
            draw(ch, cat, i, len(chunks), path)
            slides.append((cat, path))
    # PPT 파일 (그림을 한 장씩)
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        s0 = prs.slides.add_slide(prs.slide_layouts[6])
        tb = s0.shapes.add_textbox(Inches(0.7), Inches(0.6), Inches(12), Inches(6.3)).text_frame
        tb.word_wrap = True
        tb.text = f"{kor} ({ING}) 국내 특허 정리"
        tb.paragraphs[0].runs[0].font.size, tb.paragraphs[0].runs[0].font.bold = Pt(36), True
        lines = []
        for cat in [c for c in CATS if c in fc.values()]:
            dd = df[df["계열 묶음"] == cat]
            lines.append(f"{CAT_TITLE[cat]}: {dd['계열'].nunique()}계열 {len(dd)}건 — 등록 {int((dd['상태'] == '등록').sum())} · "
                         f"심사 중 {int((dd['상태'] == '공개').sum())} · 끝남 {int((~dd['상태'].isin(K.ALIVE)).sum())}")
        if pd.notna(sub_exp):
            lines.append(f"물질특허(그린리스트) 만료: {sub_exp:%Y.%m.%d}")
        alive_exp = df.loc[df["상태"] == "등록", "만료(그린리스트 또는 추정)"].max()
        if pd.notna(alive_exp):
            lines.append(f"가장 늦게 끝나는 등록 특허: {alive_exp:%Y.%m.%d} (연장 미반영)")
        lines.append("자료: KIPRIS·구글 특허·식약처·FDA (1차본, 끝난 출원의 날짜는 2차본에서)")
        for ln in lines:
            p_ = tb.add_paragraph()
            p_.text = "• " + ln
            p_.runs[0].font.size = Pt(20)
            p_.space_before = Pt(14)
        for cat, path in slides:
            sl = prs.slides.add_slide(prs.slide_layouts[6])
            sl.shapes.add_picture(path, 0, 0, width=prs.slide_width, height=prs.slide_height)
        prs.save(os.path.join(OUT, f"timeline_{ING}.pptx"))
        print("PPT:", len(slides) + 1, "장")
    except Exception as e:  # noqa: BLE001
        print("PPT 못 만듦:", e)
    out_df = df.assign(_o=df["계열 묶음"].map(CATS.index)).sort_values(["_o", "계열", "출원번호"]).drop(columns="_o")
    with pd.ExcelWriter(os.path.join(OUT, f"timeline_{ING}.xlsx")) as xw:
        out_df.to_excel(xw, sheet_name="타임라인", index=False)
        pd.DataFrame(ref or [{"출원번호": ""}]).to_excel(xw, sheet_name="뺀 후보(관련 근거 없음)", index=False)
        found9 = {K.reg9(r.get("registerNumber", "")) for r in apps.values()}
        g1 = gl.assign(**{"KIPRIS로 다시 찾음": gl["특허번호"].map(lambda x: "예" if K.reg9(x) in found9 else "아니요")})
        g1[["특허번호", "특허권자", "만료일", "상태", "발명의 명칭", "KIPRIS로 다시 찾음"]].to_excel(xw, sheet_name="그린리스트 등재", index=False)
        stt = {f"{a[:2]}-{a[2:6]}-{a[6:]}": apps[a].get("registerStatus", "") for a in apps}
        o3 = []
        kr_by_pri = {}
        for no_, inf_ in ob_info.items():
            if inf_.get("kr_app") and inf_.get("우선일"):
                kr_by_pri.setdefault(inf_["우선일"], set()).update(inf_["kr_app"])
        for _, x in ob_i.iterrows():
            inf = ob_info.get(x["미국 특허"], {})
            kr = [f"{a[:2]}-{a[2:6]}-{a[6:]}" for a in inf.get("kr_app", [])]
            pdt = pd.to_datetime(inf.get("우선일", ""), errors="coerce")
            sib = sorted(kr_by_pri.get(inf.get("우선일", ""), set()))
            if kr:
                why = "한국에 있음"
            elif sib:
                why = "한국에 같은 우선권 출원 있음 (미국 계속출원)"
                kr = [f"{a[:2]}-{a[2:6]}-{a[6:]}" for a in sib]
            elif pd.isna(pdt):
                why = "확인 필요 (우선일 모름)"
            elif pdt + pd.DateOffset(months=31) < TODAY:
                why = f"국내 미등록 확정 (우선일 {pdt:%Y-%m}, 한국 출원 기한 지남)"
            else:
                why = f"아직 한국 출원 가능 (기한 {pdt + pd.DateOffset(months=31):%Y-%m}) — 주의"
            o3.append({"판단": why, "미국 특허": x["미국 특허"], "미국 만료": x["만료"], "물질(DS)": x["물질(DS)"], "제품(DP)": x["제품(DP)"],
                       "용도코드": x["용도코드"], "제목": inf.get("제목", ""), "권리자": inf.get("권리자", ""), "우선일": inf.get("우선일", ""),
                       "청구항1(영문)": inf.get("청구항1", ""), "한국 대응": ", ".join(f"{k}({stt.get(k, '')})" for k in kr) or "없음"})
        pd.DataFrame(o3 or [{"판단": ""}]).to_excel(xw, sheet_name="국내 미등록(미국)", index=False)
        pd.DataFrame([{"날짜": d, "사건": lab} for d, lab in ev] or [{"날짜": "", "사건": ""}]).to_excel(xw, sheet_name="제품 사건", index=False)
        pd.DataFrame([{"항목": "성분", "값": f"{kor} ({ING})"}, {"항목": "물질특허 만료", "값": f"{sub_exp:%Y-%m-%d}" if pd.notna(sub_exp) else ""},
                      {"항목": "만든 날", "값": f"{TODAY:%Y-%m-%d}"}, {"항목": "KIPRIS 호출", "값": K.TOTAL["n"]},
                      {"항목": "저장본 사용", "값": K.CACHED["n"]}, {"항목": "알림", "값": STOPPED["why"]}]).to_excel(xw, sheet_name="요약", index=False)
    print(out_df[["계열 묶음", "출원번호", "상태", "출원일", "형식 유형", "적응증", "핵심 조건", "출원인"]].to_string(index=False))
    print("사건:", ev, "· KIPRIS 호출:", K.TOTAL["n"], "· 저장본 사용:", K.CACHED["n"], STOPPED["why"])
    import json
    by_key, nkeys = K.key_report()
    json.dump({"ing": ING, "kor": kor, "calls": K.TOTAL["n"], "cached": K.CACHED["n"], "by_key": by_key, "nkeys": nkeys},
              open(os.environ.get("META", "out/kipris_meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
