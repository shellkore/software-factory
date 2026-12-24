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
from software_factory.contracts import Finding, Review, Role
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
    for name in ("style.css", "mark.svg", "app.js", "art.js", "graph.css", "graph.js"):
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
    assert len(state["agents"]) == 8
    initial = state["current"]
    assert initial["mode"] == "demo" and initial["gate"] == "story"
    assert "question" not in initial["flow"]["path"]
    assert "built" not in initial["flow"]["path"]
    assert initial["times"]["2"]
    submit(dashboard, initial | {"ticket": "wrong"}, "approve", 409)
    result = CliRunner().invoke(app, ["decide", initial["id"], initial["ticket"], "approve"])
    assert result.exit_code == 0
    submit(dashboard, initial, "approve", 409)
    updated = request(dashboard, "/api/state?after=" + state["cursor"])
    assert updated["cursor"] != state["cursor"]
    brief = updated["current"]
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


def test_database_run_checkpoints_optimization_before_sql(dashboard, monkeypatch):
    from test_dependencies import PLAN, worker

    monkeypatch.setattr(codex, "invoke", worker)
    payload = {"mode": "build", "budget": 5, "with_database": True}
    rid = request(dashboard, "/api/runs", payload, 202)["id"]
    story = submit(dashboard, wait(dashboard, rid), "answer", scope="all")
    brief = submit(dashboard, story, "approve")
    assert "database" in brief["flow"]["path"]
    paused = submit(dashboard, brief, "approve")
    assert paused["gate"] == "budget" and paused["stage"] == "database"
    assert paused["optimization"] == PLAN.model_dump()
    assert "CREATE TABLE" not in paused["patch"]
    built = submit(dashboard, paused, "extend", budget=9)
    assert built["stage"] == "built" and "CREATE TABLE" in built["patch"]
    reviewed = submit(dashboard, built, "verify")
    assert reviewed["ready"] and reviewed["used"] == 9
    assert submit(dashboard, reviewed, "approve")["stage"] == "complete"


def test_planning_route_finishes_at_brief(dashboard):
    rid = request(dashboard, "/api/runs", {"mode": "plan", "budget": 3}, 202)["id"]
    run = wait(dashboard, rid)
    assert run["flow"]["path"] == [
        "researcher",
        "question",
        "story-writer",
        "story",
        "project-manager",
        "brief",
        "planned",
    ]
    assert run["gate"] == "question"


def test_graph_stops_after_two_distinct_repairs(dashboard, monkeypatch):
    rid = request(dashboard, "/api/runs", {"mode": "build", "budget": 11}, 202)["id"]
    story = submit(dashboard, wait(dashboard, rid), "answer", scope="all")
    built = submit(dashboard, submit(dashboard, story, "approve"), "approve")
    criteria = iter(("AC-01", "AC-02", "AC-03"))

    def issues(role, context, timeout):
        if role != Role.VALIDATOR:
            return scripted(role, context, timeout)
        finding = Finding(
            criterion=next(criteria),
            owner=Role.VERIFIER,
            severity="blocking",
            evidence="Missing test",
            correction="Add coverage",
        )
        return codex.Attempt(role=role), Review(findings=(finding,)).model_dump_json()

    monkeypatch.setattr(codex, "invoke", issues)
    final = submit(dashboard, built, "verify")
    assert final["gate"] == "review" and not final["ready"]
    assert final["flow"]["stopped"] == "Repair limit reached"
    assert [r["criterion"] for r in final["flow"]["repairs"]] == ["AC-01", "AC-02"]


def force_finding(owner):
    def issue(role, context, timeout):
        if role != Role.VALIDATOR:
            return scripted(role, context, timeout)
        finding = Finding(
            criterion="AC-01",
            owner=owner,
            severity="blocking",
            evidence="Sort order differs",
            correction="Preserve order",
        )
        return codex.Attempt(role=role), Review(findings=(finding,)).model_dump_json()

    return issue


