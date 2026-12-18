"""특허 분석 › 성분별 — 그린리스트 밖의 특허까지 (로봇이 만든 결과를 읽기만 한다).

자료: data 가지 kipris_timeline/
  index.csv                  만들어 둔 성분 목록 (성분, 한글명, 만든 날, 국내 출원 수)
  usage.json                 달마다 KIPRIS 사용 건수 (무료 한도 월 1,000건)
  timeline_<성분>.xlsx       타임라인·그린리스트 등재·국내 미등록(미국)·제품 사건·요약 시트
  timeline_<성분>.pptx       PPT
'만들기'는 GitHub 로봇에 요청만 보낸다(사이트는 기다리지 않음). Streamlit 비밀값 GH_DISPATCH_TOKEN 이 있을 때만 켜진다.
화면은 render() 하나. st.stop() 을 쓰지 않는다(같은 화면의 다른 탭까지 멈추지 않게).
"""
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd
import streamlit as st

REPO = "lucanus8-cmd/lucanus8-cmd-product-review"
BRANCH = "claude/error-diagnosis-d4c9zx"          # 로봇(check-nedrug.yml)이 있는 가지
RAW = f"https://raw.githubusercontent.com/{REPO}/data/kipris_timeline/"
LIMIT = 1000
TYPE_ORDER = ["물질", "염·결정형", "제법", "제형", "복합제", "용도-병용", "용도-환자군", "용도-용량", "용도-투여법", "용도-적응증"]
GROUPS = {"물질": "물질", "용도": "용도·용량", "기타": "기타 — 결정형·제형·제법·복합제", "확인 필요": "확인 필요"}
VIEWS = ["그린리스트 미등재 특허", "타임라인", "국내 미등록 (해외)", "그린리스트 등재"]


def _get(name, timeout=10):
    url = RAW + urllib.parse.quote(name)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as r:
        return r.read()


@st.cache_data(ttl=300, show_spinner=False)
def _index_c():
    return pd.read_csv(io.BytesIO(_get("index.csv")), dtype=str).fillna("")


@st.cache_data(ttl=300, show_spinner=False)
def _usage_c():
    return json.loads(_get("usage.json").decode("utf-8"))


def _index():            # 실패는 기억하지 않는다(다음에 다시 받기)
    try:
        return _index_c()
    except Exception:  # noqa: BLE001
        return None


def _usage():
    try:
        return _usage_c()
    except Exception:  # noqa: BLE001
        return {}


@st.cache_data(ttl=3600, show_spinner=False, max_entries=8)
def _book(ing, made):            # made(만든 날)이 바뀌면 새로 받는다
    raw = _get(f"timeline_{ing}.xlsx", timeout=40)
    return raw, pd.read_excel(io.BytesIO(raw), sheet_name=None, dtype={"원출원": str})


@st.cache_data(ttl=3600, show_spinner=False, max_entries=4)
def _ppt_c(ing, made):
    return _get(f"timeline_{ing}.pptx", timeout=40)


def _ppt(ing, made):
    try:
        return _ppt_c(ing, made)
    except Exception:  # noqa: BLE001
        return None


