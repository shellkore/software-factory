"""Terminal controls for sample planning, builds, verification and draft publication."""

import json
from pathlib import Path
from typing import Annotated

import typer

from . import baseline, codex, engineering, personas, publication, review
from .contracts import Role
from .operations import command, database, execute, new_run, session
from .product import ProductRun
from .repositories import Product, catalog
from .workflow import load_run

app = typer.Typer(
    no_args_is_help=True,
    help="Plan product changes across repositories or build and verify the bundled sample.",
)


@app.command()
def ui(port: int = typer.Option(8787, min=1, max=65535)):
    """Serve the local dashboard on 127.0.0.1."""
    from .dashboard import server

    try:
        with server(port) as httpd:
            typer.echo(f"Software Factory at http://127.0.0.1:{port} (Ctrl+C to stop)")
            httpd.serve_forever()
    except OSError as error:
        raise typer.BadParameter(str(error)) from error


def load(graph, config):
    snapshot = graph.get_state(config)
    if not snapshot.values:
        raise typer.BadParameter("Unknown run ID")
    return load_run(snapshot.values["run"]), snapshot


def display(graph, config, as_json=False):
    run, snapshot = load(graph, config)
    ticket = snapshot.interrupts[0].id if snapshot.interrupts else None
    if isinstance(run, ProductRun):
        return display_product(run, snapshot, ticket, as_json)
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
    if run.pilot and run.pilot.optimization:
        typer.echo(f"Query optimization: {run.pilot.optimization.model_dump_json()}")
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
                    f" [{task.check}] after {', '.join(task.depends_on) or 'approval'}: {task.instructions}"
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


def display_product(run, snapshot, ticket, as_json):
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "mode": "product-build" if run.implement else "product-plan",
                    "ticket": ticket,
                    "gate": run.waiting,
                    "run": run.model_dump(mode="json", exclude={"repos": {"__all__": {"sources"}}}),
                },
                indent=2,
            )
        )
        return
    typer.echo(
        f"PRODUCT | {run.id} | {run.product} | {run.waiting or run.stage} | {run.used}/{run.budget}"
    )
    typer.echo(run.request)
    for repo in run.metadata():
        typer.echo(
            f"{repo['id']}  {repo['url']}  {repo['commit'] or 'metadata only'}  {', '.join(repo['owners'])}"
        )
    for doc in (run.research, run.story, run.brief):
        if doc:
            typer.echo(doc.model_dump_json(indent=2))
    for attempt in run.attempts:
        if attempt.problem:
            typer.echo(f"{attempt.role} {attempt.task} {attempt.repository} | {attempt.problem}")
    if run.deliveries:
        for name, patch in run.patches().items():
            typer.echo(f"--- Repository {name} ---")
            typer.echo(patch, color=False)
        typer.echo("Patch applicability checked. Project tests have not run.")
    if ticket:
        prefix = f"factory decide {run.id} {ticket}"
        if run.waiting == "budget":
            typer.echo(f"{prefix} extend --budget {run.budget + 1}")
        elif run.waiting == "blocked":
            typer.echo(f"{prefix} retry")
        else:
            if run.waiting == "brief" and run.brief.new_repositories:
                typer.echo(
                    "Approval includes proposed repository boundaries. No remote repositories will be created."
                )
            typer.echo(f"{prefix} approve")
            typer.echo(f'{prefix} revise --comment "Describe changes"')
        typer.echo(f"{prefix} cancel")
    elif snapshot.next:
        typer.echo(f"factory resume {run.id}")
    elif run.stage == "complete":
        typer.echo(f"factory export {run.id} OUTPUT_FOLDER")


@app.command("configure")
def configure_product(file: Path, replace: bool = typer.Option(False, "--replace")):
    """Register a product and its repositories from a JSON file."""
    try:
        spec = Product.model_validate_json(file.read_bytes())
        catalog(database(), spec, replace)
    except (OSError, ValueError, baseline.Blocked) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Saved {spec.name} with {len(spec.repositories)} repositories.")


