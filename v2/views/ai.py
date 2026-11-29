"""AI 분석 (v2) — C 방식: AI 가 사이트 검색 도구를 골라 쓰며 대화로 답한다.

AI(Gemini 또는 Claude)는 사이트 표를 보지 못한다. 질문을 받으면 '이 도구를 이 값으로 불러 달라'고 요청하고,
사이트가 DuckDB 로 필요한 줄만 찾아 작은 결과를 돌려준다. 매출은 요약 숫자만 보낸다.
'사이트 + 외부 공식 자료'를 고르면 ClinicalTrials.gov·PubMed·Open Targets·FDA·EMA 도구도 쥐여 준다
(밖으로는 약·질환 이름만 나간다).
"""
import json
import time

import streamlit as st

import gemini_ai
from core import ai_clin as clin
from core import ai_patent as apt
from core import ai_ext_tools as ext
from core import ai_tools_v2 as at

st.subheader("🤖 AI 분석 — 대화형 (사이트 자료를 직접 찾아보며 답함)")

SYSTEM = (
    "너는 국내 제약회사의 제품 검토(제네릭·개량신약 개발) 보조다. 한국어로 답한다.\n"
    "- 사실(품목 수·특허 만료일·약가·매출·DMF·임상·효능)은 반드시 도구로 찾은 사이트 자료로만 말한다. "
    "기억이나 추측으로 숫자를 만들지 않는다. 자료에 없으면 '사이트 자료에 없음'이라고 한다.\n"
    "- 성분·제품 이름이 애매하면 먼저 find_ingredient 로 확인한다. 제품명이 복합제면 성분을 나눠서 본다.\n"
    "- 필요한 도구를 여러 번, 여러 개 불러도 된다. 비교 질문은 성분마다 불러서 비교한다.\n"
    "- 숫자 뒤에는 [출처]를 붙인다(예: [식약처 특허], [IQVIA 요약]).\n"
    "- 일반 지식(기전·임상적 의미 등)을 보탤 때는 '(일반 지식)'이라고 따로 표시한다.\n"
    "- 표로 정리하면 좋은 내용은 마크다운 표로 쓴다. 끝에 한두 줄로 결론(개발 관점 시사점)을 쓴다.\n"
    "- 도구를 부르기 전에 '찾아보겠습니다' 같은 글은 쓰지 말고 바로 부른다.\n"
    "- 필요한 도구는 한 번에 같이 부른다. 같은 도구를 같은 값으로 다시 부르지 않는다.\n"
    "- 질환·적응증·개발코드·개발사·기간으로 임상을 찾을 때는 clinical_search 를 쓴다(clinical_summary 는 성분 하나 요약).\n"
    "- 도구로 할 수 없는 것은 억지로 찾지 말고, 사이트의 어느 화면에서 볼 수 있는지 안내한다." + "\n"
    "- 특허는 유형을 구분해 말한다: 물질특허(성분 자체, 회피 어려움)와 물질형태 특허(염·수화물·결정형 — 다른 염·형태로 회피 가능할 수 있음), "
    "용도특허(그 적응증만)를 섞지 않는다. 특허 목록·유형은 patent_detail.\n"
    "- 제네릭 진입 시점은 직접 계산하지 말고 entry_timing 으로 구한다(물질특허·재심사·우판권 기간을 규칙대로 계산). "
    "결과에 붙은 규칙이 초안이라는 점과 근거 날짜를 함께 적는다. "
    "결과에 '실제 첫 제네릭 판매(우판권 시작)'·'계산과 실제가 다름'이 있으면 실제 날짜를 앞세우고 계산과 다른 까닭을 적는다. 통지·우판권은 patent_link, 재심사는 pms_info."
)
SYS_SITE = "\n- 이번 대화는 '사이트 자료만'이다. 해외 허가·논문·해외 임상은 도구가 없으니 말하려면 '(일반 지식)'으로 표시한다."
SYS_EXT = ("\n- 외부 공식 자료 도구(ctgov_trials·pubmed_papers·open_targets·fda_info·ema_info)도 쓸 수 있다. "
           "이 도구에는 영문 성분명(INN)·영문 질환명으로 부른다. 해외 허가·해외 임상·논문·표적 질문에 쓴다.\n"
           "- 외부 자료에서 온 내용 뒤에는 [외부: ClinicalTrials.gov]·[외부: PubMed]·[외부: Open Targets]·[외부: FDA]·[외부: EMA] 로 표시한다. "
           "사이트 자료와 외부 자료가 다르면 둘 다 적는다.")
