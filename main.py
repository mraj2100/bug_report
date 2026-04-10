"""
main.py — BugWatch Multi-Agent Bug Analysis System (LangGraph)
PurpleMerit Technologies — AI/ML Engineer Assessment 2

Orchestrates 5 agents + orchestrator to analyze a bug report,
reproduce the issue, and produce a structured root-cause + patch plan.

Usage:
    python main.py
    python main.py --output-dir ./output
    python main.py --bug-report ./data/bug_report.md --log ./data/logs/app.log
"""

import json
import os
import sys
import argparse
import time
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

if not os.environ.get("OPENAI_API_KEY"):
    print("ERROR: OPENAI_API_KEY environment variable not set.")
    sys.exit(1)

from langgraph.graph import StateGraph, END

sys.path.insert(0, str(Path(__file__).parent))

from agents.state import BugWatchState
from agents.agents_main import (
    triage_agent_node,
    log_analyst_node,
    reproduction_agent_node,
    fix_planner_node,
    reviewer_agent_node,
    orchestrator_node,
)

DATA_DIR   = Path(__file__).parent / "data"
OUTPUT_DIR = Path(__file__).parent / "output"
REPO_DIR   = DATA_DIR / "repo"


def load_inputs(bug_report_path: Path, log_path: Path) -> dict:
    print("\n📂  Loading input artifacts...")

    with open(bug_report_path) as f:
        bug_report = f.read()

    with open(log_path) as f:
        log_content = f.read()

    # Load all repo source files
    repo_files = {}
    for filepath in REPO_DIR.rglob("*.py"):
        with open(filepath) as f:
            repo_files[str(filepath.relative_to(REPO_DIR))] = f.read()

    print(f"  ✓  Bug report loaded: {len(bug_report)} chars")
    print(f"  ✓  Log file loaded:   {len(log_content.splitlines())} lines")
    print(f"  ✓  Repo files loaded: {list(repo_files.keys())}")

    return {
        "bug_report":   bug_report,
        "log_content":  log_content,
        "repo_files":   repo_files,
        # Initialize all optional fields to None
        "triage_result":  None,
        "log_analysis":   None,
        "repro_result":   None,
        "fix_plan":       None,
        "review_result":  None,
        "final_output":   None,
        "trace_log": [
            f"[{time.strftime('%H:%M:%S')}] BUGWATCH INITIATED — Analyzing: {bug_report_path.name}"
        ],
    }


def build_graph() -> StateGraph:
    """
    Build the LangGraph pipeline.

    Flow:
      triage_agent
          ↓
      log_analyst
          ↓
      reproduction_agent
          ↓
      fix_planner
          ↓
      reviewer_agent
          ↓
      orchestrator → END
    """
    graph = StateGraph(BugWatchState)

    graph.add_node("triage",       triage_agent_node)
    graph.add_node("log_analyst",  log_analyst_node)
    graph.add_node("reproduction", reproduction_agent_node)
    graph.add_node("fix_planner",  fix_planner_node)
    graph.add_node("reviewer",     reviewer_agent_node)
    graph.add_node("orchestrator", orchestrator_node)

    graph.set_entry_point("triage")
    graph.add_edge("triage",       "log_analyst")
    graph.add_edge("log_analyst",  "reproduction")
    graph.add_edge("reproduction", "fix_planner")
    graph.add_edge("fix_planner",  "reviewer")
    graph.add_edge("reviewer",     "orchestrator")
    graph.add_edge("orchestrator", END)

    return graph.compile()


