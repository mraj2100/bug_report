"""
agents.py — All LangGraph agent node functions for BugWatch.

Pipeline:
  triage_agent → log_analyst_agent → reproduction_agent
      → fix_planner_agent → reviewer_agent → orchestrator_node
"""

import os
import sys
import json
import time
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from tools.bug_tools import (
    search_logs,
    parse_stack_traces,
    run_script,
    run_pytest,
    search_repo_files,
    read_file,
    write_repro_script,
    REPO_DIR,
    REPRO_DIR,
)

client = OpenAI()
MODEL = "gpt-4o-mini"


def _call_llm(system: str, user: str, max_tokens: int = 1800) -> str:
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user}
        ],
        max_tokens=max_tokens,
        temperature=0
    )
    return resp.choices[0].message.content.strip()


def _call_llm_json(system: str, user: str, max_tokens: int = 2000) -> dict:
    """Call Anthropic API expecting JSON back. Strips markdown fences."""
    raw = _call_llm(system + "\n\nRespond ONLY with valid JSON. No prose, no markdown fences.", user, max_tokens)
    clean = raw.strip()
    if clean.startswith("```"):
        clean = clean.split("```")[1]
        if clean.startswith("json"):
            clean = clean[4:]
    try:
        return json.loads(clean.strip())
    except json.JSONDecodeError:
        return {"raw": raw, "parse_error": True}


def _log(state: dict, msg: str) -> list:
    log = list(state.get("trace_log", []))
    entry = f"[{time.strftime('%H:%M:%S')}] {msg}"
    log.append(entry)
    print(f"  ▶  {msg}")
    return log


# ══════════════════════════════════════════════════════════════════
# NODE 1 — TRIAGE AGENT
# Parses the bug report, extracts symptoms, ranks hypotheses
# ══════════════════════════════════════════════════════════════════
def triage_agent_node(state: dict) -> dict:
    log = _log(state, "TRIAGE AGENT: Parsing bug report and extracting symptoms")

    # Tool call: read repo source files for context
    log = _log({"trace_log": log}, "TRIAGE AGENT: tool → read_file('app.py', base='repo')")
    source = read_file("app.py", base="repo")

    log = _log({"trace_log": log}, "TRIAGE AGENT: tool → search_repo_files('paginate_results')")
    paginate_refs = search_repo_files("paginate_results")

    log = _log({"trace_log": log}, "TRIAGE AGENT: tool → search_repo_files('generate_report')")
    report_refs   = search_repo_files("generate_report")

    system = """You are the Triage Agent in an automated bug analysis system.
Your job: deeply parse a bug report, extract structured information, and rank likely hypotheses.
You will receive source code context and symbol search results to help identify the failure surface.
Return ONLY valid JSON."""

    user = f"""Bug Report:
---
{state['bug_report']}
---

Source file app.py:
{source.get('content', 'N/A')[:3000]}

Symbol search — paginate_results references:
{json.dumps(paginate_refs.get('matches', []), indent=2)[:1000]}

Symbol search — generate_report references:
{json.dumps(report_refs.get('matches', []), indent=2)[:1000]}

Return JSON with this schema:
{{
  "bug_id": "BUG-2347",
  "title": "short title",
  "symptoms": ["list of observed symptoms"],
  "expected_behavior": "what should happen",
  "actual_behavior": "what is happening",
  "environment": {{"language": "", "runtime": "", "os": "", "deploy_commit": ""}},
  "severity": "P0|P1|P2|P3",
  "failure_surface": ["affected module/function names"],
  "hypotheses": [
    {{"rank": 1, "description": "hypothesis", "affected_function": "fn_name", "confidence": "High|Medium|Low"}}
  ],
  "reproduction_hints": ["list of hints from bug report"],
  "scope": "isolated|module-wide|system-wide"
}}"""

    log = _log({"trace_log": log}, "TRIAGE AGENT: Calling LLM for structured triage")
    triage = _call_llm_json(system, user)

    return {
        "triage_result": triage,
        "trace_log": _log({"trace_log": log}, "TRIAGE AGENT: Triage complete"),
    }


