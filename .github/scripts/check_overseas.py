"""미국(FDA)·일본(후생노동성 약가 목록) 허가 의약품과 국내 허가를 '주성분(염 무시) + 제형'으로
맞출 수 있는지 재 본다. 사이트와 상관없다. 공개 자료만 읽고, 건수와 예시만 적는다(매출 없음).

순서: A 국내 허가 → B 미국 → C 일본 약가 목록 → D 일본 성분명 영문 대조 → E 세 나라 맞추기
"""
import csv
import hashlib
import io
import os
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict

import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (product-review feasibility check)"}
OUT = {}


# FDA 서버(api.fda.gov·download.open.fda.gov)는 같은 파일을 짧은 사이에 여러 번 받으면 429(요청이 너무 많음)를 준다.
#  · 받은 FDA 압축 파일은 FDA_DL_CACHE 폴더에 두고, 같은 실행 안에서 다시 필요하면 그 파일을 쓴다(두 번 받지 않음).
#  · 429·일시 오류(5xx·연결 끊김)는 기다렸다가 다시 받는다. FDA가 기다릴 시간(Retry-After)을 주면 그대로 따른다.
# FDA 주소가 아닌 것은 예전과 똑같이 한 번만 받는다.
FDA_HOSTS = ("https://api.fda.gov/", "https://download.open.fda.gov/")
FDA_DL_CACHE = os.environ.get("FDA_DL_CACHE", "out/.fda_dl_cache")
FDA_WAITS = [60, 120, 180, 240]


def _fda_cache_path(url):
    if not url.startswith("https://download.open.fda.gov/"):
        return None
    return os.path.join(FDA_DL_CACHE, hashlib.sha1(url.encode("utf-8")).hexdigest() + ".bin")


def get(url, timeout=120, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    if data is not None or not url.startswith(FDA_HOSTS):
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    cp = _fda_cache_path(url)
    if cp and os.path.exists(cp) and os.path.getsize(cp) > 0:
        with open(cp, "rb") as f:
            return f.read()
    for i in range(len(FDA_WAITS) + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or i == len(FDA_WAITS):
                raise
            ra = (e.headers.get("Retry-After") or "").strip() if e.headers else ""
            wait = min(int(ra), 600) if ra.isdigit() else FDA_WAITS[i]
            print(f"   FDA 서버 {e.code} — {wait}초 기다렸다 다시 받기 ({i + 1}/{len(FDA_WAITS)})", flush=True)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i == len(FDA_WAITS):
                raise
            print(f"   FDA 연결 문제({type(e).__name__}) — {FDA_WAITS[i]}초 뒤 다시 받기 ({i + 1}/{len(FDA_WAITS)})", flush=True)
            time.sleep(FDA_WAITS[i])
    if cp:
        try:
            os.makedirs(FDA_DL_CACHE, exist_ok=True)
            tmp = cp + ".part"
            with open(tmp, "wb") as f:
                f.write(body)
            os.replace(tmp, cp)
        except OSError as e:
            print("   FDA 파일 임시 저장 못 함(다음엔 다시 받음):", e, flush=True)
    return body


def head(t):
    print(f"\n{'=' * 8} {t}")


# ── 염·수화물 떼기 (에스터는 남긴다) ─────────────────────────────────
EN_SALT = ["hydrochloride", "dihydrochloride", "trihydrochloride", "hydrobromide", "hydroiodide", "hcl",
           "mesylate", "mesilate", "dimesylate", "besylate", "besilate", "tosylate", "tosilate", "edisylate",
           "esylate", "napsylate", "maleate", "dimaleate", "fumarate", "hemifumarate", "succinate", "hemisuccinate",
           "tartrate", "bitartrate", "hemitartrate", "citrate", "dihydrogen citrate", "sulfate", "bisulfate",
           "hemisulfate", "sulphate", "phosphate", "diphosphate", "dihydrogen phosphate", "nitrate", "lactate",
           "gluconate", "lactobionate", "malate", "oxalate", "benzoate", "salicylate", "camsylate", "isethionate",
           "pamoate", "embonate", "xinafoate", "lauryl sulfate", "laurilsulfate", "laurylsulfate", "stearate", "orotate", "aspartate", "glutamate", "carbonate",
           "bicarbonate", "chloride", "bromide", "iodide", "sodium", "disodium", "trisodium", "monosodium",
           "potassium", "dipotassium", "calcium", "magnesium", "zinc", "aluminum", "lysine", "arginine",
           "meglumine", "tromethamine", "trometamol", "olamine", "diolamine", "erbumine", "choline",
           "benzathine", "procaine", "hydrate", "monohydrate", "dihydrate", "trihydrate", "tetrahydrate",
           "pentahydrate", "hemihydrate", "sesquihydrate", "anhydrous", "hemipentahydrate", "solvate",
           "ethanolate", "acid"]
EN_NOISE_RE = re.compile(r"\b(\w*hydrate|diluted?|recombinant|lipid a microspheres|microspheres|micronized|micronised|trimer|solution|concentrate|powder|granules?|sterile|"
                         r"crystalline|crystal|purified|dried|lyophilized|for injection|injection|mixture|amorphous|"
                         r"form [a-z]|type [a-z]|salt|base|free|equivalent|as|usp|ep|jp|kp)\b", re.I)
EN_SALT_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, EN_SALT), key=len, reverse=True)) + r")\b", re.I)
EN_SYN = {"acetaminophen": "paracetamol", "albuterol": "salbutamol", "epinephrine": "adrenaline",
          "norepinephrine": "noradrenaline", "glyburide": "glibenclamide", "meperidine": "pethidine",
          "cyclosporine": "ciclosporin", "furosemide": "furosemide", "levalbuterol": "levosalbutamol",
          "acyclovir": "aciclovir", "valacyclovir": "valaciclovir", "rifampin": "rifampicin",
          "cephalexin": "cefalexin", "isoproterenol": "isoprenaline", "lidocaine": "lidocaine",
          "dimenhydrinate": "dimenhydrinate", "estradiol": "estradiol", "phenobarbital": "phenobarbital",
          "sulfamethoxazole": "sulfamethoxazole", "amphetamine": "amfetamine", "dextroamphetamine": "dexamfetamine",
          "methamphetamine": "metamfetamine", "thiamine": "thiamine", "colestipol": "colestipol",
          "glycopyrrolate": "glycopyrronium", "ipratropium": "ipratropium", "tiotropium": "tiotropium",
          "mesalamine": "mesalazine", "ethacrynic": "etacrynic", "beclomethasone": "beclometasone",
          "salmeterol": "salmeterol", "nitroglycerin": "glyceryl trinitrate", "torsemide": "torasemide",
          "sumatriptan": "sumatriptan", "levothyroxine": "levothyroxine", "liothyronine": "liothyronine",
          "dicyclomine": "dicycloverine", "trimeprazine": "alimemazine", "chlorpheniramine": "chlorphenamine",
          "pheniramine": "pheniramine", "bupivacaine": "bupivacaine", "cromolyn": "cromoglicate",
          "niacin": "nicotinic", "vitamin": "vitamin", "penicillin g": "benzylpenicillin",
          "penicillin v": "phenoxymethylpenicillin", "oxymetazoline": "oxymetazoline"}


