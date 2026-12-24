"""Exercise both engineer handoffs without running generated code on the host."""

import json
import os
import re
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from software_factory import baseline, codex, demo, engineering, planning, review
from software_factory.cli import app
from software_factory.contracts import AcceptanceTests, Decision, Finding, Proposal, Review, Role
from software_factory.workflow import Run

SERVER = """
def export_csv(account, status, page, descending=False):
    ids = sorted((r.id for r in ROWS if r.account == account and r.status == status), reverse=descending)
    return 'id\\n' + ''.join(f'{i}\\n' for i in ids)
"""
WEB = """
import server.results
from urllib.parse import quote

def render_results(account, status, page, descending=False):
    args = account, status, page, descending
    ids, total = list_results(*args)
    base = 'Showing %d of %d' % (len(ids), total) + ''.join('<li>%s</li>' % n for n in ids)
    try:
        url = quote(server.results.export_csv(*args))
        return base + f'<a download="results.csv" href="data:text/csv,{url}">Export</a>'
    except RuntimeError:
        return base + '<button onclick="location.reload()">Retry</button>'
"""

TESTS = """
import unittest
from server.results import export_csv
from web.results import render_results
from unittest.mock import patch

class ExportTests(unittest.TestCase):
    def test_export(self):
        self.assertEqual(len(export_csv('north','open',2).splitlines()),301)
    def test_account(self):
        self.assertNotIn('301',export_csv('north','open',2).splitlines())
    def test_retry(self):
        with patch('server.results.export_csv',side_effect=RuntimeError):
            self.assertIn('Retry',render_results('north','open',2))
"""


def brief():
    plan = demo.plan(demo.write("all", None), "all")
    tasks = tuple(
        t.model_copy(
            update={
                "paths": (planning.ASSIGNMENTS[t.owner][0],),
                "depends_on": (Role.BACKEND,) if t.owner == Role.FRONTEND else t.depends_on,
            }
        )
        for t in plan.tasks
    )
    return plan.model_copy(update={"interface": engineering.interface("all"), "tasks": tasks})


def proposal(role, files):
    path = planning.ASSIGNMENTS[role][0]
    extra = SERVER if role == Role.BACKEND else WEB
    return Proposal(
        path=path,
        interface=engineering.interface("all"),
        summary="CSV export",
        content=files[path] + extra,
    )


def scripted(role, context, timeout):
    if role == Role.RESEARCHER:
        result = demo.research().model_copy(
            update={
                "observations": (
                    "server/results.py:list_results and web/results.py:render_results",
                )
            }
        )
    elif role == Role.WRITER:
        assert context["operator_scope"] == "all"
        result = demo.write("all", None)
    elif role == Role.MANAGER:
        result = brief()
        assert result.interface == context["required_interface"]
    elif role == Role.VERIFIER:
        result = AcceptanceTests(path=review.TEST_FILE, content=TESTS)
    elif role == Role.VALIDATOR:
        assert context["evidence"]["candidate"] == baseline.digest(context["source"])
        assert [c["name"] for c in context["evidence"]["checks"]] == list(review.CHECKS)
        result = Review(findings=())
    else:
        if "review" in context:
            # Both engineers start repairs from the integrated build in this fixture.
            assert context["frontend"]["candidate"] == baseline.digest(context["source"])
            assert context["review"]["findings"][0]["owner"] == role
        elif role == Role.FRONTEND:
            assert context["backend"]["candidate"] == baseline.digest(context["source"])
        result = proposal(role, context["source"])
    return codex.Attempt(role=role, subagent_id=role.value), result.model_dump_json()


def decide(run, action="approve", **kwargs):
    return run.decide(
        Decision(
            gate=run.waiting,
            action=action,
            revision=len(run.history),
            at=datetime.now(UTC),
            actor="test",
            ticket="test",
            **kwargs,
        )
    )


def approved(monkeypatch):
    monkeypatch.setattr(codex, "invoke", scripted)
    pilot = planning.Pilot(
        baseline=baseline.Baseline(snapshot=baseline.DIGEST, image=baseline.IMAGE, tests=3),
        timeout=30,
        implement=True,
    )
    run = Run(id="test", profile=planning.profile(10), pilot=pilot)
    story = decide(run.advance(), "answer", scope="all").advance()
    return decide(story).advance()


