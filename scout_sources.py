"""규제 데이터 소스 로더 (허가·특허·임상) + 성분 조인 키.
구글시트 → scout_data/*.parquet 캐시를 읽는다. (build_scout_cache.py 로 갱신)
성분 조인은 영문 성분명의 '첫 단어'(예: Atorvastatin Calcium → ATORVASTATIN)를 키로 사용해
염·수화물 표기 차이를 흡수한다. 조합제는 첫 성분 기준(근사)."""
import ctypes
import gc
import io
import re
import time
from pathlib import Path
import pandas as pd
import streamlit as st

SD = Path(__file__).parent / "scout_data"

# ── 쓰고 버린 메모리 돌려주기 ──────────────────────────────────────────
# 표를 읽고 검색하면 중간 결과가 잔뜩 생겼다 버려지는데, Arrow 가 그 자리를
# 계속 쥐고 있어 탭을 몇 개 돌면 한도에 닿는다. 아래는 '이미 버려진' 자리만
# OS 에 돌려준다. 캐시에 올려둔 자료(허가·특허·약가 표)는 그대로 살아 있으므로
# 다시 읽지 않는다.
_LAST = {"rss": 0.0, "at": 0.0}

def _rss_mb():
    """지금 이 프로세스가 쓰는 메모리(MB). 못 재면 0."""
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * 4096 / 1e6
    except Exception:
        return 0.0

def release_memory(min_growth_mb=50, min_interval_s=10):
    """무거운 작업 뒤에 부른다. 점유가 눈에 띄게 늘었을 때만 실제로 실행한다
    (화면을 조금 만질 때마다 돌면 그 자체가 비용이므로).
    실제로 돌려줬으면 True."""
    now = time.time()
    cur = _rss_mb()
    if now - _LAST["at"] < min_interval_s:
        return False
    if cur and cur - _LAST["rss"] < min_growth_mb:
        return False
    gc.collect()
    try:
        import pyarrow as pa
        pa.default_memory_pool().release_unused()
    except Exception:
        pass
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass
    _LAST["rss"], _LAST["at"] = _rss_mb(), now
    return True

import key_rules as _KR      # 성분키 규칙(2판) — 모든 자료가 같은 함수를 지난다
KEY_VERSION = _KR.KEY_VERSION


def ing_key(s):
    """영문 성분명 → 조인 키 (key_rules.py: 첫 단어 + 염·수식어 건너뛰기·계열 둘째 단어·동의어)."""
    return _KR.ing_key(s)

_SALT_SUFFIX = sorted([
    "브롬화수소산염", "메탄술폰산염", "타르타르산염", "말레산염", "푸마르산염", "숙신산염",
    "베실산염", "메실산염", "토실산염", "글루콘산염", "구연산염", "시트르산염", "주석산염",
    "아세트산염", "초산염", "젖산염", "염산염", "황산염", "인산염", "질산염", "탄산염", "중탄산염",
    "이나트륨", "일나트륨", "칼슘", "칼륨", "나트륨", "마그네슘", "아연",
    "삼수화물", "이수화물", "일수화물", "반수화물", "사수화물", "수화물", "무수물", "무수", "염",
], key=len, reverse=True)

def ing_core(s):
    """한글 성분명 정규화 → 코어 토큰. '[코드]'·괄호·공백·염/수화물 접미어 제거, 조합제는 첫 성분."""
    s = re.sub(r"\[[^\]]*\]", "", str(s or ""))   # [M270797] 등 코드 제거
    s = re.sub(r"\([^)]*\)", "", s)                # (…) 제거
    s = re.sub(r"\s+", "", s)
    s = re.split(r"[/,]|및|\+", s)[0]              # 조합제 → 첫 성분
    changed = True
    while changed:                                 # 염+수화물 중첩 표기 반복 제거
        changed = False
        for suf in _SALT_SUFFIX:
            if s.endswith(suf) and len(s) > len(suf) + 1:
                s = s[: -len(suf)]; changed = True
                break
    return s.strip()

_COMBO_RE = re.compile(r"[/,]|및|\+")

def is_single_ing(*vals):
    """조합제(두 성분 이상) 표기인지 판별. 한글/영문 표기 순서가 서로 달라
    '암로디핀…/발사르탄' ↔ 'Valsartan/Amlodipine…' 처럼 엇갈리는 자료가 있어,
    한글↔영문 성분명을 짝지을 때는 단일 성분 행만 쓴다."""
    for v in vals:
        t = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", str(v or ""))
        if _COMBO_RE.search(t):
            return False
    return True

# ── 벡터화 버전 (행 단위 파이썬 루프는 10만 건대 자료에서 수 초씩 걸린다) ──────
_BRACKET_RE = r"\[[^\]]*\]|\([^)]*\)"
_SUFFIX_RE = "(?:" + "|".join(re.escape(x) for x in _SALT_SUFFIX) + ")$"

def ing_key_series(sr):
    """ing_key()의 시리즈 버전."""
    return _KR.ing_key_series(sr)

def ing_core_series(sr):
    """ing_core()의 시리즈 버전."""
    s = (sr.astype(str)
           .str.replace(r"\[[^\]]*\]", "", regex=True)
           .str.replace(r"\([^)]*\)", "", regex=True)
           .str.replace(r"\s+", "", regex=True)
           .str.split(r"[/,]|및|\+", regex=True).str[0].fillna(""))
    for _ in range(8):                       # 염+수화물 중첩 표기 반복 제거
        cut = s.str.replace(_SUFFIX_RE, "", regex=True)
        nxt = cut.where(cut.str.len() >= 2, s)
        if nxt.equals(s):
            break
        s = nxt
    return s.str.strip()

def is_single_series(*srs):
    """is_single_ing()의 시리즈 버전. 모든 열이 단일 성분 표기일 때만 True."""
    m = None
    for sr in srs:
        t = sr.astype(str).str.replace(_BRACKET_RE, "", regex=True)
        one = ~t.str.contains(r"[/,]|및|\+", regex=True, na=False)
        m = one if m is None else (m & one)
    return m

def _ensure(name):
    """그 자료를 쓰기 직전에 확보한다(앱 시작 때 전부 받지 않기 위함)."""
    try:
        import bootstrap
        bootstrap.ensure_one(name)
    except Exception:
        pass