def _token():
    try:
        return (st.secrets.get("GH_DISPATCH_TOKEN", "") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _request(ing):
    """로봇에 '이 성분 만들어 줘' 요청만 보낸다. 성공 True."""
    tok = _token()
    body = json.dumps({"ref": BRANCH, "inputs": {"what": "kiptimeline", "words": ing}}).encode()
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/actions/workflows/check-nedrug.yml/dispatches", data=body,
                                 method="POST", headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                                                         "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "product-review-site"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status in (200, 201, 204), ""
    except urllib.error.HTTPError as e:
        return False, f"GitHub {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, type(e).__name__


def _kipris_url(no):
    return f"https://doi.org/10.8080/{re.sub(r'[^0-9]', '', str(no))}#{no}"


def _request_ui(ing, kor, left, label):
    """만들기·다시 만들기 버튼 (한 사람이 같은 성분을 연달아 누르지 않게 10분 막음)."""
    reqs = st.session_state.setdefault("pe_reqs", {})
    t0 = reqs.get(ing)
    if t0 and time.time() - t0 < 600:
        st.success(f"요청함 ({time.strftime('%H:%M', time.localtime(t0))}) — 로봇이 만드는 중입니다. 3~5분 뒤 '결과 새로 보기'를 누르세요. "
                   "그동안 다른 화면은 그대로 쓸 수 있습니다.")
        if st.button("결과 새로 보기", key=f"pe_reload_{ing}"):
            _index_c.clear(); _usage_c.clear()
            st.rerun()
        return
    if not _token():
        st.caption("만들기 버튼을 쓰려면 Streamlit 비밀값에 GH_DISPATCH_TOKEN 이 있어야 합니다.")
        st.button(label, disabled=True, key=f"pe_btn_{ing}")
        return
    if left is not None and left < 100:
        st.caption(f"이번 달 KIPRIS 남은 건수가 {left}건이라 새로 만들기를 막아 두었습니다 (다음 달 1일에 다시 1,000건).")
        st.button(label, disabled=True, key=f"pe_btn_{ing}")
        return
    if st.button(label, type="primary", key=f"pe_btn_{ing}",
                 help="로봇이 KIPRIS·구글 특허·식약처·FDA에서 찾아 정리합니다. 처음은 KIPRIS 약 50~100건, 다시 만들 때는 저장본을 써서 0~15건."):
        ok, why = _request(ing)
        if ok:
            reqs[ing] = time.time()
            st.rerun()
        else:
            st.error(f"요청을 보내지 못했습니다 ({why}). 잠시 뒤 다시 눌러 주세요.")


def render():
    idx = _index()
    use = _usage()
    used = use.get(time.strftime("%Y-%m")) if use else None
    left = None if used is None else max(0, LIMIT - int(used))
    st.caption("성분을 고르면 로봇이 KIPRIS·구글 특허·식약처·FDA에서 찾아 정리한 결과를 보여줍니다. 결과가 없으면 만들기를 요청하세요 (3~5분).")
    if idx is None:
        st.info("결과 목록을 불러오지 못했습니다. 잠시 뒤 다시 열어 주세요.")
        return
    c1, c2, c3 = st.columns([3, 2, 2])
    opts = list(idx["성분"]) + ["__new__"]
    kor_of = dict(zip(idx["성분"], idx["한글명"]))
    ing = c1.selectbox("성분", opts, key="pe_ing",
                       format_func=lambda x: "➕ 다른 성분 만들기" if x == "__new__" else f"{kor_of.get(x, x)} ({x})")
    c2.caption("이번 달 KIPRIS 남은 건수", help="무료 한도 월 1,000건 · 로봇이 쓴 만큼 기록합니다 (대략)")
    c2.markdown(f"약 {left:,} / {LIMIT:,}건" if left is not None else "—")

    if ing == "__new__":
        new = st.text_input("성분 영문 이름 (국제일반명, 예: tofacitinib)", key="pe_new", max_chars=40).strip().lower()
        if new and not re.fullmatch(r"[a-z][a-z0-9 \-]{2,39}", new):
            st.warning("영문 소문자·숫자·띄어쓰기·하이픈만 쓸 수 있습니다.")
        elif new and new in kor_of:
            st.info("이미 결과가 있는 성분입니다. 위 목록에서 고르세요.")
        elif new:
            _request_ui(new, new, left, "🔍 타임라인·미등재 특허 만들기")
        return

    made = idx.loc[idx["성분"] == ing, "만든 날"].iloc[0]
    with c3:
        st.caption(f"결과 만든 날: {made} (1차본)")
        _request_ui(ing, kor_of.get(ing, ing), left, "다시 만들기")
    try:
        raw, X = _book(ing, made)
        tl, g1, g3 = X["타임라인"].copy(), X["그린리스트 등재"], X["국내 미등록(미국)"]
        info = {str(k): ("" if pd.isna(v) else str(v)) for k, v in X["요약"][["항목", "값"]].itertuples(index=False)}
        ev = [(pd.Timestamp(d), s) for d, s in X["제품 사건"][["날짜", "사건"]].dropna().itertuples(index=False)]
    except Exception as e:  # noqa: BLE001
        st.warning(f"결과 파일을 읽지 못했습니다 ({type(e).__name__}). 잠시 뒤 다시 열어 주세요.")
        return
    for c in ("출원일", "등록일", "만료(그린리스트 또는 추정)"):
        tl[c] = pd.to_datetime(tl[c], errors="coerce")
    for c in ("형식 유형", "적응증", "핵심 조건", "계열 묶음", "묶음", "그린리스트", "상태", "출원번호", "출원인", "발명의 명칭", "청구항1", "증거", "찾은 방법"):
        if c not in tl.columns:
            tl[c] = ""
        tl[c] = tl[c].fillna("").astype(str)
    tl["원출원"] = tl["원출원"].fillna("").astype(str).str.replace(r"\D", "", regex=True)
    sub_exp = pd.to_datetime(info.get("물질특허 만료", ""), errors="coerce")
    today = pd.Timestamp.today().normalize()

    core = tl[(tl["그린리스트"] != "예") & (tl["묶음"] != "확인 필요")]
    alive = tl[tl["상태"].isin(["등록", "공개"])]
    jd = g3["판단"].fillna("").astype(str) if "판단" in g3.columns else pd.Series(dtype=str)
    n_no, n_may = int(jd.str.contains("미등록 확정").sum()), int(jd.str.contains("출원 가능").sum())
    st.markdown(f"그린리스트 등재 **{len(g1)}건**" + (f" (물질특허 {sub_exp:%Y-%m-%d} 만료)" if pd.notna(sub_exp) else "") + " &nbsp;|&nbsp; "
                f"그린리스트 미등재 **{int(core['상태'].isin(['등록', '공개']).sum())}건** (등록 {int((core['상태'] == '등록').sum())} · "
                f"심사 중 {int((core['상태'] == '공개').sum())}) &nbsp;|&nbsp; 국내 미등록(미국 등재) **{n_no}건**"
                + (f" · 아직 출원 가능 **{n_may}건**" if n_may else "") + f" &nbsp;|&nbsp; 전체 국내 출원 {len(tl)}건 (살아있는 것 {len(alive)}건)")
    if info.get("알림"):
        st.caption("⚠️ " + info["알림"])

    view = st.segmented_control("보기", VIEWS, default=VIEWS[0], key="pe_view", label_visibility="collapsed") or VIEWS[0]
    if view == VIEWS[0]:
        _unlisted(tl)
    elif view == VIEWS[1]:
        _timeline(tl, ev, sub_exp, today)
    elif view == VIEWS[2]:
        _foreign(g3)
    else:
        st.dataframe(g1, hide_index=True, width="stretch")
        st.caption("식약처 의약품 특허목록(제품특허). '조건별' 탭과 같은 자료 + KIPRIS로 다시 찾았는지")

    st.divider()
    d1, d2, _ = st.columns([1, 1, 3])
    pp = _ppt(ing, made)
    if pp:
        d1.download_button("📊 PPT 내려받기", pp, file_name=f"특허_{ing}.pptx", key="pe_dl_ppt")
    d2.download_button("📄 엑셀(근거 포함)", raw, file_name=f"특허_{ing}.xlsx", key="pe_dl_xlsx")
    with st.expander("판정 규칙"):
        st.markdown("- **유형 | 적응증 | 핵심 조건**: 청구항 1항을 정해진 순서(물질 → 염·결정형 → 제법 → 제형 → 복합제 → 용도-병용 → 용도-환자군 → "
                    "용도-용량 → 용도-투여법 → 용도-적응증)로 보고 처음 맞는 것 하나. 모르면 '(청구항 확인)'\n"
                    "- **핵심**: 성분명·화학명이 명칭·초록·청구항에 / 그린리스트 특허의 분할·패밀리 / 미국 Orange Book 특허와 같은 패밀리\n"
                    "- **확인 필요**: 같은 출원인 + 명칭에 계열·적응증 낱말, 또는 다른 회사 특허의 종속 청구항에만 성분명 (살아있는 것만)\n"
                    "- **국내 미등록**: 미국 등재 특허의 한국 패밀리가 없음 → 우선일+31개월이 지났으면 확정. 같은 우선권의 한국 출원이 있으면 '한국에 같은 우선권 출원 있음'\n"
                    "- 만료는 등록 특허의 출원일(국제출원일)+20년 추정이며 존속기간 연장은 반영하지 않음")


def _unlisted(tl):
    st.caption("식약처 그린리스트(제품특허)에 **없는** 한국 특허 · 공개(심사 중)도 포함 · 근거가 있는 것만")
    f = st.columns([3, 3, 2])
    stt = f[0].multiselect("상태", ["등록", "심사 중", "끝난 출원"], default=["등록", "심사 중"], key="pe_st")
    tys = [t for t in TYPE_ORDER if t in set(tl["형식 유형"])]
    typ = f[1].multiselect("유형", tys, default=tys, key="pe_ty")
    chk = f[2].toggle("확인 필요 포함", value=False, key="pe_chk", help="같은 출원인·계열이지만 성분과의 관련이 확실하지 않은 특허")
    un = tl[tl["그린리스트"] != "예"].copy()
    un["상태 "] = un["상태"].map(lambda s: "등록" if s == "등록" else "심사 중" if s == "공개" else "끝난 출원")
    un = un[un["상태 "].isin(stt) & un["형식 유형"].isin(typ) & (chk | (un["묶음"] != "확인 필요"))]
    show = pd.DataFrame({
        "출원번호": un["출원번호"].map(_kipris_url), "상태": un["상태 "], "유형": un["형식 유형"], "적응증": un["적응증"],
        "핵심 조건": un["핵심 조건"], "만료(추정)": un["만료(그린리스트 또는 추정)"].dt.strftime("%Y-%m-%d").fillna("—"),
        "출원인": un["출원인"].str.split("|").str[0], "판정": un["묶음"].map(lambda x: "확인 필요" if x == "확인 필요" else "핵심"),
        "근거": un["증거"].where(un["증거"] != "", un["찾은 방법"])})
    show["_o"] = show["유형"].map(lambda t: TYPE_ORDER.index(t) if t in TYPE_ORDER else 99)
    show = show.sort_values(["_o", "출원번호"]).drop(columns="_o")
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"출원번호": st.column_config.LinkColumn("출원번호", display_text=r"#(.+)$", help="누르면 KIPRIS 특허 화면이 새 창으로 열립니다"),
                                "근거": st.column_config.TextColumn(width="medium")})
    st.caption(f"{len(show)}건 · 만료는 출원일+20년 추정 (존속기간 연장 미반영)")
    if len(un):
        pick = st.selectbox("청구항 1항 보기", list(un["출원번호"] + " · " + un["형식 유형"] + " | " + un["핵심 조건"]), key="pe_pick")
        r = un[un["출원번호"] == pick.split(" · ")[0]].iloc[0]
        st.markdown(f"**{r['발명의 명칭']}** — {r['출원인'].split('|')[0]}")
        st.text(r["청구항1"])