def test_scoped_build_cli(monkeypatch, tmp_path):
    before = baseline.read_sample()
    checks = []
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "test.db"))
    monkeypatch.setattr(codex, "executable", lambda: "codex")
    monkeypatch.setattr(codex, "invoke", scripted)
    monkeypatch.setattr(
        baseline, "run_checks", lambda files, timeout, script="baseline": checks.append(script)
    )

    def cli(*args):
        result = CliRunner().invoke(app, list(args), catch_exceptions=False)
        assert result.exit_code == 0, result.output
        return result.output

    result = cli("build", "--budget", "5")
    rid = re.search(r"LOCAL CODEX \| (\w+)", result).group(1)
    for args in (("answer", "--scope", "all"), ("approve",), ("approve",)):
        packet = json.loads(cli("show", rid, "--json"))
        assert len(checks) == 1
        cli("decide", rid, packet["ticket"], *args)
    run = Run.model_validate(json.loads(cli("show", rid, "--json"))["run"])
    assert run.stage == "built"
    assert checks == ["baseline", "baseline", "_contract.py", "baseline", "_contract.py"]
    assert run.history[-1].inputs == (1, 2, 3, 4)
    candidate = engineering.snapshot(run.history)
    assert baseline.digest(candidate) == run.history[-1].document.candidate
    assert baseline.read_sample() == before
    assert "+def export_csv" in engineering.patch(candidate)
    cli("verify", rid)
    packet = json.loads(cli("show", rid, "--json"))
    assert packet["gate"] == "budget"
    cli("decide", rid, packet["ticket"], "extend", "--budget", "7")
    packet = json.loads(cli("show", rid, "--json"))
    reviewed = Run.model_validate(packet["run"])
    assert reviewed.ready()
    assert baseline.digest(review.reviewed_files(reviewed.history)) == reviewed.candidate()
    cli("decide", rid, packet["ticket"], "approve")
    assert json.loads(cli("show", rid, "--json"))["run"]["stage"] == "complete"


def test_repeat_blocking_finding_stops_repairs(monkeypatch):
    monkeypatch.setattr(baseline, "run_checks", lambda *a: None)
    built = decide(approved(monkeypatch)).advance().advance()

    def issue(role, context, timeout):
        if role != Role.VALIDATOR:
            return scripted(role, context, timeout)
        finding = Finding(
            criterion="AC-03",
            owner=Role.VERIFIER,
            severity="blocking",
            evidence="Retry behavior untested",
            correction="Test retry",
        )
        return codex.Attempt(role=role), Review(findings=(finding,)).model_dump_json()

    monkeypatch.setattr(codex, "invoke", issue)
    repair = built.model_copy(update={"stage": Role.VERIFIER.value}).advance().advance()
    assert repair.stage == Role.VERIFIER
    stopped = repair.advance().advance()
    assert stopped.waiting == "review" and not stopped.ready()
    with pytest.raises(ValueError):
        decide(stopped)


@pytest.mark.parametrize("error", [baseline.CheckSkipped, baseline.CheckFailed])
def test_failed_acceptance_cannot_be_waived_by_validator(monkeypatch, error):
    def checks(files, *args):
        if "METHOD='test_retry'" in files.get("_contract.py", ""):
            raise error("unavailable")

    monkeypatch.setattr(baseline, "run_checks", checks)
    built = decide(approved(monkeypatch)).advance().advance()
    repair = built.model_copy(update={"stage": Role.VERIFIER.value}).advance().advance()
    assert repair.stage == Role.VERIFIER
    result = repair.latest(Role.VERIFIER).document.results[-1]
    assert result.result == ("unverified" if error is baseline.CheckSkipped else "fail")
    assert repair.latest(Role.VALIDATOR).document.findings[0].criterion == result.criterion
    monkeypatch.setattr(baseline, "run_checks", lambda *a: None)
    assert repair.advance().advance().ready()


