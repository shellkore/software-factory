"""Terminal controls for sample planning, builds, verification and draft publication."""

import getpass
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import typer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from langsmith import tracing_context

from . import baseline, codex, demo, engineering, personas, planning, publication, review
from .contracts import Decision, Role
from .workflow import Run, workflow

app = typer.Typer(
    no_args_is_help=True, help="Plan, build, verify and review the sample with local Codex agents."
)


def database() -> Path:
    return Path(os.environ.get("FACTORY_DB", Path.home() / ".software-factory" / "demo.sqlite3"))


@contextmanager
def session(run_id: str):
    path = database()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tracing_context(enabled=False), SqliteSaver.from_conn_string(str(path)) as saver:
        yield workflow(saver), {"configurable": {"thread_id": run_id}}


def load(graph, config):
    snapshot = graph.get_state(config)
    if not snapshot.values:
        raise typer.BadParameter("Unknown run ID")
    return Run.model_validate(snapshot.values["run"]), snapshot


def display(graph, config, as_json=False):
    run, snapshot = load(graph, config)
    ticket = snapshot.interrupts[0].id if snapshot.interrupts else None
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "mode": "local-codex" if run.pilot else "offline-demo",
                    "run": run.model_dump(mode="json"),
                    "ticket": ticket,
                    "gate": run.waiting,
                },
                indent=2,
            )
        )
        return

    mode = "LOCAL CODEX" if run.pilot else "OFFLINE DEMO"
    typer.echo(f"{mode} | {run.id} | {run.waiting or run.stage}")
    if run.pilot:
        typer.echo(f"{run.profile.model} | {run.pilot.baseline.tests} baseline checks passed")
        for a in run.pilot.attempts:
            typer.echo(f"  {a.role}  {a.usage or 'usage unavailable'}")
            if a.problem:
                typer.echo(f"  {a.problem}")
    else:
        typer.echo("Simulated data only. No source changes, model calls, or publication.")
    typer.echo(f"{run.request}    Steps used: {run.used}/{run.budget}")
    for h in run.history:
        doc = h.document
        typer.echo(f"\n#{h.revision} {doc.role}  inputs {list(h.inputs)}")
        if doc.role == Role.WRITER:
            typer.echo(f"  {doc.outcome}")
            for c in doc.criteria:
                typer.echo(f"  {c.id}  {c.expected}")
            typer.echo(f"  Excludes: {', '.join(doc.exclusions)}")
            if doc.replaces:
                typer.echo(f"  Retired: {', '.join(doc.replaces)}")
        elif doc.role == Role.MANAGER:
            typer.echo(f"  {doc.interface}")
            for task in doc.tasks:
                typer.echo(
                    f"  {task.owner} ({', '.join(task.criteria)}) {', '.join(task.paths)}"
                    f" [{task.check}] {task.instructions}"
                )
            typer.echo(f"  Risk: {doc.risk} Rollback: {doc.rollback}")
        elif doc.role == Role.RESEARCHER:
            for line in (*doc.observations, *doc.questions):
                typer.echo(f"  {line}")
        elif doc.role == Role.VERIFIER:
            typer.echo(f"  {doc.candidate}")
            for check in doc.checks:
                typer.echo(f"  {check.name} exit {check.exit_code} | {check.observation}")
            for row in doc.results:
                typer.echo(f"  {row.criterion} {row.result.upper()} {row.test} - {row.observed}")
        elif doc.role == Role.VALIDATOR:
            typer.echo(f"  {doc.candidate} | {len(doc.findings)} findings")
            for f in doc.findings:
                typer.echo(
                    f"  {f.severity} {f.criterion} -> {f.owner}: {f.evidence} {f.correction}"
                )
        else:
            typer.echo(f"  {', '.join(doc.paths)} | {doc.summary} {doc.interface}")
            if doc.candidate:
                typer.echo(f"  {doc.candidate} passed {', '.join(doc.checks)}")
        for d in run.decisions:
            if d.revision == h.revision:
                typer.echo(f"  [{d.actor} {d.action} {d.gate}] {d.scope or ''} {d.comment}")

    if run.pilot and run.stage in ("review", "complete"):
        typer.echo(engineering.patch(review.reviewed_files(run.history)), color=False)
    if ticket:
        prefix = f"factory decide {run.id} {ticket}"
        if run.waiting == "question":
            typer.echo(f"{prefix} answer --scope all")
            typer.echo(f"{prefix} answer --scope page")
        elif run.waiting == "blocked":
            typer.echo(f"After checking the error and remaining usage: {prefix} retry")
        elif run.waiting == "budget":
            typer.echo(f"\nBudget exhausted. {prefix} extend --budget {run.budget + 1}")
        else:
            if run.stage != "review" or run.ready():
                typer.echo(f"\n{prefix} approve")
            else:
                typer.echo("\nReview blocked. Check the findings above.")
            other = "page" if run.scope == "all" else "all"
            typer.echo(f"{prefix} revise --scope {other}")
        typer.echo(f"{prefix} cancel")
    elif snapshot.next:
        typer.echo(f"Interrupted. Continue with factory resume {run.id}")
    elif run.stage == "planned":
        typer.echo("Brief approved. Planning complete. No target changes or publication.")
    elif run.stage == "built":
        typer.echo(engineering.patch(engineering.snapshot(run.history)), color=False)
        typer.echo(f"Verify with factory verify {run.id}")
    elif run.pilot and run.stage == "complete":
        typer.echo(
            "Approved for local export. Publishing requires a separate target-specific approval."
        )


def preflight(timeout: int):
    typer.echo(f"Bundled sample only: {', '.join(baseline.FILES)}")
    try:
        report = baseline.check(timeout)
    except baseline.Blocked as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"{report.tests} baseline checks passed | snapshot {report.snapshot}")
    return report


