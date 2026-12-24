"""Bind acceptance evidence and independent review to the same source and test tree."""

from . import baseline, engineering
from .baseline import Blocked
from .contracts import (
    AcceptanceTests,
    Brief,
    CheckResult,
    Evidence,
    Finding,
    Handoff,
    ProjectProfile,
    Review,
    Role,
    Scope,
    Story,
    Validation,
    Verification,
)

TEST_FILE = "acceptance/test_export.py"
REPAIR_LIMIT = 2
CHECKS = {
    "baseline": "3 list regressions passed for pagination, filters, accounts and sort.",
    "service-tests": "CSV IDs matched scope and sort in both directions, south/open and north/closed.",
    "ui-tests": "HTML download IDs matched both sort orders. Simulated failure and retry passed.",
}
METHODS = ("test_export", "test_account", "test_retry")
RUNNER = """
import runpy, unittest, sys
tests = runpy.run_path('/work/acceptance/test_export.py')['ExportTests']
if set(unittest.defaultTestLoader.getTestCaseNames(tests)) != set(METHODS):
    sys.exit(77)
result = unittest.TestResult()
tests(METHOD).run(result)
if result.testsRun != 1 or result.skipped or result.expectedFailures:
    sys.exit(77)
assert result.wasSuccessful()
print('OK', file=sys.stderr)
"""


def verify(
    proposal: AcceptanceTests,
    project: ProjectProfile,
    story: Story,
    brief: Brief,
    files: dict[str, str],
    scope: Scope,
    timeout: int,
) -> Verification:
    (task,) = (t for t in brief.tasks if t.owner == Role.VERIFIER)
    if (
        proposal.path != TEST_FILE
        or task.paths != (TEST_FILE,)
        or not project.permits(Role.VERIFIER, TEST_FILE)
        or task.check not in project.checks
    ):
        raise Blocked("Acceptance tests outside approved scope")
    content = proposal.content.replace("\r\n", "\n").rstrip() + "\n"
    if len(content.encode()) > 32768 or "\x00" in content or "\r" in content or not content.strip():
        raise Blocked("Invalid acceptance test module")
    tree = files | {TEST_FILE: content}
    baseline.run_checks(tree, timeout)
    engineering.check_contract(tree, scope, True, timeout)
    digest = baseline.digest(tree)
    checks = tuple(
        CheckResult(
            name=name, candidate=digest, image=baseline.IMAGE, observation=text, exit_code=0
        )
        for name, text in CHECKS.items()
    )
    rows = []
    for method, criterion in zip(METHODS, story.criteria, strict=True):
        script = f"METHODS={METHODS!r}\nMETHOD={method!r}\n" + RUNNER
        try:
            baseline.run_checks(tree | {"_contract.py": script}, timeout, "_contract.py")
        except baseline.CheckSkipped:
            outcome = "unverified"
            observation = "Test missing, skipped, or marked as an expected failure."
        except baseline.CheckFailed:
            outcome = "fail"
            observation = "Expected one successful, non-skipped test. Check failed."
        else:
            outcome = "pass"
            observation = "One test passed in a fresh container"
        rows.append(
            Evidence(
                criterion=criterion.id,
                test=f"{TEST_FILE}::ExportTests::{method}",
                observed=observation,
                result=outcome,
            )
        )
    return Verification(candidate=digest, results=tuple(rows), content=content, checks=checks)


def checks_passed(report: Verification) -> bool:
    return tuple(c.name for c in report.checks) == tuple(CHECKS) and all(
        c.candidate == report.candidate and c.exit_code == 0 and c.image == baseline.IMAGE
        for c in report.checks
    )


def reviewed_files(history: tuple[Handoff, ...]) -> dict[str, str]:
    build = engineering.current_build(history)
    report = next((h for h in reversed(build) if isinstance(h.document, Verification)), None)
    if not report or not report.document.content:
        raise Blocked("Missing acceptance tests")
    brief = next(h.document for h in reversed(history) if h.document.role == Role.MANAGER)
    for role in (t.owner for t in brief.tasks if t.owner in engineering.PATHS):
        change = next((h for h in reversed(build) if h.document.role == role), None)
        if not change or change.revision not in report.inputs or change.revision >= report.revision:
            raise Blocked("Stale verification")
    files = engineering.snapshot(history) | {TEST_FILE: report.document.content}
    if baseline.digest(files) != report.document.candidate:
        raise Blocked("Evidence does not match candidate")
    return files


def validate(doc: Review, report: Verification, story: Story, files: dict[str, str]) -> Validation:
    digest = baseline.digest(files)
    report.check_coverage(story, digest)
    ids = {row.id for row in story.criteria}
    for finding in doc.findings:
        if (
            finding.owner not in (Role.BACKEND, Role.FRONTEND, Role.VERIFIER)
            and not (finding.owner == Role.DATABASE and engineering.SQL in files)
            or finding.criterion not in ids
        ):
            raise Blocked("Unknown review owner or criterion")
    findings = list(doc.findings)
    for row in report.results:
        if row.result != "pass" and not any(
            f.severity == "blocking" and f.criterion == row.criterion for f in findings
        ):
            findings.append(
                Finding(
                    criterion=row.criterion,
                    severity="blocking",
                    owner=Role.VERIFIER,
                    evidence=f"{row.test} {row.result}. {row.observed}",
                    correction="Reproduce the issue and supply a reliable check. Keep the requirement intact.",
                )
            )
    return Validation(candidate=digest, findings=tuple(findings))


def next_stage(history: tuple[Handoff, ...]) -> str:
    """Route the first blocking issue. Stop on repeats and after two repair rounds."""
    reviews = [
        h.document for h in engineering.current_build(history) if isinstance(h.document, Validation)
    ]
    if len(reviews) > REPAIR_LIMIT:
        return "review"
    for issue in reviews[-1].findings:
        if issue.severity == "blocking":
            if any(issue in old.findings for old in reviews[:-1]):
                return "review"
            return issue.owner.value
    return "review"