REVIEW = ("다음 성분/제품의 '제품 검토서'를 마크다운 표(항목 | 내용)로 만들어 줘: {t}\n"
          "항목 순서: 제품명(오리지널) | 허가 현황(품목·업체 수, 최초 허가) | 약가(급여 품목, 상한금액, 첫 등재) | "
          "주성분 | 효능·효과(사이트 효능 자료로 질병명 검색이 가능하면 활용) | 관련 특허(물질·염형태·용도 만료) | "
          "임상시험 현황(식약처 승인, 최근 24개월) | 매출(IQVIA 최근 5개년, 억원·CAGR) | DMF 등록 업체 | 종합 의견.\n"
          "도구로 찾은 자료만 쓰고, 없는 항목은 '사이트 자료에 없음'.")
# Claude 모델 · 가격(100만 토큰당 달러: 입력, 출력, 캐시 읽기 배율)
CLAUDE = {"Haiku 5.5 (빠름·저렴)": ("claude-haiku-5-5", 0.10, 0.50, 0.10),
          "Sonnet 5.5 (균형)": ("claude-sonnet-5-5", 2.0, 10.0, 0.05),
          "Opus 5.5 (가장 깊게)": ("claude-opus-5-5", 4.0, 20.0, 0.05)}
REVIEW_MODEL = "Sonnet 5.5 (균형)"
WON = 1400            # 1달러 원화 환산(대략)
EXAMPLES = ["과민성 방광 약 중에 특허가 곧 끝나고 시장이 큰 성분은?",
            "에독사반 제네릭은 언제 나왔고 원료(DMF) 등록사는 어디야?",
            "로수바스타틴이랑 아토르바스타틴 매출·약가 비교해줘"]


def _secret(k):
    try:
        v = st.secrets.get(k, None)
    except Exception:
        v = None
    return str(v).strip() if v else ""


HAS_G, HAS_C = gemini_ai.available(), bool(_secret("ANTHROPIC_API_KEY"))
if not (HAS_G or HAS_C):
    st.info("AI 키가 없습니다. Streamlit Secrets 에 `ANTHROPIC_API_KEY`(Claude) 또는 `GEMINI_API_KEY` 를 넣으면 켜집니다.")
    st.stop()

ss_ = st.session_state
ss_.setdefault("ai_chat", [])          # [{"role": "user"|"model", "text": str, "tools": [...], "meta": str}]

# ── 고르기: AI · 모델 · 자료 범위 ────────────────────────────────────────────
_c_default = next((k for k, v in CLAUDE.items() if v[0] == _secret("CLAUDE_MODEL")), list(CLAUDE)[0])
sel = st.columns([1.1, 1.4, 1.6])
prov = sel[0].radio("AI", ["Claude", "Gemini"], index=0 if HAS_C else 1, horizontal=True, key="ai_prov")
if prov == "Claude":
    cname = sel[1].selectbox("Claude 모델", list(CLAUDE), index=list(CLAUDE).index(_c_default), key="ai_cmodel",
                             help="Haiku: 질문 하나에 보통 1~3원 · Sonnet: 20~60원 · Opus: 40~120원 (도구를 많이 부를수록 늘어남). "
                                  "'검토서 만들기'는 Sonnet 으로 자동.")
else:
    cname = None
    sel[1].caption(f"Gemini 모델: {gemini_ai.model_name()}  \n무료 키는 분당·하루 질문 수가 묶여 있습니다")
scope = sel[2].radio("자료 범위", ["사이트 자료만", "사이트 + 외부 공식 자료"], horizontal=True, key="ai_scope",
                     help="외부: ClinicalTrials.gov · PubMed · Open Targets · FDA · EMA. 밖으로는 약·질환 이름(영문)만 나가고, "
                          "매출·약가 같은 사이트 숫자는 보내지 않습니다.")
use_ext = scope != "사이트 자료만"
TOOL_DEFS = at.TOOLS + clin.TOOLS + apt.TOOLS + (ext.TOOLS if use_ext else [])
SYS = SYSTEM + (SYS_EXT if use_ext else SYS_SITE)