# pandas 3 은 copy-on-write 가 기본이라 얕은 복사본을 고쳐도 공유 원본은 그대로다.
# 그보다 옛 pandas 면 안전하게 깊은 복사본을 준다(메모리 절약은 줄지만 결과는 같다).
try:
    _COW = int(pd.__version__.split(".")[0]) >= 3 or pd.get_option("mode.copy_on_write") is True
except Exception:
    _COW = False

def _share(df):
    """공유해 둔 표를 받은 쪽이 마음대로 고쳐도 원본이 안 바뀌게 넘긴다."""
    if df is None:
        return df
    return df.copy(deep=not _COW)

def _mtime(path):
    """파일 수정시각(없으면 0). 캐시 키로 써서 파일이 바뀌면 자동으로 다시 읽는다."""
    try:
        return path.stat().st_mtime
    except Exception:
        return 0.0

def available():
    return (SD / "approval.parquet").exists()

def clinical_available():
    return (SD / "clinical.parquet").exists()

def patent_available():
    return (SD / "patent.parquet").exists()

_PATENT_COLS = ["품목기준코드", "품목명", "업체명", "INGR_ENG_NAME", "INGR_NAME",
                "DOMESTIC_PATENT_STATUS", "PATENT_GB_CODE", "PATENTEE",
                "DOMESTIC_PATENT_NO", "DOMESTIC_END_DATE", "PAGE_GB_NM", "DOMESTIC_INVN_NM"]
# DOMESTIC_INVN_NM = 발명의 명칭 (예: '신규한 트리사이클릭 화합물', '…결정형 I의 제조방법') — 특허가 무슨 내용인지
# 화면에서 알 수 있게 보여 준다. 같은 이름이 품목마다 반복되므로 메모리를 아끼려고 범주형으로 읽는다.

# 특허 자료의 PAGE_GB_NM: '제품특허' = 원개발사가 식약처 의약품 특허목록에 등재한
# 특허, '기타특허' = 같은 성분에 관한 다른 특허(다른 회사의 염·수화물·조성 특허 등).
# 제네릭 출시를 막는 것은 등재 특허라, 만료일은 제품특허로만 계산한다.
# (예: 미라베그론 — 식약처 목록에는 아스텔라스 특허만 있는데, 기타특허에 있던
#  국내 회사 수화물 특허 때문에 '물질특허 2038년'으로 잘못 보였다)
PATENT_PAGE_COL = "PAGE_GB_NM"


def has_listed_flag(pt):
    """제품특허/기타특허 구분이 쓸 수 있게 들어 있나. 없으면 예전처럼 전부 본다."""
    if pt is None or PATENT_PAGE_COL not in getattr(pt, "columns", []):
        return False
    return bool(pt[PATENT_PAGE_COL].astype(str).str.contains("제품", na=False).any())


# 특허 유형 칸에는 여러 유형이 한 칸에 붙어 있다(예: '물질물질(염)용도').
# 물질 특허를 셋으로 나눈다.
#   물질     : 성분 자체 ('물질' 뒤에 괄호가 없는 조각)
#   물질형태 : 물질(염)·물질(수화물)·물질(이성체) 등 — 다른 염·형태로 피할 수 있다
#   물질기타 : 물질(기타) — 항체 의약품 등에서는 실제 성분 특허일 수 있어 따로 둔다
_GB_PURE = r"물질(?!\()"
_GB_FORM = r"물질\((?!기타\))[^)]*\)"
_GB_OTHER = r"물질\(기타\)"
GB_KINDS = {"물질": _GB_PURE, "물질형태": _GB_FORM, "물질기타": _GB_OTHER, "용도": r"용도"}


def gb_mask(sr, kind):
    """유형 칸이 그 종류의 조각을 가졌나. kind: 물질 / 물질형태 / 물질기타 / 용도."""
    return sr.astype(str).str.contains(GB_KINDS[kind], na=False, regex=True)


def substance_mask(sr):
    """'성분을 막는 물질특허'로 볼 것 — 물질 + 물질(기타). 염·수화물 등 형태 특허는 뺀다."""
    return gb_mask(sr, "물질") | gb_mask(sr, "물질기타")


# 회사 이름에서 떼고 비교할 말 (법인 형태·나라 이름) — '한국애브비(주)' ↔ '애브비 인코포레이티드'
_CO_NOISE = re.compile(r"\(주\)|\(유\)|주식회사|유한책임회사|유한회사|㈜|한국|코리아|제약|약품|인코포레이티드|인코퍼레이티드|"
                       r"코포레이션|컴퍼니|리미티드|엘티디|엘엘씨|게엠베하|게엠베하|아게|에스\.?에이\.?(유\.?)?|비\.?브이\.?|"
                       r"에이비|인크|씨오\.?|홀딩스|그룹|[\s.,·()\-]")


_CO_ALIAS = [("노파르티스", "노바티스"), ("잉겔하임", "인겔하임"), ("아벤티스", ""), ("파마슈티카", ""), ("파마수티컬스", "")]


def company_core(name):
    s = _CO_NOISE.sub("", str(name or ""))
    for a, b in _CO_ALIAS:
        s = s.replace(a, b)
    return s


def same_company(patentee, holder):
    """특허권자가 허가권자(업체명)와 같은 회사로 보이나. 가려진 이름(**)은 판단하지 않는다."""
    a, b = company_core(patentee), company_core(holder)
    if "*" in str(patentee) or len(a) < 2 or len(b) < 2:
        return False
    return a in b or b in a


def patent_order(m):
    """특허 표 보여 줄 순서: ① 제품특허(식약처 특허목록 등재 — 등재자는 품목허가권자)
    ② 기타특허 중 특허권자가 허가권자와 같은 회사 ③ 나머지. 묶음 안에서는 존속 중 → 만료일 늦은 순."""
    lst = listed_patent_mask(m)
    own = pd.Series([same_company(p, h) for p, h in zip(m.get("PATENTEE", ""), m.get("업체명", ""))], index=m.index) \
        if len(m) else pd.Series(dtype=bool)
    tier = pd.Series(2, index=m.index)
    tier[own] = 1
    tier[lst] = 0
    live = active_patent_mask(m["DOMESTIC_PATENT_STATUS"]) if "DOMESTIC_PATENT_STATUS" in m.columns else True
    o = pd.DataFrame({"t": tier, "l": ~live, "e": pd.to_datetime(m.get("DOMESTIC_END_DATE"), errors="coerce")},
                     index=m.index)
    return o.sort_values(["t", "l", "e"], ascending=[True, True, False]).index, tier


