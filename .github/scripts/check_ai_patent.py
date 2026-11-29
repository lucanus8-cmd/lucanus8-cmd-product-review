"""v2 AI 특허·통지·우판권·재심사·진입 시점 도구를 실제 자료로 돌려 본다 (공개 자료만, 사이트에 쓰지 않음)."""
import json, resource, sys, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import ai_patent as P
from core import ai_tools_v2 as at


def rss():
    for ln in open("/proc/self/status"):
        if ln.startswith("VmRSS"):
            return int(ln.split()[1]) / 1024


ING = ["유파다시티닙", "테고프라잔", "엠파글리플로진", "에독사반", "아픽사반", "미라베그론", "다파글리플로진", "토파시티닙"]
rj = P._rejdge()
print(f"재심사 자료 {len(rj):,}줄 · 칸: {list(rj.columns)[:14]}")
r0 = rss(); bad = 0; ts = []
for ing in ING:
    for name in ("patent_detail", "patent_link", "pms_info", "entry_timing"):
        t = time.time()
        res = P.call(name, {"ingredient": ing})
        ts.append(time.time() - t)
        s = json.dumps(res, ensure_ascii=False, default=str)
        err = "오류" in s[:200] and name != "patent_link"
        bad += err
        print(f"{'❌' if err else '·'} {ing} {name} {ts[-1]:.2f}s {len(s):,}자")
        if name == "entry_timing":
            print("   " + json.dumps(res.get("결과"), ensure_ascii=False, default=str)[:900])
        elif name == "patent_detail":
            rr = res.get("결과")
            if isinstance(rr, dict):
                print("   유형별 만료:", rr["존속 중 등재특허 최종 만료(유형별)"], "· 특허", rr["특허 수"], "· 존속", rr["존속 중"])
                old = at.patent_expiry(ing)
                print("   (기존 patent_expiry)", json.dumps(old.get("결과"), ensure_ascii=False, default=str)[:300])
                for p in rr["특허 목록(등재·존속·만료 늦은 순)"][:4]:
                    print("     ", p["특허번호"], p["유형(원문)"], "→", p["유형"], p["만료일"], p["등재 구분"], p["특허권자"][:20])
            else:
                print("   ", s[:200])
        elif name == "patent_link":
            nt, pr = res.get("통지의약품", {}), res.get("우판권", {})
            print(f"   통지 {nt.get('건수')} (단일 {nt.get('단일제')}) · 우판 품목 {pr.get('품목 수')} 진행·예정 {pr.get('진행 중·예정 품목')} {pr.get('오류', '')}")
            for g in pr.get("묶음(성분·함량·제형·기간)", [])[:2]:
                print("     우판", g["함량"], g["판매금지 기간"], g["상태"], g["품목 수"], g["업체(허가 자료로 이은 것)"][:5])
        else:
            print("   " + s[:300])
print(f"메모리 {r0:.0f} → {rss():.0f} MB (+{rss() - r0:.0f}) · 최고 {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
print(f"한 번 부르는 시간 평균 {sum(ts) / len(ts):.2f}초 · 최대 {max(ts):.2f}초")
print(f"오류 {bad}")
sys.exit(1 if bad else 0)
