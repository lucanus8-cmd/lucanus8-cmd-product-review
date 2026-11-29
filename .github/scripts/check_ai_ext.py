"""v2 AI 분석 외부 도구(ClinicalTrials.gov·PubMed·Open Targets·FDA·EMA)가 실제로 답을 받는지 — 공개 자료만."""
import json, sys, time
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
from core import ai_ext_tools as ext
bad = 0
for n, a in [("fda_info", {"ingredient": "mirabegron"}), ("ema_info", {"ingredient": "edoxaban"}),
             ("ctgov_trials", {"drug": "mirabegron", "condition": "overactive bladder"}),
             ("ctgov_trials", {"drug": "edoxaban"}),
             ("pubmed_papers", {"query": "edoxaban", "rct_only": True}),
             ("pubmed_papers", {"query": "mirabegron overactive bladder"}),
             ("open_targets", {"drug": "mirabegron"}), ("open_targets", {"drug": "metformin"}),
             ("fda_info", {"ingredient": "없는성분xyz"})]:
    t = time.time()
    r = ext.call(n, a)
    s = json.dumps(r, ensure_ascii=False, default=str)
    err = "오류" in r
    bad += err
    print(f"{'❌' if err else '✅'} {n} {a} {time.time() - t:.1f}s {len(s)}자")
    print("   ", s[:700])
print("실패", bad)
sys.exit(1 if bad else 0)
