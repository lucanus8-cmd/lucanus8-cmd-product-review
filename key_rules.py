"""성분 연결 키 규칙 (2판) — 영문 성분명 → 성분키.

1판(지금): 영문 이름의 '첫 단어'(3자 이상, 대문자). 단순하지만
  · 첫 단어가 흔한 말이면 다른 약이 한 키로 합쳐진다  (Sodium hyaluronate · Sodium alendronate → SODIUM)
  · 같은 약을 나라마다 다르게 쓰면 갈라진다          (PARACETAMOL ↔ ACETAMINOPHEN)
2판: 1판과 같게 첫 단어를 잡되
  ① 앞에 붙은 염·수식어(Sodium·Calcium·Human·Recombinant·Dilute …)는 건너뛰고 다음 단어를 쓴다.
     단, 다음 단어가 단순 음이온(chloride·carbonate·oxide …)이면 둘을 붙인다 (SODIUM_CHLORIDE ≠ POTASSIUM_CHLORIDE).
  ② 첫 단어만으로는 다른 약이 섞이는 계열(Insulin·Tenofovir·Isosorbide·Interferon)은 둘째 단어까지 쓴다.
  ③ 같은 약의 다른 표기는 하나로 맞춘다 (동의어표, -dronic acid ↔ -dronate 등).
모든 자료(허가·특허·약가·임상·매출)가 같은 함수를 지나므로, 어느 표기를 대표로 고르든 서로 맞는다.
"""
import re

import pandas as pd

KEY_VERSION = 2

# ① 앞에 붙으면 건너뛰는 말 (그 자체가 약 이름이 아닌 것)
SKIP = {
    "SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "ZINC", "FERRIC", "FERROUS", "ALUMINIUM", "ALUMINUM",
    "DISODIUM", "DIPOTASSIUM", "TRISODIUM", "MONOSODIUM", "ANHYDROUS", "DILUTE", "DILUTED", "PURIFIED",
    "RECOMBINANT", "HUMAN", "FRESH", "DRIED", "CONCENTRATED", "MICRONIZED", "MICRONISED", "ETHYL", "CHOLINE",
}
# ①-단서: 건너뛴 말 다음이 이런 단순 음이온이면 둘을 붙여 키로 쓴다
ANION = {
    "CHLORIDE", "BICARBONATE", "CARBONATE", "CITRATE", "PHOSPHATE", "SULFATE", "SULPHATE", "OXIDE",
    "HYDROXIDE", "ACETATE", "BROMIDE", "IODIDE", "GLUCONATE", "LACTATE", "SILICATE", "TRISILICATE",
    "ASPARTATE", "OROTATE", "NITRATE", "FLUORIDE", "TARTRATE", "MALATE", "GLYCEROPHOSPHATE", "PHOSPHATES",
}
# ② 둘째 단어까지 봐야 하는 계열
TWO = {"INSULIN", "TENOFOVIR", "ISOSORBIDE", "INTERFERON", "PEGINTERFERON", "RED", "TRASTUZUMAB"}
# 둘째 단어로 쓰지 않는 말 (염·수화물·형태)
SALTWORD = {
    "HYDROCHLORIDE", "HCL", "SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "SULFATE", "SULPHATE", "BESYLATE",
    "BESILATE", "MESYLATE", "MESILATE", "MALEATE", "FUMARATE", "HEMIFUMARATE", "SUCCINATE", "TARTRATE", "CITRATE",
    "ACETATE", "PHOSPHATE", "BROMIDE", "HYDROBROMIDE", "CHLORIDE", "HYDRATE", "MONOHYDRATE", "DIHYDRATE",
    "TRIHYDRATE", "HEMIHYDRATE", "SESQUIHYDRATE", "ANHYDROUS", "TOSYLATE", "TOSILATE", "NITRATE", "LACTATE",
    "GLUCONATE", "MALATE", "HEMIMALATE", "OXALATE", "INJECTION", "HUMAN", "RDNA", "ORIGIN", "SOLUTION",
    "RECOMBINANT", "AND", "WITH", "FREE", "BASE", "SALT",
}
# ③ 같은 약의 다른 표기 → 하나로 (왼쪽 → 오른쪽)
SYN = {
    "PARACETAMOL": "ACETAMINOPHEN", "ACETYLSALICYLIC": "ASPIRIN",
    "ACICLOVIR": "ACYCLOVIR", "VALACICLOVIR": "VALACYCLOVIR",
    "COLECALCIFEROL": "CHOLECALCIFEROL", "CICLOSPORIN": "CYCLOSPORINE", "CICLOSPORINE": "CYCLOSPORINE",
    "CYCLOSPORIN": "CYCLOSPORINE", "LEVOCARNITINE": "CARNITINE", "CARMELLOSE": "CARBOXYMETHYLCELLULOSE",
    "BROMELAINS": "BROMELAIN", "VALPROIC": "VALPROATE", "HYALURONIC": "HYALURONATE",
    "MYCOPHENOLIC": "MYCOPHENOLATE", "FUSIDIC": "FUSIDATE", "CLAVULANIC": "CLAVULANATE",
    "FOLINIC": "LEUCOVORIN", "FOLINATE": "LEUCOVORIN", "LEVOFOLINIC": "LEVOLEUCOVORIN",
    "LEVOFOLINATE": "LEVOLEUCOVORIN", "ICOSAPENTATE": "ICOSAPENT",
    "RIFAMPIN": "RIFAMPICIN", "FRUSEMIDE": "FUROSEMIDE", "LIGNOCAINE": "LIDOCAINE",
    "ADRENALINE": "EPINEPHRINE", "NORADRENALINE": "NOREPINEPHRINE", "GLYBURIDE": "GLIBENCLAMIDE",
    "ALBUTEROL": "SALBUTAMOL", "PETHIDINE": "MEPERIDINE", "DIPYRONE": "METAMIZOLE",
    "CHLORPHENIRAMINE": "CHLORPHENAMINE", "DOXAZOCIN": "DOXAZOSIN", "TORSEMIDE": "TORASEMIDE",
    "DIACERHEIN": "DIACEREIN", "DESOXYMETHASONE": "DESOXIMETASONE", "BECLOMETHASONE": "BECLOMETASONE",
    "URSODIOL": "URSODEOXYCHOLIC", "SULPHASALAZINE": "SULFASALAZINE", "AMOXYCILLIN": "AMOXICILLIN",
    "CEPHALEXIN": "CEFALEXIN", "CEPHRADINE": "CEFRADINE", "CEPHAZOLIN": "CEFAZOLIN", "OESTRADIOL": "ESTRADIOL",
    "CARBOCYSTEINE": "CARBOCISTEINE", "PHYTONADIONE": "PHYTOMENADIONE", "CROMOGLICIC": "CROMOGLICATE",
    "CROMOLYN": "CROMOGLICATE", "LEVAMLODIPINE": "LEVAMLODIPINE",
}
_DRONIC = re.compile(r"DRONIC$")          # ALENDRONIC → ALENDRONATE (비스포스포네이트)
_PRE = [
    (re.compile(r"hydrogen\s*carbonate", re.I), "bicarbonate"),
    (re.compile(r"glyceryl\s*trinitrate", re.I), "nitroglycerin"),
    (re.compile(r"^\W*\(?\s*s\s*\)?\s*-\s*amlodipine", re.I), "levamlodipine"),   # S-암로디핀 = 레보암로디핀
]
_TOK = re.compile(r"[A-Za-z]{3,}")
_COMBO = re.compile(r"[+/,;·]|\band\b", re.I)       # 복합제: 첫 성분만 본다 (1판과 같게)
_FACTOR = re.compile(r"factor\s*(xiii|viii|vii|ix|x|ⅷ|ⅸ|ⅶ)a?(?![a-z])", re.I)   # 혈액응고인자는 번호로 가른다
_ROMAN = {"Ⅷ": "VIII", "Ⅸ": "IX", "Ⅶ": "VII"}


