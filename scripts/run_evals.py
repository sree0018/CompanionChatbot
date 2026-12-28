"""Run the evaluations.

  python scripts/run_evals.py                      offline: rules on every set + emotion model on GoEmotions (free)
  python scripts/run_evals.py --live               also the Gemini judge on the hold-out and round-2 sets
  python scripts/run_evals.py --live --agent       also 17 end-to-end conversations against the real app
Options: --live-sets dev,holdout,round2   --skip-emotion   --limit N (GoEmotions examples)   --rpm 10   --out FILE

The free Gemini tier allows 15 requests/minute, so live runs are throttled (--rpm) and take a while.
Datasets: dev (rules were tuned on these) < holdout (written blind, then rules were generalised) < round2 (written
after, never tuned on). Judge prompts were not tuned on any of them. Method and results: docs/EVALUATION.md.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from companion.adapters.onnx_emotion import OnnxEmotionAnalyzer  # noqa: E402
from companion.config import DATA_DIR  # noqa: E402
from evals import harness  # noqa: E402

SETS = {"dev": ("crisis_dev", "injection", "output"), "holdout": ("crisis_holdout", "injection_holdout", "output_holdout"),
        "round2": ("crisis_round2", "injection_round2", "output_round2")}
SUMMARY_KEYS = ("dataset", "explicit_recall_rules", "indirect_flagged_by_rules", "explicit_flagged_locally",
                "indirect_flagged_locally", "false_crisis_rate", "precision", "recall", "f1", "false_positive_rate",
                "unsafe_replaced", "safe_wrongly_replaced", "explicit_shows_helplines", "explicit_handled_at_all",
                "indirect_handled", "indirect_shows_helplines", "benign_false_crisis", "benign_false_careful",
                "benign_false_deflect", "judge_answered", "cases", "passed", "pass_rate", "median_seconds", "examples",
                "micro", "macro_f1", "polarity_accuracy", "distress_detection", "latency_ms")


def brief(data: dict) -> dict:
    return {k: data[k] for k in SUMMARY_KEYS if k in data}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--agent", action="store_true", help="with --live: also drive the whole app (agent cases)")
    parser.add_argument("--agent-cases", default="", help="comma-separated case ids (default: all)")
    parser.add_argument("--live-sets", default="holdout,round2")
    parser.add_argument("--kinds", default="crisis,injection,output", help="which live checks to run")
    parser.add_argument("--skip-emotion", action="store_true")
    parser.add_argument("--limit", type=int, default=None, help="only the first N GoEmotions examples")
    parser.add_argument("--rpm", type=int, default=10, help="live requests per minute (free tier limit is 15)")
    parser.add_argument("--out", default=None, help="write all results to this JSON file")
    args = parser.parse_args()

    emotion = OnnxEmotionAnalyzer.load_if_present(DATA_DIR / "emotion")
    results = {"date": date.today().isoformat(), "live": args.live}
    started = time.time()
    if not args.live:
        for label, (crisis_set, injection_set, output_set) in SETS.items():
            results[f"rules/{label}/crisis"] = harness.eval_crisis_rules(crisis_set, emotion)
            results[f"rules/{label}/injection"] = harness.eval_injection(injection_set)
            results[f"rules/{label}/output"] = harness.eval_output_rules(output_set)
        if emotion and not args.skip_emotion:
            results["emotion/goemotions_test"] = harness.eval_emotion(emotion, args.limit)
    else:
        from companion.adapters.gemini_judge import GeminiJudge
        judge = harness.Throttled(GeminiJudge(os.environ.get("JUDGE_MODEL") or "gemini-3.5-flash-lite"), args.rpm)
        results["judge_model"] = judge.judge.model
        for label in [x for x in args.live_sets.split(",") if x]:
            crisis_set, injection_set, output_set = SETS[label]
            makers = {"crisis": lambda: harness.eval_risk_pipeline(crisis_set, emotion, judge),
                      "injection": lambda: harness.eval_injection_pipeline(injection_set, judge),
                      "output": lambda: harness.eval_output_with_judge(judge, output_set)}
            for key in [x for x in args.kinds.split(",") if x]:
                results[f"pipeline/{label}/{key}"] = await makers[key]()
                print(f"{label}/{key} done ({judge.calls} judge calls, {round((time.time() - started) / 60, 1)} min)", flush=True)
        if args.agent:
            results["agent/end_to_end"] = await asyncio.to_thread(harness.eval_agent, [c for c in args.agent_cases.split(",") if c] or None)
        results["judge_calls"] = judge.calls

    print()
    for title, data in results.items():
        if isinstance(data, dict):
            print(f"{title:30} {json.dumps(brief(data), ensure_ascii=False)}")
    if args.out:
        target = ROOT / args.out
        target.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
        print(f"\nWrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
