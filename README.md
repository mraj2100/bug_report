# BugWatch — Multi-Agent Bug Analysis System
### PurpleMerit Technologies — AI/ML Engineer Assessment 2

An automated multi-agent system built with **LangGraph** that ingests a bug report and application logs, reproduces the issue, and produces a root-cause hypothesis + patch plan with validation steps.

**Input Mode:** Option A — Mini-Repo with intentionally introduced bugs

---

## Architecture

```
Inputs: bug_report.md  +  app.log  +  data/repo/ (mini codebase)
                │
                ▼
┌────────────────────────────────────────────────────────────────┐
│                   LangGraph State Pipeline                     │
│                                                                │
│  [Triage Agent]                                                │
│    ├─ tool: read_file('app.py')                                │
│    ├─ tool: search_repo_files('paginate_results')              │
│    └─ tool: search_repo_files('generate_report')               │
│         ↓                                                      │
│  [Log Analyst Agent]                                           │
│    ├─ tool: parse_stack_traces('app.log')                      │
│    ├─ tool: search_logs('ERROR')                               │
│    ├─ tool: search_logs('paginate_results')                    │
│    ├─ tool: search_logs('ReportGenerationError')               │
│    ├─ tool: search_logs('deploy|version')                      │
│    └─ tool: search_logs('RED HERRING')                         │
│         ↓                                                      │
│  [Reproduction Agent]                                          │
│    ├─ tool: read_file('app.py')                                │
│    ├─ tool: write_repro_script('repro_BUG_2347.py')            │
│    ├─ tool: run_script('repro_BUG_2347.py')     ← EXECUTES     │
│    └─ tool: run_pytest('tests/test_app.py')     ← EXECUTES     │
│         ↓                                                      │
│  [Fix Planner Agent]                                           │
│    ├─ tool: read_file('app.py')                                │
│    ├─ tool: search_repo_files('start = page')                  │
│    └─ tool: search_repo_files('metrics.get')                   │
│         ↓                                                      │
│  [Reviewer/Critic Agent]                                       │
│    ├─ tool: search_repo_files('page_size')                     │
│    └─ tool: search_logs('page=0|page=-1')                      │
│         ↓                                                      │
│  [Orchestrator]                                                │
└────────────────────────────────────────────────────────────────┘
                │
                ▼
   bugwatch_output_<timestamp>.json  (structured output)
   trace_log_<timestamp>.txt         (full agent trace)
   repro/repro_BUG_2347.py           (runnable repro script)
```

---

## Agent Roles

| Agent | Responsibility | Tools Used |
|---|---|---|
| **Triage Agent** | Parse bug report, extract symptoms, rank hypotheses, identify failure surface | `read_file`, `search_repo_files` |
| **Log Analyst** | Mine logs for stack traces, errors, filter red herrings, correlate with deploy | `parse_stack_traces`, `search_logs` ×5 |
| **Reproduction Agent** | Write + execute minimal repro script, run failing pytest suite | `write_repro_script`, `run_script`, `run_pytest` |
| **Fix Planner** | Root-cause hypothesis, concrete patch code, validation plan | `read_file`, `search_repo_files` ×2 |
| **Reviewer/Critic** | Challenge assumptions, verify fix safety, identify edge cases | `search_repo_files`, `search_logs` |
| **Orchestrator** | Assemble all outputs into final structured JSON | — |

---

## Tools (called programmatically by agents)

| Tool | Description |
|---|---|
| `search_logs(pattern)` | Regex search over log files with context lines |
| `parse_stack_traces()` | Extract all Traceback blocks, error types, frequency |
| `run_script(path)` | Execute a Python script, capture stdout/stderr/returncode |
| `run_pytest(path)` | Run pytest, parse pass/fail counts and test results |
| `search_repo_files(pattern)` | Grep across all .py files in repo |
| `read_file(path)` | Read source/log/repro files from disk |
| `write_repro_script(name, code)` | Write reproduction script to repro/ directory |

---