def listed_patent_mask(pt):
    """식약처 등재 특허(제품특허)만 True.
    구분 칸이 없는 예전 자료면 전부 True — 화면이 예전과 똑같이 돈다."""
    if not has_listed_flag(pt):
        return pd.Series(True, index=pt.index)
    return pt[PATENT_PAGE_COL].astype(str).str.contains("제품", na=False)

@st.cache_resource(show_spinner="허가 로딩 중…", max_entries=1)
def _load_approval(_mt):
    return enrich_approval(pd.read_parquet(SD / "approval.parquet"))

def load_approval():
    _ensure("approval")
    return _share(_load_approval(_mtime(SD / "approval.parquet")))

def build_kor_core_key_map(pairs):
    """[(한글성분 시리즈, 영문성분 시리즈), …] → {한글코어: 영문키}.
    조합제는 한글/영문 성분 표기 순서가 엇갈리는 자료가 있어 단일 성분 행만 쓴다."""
    k2 = {}
    for kor_sr, eng_sr in pairs:
        if kor_sr is None or eng_sr is None:
            continue
        k = ing_key_series(eng_sr)
        c = ing_core_series(kor_sr)
        ok = (k.str.len() > 0) & (c.str.len() >= 2) & is_single_series(kor_sr, eng_sr)
        pair = pd.DataFrame({"c": c[ok], "k": k[ok]}).drop_duplicates("c")
        for cc, kk in zip(pair["c"], pair["k"]):
            k2.setdefault(cc, kk)
    return k2

KEYMAP_PATH = SD / "keymap.parquet"

def save_kor_core_key_map(m):
    """만들어 둔 한글→영문 성분키 맵을 저장(앱 시작마다 다시 만들지 않도록). 키 규칙 판(v)도 함께 적는다."""
    try:
        pd.DataFrame({"core": list(m.keys()), "key": list(m.values()), "v": KEY_VERSION}).to_parquet(
            KEYMAP_PATH, index=False)
    except Exception:
        pass

@st.cache_data(max_entries=1)
def _kor_core_key_map_cached(_mt):
    """한글 성분코어 → 영문 조인키. 저장된 맵이 있으면 그대로 쓴다."""
    try:
        if KEYMAP_PATH.exists():
            km = pd.read_parquet(KEYMAP_PATH)
            if "v" in km.columns and (km["v"] == KEY_VERSION).all():    # 예전 규칙으로 만든 맵은 쓰지 않는다
                return dict(zip(km["core"].astype(str), km["key"].astype(str)))
    except Exception:
        pass
    pairs = []
    try:
        pt = pd.read_parquet(SD / "patent.parquet")
        if {"INGR_NAME", "INGR_ENG_NAME"}.issubset(pt.columns):
            pairs.append((pt["INGR_NAME"], pt["INGR_ENG_NAME"]))
    except Exception:
        pass
    try:
        ap = pd.read_parquet(SD / "approval.parquet")
        if {"주성분", "주성분(영문)"}.issubset(ap.columns):
            pairs.append((ap["주성분"], ap["주성분(영문)"]))
    except Exception:
        pass
    return build_kor_core_key_map(pairs)

def _kor_core_key_map():
    return _kor_core_key_map_cached(_mtime(KEYMAP_PATH) + _mtime(SD / "patent.parquet"))

# ── 파생열 계산 ────────────────────────────────────────────────────────────
# 성분 조인키·코어 같은 파생열은 자료가 바뀔 때 한 번만 만들면 된다.
# 저장 파일(parquet)에 함께 넣어 두면 앱이 뜰 때마다 10만 행을 다시 계산하지 않는다.
# 이미 열이 있으면 그대로 두므로, 예전 형식의 저장 파일도 그대로 동작한다.
def _key_stale(df):
    """저장된 _key 가 지금 규칙(KEY_VERSION)으로 만든 것이 아니면 True."""
    return "_key" not in df.columns or "_keyv" not in df.columns or not (df["_keyv"] == KEY_VERSION).all()


def enrich_approval(df):
    if _key_stale(df):
        df["_key"] = (ing_key_series(df["주성분(영문)"])
                      if "주성분(영문)" in df.columns else "")
        df["_keyv"] = KEY_VERSION
    if "_core" not in df.columns:
        df["_core"] = ing_core_series(df["주성분"]) if "주성분" in df.columns else ""
    return df

def enrich_patent(df, kor_map=None):
    if _key_stale(df):
        df["_key"] = ing_key_series(df["INGR_ENG_NAME"])
        df["_keyv"] = KEY_VERSION
        # 영문 성분명이 빈 행은 키가 없어 한 덩어리로 뭉친다. 같은 한글 성분명을
        # 쓰는 다른 행 / 허가자료로 키를 채운다. 조합제는 섞일 수 있어 제외.
        if "INGR_NAME" in df.columns:
            k2 = _kor_core_key_map() if kor_map is None else kor_map
            blank = ((df["_key"].astype(str).str.len() == 0)
                     & is_single_series(df["INGR_NAME"], df["INGR_ENG_NAME"]))
            if blank.any() and k2:
                df.loc[blank, "_key"] = ing_core_series(df.loc[blank, "INGR_NAME"]).map(
                    lambda c: k2.get(c, ""))
    if "_exp" not in df.columns:
        df["_exp"] = pd.to_datetime(df["DOMESTIC_END_DATE"], errors="coerce")
    if "_single" not in df.columns:
        df["_single"] = is_single_series(df.get("INGR_NAME", pd.Series("", index=df.index)),
                                         df.get("INGR_ENG_NAME", pd.Series("", index=df.index)))
    if "_core" not in df.columns:
        df["_core"] = (ing_core_series(df["INGR_NAME"]) if "INGR_NAME" in df.columns else "")
    return df