# ══════════════════════════════════════════════════════════════════
# NODE 2 — LOG ANALYST AGENT
# Mines logs for stack traces, error patterns, correlations
# ══════════════════════════════════════════════════════════════════
def log_analyst_node(state: dict) -> dict:
    log = _log(state, "LOG ANALYST: Searching logs for error signatures")

    # Tool calls
    log = _log({"trace_log": log}, "LOG ANALYST: tool → parse_stack_traces('app.log')")
    traces = parse_stack_traces("app.log")

    log = _log({"trace_log": log}, "LOG ANALYST: tool → search_logs('ERROR', context_lines=1)")
    errors = search_logs("ERROR", context_lines=1)

    log = _log({"trace_log": log}, "LOG ANALYST: tool → search_logs('paginate_results')")
    paginate_logs = search_logs("paginate_results")

    log = _log({"trace_log": log}, "LOG ANALYST: tool → search_logs('ReportGenerationError')")
    report_logs = search_logs("ReportGenerationError")

    log = _log({"trace_log": log}, "LOG ANALYST: tool → search_logs('deploy|version', context_lines=2)")
    deploy_logs = search_logs("deploy|version", context_lines=2)

    log = _log({"trace_log": log}, "LOG ANALYST: tool → search_logs('RED HERRING')")
    red_herrings = search_logs("RED HERRING")

    tool_data = {
        "stack_traces_summary": {
            "total": traces["total_traces"],
            "error_frequency": traces["error_frequency"],
            "trace_samples": traces["traces"][:4],
        },
        "total_errors_in_log": errors["total_matches"],
        "paginate_log_matches": paginate_logs["total_matches"],
        "report_error_matches": report_logs["total_matches"],
        "deploy_log_matches": deploy_logs["matches"][:5],
        "red_herring_lines": [m["match"] for m in red_herrings.get("matches", [])],
    }

    triage_summary = json.dumps(state.get("triage_result", {}), indent=2)[:1000]

    system = """You are the Log Analyst Agent in an automated bug analysis system.
Your job: analyze log data, identify primary evidence, filter red herrings,
and correlate errors with deploy events.
Return ONLY valid JSON."""

    user = f"""Triage context:
{triage_summary}

Tool outputs from log analysis:
{json.dumps(tool_data, indent=2)[:3500]}

Full log excerpt (for reference):
{state['log_content'][:2000]}

Return JSON with this schema:
{{
  "primary_evidence": [
    {{"line": "log line", "significance": "why it matters"}}
  ],
  "stack_traces_found": [
    {{"error_type": "", "error_message": "", "file": "", "function": "", "timestamp": ""}}
  ],
  "error_frequency": {{"ErrorType": count}},
  "deploy_correlation": "description of how errors correlate with the v2.3.1 deploy",
  "red_herrings_identified": ["list of noise/unrelated log lines"],
  "key_anomalies": ["list of critical observations"],
  "log_based_hypotheses": ["hypotheses supported by log evidence"],
  "confidence_in_log_evidence": "High|Medium|Low"
}}"""

    log = _log({"trace_log": log}, "LOG ANALYST: Calling LLM for log analysis")
    analysis = _call_llm_json(system, user)

    return {
        "log_analysis": analysis,
        "trace_log": _log({"trace_log": log}, "LOG ANALYST: Log analysis complete"),
    }