@app.command()
def agents():
    """Validate and list the seven project personas without starting Codex."""
    try:
        for role in Role:
            persona = personas.load_persona(role)
            mode = (
                "live build"
                if role in (Role.BACKEND, Role.FRONTEND)
                else ("live review" if role in (Role.VERIFIER, Role.VALIDATOR) else "live planning")
            )
            typer.echo(f"{persona.name} | {mode} | {persona.model} | {persona.revision[:12]}")
    except baseline.Blocked as error:
        raise typer.BadParameter(str(error)) from error


@app.command("baseline")
def check_sample(timeout: int = typer.Option(30, min=1)):
    """Run the isolated sample baseline without calling a model."""
    preflight(timeout)


@app.command()
def seed(folder: Path):
    """Write a clean sample for a separate pilot repository. No remote operations."""
    try:
        files = baseline.read_sample()
        folder.mkdir(parents=True, exist_ok=False)
        for name, content in files.items():
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content.encode())
    except (OSError, baseline.Blocked) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"Sample {baseline.DIGEST} written to {folder}")


@app.command()
def plan(
    budget: int = typer.Option(
        ..., min=1, help="Maximum local Codex attempts, including failures."
    ),
    timeout: int = typer.Option(120, min=1, help="Timeout in seconds per process."),
):
    """Start read-only CSV planning with your signed-in local Codex CLI."""
    start_pilot(budget, timeout, False)


@app.command()
def build(budget: int = typer.Option(..., min=1), timeout: int = typer.Option(240, min=1)):
    """Plan, then authorize scoped Codex engineer proposals at brief approval."""
    start_pilot(budget, timeout, True)


def start_pilot(budget: int, timeout: int, implement: bool):
    report = preflight(timeout)
    try:
        typer.echo(f"Local Codex: {codex.executable()}")
    except baseline.Blocked as error:
        raise typer.BadParameter(str(error)) from error
    run = Run(
        id=uuid4().hex,
        profile=planning.profile(budget),
        pilot=planning.Pilot(baseline=report, timeout=timeout, implement=implement),
    )
    typer.echo(f"Starting {run.id} using {run.profile.model} with hosted inference.")
    with session(run.id) as (graph, config):
        graph.invoke({"run": run.model_dump(mode="json")}, config)
        display(graph, config)


@app.command("demo")
def start(
    budget: int = typer.Option(7, min=1, help="Total simulated agent steps."),
    short_export: bool = typer.Option(False, help="Simulate an export capped at 20 rows."),
):
    """Start the CSV example and stop for the first decision."""
    run = Run(id=uuid4().hex, profile=demo.profile(budget), short_export=short_export)
    with session(run.id) as (graph, config):
        graph.invoke({"run": run.model_dump(mode="json")}, config)
        display(graph, config)


@app.command()
def verify(run_id: str):
    """Run the test verifier and validator against a finished build."""
    with session(run_id) as (graph, config):
        run, snapshot = load(graph, config)
        if not run.pilot or not run.pilot.implement or run.stage != "built" or snapshot.next:
            raise typer.BadParameter("Expected a finished build")
        run = run.model_copy(update={"stage": Role.VERIFIER.value})
        graph.update_state(config, {"run": run.model_dump(mode="json")}, as_node="operator")
        graph.invoke(None, config)
        display(graph, config)


@app.command()
def export(run_id: str, folder: Path):
    """Write the approved patch and local review packet into a new directory."""
    with session(run_id) as (graph, config):
        run, _ = load(graph, config)
    try:
        typer.echo(str(publication.export(run, folder)))
    except (OSError, baseline.Blocked, ValueError) as error:
        raise typer.BadParameter(str(error)) from error


@app.command()
def publish(run_id: str, repo: str, approve: str | None = None):
    """Preview a draft PR. Supply the preview digest to publish or resume."""
    with session(run_id) as (graph, config):
        run, _ = load(graph, config)
    try:
        preview, url = publication.publish(run, publication.Target(repo=repo), database(), approve)
    except (baseline.Blocked, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    if url:
        typer.echo(f"Draft PR {url}")
    else:
        typer.echo(preview.model_dump_json(indent=2))
        typer.echo(
            f"To approve this draft: factory publish {run_id} {repo} --approve {preview.approval}"
        )


@app.command()
def show(run_id: str, as_json: bool = typer.Option(False, "--json")):
    """Inspect a saved run. Use --json for the complete local review packet."""
    with session(run_id) as (graph, config):
        display(graph, config, as_json)


@app.command()
def resume(run_id: str):
    """Continue an interrupted process, stopping at any pending decision."""
    with session(run_id) as (graph, config):
        _, snapshot = load(graph, config)
        if snapshot.next and not snapshot.interrupts:
            graph.invoke(None, config)
        display(graph, config)


@app.command()
def decide(
    run_id: str,
    ticket: str,
    action: str,
    scope: str | None = None,
    budget: int | None = None,
    comment: str = "",
):
    """Apply an action to the pending ticket printed by show."""
    with session(run_id) as (graph, config):
        run, snapshot = load(graph, config)
        if not snapshot.interrupts or ticket != snapshot.interrupts[0].id:
            raise typer.BadParameter("Stale ticket or no pending decision")
        try:
            decision = Decision(
                actor=getpass.getuser(),
                at=datetime.now(UTC),
                gate=run.waiting,
                ticket=ticket,
                revision=len(run.history),
                action=action,
                scope=scope,
                budget=budget,
                comment=comment,
            )
            # Validate before passing the answer to the checkpointer. Invalid
            # answers must leave the pending interrupt available for another try.
            run.decide(decision)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        graph.invoke(Command(resume={ticket: decision.model_dump(mode="json")}), config)
        display(graph, config)
