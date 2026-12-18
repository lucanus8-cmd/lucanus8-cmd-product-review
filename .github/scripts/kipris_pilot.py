"""KIPRIS Plus 로 성분별 특허를 찾아 ① 그린리스트 등재 ② 그린리스트 미등재(등록·심사 중) ③ 국내 미등록(미국만)으로 나눈다.

입력: build_kipris_prep.py 가 만든 out/kipris_prep/*.csv (검색어·식약처 특허·Orange Book·특허권자·관련성 단어)
호출: getAdvancedSearch(검색) · getBibliographyDetailInfoSearch(서지상세: 청구항·상태) · patentFamilyInfo(패밀리)
      성분마다 호출 수를 세고, 전체 상한(MAX_CALLS)을 넘지 않는다. 키는 출력하지 않는다.
출력: out/kipris_pilot/특허대조.xlsx + 성분별 호출 수
공개 자료만 다룬다(매출 없음).
"""
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date

import pandas as pd

KEY = (os.environ.get("KIPRIS_API_KEY") or "").strip()
PREP = os.environ.get("PREP", "out/kipris_prep")
OUT = os.environ.get("OUT", "out/kipris_pilot")
MAX_CALLS = int(os.environ.get("MAX_CALLS") or "220")
DETAIL_MAX = int(os.environ.get("DETAIL_MAX") or "30")
FAMILY_MAX = int(os.environ.get("FAMILY_MAX") or "8")
BASE = "http://plus.kipris.or.kr/kipo-api/kipi/patUtiModInfoSearchSevice"
KOR = {"upadacitinib": "우파다시티닙", "tegoprazan": "테고프라잔", "empagliflozin": "엠파글리플로진",
       "edoxaban": "에독사반", "apixaban": "아픽사반", "mirabegron": "미라베그론", "dapagliflozin": "다파글리플로진",
       "tofacitinib": "토파시티닙", "vibegron": "비베그론", "linagliptin": "리나글립틴",
       "rivaroxaban": "리바록사반", "ticagrelor": "티카그렐러", "baricitinib": "바리시티닙",
       "vonoprazan": "보노프라잔", "fexuprazan": "펙수프라잔"}
ALIVE = {"공개", "등록"}
PHARMA_IPC = re.compile(r"\b(A61K|A61P|C07[A-Z]|C12[A-Z])")
LEGAL = re.compile(r"^(주식회사|유한회사|아베|게엠베하|인코포레이티드|인크\.?|엘엘씨\.?|코포레이션|컴퍼니|컴파니|리미티드|"
                   r"악티엔게젤샤프트|에스\.?에이\.?|가부시키가이샤|파마|파마수티컬스?|파마슈티칼스?|앤드|캄파니|"
                   r"인터내셔날|홀딩스|\(주\)|㈜)$")

CALLS = defaultdict(int)
TOTAL = {"n": 0}


class OutOfCalls(Exception):
    pass


def call(ing, op, params):
    if TOTAL["n"] >= MAX_CALLS:
        raise OutOfCalls()
    q = dict(params)
    q["ServiceKey"] = KEY
    url = f"{BASE}/{op}?" + urllib.parse.urlencode(q)
    TOTAL["n"] += 1
    CALLS[ing] += 1
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
                body = r.read()
            root = ET.fromstring(body)
            code = (root.findtext(".//resultCode") or "").strip()
            if code and code != "00":
                print(f"   [{op}] 결과코드 {code} {root.findtext('.//resultMsg')}")
                return None
            return root
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    print(f"   [{op}] 실패: {type(last).__name__} {str(last)[:120]}")
    return None


def items(root):
    if root is None:
        return [], 0
    out = []
    for it in root.iter("item"):
        out.append({c.tag: (c.text or "").strip() for c in it})
    tc = root.findtext(".//totalCount") or "0"
    return out, int(re.sub(r"\D", "", tc) or 0)


def norm(x):
    return re.sub(r"[\s\-·,.()]", "", str(x)).lower()


def owner_base(name):
    toks = [t for t in re.split(r"\s+", re.sub(r"\(주\)|㈜", " ", str(name)).strip()) if t]
    toks = [t for t in toks if not LEGAL.match(t)]
    if not toks:
        return ""
    if toks[0] in ("한국",) and len(toks) > 1:
        toks = toks[1:]
    if toks[0].startswith("한국") and len(toks[0]) > 4:      # 한국아스트라제네카 → 아스트라제네카
        toks[0] = toks[0][2:]
    return toks[0] if len(toks[0]) >= 4 or len(toks) == 1 else " ".join(toks[:2])


