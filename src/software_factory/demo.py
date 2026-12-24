"""Deterministic CSV example. All source observations, changes, and results are fixtures."""

from .contracts import (
    Brief,
    Change,
    Criterion,
    Evidence,
    Finding,
    ProjectProfile,
    Research,
    Role,
    Scope,
    Story,
    Task,
    Validation,
    Verification,
)


def profile(budget: int) -> ProjectProfile:
    return ProjectProfile(
        repository="fixture/filtered-results",
        base="demo-v1",
        budget=budget,
        backend="server",
        frontend="web",
        acceptance="acceptance",
        checks=("service-tests", "ui-tests", "csv-tests"),
        excluded=(".env", ".git", "secrets"),
    )


def research() -> Research:
    return Research(
        observations=(
            "web/results: ResultsTable shows 20 rows on page 2 of 15.",
            "server/results: list_results applies account, filter, sort, then pagination.",
        ),
        questions=("Export all authorized matches or only the visible page?",),
    )


def write(scope: Scope, previous: Story | None) -> Story:
    rows = "all 300 authorized matches" if scope == "all" else "the 20 rows on page 2"
    retired = previous.replaces + (previous.criteria[0].id,) if previous else ()
    cid = f"AC-{len(retired) + 3:02}" if retired else "AC-01"
    return Story(
        outcome="As a user I want a CSV of filtered results for offline analysis.",
        criteria=(
            Criterion(id=cid, expected=f"Export {rows} in the selected order."),
            Criterion(id="AC-02", expected="Exclude the other account's five matches."),
            Criterion(id="AC-03", expected="Keep filters after failure and allow retry."),
        ),
        exclusions=("Scheduled exports", "Background delivery"),
        replaces=retired,
    )


def plan(story: Story, scope: Scope) -> Brief:
    rows, access, retry = (c.id for c in story.criteria)
    params = "filter, sort" if scope == "all" else "filter, sort, page, page_size"
    return Brief(
        interface=f"GET /results.csv ({params}) returns text/csv or an error.",
        tasks=(
            Task(
                owner=Role.BACKEND,
                criteria=(rows, access),
                paths=("server/export",),
                check="service-tests",
                instructions="Apply account scope before filtering.",
            ),
            Task(
                owner=Role.FRONTEND,
                criteria=(rows, retry),
                paths=("web/results",),
                check="ui-tests",
                instructions="Download results and preserve state on retry.",
            ),
            Task(
                owner=Role.VERIFIER,
                depends_on=(Role.BACKEND, Role.FRONTEND),
                criteria=(rows, access, retry),
                paths=("acceptance/export",),
                check="csv-tests",
                instructions="Compare downloaded IDs and exercise retry.",
            ),
        ),
        risk="Pagination can silently truncate a download.",
        rollback="Remove the download control and revert the export route.",
    )


def build(role: Role, brief: Brief, backend: Change | None = None) -> Change:
    task = next(t for t in brief.tasks if t.owner == role)
    return Change(
        role=role,
        paths=task.paths,
        interface=backend.interface if backend else brief.interface,
        summary=task.instructions,
    )


def verify(story: Story, scope: Scope, candidate: str, short_export: bool) -> Verification:
    rows, access, retry = story.criteria
    expected = 300 if scope == "all" else 20
    count = 20 if short_export else expected
    return Verification(
        candidate=candidate,
        results=(
            Evidence(
                criterion=rows.id,
                test="csv/ordered-ids",
                observed=f"{count} ordered IDs, expected {expected}",
                result="pass" if count == expected else "fail",
            ),
            Evidence(
                criterion=access.id, test="csv/account", observed="0 foreign IDs", result="pass"
            ),
            Evidence(
                criterion=retry.id,
                test="csv/retry",
                observed="Filters preserved on retry",
                result="pass",
            ),
        ),
    )


def validate(report: Verification) -> Validation:
    return Validation(
        candidate=report.candidate,
        findings=tuple(
            Finding(
                criterion=row.criterion,
                severity="blocking",
                owner=Role.BACKEND,
                evidence=f"server/export applied a page limit. {row.observed}",
                correction="Remove the implicit page limit on full exports.",
            )
            for row in report.results
            if row.result != "pass"
        ),
    )
