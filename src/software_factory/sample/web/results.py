"""Render the current user's results as a small HTML page."""

from server.results import list_results


def render_results(account: str, status: str, page: int, descending: bool = False) -> str:
    ids, total = list_results(account, status, page, descending)
    rows = "".join(f"<li>{item}</li>" for item in ids)
    return f"<p>Showing {len(ids)} of {total} results</p><ol>{rows}</ol>"
