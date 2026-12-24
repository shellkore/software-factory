"""Loopback-only UI. The browser can request workflow commands, never shell commands."""

import getpass
import json
import logging
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from pydantic import Field, ValidationError

from . import baseline, engineering, personas, publication, review
from .contracts import MODEL, Record, Role, Scope
from .operations import command, execute, new_run, session, start_run
from .workflow import Run

WEB = Path(__file__).with_name("web")
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/art.js": ("art.js", "text/javascript"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}
LOG = logging.getLogger(__name__)


class Start(Record):
    mode: Literal["demo", "plan", "build"]
    label: str = Field("", max_length=80)
    budget: int = Field(ge=1, le=1000)
    timeout: int = Field(default=240, ge=1, le=3600)
    short_export: bool = False


class Action(Record):
    id: str = Field(pattern=r"^[\da-f]{32}$")
    version: str
    action: Literal["approve", "answer", "revise", "extend", "retry", "cancel", "verify", "resume"]
    ticket: str | None = None
    comment: str = Field("", max_length=2000)
    scope: Scope | None = None
    budget: int | None = Field(None, ge=1, le=1000)


def threads(graph):
    # LangGraph exposes individual thread history, but no distinct-thread index.
    saver = graph.checkpointer
    saver.setup()
    return [
        row[0]
        for row in saver.conn.execute(
            "SELECT thread_id FROM checkpoints WHERE checkpoint_ns='' "
            "GROUP BY thread_id ORDER BY MAX(checkpoint_id) DESC"
        )
    ]


def describe(role):
    try:
        person = personas.load_persona(role)
        return {
            "role": role,
            "name": person.name,
            "description": person.description,
            "model": person.model,
            "effort": person.model_reasoning_effort,
            "revision": person.revision,
        }
    except baseline.Blocked as error:
        return {"role": role, "name": personas.agent_name(role), "problem": str(error)}


def summary(run, snapshot, active):
    mode = ("build" if run.pilot.implement else "plan") if run.pilot else "demo"
    try:
        ready = run.ready()
    except baseline.Blocked, ValueError:
        ready = False
    return {
        "id": run.id,
        "label": run.label or "Export filtered results as CSV",
        "mode": mode,
        "stage": run.stage,
        "gate": run.waiting if snapshot.interrupts and not active else None,
        "interrupted": bool(snapshot.next and not snapshot.interrupts and not active),
        "ready": ready,
        "changed": run.stage != Role.WRITER
        and any(h.document.role == Role.BACKEND for h in engineering.current_build(run.history)),
        "updated": snapshot.created_at,
        "version": snapshot.config["configurable"]["checkpoint_id"],
        "used": run.used,
        "budget": run.budget,
        "active": active,
    }


def details(graph, run, snapshot, info):
    # Old CLI records don't have per-role timestamps. The first checkpoint
    # containing a handoff is the time that the coordinator accepted it.
    times = {}
    for record in graph.checkpointer.list({"configurable": {"thread_id": run.id}}):
        checkpoint = record.checkpoint
        state = checkpoint["channel_values"].get("run")
        if state:
            times[len(state.get("history", []))] = checkpoint["ts"]
    current = engineering.current_build(run.history)
    patch = None
    problem = None
    try:
        if run.pilot and info["changed"]:
            if current[-1].document.role in (Role.VALIDATOR, Role.VERIFIER):
                files = review.reviewed_files(run.history)
            else:
                files = engineering.snapshot(run.history)
            if run.stage == "complete":
                files = publication.approved_files(run)
            patch = engineering.patch(files)
    except baseline.Blocked, ValueError:
        problem = "The saved evidence is incomplete or stale. Check the run history."
    return {
        **info,
        "started": times.get(0),
        "times": times,
        "request": run.request,
        "repository": run.profile.repository,
        "scope": run.scope,
        "patch": patch,
        "problem": problem,
        "shortExport": run.short_export,
        "ticket": snapshot.interrupts[0].id if info["gate"] else None,
        "history": [
            h.model_dump(mode="json", exclude={"document": {"content"}}) for h in run.history
        ],
        "attempts": [a.model_dump(mode="json") for a in run.pilot.attempts] if run.pilot else [],
        "decisions": [d.model_dump(mode="json") for d in run.decisions],
    }


