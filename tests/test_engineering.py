"""Exercise both engineer handoffs without running generated code on the host."""

import json
import os
import re
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from software_factory import baseline, codex, demo, engineering, planning
from software_factory.cli import app
from software_factory.contracts import Decision, Proposal, Role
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


def brief():
    plan = demo.plan(demo.write("all", None), "all")
    tasks = tuple(
        t.model_copy(update={"paths": (planning.ASSIGNMENTS[t.owner][0],)}) for t in plan.tasks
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
    else:
        if role == Role.FRONTEND:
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
    for defect in ("ids[:20]", "ids + [301]"):
        broken = source | {
            engineering.SERVER: source[engineering.SERVER].replace(
                "for i in ids)", f"for i in {defect})"
            )
        }
        with pytest.raises(baseline.Blocked):
            engineering.check_contract(broken, "all", True, 30)
    assert baseline.read_sample() == before