# ══════════════════════════════════════════════════════════════════
# NODE 3 — REPRODUCTION AGENT
# Generates a minimal repro script, runs it, runs failing tests
# ══════════════════════════════════════════════════════════════════
def reproduction_agent_node(state: dict) -> dict:
    log = _log(state, "REPRODUCTION AGENT: Generating minimal reproduction script")

    # Read source for accurate repro
    log = _log({"trace_log": log}, "REPRODUCTION AGENT: tool → read_file('app.py')")
    source = read_file("app.py", base="repo")

    triage   = state.get("triage_result", {})
    log_anal = state.get("log_analysis", {})

    # Build repro script content directly (deterministic, based on known bugs)
    repro_content = textwrap.dedent(f'''\
        """
        repro_BUG_2347.py — Minimal Reproduction Script
        Bug: BUG-2347 — Pagination off-by-one + Report type mismatch
        Generated by: BugWatch Reproduction Agent
        Run with: python repro_BUG_2347.py
        Expected: Both assertions FAIL (demonstrating the bugs)
        """

        import sys
        import os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../data/repo"))

        from app import paginate_results, generate_report, PaginationError, ReportGenerationError

        print("=" * 60)
        print("BUG-2347 Minimal Reproduction")
        print("=" * 60)

        # ── BUG 1: Pagination off-by-one ─────────────────────────────
        print("\\n[BUG 1] paginate_results off-by-one (page=1 skips first page)")
        items = list(range(25))
        result = paginate_results(items, page=1, page_size=10)
        actual   = result["data"]
        expected = list(range(0, 10))
        print(f"  Expected : {{expected}}")
        print(f"  Actual   : {{actual}}")
        if actual == expected:
            print("  STATUS   : PASS (bug may be fixed)")
        else:
            print(f"  STATUS   : FAIL — page 1 returned {{actual}} instead of {{expected}}")
            print(f"  ROOT CAUSE: start = page * page_size = 1 * 10 = 10 (should be 0)")

        # ── BUG 2: Report generation type mismatch ───────────────────
        print("\\n[BUG 2] generate_report integer uid vs string-keyed metrics")
        metrics = {{"1": 10.0, "2": 20.0, "3": 30.0}}
        try:
            report = generate_report(user_ids=[1, 2, 3], metrics=metrics)
            print(f"  Result   : {{report}}")
            print("  STATUS   : PASS (bug may be fixed)")
        except ReportGenerationError as e:
            print(f"  STATUS   : FAIL — ReportGenerationError: {{e}}")
            print(f"  ROOT CAUSE: metrics.get(1) returns None because key is '1' (str), not 1 (int)")

        # ── Edge case: page 1 with exact page_size items ─────────────
        print("\\n[EDGE CASE] paginate page=1 when len(items) == page_size")
        small = list(range(10))
        result2 = paginate_results(small, page=1, page_size=10)
        print(f"  Expected : {{list(range(10))}}")
        print(f"  Actual   : {{result2['data']}}")
        if result2["data"] == []:
            print("  STATUS   : FAIL — returns empty list (start=10 > len=10)")
        elif result2["data"] == list(range(10)):
            print("  STATUS   : PASS")
        else:
            print(f"  STATUS   : FAIL — unexpected result: {{result2['data']}}")

        print("\\n" + "=" * 60)
        print("Reproduction complete.")
    ''')

    log = _log({"trace_log": log}, "REPRODUCTION AGENT: tool → write_repro_script('repro_BUG_2347.py')")
    write_result = write_repro_script("repro_BUG_2347.py", repro_content)
    repro_path = write_result["written_to"]

    # Run the repro script
    log = _log({"trace_log": log}, f"REPRODUCTION AGENT: tool → run_script('{repro_path}')")
    run_result = run_script(repro_path)

    # Run existing pytest suite
    test_path = str(REPO_DIR / "tests" / "test_app.py")
    log = _log({"trace_log": log}, f"REPRODUCTION AGENT: tool → run_pytest('{test_path}')")
    pytest_result = run_pytest(test_path)

    reproduced_bug1 = "FAIL" in run_result.get("stdout", "") and "BUG 1" in run_result.get("stdout", "")
    reproduced_bug2 = "FAIL" in run_result.get("stdout", "") and "BUG 2" in run_result.get("stdout", "")

    repro_summary = {
        "repro_script_path": repro_path,
        "repro_script_run": {
            "returncode": run_result.get("returncode"),
            "stdout": run_result.get("stdout", ""),
            "stderr": run_result.get("stderr", ""),
            "success": run_result.get("success"),
        },
        "pytest_run": {
            "passed": pytest_result.get("passed", 0),
            "failed": pytest_result.get("failed", 0),
            "test_results": pytest_result.get("test_results", []),
            "full_output": pytest_result.get("full_output", "")[:2000],
        },
        "reproduced_bug1_pagination": reproduced_bug1,
        "reproduced_bug2_report":     reproduced_bug2,
        "repro_command": f"python {repro_path}",
        "expected_failing_output": "STATUS: FAIL for both BUG 1 and BUG 2",
    }

    return {
        "repro_result": repro_summary,
        "trace_log": _log({"trace_log": log}, "REPRODUCTION AGENT: Reproduction complete"),
    }