_CSS = """<style>
.tlw{position:relative;margin:6px 0 4px}
.tla{display:flex;position:relative;height:18px;font-size:12px;color:#888}
.tla span{position:absolute;transform:translateX(-50%)}
.tlr{padding:7px 0 6px;border-top:1px solid #eee}
.tlr.div{border-top:0;padding-top:0}
.tlr.div .tlt{padding-left:14px}
.tlt{font-size:14px;line-height:1.35;color:inherit}
.tlt .s{opacity:.65;font-size:13px}
.tlt .bar{opacity:.35;padding:0 2px}
.tlt a{color:#2f6df6;text-decoration:none}
.tlk{position:relative;height:14px;margin-top:4px;background:rgba(127,127,127,.12);border-radius:2px}
.tlb{position:absolute;top:0;height:14px;border-radius:2px}
.tlv{position:absolute;top:-3px;bottom:-3px;width:0;z-index:2;pointer-events:none}
.st-reg{color:#2e7d32;font-weight:600}.st-wait{color:#b08400;font-weight:600}.st-end{color:#c62828}
.tlev{position:absolute;top:2px;width:10px;height:10px;background:currentColor;transform:translateX(-50%) rotate(45deg)}
.tlg{font-size:15px;font-weight:700;margin:16px 0 2px}
</style>"""