def en_moiety(name, syn=True):
    """영문 성분 하나 → 모체 이름 (소문자). 염·수화물 단어를 떼고, 다 떼어지면 원래 이름."""
    n = unicodedata.normalize("NFKC", name or "").lower()
    n = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", n)
    n = re.sub(r"[^a-z0-9 \-]", " ", n)
    n = re.sub(r"hydro\s*ch?l?\w{0,3}ride", "hydrochloride", n)   # 원자료 오타 (Hydrochrloride 등)
    n = re.sub(r"\balpha\b", "alfa", n)                     # 국내 표기 'Alpha' = 국제명 'alfa'
    n = re.sub(r"\bhydrogen\s+(sulfate|tartrate|fumarate|maleate|succinate|phosphate)\b", r"\1", n)
    n = re.sub(r"-[a-z]{4}\b(?=\s|$)", " ", n)           # 바이오 이름 꼬리 (erenumab-aooe)
    n = re.sub(r"\b\d+(\.\d+)?\b", " ", n).replace("-", " ")
    full = re.sub(r"\s+", " ", EN_NOISE_RE.sub(" ", n)).strip() or re.sub(r"\s+", " ", n).strip()
    m = re.sub(r"\s+", " ", EN_SALT_RE.sub(" ", full)).strip(" -")
    if not m or m in ("oxide", "hydroxide", "peroxide", "trisilicate", "subsalicylate"):
        m = full
    for a, b in (EN_SYN.items() if syn else ()):
        if m == a or m.startswith(a + " "):
            m = b + m[len(a):]
            break
    return m


def en_set(names):
    return tuple(sorted({en_moiety(x) for x in names if (x or "").strip()}))