@app.command("products")
def products():
    """Show saved catalogs without reading repository contents."""
    typer.echo(
        json.dumps([p.model_dump(mode="json") for p in catalog(database()).values()], indent=2)
    )


@app.command("product")
def start_product(
    name: str,
    request: str,
    repo: Annotated[
        list[str] | None, typer.Option("--repo", help="Repeat to limit the selected repositories.")
    ] = None,
    build: bool = typer.Option(False, "--build", help="Generate patches after approval."),
    budget: int = typer.Option(12, min=1),
    timeout: int = typer.Option(240, min=1),
):
    """Send selected catalog metadata and listed Git blobs to hosted Codex for a product run."""
    try:
        run = new_run(
            "product-build" if build else "product-plan",
            budget,
            timeout,
            product_name=name,
            repositories=tuple(repo or ()),
            request=request,
        )
        typer.echo(
            f"Starting {run.id}. Sharing selected repository metadata and listed committed files with hosted Codex."
        )
        with session(run.id) as (graph, config):
            graph.invoke({"run": run.model_dump(mode="json")}, config)
            display(graph, config)
    except (ValueError, baseline.Blocked) as exc:
        raise typer.BadParameter(str(exc)) from exc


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
    """Validate and list the eight project personas without starting Codex."""
    try:
        for role in Role:
            persona = personas.load_persona(role)
            mode = (
                "live build"
                if role in (Role.DATABASE, Role.BACKEND, Role.FRONTEND)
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
def build(
    database: bool = typer.Option(
        False,
        "--database",
        help="Plan and check an indexed SQLite migration before backend work. Allow nine attempts for review.",
    ),
    budget: int = typer.Option(..., min=1),
    timeout: int = typer.Option(240, min=1),
):
    """Plan, then authorize scoped Codex engineer proposals at brief approval."""
    start_pilot(budget, timeout, True, database)


def start_pilot(budget: int, timeout: int, implement: bool, database=False):
    typer.echo(f"Bundled sample only: {', '.join(baseline.FILES)}")
    try:
        run = new_run("build" if implement else "plan", budget, timeout, with_database=database)
        typer.echo(
            f"{run.pilot.baseline.tests} baseline checks passed | snapshot {run.profile.base}"
        )
        typer.echo(f"Local Codex: {codex.executable()}")
    except baseline.Blocked as error:
        raise typer.BadParameter(str(error)) from error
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
    run = new_run("demo", budget, short_export=short_export)
    with session(run.id) as (graph, config):
        graph.invoke({"run": run.model_dump(mode="json")}, config)
        display(graph, config)


@app.command()
def verify(run_id: str):
    """Run the test verifier and validator against a finished build."""
    with session(run_id) as (graph, config):
        run, snapshot = load(graph, config)
        try:
            operation = command(run, snapshot, "verify")
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        execute(graph, config, operation)
        display(graph, config)


@app.command()
def export(run_id: str, folder: Path):
    """Write the approved patch and local review packet into a new directory."""
    with session(run_id) as (graph, config):
        run, _ = load(graph, config)
    try:
        typer.echo(
            str(
                run.export(folder)
                if isinstance(run, ProductRun)
                else publication.export(run, folder)
            )
        )
    except (OSError, baseline.Blocked, ValueError) as error:
        raise typer.BadParameter(str(error)) from error


@app.command()
def publish(run_id: str, repo: str, approve: str | None = None):
    """Preview a draft PR. Supply the preview digest to publish or resume."""
    with session(run_id) as (graph, config):
        run, _ = load(graph, config)
    try:
        if isinstance(run, ProductRun):
            raise baseline.Blocked("Product runs export local patches only.")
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
        try:
            if action in ("resume", "verify"):
                raise ValueError("Expected a decision")
            operation = command(
                run, snapshot, action, ticket=ticket, scope=scope, budget=budget, comment=comment
            )
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        execute(graph, config, operation)
        display(graph, config)
