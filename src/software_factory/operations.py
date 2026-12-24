"""Shared commands for terminal and local browser operators."""

import getpass
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from langsmith import tracing_context

from . import baseline, codex, demo, planning, product
from .contracts import Decision
from .product import ProductRun
from .repositories import catalog
from .workflow import Run, workflow


def database() -> Path:
    return Path(os.environ.get("FACTORY_DB", Path.home() / ".software-factory" / "demo.sqlite3"))


@contextmanager
def session(run_id: str):
    path = database()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tracing_context(enabled=False), SqliteSaver.from_conn_string(str(path)) as saver:
        yield workflow(saver), {"configurable": {"thread_id": run_id}}


def new_run(
    mode: str,
    budget: int,
    timeout: int = 240,
    *,
    label: str = "",
    short_export: bool = False,
    with_database: bool = False,
    run_id: str | None = None,
    product_name: str = "",
    repositories: tuple[str, ...] = (),
    request: str = "",
    catalog_version: str = "",
) -> Run | ProductRun:
    run_id = run_id or uuid4().hex
    if mode in ("product-plan", "product-build"):
        spec = catalog(database()).get(product_name)
        if not spec or (
            catalog_version and catalog_version != baseline.digest(spec.model_dump(mode="json"))
        ):
            raise baseline.Blocked(
                "Unknown or changed catalog. Reload the product before starting."
            )
        return product.create(
            spec, repositories, request, mode == "product-build", run_id, label, budget, timeout
        )
    if product_name or repositories or request:
        raise baseline.Blocked("Select a product workflow to use a repository catalog")
    if mode == "demo":
        return Run(id=run_id, label=label, profile=demo.profile(budget), short_export=short_export)
    if mode not in ("build", "plan"):
        raise ValueError("Unknown workflow")
    report = baseline.check(timeout)
    codex.executable()
    return Run(
        id=run_id,
        label=label,
        profile=planning.profile(budget, with_database),
        request="Export filtered results as CSV using an indexed SQLite results table."
        if with_database
        else "Let users export filtered results as CSV.",
        pilot=planning.Pilot(baseline=report, timeout=timeout, implement=mode == "build"),
    )


def start_run(run: Run | ProductRun):
    with session(run.id) as (graph, config):
        graph.invoke({"run": run.model_dump(mode="json")}, config)


def command(
    run: Run | ProductRun,
    snapshot,
    action: str,
    *,
    ticket: str | None = None,
    scope: str | None = None,
    budget: int | None = None,
    comment: str = "",
):
    """Check the current gate before submitting anything to the checkpointer."""
    if action == "verify":
        if (
            isinstance(run, ProductRun)
            or not run.pilot
            or not run.pilot.implement
            or run.stage != "built"
            or snapshot.next
        ):
            raise ValueError("Expected a finished build")
        return run.model_copy(update={"stage": run.next_step()})
    if action == "resume":
        if not snapshot.next or snapshot.interrupts:
            raise ValueError("This run is not interrupted")
        return None
    if not snapshot.interrupts or ticket != snapshot.interrupts[0].id:
        raise ValueError("Stale ticket or no pending decision")
    decision = Decision(
        actor=getpass.getuser(),
        at=datetime.now(UTC),
        gate=run.waiting,
        ticket=ticket,
        revision=run.revision,
        action=action,
        scope=scope,
        budget=budget,
        comment=comment,
    )
    run.decide(decision)
    return Command(resume={ticket: decision.model_dump(mode="json")})


def execute(graph, config, operation):
    if isinstance(operation, Run):
        graph.update_state(config, {"run": operation.model_dump(mode="json")}, as_node="operator")
        operation = None
    graph.invoke(operation, config)