class Dashboard:
    """One operator and one background assignment at a time. Reads remain available."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job = None
        self.failure = None
        with session("") as (graph, _):
            empty = not threads(graph)
        if empty:
            start_run(new_run("demo", 7))

    def state(self, selected=None):
        with self.lock:
            job, failure = self.job, self.failure
        rows = []
        detail = None
        with session("") as (graph, _):
            for rid in threads(graph):
                snapshot = graph.get_state({"configurable": {"thread_id": rid}})
                if not snapshot.values or "run" not in snapshot.values:
                    continue
                run = Run.model_validate(snapshot.values["run"])
                info = summary(run, snapshot, bool(job and rid == job["id"]))
                rows.append(info)
                if rid == selected or (not selected and len(rows) == 1):
                    detail = details(graph, run, snapshot, info)
        return {
            "runs": rows,
            "current": detail,
            "job": job,
            "failure": failure,
            "agents": [describe(role) for role in Role],
            "model": MODEL,
            "user": getpass.getuser(),
        }

    def submit(self, request):
        with self.lock:
            if self.job:
                raise ValueError("An assignment is already running.")
            if isinstance(request, Start):
                rid = uuid4().hex
                job = {"id": rid, "action": "start", "mode": request.mode, "label": request.label}
            else:
                rid = request.id
                with session(rid) as (graph, config):
                    self.checked_command(graph, config, request)
                job = {"id": rid, "action": request.action}
            self.failure = None
            self.job = job
            self.pool.submit(self._work, rid, request)
            return {"id": rid}

    @staticmethod
    def checked_command(graph, config, request):
        snapshot = graph.get_state(config)
        if (
            not snapshot.values
            or snapshot.config["configurable"]["checkpoint_id"] != request.version
        ):
            raise ValueError("This run changed. Refresh before deciding.")
        run = Run.model_validate(snapshot.values["run"])
        return command(run, snapshot, **request.model_dump(exclude={"id", "version"}))

    def _work(self, rid, request):
        error = None
        try:
            if isinstance(request, Start):
                start_run(
                    new_run(
                        request.mode,
                        request.budget,
                        request.timeout,
                        run_id=rid,
                        label=request.label.strip(),
                        short_export=request.short_export,
                    )
                )
            else:
                with session(rid) as (graph, config):
                    execute(graph, config, self.checked_command(graph, config, request))
        except baseline.Blocked as exc:
            error = str(exc)
        except Exception:
            LOG.exception("Worker stopped for run %s", rid)
            error = "The operation stopped. Inspect the terminal and refresh before retrying."
        finally:
            with self.lock:
                self.failure = {"id": rid, "message": error} if error else None
                self.job = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # The browser polls frequently. Keep the terminal for operational errors.
        pass

    def send(self, status, payload, mime="application/json"):
        if mime == "application/json":
            payload = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(payload)

    def authorized(self, api):
        port = self.server.server_port
        host = self.headers.get("Host")
        return (
            host in (f"127.0.0.1:{port}", f"localhost:{port}")
            and self.headers.get("Origin", "http://" + host) == "http://" + host
            and (not api or self.headers.get("X-Factory-Token") == self.server.token)
        )

    def do_GET(self):
        url = urlsplit(self.path)
        if not self.authorized(url.path not in STATIC):
            return self.send(403, {"error": "Open the dashboard from the local server."})
        if url.path in STATIC:
            filename, mime = STATIC[url.path]
            data = (WEB / filename).read_bytes()
            return self.send(
                200, data.replace(b"__SESSION_TOKEN__", self.server.token.encode()), mime
            )
        if url.path != "/api/state":
            return self.send(404, {"error": "Unknown endpoint"})
        try:
            state = self.server.app.state(parse_qs(url.query).get("run", [None])[0])
        except Exception:
            LOG.exception("Could not load run history")
            return self.send(500, {"error": "Unable to read SQLite history. Check the terminal."})
        self.send(200, state)

    def do_POST(self):
        if not self.authorized(True):
            return self.send(403, {"error": "Reload the dashboard to reconnect."})
        schema = {"/api/runs": Start, "/api/actions": Action}.get(self.path)
        if not schema:
            return self.send(404, {"error": "Unknown endpoint"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a small JSON request.")
            request = schema.model_validate_json(self.rfile.read(length), strict=True)
            receipt = self.server.app.submit(request)
        except ValidationError:
            return self.send(400, {"error": "Check the action, budget and form fields."})
        except (baseline.Blocked, ValueError) as exc:
            return self.send(409, {"error": str(exc)})
        self.send(202, receipt)


@contextmanager
def server(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as httpd:
        httpd.token = secrets.token_hex(24)
        httpd.app = Dashboard()
        try:
            yield httpd
        finally:
            httpd.app.pool.shutdown()
