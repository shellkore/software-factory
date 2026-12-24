import os
from threading import Barrier

import pytest
from test_engineering import approved, brief, decide, proposal, scripted

from software_factory import baseline, codex, engineering, planning, review
from software_factory.contracts import Proposal, QueryPlan, Role, Task
from software_factory.workflow import Run

SQL = """
CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, account TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS lookup ON results(account,status);
"""
SERVER = """
def export_csv(account,status,page,descending=False):
    import sqlite3
    from pathlib import Path
    db = sqlite3.connect(':memory:')
    try:
        db.executescript((Path(__file__).parents[1]/'database/001_results.sql').read_text())
        db.executemany('INSERT INTO results VALUES(?,?,?)',[(r.id,r.account,r.status) for r in ROWS])
        query = 'SELECT id FROM results WHERE account=? AND status=? ORDER BY id ' + ('DESC' if descending else 'ASC')
        return chr(10).join(['id',*(str(i) for i, in db.execute(query,(account,status)))])
    finally:
        db.close()
"""
PLAN = QueryPlan(
    workload="Scoped export",
    comparison="Scan vs covering search",
    index_columns="account,status",
    tradeoffs="Extra writes",
    rollback="Drop index",
)


def task_plan(database, dependencies=None):
    tasks = list(brief().tasks)
    if database:
        tasks.append(
            Task(
                owner=Role.DATABASE,
                criteria=("AC-01",),
                paths=(engineering.SQL,),
                check="database-tests",
                instructions="Index results",
            )
        )
    deps = {
        Role.BACKEND: (Role.DATABASE,) if database else (),
        Role.FRONTEND: (),
        Role.VERIFIER: tuple(t.owner for t in tasks if t.owner != Role.VERIFIER),
    }
    deps.update(dependencies or {})
    plan = brief().model_copy(
        update={
            "tasks": tuple(
                t.model_copy(update={"depends_on": deps.get(t.owner, ())}) for t in tasks
            )
        }
    )
    return plan


def start(monkeypatch, database=False, budget=9, dependencies=None):
    run = approved(monkeypatch)
    plan = task_plan(database, dependencies)
    project = planning.profile(budget, database)
    planning.check_tasks(plan, project, run.latest(Role.WRITER).document)
    manager = run.history[-1].model_copy(update={"document": plan})
    return decide(
        run.model_copy(update={"profile": project, "history": (*run.history[:-1], manager)})
    )


def worker(role, context, timeout):
    if role == Role.MANAGER:
        doc = task_plan(Role.DATABASE in context["owner_to_file_and_check"])
    elif role == Role.DATABASE:
        if context["phase"] == "optimize":
            plans = context["plans"]
            assert "SCAN" in str(plans["none"])
            assert "COVERING INDEX" in str(plans[PLAN.index_columns])
            doc = PLAN
        else:
            assert context["optimization"] == PLAN.model_dump()
            doc = Proposal(
                path=engineering.SQL,
                interface=engineering.interface("all"),
                summary="Migration",
                content=SQL,
            )
    elif role in (Role.BACKEND, Role.FRONTEND):
        doc = proposal(role, context["source"])
        if role == Role.BACKEND and "database" in context:
            doc = doc.model_copy(update={"content": context["source"][engineering.SERVER] + SERVER})
    else:
        return scripted(role, context, timeout)
    return codex.Attempt(role=role), doc.model_dump_json()


@pytest.mark.parametrize("database", [True, False])
def test_concurrent_invocations_and_join(monkeypatch, database):
    run = start(monkeypatch, database)
    barrier = Barrier(2, timeout=4)

    def concurrent(role, context, timeout):
        assert "backend" not in context and "frontend" not in context
        barrier.wait()
        return worker(role, context, timeout)

    monkeypatch.setattr(codex, "invoke", concurrent)
    monkeypatch.setattr(baseline, "run_checks", lambda *args: None)
    run = run.advance()
    monkeypatch.setattr(codex, "invoke", worker)
    if database:
        assert run.pilot.optimization == PLAN
        assert run.stage == Role.DATABASE
        assert engineering.SQL not in engineering.snapshot(run.history)
        run = Run.model_validate_json(run.model_dump_json()).advance()
        assert run.stage == Role.BACKEND
        assert engineering.SQL in engineering.snapshot(run.history)
        run = run.advance()
    assert run.stage == "built"
    assert run.latest(Role.FRONTEND).inputs == (1, 2, 3)
    assert baseline.digest(engineering.snapshot(run.history)) == run.history[-1].document.candidate
    reviewed = run.model_copy(update={"stage": "test-verifier"}).advance().advance()
    assert reviewed.ready()
    assert reviewed.used == (9 if database else 7)
    if database:
        assert engineering.SQL in review.reviewed_files(reviewed.history)


def test_partial_failure_and_retry(monkeypatch):
    run = start(monkeypatch, True)
    monkeypatch.setattr(baseline, "run_checks", lambda *args: None)

    def fail(role, *args):
        if role == Role.DATABASE:
            return codex.Attempt(role=role), "{}"
        return worker(role, *args)

    monkeypatch.setattr(codex, "invoke", fail)
    blocked = run.advance()
    assert blocked.waiting == "blocked" and blocked.pilot.optimization is None
    assert blocked.latest(Role.FRONTEND).revision == 4
    monkeypatch.setattr(codex, "invoke", worker)
    retried = decide(blocked, "retry").advance()
    assert retried.used == 6 and retried.pilot.optimization == PLAN
    assert retried.history == blocked.history


def test_budget_and_reverse_order(monkeypatch):
    run = start(monkeypatch, budget=4, dependencies={Role.BACKEND: (Role.FRONTEND,)})
    monkeypatch.setattr(codex, "invoke", worker)
    monkeypatch.setattr(baseline, "run_checks", lambda *args: None)
    paused = run.advance()
    assert paused.waiting == "budget" and paused.stage == Role.BACKEND
    assert paused.used == 4
    assert decide(paused, "extend", budget=5).advance().stage == "built"


@pytest.mark.parametrize(
    "deps",
    [
        {Role.BACKEND: (Role.FRONTEND,), Role.FRONTEND: (Role.BACKEND,)},
        {Role.BACKEND: (Role.DATABASE,)},
        {Role.BACKEND: (Role.VERIFIER,)},
    ],
)
def test_invalid_dependencies(monkeypatch, deps):
    with pytest.raises(ValueError):
        start(monkeypatch, dependencies=deps)


@pytest.mark.skipif(os.getenv("FACTORY_DOCKER_TEST") != "1", reason="requires local Docker")
def test_real_migration_and_export(monkeypatch):
    run = start(monkeypatch, True)
    monkeypatch.setattr(codex, "invoke", worker)
    built = run.advance().advance().advance()
    assert built.stage == "built", built.pilot.attempts
    assert built.model_copy(update={"stage": "test-verifier"}).advance().advance().ready()
    with pytest.raises(baseline.CheckFailed):
        baseline.run_checks(
            {
                engineering.SQL: SQL.replace("account,status", "status,account"),
                "_contract.py": "COLUMNS=['account','status']\n" + engineering.MIGRATION_CHECK,
            },
            30,
            "_contract.py",
        )