if prov == "Claude" and not HAS_C:
    st.info("Claude 키가 없습니다. Streamlit Secrets 에 `ANTHROPIC_API_KEY` 를 넣으면 켜집니다.")
    st.stop()
if prov == "Gemini" and not HAS_G:
    st.info("Gemini 키가 없습니다. Streamlit Secrets 에 `GEMINI_API_KEY` 를 넣으면 켜집니다.")
    st.stop()

top = st.columns([3, 1])
top[0].caption(f"도구 {len(TOOL_DEFS)}개 (사이트: 허가·특허·약가·매출 요약·효능·후보 찾기·DMF·임상·임상 검색·특허 상세·통지·우판권·재심사·진입 시점"
               + (" / 외부: 임상 등록·논문·표적·FDA·EMA" if use_ext else "") + ") · 매출은 요약 숫자만 AI 에 보냅니다")
if top[1].button("🧹 대화 지우기", use_container_width=True):
    ss_["ai_chat"] = []
    st.rerun()

with st.expander("📋 제품 검토서 만들기 (양식)", expanded=False):
    rc = st.columns([3, 1])
    rt = rc[0].text_input("제품/성분", key="ai_rv_t", placeholder="예: 미라베그론 / 릭시아나", label_visibility="collapsed")
    if prov == "Claude":
        st.caption(f"검토서는 Claude {REVIEW_MODEL.split(' (')[0]} 로 만듭니다(더 꼼꼼함 · 1건 약 50~150원).")
    if rc[1].button("검토서 만들기", type="primary", use_container_width=True) and rt.strip():
        ss_["_ai_pending"] = REVIEW.format(t=rt.strip())
        ss_["_ai_pending_model"] = REVIEW_MODEL

if not ss_["ai_chat"]:
    st.markdown("**이렇게 물어보세요**")
    ex = st.columns(len(EXAMPLES))
    for i, q in enumerate(EXAMPLES):
        if ex[i].button(q, key=f"ai_ex{i}", use_container_width=True):
            ss_["_ai_pending"] = q


def _show_tools(tools):
    if not tools:
        return
    with st.expander(f"🔎 찾아본 자료 {len(tools)}건", expanded=False):
        for t in tools:
            tag = "🌐 외부" if t["name"] in ext.FUNCS else "사이트"
            st.markdown(f"- {tag} `{t['name']}` {json.dumps(t['args'], ensure_ascii=False)} · {t['ms']}ms")


for m in ss_["ai_chat"]:
    with st.chat_message("user" if m["role"] == "user" else "assistant"):
        st.markdown(m["text"])
        if m["role"] == "model":
            if m.get("meta"):
                st.caption(m["meta"])
            _show_tools(m.get("tools"))

q = st.chat_input("질문을 입력하세요 (이어서 물어봐도 앞 대화를 기억합니다)") or ss_.pop("_ai_pending", None)
q_model = ss_.pop("_ai_pending_model", None)

_TRANSIENT = ("UNAVAILABLE", "503", "overloaded", "DEADLINE", "INTERNAL", "500")


def _run_tool(name, args, used, status):
    status.update(label=f"찾는 중: {'🌐 ' if name in ext.FUNCS else ''}{name} {json.dumps(args, ensure_ascii=False)[:60]}")
    t0 = time.time()
    res = (ext.call(name, args) if name in ext.FUNCS else clin.call(name, args) if name in clin.FUNCS
           else apt.call(name, args) if name in apt.FUNCS else at.call(name, args))
    used.append({"name": name, "args": args, "ms": int((time.time() - t0) * 1000)})
    return json.loads(json.dumps(res, ensure_ascii=False, default=str))


