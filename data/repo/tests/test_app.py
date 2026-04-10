"""
tests/test_app.py — Existing test suite for PurpleMerit Analytics API
"""

import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import paginate_results, generate_report, get_user_page, PaginationError, ReportGenerationError


# ─── paginate_results tests ───────────────────────────────────────

class TestPaginateResults:

    def test_basic_first_page(self):
        """Page 1 should return the first page_size items."""
        items = list(range(25))
        result = paginate_results(items, page=1, page_size=10)
        # BUG: this will fail — page 1 returns items[10:20] instead of items[0:10]
        assert result["data"] == list(range(0, 10)), \
            f"Expected [0..9], got {result['data']}"

    def test_second_page(self):
        """Page 2 should return items 10-19."""
        items = list(range(25))
        result = paginate_results(items, page=2, page_size=10)
        assert result["data"] == list(range(10, 20)), \
            f"Expected [10..19], got {result['data']}"

    def test_last_page_partial(self):
        """Last page should return remaining items even if fewer than page_size."""
        items = list(range(25))
        result = paginate_results(items, page=3, page_size=10)
        assert result["data"] == list(range(20, 25)), \
            f"Expected [20..24], got {result['data']}"

    def test_total_pages_calculation(self):
        items = list(range(25))
        result = paginate_results(items, page=1, page_size=10)
        assert result["total_pages"] == 3

    def test_has_next_true(self):
        items = list(range(25))
        result = paginate_results(items, page=1, page_size=10)
        assert result["has_next"] is True

    def test_has_next_false_on_last_page(self):
        items = list(range(25))
        result = paginate_results(items, page=3, page_size=10)
        assert result["has_next"] is False

    def test_invalid_page_size_raises(self):
        with pytest.raises(PaginationError):
            paginate_results([], page=1, page_size=0)

    def test_invalid_page_raises(self):
        with pytest.raises(PaginationError):
            paginate_results([1, 2, 3], page=0, page_size=10)

    def test_empty_list(self):
        result = paginate_results([], page=1, page_size=10)
        assert result["data"] == []
        assert result["total_pages"] == 0


# ─── generate_report tests ───────────────────────────────────────

class TestGenerateReport:

    def test_basic_report_string_keys(self):
        """Report with string user_ids and string-keyed metrics."""
        metrics = {"u1": 10.0, "u2": 20.0, "u3": 30.0}
        result = generate_report(["u1", "u2", "u3"], metrics)
        assert result["count"] == 3
        assert result["mean"] == 20.0

    def test_integer_user_ids_vs_string_metrics(self):
        """
        BUG: integer user_ids with string-keyed metrics dict causes silent misses.
        generate_report([1, 2, 3], {"1": 10, "2": 20, "3": 30}) should work
        but currently raises ReportGenerationError because 1 != "1".
        """
        metrics = {"1": 10.0, "2": 20.0, "3": 30.0}
        # This should succeed but currently raises
        result = generate_report([1, 2, 3], metrics)
        assert result["count"] == 3

    def test_empty_user_ids_raises(self):
        with pytest.raises(ReportGenerationError):
            generate_report([], {})

    def test_all_missing_raises(self):
        with pytest.raises(ReportGenerationError):
            generate_report(["x", "y"], {"a": 1.0})

    def test_partial_missing(self):
        metrics = {"u1": 10.0, "u3": 30.0}
        result = generate_report(["u1", "u2", "u3"], metrics)
        assert result["count"] == 2
        assert result["missing_count"] == 1
