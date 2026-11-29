"""AI 임상 검색 도구(v2/core/ai_clin.py) vs 임상 분석 화면 규칙(views/clinical.py 를 그대로 옮긴 것).

python check_ai_clin.py cmp   — 같은 조건 18개: 맞은 줄(줄 번호까지)·작년 같은 기간·요약이 같은지
python check_ai_clin.py tool  — 도구만 부를 때 메모리·시간 (화면 표를 올리지 않은 상태)
python check_ai_clin.py ref   — 화면 방식(임상 표 전체 + 적응증 합친 글)의 메모리
공개 자료(식약처 임상 승인)만. 사이트에는 쓰지 않음.
"""
import re, resource, sys, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import numpy as np, pandas as pd


def rss():
    try:
        for ln in open("/proc/self/status"):
            if ln.startswith("VmRSS"):
                return int(ln.split()[1]) / 1024
    except Exception:
        return 0.0


def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import data
from core import ai_clin as C
STEP = C.STEP_ORDER

CASES = [  # (이름, 화면 보기, 조건)
    ("과민성방광", "검색", dict(disease_keywords="과민성방광")),
    ("과민성 방광, 요실금 (하나라도)", "검색", dict(disease_keywords="과민성 방광, 요실금", keyword_mode="any")),
    ("당뇨 비만 (모두)", "검색", dict(disease_keywords="당뇨 비만", keyword_mode="all")),
    ("당뇨, 비만 (하나라도)", "검색", dict(disease_keywords="당뇨, 비만", keyword_mode="any")),
    ("성분/제품 'HL'", "검색", dict(product_or_ingredient="HL")),
    ("성분/제품 '아토르바스타틴'", "검색", dict(product_or_ingredient="아토르바스타틴")),
    ("개발사 '한미'", "검색", dict(developer="한미")),
    ("개발사 '대웅' + 당뇨", "검색", dict(developer="대웅", disease_keywords="당뇨")),
    ("넓은 말 '암'", "검색", dict(disease_keywords="암")),
    ("없는 말", "검색", dict(disease_keywords="없는질환xyz")),
    ("상태 (가장 많은 값)", "검색", dict(status="__TOP__")),
    ("최근 3달 전체", "분석", dict(period="3달", steps=STEP)),
    ("최근 1년 · 비만", "분석", dict(period="1년", steps=STEP, disease_keywords="비만")),
    ("최근 3년 · 개발사 '한미'", "분석", dict(period="3년", steps=STEP, developer="한미")),
    ("최근 1주", "분석", dict(period="1주", steps=STEP)),
    ("최근 1년 · 생동만", "분석", dict(period="1년", steps=["생동"])),
    ("최근 1년 · 3상+1/2상", "분석", dict(period="1년", steps=["3상", "1/2상"])),
    ("최근 1달 · 당뇨, 고혈압 (하나라도)", "분석", dict(period="1달", steps=STEP, disease_keywords="당뇨, 고혈압")),
]


# ── 화면 규칙 (views/clinical.py 그대로) ─────────────────────────────────
def _blob(cl, fixed=True):
    """fixed=False: 화면 코드 그대로(pandas 3 에서 빈 칸 하나면 그 줄 글 전체가 빈 값) · True: 빈 칸을 빈 글자로."""
    cols = [c for c in C.DIS_COLS if c in cl.columns]
    f = (lambda x: x.fillna("").astype(str)) if fixed else (lambda x: x.astype(str))
    b = f(cl[cols[0]])
    for c in cols[1:]:
        b = b + " " + f(cl[c])
    return b.str.replace(r"\s+", "", regex=True).str.lower()


def _dis_mask(cl, blob, kw, mode):
    terms = [re.sub(r"\s+", "", t).lower() for t in re.split(r"[,;\s]+", str(kw)) if t.strip()]
    if not terms:
        return pd.Series(True, index=cl.index)
    hits = [blob.str.contains(t, regex=False, na=False) for t in terms]
    m = hits[0]
    for h in hits[1:]:
        m = (m & h) if mode.startswith("모두") else (m | h)
    return m


def ref_search(cl, blob, k):
    m = pd.Series(True, index=cl.index)
    if k.get("status"):
        m &= cl["STATUS"].astype(str).isin(k["status"])
    if k.get("developer"):
        m &= cl["원개발사"].astype(str).str.contains(k["developer"], case=False, na=False, regex=False)
    if k.get("product_or_ingredient"):
        qn = re.sub(r"\s+", "", k["product_or_ingredient"])
        pm = pd.Series(False, index=cl.index)
        for c in ("제품명", "성분명"):
            if c in cl.columns:
                pm |= cl[c].astype(str).str.replace(r"\s+", "", regex=True).str.contains(qn, case=False, na=False, regex=False)
        m &= pm
    if str(k.get("disease_keywords", "")).strip():
        m &= _dis_mask(cl, blob, k["disease_keywords"], "모두" if k.get("keyword_mode") == "all" else "하나")
    return np.flatnonzero(m.to_numpy()), None