def enrich_clinical(df):
    if "_core" not in df.columns:
        df["_core"] = ing_core_series(df["성분명"]) if "성분명" in df.columns else ""
    return df

def enrich_price(df):
    if "금액" in df.columns:
        df["금액"] = pd.to_numeric(df["금액"], errors="coerce")
    if "적용일자" in df.columns:
        df["적용일자"] = pd.to_datetime(df["적용일자"], errors="coerce")
    if _key_stale(df):
        df["_key"] = ing_key_series(df["주성분명"]) if "주성분명" in df.columns else ""
        df["_keyv"] = KEY_VERSION
    if "_core" not in df.columns:
        df["_core"] = ing_core_series(df["주성분명"]) if "주성분명" in df.columns else ""
    return df


# ── 저장 파일의 성분키를 지금 규칙으로 다시 매기기 ────────────────────────────────
# 로봇이 만든 완성본(예전 규칙의 _key)을 받았을 때 쓴다. 키 칸만 바꾸고 다른 칸은 그대로 둔다.
REKEY_COL = {"approval": "주성분(영문)", "patent": "INGR_ENG_NAME", "price": "주성분명", "clinical": "성분명"}


def fresh_kor_core_key_map():
    """허가·특허의 한글↔영문 짝으로 한글→키 맵을 지금 규칙으로 새로 만들어 저장한다."""
    pairs = []
    for name, kor, eng in (("patent", "INGR_NAME", "INGR_ENG_NAME"), ("approval", "주성분", "주성분(영문)")):
        try:
            d = pd.read_parquet(SD / f"{name}.parquet", columns=[kor, eng])
            pairs.append((d[kor], d[eng]))
        except Exception:
            pass
    m = build_kor_core_key_map(pairs)
    if m:
        save_kor_core_key_map(m)
    return m