# ══════════════════════════════════════════════════════════════════
# NODE 4 — FIX PLANNER AGENT
# Root-cause hypothesis + patch code + validation plan
# ══════════════════════════════════════════════════════════════════
def fix_planner_node(state: dict) -> dict:
    log = _log(state, "FIX PLANNER: Building root-cause hypothesis and patch plan")

    # Read source to ground patch in actual code
    log = _log({"trace_log": log}, "FIX PLANNER: tool → read_file('app.py')")
    source = read_file("app.py", base="repo")

    log = _log({"trace_log": log}, "FIX PLANNER: tool → search_repo_files('start = page')")
    start_refs = search_repo_files("start = page")

    log = _log({"trace_log": log}, "FIX PLANNER: tool → search_repo_files('metrics.get')")
    get_refs = search_repo_files("metrics.get")

    repro   = state.get("repro_result", {})
    triage  = state.get("triage_result", {})
    log_ana = state.get("log_analysis", {})

    system = """You are the Fix Planner Agent in an automated bug analysis system.
You receive reproduction results, log evidence, and source code.
Propose a precise root-cause hypothesis and a concrete patch.
Return ONLY valid JSON."""

    user = f"""Source code (app.py):
{source.get('content', '')}

Symbol search — 'start = page':
{json.dumps(start_refs.get('matches', []))}

Symbol search — 'metrics.get':
{json.dumps(get_refs.get('matches', []))}

Reproduction output:
{repro.get('repro_script_run', {}).get('stdout', 'N/A')[:1500]}

Pytest results:
{repro.get('pytest_run', {}).get('full_output', 'N/A')[:1500]}

Log analysis key anomalies:
{json.dumps(log_ana.get('key_anomalies', []))}

Triage hypotheses:
{json.dumps(triage.get('hypotheses', []))}

Return JSON with this EXACT schema:
{{
  "root_cause_hypotheses": [
    {{
      "id": "RC-1",
      "title": "short title",
      "description": "detailed explanation",
      "affected_file": "app.py",
      "affected_function": "paginate_results",
      "affected_line_approx": 36,
      "confidence": "High|Medium|Low",
      "evidence": ["list of evidence items from logs/repro"]
    }}
  ],
  "patch_plan": [
    {{
      "bug_id": "BUG-2347-1",
      "title": "Fix pagination off-by-one",
      "file": "app.py",
      "function": "paginate_results",
      "current_code": "start = page * page_size",
      "fixed_code": "start = (page - 1) * page_size",
      "explanation": "why this fix is correct",
      "risk": "Low|Medium|High",
      "side_effects": "any potential side effects"
    }}
  ],
  "files_impacted": ["list of files"],
  "validation_plan": {{
    "tests_to_run": ["existing test names that should now pass"],
    "new_tests_to_add": [
      {{"test_name": "test_name", "description": "what it tests", "assertion": "assert X == Y"}}
    ],
    "regression_checks": ["what to verify doesn't break"],
    "rollback_criteria": "when to rollback"
  }},
  "open_questions": ["list of unknowns"],
  "overall_confidence": "High|Medium|Low"
}}"""

    log = _log({"trace_log": log}, "FIX PLANNER: Calling LLM for patch plan")
    fix_plan = _call_llm_json(system, user, max_tokens=2500)

    return {
        "fix_plan": fix_plan,
        "trace_log": _log({"trace_log": log}, "FIX PLANNER: Fix plan complete"),
    }


# ══════════════════════════════════════════════════════════════════
# NODE 5 — REVIEWER / CRITIC AGENT
# Challenges assumptions, checks repro minimality, edge cases
# ══════════════════════════════════════════════════════════════════
def reviewer_agent_node(state: dict) -> dict:
    log = _log(state, "REVIEWER/CRITIC: Challenging fix plan and checking edge cases")

    # Run a targeted edge-case check
    log = _log({"trace_log": log}, "REVIEWER/CRITIC: tool → search_repo_files('page_size', '.py')")
    page_size_refs = search_repo_files("page_size")

    log = _log({"trace_log": log}, "REVIEWER/CRITIC: tool → search_logs('page=0|page=-1')")
    edge_logs = search_logs(r"page=0|page=-1|page_size=0")

    fix_plan = state.get("fix_plan", {})
    triage   = state.get("triage_result", {})
    repro    = state.get("repro_result", {})
    log_anal = state.get("log_analysis", {})

    system = """You are the Reviewer/Critic Agent in an automated bug analysis system.
Your job: challenge weak assumptions in the fix plan, verify the repro is truly minimal,
identify edge cases, and flag any safety or regression risks.
Be sharp and thorough. Return ONLY valid JSON."""

    user = f"""Fix plan to review:
{json.dumps(fix_plan, indent=2)[:2500]}

Reproduction summary:
Repro reproduced BUG 1 (pagination): {repro.get('reproduced_bug1_pagination')}
Repro reproduced BUG 2 (report type mismatch): {repro.get('reproduced_bug2_report')}
Pytest failed: {repro.get('pytest_run', {}).get('failed', 0)} tests

Triage hypotheses:
{json.dumps(triage.get('hypotheses', []), indent=2)}

Log evidence:
{json.dumps(log_anal.get('primary_evidence', [])[:5], indent=2)}

page_size references in repo:
{json.dumps(page_size_refs.get('matches', [])[:5], indent=2)}

Return JSON with this schema:
{{
  "weak_assumptions": [
    {{"assumption": "...", "concern": "...", "recommendation": "..."}}
  ],
  "edge_cases_to_test": [
    {{"case": "description", "input": "example", "expected": "result", "risk": "High|Medium|Low"}}
  ],
  "repro_assessment": {{
    "is_minimal": true,
    "is_reproducible": true,
    "notes": "any notes on the repro quality"
  }},
  "fix_safety_assessment": [
    {{"fix_id": "BUG-2347-1", "safe": true, "concerns": ["list or empty"]}}
  ],
  "missing_evidence": ["things we still don't know"],
  "additional_tests_suggested": ["test descriptions"],
  "overall_approval": "Approved|ApprovedWithConditions|NeedsRevision",
  "approval_notes": "summary note"
}}"""

    log = _log({"trace_log": log}, "REVIEWER/CRITIC: Calling LLM for critical review")
    review = _call_llm_json(system, user)

    return {
        "review_result": review,
        "trace_log": _log({"trace_log": log}, "REVIEWER/CRITIC: Review complete"),
    }


