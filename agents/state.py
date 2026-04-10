"""
state.py — Shared LangGraph state for the BugWatch multi-agent system.
"""

from typing import TypedDict, Optional, Any


class BugWatchState(TypedDict):
    # ── Raw Inputs ──────────────────────────────────────────────
    bug_report: str               # Raw markdown bug report
    log_content: str              # Raw log file content
    repo_files: dict              # filename -> content of repo source files

    # ── Triage Agent Output ──────────────────────────────────────
    triage_result: Optional[dict]
    # {symptoms, expected_behavior, actual_behavior, environment,
    #  hypotheses (ranked), failure_surface, severity, reproduction_hints}

    # ── Log Analyst Agent Output ────────────────────────────────
    log_analysis: Optional[dict]
    # {stack_traces, error_frequency, key_anomalies, correlated_deploy,
    #  red_herrings_filtered, primary_evidence}

    # ── Reproduction Agent Output ────────────────────────────────
    repro_result: Optional[dict]
    # {repro_script_path, run_result, reproduced, failing_tests,
    #  repro_summary}

    # ── Fix Planner Agent Output ────────────────────────────────
    fix_plan: Optional[dict]
    # {root_cause_hypothesis, confidence, patch_approach,
    #  files_impacted, patch_code, validation_plan}

    # ── Reviewer/Critic Agent Output ────────────────────────────
    review_result: Optional[dict]
    # {weak_assumptions, edge_cases, safety_concerns, approval}

    # ── Final Structured Output ──────────────────────────────────
    final_output: Optional[dict]

    # ── Trace Log ────────────────────────────────────────────────
    trace_log: list[str]