def rekey_file(name):
    """scout_data/<name>.parquet 의 _key 를 지금 규칙으로 다시 매겨 저장한다(_keyv 표시)."""
    import os
    p = SD / f"{name}.parquet"
    src = REKEY_COL.get(name)
    if not src or not p.exists():
        return False
    df = pd.read_parquet(p)
    if src not in df.columns:
        return False
    k = ing_key_series(df[src])
    if name in ("patent", "clinical"):
        kor = "INGR_NAME" if name == "patent" else src
        k2 = fresh_kor_core_key_map()
        blank = k.str.len() == 0
        if name == "patent" and kor in df.columns:
            blank &= is_single_series(df[kor], df[src])
        if blank.any() and k2 and kor in df.columns:
            k = k.copy()
            k.loc[blank] = ing_core_series(df.loc[blank, kor]).map(k2).fillna("")
    df["_key"] = k.values
    df["_keyv"] = KEY_VERSION
    tmp = p.with_name(p.name + ".rekey.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, p)
    return True

@st.cache_resource(show_spinner="특허 로딩 중…", max_entries=1)
def _load_patent(_mt):
    # 파일이 없어도(시트 연결 실패 등) 앱이 죽지 않도록 빈 표를 돌려준다.
    # 각 화면은 patent_available()로 '미연결' 안내를 따로 표시한다.
    if not (SD / "patent.parquet").exists():
        e = pd.DataFrame({c: pd.Series(dtype="object") for c in _PATENT_COLS})
        e["_key"], e["_core"] = pd.Series(dtype="object"), pd.Series(dtype="object")
        e["_single"] = pd.Series(dtype="bool")
        e["_exp"] = pd.Series(dtype="datetime64[ns]")
        return e
    df = pd.read_parquet(SD / "patent.parquet")
    if "DOMESTIC_INVN_NM" in df.columns:
        df["DOMESTIC_INVN_NM"] = df["DOMESTIC_INVN_NM"].fillna("").astype(str).astype("category")
    return enrich_patent(df)

def load_patent():
    _ensure("patent")
    return _share(_load_patent(_mtime(SD / "patent.parquet")))

@st.cache_resource(show_spinner="임상 로딩 중…", max_entries=1)
def _load_clinical(_mt):
    if not (SD / "clinical.parquet").exists():
        return pd.DataFrame({c: pd.Series(dtype="object") for c in ["제품명", "성분명", "CLINIC_STEP_NM", "_core"]})
    return enrich_clinical(pd.read_parquet(SD / "clinical.parquet"))

def load_clinical():
    _ensure("clinical")
    return _share(_load_clinical(_mtime(SD / "clinical.parquet")))

@st.cache_data
def competition_by_key():
    """성분(키)별 허가 경쟁강도: 정상 허가 품목수·업체수, 생동 임상 수."""
    ap = load_approval()
    act = ap[ap["상태"] == "정상"]
    g = act.groupby("_key")
    comp = pd.DataFrame({"허가품목수": g.size(), "허가업체수": g["업체명"].nunique()})
    # 제네릭 개발활동: 생동 임상 건수
    cl = load_clinical().copy()
    cl["_key"] = cl["성분명"].map(ing_key)
    bio = cl[cl["CLINIC_STEP_NM"].astype(str).str.contains("생동", na=False)]
    comp["생동수"] = bio.groupby("_key").size()
    comp["생동수"] = comp["생동수"].fillna(0).astype(int)
    return comp.reset_index()

# 특허 상태값 예: '등록', '소멸(존속기간만료)', '소멸(등록료불납)', '무효', '취하' …
# '소멸(등록료불납)'에도 '등록'이 들어 있어 단순 포함검사로는 죽은 특허가 살아있는 것으로 잡힌다.
_DEAD_RE = re.compile(r"소멸|무효|취하|포기|거절|각하|실효|말소")

def active_patent_mask(sr):
    """존속 중인 등록특허만 True. 소멸·무효 등은 제외한다."""
    t = sr.astype(str)
    return t.str.contains("등록", na=False) & ~t.str.contains(_DEAD_RE, na=False)

def _latest_with_src(sub, label):
    """키별 최종 만료일 + 그 날짜가 어느 특허에서 왔는지(품목명·유형·특허권자)."""
    if sub.empty:
        return pd.DataFrame(columns=[f"특허만료_{label}", f"근거_{label}"])
    idx = sub.groupby("_key")["_exp"].idxmax()
    top = sub.loc[idx].set_index("_key")

    def _col(name):
        sr = top[name].astype(str).str.strip() if name in top.columns else pd.Series("", index=top.index)
        return sr.where(~sr.str.lower().isin(["nan", ""]), "")

    parts = [_col("품목명"), _col("PATENT_GB_CODE"), _col("PATENTEE")]
    src = parts[0]
    for q in parts[1:]:
        src = src + (" · " + q).where(q.str.len() > 0, "")
    src = src.str.replace(r"^ · +", "", regex=True)
    return pd.DataFrame({f"특허만료_{label}": top["_exp"], f"근거_{label}": src})

def _ap_key(ap):
    """허가자료 행의 조인키. 주성분(영문)이 비면 한글 성분명 매핑으로 보완."""
    k = ap["_key"].astype(str)
    blank = k.str.len() == 0
    if blank.any() and "주성분" in ap.columns:
        try:
            k2 = _kor_core_key_map()
            core = ing_core_series(ap.loc[blank, "주성분"])
            k = k.copy()
            k.loc[blank] = core.map(lambda c: k2.get(c, ""))
        except Exception:
            pass
    return k

def _ap_date(ap):
    a = pd.to_datetime(ap.get("허가일자"), format="%Y%m%d", errors="coerce")
    b = pd.to_datetime(ap.get("허가일자"), errors="coerce")
    d = a.fillna(b)
    return d.where((d > pd.Timestamp("1900-01-01")) & (d < pd.Timestamp("2200-01-01")))

@st.cache_data
def original_items():
    """성분별 오리지널 품목을 찾는다.
    1순위 신약구분='신약'. 없으면 2순위로 그 성분의 '최초 허가' 단일제 품목
    (오래된 성분은 허가자료에 신약구분이 비어 있는 경우가 많다).
    반환: (품목기준코드 집합, 공백제거 품목명 집합, {성분키: '신약'|'최초허가'})"""
    try:
        ap = load_approval().copy()
    except Exception:
        return set(), set(), {}
    ap["_k"] = _ap_key(ap)
    ap = ap[ap["_k"].astype(str).str.len() > 0]
    if ap.empty:
        return set(), set(), {}

    isnew = (ap["신약구분"].astype(str).str.strip() == "신약"
             if "신약구분" in ap.columns else pd.Series(False, index=ap.index))
    new = ap[isnew]
    basis = {k: "신약" for k in new["_k"].unique()}

    # 신약 표기가 없는 성분 → 그 성분 최초 허가 단일제를 오리지널로 본다
    rest = ap[~ap["_k"].isin(basis)]
    if not rest.empty and "허가일자" in rest.columns:
        rest = rest[is_single_series(rest.get("주성분", pd.Series("", index=rest.index)),
                                     rest.get("주성분(영문)", pd.Series("", index=rest.index)))]
        d = _ap_date(rest)
        rest = rest[d.notna()]
        if not rest.empty:
            first = rest.loc[_ap_date(rest).groupby(rest["_k"]).idxmin()]
            basis.update({k: "최초허가" for k in first["_k"].unique()})
            new = pd.concat([new, first])

    codes = (set(new["품목기준코드"].astype(str).str.strip())
             if "품목기준코드" in new.columns else set())
    names = set(new["품목명"].astype(str).str.replace(r"\s+", "", regex=True))
    return codes - {"", "nan"}, names - {"", "nan"}, basis

def original_patent_mask(pt):
    """특허 행이 오리지널(신약) 품목의 것인지."""
    codes, names, _ = original_items()
    m = pd.Series(False, index=pt.index)
    if codes and "품목기준코드" in pt.columns:
        m |= pt["품목기준코드"].astype(str).str.strip().isin(codes)
    if names and "품목명" in pt.columns:
        m |= pt["품목명"].astype(str).str.replace(r"\s+", "", regex=True).isin(names)
    return m

@st.cache_data
def patent_by_key(single_only=False, original_only=False, listed_only=True):
    """성분(키)별 등록특허 만료: 물질/용도/전체 최종 만료일과 그 근거 특허.

    listed_only=True(기본)면 식약처 등재 특허(제품특허)만 센다. 기타특허(다른
    회사 특허)가 만료일을 늦춰 보이게 하지 않도록. 구분 칸이 없으면 전부 센다.

    키는 영문 성분명의 첫 단어라, 그 성분이 들어간 복합제 특허도 같은 키로 묶인다
    (예: 아토르바스타틴 단일제 키에 '아토르바스타틴+에제티미브' 복합제 특허가 포함).
    single_only=True면 단일 성분 품목의 특허만 집계해 단일제 후보에 복합제 특허가
    붙지 않게 한다. 어느 특허에서 온 날짜인지는 '근거_' 열로 함께 돌려준다."""
    pt = load_patent()
    if single_only:
        pt = pt[pt["_single"]]
    if original_only:
        pt = pt[original_patent_mask(pt)]
    if listed_only:
        pt = pt[listed_patent_mask(pt)]
    reg = pt[active_patent_mask(pt["DOMESTIC_PATENT_STATUS"]) & pt["_exp"].notna()]
    g = reg.groupby("_key")
    out = pd.DataFrame({"특허만료_전체": g["_exp"].max(), "등록특허수": g.size()})
    gb = reg["PATENT_GB_CODE"]
    for kind in ("물질", "물질형태", "물질기타", "용도"):
        out = out.join(_latest_with_src(reg[gb_mask(gb, kind)], kind))
    return out.reset_index()

def resolve_keys(q):
    """검색어 → 성분 조인키 집합. 한글 성분명은 허가데이터(주성분 한글↔영문)로 영문키 변환."""
    q = str(q).strip()
    keys = set()
    k0 = ing_key(q)
    if re.search(r"[A-Za-z]", q) and k0:
        keys.add(k0)
    if available():
        ap = load_approval()
        hit = ap[ap["주성분"].astype(str).str.contains(q, na=False) |
                 ap["주성분(영문)"].astype(str).str.contains(q, case=False, na=False)]
        keys |= {ing_key(x) for x in hit["주성분(영문)"].dropna() if ing_key(x)}
    return {k for k in keys if k}

def original_products(keys):
    """성분키에 해당하는 오리지널(신약) 품목명 리스트 (허가 신약구분=='신약')."""
    if not available() or not keys:
        return []
    ap = load_approval()
    o = ap[(ap["신약구분"] == "신약") & (ap["_key"].isin(keys))]
    return o["품목명"].dropna().astype(str).tolist()

# ── 약가 (심평원 통합본, Drive API 캐시) ─────────────────────────────────────
def price_available():
    return (SD / "price.parquet").exists()

@st.cache_resource(show_spinner="약가 로딩 중…", max_entries=1)
def _load_price(_mt):
    return enrich_price(pd.read_parquet(SD / "price.parquet"))

def load_price():
    _ensure("price")
    return _share(_load_price(_mtime(SD / "price.parquet")))


# ── 큰 표는 한 벌만 둔다 ─────────────────────────────────────────────────────
# st.cache_data 는 표를 직렬화해 따로 보관하고, 부를 때마다 새 복사본을 만든다(큰 표는 수십~백 MB씩).
# 위 load_* 는 st.cache_resource 로 한 벌만 두고, 부를 때는 얕은 복사본(.copy(deep=False))을 준다.
# pandas 3 은 copy-on-write 라, 받은 쪽이 칸을 더하거나 값을 바꿔도 공유 원본은 바뀌지 않는다.
@st.cache_resource(show_spinner=False, max_entries=1)
def _iqvia_pickle(path_str, mt):
    return pd.read_pickle(path_str)

@st.cache_resource(show_spinner=False, max_entries=1)
def _ubist_pickle(path_str, mt):
    return pd.read_pickle(path_str)

def load_sales_pickle(path):
    """매출 pkl(IQVIA·UBIST)을 한 벌만 읽어 두고 얕은 복사본을 준다.
    종합분석(scouting)과 매출 분석(app.py)이 같은 한 벌을 같이 쓴다.
    파일 수정시각이 캐시 열쇠라, 파일이 새로 만들어지면 다음에 부를 때 새로 읽는다(옛 표는 빠진다)."""
    fn = _ubist_pickle if "ubist" in Path(path).name.lower() else _iqvia_pickle
    return _share(fn(str(path), _mtime(Path(path))))

def drop_sales_pickles():
    """'매출 데이터 닫기' 용: 공유해 둔 매출 표를 메모리에서 뺀다."""
    for fn in (_iqvia_pickle, _ubist_pickle):
        try:
            fn.clear()
        except Exception:
            pass

def load_slim(name, cols):
    """자료 파일에서 '필요한 열만' 읽어 돌려준다.

    load_approval() 같은 보통 읽기는 표 전체를 공유 캐시에 올려두고 세션 내내
    붙잡는다. AI 탭은 허가·특허·약가·임상을 한 질문에 모두 훑기 때문에,
    그렇게 하면 무료 플랜 메모리를 넘겨 앱이 강제 종료된다.
    여기서 읽은 것은 캐시에 올리지 않으므로, 다 쓰면 곧바로 회수된다.

    파일이 없거나 쓸 열이 하나도 없으면 None → 부르는 쪽이 기존 방식으로 돌아간다.
    """
    try:
        import pyarrow.parquet as pq
        _ensure(name)
        path = SD / f"{name}.parquet"
        if not path.exists():
            return None
        have = set(pq.ParquetFile(path).schema.names)
        use = [c for c in cols if c in have]
        if not use:
            return None
        return pd.read_parquet(path, columns=use)
    except Exception:
        return None

def _text(sr):
    """NA 안전 문자열 변환.
    pandas 3 의 str dtype 에서는 astype(str) 이 결측(NA)을 문자열로 바꾸지 않고
    그대로 남긴다. 그 값이 set/join 에 들어가면 TypeError 가 난다."""
    out = sr.astype("object").where(sr.notna(), "").astype(str).str.strip()
    return out.mask(out.str.lower().isin(["nan", "none", "<na>", "nat"]), "")

@st.cache_data
def price_by_key():
    """성분(키)별 최신 급여 상한금액 중앙값 + 품목수 (약가·마진 신호용)."""
    p = load_price()
    act = p[p["급여구분"] == "급여"].sort_values("적용일자")
    latest = act.groupby("제품코드").tail(1)
    g = latest.groupby("_key")
    return pd.DataFrame({"약가중앙값": g["금액"].median(), "약가품목수": g.size()}).reset_index()

def price_group_ready():
    """약가 자료에 '제제코드'(주성분코드_동일제형)가 들어 있는지.
    고시 엑셀을 새로 읽은 뒤부터 채워진다. 없으면 약가 산정 화면을 열 수 없다."""
    if not price_available():
        return False
    p = load_price()
    return "제제코드" in p.columns and bool((_text(p["제제코드"]).str.len() > 0).any())

@st.cache_data(show_spinner="약가 묶음 정리 중…")
def price_groups():
    """제제코드(성분·함량·제형)별 요약 — 최고가·최저가·중앙값·품목수.
    기준가는 '같은 제제 중 최고가'를 쓴다(오리지널 표시가 허가자료에 거의 없어서)."""
    cols = ["제제코드", "성분명", "성분수", "최고가", "최저가", "중앙", "품목수",
            "단위종류", "단위", "투여", "대표품목", "대표업체", "라벨", "특이사항"]
    if not price_group_ready():
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols})
    pr = load_price()
    pr = pr[_text(pr["제제코드"]).str.len() > 0]
    if "급여구분" in pr.columns:
        pr = pr[pr["급여구분"] == "급여"]
    if pr.empty:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols})
    # .last() 는 열마다 "마지막으로 값이 있던 칸"을 가져와 옛 행의 값이 섞인다.
    # 실제 마지막 행이어야 하므로 .tail(1).
    latest = pr.sort_values("적용일자").groupby("제품코드").tail(1)
    g = latest.groupby("제제코드")
    out = pd.DataFrame({
        "성분명": g["주성분명"].first(),
        "성분수": g["성분수"].first() if "성분수" in latest.columns else "",
        "최고가": g["금액"].max(), "최저가": g["금액"].min(),
        "중앙": g["금액"].median(), "품목수": g.size(),
        "단위종류": g["단위"].nunique() if "단위" in latest.columns else 1,
        "단위": g["단위"].first() if "단위" in latest.columns else "",
        "투여": g["투여"].first() if "투여" in latest.columns else "",
        # 약가유연계약·집행정지 등 — 같은 제제 안에 하나라도 있으면 모아서 알려준다
        "특이사항": (g["비고"].apply(lambda v: " / ".join(sorted(set(_text(v)) - {""})))
                 if "비고" in latest.columns else ""),
    }).reset_index()
    top = (latest.sort_values("금액", ascending=False)
                 .groupby("제제코드", as_index=False).first()[["제제코드", "제품명", "업체명"]]
                 .rename(columns={"제품명": "대표품목", "업체명": "대표업체"}))
    out = out.merge(top, on="제제코드", how="left")
    out["라벨"] = (out["성분명"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
                 + "  ·  " + out["품목수"].astype(int).astype(str) + "품목")
    return out

@st.cache_data(show_spinner=False)
def price_group_yearly():
    """제제코드별 연도말 최고가·최저가 (약가 산정 화면의 연도별 그래프용)."""
    if not price_group_ready():
        return pd.DataFrame({c: pd.Series(dtype="object") for c in ["제제코드", "연", "최고", "최저"]})
    pr = load_price()
    pr = pr[_text(pr["제제코드"]).str.len() > 0]
    if "급여구분" in pr.columns:
        pr = pr[pr["급여구분"] == "급여"]
    if pr.empty:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in ["제제코드", "연", "최고", "최저"]})
    pr = pr.assign(연=pd.to_datetime(pr["적용일자"], errors="coerce").dt.year)
    return (pr.dropna(subset=["연"]).groupby(["제제코드", "연"])["금액"]
              .agg(최고="max", 최저="min").reset_index())

