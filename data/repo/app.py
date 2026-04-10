"""
PurpleMerit Analytics API — v2.3.1
Handles user data pagination and report generation.
"""

from typing import Optional
import math


class PaginationError(Exception):
    pass


class ReportGenerationError(Exception):
    pass


def paginate_results(items: list, page: int, page_size: int) -> dict:
    """
    Returns a paginated slice of items.

    Args:
        items:     Full list of items to paginate
        page:      1-based page number
        page_size: Number of items per page

    Returns:
        dict with keys: data, page, page_size, total_pages, total_items, has_next
    """
    if page_size <= 0:
        raise PaginationError("page_size must be greater than 0")
    if page <= 0:
        raise PaginationError("page must be greater than 0")

    total_items = len(items)
    total_pages = math.ceil(total_items / page_size)

    # BUG: off-by-one — should be (page - 1) * page_size
    start = page * page_size
    end = start + page_size

    return {
        "data": items[start:end],
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "total_items": total_items,
        "has_next": page < total_pages,
    }


def generate_report(user_ids: list, metrics: dict) -> dict:
    """
    Generates an analytics report for the given user IDs.

    Args:
        user_ids: List of user IDs (str or int accepted)
        metrics:  Dict mapping user_id -> metric value

    Returns:
        dict with summary statistics
    """
    if not user_ids:
        raise ReportGenerationError("user_ids cannot be empty")

    values = []
    missing = []
    for uid in user_ids:
        # BUG: metrics keys are strings but uid may be int — silent miss
        val = metrics.get(uid)
        if val is None:
            missing.append(uid)
        else:
            values.append(val)

    if not values:
        raise ReportGenerationError(
            f"No metric data found for any user. Missing: {missing}"
        )

    return {
        "count": len(values),
        "missing_count": len(missing),
        "mean": sum(values) / len(values),
        "max": max(values),
        "min": min(values),
    }


def get_user_page(all_users: list, page: int, page_size: int = 10) -> list:
    """Convenience wrapper — returns just the data list for a page."""
    result = paginate_results(all_users, page, page_size)
    return result["data"]