def _esc(x):
    return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&#39;").replace('"', "&quot;")


def _timeline(tl, ev, sub_exp, today):
    present = [c for c in GROUPS if c in set(tl["계열 묶음"])]
    if not present:
        st.info("그릴 특허가 없습니다.")
        return
    opts = present + ["전체"]
    cnt = tl["계열 묶음"].value_counts()
    cat = st.radio("묶음", opts, horizontal=True, key="pe_cat", index=opts.index("용도") if "용도" in opts else 0,
                   format_func=lambda c: f"전체 ({len(tl)})" if c == "전체" else f"{GROUPS[c]} ({int(cnt.get(c, 0))})")
    cats = present if cat == "전체" else [cat]
    dmin = tl["출원일"].min()
    x0 = min([dmin if pd.notna(dmin) else today] + [d for d, _ in ev]) - pd.DateOffset(years=1)
    emax = tl["만료(그린리스트 또는 추정)"].max()
    x1 = max(emax if pd.notna(emax) else today, today + pd.DateOffset(years=4)) + pd.DateOffset(years=1)
    span = max((x1 - x0).days, 1)
    pc = lambda d: f"{max(0.0, min(100.0, (d - x0).days / span * 100)):.2f}%"

    def end_of(r):
        kids = tl[tl["원출원"] == re.sub(r"\D", "", r["출원번호"])]
        e = kids["출원일"].max() if len(kids) else pd.NaT
        return e if pd.notna(e) else min(r["출원일"] + pd.DateOffset(years=3), today)

    step = 4 if span > 365 * 24 else 2
    ticks = "".join(f"<span style='left:{pc(pd.Timestamp(f'{y}-01-01'))}'>{y}</span>" for y in range(x0.year + 1, x1.year, step))
    vl = f"<div class='tlv' style='left:{pc(today)};border-left:2px dotted #2f6df6'></div>"
    if pd.notna(sub_exp):
        vl += f"<div class='tlv' style='left:{pc(sub_exp)};border-left:2px dashed #888'></div>"
    h = [_CSS, "<div class='tlw'>", f"<div class='tla'>{ticks}</div>"]
    if ev:
        h.append("<div class='tlr'><div class='tlt'><b>제품 허가</b> <span class='s'>" + " · ".join(f"{_esc(s)} {t:%Y.%m.%d}" for t, s in ev)
                 + "</span></div><div class='tlk'>" + vl + "".join(f"<span class='tlev' style='left:{pc(t)}'></span>" for t, _ in ev) + "</div></div>")
    d = tl[tl["계열 묶음"].isin(cats)]
    for g in [c for c in GROUPS if c in cats]:
        dc = d[d["계열 묶음"] == g]
        if dc.empty:
            continue
        if len(cats) > 1:
            h.append(f"<div class='tlg'>{GROUPS[g]} · {dc['계열'].nunique()}계열 {len(dc)}건</div>")
        for k in dc.groupby("계열")["출원일"].min().sort_values().index:
            fam = dc[dc["계열"] == k].sort_values("출원일")
            for i, (_, r) in enumerate(fam.iterrows()):
                a, st_ = r["출원일"], r["상태"]
                if pd.isna(a):
                    continue
                who = _esc(r["출원인"].split("|")[0].split(" ")[0])
                if st_ == "등록":
                    rg, ex = r["등록일"], r["만료(그린리스트 또는 추정)"]
                    rg = rg if pd.notna(rg) else a
                    bars = (f"<div class='tlb' style='left:{pc(a)};width:calc({pc(rg)} - {pc(a)});background:#e0a800;opacity:.3'></div>"
                            f"<div class='tlb' style='left:{pc(rg)};width:calc({pc(ex)} - {pc(rg)});background:#2e7d32'></div>") if pd.notna(ex) else ""
                    stt = f"<span class='st-reg'>등록 {rg:%Y.%m}" + (f" → {ex:%Y.%m.%d} 만료" if pd.notna(ex) else "") + "</span>"
                elif st_ == "공개":
                    bars = f"<div class='tlb' style='left:{pc(a)};width:calc({pc(today)} - {pc(a)});background:#e0a800'></div>"
                    stt = "<span class='st-wait'>▶ 심사 중</span>"
                else:
                    e = end_of(r)
                    bars = f"<div class='tlb' style='left:{pc(a)};width:calc({pc(e)} - {pc(a)});background:#b0b0b0'></div>"
                    stt = f"<span class='st-end'>✕ {_esc(st_)}</span>"
                gl_ = " · ★그린리스트" if r["그린리스트"] == "예" else ""
                lab = f"<b>{_esc(r['형식 유형'])}</b> <span class='bar'>|</span> {_esc(r['적응증'])} <span class='bar'>|</span> {_esc(r['핵심 조건'])}"
                link = f"<a href='{_kipris_url(r['출원번호']).split('#')[0]}' target='_blank' rel='noopener'>{_esc(r['출원번호'])}</a>"
                tip = _esc(r["청구항1"][:300])
                if i == 0:
                    t = f"{lab} &nbsp;{stt}<br><span class='s'>{who} · {link} · 출원 {a:%Y.%m}{gl_}</span>"
                    h.append(f"<div class='tlr' title='{tip}'><div class='tlt'>{t}</div><div class='tlk'>{vl}{bars}</div></div>")
                else:
                    t = f"<span class='s'>└ 분할</span> {lab} &nbsp;{stt}<br><span class='s' style='padding-left:14px'>{link} · 출원 {a:%Y.%m}</span>"
                    h.append(f"<div class='tlr div' title='{tip}'><div class='tlt'>{t}</div><div class='tlk'>{vl}{bars}</div></div>")
    h.append(f"<div class='tla'>{ticks}</div></div>")
    st.markdown("".join(h), unsafe_allow_html=True)
    st.markdown("<span style='color:#2e7d32'>■</span> 등록·유효 &nbsp; <span style='color:#e0a800'>■</span> 심사 중 &nbsp; "
                "<span style='color:#b0b0b0'>■</span> 끝난 출원 &nbsp; <span style='color:#2f6df6'>┆</span> 오늘 &nbsp; "
                + (f"┆ 물질특허 만료 {sub_exp:%Y.%m.%d}" if pd.notna(sub_exp) else "") + " &nbsp;· 줄에 마우스를 올리면 청구항 1항", unsafe_allow_html=True)
    st.caption("1차본 · 끝난 출원의 날짜(거절·취하)는 대략(분할출원일 또는 출원+3년) — 2차본에서 행정처리 이력으로 채움")