def nego_available():
    if not (SD / "nego.parquet").exists():
        _ensure("nego")
    return (SD / "nego.parquet").exists()

@st.cache_data(max_entries=1)
def _load_nego(_mt):
    return pd.read_parquet(SD / "nego.parquet")

def load_nego():
    _ensure("nego")
    return _load_nego(_mtime(SD / "nego.parquet"))

def nego_years(prodname):
    """제품명이 NHIS '약가협상 완료' 목록에 있으면 해당 연도 리스트(공식). 접두 매칭."""
    if not nego_available():
        return []
    df = load_nego()
    # 데이터가 비었거나 필요한 컬럼(_nm/연도)이 없으면 안전하게 빈 결과
    if df is None or df.empty or "_nm" not in df.columns or "연도" not in df.columns:
        return []
    p = re.sub(r"\s+", "", str(prodname))
    if len(p) < 3:
        return []
    hit = df[df["_nm"].apply(lambda n: len(n) >= 3 and p.startswith(n))]
    return sorted({y for y in hit["연도"].dropna().astype(str).tolist() if y})

# ── 재심사(PMS) · DMF (구글시트, 서비스계정으로 읽음) ────────────────────────
REJDGE_SHEET_ID = "1UDZJamAl9UJnnNNgb-HfuSdLu3Cb_-ybVQvmuVqYfQE"
REJDGE_TAB = "재심사"
DMF_SHEET_ID = REJDGE_SHEET_ID  # 같은 스프레드시트로 가정(다르면 이 값만 교체)
DMF_XLSX_ID = "1Zi2IJmuCCFRWusctSWn42FE2fZ1CYLti"  # 업로드한 DMF 전체 목록 엑셀

