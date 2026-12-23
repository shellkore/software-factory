"""A deterministic list endpoint with no export support yet."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    id: int
    account: str
    status: str


ROWS = (
    [Result(i, "north", "open") for i in range(1, 301)]
    + [Result(i, "south", "open") for i in range(301, 306)]
    + [Result(306, "north", "closed")]
)


def list_results(account: str, status: str, page: int, descending: bool = False):
    if page < 1:
        raise ValueError("Page numbers start at 1")
    matches = [r.id for r in ROWS if r.account == account and r.status == status]
    matches.sort(reverse=descending)
    start = (page - 1) * 20
    return matches[start : start + 20], len(matches)