def _foreign(g3):
    st.caption("미국 Orange Book에 올라 있는 특허마다 한국에 같은 특허(패밀리)가 있는지 · 구글 특허로 확인")
    if g3.empty or "판단" not in g3.columns:
        st.info("미국 Orange Book에 등재된 특허가 없습니다.")
        return
    fr = g3.copy()
    fr["판단"] = fr["판단"].fillna("").astype(str)
    fr["미국 특허"] = fr["미국 특허"].astype(str).map(lambda n: f"https://patents.google.com/patent/US{n}/en#{n}")
    fr["_o"] = fr["판단"].map(lambda s: 0 if "출원 가능" in s else 1 if "미등록" in s else 3 if "있음" in s else 2)
    if st.toggle("한국에 없는 것만", value=True, key="pe_only"):
        fr = fr[fr["_o"] < 3]
    cols = [c for c in ["판단", "미국 특허", "미국 만료", "물질(DS)", "제품(DP)", "용도코드", "제목", "권리자", "우선일", "한국 대응"] if c in fr.columns]
    st.dataframe(fr.sort_values(["_o"])[cols], hide_index=True, width="stretch",
                 column_config={"미국 특허": st.column_config.LinkColumn("미국 특허", display_text=r"#(.+)$", help="누르면 구글 특허가 새 창으로 열립니다"),
                                "제목": st.column_config.TextColumn(width="large")})
    st.caption(f"{len(fr)}건 · 우선일 + 31개월이 지나면 한국에 새로 낼 수 없음 → '국내 미등록 확정'. 안 지났으면 '아직 출원 가능'(주의)")