def _sheet_values(sheet_id, tab):
    import bootstrap
    from googleapiclient.discovery import build
    creds = bootstrap._creds()
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    return (sheets.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=tab,
                 valueRenderOption="FORMATTED_VALUE").execute().get("values", []))

def _values_to_df(vals):
    if not vals or len(vals) < 2:
        return pd.DataFrame()
    cols = [str(c).split("\n")[0].strip() for c in vals[0]]
    keep = [i for i, c in enumerate(cols) if c]
    cols = [cols[i] for i in keep]
    rows = [[(r[i] if i < len(r) else "") for i in keep] for r in vals[1:]]
    return pd.DataFrame(rows, columns=cols)

@st.cache_data(ttl=6 * 3600, show_spinner="재심사 로딩 중…")
def load_rejdge():
    """재심사(PMS) 구글시트 탭을 읽어 DataFrame. 실패 시 빈 DF."""
    try:
        return _values_to_df(_sheet_values(REJDGE_SHEET_ID, REJDGE_TAB))
    except Exception:
        return pd.DataFrame()

def rejdge_available():
    try:
        return not load_rejdge().empty
    except Exception:
        return False

def _norm_dmf_cols(df):
    """DMF 자료의 다양한 컬럼명을 표준명으로 정규화(성분/업체/제조원/제조국/등록일/번호)."""
    ren, used = {}, set()
    for c in df.columns:
        cs = str(c).strip(); u = cs.upper()
        if ("성분" in cs or "원료의약품" in cs or "원료명" in cs or "INGR" in u) and "INGR_KOR_NAME" not in used:
            ren[c] = "INGR_KOR_NAME"; used.add("INGR_KOR_NAME")
        elif ("제조원" in cs or "제조소" in cs or "원제조" in cs or "MNFCTR" in u) and "MNFCTR_NAME" not in used:
            ren[c] = "MNFCTR_NAME"; used.add("MNFCTR_NAME")
        elif ("제조국" in cs or "국가" in cs or "원산지" in cs or "COUNTRY" in u) and "MANUF_COUNTRY_CODE_NM" not in used:
            ren[c] = "MANUF_COUNTRY_CODE_NM"; used.add("MANUF_COUNTRY_CODE_NM")
        elif ("업소" in cs or "업체" in cs or "수입" in cs or "신고" in cs or "ENTP" in u) and "ENTP_NAME" not in used:
            ren[c] = "ENTP_NAME"; used.add("ENTP_NAME")
        elif ("등록일" in cs or "일자" in cs or ("DATE" in u)) and "DMF_PERMIT_DATE" not in used:
            ren[c] = "DMF_PERMIT_DATE"; used.add("DMF_PERMIT_DATE")
        elif ("등록번호" in cs or "공고번호" in cs or ("번호" in cs) or ("DMF" in u)) and "DMF_PERMIT_NO" not in used:
            ren[c] = "DMF_PERMIT_NO"; used.add("DMF_PERMIT_NO")
    return df.rename(columns=ren)

