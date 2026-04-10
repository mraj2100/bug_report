"""
tools.py — Programmatic tools invoked by agents in BugWatch.

Tools:
  1. search_logs()         — grep-style search over log files
  2. parse_stack_traces()  — extract all stack traces from log text
  3. run_script()          — execute a Python script and capture output
  4. run_pytest()          — run pytest on a test file and capture results
  5. search_repo_files()   — find pattern matches across repo source files
  6. read_file()           — read a file from the repo or repro directory
  7. write_repro_script()  — write a reproduction script to disk
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

# Absolute paths
PROJECT_ROOT = Path(__file__).parent.parent
REPO_DIR     = PROJECT_ROOT / "data" / "repo"
LOGS_DIR     = PROJECT_ROOT / "data" / "logs"
REPRO_DIR    = PROJECT_ROOT / "repro"


# ─────────────────────────────────────────────
# TOOL 1: Search Logs
# ─────────────────────────────────────────────
def search_logs(pattern: str, log_file: str = "app.log", context_lines: int = 2) -> dict:
    """
    Searches log files for a regex pattern.
    Returns matching lines with context.
    """
    log_path = LOGS_DIR / log_file
    if not log_path.exists():
        return {"error": f"Log file not found: {log_file}", "matches": []}

    with open(log_path) as f:
        all_lines = f.readlines()

    matches = []
    for i, line in enumerate(all_lines):
        if re.search(pattern, line, re.IGNORECASE):
            start = max(0, i - context_lines)
            end = min(len(all_lines), i + context_lines + 1)
            ctx = [l.rstrip() for l in all_lines[start:end]]
            matches.append({
                "line_number": i + 1,
                "match": line.rstrip(),
                "context": ctx,
            })

    return {
        "pattern": pattern,
        "log_file": log_file,
        "total_matches": len(matches),
        "matches": matches[:20],  # cap at 20
    }


# ─────────────────────────────────────────────
# TOOL 2: Parse Stack Traces
# ─────────────────────────────────────────────
def parse_stack_traces(log_file: str = "app.log") -> dict:
    """
    Extracts all Traceback blocks and error signatures from a log file.
    Returns structured list of trace objects.
    """
    log_path = LOGS_DIR / log_file
    if not log_path.exists():
        return {"error": f"Log file not found: {log_file}", "traces": []}

    with open(log_path) as f:
        content = f.read()

    # Split on ERROR log lines that precede tracebacks
    error_blocks = re.split(r'\n(?=\d{4}-\d{2}-\d{2})', content)
    traces = []

    for block in error_blocks:
        if "Traceback" not in block and "Error" not in block:
            continue

        # Extract timestamp
        ts_match = re.match(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})', block)
        timestamp = ts_match.group(1) if ts_match else "unknown"

        # Extract error type
        error_match = re.search(r'(\w+Error|\w+Exception): (.+)', block)
        error_type = error_match.group(1) if error_match else "UnknownError"
        error_msg  = error_match.group(2) if error_match else ""

        # Extract file references
        file_refs = re.findall(r'File "([^"]+)", line (\d+), in (\w+)', block)

        # Extract Note lines
        notes = re.findall(r'Note: (.+)', block)

        traces.append({
            "timestamp": timestamp,
            "error_type": error_type,
            "error_message": error_msg.strip(),
            "file_references": [{"file": f, "line": l, "function": fn}
                                 for f, l, fn in file_refs],
            "notes": notes,
            "raw_block": block.strip()[:600],
        })

    # Count frequency by error type
    freq = {}
    for t in traces:
        freq[t["error_type"]] = freq.get(t["error_type"], 0) + 1

    return {
        "log_file": log_file,
        "total_traces": len(traces),
        "error_frequency": freq,
        "traces": traces,
    }


# ─────────────────────────────────────────────
# TOOL 3: Run Python Script
# ─────────────────────────────────────────────
def run_script(script_path: str, timeout: int = 30) -> dict:
    """
    Executes a Python script and captures stdout, stderr, and return code.
    """
    path = Path(script_path)
    if not path.exists():
        return {"error": f"Script not found: {script_path}", "returncode": -1}

    try:
        result = subprocess.run(
            ["python3", str(path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(path.parent),
        )
        return {
            "script": str(path),
            "returncode": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        return {"error": "Script timed out", "returncode": -1, "script": str(path)}
    except Exception as e:
        return {"error": str(e), "returncode": -1, "script": str(path)}


# ─────────────────────────────────────────────
# TOOL 4: Run Pytest
# ─────────────────────────────────────────────
def run_pytest(test_path: str, timeout: int = 60) -> dict:
    """
    Runs pytest on a test file or directory and parses results.
    """
    path = Path(test_path)
    if not path.exists():
        return {"error": f"Test path not found: {test_path}", "returncode": -1}

    try:
        result = subprocess.run(
            ["python3", "-m", "pytest", str(path), "-v", "--tb=short", "--no-header"],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(REPO_DIR),
        )

        output = result.stdout + result.stderr

        # Parse pass/fail counts from summary line e.g. "4 failed, 10 passed"
        passed_m = re.search(r'(\d+) passed', output)
        failed_m = re.search(r'(\d+) failed', output)
        passed = int(passed_m.group(1)) if passed_m else len(re.findall(r' PASSED', output))
        failed = int(failed_m.group(1)) if failed_m else len(re.findall(r' FAILED', output))
        errors = len(re.findall(r'ERROR', output))

        # Extract individual test results (deduplicate)
        test_results = []
        seen_tests = set()
        for line in output.split('\n'):
            if '::' in line and ('PASSED' in line or 'FAILED' in line or 'ERROR' in line):
                status = 'PASSED' if 'PASSED' in line else ('FAILED' if 'FAILED' in line else 'ERROR')
                test_name = line.split('::')[-1].split()[0].strip()
                if test_name not in seen_tests:
                    seen_tests.add(test_name)
                    test_results.append({"test": test_name, "status": status})

        return {
            "test_path": str(path),
            "returncode": result.returncode,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "test_results": test_results,
            "full_output": output.strip(),
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        return {"error": "Pytest timed out", "returncode": -1}
    except Exception as e:
        return {"error": str(e), "returncode": -1}


# ─────────────────────────────────────────────
# TOOL 5: Search Repo Files
# ─────────────────────────────────────────────
def search_repo_files(pattern: str, file_extension: str = ".py") -> dict:
    """
    Searches all repo source files for a regex pattern.
    Returns matching lines with file + line number.
    """
    matches = []
    for filepath in REPO_DIR.rglob(f"*{file_extension}"):
        try:
            with open(filepath) as f:
                lines = f.readlines()
            for i, line in enumerate(lines):
                if re.search(pattern, line, re.IGNORECASE):
                    matches.append({
                        "file": str(filepath.relative_to(REPO_DIR)),
                        "line_number": i + 1,
                        "content": line.rstrip(),
                    })
        except Exception:
            continue

    return {
        "pattern": pattern,
        "total_matches": len(matches),
        "matches": matches,
    }


# ─────────────────────────────────────────────
# TOOL 6: Read File
# ─────────────────────────────────────────────
def read_file(relative_path: str, base: str = "repo") -> dict:
    """
    Reads a file from repo or repro directory.
    base: 'repo' | 'repro' | 'logs'
    """
    base_map = {"repo": REPO_DIR, "repro": REPRO_DIR, "logs": LOGS_DIR}
    base_dir = base_map.get(base, REPO_DIR)
    path = base_dir / relative_path

    if not path.exists():
        return {"error": f"File not found: {path}", "content": None}

    with open(path) as f:
        content = f.read()

    return {
        "file": str(path),
        "lines": len(content.splitlines()),
        "content": content,
    }


# ─────────────────────────────────────────────
# TOOL 7: Write Repro Script
# ─────────────────────────────────────────────
def write_repro_script(filename: str, content: str) -> dict:
    """
    Writes a reproduction script to the repro/ directory.
    Returns the path of the written file.
    """
    REPRO_DIR.mkdir(parents=True, exist_ok=True)
    path = REPRO_DIR / filename

    with open(path, "w", encoding="utf-8") as f:
      f.write(content)

    return {
        "written_to": str(path),
        "lines": len(content.splitlines()),
        "success": True,
    }