# 제형 묶음 (공통 이름, 정규식) — 위에서부터 먼저 맞는 것
FORM_EN = [
    ("서방 주사", r"inject.*(extended|prolonged)|(extended|prolonged).*inject|depot|microsphere"),
    ("주사", r"inject|infusion|intravenous|subcutaneous|intramuscular|for solution;? ?(iv|im|sc)|powder.*inject"),
    ("구강붕해정", r"orally disintegrating|\bodt\b"),
    ("츄어블", r"chewable"),
    ("발포정", r"effervescent"),
    ("서방정", r"tablet.*(extended|controlled|sustained|prolonged|modified)|(extended|controlled|sustained).*tablet"),
    ("장용정", r"tablet.*delayed|delayed.*tablet|enteric.*tablet|tablet.*enteric"),
    ("서방캡슐", r"capsule.*(extended|sustained|controlled|delayed|prolonged)"),
    ("캡슐", r"capsule"),
    ("정제", r"tablet,? film coated|film coated tablet"),
    ("구강필름", r"\bfilm\b(?!,? coated).*(buccal|sublingual|oral)|(buccal|sublingual).*\bfilm\b|oral film"),
    ("설하정", r"sublingual|buccal"),
    ("정제", r"tablet"),
    ("흡입", r"inhal|aerosol.*metered|powder.*inhal|nebuli"),
    ("비강", r"nasal"),
    ("점안", r"ophthalmic"),
    ("점이", r"otic"),
    ("경피 패치", r"transdermal|patch"),
    ("좌제", r"suppositor|rectal"),
    ("질정", r"vaginal"),
    ("외용(크림·연고·겔 등)", r"cream|ointment|gel|lotion|topical|foam|shampoo|cutaneous"),
    ("경구 현탁·건조시럽", r"suspension|for suspension"),
    ("경구 액·시럽", r"solution|syrup|elixir|oral.*liquid|drops|concentrate"),
    ("산·과립", r"powder|granule|pellet|sachet"),
]
FORM_JA = [
    ("서방 주사", r"持続性.*注|注.*徐放|デポ"),
    ("주사", r"注|点滴|輸液"),
    ("구강붕해정", r"OD錠|口腔内崩壊|ＯＤ錠"),
    ("츄어블", r"チュアブル"),
    ("발포정", r"発泡"),
    ("서방정", r"徐放錠|ＬＡ錠|LA錠|ＣＲ錠|CR錠|SR錠|ＳＲ錠|XR錠|ＸＲ錠"),
    ("장용정", r"腸溶錠"),
    ("서방캡슐", r"徐放.*カプセル|腸溶.*カプセル|ＳＲカプセル|SRカプセル"),
    ("캡슐", r"カプセル|Ｃ\b"),
    ("구강필름", r"フィルム"),
    ("설하정", r"舌下|バッカル"),
    ("정제", r"錠"),
    ("흡입", r"吸入|エアゾール|ディスカス|タービュヘイラー|エリプタ|ブリーズヘラー|レスピマット"),
    ("비강", r"点鼻|鼻"),
    ("점안", r"点眼|眼"),
    ("점이", r"点耳|耳"),
    ("경피 패치", r"テープ|パップ|貼付|パッチ|プラスター"),
    ("좌제", r"坐剤|坐薬|直腸|注腸"),
    ("질정", r"腟"),
    ("외용(크림·연고·겔 등)", r"軟膏|クリーム|ゲル|ローション|外用|スプレー|液剤|フォーム|シャンプー"),
    ("경구 현탁·건조시럽", r"ドライシロップ|懸濁"),
    ("경구 액·시럽", r"シロップ|内用液|液|エリキシル"),
    ("산·과립", r"散|顆粒|細粒|末"),
]
FORM_KO = [
    ("서방 주사", r"서방.*주|지속.*주|데포"),
    ("주사", r"주사|주\d|주$|주\(|주사액|프리필드|펜주|키트주|바이알"),
    ("구강붕해정", r"구강붕해|오디정|ODT"),
    ("츄어블", r"츄어블|저작"),
    ("발포정", r"발포"),
    ("서방정", r"서방정|이알정|씨알정|엑스알정|XR정|SR정|CR정|ER정|서방성.*정|지속정"),
    ("장용정", r"장용정|장용코팅정"),
    ("서방캡슐", r"서방.*캡슐|장용.*캡슐|서방성.*캡슐"),
    ("캡슐", r"캡슐|캅셀"),
    ("구강필름", r"필름(?!코팅)|구강용해필름"),
    ("설하정", r"설하"),
    ("정제", r"정"),
    ("흡입", r"흡입|에어로솔|디스커스|엘립타|레스피맷|흡입기"),
    ("비강", r"비강|점비|나잘"),
    ("점안", r"점안|안약|안연고|아이드롭"),
    ("점이", r"점이"),
    ("경피 패치", r"패취|패치|첩부|플라스타|카타플라스마"),
    ("좌제", r"좌제|좌약|관장"),
    ("질정", r"질정|질좌|질용"),
    ("외용(크림·연고·겔 등)", r"크림|연고|겔|로션|외용|스프레이|폼|샴푸|액$"),
    ("경구 현탁·건조시럽", r"건조시럽|현탁"),
    ("경구 액·시럽", r"시럽|내용액|액|엘릭서|드롭"),
    ("산·과립", r"산|과립|세립"),
]


def form_of(text, table):
    t = text or ""
    for lab, rx in table:
        if re.search(rx, t, re.I):
            return lab
    return None


def same_form_group(f):
    return f