def _load_dmf_sheet():
    """구글시트의 DMF 탭(API 수집분) 자동 탐지해 읽음."""
    import bootstrap
    from googleapiclient.discovery import build
    creds = bootstrap._creds()
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    meta = (sheets.spreadsheets().get(spreadsheetId=DMF_SHEET_ID,
            fields="sheets.properties(title)").execute())
    titles = [s["properties"]["title"] for s in meta.get("sheets", [])]
    cand = [t for t in titles if not t.startswith("_") and t != REJDGE_TAB]
    pick = next((t for t in cand if "DMF" in t.upper() or "원료" in t or "원약" in t), None)
    if pick is None:
        for t in cand:
            head = (sheets.spreadsheets().values()
                    .get(spreadsheetId=DMF_SHEET_ID, range=f"{t}!1:1").execute()
                    .get("values", [[]]))
            hdr = " ".join(str(c).upper() for c in (head[0] if head else []))
            if any(k in hdr for k in ("DMF", "INGR_KOR", "INGR_NAME", "원료", "제조원", "제조소", "성분")):
                pick = t; break
    if pick is None and len(cand) == 1:
        pick = cand[0]
    if pick is None:
        return pd.DataFrame()
    return _norm_dmf_cols(_values_to_df(_sheet_values(DMF_SHEET_ID, pick)))

def _load_dmf_xlsx():
    """업로드한 DMF 전체 목록 엑셀을 서비스계정으로 읽어 정규화."""
    import bootstrap
    from googleapiclient.discovery import build
    creds = bootstrap._creds()
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    df = pd.read_excel(bootstrap._download(drive, DMF_XLSX_ID), dtype=str).fillna("")
    df.columns = [str(c).replace("\n", " ").strip() for c in df.columns]
    df = df[[c for c in df.columns if c and not c.startswith("Unnamed")]]
    return _norm_dmf_cols(df)

# 식약처 의약품안전나라 DMF 공고 목록 — GitHub 로봇이 매일 새벽 5시에 받아
# 이 저장소의 'data' 가지에 저장한다(.github/workflows/fetch-dmf.yml). 공개 자료다.
DMF_CSV_URL = ("https://raw.githubusercontent.com/lucanus8-cmd/"
               "lucanus8-cmd-product-review/data/dmf/dmf_list.csv")
DMF_META_URL = DMF_CSV_URL.replace("dmf_list.csv", "dmf_meta.json")
# 식약처 화면의 칸 이름 → 사이트가 쓰는 표준 이름. 나머지 칸은 한글 이름 그대로 둔다.
_NEDRUG_DMF_COLS = {"성분명": "INGR_KOR_NAME", "신청인": "ENTP_NAME", "제조소명": "MNFCTR_NAME",
                    "제조국가": "MANUF_COUNTRY_CODE_NM", "최초등록일자": "DMF_PERMIT_DATE",
                    "등록번호": "DMF_PERMIT_NO"}
DMF_STATUS_COL = "취소/취하구분"
DMF_LINK_COL = "연계심사문서번호"


def _fetch_url(url, timeout=25):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "product-review-app"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _load_dmf_nedrug():
    """로봇이 받아 둔 식약처 DMF 목록(CSV). 9,000줄이 안 되면 못 믿는 것으로 보고 버린다."""
    raw = _fetch_url(DMF_CSV_URL)
    df = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig").fillna("")
    if len(df) < 9000 or "성분명" not in df.columns:
        return pd.DataFrame()
    return df.rename(columns=_NEDRUG_DMF_COLS)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def dmf_meta():
    """로봇이 받은 시각 등. 못 읽으면 None."""
    try:
        import json
        return json.loads(_fetch_url(DMF_META_URL, timeout=10).decode("utf-8"))
    except Exception:
        return None


def dmf_status_col(df):
    return DMF_STATUS_COL if DMF_STATUS_COL in df.columns else None


def dmf_link_col(df):
    return DMF_LINK_COL if DMF_LINK_COL in df.columns else None


@st.cache_data(ttl=6 * 3600, show_spinner="DMF 로딩 중…")
def load_dmf():
    """DMF. 식약처 최신 목록(로봇 수집 CSV)을 먼저 쓰고, 못 읽으면
    예전 방식(구글시트 API 수집분 + 업로드 엑셀)으로 돌아간다."""
    try:
        d = _load_dmf_nedrug()
        if d is not None and not d.empty:
            return d
    except Exception:
        pass
    frames = []
    for _fn in (_load_dmf_sheet, _load_dmf_xlsx):
        try:
            d = _fn()
            if d is not None and not d.empty:
                frames.append(d)
        except Exception:
            pass
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    # 성분·업체·번호 기준 중복 제거(가능한 컬럼만)
    keys = [c for c in ["INGR_KOR_NAME", "ENTP_NAME", "DMF_PERMIT_NO"] if c in out.columns]
    if keys:
        out = out.drop_duplicates(subset=keys)
    else:
        out = out.drop_duplicates()
    return out.reset_index(drop=True)

def dmf_available():
    try:
        return not load_dmf().empty
    except Exception:
        return False

def _dmf_ing_col(df):
    # 영문/한글 성분 컬럼 폭넓게 인식
    cand = ["INGR_KOR_NAME", "INGR_KOR_NA", "INGR_NAME", "INGR_KOR", "성분명", "주성분", "원료성분", "성분"]
    hit = next((c for c in cand if c in df.columns), None)
    if hit:
        return hit
    # 컬럼명에 '성분'이 포함된 첫 컬럼
    return next((c for c in df.columns if "성분" in str(c) or "INGR" in str(c).upper()), None)

@st.cache_data
def pva_official():
    """공식 사용량-약가 연동(PVA) 품목 목록. scout_data/pva_official.csv 있을 때만.
    형식: 제품코드, 시행일(YYYY-MM-DD)[, 인하율]. 없으면 None → 앱은 해당 열 미표시."""
    f = SD / "pva_official.csv"
    if not f.exists():
        return None
    try:
        return pd.read_csv(f, dtype=str)
    except Exception:
        return None