@pytest.mark.parametrize("owner", [Role.BACKEND, Role.FRONTEND])
def test_engineer_repair_requires_fresh_checks_and_review(monkeypatch, owner):
    monkeypatch.setattr(baseline, "run_checks", lambda *a: None)
    built = decide(approved(monkeypatch)).advance().advance()

    def issue(role, context, timeout):
        if role != Role.VALIDATOR:
            return scripted(role, context, timeout)
        finding = Finding(
            criterion="AC-01",
            owner=owner,
            severity="blocking",
            evidence="Incorrect sort",
            correction="Preserve sort order",
        )
        return codex.Attempt(role=role), Review(findings=(finding,)).model_dump_json()

    monkeypatch.setattr(codex, "invoke", issue)
    repair = built.model_copy(update={"stage": Role.VERIFIER.value}).advance().advance()
    assert repair.stage == owner
    monkeypatch.setattr(codex, "invoke", scripted)
    changed = repair.advance()
    with pytest.raises(baseline.Blocked, match="Stale verification"):
        review.reviewed_files(changed.history)
    reviewed = changed.advance().advance()
    assert reviewed.ready()
    assert reviewed.candidate() != repair.candidate()
    assert changed.latest(owner).revision in reviewed.latest(Role.VERIFIER).inputs


@pytest.mark.parametrize(
    "update",
    [
        {"path": "web/results.py"},
        {"path": "server/other.py"},
        {"path": "server/../web/results.py"},
        {"path": ".github/workflows/run.yml"},
        {"interface": "different contract"},
    ],
)
def test_rejects_mismatch_before_execution(monkeypatch, update):
    run = decide(approved(monkeypatch))
    unsafe = proposal(Role.BACKEND, baseline.read_sample()).model_copy(update=update)
    monkeypatch.setattr(
        codex, "invoke", lambda *a: (codex.Attempt(role=Role.BACKEND), unsafe.model_dump_json())
    )
    monkeypatch.setattr(baseline, "run_checks", lambda *a: pytest.fail("ran unapproved proposal"))
    blocked = run.advance()
    assert blocked.waiting == "blocked"
    assert blocked.history == run.history
    assert blocked.pilot.attempts[-1].problem


def test_requires_brief_approval(monkeypatch):
    run = approved(monkeypatch)
    with pytest.raises(ValueError, match="approved build brief"):
        run.model_copy(update={"stage": "backend"}).advance()


def test_failed_checks_preserve_last_good_snapshot(monkeypatch):
    run = decide(approved(monkeypatch))

    def failed(*args):
        raise baseline.Blocked("baseline failed")

    monkeypatch.setattr(baseline, "run_checks", failed)
    failed_run = run.advance()
    assert failed_run.waiting == "blocked"
    assert failed_run.history == run.history
    assert decide(failed_run, "retry").stage == "backend"


@pytest.mark.skipif(os.getenv("FACTORY_DOCKER_TEST") != "1", reason="requires local Docker")
def test_isolated_build_and_defects(monkeypatch):
    before = baseline.read_sample()
    run = decide(approved(monkeypatch)).advance().advance()
    assert run.stage == "built"
    source = engineering.snapshot(run.history)
    verified = run.model_copy(update={"stage": Role.VERIFIER.value}).advance().advance()
    assert verified.ready()
    skipped = AcceptanceTests(
        path=review.TEST_FILE,
        content=TESTS.replace(
            "    def test_retry", "    @unittest.skip('missing')\n    def test_retry"
        ),
    )
    report = review.verify(
        skipped, run.profile, run.latest(Role.WRITER).document, brief(), source, "all", 30
    )
    assert [row.result for row in report.results] == ["pass", "pass", "unverified"]
    for defect in ("ids[:20]", "ids + [301]"):
        broken = source | {
            engineering.SERVER: source[engineering.SERVER].replace(
                "for i in ids)", f"for i in {defect})"
            )
        }
        with pytest.raises(baseline.Blocked):
            engineering.check_contract(broken, "all", True, 30)
    assert baseline.read_sample() == before
