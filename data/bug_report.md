# Bug Report: BUG-2347

**Title:** Pagination returns wrong page data; Report generation fails for integer user IDs after v2.3.1 deploy

**Severity:** P0 — Production outage  
**Reported by:** SRE Team  
**Date:** 2026-04-01  
**Affected version:** v2.3.1 (deployed 2026-04-01 08:20)  
**Last stable version:** v2.3.0  

---

## Description

Since the v2.3.1 deployment at 08:20 UTC, two critical endpoints are failing:

1. **`GET /api/v2/users` (pagination)** — Page 1 consistently returns items from the *second* page instead of the first. All downstream consumers (dashboard, export service) that request page 1 receive wrong data or an empty list.

2. **`POST /api/v2/reports/generate`** — Report generation fails with `ReportGenerationError: No metric data found for any user` for any call where user IDs come from the database (which returns integers). The daily cron job that generates summaries for all 847 users is completely broken.

---

## Expected Behavior

- `paginate_results(items, page=1, page_size=10)` → returns `items[0:9]` (first 10 items)
- `generate_report(user_ids=[1, 2, 3], metrics={"1": 5.0, "2": 3.2, "3": 8.1})` → returns summary with `count=3`

## Actual Behavior

- `paginate_results(items, page=1, page_size=10)` → returns `items[10:19]` (second page's data)
- `generate_report(user_ids=[1, 2, 3], metrics={"1": 5.0, "2": 3.2, "3": 8.1})` → raises `ReportGenerationError: No metric data found for any user. Missing: [1, 2, 3]`

---

## Environment

- **Language/Runtime:** Python 3.11.8
- **OS:** Ubuntu 22.04 (Docker container)
- **Framework:** FastAPI 0.110.0
- **Deploy method:** CI/CD pipeline, commit `a3f9c12`
- **Database:** PostgreSQL 14.2 (user IDs stored as INTEGER primary key)

---

## Reproduction Hints

For the pagination bug:
```python
items = list(range(25))
result = paginate_results(items, page=1, page_size=10)
print(result["data"])  # Prints [10, 11, ..., 19] — WRONG, expected [0, 1, ..., 9]
```

For the report bug:
```python
# DB returns int user_ids; metrics cache stores string keys
result = generate_report(
    user_ids=[1, 2, 3],
    metrics={"1": 10.0, "2": 20.0, "3": 30.0}
)
# Raises ReportGenerationError — 1 != "1" in dict lookup
```

---

## Impact

- Dashboard service: 100% of user list requests on page 1 fail
- Export service: all exports broken (starts from page 1)
- Daily summary cron: 0/847 users processed since deployment
- SLO breach: `/api/v2/users` error rate at 68%, `/api/v2/reports/generate` at 91%
- Customer-facing impact: users see empty lists or stale cached data

---

## Additional Context

- The `paginate_results` function was refactored in v2.3.1 (commit `a3f9c12`) to support new sorting options. The off-by-one in `start` calculation appears to have been introduced in this refactor.
- The `generate_report` type mismatch has likely existed since v2.0 but was masked because all previous callers used string user IDs. The new cron job introduced in v2.3.1 passes integer IDs from the DB directly.