def _canon(t):
    t = SYN.get(t, t)
    if _DRONIC.search(t):
        t = _DRONIC.sub("DRONATE", t)
    return t


def ing_key(s):
    """영문 성분명 → 성분키 (2판). 영문 단어가 없으면 ''."""
    s = str(s or "")
    if not s or s in ("nan", "None"):
        return ""
    for rx, rep in _PRE:
        s = rx.sub(rep, s)
    first_ing = _COMBO.split(s, maxsplit=1)[0]
    if _TOK.search(first_ing):
        s = first_ing
    fm = _FACTOR.search(s)
    if fm:
        r = fm.group(1).upper()
        return "FACTOR_" + _ROMAN.get(r, r)
    toks = [t.upper() for t in _TOK.findall(s)]
    if not toks:
        return ""
    i = 0
    while i < len(toks) - 1 and toks[i] in SKIP:          # 앞에 붙은 염·수식어 건너뛰기
        nxt = toks[i + 1]
        if nxt in ANION:                                    # 'Sodium chloride' 처럼 그 자체가 약
            return f"{toks[i]}_{nxt}"
        i += 1
    first = _canon(toks[i])
    if first in TWO:
        # 둘째 단어는 괄호 밖에서만 찾는다 ('Trastuzumab (genetical recombination)' → TRASTUZUMAB)
        nop = [t.upper() for t in _TOK.findall(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s))]
        at = nop.index(toks[i]) if toks[i] in nop else len(nop)
        rest = [t for t in nop[at + 1:] if t not in SALTWORD and t not in SKIP]
        if rest:
            return f"{first}_{_canon(rest[0])}"
    return first


def ing_key_series(sr):
    """ing_key() 의 시리즈 판 (서로 다른 값만 한 번씩 계산)."""
    sr = pd.Series(sr)
    s = sr.astype(str)
    u = pd.unique(s)
    m = {v: ing_key(v) for v in u}
    return s.map(m).fillna("")