@pytest.mark.parametrize("owner", [Role.BACKEND, Role.FRONTEND, Role.VERIFIER])
def test_repair_route_uses_saved_destination_and_counts_only_actual_returns(
    dashboard, monkeypatch, owner
):
    rid = request(dashboard, "/api/runs", {"mode": "build", "budget": 7}, 202)["id"]
    story = submit(dashboard, wait(dashboard, rid), "answer", scope="all")
    built = submit(dashboard, submit(dashboard, story, "approve"), "approve")
    monkeypatch.setattr(codex, "invoke", force_finding(owner))
    paused = submit(dashboard, built, "verify")
    assert paused["gate"] == "budget" and paused["stage"] == owner
    assert paused["flow"]["repairs"] == [
        {"owner": owner, "revision": 7, "criterion": "AC-01", "rechecked": None}
    ]
    if owner != Role.VERIFIER:
        monkeypatch.setattr(codex, "invoke", scripted)
    final = submit(dashboard, paused, "extend", budget=9 if owner == Role.VERIFIER else 10)
    flow = final["flow"]
    assert len(flow["repairs"]) == 1
    assert flow["repairs"][0]["rechecked"] == len(final["history"])
    if owner == Role.VERIFIER:
        assert not final["ready"] and flow["stopped"] == "Repeated finding"
    else:
        assert final["ready"] and flow["stopped"] is None
    revised = submit(dashboard, final, "revise", scope="page")
    assert not revised["flow"]["repairs"]


@pytest.mark.skipif(
    os.getenv("FACTORY_BROWSER_TEST") != "1",
    reason="requires Playwright and local Chrome",
)
def test_browser_workflow(dashboard, tmp_path, monkeypatch):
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
        assert page.locator(".step.worker").count() == 7
        assert page.locator(".step.gate").count() == 3
        click("Story approval, Waiting")
        click("Review decision")
        click("Compact")
        assert page.locator(".agent").count() == 7
        click("Graph")
        click("Researcher, Completed")
        page.get_by_text("Handoff #1").wait_for()
        click("Close dialog")
        before = request(dashboard)["current"]
        result = CliRunner().invoke(app, ["decide", before["id"], before["ticket"], "approve"])
        assert result.exit_code == 0
        heading("Review technical brief")
        page.locator('[data-step="brief"][aria-current="step"]').wait_for()
        assert page.locator('[data-step="story"]').inner_text().endswith("Approved")
        click("New run")
        page.locator("#mode").select_option("build")
        page.locator("input[name=label]").fill("Pilot <b>test</b>")
        release = threading.Event()

        def running(*args):
            assert release.wait(12)
            return scripted(*args)

        monkeypatch.setattr(codex, "invoke", running)
        try:
            click("Start run")
            page.get_by_role("button", name="Researcher, Running").wait_for()
            assert page.locator('[data-step="researcher"][aria-current="step"]').count() == 1
        finally:
            release.set()
        heading("Choose export scope")
        assert page.locator("h1").inner_text() == "Pilot <b>test</b>"
        confirm("Choose scope")
        heading("Review user story")
        confirm("Approve story")
        heading("Review technical brief")
        confirm("Approve brief")
        heading("Build ready")
        monkeypatch.setattr(codex, "invoke", force_finding(Role.BACKEND))
        confirm("Start verification")
        heading("Attempt budget reached")
        assert page.locator('.wire.repair[data-from="validator"][data-to="backend"]').count() == 1
        click("Repair loop")
        page.get_by_text("Sort order differs").wait_for()
        click("Close dialog")
        monkeypatch.setattr(codex, "invoke", scripted)
        click("Extend budget")
        page.locator("#dialog input[name=budget]").fill("10")
        click("Extend and resume")
        heading("Review candidate")
        click("Repair loop")
        page.get_by_text("Passed recheck").wait_for()
        click("Close dialog")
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
        page.wait_for_function("""() => {
            const path = document.querySelector('.wire.repair[data-from="validator"]');
            const box = document.querySelector('.canvas').getBoundingClientRect();
            const bounds = path.getBoundingClientRect();
            return bounds.height > 100 && bounds.width < 32 && bounds.right < box.right;
        }""")
        click("Toggle navigation")
        page.locator("#sidebar nav a", has_text="Approvals").click()
        heading("Approvals")
        page.locator(".list-row").click()
        heading("Review technical brief")
        confirm("Request changes")
        page.get_by_text("Export the 20 rows on page 2 in the selected order.").wait_for()
        confirm("Cancel run")
        heading("Run cancelled")
        assert not errors
        browser.close()