def _ask_gemini(question, history):
    """Gemini 에 도구를 쥐여 주고 답을 받는다 → (ok, 답, 도구 목록, 모델, 비용)."""
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=gemini_ai.api_key())
    tools = [types.Tool(function_declarations=[types.FunctionDeclaration(**t) for t in TOOL_DEFS])]
    cfg = types.GenerateContentConfig(system_instruction=SYS, tools=tools)
    contents = [types.Content(role=h["role"], parts=[types.Part(text=h["text"])]) for h in history[-8:]]
    contents.append(types.Content(role="user", parts=[types.Part(text=question)]))
    used = []
    plan = [gemini_ai.model_name()] + [x for x in gemini_ai.FALLBACKS if x != gemini_ai.model_name()]
    status = st.status("자료를 찾아보는 중…", expanded=False)
    for model in plan:
        try:
            for _turn in range(10):
                r = None
                for i in range(3):
                    try:
                        r = client.models.generate_content(model=model, contents=contents, config=cfg)
                        break
                    except Exception as e:
                        if i < 2 and any(t in str(e) for t in _TRANSIENT):
                            time.sleep(2 * (i + 1)); continue
                        raise
                cand = r.candidates[0].content if r.candidates else None
                fcs = [p.function_call for p in ((cand.parts if cand else None) or []) if getattr(p, "function_call", None)]
                if not fcs:
                    status.update(label=f"찾아본 자료 {len(used)}건 · 답 완성", state="complete")
                    return True, (r.text or "(빈 응답)"), used, model, None
                contents.append(cand)
                parts = [types.Part.from_function_response(name=fc.name, response={"result": _run_tool(
                    fc.name, dict(fc.args or {}), used, status)}) for fc in fcs]
                contents.append(types.Content(role="user", parts=parts))
            status.update(label="도구를 너무 여러 번 불러 멈췄습니다", state="error")
            return False, "질문이 너무 넓어 도구를 10번 넘게 불렀습니다. 성분이나 조건을 좁혀 다시 물어봐 주세요.", used, model, None
        except Exception as e:
            last = str(e)
            if any(t in last for t in _TRANSIENT):
                continue                          # 붐비면 다음 모델로
            status.update(label="오류", state="error")
            if "RESOURCE_EXHAUSTED" in last or "429" in last:
                return False, "Gemini 사용 한도에 걸렸습니다(429). 무료 키는 분당·하루 질문 수가 묶여 있어요. 잠시 뒤 다시 물어봐 주세요.", used, model, None
            return False, f"Gemini 호출 오류: {last[:300]}", used, model, None
    status.update(label="Gemini 서버가 붐빕니다", state="error")
    return False, "Gemini 서버가 붐빕니다(503). 잠시 뒤 다시 물어봐 주세요.", used, "", None


def _cost(u, price):
    """사용량 → 달러. 캐시 쓰기는 입력값의 1.25배, 캐시 읽기는 모델별 배율."""
    _, pin, pout, rd = price
    return (u["in"] * pin + u["cw"] * pin * 1.25 + u["cr"] * pin * rd + u["out"] * pout) / 1e6


