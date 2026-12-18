"""KIPRIS 대조 준비 (키 없이) — 시범 성분 10개의 검색어·그린리스트·Orange Book·특허권자·관련성 단어를 모은다.

만드는 것 (OUT 폴더, 공개 자료만 — 매출 없음):
  terms.csv       성분별 검색어: 국제일반명·염 이름·한글명·개발코드·CAS·화학명(IUPAC)  ← PubChem·식약처 자료
  greenlist.csv   식약처 특허 자료: 제품특허(그린리스트 등재)·기타특허 (번호·특허권자·만료·상태·발명 명칭)
  orangebook.csv  미국 Orange Book 등재 특허 (번호·만료·물질/제품 여부·용도코드·제품명·회사)
  owners.csv      특허권자·오리지널사 이름 (그린리스트 특허권자 + 국내 신약 허가 업체 + 미국 신청 회사)
  relevance.csv   관련성 단어: 계열·기전, 적응증 (한글·영문)
  summary.txt     성분별 한 줄 요약
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict

import pandas as pd

sys.path.insert(0, ".")
sys.path.insert(0, ".github/scripts")
import key_rules  # noqa: E402

OUT = os.environ.get("OUT", "out/kipris_prep")
UA = {"User-Agent": "Mozilla/5.0 (product-review robot; public data)"}

# 시범 성분 10개: 영문(INN) · 계열·기전 단어 · 적응증 단어
ING = {
    "upadacitinib": (["JAK", "JAK1", "Janus kinase", "야누스 키나제"],
                     ["rheumatoid arthritis", "psoriatic arthritis", "ankylosing spondylitis", "atopic dermatitis",
                      "ulcerative colitis", "Crohn", "류마티스", "건선성 관절염", "강직성 척추염", "아토피", "궤양성 대장염", "크론"]),
    "tegoprazan": (["potassium-competitive acid blocker", "P-CAB", "칼륨경쟁적", "위산 분비", "acid pump"],
                   ["gastroesophageal reflux", "erosive esophagitis", "gastric ulcer", "Helicobacter",
                    "위식도역류", "미란성 식도염", "위궤양", "헬리코박터"]),
    "empagliflozin": (["SGLT2", "SGLT-2", "sodium-glucose cotransporter", "나트륨-포도당 공동수송체"],
                      ["type 2 diabetes", "heart failure", "chronic kidney disease", "제2형 당뇨", "심부전", "만성 신장"]),
    "edoxaban": (["factor Xa", "FXa", "Xa 인자", "anticoagulant", "항응고"],
                 ["atrial fibrillation", "stroke", "venous thromboembolism", "deep vein thrombosis", "pulmonary embolism",
                  "심방세동", "뇌졸중", "정맥혈전색전증", "심부정맥혈전증", "폐색전증"]),
    "apixaban": (["factor Xa", "FXa", "Xa 인자", "anticoagulant", "항응고"],
                 ["atrial fibrillation", "stroke", "venous thromboembolism", "deep vein thrombosis", "pulmonary embolism",
                  "심방세동", "뇌졸중", "정맥혈전색전증", "심부정맥혈전증", "폐색전증"]),
    "mirabegron": (["beta-3 adrenergic", "β3", "beta3", "베타-3", "β3-아드레날린"],
                   ["overactive bladder", "urinary incontinence", "과민성 방광", "요실금", "빈뇨"]),
    "dapagliflozin": (["SGLT2", "SGLT-2", "sodium-glucose cotransporter", "나트륨-포도당 공동수송체"],
                      ["type 2 diabetes", "heart failure", "chronic kidney disease", "제2형 당뇨", "심부전", "만성 신장"]),
    "tofacitinib": (["JAK", "Janus kinase", "야누스 키나제"],
                    ["rheumatoid arthritis", "psoriatic arthritis", "ulcerative colitis", "ankylosing spondylitis",
                     "류마티스", "건선성 관절염", "궤양성 대장염", "강직성 척추염"]),
    "vibegron": (["beta-3 adrenergic", "β3", "beta3", "베타-3", "β3-아드레날린"],
                 ["overactive bladder", "urinary incontinence", "과민성 방광", "요실금", "빈뇨"]),
    "linagliptin": (["DPP-4", "DPP-IV", "dipeptidyl peptidase", "디펩티딜 펩티다제"],
                    ["type 2 diabetes", "제2형 당뇨"]),
    "rivaroxaban": (["factor Xa", "FXa", "Xa 인자", "anticoagulant", "항응고"],
                    ["atrial fibrillation", "stroke", "venous thromboembolism", "coronary artery disease", "peripheral artery disease",
                     "심방세동", "뇌졸중", "정맥혈전색전증", "관상동맥", "말초동맥"]),
    "ticagrelor": (["P2Y12", "ADP 수용체", "항혈소판", "antiplatelet", "platelet aggregation", "혈소판 응집"],
                   ["acute coronary syndrome", "myocardial infarction", "stroke", "급성 관상동맥 증후군", "심근경색", "뇌졸중"]),
    "baricitinib": (["JAK", "JAK1", "JAK2", "Janus kinase", "야누스 키나제"],
                    ["rheumatoid arthritis", "atopic dermatitis", "alopecia areata", "류마티스", "아토피", "원형 탈모", "원형탈모"]),
    "vonoprazan": (["potassium-competitive acid blocker", "P-CAB", "칼륨경쟁적", "위산 분비", "acid pump"],
                   ["gastroesophageal reflux", "erosive esophagitis", "gastric ulcer", "Helicobacter",
                    "위식도역류", "미란성 식도염", "위궤양", "헬리코박터"]),
    "fexuprazan": (["potassium-competitive acid blocker", "P-CAB", "칼륨경쟁적", "위산 분비", "acid pump"],
                   ["gastroesophageal reflux", "erosive esophagitis", "gastritis", "gastric ulcer",
                    "위식도역류", "미란성 식도염", "위염", "위궤양"]),
}
_ONLY = [x.strip().lower() for x in (os.environ.get("INGS") or "").split(",") if x.strip()]
if _ONLY:
    ING = {k: ING.get(k, ([], [])) for k in _ONLY}       # 목록에 없는 성분도 받는다(계열·적응증 낱말 없이)
# 한글 성분명(염 뗀 이름) — 식약처 자료의 한글명은 '다파글리플로진프로판디올수화물'처럼 염이 붙어 있어 따로 둔다
KOR = {"upadacitinib": "우파다시티닙", "tegoprazan": "테고프라잔", "empagliflozin": "엠파글리플로진",
       "edoxaban": "에독사반", "apixaban": "아픽사반", "mirabegron": "미라베그론", "dapagliflozin": "다파글리플로진",
       "tofacitinib": "토파시티닙", "vibegron": "비베그론", "linagliptin": "리나글립틴",
       "rivaroxaban": "리바록사반", "ticagrelor": "티카그렐러", "baricitinib": "바리시티닙",
       "vonoprazan": "보노프라잔", "fexuprazan": "펙수프라잔"}
DEV = re.compile(r"^[A-Z]{1,6}[- ]?\d{2,8}[A-Z]?$")
DEV_NOISE = re.compile(r"^(DTXSID|DTXCID|MFCD|CHEMBL|SCHEMBL|GTPL|DB\d|AKOS|AS-|HY-|CS-|BCP|EX-A|ZINC|NSC|UNII|SB\d|BDBM|CCG-|J\d|Q\d|D\d{4})", re.I)
SALT_NOISE = re.compile(r"\[|component|CRS|standard|13C|\bD\d\b|impurity|metabolite", re.I)
CAS = re.compile(r"^\d{2,7}-\d{2}-\d$")


def get(url, timeout=120, tries=4):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                raise
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(5 * (i + 1))
    raise last


def pubchem(name):
    """동의어에서 개발코드·CAS·염 이름, 속성에서 IUPAC 이름."""
    q = urllib.parse.quote(name)
    out = {"dev": [], "cas": [], "salt": [], "iupac": "", "cid": ""}
    try:
        j = json.loads(get(f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{q}/synonyms/JSON"))
        info = j["InformationList"]["Information"][0]
        out["cid"] = str(info.get("CID", ""))
        syn = info.get("Synonym", [])
        for s in syn[:400]:
            t = s.strip()
            if CAS.match(t) and t not in out["cas"]:
                out["cas"].append(t)
            elif DEV.match(t.upper()) and t.upper() == t and not DEV_NOISE.match(t) and t not in out["dev"]:
                out["dev"].append(t)
            elif (name.lower() in t.lower() and t.lower() != name.lower() and len(t) < 60
                  and not SALT_NOISE.search(t) and t not in out["salt"]):
                out["salt"].append(t)
        time.sleep(0.4)
        p = json.loads(get(f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{out['cid']}/property/IUPACName/JSON"))
        out["iupac"] = p["PropertyTable"]["Properties"][0].get("IUPACName", "")
    except Exception as e:  # noqa: BLE001
        print(f"   PubChem 못 읽음 {name}: {type(e).__name__} {str(e)[:120]}")
    time.sleep(0.4)
    out["dev"] = out["dev"][:12]
    out["cas"] = out["cas"][:4]
    out["salt"] = out["salt"][:12]
    return out


def orange_book():
    """FDA Orange Book (products.txt · patent.txt, '~' 구분). FDA가 가끔 막아서(429) 기다렸다 세 번까지. 받은 파일은 OB_ZIP 에 둔다."""
    raw, last = None, None
    for wait in (0, 90, 240):
        time.sleep(wait)
        try:
            raw = get("https://www.fda.gov/media/76860/download", timeout=300)
            break
        except Exception as e:  # noqa: BLE001
            last = e
            print("Orange Book 받기 실패, 기다렸다 다시:", type(e).__name__, str(e)[:80])
    if raw is None:
        raise last
    try:
        open(os.environ.get("OB_ZIP", "out/orangebook.zip"), "wb").write(raw)
    except Exception:  # noqa: BLE001
        pass
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = {n.lower(): n for n in z.namelist()}

    def read(fn):
        n = next(v for k, v in names.items() if k.endswith(fn))
        return pd.read_csv(io.BytesIO(z.read(n)), sep="~", dtype=str, encoding="latin-1").fillna("")
    return read("products.txt"), read("patent.txt")


def _n(x):
    return re.sub(r"[\s\-·,.()（）]", "", str(x)).lower()


def relevance(title, names, cls, ind):
    """발명의 명칭만 보고 매긴 관련성 (KIPRIS 에서는 초록·청구항까지 본다)."""
    t = _n(title)
    if not t:
        return "명칭 없음"
    if any(_n(v) and _n(v) in t for v in names):
        return "강함(성분·코드 이름)"
    c = any(_n(w) in t for w in cls)
    i = any(_n(w) in t for w in ind)
    if c and i:
        return "중간(계열+적응증)"
    if c:
        return "중간(계열)"
    if i:
        return "약함(적응증만)"
    return "명칭으로는 안 보임"


def company_variants(n):
    n = str(n).strip()
    base = re.sub(r"\(주\)|㈜|주식회사|\(유\)|유한회사", "", n).strip()
    return {n, base, f"{base} 주식회사", f"주식회사 {base}", f"{base}(주)", f"{base} 유한회사"}


# 식약처 자료에 자주 나오는 외국 제약사 한글 표기 (가려진 글자 맞추기용 후보)
KNOWN = ["베링거 인겔하임 인터내셔날 게엠베하", "브리스톨-마이어스 스퀴브 컴파니", "브리스톨-마이어스 스퀴브 파마 컴파니",
         "화이자 프로덕츠 인크.", "화이자 인코포레이티드", "라퀄리아 파마 인코포레이티드", "애브비 인코포레이티드",
         "다이이찌 산쿄 가부시키가이샤", "아스텔라스세이야쿠 가부시키가이샤", "머크 샤프 앤드 돔 엘엘씨", "노파르티스 아게",
         "일라이 릴리 앤드 캄파니", "얀센 파마슈티카 엔.브이.", "아스트라제네카 아베", "에프. 호프만-라 로슈 아게"]


def unmask(name, cands):
    """'한**품 주**사', '베링거 인**임' 처럼 가려진 이름을 맞춘다.
    ① 이름 전체가 후보(허가 업체명·안 가려진 특허권자·외국 제약사 표기)와 하나로 맞으면 그것
    ② 아니면 낱말마다 같은 길이의 후보 낱말과 하나로 맞으면 그 낱말로 바꾼다. 주소처럼 남는 '*' 괄호는 뺀다."""
    words = defaultdict(set)
    for c in list(cands) + KNOWN:
        for w in str(c).split():
            words[len(w)].add(w)
    out = []
    for part in [x.strip() for x in str(name).split("|")]:
        part = re.sub(r"\([^)]*\*[^)]*\)", "", part).strip()      # 가려진 주소 괄호
        if "*" not in part:
            out.append(part)
            continue
        rx = re.compile("^" + re.escape(part).replace("\\*", ".") + "$")
        hit = sorted({c for c in list(cands) + KNOWN if len(c) == len(part) and rx.match(c)})
        if len(hit) == 1:
            out.append(hit[0])
            continue
        toks = []
        for w in part.split():
            if "*" in w:
                wr = re.compile("^" + re.escape(w).replace("\\*", ".") + "$")
                h = sorted({x for x in words[len(w)] if wr.match(x)})
                w = h[0] if len(h) == 1 else w
            toks.append(w)
        j = " ".join(toks)
        out.append(j if "*" not in j else j + " (일부 못 풂)")
    return " | ".join(out)


def main():
    os.makedirs(OUT, exist_ok=True)
    # 식약처 자료 (사이트와 같은 방식으로 만든 파일)
    pat = pd.read_parquet("scout_data/patent.parquet")
    apv = pd.read_parquet("scout_data/approval.parquet")
    import scout_sources as ss
    cands = set()
    for x in apv["업체명"].dropna().astype(str).unique():
        cands |= company_variants(x)
    for x in pat["PATENTEE"].dropna().astype(str).unique():
        for part in x.split("|"):
            if "*" not in part:
                cands.add(part.strip())
    pat["_k"] = key_rules.ing_key_series(pat["INGR_ENG_NAME"])
    apv["_k"] = key_rules.ing_key_series(apv["주성분(영문)"])
    n0, m0 = len(pat), len(apv)
    # 복합제(다른 성분과 섞인 품목)의 특허·업체는 상대 성분 것이 섞이므로 단일제 품목만 본다
    pat = pat[ss.is_single_series(pat["INGR_NAME"].astype(str).fillna(""), pat["INGR_ENG_NAME"].astype(str).fillna(""))]
    apv = apv[ss.is_single_series(apv["주성분"].astype(str).fillna(""), apv["주성분(영문)"].astype(str).fillna(""))]
    print(f"식약처 특허 {n0:,}줄 → 단일제 {len(pat):,} · 허가 {m0:,}줄 → 단일제 {len(apv):,}")

    try:
        ob_prod, ob_pat = orange_book()
        print(f"Orange Book 제품 {len(ob_prod):,} · 특허 {len(ob_pat):,}")
    except Exception as e:  # noqa: BLE001
        ob_prod = ob_pat = None
        print("Orange Book 못 받음:", type(e).__name__, str(e)[:150])
        open(os.path.join(OUT, "ob_failed.txt"), "w").write(type(e).__name__)

    terms, green, obrows, owners, rel, summ = [], [], [], [], [], []
    for inn, (cls, ind) in ING.items():
        key = key_rules.ing_key(inn)
        pc = pubchem(inn)
        p = pat[pat["_k"] == key]
        a = apv[apv["_k"] == key]
        kor = sorted({x for x in p["INGR_NAME"].astype(str) if x and x != "nan"} |
                     {x for x in a.get("주성분", pd.Series(dtype=str)).astype(str) if x and x != "nan"})[:8]
        if inn not in KOR:
            # 목록에 없는 성분: 식약처 한글명에서 염·수화물 꼬리를 뗀 가장 짧은 이름
            base = sorted({re.sub(r"(염산염|황산염|말레산염|타르타르산염|베실산염|메실산염|숙신산염|푸마르산염|나트륨|칼륨|칼슘|"
                                  r"수화물|무수물|일수화물|이수화물|반수화물|L-|D-)+$", "", x) for x in kor if re.search(r"[가-힣]", x)}, key=len)
            KOR[inn] = base[0] if base else inn
        eng = sorted({x for x in p["INGR_ENG_NAME"].astype(str) if x and x != "nan"})[:8]
        for kind, vals in [("국제일반명", [inn]), ("한글 성분명", [KOR[inn]]), ("염·영문 표기(식약처)", eng), ("염·영문 표기(PubChem)", pc["salt"]),
                           ("한글명(식약처)", kor), ("개발코드", pc["dev"]), ("CAS", pc["cas"]),
                           ("화학명(IUPAC)", [pc["iupac"]] if pc["iupac"] else [])]:
            for v in vals:
                terms.append({"성분": inn, "종류": kind, "값": v})
        # 그린리스트·기타특허
        names = [inn, KOR[inn]] + eng + kor + pc["dev"] + pc["cas"] + pc["salt"]
        orig = {_n(x) for x in a.loc[a["신약구분"].astype(str).str.contains("신약", na=False), "업체명"]} if "신약구분" in a.columns else set()
        for no, g in p.groupby("DOMESTIC_PATENT_NO", sort=False):
            f = g.iloc[0]
            green.append({"성분": inn, "구분": f.get("PAGE_GB_NM", ""), "특허번호": no,
                          "특허권자": unmask(f.get("PATENTEE", ""), cands),
                          "명칭으로 본 관련성": relevance(f.get("DOMESTIC_INVN_NM", ""), names, cls, ind),
                          "만료일": f.get("DOMESTIC_END_DATE", ""), "상태": f.get("DOMESTIC_PATENT_STATUS", ""),
                          "유형코드": f.get("PATENT_GB_CODE", ""), "발명의 명칭": f.get("DOMESTIC_INVN_NM", ""),
                          "품목 수": g["품목기준코드"].nunique()})
        gl = p[p["PAGE_GB_NM"].astype(str) == "제품특허"]
        for o in sorted({x for x in gl["PATENTEE"].astype(str) if x and x != "nan"}):
            rels = {relevance(t, names, cls, ind) for t in gl.loc[gl["PATENTEE"].astype(str) == o, "DOMESTIC_INVN_NM"]}
            owners.append({"성분": inn, "출처": "그린리스트 특허권자", "이름": unmask(o, cands), "가려진 원문": o if "*" in o else "",
                           "그 특허들의 명칭 관련성": " / ".join(sorted(rels))})
        new = a[a["신약구분"].astype(str).str.contains("신약", na=False)] if "신약구분" in a.columns else a.iloc[0:0]
        for o in sorted({x for x in new["업체명"].astype(str) if x and x != "nan"}):
            owners.append({"성분": inn, "출처": "국내 신약 허가 업체", "이름": o, "가려진 원문": "", "그 특허들의 명칭 관련성": ""})
        # Orange Book
        nob = 0
        if ob_prod is not None:
            ingr = ob_prod["Ingredient"].str.upper()
            pr = ob_prod[ingr.str.contains(inn.upper(), na=False) & ~ingr.str.contains(";", na=False)
                         & (ob_prod["Appl_Type"] == "N")]   # 단일제 · 오리지널(NDA)만 — 제네릭(ANDA)은 특허를 등재하지 않는다
            apps = pr[["Appl_Type", "Appl_No", "Trade_Name", "Applicant_Full_Name", "Ingredient"]].drop_duplicates("Appl_No")
            for o in sorted(set(apps["Applicant_Full_Name"])):
                owners.append({"성분": inn, "출처": "미국 오리지널 회사(Orange Book NDA)", "이름": o, "가려진 원문": "", "그 특허들의 명칭 관련성": ""})
            pp = ob_pat[ob_pat["Appl_No"].isin(apps["Appl_No"])].copy()
            pp["_ped"] = pp["Patent_No"].str.contains(r"\*PED", na=False)
            pp["Patent_No"] = pp["Patent_No"].str.replace(r"\*PED", "", regex=True).str.strip()
            for no, g in pp.groupby("Patent_No"):
                ped = g[g["_ped"]]
                g = g[~g["_ped"]] if (~g["_ped"]).any() else g
                ap = apps[apps["Appl_No"].isin(g["Appl_No"])]
                obrows.append({"성분": inn, "미국 특허": no, "만료": g["Patent_Expire_Date_Text"].iloc[0],
                               "물질(DS)": "Y" if (g["Drug_Substance_Flag"] == "Y").any() else "",
                               "제품(DP)": "Y" if (g["Drug_Product_Flag"] == "Y").any() else "",
                               "용도코드": ", ".join(sorted({x for x in g["Patent_Use_Code"] if x})),
                               "제품명": ", ".join(sorted(set(ap["Trade_Name"]))),
                               "성분(원문)": ", ".join(sorted(set(ap["Ingredient"])))[:120],
                               "회사": ", ".join(sorted(set(ap["Applicant_Full_Name"]))),
                               "소아 독점 연장": ped["Patent_Expire_Date_Text"].iloc[0] if len(ped) else ""})
                nob += 1
        for w in cls:
            rel.append({"성분": inn, "종류": "계열·기전", "단어": w})
        for w in ind:
            rel.append({"성분": inn, "종류": "적응증", "단어": w})
        ngl = p.loc[p["PAGE_GB_NM"].astype(str) == "제품특허", "DOMESTIC_PATENT_NO"].nunique()
        net = p.loc[p["PAGE_GB_NM"].astype(str) == "기타특허", "DOMESTIC_PATENT_NO"].nunique()
        line = (f"{inn:14s} 키 {key:14s} | 검색어: 개발코드 {len(pc['dev'])} · CAS {len(pc['cas'])} · 화학명 {'있음' if pc['iupac'] else '없음'}"
                f" · 한글명 {len(kor)} | 그린리스트 {ngl}건 · 기타특허 {net}건 | Orange Book 특허 {nob}건"
                f" | 특허권자 {len({o['이름'] for o in owners if o['성분'] == inn})}곳")
        summ.append(line)
        print(line)
        print(f"     개발코드 예: {pc['dev'][:5]} · CAS: {pc['cas'][:2]} · 염: {pc['salt'][:3]}")

    def save(rows, fn):
        pd.DataFrame(rows).to_csv(os.path.join(OUT, fn), index=False, encoding="utf-8-sig")
    save(terms, "terms.csv"); save(green, "greenlist.csv"); save(obrows, "orangebook.csv")
    save(owners, "owners.csv"); save(rel, "relevance.csv")
    open(os.path.join(OUT, "summary.txt"), "w", encoding="utf-8").write("\n".join(summ) + "\n")
    print("\n파일:", sorted(os.listdir(OUT)))
    if obrows:
        print("\nOrange Book 예 (다파글리플로진):")
        for r in [r for r in obrows if r["성분"] == "dapagliflozin"][:8]:
            print("  ", r["미국 특허"], r["만료"], "DS" if r["물질(DS)"] else "", "DP" if r["제품(DP)"] else "", r["용도코드"], "|", r["제품명"][:40])
    gd = pd.DataFrame(green)
    print("\n식약처 특허의 '명칭으로 본 관련성' (구분별):")
    print(gd.groupby(["구분", "명칭으로 본 관련성"]).size().unstack(fill_value=0).to_string())
    od = pd.DataFrame(owners)
    print("\n가려진 이름 풀기:", int(od["가려진 원문"].astype(bool).sum()), "개 중 못 푼 것",
          int(od["이름"].astype(str).str.contains("후보|못 찾음").sum()))
    print("\n다파글리플로진 그린리스트:")
    print(gd[(gd["성분"] == "dapagliflozin") & (gd["구분"] == "제품특허")][["특허번호", "특허권자", "명칭으로 본 관련성", "발명의 명칭"]].to_string(max_colwidth=36))
    print("\n다파글리플로진 특허권자:")
    print(od[od["성분"] == "dapagliflozin"][["출처", "이름", "그 특허들의 명칭 관련성"]].to_string(max_colwidth=50))


if __name__ == "__main__":
    sys.exit(main())
