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
}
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
    """FDA Orange Book (products.txt · patent.txt, '~' 구분)."""
    raw = get("https://www.fda.gov/media/76860/download", timeout=300)
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = {n.lower(): n for n in z.namelist()}

    def read(fn):
        n = next(v for k, v in names.items() if k.endswith(fn))
        return pd.read_csv(io.BytesIO(z.read(n)), sep="~", dtype=str, encoding="latin-1").fillna("")
    return read("products.txt"), read("patent.txt")


def main():
    os.makedirs(OUT, exist_ok=True)
    # 식약처 자료 (사이트와 같은 방식으로 만든 파일)
    pat = pd.read_parquet("scout_data/patent.parquet")
    apv = pd.read_parquet("scout_data/approval.parquet")
    import scout_sources as ss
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

    terms, green, obrows, owners, rel, summ = [], [], [], [], [], []
    for inn, (cls, ind) in ING.items():
        key = key_rules.ing_key(inn)
        pc = pubchem(inn)
        p = pat[pat["_k"] == key]
        a = apv[apv["_k"] == key]
        kor = sorted({x for x in p["INGR_NAME"].astype(str) if x and x != "nan"} |
                     {x for x in a.get("주성분", pd.Series(dtype=str)).astype(str) if x and x != "nan"})[:8]
        eng = sorted({x for x in p["INGR_ENG_NAME"].astype(str) if x and x != "nan"})[:8]
        for kind, vals in [("국제일반명", [inn]), ("염·영문 표기(식약처)", eng), ("염·영문 표기(PubChem)", pc["salt"]),
                           ("한글명(식약처)", kor), ("개발코드", pc["dev"]), ("CAS", pc["cas"]),
                           ("화학명(IUPAC)", [pc["iupac"]] if pc["iupac"] else [])]:
            for v in vals:
                terms.append({"성분": inn, "종류": kind, "값": v})
        # 그린리스트·기타특허
        for no, g in p.groupby("DOMESTIC_PATENT_NO", sort=False):
            f = g.iloc[0]
            green.append({"성분": inn, "구분": f.get("PAGE_GB_NM", ""), "특허번호": no, "특허권자": f.get("PATENTEE", ""),
                          "만료일": f.get("DOMESTIC_END_DATE", ""), "상태": f.get("DOMESTIC_PATENT_STATUS", ""),
                          "유형코드": f.get("PATENT_GB_CODE", ""), "발명의 명칭": f.get("DOMESTIC_INVN_NM", ""),
                          "품목 수": g["품목기준코드"].nunique()})
        gl = p[p["PAGE_GB_NM"].astype(str) == "제품특허"]
        for o in sorted({x for x in gl["PATENTEE"].astype(str) if x and x != "nan"}):
            owners.append({"성분": inn, "출처": "그린리스트 특허권자", "이름": o})
        new = a[a["신약구분"].astype(str).str.contains("신약", na=False)] if "신약구분" in a.columns else a.iloc[0:0]
        for o in sorted({x for x in new["업체명"].astype(str) if x and x != "nan"}):
            owners.append({"성분": inn, "출처": "국내 신약 허가 업체", "이름": o})
        # Orange Book
        nob = 0
        if ob_prod is not None:
            ingr = ob_prod["Ingredient"].str.upper()
            pr = ob_prod[ingr.str.contains(inn.upper(), na=False) & ~ingr.str.contains(";", na=False)]   # 단일제만
            apps = pr[["Appl_Type", "Appl_No", "Trade_Name", "Applicant_Full_Name", "Ingredient"]].drop_duplicates("Appl_No")
            for o in sorted(set(apps["Applicant_Full_Name"])):
                owners.append({"성분": inn, "출처": "미국 신청 회사(Orange Book)", "이름": o})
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
    print("\n특허권자 예 (다파글리플로진):", [o["출처"][:6] + ":" + o["이름"] for o in owners if o["성분"] == "dapagliflozin"][:8])


if __name__ == "__main__":
    sys.exit(main())