def _ask_claude(question, history, label):
    """Claude 에 도구를 쥐여 주고 답을 받는다(글자는 나오는 대로 화면에) → (ok, 답, 도구 목록, 모델, 비용)."""
    import anthropic
    price = CLAUDE[label]
    model = price[0]
    client = anthropic.Anthropic(api_key=_secret("ANTHROPIC_API_KEY"), max_retries=3)
    tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in TOOL_DEFS]
    system = [{"type": "text", "text": SYS, "cache_control": {"type": "ephemeral"}}]   # 도구 설명+지침을 재사용(싸게)
    msgs = [{"role": "user" if h["role"] == "user" else "assistant", "content": h["text"]} for h in history[-8:]]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    msgs.append({"role": "user", "content": question})
    used, u = [], {"in": 0, "out": 0, "cw": 0, "cr": 0}
    status = st.status("자료를 찾아보는 중…", expanded=False)
    ph = st.empty()
    texts = []
    try:
        for _turn in range(12):
            buf, last = "", 0.0
            with client.messages.stream(model=model, max_tokens=16000, system=system, tools=tools, messages=msgs,
                                        cache_control={"type": "ephemeral"}) as s:
                for t in s.text_stream:
                    buf += t
                    if time.time() - last > 0.15:
                        ph.markdown(buf + " ▌")
                        last = time.time()
                msg = s.get_final_message()
            us = msg.usage
            u["in"] += us.input_tokens or 0
            u["out"] += us.output_tokens or 0
            u["cw"] += getattr(us, "cache_creation_input_tokens", 0) or 0
            u["cr"] += getattr(us, "cache_read_input_tokens", 0) or 0
            txt = "".join(b.text for b in msg.content if b.type == "text").strip()
            if txt:
                texts.append(txt)
            if msg.stop_reason in ("tool_use", "pause_turn"):
                msgs.append({"role": "assistant", "content": msg.content})
                if msg.stop_reason == "pause_turn":
                    continue
                res = []
                for b in msg.content:
                    if b.type == "tool_use":
                        r = _run_tool(b.name, dict(b.input or {}), used, status)
                        res.append({"type": "tool_result", "tool_use_id": b.id,
                                    "content": json.dumps(r, ensure_ascii=False),
                                    **({"is_error": True} if isinstance(r, dict) and "오류" in r else {})})
                msgs.append({"role": "user", "content": res})
                ph.empty()
                continue
            ph.empty()
            if msg.stop_reason == "refusal":
                status.update(label="답을 거절함", state="error")
                return False, "Claude 가 이 질문에는 답하지 않았습니다. 표현을 바꿔 다시 물어봐 주세요.", used, model, _cost(u, price)
            status.update(label=f"찾아본 자료 {len(used)}건 · 답 완성", state="complete")
            ans = texts[-1] if texts else "(빈 응답)"
            if msg.stop_reason == "max_tokens":
                ans += "\n\n_(답이 길어 중간에 끊겼습니다. 범위를 좁혀 다시 물어봐 주세요.)_"
            return True, ans, used, model, _cost(u, price)
        ph.empty()
        status.update(label="도구를 너무 여러 번 불러 멈췄습니다", state="error")
        return False, "질문이 너무 넓어 도구를 12번 넘게 불렀습니다. 성분이나 조건을 좁혀 다시 물어봐 주세요.", used, model, _cost(u, price)
    except anthropic.AuthenticationError:
        msg = "Claude 키가 맞지 않습니다. Streamlit Secrets 의 `ANTHROPIC_API_KEY` 를 확인해 주세요."
    except anthropic.RateLimitError:
        msg = "Claude 사용 한도에 걸렸습니다(429). 잠시 뒤 다시 물어봐 주세요."
    except anthropic.APIStatusError as e:
        t = str(getattr(e, "message", "") or e)
        if "credit balance" in t.lower():
            msg = "Claude 크레딧이 부족합니다. Claude Console 의 결제(Billing)에서 잔액을 충전해 주세요."
        elif getattr(e, "status_code", 0) in (500, 529) or "overloaded" in t.lower():
            msg = "Claude 서버가 붐빕니다. 잠시 뒤 다시 물어봐 주세요."
        else:
            msg = f"Claude 호출 오류: {t[:300]}"
    except anthropic.APIConnectionError:
        msg = "Claude 서버에 연결하지 못했습니다. 잠시 뒤 다시 물어봐 주세요."
    ph.empty()
    status.update(label="오류", state="error")
    return False, msg, used, model, _cost(u, price)


def _meta(prov_name, model, secs, cost):
    s = f"{prov_name} · {model} · {secs:.1f}초"
    if cost is not None:
        s += f" · 비용 약 ${cost:.4f} (≈{cost * WON:,.0f}원)" if cost >= 0.0005 else f" · 비용 약 ${cost:.5f} (1원 미만)"
    else:
        s += " · 무료 키"
    return s + (" · 🌐 외부 자료 포함" if use_ext else " · 사이트 자료만")


if q:
    with st.chat_message("user"):
        st.markdown(q)
    with st.chat_message("assistant"):
        t0 = time.time()
        if prov == "Claude":
            label = q_model or cname
            ok, ans, used, model, cost = _ask_claude(q, ss_["ai_chat"], label)
            meta = _meta("Claude", label.split(" (")[0], time.time() - t0, cost)
        else:
            ok, ans, used, model, cost = _ask_gemini(q, ss_["ai_chat"])
            meta = _meta("Gemini", model or gemini_ai.model_name(), time.time() - t0, None)
        if ok:
            st.markdown(ans)
            if prov == "Gemini" and model and model != gemini_ai.model_name():
                st.caption(f"설정한 모델이 붐벼서 {model} 로 답했습니다.")
        else:
            st.warning(ans)
        st.caption(meta)
        _show_tools(used)
    if ok:
        ss_["ai_chat"] += [{"role": "user", "text": q}, {"role": "model", "text": ans, "tools": used, "meta": meta}]

if ss_["ai_chat"]:
    st.download_button("⬇️ 대화 저장(.md)", "\n\n".join(("**질문**: " if m["role"] == "user" else "")
                                                       + m["text"] + (f"\n\n_{m['meta']}_" if m.get("meta") else "")
                                                       for m in ss_["ai_chat"]),
                       file_name="AI분석_대화.md", mime="text/markdown", key="ai_dl")
