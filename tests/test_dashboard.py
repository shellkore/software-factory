"""Exercise the real HTTP boundary, SQLite history and a scripted build."""

import json
import os
import threading
import time
from http.client import HTTPConnection

import pytest
from test_engineering import scripted
from typer.testing import CliRunner

from software_factory import baseline, codex
from software_factory.cli import app
from software_factory.dashboard import server


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "run.db"))
    monkeypatch.setattr(baseline, "run_checks", lambda *a: None)
    monkeypatch.setattr(codex, "executable", lambda: "codex")
    monkeypatch.setattr(codex, "invoke", scripted)


@pytest.fixture
def dashboard(local):
    with server(0) as httpd:
        worker = threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield httpd
        finally:
            httpd.shutdown()
            worker.join()


def request(httpd, path="/api/state", body=None, status=200, headers=None):
    conn = HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
    meta = {"Content-Type": "application/json", "X-Factory-Token": httpd.token}
    conn.request(
        "GET" if body is None else "POST",
        path,
        None if body is None else json.dumps(body),
        meta | (headers or {}),
    )
    response = conn.getresponse()
    content = response.read()
    conn.close()
    assert response.status == status, content
    if response.headers.get_content_type() == "application/json":
        return json.loads(content)
    return content


def wait(httpd, rid):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        state = request(httpd, "/api/state?run=" + rid)
        if not state["job"]:
            assert state["failure"] is None
            return state["current"]
        time.sleep(0.03)
    pytest.fail("Dashboard did not return to a decision point")


def submit(httpd, run, action, status=202, **options):
    payload = {key: run[key] for key in ("id", "version", "ticket")}
    request(httpd, "/api/actions", dict(payload, action=action, **options), status)
    if status == 202:
        return wait(httpd, run["id"])


def test_local_boundary_and_static_files(dashboard):
    assert dashboard.server_address[0] == "127.0.0.1"
    assert dashboard.token.encode() in request(dashboard, "/")
    for name in ("style.css", "mark.svg", "app.js", "art.js"):
        assert request(dashboard, "/" + name)
    request(dashboard, "/../dashboard.py", status=404)
    for headers in (
        {"Host": "unrelated.test"},
        {"Origin": "http://other.test"},
        {"X-Factory-Token": ""},
    ):
        request(dashboard, status=403, headers=headers)
        request(dashboard, "/api/runs", {"mode": "demo", "budget": 7}, 403, headers)
    request(dashboard, "/api/runs", {"mode": "build", "budget": 0}, 400)
    request(dashboard, "/api/runs", {"mode": "build", "budget": 7, "command": "anything"}, 400)
    assert len(request(dashboard)["runs"]) == 1


def test_cli_and_browser_share_decisions_and_reject_replay(dashboard):
    state = request(dashboard)
    assert len(state["agents"]) == 7
    initial = state["current"]
    assert initial["mode"] == "demo" and initial["gate"] == "story"
    assert initial["times"]["2"]
    submit(dashboard, initial | {"ticket": "wrong"}, "approve", 409)
    result = CliRunner().invoke(app, ["decide", initial["id"], initial["ticket"], "approve"])
    assert result.exit_code == 0
    submit(dashboard, initial, "approve", 409)
    brief = request(dashboard)["current"]
    changed = submit(dashboard, brief, "revise", scope="page", comment="One page")
    assert changed["gate"] == "story" and changed["scope"] == "page"
    submit(dashboard, changed, "cancel")
    shown = CliRunner().invoke(app, ["show", initial["id"], "--json"])
    run = json.loads(shown.output)["run"]
    assert run["stage"] == "cancelled"
    assert run["decisions"][-2]["comment"] == "One page"
    with server(0) as reopened:
        assert len(reopened.app.state()["runs"]) == 1