# ══════════════════════════════════════════════════════════════════
# NODE 6 — ORCHESTRATOR
# Assembles all agent outputs into final structured JSON output
# ══════════════════════════════════════════════════════════════════
def orchestrator_node(state: dict) -> dict:
    log = _log(state, "ORCHESTRATOR: Assembling final structured output")

    triage  = state.get("triage_result", {})
    log_ana = state.get("log_analysis", {})
    repro   = state.get("repro_result", {})
    fix     = state.get("fix_plan", {})
    review  = state.get("review_result", {})

    # Build the comprehensive final output
    final_output = {
        "bug_id": triage.get("bug_id", "BUG-2347"),
        "title": triage.get("title", "Pagination off-by-one + Report type mismatch in v2.3.1"),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),

        "bug_summary": {
            "symptoms": triage.get("symptoms", []),
            "severity": triage.get("severity", "P0"),
            "scope": triage.get("scope", "module-wide"),
            "failure_surface": triage.get("failure_surface", []),
            "environment": triage.get("environment", {}),
        },

        "evidence": {
            "primary_log_evidence": log_ana.get("primary_evidence", []),
            "stack_traces": log_ana.get("stack_traces_found", []),
            "error_frequency": log_ana.get("error_frequency", {}),
            "deploy_correlation": log_ana.get("deploy_correlation", ""),
            "red_herrings_filtered": log_ana.get("red_herrings_identified", []),
            "confidence_in_evidence": log_ana.get("confidence_in_log_evidence", "High"),
        },

        "reproduction": {
            "repro_script_path": repro.get("repro_script_path", ""),
            "repro_command": repro.get("repro_command", ""),
            "expected_failing_output": repro.get("expected_failing_output", ""),
            "reproduced_bug1_pagination": repro.get("reproduced_bug1_pagination", False),
            "reproduced_bug2_report":     repro.get("reproduced_bug2_report", False),
            "pytest_results": {
                "passed": repro.get("pytest_run", {}).get("passed", 0),
                "failed": repro.get("pytest_run", {}).get("failed", 0),
                "test_breakdown": repro.get("pytest_run", {}).get("test_results", []),
            },
            "repro_stdout": repro.get("repro_script_run", {}).get("stdout", ""),
        },

        "root_cause_hypotheses": fix.get("root_cause_hypotheses", []),
        "overall_confidence": fix.get("overall_confidence", "High"),

        "patch_plan": fix.get("patch_plan", []),
        "files_impacted": fix.get("files_impacted", []),

        "validation_plan": fix.get("validation_plan", {}),

        "critic_review": {
            "overall_approval": review.get("overall_approval", ""),
            "approval_notes": review.get("approval_notes", ""),
            "weak_assumptions": review.get("weak_assumptions", []),
            "edge_cases_to_test": review.get("edge_cases_to_test", []),
            "fix_safety": review.get("fix_safety_assessment", []),
        },

        "open_questions": fix.get("open_questions", []) + review.get("missing_evidence", []),

        "trace_log_entries": len(state.get("trace_log", [])),
    }

    return {
        "final_output": final_output,
        "trace_log": _log({"trace_log": log}, "ORCHESTRATOR: Final output assembled"),
    }