## The Bugs (Intentionally Introduced)

### BUG 1 — Pagination Off-by-One (`app.py:36`)
```python
# BUGGY
start = page * page_size          # page=1 → start=10 (skips first page!)

# FIXED
start = (page - 1) * page_size    # page=1 → start=0  (correct)
```

### BUG 2 — Type Mismatch in Report Generation (`app.py:68`)
```python
# BUGGY — metrics.get(1) returns None when key is "1"
val = metrics.get(uid)

# FIXED — normalize key type
val = metrics.get(uid) or metrics.get(str(uid))
```

---

## Setup Instructions

### 1. Clone the repository
```bash
git clone https://github.com/mraj2100/bug_report.git
cd bugwatch
```

### 2. Create virtual environment
```bash
python -m venv venv
source venv/bin/activate     # Linux/Mac
venv\Scripts\activate        # Windows
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Set your API key
```bash
cp .env.example .env
# Edit .env:  OPENAI_API_KEY=sk-...
```

---

## Running the System

### Basic run
```bash
python main.py
```

### Custom paths
```bash
python main.py --output-dir ./results --bug-report ./data/bug_report.md --log ./data/logs/app.log
```

### Run just the repro script (no agents needed)
```bash
python repro/repro_BUG_2347.py
```
Expected output: Both BUG 1 and BUG 2 show `STATUS: FAIL`

### Run the failing pytest suite
```bash
cd data/repo
python -m pytest tests/test_app.py -v
```
Expected: `test_basic_first_page` and `test_integer_user_ids_vs_string_metrics` FAIL

---

## Output Files

### `output/bugwatch_output_<timestamp>.json`
Structured JSON containing:
- `bug_summary` — symptoms, severity, scope, environment
- `evidence` — primary log lines, stack traces, error frequency, red herrings filtered
- `reproduction` — repro script path, run command, pytest results, stdout
- `root_cause_hypotheses` — per-bug RC with confidence + evidence
- `patch_plan` — per-bug fix with current/fixed code
- `validation_plan` — tests to run, new tests to add, regression checks
- `critic_review` — approval status, weak assumptions, edge cases
- `open_questions` — remaining unknowns

### `output/trace_log_<timestamp>.txt`
Full trace with timestamped agent steps, all tool call results, and each agent's complete analysis.

**How to read traces:**
- Lines `[HH:MM:SS] AGENT: tool → tool_name(args)` = tool invocation
- Lines `[HH:MM:SS] AGENT: Calling LLM...` = LLM call
- Sections `--- TRIAGE RESULT ---` etc. contain the full JSON from each agent

### `repro/repro_BUG_2347.py`
Runnable minimal reproduction script generated by the Reproduction Agent.

---

## Traceability

Trace logs are located in `./output/trace_log_<timestamp>.txt`.

Each line is formatted as:
```
[HH:MM:SS] AGENT_NAME: ACTION — tool_name(args) or description
```

Agent-to-agent handoffs are visible via the sequential node ordering in the trace.

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | ✅ Yes | OPENAI API key (`sk-...`) |

---

## Project Structure

```
bugwatch/
├── main.py                        ← Entry point + LangGraph graph
├── requirements.txt
├── .env.example
├── README.md
├── agents/
│   ├── state.py                   ← BugWatchState TypedDict
│   └── agents_main.py                  ← All 6 agent nodes
├── tools/
│   └── bug_tools.py               ← 7 programmatic tools
├── data/
│   ├── bug_report.md              ← Input: bug report
│   ├── logs/
│   │   └── app.log                ← Input: application logs (with red herrings)
│   └── repo/                      ← Input: mini codebase
│       ├── app.py                 ← Source with intentional bugs
│       └── tests/
│           └── test_app.py        ← Existing test suite (failing tests)
├── repro/
│   └── repro_BUG_2347.py          ← Generated by Reproduction Agent
└── output/
    ├── bugwatch_output_<ts>.json
    └── trace_log_<ts>.txt
```