def test_blocked_review_and_extension(dashboard):
    rid = request(dashboard, "/api/runs", {"mode": "demo", "budget": 2, "short_export": True}, 202)[
        "id"
    ]
    budget = submit(dashboard, wait(dashboard, rid), "approve")
    assert budget["gate"] == "budget"
    submit(dashboard, budget, "approve", 409)
    brief = submit(dashboard, budget, "extend", budget=7)
    review = submit(dashboard, brief, "approve")
    assert review["gate"] == "review" and not review["ready"]
    submit(dashboard, review, "approve", 409)
    assert wait(dashboard, rid)["ticket"] == review["ticket"]
    paused = submit(dashboard, review, "revise", scope="page")
    assert not paused["changed"]
    revised = submit(dashboard, paused, "extend", budget=14)
    assert revised["gate"] == "story" and not revised["changed"]
    assert revised["patch"] is None


def test_progress_and_reviewed_patch(dashboard, monkeypatch):
    running = threading.Event()
    release = threading.Event()

    def slow(*args):
        running.set()
        assert release.wait(10)
        return scripted(*args)

    monkeypatch.setattr(codex, "invoke", slow)
    payload = {"mode": "build", "budget": 7, "label": "Review CSV"}
    rid = request(dashboard, "/api/runs", payload, 202)["id"]
    try:
        assert running.wait(10)
        state = request(dashboard, "/api/state?run=" + rid)
        assert state["current"]["active"]
        assert state["current"]["stage"] == "researcher"
        request(dashboard, "/api/runs", payload, 409)
    finally:
        release.set()
    story = submit(dashboard, wait(dashboard, rid), "answer", scope="all")
    brief = submit(dashboard, story, "approve")
    built = submit(dashboard, brief, "approve")
    assert built["stage"] == "built" and "+def export_csv" in built["patch"]
    assert "acceptance/test_export.py" not in built["patch"]
    review = submit(dashboard, built, "verify")
    assert review["ready"] and len(review["attempts"]) == 7
    assert "acceptance/test_export.py" in review["patch"]
    approved = submit(dashboard, review, "approve")
    assert approved["stage"] == "complete" and approved["patch"] == review["patch"]
    assert approved["decisions"][-1]["candidate"] == review["history"][-1]["document"]["candidate"]
    assert approved["label"] == payload["label"]


@pytest.mark.skipif(
    os.getenv("FACTORY_BROWSER_TEST") != "1",
    reason="requires Playwright and local Chrome",
)
def test_browser_workflow(dashboard, tmp_path):
    """All Codex and Docker responses are scripted. No remote writes or model calls."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 840})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"http://127.0.0.1:{dashboard.server_port}")

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        def heading(label):
            page.get_by_role("heading", name=label, exact=True).first.wait_for()

        def confirm(label):
            click(label)
            page.locator("#dialog [type=submit]").click()

        heading("Review user story")
        assert page.locator(".agent").count() == 7
        click("Researcher, Completed")
        page.get_by_text("Handoff #1").wait_for()
        click("Close dialog")
        click("New run")
        page.locator("#mode").select_option("build")
        page.locator("input[name=label]").fill("Pilot <b>test</b>")
        click("Start run")
        heading("Choose export scope")
        assert page.locator("h1").inner_text() == "Pilot <b>test</b>"
        confirm("Choose scope")
        heading("Review user story")
        confirm("Approve story")
        heading("Review technical brief")
        confirm("Approve brief")
        heading("Build ready")
        confirm("Start verification")
        heading("Review candidate")
        page.locator(".tabs a", has_text="Changes").click()
        heading("File changes")
        assert page.locator(".diff").count() == 3
        page.locator(".tabs a", has_text="Checks").click()
        heading("Verification evidence")
        page.locator(".tabs a", has_text="Overview").click()
        confirm("Approve changes")
        heading("Run completed")
        with page.expect_download() as saved:
            click("Download patch")
        saved.value.save_as(tmp_path / "candidate.patch")
        assert b"+def export_csv" in (tmp_path / "candidate.patch").read_bytes()
        page.reload()
        heading("Run completed")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator("body").evaluate("(el) => el.scrollWidth <= innerWidth")
        click("Toggle navigation")
        page.locator("#sidebar nav a", has_text="Approvals").click()
        heading("Approvals")
        page.locator(".list-row").click()
        heading("Review user story")
        confirm("Request changes")
        page.get_by_text("Export the 20 rows on page 2 in the selected order.").wait_for()
        confirm("Cancel run")
        heading("Run cancelled")
        assert not errors
        browser.close()