def test_product_catalog_roundtrip_and_stale_settings(dashboard, monkeypatch, tmp_path):
    from test_products import repo_fixture
    from test_products import scripted as product_worker

    monkeypatch.setattr(codex, "invoke", product_worker)
    spec = {
        "name": "shop",
        "repositories": [
            {
                "id": r,
                "purpose": r,
                "owners": [owner],
                "checkout": repo_fixture(tmp_path / r),
                "files": ["src/value.txt", "src/added.txt"],
            }
            for r, owner in (("web", "frontend"), ("orders", "backend"), ("common", "backend"))
        ],
    }
    request(dashboard, "/api/products", {"product": spec}, 202)
    original = request(dashboard)["products"][0]
    spec["repositories"][0]["purpose"] = "Store UI"
    update = {"product": spec, "previous": original["version"]}
    request(dashboard, "/api/products", update, 202)
    request(dashboard, "/api/products", update, 409)
    saved = request(dashboard)["products"][0]
    assert saved["repositories"][0]["purpose"] == "Store UI"
    body = {
        "mode": "product-build",
        "budget": 10,
        "product_name": "shop",
        "catalog_version": saved["version"],
        "repositories": ["web", "orders", "common"],
        "request": "Add order tracking",
    }
    rid = request(dashboard, "/api/runs", body, 202)["id"]
    story = wait(dashboard, rid)
    assert story["gate"] == "story" and "sources" not in str(story)
    plan = submit(dashboard, story, "approve")
    assert plan["brief"]["new_repositories"][0]["id"] == "notifications"
    review = submit(dashboard, plan, "approve")
    assert review["ready"] and review["gate"] == "review"
    assert set(review["patches"]) == {"web", "common", "orders", "notifications"}
    assert submit(dashboard, review, "approve")["stage"] == "complete"


@pytest.mark.skipif(
    os.getenv("FACTORY_BROWSER_TEST") != "1", reason="requires Playwright and Chrome"
)
def test_product_ui(dashboard, monkeypatch, tmp_path):
    from playwright.sync_api import sync_playwright
    from test_products import repo_fixture
    from test_products import scripted as product_worker

    monkeypatch.setattr(codex, "invoke", product_worker)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 860})
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"http://127.0.0.1:{dashboard.server_port}")

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        page.get_by_role("link", name="Products").click()
        click("Add product")
        page.locator("input[name=product]").fill("shop")
        for i, name in enumerate(("web", "common", "orders")):
            if i:
                click("Add repository")
            row = page.locator(".repo-fields").nth(i)
            row.locator("[name=repo-id]").fill(name)
            row.locator("[name=purpose]").fill("Owns " + name)
            row.locator("[name=owners]").select_option("backend" if i else "frontend")
            row.locator("[name=checkout]").fill(repo_fixture(tmp_path / name))
            row.locator("[name=files]").fill("src/value.txt\nsrc/added.txt")
        click("Save product")
        click("Edit repositories")
        assert page.locator(".repo-fields").count() == 3
        click("Back")
        click("New product run")
        page.locator("#mode").select_option("product-build")
        page.locator("[name=request]").fill("Add order tracking")
        click("Start run")
        click("Approve story")
        click("Confirm approval")
        page.get_by_text("Proposed repository · notifications").wait_for()
        click("Approve brief")
        click("Confirm approval")
        click("Approve patches")
        click("Confirm approval")
        with page.expect_download() as download:
            click("Download orders.patch")
        assert download.value.suggested_filename == "orders.patch"
        page.get_by_role("link", name="Agents").click()
        page.get_by_text("Backend engineer", exact=True).first.click()
        page.get_by_text("common, orders", exact=True).wait_for()
        page.get_by_role("link", name="Manage product repositories").click()
        page.get_by_role("button", name="Edit repositories").wait_for()
        assert not errors
        browser.close()