def claim_type(c1, title):
    s = re.sub(r"\s+", " ", c1 or "").strip()
    end = s[-90:]
    if not s:
        return "청구항 없음"
    if re.search(r"제조\s?방법|제조하는 방법|공정\.?$|합성 방법|제조 방법", end):
        return "제법"
    if re.search(r"결정|무정형|수화물|용매화물|공결정|다형", s[:250] + end) and re.search(r"화합물|결정|염|형태|형\.?$", end):
        return "물질형태(염·결정)"
    if re.search(r"화합물|약학적으로 허용되는 염|약제학적으로 허용가능한 염|입체이성질체", end) and not re.search(r"조성물|제제", end):
        return "물질"
    if re.search(r"(치료|예방|개선)용|치료 방법|치료하는 방법|용도|사용하기 위한|에 사용", s):
        if re.search(r"조성물|제제|방법|용도", end):
            return "용도"
    if re.search(r"조성물|제제|정제|캡슐|제형|키트|과립|필름", end):
        combo = bool(re.search(r"병용|복합|조합|및.{0,40}(포함|함유)", s[:400] + str(title)))
        return "복합제·병용" if combo else "조성·제형"
    return "기타"


def reg9(x):
    d = re.sub(r"\D", "", str(x))
    return d[:9] if len(d) >= 9 else ""