# ═══════════════ A. 국내 허가 ═══════════════
def korea():
    head("A. 국내 허가 자료 (식약처)")
    sid = "1x0lPMvsH0G-9cOdwi1kZy5yTAhAaz9N5BluK36iS8-Q"
    try:
        raw = get(f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv", timeout=300)
        if raw[:15].lstrip().lower().startswith(b"<!doctype") or raw[:6].lower() == b"<html":
            raise RuntimeError("시트가 공개 링크로 열리지 않음 (사이트는 서비스 계정으로 읽음)")
        df = pd.read_csv(io.BytesIO(raw), dtype=str, low_memory=False).fillna("")
        df.columns = [str(c).split("\n")[0].strip() for c in df.columns]
        print(f"허가 시트 공개 링크로 읽힘: {len(df):,}행 · 칸 {list(df.columns)[:40]}")
        return df
    except Exception as e:
        print("허가 시트 공개 링크:", str(e)[:200])
    # 공공 경로 탐색: 의약품안전나라 공공데이터 화면
    for url in ["https://nedrug.mfds.go.kr/pbp/CCBGA01/getItem?totalPages=1",
                "https://nedrug.mfds.go.kr/cntnts/20"]:
        try:
            t = get(url, timeout=60).decode("utf-8", "ignore")
            links = sorted(set(re.findall(r'href="([^"]*(?:down|excel|xls|csv|file)[^"]*)"', t, re.I)))[:15]
            print(f"{url} → {len(t):,}자, 내려받기 같은 링크: {links}")
        except Exception as e:
            print(url, "못 읽음", str(e)[:120])
    return None


# ═══════════════ B. 미국 ═══════════════
def usa():
    head("B. 미국 Drugs@FDA (openFDA 전체 파일)")
    idx = json.loads(get("https://api.fda.gov/download.json", timeout=60))
    parts = idx["results"]["drug"]["drugsfda"]["partitions"]
    print("파일:", [(p["file"].split("/")[-1], p.get("size_mb")) for p in parts], "기준일", idx["results"]["drug"]["drugsfda"].get("export_date"))
    apps = []
    for p in parts:
        z = zipfile.ZipFile(io.BytesIO(get(p["file"], timeout=300)))
        for n in z.namelist():
            apps += json.loads(z.read(n))["results"]
    rows = []
    for a in apps:
        no = a.get("application_number", "")
        kind = "BLA" if no.startswith("BLA") else ("ANDA" if no.startswith("ANDA") else "NDA")
        orig = [s.get("submission_status_date", "") for s in a.get("submissions") or []
                if s.get("submission_type") == "ORIG" and s.get("submission_status") == "AP"]
        for pr in a.get("products") or []:
            ings = [x.get("name", "") for x in pr.get("active_ingredients") or []]
            rows.append({"app": no, "kind": kind, "brand": pr.get("brand_name", ""),
                         "ings": ings, "form": pr.get("dosage_form", ""), "route": pr.get("route", ""),
                         "status": pr.get("marketing_status", ""), "date": min(orig) if orig else ""})
    us = pd.DataFrame(rows)
    print(f"신청 {len(apps):,}건 · 제품 {len(us):,}개 · 판매 상태 {Counter(us['status']).most_common(6)}")
    us = us[us["status"].isin(["Prescription", "Over-the-counter"])].copy()
    us["moi"] = us["ings"].map(en_set)
    us["fg"] = [form_of(f"{f} {r}", FORM_EN) for f, r in zip(us["form"], us["route"])]
    print(f"판매 중 제품 {len(us):,}개 · 주성분 묶음 {us['moi'].nunique():,}가지 (단일 {sum(len(m) == 1 for m in us['moi'].unique()):,})"
          f" · 제형 묶음 판독 {us['fg'].notna().mean() * 100:.1f}%")
    print("   못 읽은 제형 예:", Counter(f"{f} | {r}" for f, r, g in zip(us['form'], us['route'], us['fg']) if not g).most_common(12))
    print("   염 떼기 예:", [(i, en_moiety(i)) for i in ["AMLODIPINE BESYLATE", "METFORMIN HYDROCHLORIDE",
                                                     "ESOMEPRAZOLE MAGNESIUM", "POTASSIUM CHLORIDE",
                                                     "ESTRADIOL VALERATE", "DABIGATRAN ETEXILATE MESYLATE",
                                                     "TENOFOVIR DISOPROXIL FUMARATE", "OCTREOTIDE ACETATE",
                                                     "LEVOTHYROXINE SODIUM", "ALBUTEROL SULFATE"]])
    try:
        b = get("https://www.fda.gov/media/76860/download", timeout=120)
        print(f"Orange Book 압축 파일 받음 {len(b) / 1e6:.1f}MB · 안의 파일 {zipfile.ZipFile(io.BytesIO(b)).namelist()}")
    except Exception as e:
        print("Orange Book 못 받음:", str(e)[:150])
    return us


# ═══════════════ C. 일본 약가 목록 ═══════════════
JA_SALT = ["メタンスルホン酸塩", "ベンゼンスルホン酸塩", "パラトルエンスルホン酸塩", "エタンスルホン酸塩",
           "エタンジスルホン酸塩", "臭化物", "塩化物", "ヨウ化物", "ヘミペンタ水和物", "セスキ水和物",
           "ヘミ水和物", "七水和物", "五水和物", "四水和物", "塩酸塩", "臭化水素酸塩", "メシル酸塩", "ベシル酸塩", "トシル酸塩", "マレイン酸塩", "フマル酸塩",
           "コハク酸塩", "酒石酸塩", "クエン酸塩", "硫酸塩", "リン酸塩", "硝酸塩", "乳酸塩", "グルコン酸塩",
           "酢酸塩", "安息香酸塩", "シュウ酸塩", "リンゴ酸塩", "カンシル酸塩", "イセチオン酸塩", "パモ酸塩",
           "キシナホ酸塩", "ナトリウム", "カリウム", "カルシウム", "マグネシウム", "亜鉛", "メグルミン",
           "水和物", "一水和物", "二水和物", "三水和物", "半水和物", "無水物", "エタノール付加物", "水和物塩",
           "塩", "水和物"]
JA_SALT_RE = re.compile("(" + "|".join(sorted(map(re.escape, JA_SALT), key=len, reverse=True)) + r")+$")


def ja_moiety(n):
    n = unicodedata.normalize("NFKC", str(n or "")).strip()
    n = re.sub(r"[（(][^）)]*[）)]", "", n).replace(" ", "").replace("　", "")
    n = re.sub(r"^(塩酸|硫酸|酢酸|コハク酸|マレイン酸|フマル酸|酒石酸|クエン酸|リン酸|臭化水素酸|メシル酸|乳酸|硝酸)(?=[ァ-ヴ])", "", n)
    m = JA_SALT_RE.sub("", n)
    if len(m) < 2 or m.endswith("化") or (m.endswith("酸") and len(m) <= 3):   # 塩化カリウム·炭酸カルシウム 같은 무기물
        m = n
    # 앞에 붙는 염 (예: 'L-' 는 남긴다)
    return m


def japan():
    head("C. 일본 후생노동성 약가 등재 목록")
    page = "https://www.mhlw.go.jp/topics/2025/04/tp20250401-01.html"
    b = get(page, timeout=60)
    enc = "utf-8"
    mm = re.search(rb'charset=["\']?([A-Za-z0-9_\-]+)', b[:3000])
    if mm:
        enc = mm.group(1).decode()
    try:
        t = b.decode(enc, "ignore")
    except LookupError:
        t = b.decode("cp932", "ignore")
    if "薬価" not in t:
        t = b.decode("cp932", "ignore")
    title = re.search(r"<title>(.*?)</title>", t, re.S)
    print("화면:", (title.group(1).strip() if title else "")[:120])
    links = []
    for mo in re.finditer(r'href="([^"]+\.(?:xlsx|xls))"', t):
        ctx = re.sub(r"<[^>]+>|\s+", " ", t[max(0, mo.start() - 400):mo.start()])
        cat = None
        for kw in ("内用薬", "注射薬", "外用薬", "歯科用薬剤"):
            pos = ctx.rfind(kw)
            if pos >= 0 and (cat is None or pos > cat[1]):
                cat = (kw, pos)
        links.append((urllib.parse.urljoin(page, mo.group(1)), cat[0] if cat else "", ctx[-80:]))
    print(f"엑셀 링크 {len(links)}개 · 분류:", Counter(c for _, c, _ in links))
    for u, c, x in links[:8]:
        print("   ", c or "?", u.split("/")[-1], "|", x[-60:])
    frames, seen = [], set()
    for url, txt, _ in links:
        if not txt or txt in seen:
            continue
        seen.add(txt)
        try:
            b = get(url, timeout=180)
            x = pd.read_excel(io.BytesIO(b), dtype=str, header=None)
            # 머리줄 찾기
            hi = next(i for i in range(min(15, len(x))) if any("成分名" in str(v) for v in x.iloc[i]))
            x.columns = [str(c).strip() for c in x.iloc[hi]]
            x = x.iloc[hi + 1:].copy()
            x["_file"] = txt[:20]
            frames.append(x)
            print(f"   {txt[:30]}: {len(x):,}행 · 칸 {list(x.columns)[:12]}")
        except Exception as e:
            print(f"   {txt[:30]} 못 읽음: {str(e)[:120]}")
    if not frames:
        return None
    jp = pd.concat(frames, ignore_index=True)
    cols = {c: c for c in jp.columns}
    name_col = next(c for c in jp.columns if "成分名" in c)
    item_col = next((c for c in jp.columns if "品名" in c), None)
    spec_col = next((c for c in jp.columns if "規格" in c), None)
    print(f"합계 {len(jp):,}행 · 성분명 칸 '{name_col}' · 품명 칸 '{item_col}' · 규격 칸 '{spec_col}'")
    jp["moi_ja"] = jp[name_col].map(lambda s: tuple(sorted({ja_moiety(p) for p in re.split(r"[・／/、,]", str(s)) if p.strip()})))
    jp["fg"] = [form_of(f"{a} {b} {f}", FORM_JA) for a, b, f in zip(jp[item_col].astype(str) if item_col else "",
                                                                      jp[spec_col].astype(str) if spec_col else "",
                                                                      jp["_file"])]
    print(f"성분 묶음 {jp['moi_ja'].nunique():,}가지 · 제형 판독 {jp['fg'].notna().mean() * 100:.1f}%")
    print("   못 읽은 제형 예:", Counter(str(a)[:25] for a, g in zip(jp[item_col], jp["fg"]) if not g).most_common(10))
    print("   염 떼기 예:", [(s, ja_moiety(s)) for s in ["アムロジピンベシル酸塩", "メトホルミン塩酸塩", "エソメプラゾールマグネシウム水和物",
                                                   "塩化カリウム", "エストラジオール吉草酸エステル", "ダビガトランエテキシラートメタンスルホン酸塩"]])
    return jp


# ═══════════════ D. 일본 성분명 → 영문 ═══════════════
def ja_en_map():
    head("D. 일본 성분명 영문 대조")
    q = """SELECT ?item ?ja ?en WHERE {
      { ?item wdt:P267 ?atc } UNION { ?item wdt:P2275 ?inn } UNION { ?item wdt:P3345 ?rx }
      ?item rdfs:label ?en FILTER(lang(?en)="en")
      { ?item rdfs:label ?ja FILTER(lang(?ja)="ja") } UNION { ?item skos:altLabel ?ja FILTER(lang(?ja)="ja") }
    }"""
    q = """SELECT ?item ?l ?lab WHERE {
      { ?item wdt:P267 ?atc } UNION { ?item wdt:P2275 ?inn }
      { ?item rdfs:label ?l } UNION { ?item skos:altLabel ?l }
      FILTER(lang(?l) = "en" || lang(?l) = "ja")
      ?item rdfs:label ?lab FILTER(lang(?lab) = "en")
    }"""
    m = {}
    try:
        res = None
        for attempt in range(4):
            time.sleep(70)
            try:
                b = get("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(q), timeout=180,
                        headers={"Accept": "application/sparql-results+json",
                                 "User-Agent": "product-review-feasibility/1.0 (one-off check)"})
                res = json.loads(b)["results"]["bindings"]
                break
            except Exception as e:
                print(f"   위키데이터 {attempt + 1}번째 실패: {str(e)[:80]}")
        if res is None:
            raise RuntimeError("4번 모두 실패")
        for r in res:
            qid = r["item"]["value"].rsplit("/", 1)[-1]
            main = en_moiety(r["lab"]["value"], syn=False)
            lab = r["l"]["value"]
            if r["l"].get("xml:lang") == "ja":
                ja = ja_moiety(lab)
                if ja:
                    m.setdefault(ja, main)
            else:
                k = en_moiety(lab, syn=False)
                if k:
                    EN_Q.setdefault(k, set()).add(qid)
                    Q_EN.setdefault(qid, main)
        print(f"위키데이터: {len(res):,}줄 → 일본 모체 {len(m):,}개 · 영문 이름(별칭 포함) {len(EN_Q):,}개 · 약 {len(Q_EN):,}개")
    except Exception as e:
        print("위키데이터 못 읽음:", str(e)[:200])
    for url in ["https://jpdb.nihs.go.jp/jan/", "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html"]:
        try:
            t = get(url, timeout=60).decode("utf-8", "ignore")
            ls = sorted(set(re.findall(r'href="([^"]+\.(?:pdf|csv|xlsx|xls|zip))"', t, re.I)))
            print(f"{url} → {len(t):,}자 · 파일 링크 {len(ls)}개 예 {ls[:8]}")
            if "pmda" in url and ls:
                big = [urllib.parse.urljoin(url, x) for x in ls][:3]
                try:
                    from pypdf import PdfReader
                    pdf = PdfReader(io.BytesIO(get(big[0], timeout=180)))
                    txt = "\n".join((pdf.pages[i].extract_text() or "") for i in range(min(2, len(pdf.pages))))
                    print(f"   PMDA 첫 PDF {len(pdf.pages)}쪽 · 앞부분: {txt[:600]!r}")
                except Exception as e:
                    print("   PMDA PDF 못 읽음:", str(e)[:150])
        except Exception as e:
            print(url, "못 읽음:", str(e)[:150])
    return m


# 가타카나 → 로마자 → 자음 뼈대 (영문 성분명과 비교용)
_KANA = {}
for row in """ア a イ i ウ u エ e オ o カ ka キ ki ク ku ケ ke コ ko ガ ga ギ gi グ gu ゲ ge ゴ go
サ sa シ shi ス su セ se ソ so ザ za ジ ji ズ zu ゼ ze ゾ zo タ ta チ chi ツ tsu テ te ト to
ダ da ヂ ji ヅ zu デ de ド do ナ na ニ ni ヌ nu ネ ne ノ no ハ ha ヒ hi フ fu ヘ he ホ ho
バ ba ビ bi ブ bu ベ be ボ bo パ pa ピ pi プ pu ペ pe ポ po マ ma ミ mi ム mu メ me モ mo
ヤ ya ユ yu ヨ yo ラ ra リ ri ル ru レ re ロ ro ワ wa ヲ o ン n ヴ vu ァ a ィ i ゥ u ェ e ォ o
ャ ya ュ yu ョ yo ヮ wa""".split("\n"):
    p = row.split()
    for i in range(0, len(p), 2):
        _KANA[p[i]] = p[i + 1]


def kana_romaji(s):
    out = []
    for ch in s:
        if ch in "ャュョ" and out:
            prev = out[-1]
            v = _KANA[ch][1]
            out[-1] = (prev[:-1] + "y" + v) if not prev.endswith(("shi", "chi", "ji")) else prev[:-1] + v
        elif ch in "ァィゥェォ" and out:
            out[-1] = out[-1][:-1] + _KANA[ch]
        elif ch in "ッー":
            continue
        elif ch in _KANA:
            out.append(_KANA[ch])
        elif ch in "-・ ":
            out.append(" ")
        else:
            return None            # 한자 등이 섞이면 못 바꿈
    return "".join(out)


def skel(s, ja=False, z="d"):
    s = re.sub(r"[\s\-]", "", s.lower())
    if ja:
        s = s.replace("shi", "si").replace("chi", "ti").replace("tsu", "tu").replace("ji", "di").replace("fu", "f")
        s = s.replace("w", "").replace("z", z)
    else:
        s = (s.replace("ph", "f").replace("th", "t").replace("qu", "kw").replace("x", "ks").replace("ch", "k")
             .replace("y", "i").replace("w", ""))
        s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k").replace("j", "d").replace("z", "d")
    s = re.sub(r"n(?=[bpm])", "m", s).replace("_", "")
    s = s.replace("l", "r").replace("v", "b").replace("y", "").replace("h", "").replace("f", "")
    s = re.sub(r"[aeiou]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _ja_cands(by, r):
    """일본 쪽 ザ행은 영문 z 일 때도, s 일 때도 있다(フルチカゾン = fluticasone) → 두 가지로 찾아 본다."""
    c = set(by.get(skel(r, True, "d"), set()))
    if not c:
        c = set(by.get(skel(r, True, "s"), set()))
    return c


JA_ESTER = [("ジプロピオン酸エステル", "dipropionate"), ("酪酸プロピオン酸エステル", "butyrate propionate"),
            ("プロピオン酸エステル", "propionate"), ("吉草酸酢酸エステル", "valerate acetate"),
            ("吉草酸エステル", "valerate"), ("酢酸エステル", "acetate"), ("酪酸エステル", "butyrate"),
            ("リン酸エステル", "phosphate"), ("フランカルボン酸エステル", "furoate"), ("コハク酸エステル", "succinate"),
            ("パルミチン酸エステル", "palmitate"), ("エナント酸エステル", "enanthate"), ("ウンデシル酸エステル", "undecanoate"),
            ("デカン酸エステル", "decanoate"), ("安息香酸エステル", "benzoate"), ("シピオン酸エステル", "cypionate")]


def kana_map(ja_names, en_names):
    """일본 모체 이름(가타카나) → 영문 후보 중 자음 뼈대가 같은 것. 하나로 정해질 때만.
    에스터(○○プロピオン酸エステル)는 앞 가타카나 + 영문 에스터 이름으로 맞춘다."""
    by = defaultdict(set)
    for e in en_names:
        if e and re.fullmatch(r"[a-z0-9 \-]+", e):
            by[skel(e)].add(e)
    out, amb = {}, 0
    for j in ja_names:
        suf = next(((k, v) for k, v in JA_ESTER if j.endswith(k)), None)
        if suf:
            base = kana_romaji(j[: -len(suf[0])])
            c = _ja_cands(by, base + "_" + suf[1]) if base else None
            if c and len(c) == 1:
                out[j] = next(iter(c))
            continue
        r = kana_romaji(j)
        if not r or " " in r:
            continue
        c = _ja_cands(by, r)
        if c and len(c) == 1:
            out[j] = next(iter(c))
        elif c:
            amb += 1
    return out, amb


EN_Q, Q_EN = {}, {}


def canon(x):
    """영문 모체 이름 → 위키데이터 대표 영문 이름 (미국식·국제 이름 차이 흡수). 하나로 정해질 때만."""
    q = EN_Q.get(x) or EN_Q.get(en_moiety(x, syn=False))
    if q and len(q) == 1:
        return Q_EN[next(iter(q))]
    return x


def canon_set(t):
    return tuple(sorted({canon(x) for x in t})) if t else t


# ═══════════════ E. 맞추기 ═══════════════
def match(us, jp, m, kr):
    head("E. 맞추기")
    en_pool = set()
    if us is not None:
        en_pool |= {x for t in us["moi"] for x in t}
    kk = None
    if kr is not None and "주성분(영문)" in kr.columns:
        en_pool |= {en_moiety(p) for s in kr["주성분(영문)"] for p in re.split(r"/|;|\+", str(s)) if p.strip()}
    if jp is not None:
        jp_names = Counter(x for t in jp["moi_ja"] for x in t)
        wk = sum(1 for n in jp_names if n in m)
        raw = set()
        if us is not None:
            raw |= {en_moiety(x, syn=False) for t in us["ings"] for x in t}
        km, amb = kana_map(list(jp_names), en_pool | raw)
        km = {j: en_moiety(e) for j, e in km.items()}           # acetaminophen → paracetamol 같은 동의어 정리
        dis = [(j, m[j], km[j]) for j in km if j in m and m[j] != km[j]]
        print("   위키데이터와 가타카나가 다르게 본 예:", dis[:15])
        kanji_only = [n for n in jp_names if not re.search(r"[ァ-ヴ]", n)]
        print(f"   가타카나가 없는 이름(수액·전해질·생약 등) {len(kanji_only):,}개 · 행 {sum(jp_names[n] for n in kanji_only):,} 예 {kanji_only[:12]}")
        print(f"위키데이터로 바뀐 일본 이름 {wk:,} · 가타카나 뼈대로 바뀐 것 {len(km):,} (후보 여럿이라 못 정한 것 {amb})"
              f" · 둘이 같이 바꾼 {sum(1 for n in km if n in m):,}개 중 결과 일치 {sum(1 for n in km if n in m and m[n] == km[n]):,}")
        print("   가타카나 뼈대 예:", [(j, kana_romaji(j), e) for j, e in list(km.items())[:25]])
        for j, e in km.items():
            m.setdefault(j, e)
        hit = {n: m[n] for n in jp_names if n in m}
        print(f"일본 모체 이름 {len(jp_names):,}개 중 영문으로 바뀐 것 {len(hit):,}개 ({100 * len(hit) / max(1, len(jp_names)):.1f}%)"
              f" · 행 기준 {100 * sum(c for n, c in jp_names.items() if n in m) / max(1, sum(jp_names.values())):.1f}%")
        miss = [n for n, _ in jp_names.most_common() if n not in m]
        print("   못 바꾼 이름 (행 많은 순):", miss[:40])
        jp["moi_en"] = jp["moi_ja"].map(lambda t: tuple(sorted(m[x] for x in t)) if all(x in m for x in t) else None)
    if us is None or jp is None:
        return
    us["moi"] = [canon_set(tuple(en_moiety(x, syn=False) for x in t)) for t in us["ings"]]
    jp["moi_en"] = jp["moi_en"].map(lambda t: canon_set(t) if t else t)
    print(f"   위키데이터 대표 이름으로 바뀐 미국 성분: {sum(1 for t in us['ings'] for x in t if canon(en_moiety(x, syn=False)) != en_moiety(x, syn=False)):,}개 표기"
          f" · 예 {[(en_moiety(x, syn=False), canon(en_moiety(x, syn=False))) for x in ['INDOMETHACIN', 'LEUPROLIDE ACETATE', 'SUCCINYLCHOLINE CHLORIDE', 'URSODIOL', 'ACETAMINOPHEN', 'POVIDONE-IODINE', 'METHYLERGONOVINE MALEATE']]}")
    us_set = {(mo, f) for mo, f in zip(us["moi"], us["fg"]) if isinstance(f, str)}
    jp_set = {(mo, f) for mo, f in zip(jp["moi_en"], jp["fg"]) if mo and isinstance(f, str)}
    us_moi = {mo for mo, _ in us_set}
    jp_moi = {mo for mo, _ in jp_set}
    both = us_set & jp_set
    print(f"미국 (주성분+제형) {len(us_set):,} · 일본 {len(jp_set):,} · 둘 다 {len(both):,}"
          f" · 주성분만 보면 미국 {len(us_moi):,} · 일본 {len(jp_moi):,} · 둘 다 {len(us_moi & jp_moi):,}")
    if kr is None:
        print("국내 자료가 없어 국내 비교는 못 함")
        return
    kcols = list(kr.columns)
    name_c = next((c for c in kcols if c == "품목명"), None)
    eng_c = next((c for c in kcols if c == "주성분(영문)"), None)
    gb_c = next((c for c in kcols if "전문" in c), None)
    st_c = next((c for c in kcols if c == "상태"), None)
    print("국내 전문/일반:", Counter(kr[gb_c]).most_common(5) if gb_c else "-", "· 상태:", Counter(kr[st_c]).most_common(5) if st_c else "-")
    k = kr[kr[st_c].eq("정상")] if st_c else kr
    k = k[k[gb_c].astype(str).str.contains("전문|일반")] if gb_c else k
    k = k.copy()
    k["moi"] = k[eng_c].map(lambda s: canon_set(tuple(sorted({en_moiety(x, syn=False) for x in re.split(r"/|;|\+|,(?=\s*[A-Za-z\[])", str(s)) if x.strip()})))
                            if str(s).strip() else None)
    k["fg"] = k[name_c].map(lambda s: form_of(re.sub(
        r"\(.*?\)|\[.*?\]|\d+(\.\d+)?\s*(밀리그램|마이크로그램|그램|밀리리터|리터|mg|μg|㎍|㎎|g|mL|㎖|%|퍼센트|단위|IU|국제단위).*$",
        "", str(s)), FORM_KO))
    print("   국내 영문 성분명 예:", list(k[eng_c].astype(str).sample(12, random_state=1)))
    for probe in ("alectinib", "bortezomib", "chlorhexidine", "aztreonam", "canagliflozin", "aliskiren"):
        hit = k[k[eng_c].astype(str).str.lower().str.contains(probe)]
        print(f"   국내 '{probe}': {len(hit)}품목 · 영문 표기 {list(hit[eng_c].astype(str).unique()[:3])} → 모체 {list(hit['moi'].astype(str).unique()[:3])}")
    print(f"국내 정상 전문+일반 {len(k):,}품목 · 영문 성분명 있음 {k['moi'].notna().mean() * 100:.1f}% · 제형 판독 {k['fg'].notna().mean() * 100:.1f}%")
    print("   못 읽은 제형 예:", Counter(str(n)[-12:] for n, g in zip(k[name_c], k["fg"]) if not g).most_common(12))
    kr_set = {(mo, f) for mo, f in zip(k["moi"], k["fg"]) if mo and isinstance(f, str)}
    kr_moi = {mo for mo in k["moi"] if mo}
    first_words = {x.split()[0] for mo in kr_moi for x in mo if x}           # 느슨한 확인용 (첫 낱말)
    gap_moi = sorted({mo for mo, f in both if mo not in kr_moi})
    loose = [mo for mo in gap_moi if all(x.split()[0] in first_words for x in mo)]
    print(f"   '국내 없음' {len(gap_moi)}가지 중 첫 낱말이 국내에 있는 것(표기 차이 의심) {len(loose)}가지: {[' + '.join(x) for x in loose][:40]}")
    gap_moi = [mo for mo in gap_moi if mo not in loose]
    allk = kr.copy()
    for probe in ("sorafenib", "ibrutinib", "pemetrexed", "lactulose", "dolutegravir", "desloratadine", "macitentan",
                  "fluvoxamine", "posaconazole", "miconazole", "canagliflozin", "aliskiren"):
        hit = allk[allk[eng_c].astype(str).str.lower().str.contains(probe)]
        print(f"   [{probe}] 국내 전체 {len(hit)}품목 · 상태 {dict(Counter(hit[st_c]))} · 표기 {list(hit[eng_c].astype(str).unique()[:2])}"
              f" → {[en_set(re.split(r'/', x)) for x in hit[eng_c].astype(str).unique()[:2]]}")
    gone = {}
    for mo in gap_moi:
        if len(mo) == 1:
            h = allk[allk[eng_c].astype(str).str.lower().str.contains(re.escape(mo[0].split()[0]))]
            if len(h):
                gone[mo] = dict(Counter(h[st_c]))
    for mo, g in gone.items():
        if g.get("정상"):
            h = allk[allk[eng_c].astype(str).str.lower().str.contains(re.escape(mo[0].split()[0]))]
            print(f"   [정상인데 못 맞춤] {mo[0]}: " + " | ".join(
                f"{r[eng_c]!r} {r[st_c]} {r[gb_c]} → {en_set(re.split(r'/|;|[+]', str(r[eng_c])))}" for _, r in h.head(3).iterrows()))
    print(f"   '국내 없음' 중 국내에 정상 아닌 품목(취하·만료 등)만 있는 것 {len(gone)}가지: {[(m[0], g) for m, g in list(gone.items())[:30]]}")
    gap_form = sorted({(mo, f) for mo, f in both if mo in kr_moi and (mo, f) not in kr_set})
    print(f"\n▶ 미국·일본 둘 다 있고 국내에 성분이 없음: {len(gap_moi):,}가지 (단일제 {sum(len(x) == 1 for x in gap_moi)})")
    print("   전부:", [" + ".join(x) for x in gap_moi])
    print(f"▶ 국내에 성분은 있고 그 제형이 없음: {len(gap_form):,}가지 (단일제 {sum(len(x[0]) == 1 for x in gap_form)})")
    print("   전부:", [f"{' + '.join(mo)} [{f}]" for mo, f in gap_form])


def main():
    kr = us = jp = None
    m = {}
    for name, fn in (("국내", korea), ("미국", usa), ("일본", japan)):
        try:
            v = fn()
            if name == "국내":
                kr = v
            elif name == "미국":
                us = v
            else:
                jp = v
        except Exception as e:
            print(f"[{name}] 실패: {type(e).__name__} {str(e)[:200]}")
    try:
        m = ja_en_map()
    except Exception as e:
        print("[대조] 실패:", str(e)[:200])
    try:
        match(us, jp, m, kr)
    except Exception as e:
        import traceback
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main())
