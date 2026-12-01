"""A page of a stats API report, as the real API returns it since 2026-11-20: at most `limit` rows from `start`."""

import json
import re


def page(url, total, make_row):
    """The rows make_row(start) ... make_row(start + limit - 1), capped at `total`, with "total" as the NHL reports it."""
    start = int(re.search(r"[?&]start=(\d+)", url).group(1))
    limit = int(re.search(r"[?&]limit=(\d+)", url).group(1))
    return json.dumps({"data": [make_row(i) for i in range(start, min(start + limit, total))], "total": total})