def main():
    if not KEY:
        print("KIPRIS_API_KEY 없음")
        return 1
    os.makedirs(OUT, exist_ok=True)
    rd = lambda f: pd.read_csv(os.path.join(PREP, f), dtype=str).fillna("")
    terms, green, ob, owners, rel = rd("terms.csv"), rd("greenlist.csv"), rd("orangebook.csv"), rd("owners.csv"), rd("relevance.csv")
    ings = list(dict.fromkeys(terms["성분"]))
    today = pd.Timestamp(date.today())
    S1, S2, S3, SUMM = [], [], [], []

    for ing in ings:
        k = KOR.get(ing, ing)
        print(f"\n######## {k} ({ing})")
        t = terms[terms["성분"] == ing]
        names = [ing, k] + [v for v in t.loc[t["종류"].str.contains("염|한글명"), "값"] if 3 <= len(v) <= 60]
        devs = []
        for v in t.loc[t["종류"] == "개발코드", "값"]:
            nv = re.sub(r"[\s\-]", "", v)
            if re.fullmatch(r"[A-Z]{2,5}\d{3,7}[A-Z]?", nv) and nv not in [re.sub(r"[\s\-]", "", d) for d in devs]:
                devs.append(v)
        devs = devs[:3]
        cas = list(t.loc[t["종류"] == "CAS", "값"])[:1]
        names += devs + cas
        r = rel[rel["성분"] == ing]
        cls = list(r.loc[r["종류"] == "계열·기전", "단어"])
        ind = list(r.loc[r["종류"] == "적응증", "단어"])
        cls_ko = [w for w in cls if re.search(r"[가-힣]", w)] or cls
        ind_ko = [w for w in ind if re.search(r"[가-힣]", w)] or ind
        o = owners[owners["성분"] == ing]
        obase = []
        for n in list(o.loc[o["출처"].str.contains("그린리스트|국내 신약"), "이름"]):
            for part in str(n).split("|"):
                b = owner_base(part.split(",")[0])
                if b and b not in obase and "*" not in b:
                    obase.append(b)
        obase = obase[:2]
        print("   검색어:", names[:6], "· 개발코드:", devs, "· CAS:", cas, "· 특허권자:", obase)

        # ── 검색 (공개·등록·소멸 모두 받는다)
        cand = {}

        def add(rows, how, owner=""):
            for it in rows:
                an = it.get("applicationNumber", "")
                if not an:
                    continue
                c = cand.setdefault(an, dict(it, 찾은방법=set(), 특허권자검색=""))
                c["찾은방법"].add(how)
                if owner:
                    c["특허권자검색"] = owner
        try:
            for w in [ing, k] + devs + cas:
                rows, tc = items(call(ing, "getAdvancedSearch", {"word": w, "numOfRows": 500, "pageNo": 1}))
                print(f"   검색 '{w}': {tc}건 (받음 {len(rows)})")
                add(rows, f"이름:{w}")
            for ob_ in obase:
                for w in (cls_ko[:1] + ind_ko[:1]):
                    rows, tc = items(call(ing, "getAdvancedSearch", {"applicant": ob_, "word": w, "numOfRows": 500, "pageNo": 1}))
                    print(f"   검색 출원인='{ob_}' + '{w}': {tc}건 (받음 {len(rows)})")
                    add(rows, f"특허권자:{ob_}+{w}", ob_)
        except OutOfCalls:
            print("   호출 상한 도달 — 검색 중단")

        # ── 관련성 (검색 결과의 제목·초록·IPC)
        keep = []
        for an, c in cand.items():
            txt = norm(c.get("inventionTitle", "") + " " + c.get("astrtCont", ""))
            strong = any(norm(n) and norm(n) in txt for n in names)
            cl = any(norm(w) in txt for w in cls)
            idn = any(norm(w) in txt for w in ind)
            ipc = bool(PHARMA_IPC.search(c.get("ipcNumber", "")))
            if strong:
                lv = "강함(성분·코드 이름)"
            elif cl and (idn or ipc):
                lv = "중간(계열+적응증/의약분류)"
            else:
                continue
            c["관련성"] = lv
            keep.append(c)
        alive = [c for c in keep if c.get("registerStatus", "") in ALIVE]
        print(f"   후보 {len(cand)}건 → 관련 {len(keep)}건 → 살아 있음(공개·등록) {len(alive)}건")

        # ── 상세 (청구항 1항·상태): 특허권자 검색으로 찾은 것 → 심사 중 → 강함 순
        def prio(c):
            return (0 if c["특허권자검색"] else 1, 0 if c.get("registerStatus") == "공개" else 1,
                    0 if c["관련성"].startswith("강함") else 1, c.get("applicationDate", ""))
        alive.sort(key=prio)
        fam_done = 0
        ob_i = ob[ob["성분"] == ing].copy()
        ob_nums = {re.sub(r"\D", "", x): x for x in ob_i["미국 특허"]}
        us_hit = defaultdict(list)
        for c in alive[:DETAIL_MAX]:
            try:
                root = call(ing, "getBibliographyDetailInfoSearch", {"applicationNumber": c["applicationNumber"]})
            except OutOfCalls:
                print("   호출 상한 도달 — 상세 중단")
                break
            if root is None:
                continue
            cl_ = [x.text or "" for x in root.iter("claim")]
            c["청구항1"] = re.sub(r"\s+", " ", cl_[0])[:300] if cl_ else ""
            c["청구항수"] = len(cl_)
            c["유형(청구항1)"] = claim_type(cl_[0] if cl_ else "", c.get("inventionTitle", ""))
            c["상세"] = True
            # 패밀리: 미국 Orange Book 특허가 있는 성분에서, 특허권자·강함 후보 일부만
            if ob_nums and fam_done < FAMILY_MAX and (c["특허권자검색"] or c["관련성"].startswith("강함")):
                try:
                    fr = call(ing, "patentFamilyInfo", {"applicationNumber": c["applicationNumber"]})
                except OutOfCalls:
                    fr = None
                fam_done += 1
                fams = []
                if fr is not None:
                    for f in fr.iter("patentFamilyInfo"):
                        d = {x.tag: (x.text or "").strip() for x in f}
                        fams.append(f"{d.get('countryCode', '')} {d.get('literatureNumber', '') or d.get('applicationNumber', '')}")
                        if d.get("countryCode", "").upper() == "US":
                            num = re.sub(r"\D", "", d.get("literatureNumber", ""))
                            for k2 in ob_nums:
                                if k2 and (num == k2 or num.startswith(k2) or k2 in num):
                                    us_hit[ob_nums[k2]].append(c["applicationNumber"])
                c["패밀리(일부)"] = "; ".join(fams[:8])
            time.sleep(0.2)

        # ── ①②③ 나누기
        g = green[green["성분"] == ing]
        gl = g[(g["구분"] == "제품특허")]
        gl_reg = {reg9(x): x for x in gl["특허번호"] if reg9(x)}
        et_reg = {reg9(x) for x in g.loc[g["구분"] == "기타특허", "특허번호"] if reg9(x)}
        kip_reg = {reg9(c.get("registerNumber", "")): c for c in keep if reg9(c.get("registerNumber", ""))}
        # ① 식약처 그린리스트(존속) + KIPRIS 로 다시 찾았는지
        for _, x in gl[gl["상태"] == "등록"].iterrows():
            hit = kip_reg.get(reg9(x["특허번호"]))
            S1.append({"성분": k, "특허번호": x["특허번호"], "특허권자": x["특허권자"], "만료일": x["만료일"],
                       "발명의 명칭": x["발명의 명칭"], "KIPRIS 검색에 걸림": "예" if hit else "아니오",
                       "KIPRIS 상태": hit.get("registerStatus", "") if hit else ""})
        # ② 미등재 (공개·등록)
        n_new = 0
        for c in keep:
            if c.get("registerStatus") not in ALIVE:
                continue
            r9 = reg9(c.get("registerNumber", ""))
            if r9 and r9 in gl_reg:
                continue
            src = "식약처 기타특허에도 있음" if r9 and r9 in et_reg else "KIPRIS에서 새로 찾음"
            n_new += src.startswith("KIPRIS")
            ad = c.get("applicationDate", "")
            exp = f"{int(ad[:4]) + 20}-{ad[4:6]}-{ad[6:8]} (추정·연장 미반영)" if c.get("registerStatus") == "등록" and len(ad) == 8 else ""
            S2.append({"성분": k, "상태": "심사 중(공개)" if c.get("registerStatus") == "공개" else "등록(존속)",
                       "출원번호": c.get("applicationNumber", ""), "등록번호": c.get("registerNumber", ""),
                       "출원인": c.get("applicantName", ""), "출원일": ad, "만료(추정)": exp,
                       "유형(청구항1)": c.get("유형(청구항1)", "상세 안 봄"), "발명의 명칭": c.get("inventionTitle", ""),
                       "관련성": c["관련성"], "특허권자 검색으로 찾음": "예" if c["특허권자검색"] else "",
                       "출처": src, "찾은 방법": ", ".join(sorted(c["찾은방법"]))[:120],
                       "청구항1(앞부분)": c.get("청구항1", ""), "패밀리(일부)": c.get("패밀리(일부)", "")})
        # ③ 미국 Orange Book (안 끝난 것) — 한국 대응을 패밀리로 찾았는지
        ob_i["_e"] = pd.to_datetime(ob_i["만료"], errors="coerce", format="%b %d, %Y")
        n3 = 0
        for _, x in ob_i[ob_i["_e"].fillna(pd.Timestamp(0)) >= today].iterrows():
            kr = us_hit.get(x["미국 특허"], [])
            n3 += 0 if kr else 1
            S3.append({"성분": k, "미국 특허": x["미국 특허"], "미국 만료": x["_e"].strftime("%Y-%m-%d"),
                       "물질(DS)": x["물질(DS)"], "제품(DP)": x["제품(DP)"], "용도코드": x["용도코드"], "미국 제품": x["제품명"],
                       "한국 대응(패밀리)": ", ".join(kr) if kr else "검색 범위에서 못 찾음 → 국내 미등록 후보"})
        refind = sum(1 for s in S1 if s["성분"] == k and s["KIPRIS 검색에 걸림"] == "예")
        nglist = sum(1 for s in S1 if s["성분"] == k)
        line = {"성분": k, "① 그린리스트(존속)": nglist, "① KIPRIS로 다시 찾음": f"{refind}/{nglist}",
                "② 미등재(등록·심사 중)": sum(1 for s in S2 if s["성분"] == k),
                "② 그중 KIPRIS에서 새로 찾음": n_new,
                "② 그중 심사 중": sum(1 for s in S2 if s["성분"] == k and s["상태"].startswith("심사")),
                "③ 미국 특허(안 끝난 것)": sum(1 for s in S3 if s["성분"] == k), "③ 한국 대응 못 찾음": n3,
                "KIPRIS 호출 수": CALLS[ing]}
        SUMM.append(line)
        print("  ", line)

    with pd.ExcelWriter(os.path.join(OUT, "특허대조.xlsx"), engine="openpyxl") as w:
        for name, df in [("요약", pd.DataFrame(SUMM)), ("① 그린리스트 등재", pd.DataFrame(S1)),
                         ("② 그린리스트 미등재", pd.DataFrame(S2)), ("③ 국내 미등록(미국)", pd.DataFrame(S3))]:
            df.to_excel(w, sheet_name=name, index=False)
        for ws in w.book.worksheets:
            for col in ws.columns:
                L = max(len(str(c.value or "")) for c in list(col)[:300])
                ws.column_dimensions[col[0].column_letter].width = min(55, max(8, L * 1.15))
            ws.freeze_panes = "B2"
    print("\n총 호출:", TOTAL["n"], "· 성분별:", dict(CALLS))
    s2 = pd.DataFrame(S2)
    if len(s2):
        print("\n② 예시 (심사 중·특허권자 검색 먼저):")
        print(s2.sort_values(["상태", "특허권자 검색으로 찾음"], ascending=[False, False])
              [["성분", "상태", "출원인", "유형(청구항1)", "발명의 명칭", "출처"]].head(25).to_string(index=False, max_colwidth=40))
    return 0


if __name__ == "__main__":
    sys.exit(main())