def save_outputs(state: dict, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")

    # ✅ Define BOTH paths first
    output_path = output_dir / f"bugwatch_output_{ts}.json"
    trace_path  = output_dir / f"trace_log_{ts}.txt"

    # ✅ Write JSON output
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(state.get("final_output", {}), f, indent=2)

    # ✅ Write trace log
    with open(trace_path, "w", encoding="utf-8") as f:
        f.write("=== BUGWATCH TRACE LOG ===\n")
        f.write(f"Run: {ts}\n\n")
        f.write("--- AGENT STEPS ---\n")

        for line in state.get("trace_log", []):
            f.write(line + "\n")

        f.write("\n--- TRIAGE RESULT ---\n")
        f.write(json.dumps(state.get("triage_result", {}), indent=2))

        f.write("\n\n--- LOG ANALYSIS ---\n")
        f.write(json.dumps(state.get("log_analysis", {}), indent=2))

        f.write("\n\n--- REPRO RESULT ---\n")
        f.write(json.dumps(state.get("repro_result", {}), indent=2))

        f.write("\n\n--- FIX PLAN ---\n")
        f.write(json.dumps(state.get("fix_plan", {}), indent=2))

        f.write("\n\n--- REVIEWER ---\n")
        f.write(json.dumps(state.get("review_result", {}), indent=2))

    return output_path, trace_path


def print_summary(final: dict) -> None:
    print("\n" + "=" * 65)
    print("  🐛  BUGWATCH — ANALYSIS COMPLETE")
    print("=" * 65)

    print(f"\n  Bug ID   : {final.get('bug_id', 'N/A')}")
    print(f"  Title    : {final.get('title', 'N/A')}")
    print(f"  Severity : {final.get('bug_summary', {}).get('severity', 'N/A')}")
    print(f"  Confidence: {final.get('overall_confidence', 'N/A')}")

    repro = final.get("reproduction", {})
    b1 = "✅" if repro.get("reproduced_bug1_pagination") else "❌"
    b2 = "✅" if repro.get("reproduced_bug2_report") else "❌"
    print(f"\n  Reproduced BUG 1 (pagination)   : {b1}")
    print(f"  Reproduced BUG 2 (type mismatch): {b2}")
    pytest_r = repro.get("pytest_results", {})
    print(f"  Pytest: {pytest_r.get('passed', 0)} passed, {pytest_r.get('failed', 0)} failed")

    print(f"\n  Repro command: python {repro.get('repro_script_path', 'N/A')}")

    print("\n  ROOT CAUSES:")
    for rc in final.get("root_cause_hypotheses", []):
        icon = {"High": "🔴", "Medium": "🟠", "Low": "🟡"}.get(rc.get("confidence", ""), "⚪")
        print(f"    {icon} [{rc.get('confidence')}] {rc.get('title', '')}")
        print(f"       → {rc.get('affected_function', '')} in {rc.get('affected_file', '')}")

    print("\n  PATCH PLAN:")
    for patch in final.get("patch_plan", []):
        print(f"    📝 {patch.get('title', '')}")
        print(f"       Before: {patch.get('current_code', '')}")
        print(f"       After : {patch.get('fixed_code', '')}")

    review = final.get("critic_review", {})
    approval = review.get("overall_approval", "")
    a_icon = {"Approved": "✅", "ApprovedWithConditions": "⚠️", "NeedsRevision": "❌"}.get(approval, "❓")
    print(f"\n  Critic Review: {a_icon} {approval}")
    print(f"  → {review.get('approval_notes', '')}")

    print("\n" + "=" * 65)


def main(
    output_dir: Path = OUTPUT_DIR,
    bug_report_path: Path = DATA_DIR / "bug_report.md",
    log_path: Path = DATA_DIR / "logs" / "app.log",
):
    print("\n" + "=" * 65)
    print("  🔍  BUGWATCH — Multi-Agent Bug Analysis System")
    print("  📋  Bug: BUG-2347 — PurpleMerit Analytics API v2.3.1")
    print("=" * 65)

    # 1. Load all inputs
    initial_state = load_inputs(bug_report_path, log_path)

    # 2. Build graph
    print("\n🔧  Building LangGraph agent pipeline...")
    print("  Pipeline: Triage → LogAnalyst → Reproduction → FixPlanner → Reviewer → Orchestrator")
    app = build_graph()

    # 3. Run
    print("\n🚀  Running BugWatch agents...\n")
    start = time.time()
    final_state = app.invoke(initial_state)
    elapsed = round(time.time() - start, 1)
    print(f"\n⏱️   Total runtime: {elapsed}s")

    # 4. Print summary
    final_output = final_state.get("final_output", {})
    print_summary(final_output)

    # 5. Save outputs
    output_path, trace_path = save_outputs(final_state, output_dir)
    print(f"\n💾  Structured output: {output_path}")
    print(f"📜  Trace log:         {trace_path}")

    # 6. Show repro script location
    repro_path = final_state.get("repro_result", {}).get("repro_script_path", "")
    if repro_path:
        print(f"🔬  Repro script:      {repro_path}")
        print(f"    Run with:          python {repro_path}\n")

    return final_state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BugWatch Multi-Agent Bug Analysis")
    parser.add_argument("--output-dir",   type=Path, default=OUTPUT_DIR)
    parser.add_argument("--bug-report",   type=Path, default=DATA_DIR / "bug_report.md")
    parser.add_argument("--log",          type=Path, default=DATA_DIR / "logs" / "app.log")
    args = parser.parse_args()

    main(
        output_dir=args.output_dir,
        bug_report_path=args.bug_report,
        log_path=args.log,
    )