def ref_analysis(cl, blob, k):
    d = DATES
    bk = cl["CLINIC_STEP_NM"].astype(str).map(C.step_bucket)
    sel = pd.Series(True, index=cl.index)
    if str(k.get("disease_keywords", "")).strip():
        sel &= _dis_mask(cl, blob, k["disease_keywords"], "모두" if k.get("keyword_mode") == "all" else "하나")
    if k.get("developer"):
        sel &= cl["원개발사"].astype(str).str.contains(k["developer"].strip(), case=False, na=False, regex=False)
    sel &= bk.ne("제외")
    pick = k.get("steps") or STEP
    if set(pick) != set(STEP):
        sel &= bk.isin(pick)
    days = C.PERIODS[k["period"]]
    now = pd.Timestamp.now().normalize()
    cur = sel & (d >= now - pd.Timedelta(days=days)) & (d <= now)
    prev = sel & (d >= now - pd.Timedelta(days=365 + days)) & (d < now - pd.Timedelta(days=365))
    return np.flatnonzero(cur.to_numpy()), np.flatnonzero(prev.to_numpy())


def _fix(cl, k):
    k = dict(k)
    if k.get("status") == "__TOP__":
        k["status"] = [str(cl["STATUS"].astype(str).value_counts().index[0])] if "STATUS" in cl.columns else []
    return k


mode = sys.argv[1] if len(sys.argv) > 1 else "cmp"
assert data.ensure("clinical"), "임상 파일 없음"

if mode == "tool":
    data.q("SELECT 1")
    stat_top = data.q('SELECT CAST("STATUS" AS VARCHAR) v, count(*) n FROM read_parquet(?) GROUP BY 1 ORDER BY 2 DESC LIMIT 1',
                      [str(data.ensure("clinical"))])["v"].tolist()
    r0, p0 = rss(), peak()
    ts = []
    for name, _v, k in CASES:
        k = dict(k)
        if k.get("status") == "__TOP__":
            k["status"] = stat_top
        t = time.time(); C.clinical_search(**k); ts.append(time.time() - t)
    print(f"[도구만] 부르기 전 {r0:.0f} MB → 18번 부른 뒤 {rss():.0f} MB (+{rss() - r0:.0f}) · 최고 {peak():.0f} MB (전 최고 {p0:.0f})")
    print(f"[도구만] 한 번 부르는 시간: 평균 {np.mean(ts):.2f}초 · 최대 {max(ts):.2f}초 · 첫 번 {ts[0]:.2f}초")
    sys.exit(0)

if mode == "ref":
    r0 = rss()
    cl = ss.load_clinical()
    b = _blob(cl)
    print(f"[화면 방식] 임상 표 {len(cl):,}줄 · {len(cl.columns)}칸 올리고 적응증 글 합치기: {r0:.0f} → {rss():.0f} MB (+{rss() - r0:.0f}) · 최고 {peak():.0f} MB")
    sys.exit(0)

cl = ss.load_clinical()
blob = _blob(cl)
blob_screen = _blob(cl, fixed=False)
print(f"임상 표 {len(cl):,}줄 · 날짜 칸 형식 {cl['CLST_APRV_DT'].dtype} · 예: {cl['CLST_APRV_DT'].dropna().astype(str).head(3).tolist()}")
print(f"pandas {pd.__version__} · 화면 코드로 적응증 글이 통째로 비는 줄(키워드 검색에 절대 안 걸림): "
      f"{int(blob_screen.isna().sum()):,} / {len(cl):,}")
d_screen = pd.to_datetime(cl["CLST_APRV_DT"], errors="coerce")
d_tool = C._dates(cl["CLST_APRV_DT"])
print(f"날짜를 못 읽은 줄: 화면 방식 {int(d_screen.isna().sum()):,} · 도구 방식 {int(d_tool.isna().sum()):,} · "
      f"두 방식 날짜가 다른 줄 {int(((d_screen != d_tool) & ~(d_screen.isna() & d_tool.isna())).sum()):,}")
DATES = d_tool        # 줄 대조는 같은 날짜로 (날짜 읽는 방식 차이는 위 줄에 따로)
bad = 0
for name, view, k in CASES:
    k = _fix(cl, k)
    out = []
    res = C.clinical_search(**k, _rows_out=out)
    rows, prow = out if out else ([], None)
    ref, rprev = (ref_search if view == "검색" else ref_analysis)(cl, blob, k)
    same = list(ref) == list(rows)
    psame = True if rprev is None else (prow is not None and list(rprev) == list(prow))
    # 요약도 화면 코드와 같은지 (단계별 건수·개발사 수·성분 순위)
    sub = cl.iloc[ref]
    sb = sub["CLINIC_STEP_NM"].astype(str).map(C.step_bucket).replace({"제외": "연구자·연장"}).value_counts().to_dict() if len(sub) else {}
    ssame = (not len(sub)) or (res.get("단계별") == {k2: int(v) for k2, v in sb.items()})
    ok = same and psame and ssame and res.get("건수") == len(ref)
    bad += not ok
    extra = "" if rprev is None else f" · 작년 같은 기간 {len(rprev):,}/{len(prow or []):,}"
    scr = ""
    if str(k.get("disease_keywords", "")).strip():
        n_scr = len((ref_search if view == "검색" else ref_analysis)(cl, blob_screen, k)[0])
        scr = f" · (지금 화면은 {n_scr:,}건만 보임)" if n_scr != len(ref) else ""
    print(f"{'✅' if ok else '❌'} [{view}] {name}: 화면 규칙 {len(ref):,}건 / 도구 {len(rows):,}건{extra}{scr}"
          + ("" if same else f" · 줄 다름 (화면에만 {len(set(ref) - set(rows))}, 도구에만 {len(set(rows) - set(ref))})")
          + ("" if ssame else " · 단계별 요약 다름"))
print(f"다른 조건 {bad}개 / {len(CASES)}개")
sys.exit(1 if bad else 0)
