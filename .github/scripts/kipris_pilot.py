"""KIPRIS Plus 로 성분별 특허를 찾아 ① 그린리스트 등재 ② 그린리스트 미등재(등록·심사 중) ③ 국내 미등록(미국만)으로 나눈다.

입력: build_kipris_prep.py 가 만든 out/kipris_prep/*.csv (검색어·식약처 특허·Orange Book·특허권자·관련성 단어)
검색 축
  A 이름   : 국제일반명·한글명·개발코드·CAS·영문 화학명(IUPAC) 자유검색 (공개·등록·소멸 모두)
  B 기준특허: 그린리스트 특허를 등록번호로 찾아 실제 출원인·분류(IPC)·한글 화학명(물질특허 청구항 1항)을 얻는다
  C 특허권자: (실제 출원인 + 같은 IPC) · (출원인 + 계열/적응증 단어) · (청구범위 = 한글 화학명 특징 부분)
판정
  상세(서지상세: 청구항)를 본 뒤 '핵심'(명칭·청구항 1항에 성분명·화학명, 또는 같은 출원인+계열/적응증)과
  '참고'(초록에만 언급)로 나눈다. ②에는 핵심만, 참고는 따로.
  패밀리(openapi 형식)로 미국 Orange Book 특허의 한국 대응을 찾아 ③을 나눈다.
호출 수를 성분마다 세고 전체 상한(MAX_CALLS)을 넘지 않는다. 키는 출력하지 않는다. 공개 자료만(매출 없음).
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date

import pandas as pd

# 키 여러 개: KIPRIS_API_KEY, KIPRIS_API_KEY_2 … _9 중 들어 있는 것만 차례로 쓴다(키 값은 출력하지 않음).
# 번호 = Secret 이름의 번호(KIPRIS_API_KEY → 1, KIPRIS_API_KEY_2 → 2 …): 중간 키를 빼도 키별 사용량이 섞이지 않게
KEYIDS = [(i, (os.environ.get("KIPRIS_API_KEY" if i == 1 else f"KIPRIS_API_KEY_{i}") or "").strip()) for i in range(1, 10)]
KEYIDS = [(i, k) for i, k in KEYIDS if k]
KEYS = [k for _, k in KEYIDS]
KEY = KEYS[0] if KEYS else ""          # 예전 코드와 맞추기(키가 있는지 확인용)
KEY_SOFT = int(os.environ.get("KIPRIS_KEY_SOFT") or "950")   # 한 키를 이 달 이만큼 쓰면 다음 키로(무료 1,000건에 여유)
PREP = os.environ.get("PREP", "out/kipris_prep")
OUT = os.environ.get("OUT", "out/kipris_pilot")
MAX_CALLS = int(os.environ.get("MAX_CALLS") or "230")
DETAIL_MAX = int(os.environ.get("DETAIL_MAX") or "22")
FAMILY_MAX = int(os.environ.get("FAMILY_MAX") or "6")
B_KIPO = "http://plus.kipris.or.kr/kipo-api/kipi/patUtiModInfoSearchSevice"
B_OPEN = "https://plus.kipris.or.kr/openapi/rest/patUtiModInfoSearchSevice"
KOR = {"upadacitinib": "우파다시티닙", "tegoprazan": "테고프라잔", "empagliflozin": "엠파글리플로진",
       "edoxaban": "에독사반", "apixaban": "아픽사반", "mirabegron": "미라베그론", "dapagliflozin": "다파글리플로진",
       "tofacitinib": "토파시티닙", "vibegron": "비베그론", "linagliptin": "리나글립틴",
       "rivaroxaban": "리바록사반", "ticagrelor": "티카그렐러", "baricitinib": "바리시티닙",
       "vonoprazan": "보노프라잔", "fexuprazan": "펙수프라잔"}
ALIVE = {"공개", "등록"}
PHARMA_IPC = re.compile(r"\b(A61K|A61P|C07[A-Z]|C12[A-Z])")
LEGAL = re.compile(r"^(주식회사|유한회사|아베|게엠베하|인코포레이티드|인크\.?|엘엘씨\.?|코포레이션|컴퍼니|컴파니|리미티드|"
                   r"악티엔게젤샤프트|에스\.?에이\.?|가부시키가이샤|파마|파마수티컬스?|파마슈티칼스?|앤드|캄파니|"
                   r"인터내셔날|홀딩스|\(주\)|㈜|\(유\))$")
DEV_NOISE = re.compile(r"^(HSDB|GLXC|MSK|AC|WHO|EBC|FT|MS|CS|HY|AKOS|BCP|NSC|SCHEMBL|ZINC|DTX|MFCD|CHEMBL|GTPL|DB|UNII|"
                       r"BDBM|CCG|SB|AS|BLI|HB|E|J|Q|D|EX|AB|BRD|STL|SMR|KS|NCGC|AK|LS|MLS)[\s\-]?\d", re.I)

CALLS = defaultdict(int)
TOTAL = {"n": 0}


class OutOfCalls(Exception):
    pass


# 받은 응답 저장(KIPRIS_CACHE 폴더): 같은 요청은 다시 부르지 않아 월 한도를 아낀다. 키는 주소·내용에서 지우고 저장.
CACHE = os.environ.get("KIPRIS_CACHE", "")
CACHE_READ = os.environ.get("KIPRIS_CACHE_READ", "1") == "1"
CACHED = {"n": 0}


def _ckey(url):
    import hashlib
    u = re.sub(r"(ServiceKey|accessKey)=[^&]*&?", "", url)
    return os.path.join(CACHE, hashlib.sha1(u.encode()).hexdigest()[:20] + ".xml")


def _load_used():
    """이번 달 키별 사용량(사이트 usage.json 의 'YYYY-MM_by_key') — 번호(1, 2, …) → 건수. 파일이 없으면 0."""
    p = os.environ.get("KIPRIS_USAGE", "")
    try:
        js = json.load(open(p, encoding="utf-8")) if p and os.path.exists(p) else {}
    except Exception:  # noqa: BLE001
        js = {}
    mon = date.today().strftime("%Y-%m")
    by = js.get(f"{mon}_by_key")
    if isinstance(by, dict):
        return {int(k): int(v) for k, v in by.items() if str(k).isdigit()}
    if isinstance(js.get(mon), (int, float)):       # 키별 기록 전: 이 달 전체를 첫 번째 키 몫으로
        return {1: int(js[mon])}
    return {}


USED = _load_used()
KEYCALLS = defaultdict(int)        # 이번 실행에서 키별로 부른 수 (번호 1, 2, …)
SPENT = set()                      # 이번 실행 중 '한도 초과'를 받은 키 번호
QUOTA = re.compile(r"LIMIT|EXCEED|QUOTA|초과|한도|횟수", re.I)


def _pick():
    for i, k in KEYIDS:
        if i in SPENT or USED.get(i, 0) + KEYCALLS[i] >= KEY_SOFT:
            continue
        return i, k
    return None, None


def _strip_keys(b):
    for k in KEYS:
        b = b.replace(k.encode(), b"")
    return b


def _get(ing, make_url):
    """make_url(키) → 주소. 저장본이 있으면 그것을, 없으면 쓸 수 있는 키로 부른다.
    키가 한도 초과를 받거나 이 달 KEY_SOFT 건을 넘으면 다음 키로. 모든 키를 다 쓰면 OutOfCalls."""
    url0 = make_url("")
    if CACHE and CACHE_READ and os.path.exists(_ckey(url0)):
        try:
            root = ET.fromstring(open(_ckey(url0), "rb").read())
            CACHED["n"] += 1
            return root, ""
        except Exception:  # noqa: BLE001
            pass
    if TOTAL["n"] >= MAX_CALLS:
        raise OutOfCalls()
    while True:
        ki, key = _pick()
        if ki is None:
            raise OutOfCalls()
        url = make_url(key)
        TOTAL["n"] += 1
        CALLS[ing] += 1
        KEYCALLS[ki] += 1
        last, spent = None, False
        for i in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
                    body = r.read()
                try:
                    root = ET.fromstring(body)
                except ET.ParseError:
                    if QUOTA.search(body[:2000].decode("utf-8", "replace")):
                        spent = True
                        break
                    raise
                code = (root.findtext(".//resultCode") or "").strip()
                msg = (root.findtext(".//resultMsg") or "").strip()
                if code and code != "00":
                    if QUOTA.search(msg):
                        spent = True
                        break
                    return None, f"결과코드 {code} {msg}"
                if CACHE:
                    try:
                        os.makedirs(CACHE, exist_ok=True)
                        open(_ckey(url0), "wb").write(_strip_keys(body))
                    except Exception:  # noqa: BLE001
                        pass
                return root, ""
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    spent = True
                    break
                last = e
                time.sleep(3 * (i + 1))
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(3 * (i + 1))
        if spent:
            SPENT.add(ki)
            print(f"   KIPRIS 키 {ki}번 이 달 한도" + (" — 다음 키로" if _pick()[0] is not None else " — 남은 키 없음"))
            continue
        return None, f"{type(last).__name__} {str(last)[:100]}"


def key_report():
    """이번 실행 키별 사용(번호 → 건수)과 키 수."""
    return {str(k): v for k, v in KEYCALLS.items() if v}, len(KEYS)


def call(ing, op, params):
    q = dict(params)
    root, err = _get(ing, lambda k: f"{B_KIPO}/{op}?" + urllib.parse.urlencode({**q, "ServiceKey": k}))
    if err:
        print(f"   [{op}] {err}")
    return root


def call_open(ing, op, params):
    q = dict(params)
    root, err = _get(ing, lambda k: f"{B_OPEN}/{op}?" + urllib.parse.urlencode({**q, "accessKey": k}))
    if err:
        print(f"   [{op}] {err}")
    return root


def items(root):
    if root is None:
        return [], 0
    out = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
    tc = root.findtext(".//totalCount") or "0"
    return out, int(re.sub(r"\D", "", tc) or 0)


def norm(x):
    return re.sub(r"[\s\-·,.()\[\]{}']", "", str(x)).lower()


def owner_base(name):
    toks = [t for t in re.split(r"\s+", re.sub(r"\(주\)|㈜|\(유\)", " ", str(name)).strip()) if t]
    toks = [t for t in toks if not LEGAL.match(t)]
    if not toks:
        return ""
    if toks[0] == "한국" and len(toks) > 1:
        toks = toks[1:]
    if toks[0].startswith("한국") and len(toks[0]) >= 4:
        toks[0] = toks[0][2:]
    toks[0] = re.sub(r"코리아$", "", toks[0]) or toks[0]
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
    if re.search(r"(치료|예방|개선)용|치료 방법|치료하는 방법|용도|사용하기 위한|에 사용", s) and re.search(r"조성물|제제|방법|용도", end):
        return "용도"
    if re.search(r"조성물|제제|정제|캡슐|제형|키트|과립|필름", end):
        combo = bool(re.search(r"병용|복합|조합|및.{0,40}(포함|함유)", s[:400] + str(title)))
        return "복합제·병용" if combo else "조성·제형"
    return "기타"


CHEM_STOP = re.compile(r"화합물|약학적|약제학적|허용되는|허용가능한|이성질체|포함하는|으로|에서|하기|화학식|치환|비치환|"
                       r"독립적|선택되는|이루어진|군으로|알킬|할로겐|수소|에스테르|용매화물|수화물")


def chem_fragment(c1):
    """물질특허 청구항 1항의 한글 화학명에서 특징적인 화학 낱말(예: '옥소모르폴린', '티오펜카르복스아미드')을 고른다.
    전체 이름은 괄호·하이픈 때문에 검색이 잘 안 걸려서, 하이픈 사이의 긴 한글 조각을 쓴다."""
    chem = [t for t in re.findall(r"[0-9가-힣A-Za-z\-\(\)\[\]\{\},']{15,}", c1 or "") if "-" in t and re.search(r"\d", t)]
    pieces = []
    for t in chem:
        for w in re.findall(r"[가-힣]{5,}", t):
            if not CHEM_STOP.search(w) and w not in pieces:
                pieces.append(w)
    pieces.sort(key=len, reverse=True)
    return pieces[0] if pieces else ""


def biblio_links(root):
    """서지상세에서 원출원번호(분할출원의 원래 출원)와 패밀리 출원번호들."""
    if root is None:
        return "", set()
    orig = (root.findtext(".//originalApplicationNumber") or "").strip()
    fams = {re.sub(r"\D", "", x.text or "") for x in root.iter("familyApplicationNumber") if (x.text or "").strip()}
    return re.sub(r"\D", "", orig), fams


def family_list(root):
    """openapi 패밀리 응답 → [(나라, 문헌번호)]"""
    out = []
    if root is None:
        return out
    for el in root.iter():
        kids = {x.tag: (x.text or "").strip() for x in el}
        if "countryCode" in kids:
            out.append((kids.get("countryCode", "").upper(), kids.get("literatureNumber", "") or kids.get("applicationNumber", "")))
    return out


def us_match(fams, ob_nums):
    hit = []
    for cc, num in fams:
        if cc != "US":
            continue
        d = re.sub(r"\D", "", num)
        for k2, orig in ob_nums.items():
            if k2 and d and k2 in d and orig not in hit:
                hit.append(orig)
    return hit


GP_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}


def google_patent(no):
    """구글 특허에서 미국 특허 1건: 제목·권리자·우선일·청구항 1항·한국 패밀리(출원번호·등록번호). KIPRIS 한도와 무관."""
    from html import unescape
    out = {"제목": "", "권리자": "", "우선일": "", "청구항1": "", "kr_app": [], "kr_reg": []}
    html = ""
    no = re.sub(r"[^0-9A-Za-z]", "", str(no)).upper()
    sufs = ("E", "E1", "") if no.startswith("RE") else ("B2", "B1", "")
    for suf in sufs:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://patents.google.com/patent/US{no}{suf}/en", headers=GP_UA), timeout=60) as r:
                html = r.read().decode("utf-8", "replace")
            break
        except Exception:  # noqa: BLE001
            continue
    if not html:
        return out
    m = re.search(r'<meta name="DC.title" content="([^"]+)"', html)
    out["제목"] = unescape(m.group(1)).strip() if m else ""
    out["권리자"] = ", ".join(unescape(x) for x in re.findall(r'<meta name="DC.contributor" content="([^"]+)" scheme="assignee"', html))
    m = re.search(r'<time itemprop="priorityDate"[^>]*>([^<]+)</time>', html)
    out["우선일"] = m.group(1) if m else ""
    m = re.search(r'<div[^>]*class="claim"[^>]*num="0*1"[^>]*>(.*?)</div>\s*</div>', html, re.S)
    out["청구항1"] = " ".join(unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split())[:300] if m else ""
    out["kr_app"] = sorted(set(re.findall(r"KR(10\d{11})A", html)))
    out["kr_reg"] = sorted({x[:9] for x in re.findall(r"KR(10\d{7})B1", html)})
    return out


def reg9(x):
    d = re.sub(r"\D", "", str(x))
    return d[:9] if len(d) >= 9 else ""


def reg13(x):
    d = re.sub(r"\D", "", str(x))
    return d[:9] + "0000" if len(d) >= 9 else ""


def main():
    if not KEY:
        print("KIPRIS_API_KEY 없음")
        return 1
    os.makedirs(OUT, exist_ok=True)
    rd = lambda f: pd.read_csv(os.path.join(PREP, f), dtype=str).fillna("")
    terms, green, ob, owners, rel = rd("terms.csv"), rd("greenlist.csv"), rd("orangebook.csv"), rd("owners.csv"), rd("relevance.csv")
    ings = list(dict.fromkeys(terms["성분"]))
    today = pd.Timestamp(date.today())
    S1, S2, SCHK, SREF, S3, SUMM = [], [], [], [], [], []

    for ing in ings:
        k = KOR.get(ing, ing)
        print(f"\n######## {k} ({ing})")
        t = terms[terms["성분"] == ing]
        names = [ing, k] + [v for v in t.loc[t["종류"].str.contains("염|한글명"), "값"] if 3 <= len(v) <= 60]
        devs = []
        for v in t.loc[t["종류"] == "개발코드", "값"]:
            nv = re.sub(r"[\s\-]", "", v)
            if (re.fullmatch(r"[A-Z]{2,5}\d{3,7}[A-Z]?", nv) and not DEV_NOISE.match(v)
                    and nv not in [re.sub(r"[\s\-]", "", d) for d in devs]):
                devs.append(v)
        devs = devs[:2]
        cas = list(t.loc[t["종류"] == "CAS", "값"])[:1]
        iupac = list(t.loc[t["종류"] == "화학명(IUPAC)", "값"])[:1]
        names += devs + cas
        r = rel[rel["성분"] == ing]
        cls = list(r.loc[r["종류"] == "계열·기전", "단어"])
        ind = list(r.loc[r["종류"] == "적응증", "단어"])
        cls_ko = [w for w in cls if re.search(r"[가-힣]", w)] or cls
        ind_ko = [w for w in ind if re.search(r"[가-힣]", w)] or ind
        g = green[green["성분"] == ing]
        gl = g[g["구분"] == "제품특허"]
        cand = {}
        anchors = []          # 기준특허: (출원번호, 출원인, IPC 첫째, 청구항1)
        chem_ko = ""
        obase = []
        anchor_links = set()  # 기준특허 출원번호·원출원·패밀리 출원번호
        ob_i = ob[ob["성분"] == ing].copy()
        ob_nums = {re.sub(r"\D", "", x): x for x in ob_i["미국 특허"]}
        us_hit = defaultdict(list)       # 미국 특허 → 한국 출원(들)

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
            # ── B 기준특허: 그린리스트(물질 먼저) 3건까지 등록번호로
            gsort = gl.assign(_s=gl["유형코드"].str.contains("물질").map({True: 0, False: 1}),
                              _a=(gl["상태"] != "등록").astype(int)).sort_values(["_s", "_a"])
            for _, x in gsort.head(3).iterrows():
                rn = reg13(x["특허번호"])
                if not rn:
                    continue
                rows, _ = items(call(ing, "getAdvancedSearch", {"registerNumber": rn, "numOfRows": 5}))
                if not rows:
                    continue
                a = rows[0]
                ipc = (a.get("ipcNumber", "").split("|") or [""])[0].strip()
                c1 = ""
                root = call(ing, "getBibliographyDetailInfoSearch", {"applicationNumber": a["applicationNumber"]})
                if root is not None:
                    cl_ = [y.text or "" for y in root.iter("claim")]
                    c1 = cl_[0] if cl_ else ""
                    if "물질" in x["유형코드"] and not chem_ko:
                        chem_ko = chem_fragment(c1)
                    o_, f_ = biblio_links(root)
                    anchor_links |= {re.sub(r"\D", "", a["applicationNumber"]), o_} | f_
                if ob_nums:
                    for us in us_match(family_list(call_open(ing, "patentFamilyInfo", {"applicationNumber": a["applicationNumber"]})), ob_nums):
                        us_hit[us].append(f"{a['applicationNumber']}(그린리스트 {x['특허번호']})")
                anchors.append((a["applicationNumber"], a.get("applicantName", ""), ipc, c1))
            print("   기준특허:", [(an, ap[:20], ipc) for an, ap, ipc, _ in anchors], "· 한글 화학명 조각:", chem_ko)

            # 실제 출원인 (기준특허 출원인 → 없으면 식약처 특허권자)
            for _, ap, _, _ in anchors:
                for part in ap.split("|"):
                    b = owner_base(part)
                    if b and b not in obase:
                        obase.append(b)
            for n in list(owners.loc[(owners["성분"] == ing) & owners["출처"].str.contains("그린리스트|국내 신약"), "이름"]):
                for part in str(n).split("|"):
                    b = owner_base(part.split(",")[0])
                    if b and b not in obase and "*" not in b:
                        obase.append(b)
            obase = obase[:2]

            # ── A 이름 검색
            for w in [ing, k] + devs + cas:      # 영문 화학명(IUPAC)은 한국 특허에 거의 안 걸려 뺌
                for page in (1, 2):
                    rows, tc = items(call(ing, "getAdvancedSearch", {"word": w, "numOfRows": 500, "pageNo": page}))
                    if page == 1:
                        print(f"   검색 '{w[:40]}': {tc}건")
                    add(rows, f"이름:{w[:20]}")
                    if tc <= 500 * page:
                        break
            # 이름 검색에서 출원인 상위(오리지널 추정) — 기준특허가 없을 때만 보충
            if not anchors:
                cnt = Counter()
                for c in cand.values():
                    if any(norm(n) in norm(c.get("inventionTitle", "")) for n in [ing, k]):
                        for part in c.get("applicantName", "").split("|"):
                            cnt[owner_base(part)] += 1
                for b, _ in cnt.most_common(3):
                    if b and b not in obase and len(obase) < 2:
                        obase.append(b)
            print("   특허권자:", obase)

            # ── C 특허권자 축
            for an, ap, ipc, _ in anchors[:2]:
                if ipc:
                    ob_ = owner_base(ap.split("|")[0])
                    rows, tc = items(call(ing, "getAdvancedSearch", {"applicant": ob_, "ipcNumber": ipc, "numOfRows": 500}))
                    print(f"   검색 출원인='{ob_}' + IPC {ipc}: {tc}건")
                    add(rows, f"출원인+IPC:{ob_}/{ipc}", ob_)
            for ob_ in obase:
                for w in (cls_ko[:1] + ind_ko[:1]):
                    rows, tc = items(call(ing, "getAdvancedSearch", {"applicant": ob_, "word": w, "numOfRows": 500}))
                    print(f"   검색 출원인='{ob_}' + '{w}': {tc}건")
                    add(rows, f"출원인+단어:{ob_}/{w}", ob_)
            if chem_ko:
                q = {"claimScope": chem_ko, "numOfRows": 500}
                if obase:
                    q["applicant"] = obase[0]
                rows, tc = items(call(ing, "getAdvancedSearch", q))
                print(f"   검색 청구범위='{chem_ko}'" + (f" + 출원인='{obase[0]}'" if obase else "") + f": {tc}건")
                add(rows, "한글 화학명", obase[0] if obase else "")
        except OutOfCalls:
            print("   호출 상한 도달 — 검색 중단")

        # ── 1차 거르기 (검색 결과의 제목·초록·IPC·출원인)
        keep = []
        for an, c in cand.items():
            title = norm(c.get("inventionTitle", ""))
            txt = norm(c.get("inventionTitle", "") + " " + c.get("astrtCont", ""))
            nm = any(norm(n) and norm(n) in txt for n in names) or (chem_ko and norm(chem_ko) in txt)
            nm_title = any(norm(n) and norm(n) in title for n in names)
            cl = any(norm(w) in txt for w in cls)
            idn = any(norm(w) in txt for w in ind)
            ipc = bool(PHARMA_IPC.search(c.get("ipcNumber", "")))
            own = bool(c["특허권자검색"]) or any(norm(b) in norm(c.get("applicantName", "")) for b in obase if b)
            if not (nm or (cl and (idn or ipc)) or (own and ipc and (cl or idn or any(h.startswith("출원인+IPC") for h in c["찾은방법"])))):
                continue
            c["_nm_title"], c["_own"], c["_cl"], c["_idn"] = nm_title, own, cl, idn
            keep.append(c)
        alive = [c for c in keep if c.get("registerStatus", "") in ALIVE]
        print(f"   후보 {len(cand)}건 → 1차 {len(keep)}건 → 살아 있음(공개·등록) {len(alive)}건")

        # ── 상세: 청구항 1항으로 최종 판정 (특허권자 → 심사 중 → 제목에 이름 순)
        alive.sort(key=lambda c: (0 if c["_own"] else 1, 0 if c.get("registerStatus") == "공개" else 1,
                                  0 if c["_nm_title"] else 1, c.get("applicationDate", "")))
        anchor_links.discard("")
        fam_done = 0
        gl_reg = {reg9(x) for x in gl["특허번호"] if reg9(x)}
        for c in alive[:DETAIL_MAX]:
            if reg9(c.get("registerNumber", "")) in gl_reg:
                c["판정"] = "그린리스트"
                continue
            try:
                root = call(ing, "getBibliographyDetailInfoSearch", {"applicationNumber": c["applicationNumber"]})
            except OutOfCalls:
                print("   호출 상한 도달 — 상세 중단")
                break
            cl_ = [y.text or "" for y in root.iter("claim")] if root is not None else []
            c1 = re.sub(r"\s+", " ", cl_[0]) if cl_ else ""
            c["청구항1"] = c1[:300]
            c["유형(청구항1)"] = claim_type(c1, c.get("inventionTitle", ""))
            n1 = norm(c1)
            in_claim = any(norm(n) and norm(n) in n1 for n in names) or (chem_ko and norm(chem_ko) in n1)
            o_, f_ = biblio_links(root)
            ev = []
            if c["_nm_title"] or in_claim:
                ev.append("성분명·화학명이 명칭/청구항 1항에")
            if (o_ and o_ in anchor_links) or (f_ & anchor_links) or (re.sub(r"\D", "", c["applicationNumber"]) in anchor_links):
                ev.append("그린리스트 특허와 분할·패밀리 관계")
            # 패밀리: 출원인 축·이름 증거가 있는 후보 먼저 (미국 Orange Book 특허와 같은 계열인지)
            if ob_nums and fam_done < FAMILY_MAX and (c["_own"] or ev):
                try:
                    fams = family_list(call_open(ing, "patentFamilyInfo", {"applicationNumber": c["applicationNumber"]}))
                except OutOfCalls:
                    fams = []
                fam_done += 1
                c["패밀리(일부)"] = "; ".join(f"{a} {b}" for a, b in fams[:10])
                hits = us_match(fams, ob_nums)
                for us in hits:
                    us_hit[us].append(c["applicationNumber"])
                if hits:
                    ev.append("미국 Orange Book 특허와 같은 패밀리(" + ", ".join(hits) + ")")
            c["증거"] = " / ".join(ev)
            if ev:
                c["판정"] = "핵심"
            elif c["_own"] and (c["_cl"] or c["_idn"]):
                c["판정"] = "확인 필요"
                c["증거"] = "같은 회사 + " + ("계열" if c["_cl"] else "적응증") + " 단어만 (성분명·패밀리 연결 없음)"
            else:
                c["판정"] = "참고"
                c["증거"] = "초록 등에만 언급"
            time.sleep(0.2)
        for c in alive[DETAIL_MAX:]:
            if c["_nm_title"]:
                c["판정"], c["증거"] = "핵심", "성분명이 명칭에 (청구항 안 봄)"
            elif c["_own"] and (c["_cl"] or c["_idn"]):
                c["판정"], c["증거"] = "확인 필요", "같은 회사 + 계열·적응증 (상세 안 봄)"
            else:
                c["판정"], c["증거"] = "참고", "상세 안 봄"
            c["유형(청구항1)"] = "상세 안 봄"

        # ── 미국 Orange Book 특허 → 구글 특허(제목·청구항 1항·한국 패밀리) → 한국 출원 상태(KIPRIS)
        ob_i["_e"] = pd.to_datetime(ob_i["만료"], errors="coerce", format="%b %d, %Y")
        gp = {}
        bykey = {re.sub(r"\D", "", a): c for a, c in cand.items()}
        for _, x in ob_i[ob_i["_e"].fillna(pd.Timestamp(0)) >= today].iterrows():
            info = google_patent(x["미국 특허"])
            gp[x["미국 특허"]] = info
            time.sleep(1.0)
            for app in info["kr_app"]:
                c = bykey.get(app)
                if c is None:
                    try:
                        rows, _ = items(call(ing, "getAdvancedSearch", {"applicationNumber": app, "numOfRows": 5}))
                    except OutOfCalls:
                        rows = []
                    if not rows:
                        continue
                    c = dict(rows[0], 찾은방법={"미국 등재 특허의 한국 패밀리(구글 특허)"}, 특허권자검색="",
                             _nm_title=False, _own=True, _cl=False, _idn=False)
                    cand[rows[0].get("applicationNumber", app)] = c
                    bykey[app] = c
                    keep.append(c)
                    if c.get("registerStatus") in ALIVE and reg9(c.get("registerNumber", "")) not in gl_reg:
                        try:
                            root = call(ing, "getBibliographyDetailInfoSearch", {"applicationNumber": c["applicationNumber"]})
                        except OutOfCalls:
                            root = None
                        cl_ = [y.text or "" for y in root.iter("claim")] if root is not None else []
                        c["청구항1"] = re.sub(r"\s+", " ", cl_[0])[:300] if cl_ else ""
                        c["유형(청구항1)"] = claim_type(cl_[0] if cl_ else "", c.get("inventionTitle", ""))
                        alive.append(c)
                else:
                    c["찾은방법"].add("미국 등재 특허의 한국 패밀리(구글 특허)")
                ev = "미국 Orange Book 특허 " + x["미국 특허"] + "와 같은 패밀리(구글 특허)"
                if c.get("판정") != "그린리스트":
                    old = c.get("증거", "") if c.get("판정") == "핵심" else ""
                    c["판정"] = "핵심"
                    c["증거"] = (old + " / " + ev) if old else ev
                lab = {"공개": "심사 중", "등록": "등록"}.get(c.get("registerStatus", ""), c.get("registerStatus", "") or "?")
                gl_mark = " · 그린리스트" if reg9(c.get("registerNumber", "")) in gl_reg else ""
                us_hit[x["미국 특허"]].append(f"{c.get('applicationNumber', app)}({lab}{gl_mark})")
            for rg in info["kr_reg"]:
                if rg in gl_reg and not any("그린리스트" in h for h in us_hit[x["미국 특허"]]):
                    us_hit[x["미국 특허"]].append(f"등록 {rg[:2]}-{rg[2:]}(그린리스트)")
        print(f"   구글 특허: 미국 특허 {len(gp)}건 · 한국 패밀리 있음 {sum(1 for v in gp.values() if v['kr_app'] or v['kr_reg'])}건")

        # ── ①②③
        et_reg = {reg9(x) for x in g.loc[g["구분"] == "기타특허", "특허번호"] if reg9(x)}
        found_reg = {reg9(c.get("registerNumber", "")): c for c in keep if reg9(c.get("registerNumber", ""))}
        for _, x in gl[gl["상태"] == "등록"].iterrows():
            hit = found_reg.get(reg9(x["특허번호"]))
            S1.append({"성분": k, "특허번호": x["특허번호"], "특허권자": x["특허권자"], "만료일": x["만료일"],
                       "발명의 명칭": x["발명의 명칭"], "KIPRIS 검색으로 다시 찾음": "예" if hit else "아니오",
                       "찾은 방법": ", ".join(sorted(hit["찾은방법"]))[:100] if hit else ""})
        n_new = 0
        for c in alive:
            if c.get("판정") == "그린리스트" or reg9(c.get("registerNumber", "")) in gl_reg:
                continue
            r9 = reg9(c.get("registerNumber", ""))
            src = "식약처 기타특허에도 있음" if r9 and r9 in et_reg else "KIPRIS에서 새로 찾음"
            ad = c.get("applicationDate", "")
            row = {"성분": k, "판정": c.get("판정", ""), "증거": c.get("증거", ""), "상태": "심사 중(공개)" if c.get("registerStatus") == "공개" else "등록(존속)",
                   "출원번호": c.get("applicationNumber", ""), "등록번호": c.get("registerNumber", ""),
                   "출원인": c.get("applicantName", ""), "출원일": ad,
                   "만료(추정)": f"{int(ad[:4]) + 20}-{ad[4:6]}-{ad[6:8]} (연장 미반영)" if c.get("registerStatus") == "등록" and len(ad) == 8 else "",
                   "유형(청구항1)": c.get("유형(청구항1)", ""), "발명의 명칭": c.get("inventionTitle", ""),
                   "출처": src, "찾은 방법": ", ".join(sorted(c["찾은방법"]))[:120],
                   "청구항1(앞부분)": c.get("청구항1", ""), "패밀리(일부)": c.get("패밀리(일부)", "")}
            if c.get("판정", "") == "핵심":
                S2.append(row)
                n_new += src.startswith("KIPRIS")
            elif c.get("판정", "") == "확인 필요":
                SCHK.append(row)
            else:
                SREF.append(row)
        n3 = 0
        for _, x in ob_i[ob_i["_e"].fillna(pd.Timestamp(0)) >= today].iterrows():
            kr = list(dict.fromkeys(us_hit.get(x["미국 특허"], [])))
            info = gp.get(x["미국 특허"], {})
            pr = pd.to_datetime(info.get("우선일", ""), errors="coerce")
            if kr:
                verdict = "한국에 있음"
            elif pd.notna(pr) and pr + pd.DateOffset(months=31) < today:
                verdict = f"국내 미등록 확정 (우선일 {pr:%Y-%m}, 한국 출원 기한 지남)"
                n3 += 1
            elif pd.notna(pr):
                verdict = f"국내 미등록 — 아직 한국 출원 가능 (~{(pr + pd.DateOffset(months=31)):%Y-%m})"
                n3 += 1
            else:
                verdict = "국내 미등록 후보 (우선일 확인 못 함)"
                n3 += 1
            S3.append({"성분": k, "미국 특허": x["미국 특허"], "미국 만료": x["_e"].strftime("%Y-%m-%d"),
                       "물질(DS)": x["물질(DS)"], "제품(DP)": x["제품(DP)"], "용도코드": x["용도코드"], "미국 제품": x["제품명"],
                       "제목": info.get("제목", ""), "권리자": info.get("권리자", ""), "우선일": info.get("우선일", ""),
                       "청구항1(영문)": info.get("청구항1", ""), "한국 대응": ", ".join(kr), "판단": verdict})
        s1k = [s for s in S1 if s["성분"] == k]
        s2k = [s for s in S2 if s["성분"] == k]
        line = {"성분": k, "① 그린리스트(존속)": len(s1k),
                "① KIPRIS 검색으로 다시 찾음": f"{sum(s['KIPRIS 검색으로 다시 찾음'] == '예' for s in s1k)}/{len(s1k)}",
                "② 미등재 핵심": len(s2k), "② 그중 심사 중": sum(s["상태"].startswith("심사") for s in s2k),
                "② 그중 KIPRIS에서 새로 찾음": n_new, "확인 필요(같은 회사·계열)": sum(1 for s in SCHK if s["성분"] == k),
                "참고(초록 등에만)": sum(1 for s in SREF if s["성분"] == k),
                "③ 미국 특허(안 끝난 것)": sum(1 for s in S3 if s["성분"] == k), "③ 국내 미등록": n3,
                "KIPRIS 호출 수": CALLS[ing]}
        SUMM.append(line)
        print("  ", line)

    with pd.ExcelWriter(os.path.join(OUT, "특허대조.xlsx"), engine="openpyxl") as w:
        for name, df in [("요약", pd.DataFrame(SUMM)), ("① 그린리스트 등재", pd.DataFrame(S1)),
                         ("② 그린리스트 미등재(핵심)", pd.DataFrame(S2)), ("③ 국내 미등록(미국)", pd.DataFrame(S3)),
                         ("확인 필요(같은 회사·계열)", pd.DataFrame(SCHK)),
                         ("참고(초록 등에만 언급)", pd.DataFrame(SREF))]:
            df.to_excel(w, sheet_name=name, index=False)
        for ws in w.book.worksheets:
            for col in ws.columns:
                L = max(len(str(c.value or "")) for c in list(col)[:300])
                ws.column_dimensions[col[0].column_letter].width = min(55, max(8, L * 1.15))
            ws.freeze_panes = "B2"
    print("\n총 호출:", TOTAL["n"], "· 성분별:", dict(CALLS))
    s2 = pd.DataFrame(S2)
    if len(s2):
        print("\n② 핵심 (성분별 앞 8건):")
        for kk, gg in s2.groupby("성분", sort=False):
            print(gg[["상태", "출원인", "유형(청구항1)", "발명의 명칭", "증거"]].to_string(index=False, max_colwidth=40))
    sc = pd.DataFrame(SCHK)
    if len(sc):
        print("\n확인 필요:")
        print(sc[["성분", "상태", "출원인", "유형(청구항1)", "발명의 명칭"]].to_string(index=False, max_colwidth=40))
    s3 = pd.DataFrame(S3)
    if len(s3):
        print("\n③:")
        print(s3[["성분", "미국 특허", "미국 만료", "제목", "한국 대응", "판단"]].to_string(index=False, max_colwidth=45))
    return 0


if __name__ == "__main__":
    sys.exit(main())
