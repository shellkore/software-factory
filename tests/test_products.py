"""Product runs use real local Git blobs and scripted Codex handoffs. No network."""

import json
import re
from threading import Barrier

import pytest
from typer.testing import CliRunner

from software_factory import baseline, codex
from software_factory.cli import app
from software_factory.contracts import Criterion, Research, Role, Story
from software_factory.product_contracts import Assignment, Edit, Edits, NewRepository, ProductBrief
from software_factory.repositories import Product, Repository, catalog, checked_patch, git, snapshot


def repo_fixture(path):
    path.mkdir()
    git(path, "init", "-q")
    (path / "src").mkdir()
    (path / "src/value.txt").write_bytes(b"old")
    (path / "private.txt").write_bytes(b"never share this")
    git(path, "add", "src/value.txt", "private.txt")
    git(
        path,
        "-c",
        "user.email=local@example.invalid",
        "-c",
        "user.name=Factory",
        "commit",
        "-qm",
        "base",
    )
    (path / "src/value.txt").write_bytes(b"work in progress")
    return str(path)


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "factory.db"))
    monkeypatch.setattr(codex, "executable", lambda: "codex")
    return Product(
        name="shop",
        repositories=tuple(
            Repository(
                id=name,
                purpose=name,
                url=f"https://example.org/retail/{name}",
                checkout=repo_fixture(tmp_path / name),
                files=("src/value.txt", "src/added.txt"),
                owners=(owner,),
            )
            for name, owner in (("web", "frontend"), ("common", "backend"), ("orders", "backend"))
        ),
    )


def task(name, repo, owner="backend", path="src/value.txt", deps=()):
    return Assignment(
        id=name,
        repository=repo,
        owner=owner,
        paths=(path,),
        depends_on=deps,
        criteria=("AC-1",),
        instructions="Add order tracking",
        check="Verify order updates",
    )


STORY = Story(
    outcome="Track orders",
    criteria=(Criterion(id="AC-1", expected="Order events appear"),),
    exclusions=(),
)
BRIEF = ProductBrief(
    interface="Publish order events",
    tasks=(
        task("client", "web", "frontend"),
        task("events", "common"),
        task("produce", "orders", deps=("events",)),
        task("consume", "notifications", path="worker.py", deps=("events",)),
        task("adapter", "orders", path="src/added.txt", deps=("produce",)),
    ),
    new_repositories=(
        NewRepository(
            id="notifications",
            purpose="Send alerts",
            owner="backend",
            rationale="Worker scales independently",
        ),
    ),
    risk="Version skew",
    rollback="Disable events",
)


def scripted(role, context, timeout):
    assert context["workflow"] == "product"
    assert "never share this" not in str(context) and "work in progress" not in str(context)
    assert all("checkout" not in r for r in context["repositories"])
    if role == Role.RESEARCHER:
        doc = Research(observations=("Order events",), questions=())
    elif role == Role.WRITER:
        doc = STORY
    elif role == Role.MANAGER:
        doc = BRIEF
    else:
        t = context["assignment"]
        assert t["owner"] == role
        assert [x["task"] for x in context["dependencies"]] == t["depends_on"]
        if t["repository"] == "notifications":
            assert context["source"] == {}
        else:
            assert context["source"]["src/value.txt"] == "old"
        doc = Edits(
            task=t["id"],
            repository=t["repository"],
            summary="Done",
            files=tuple(Edit(path=p, content=t["id"] + "\n") for p in t["paths"]),
        )
    return codex.Attempt(role=role), doc.model_dump_json()


def cli(*args, ok=True):
    result = CliRunner().invoke(app, list(args), catch_exceptions=False)
    assert result.exit_code == (0 if ok else 2), result.output
    return result.output


def begin(tmp_path, spec, *args):
    cfg = tmp_path / "product.json"
    cfg.write_text(spec.model_dump_json())
    cli("configure", str(cfg))
    assert json.loads(cli("products"))[0]["name"] == "shop"
    cli("configure", str(cfg), ok=False)
    return re.search(
        r"PRODUCT \| (\w+)", cli("product", "shop", "Enable order tracking", *args)
    ).group(1)


def show(rid):
    return json.loads(cli("show", rid, "--json"))


def decide(rid, action="approve", *args):
    cli("decide", rid, show(rid)["ticket"], action, *args)
    return show(rid)


def test_parallel_service_library_and_split(store, monkeypatch, tmp_path):
    first = Barrier(2, timeout=6)
    second = Barrier(2, timeout=6)

    def concurrent(role, context, timeout):
        if "assignment" in context:
            name = context["assignment"]["id"]
            if name in ("client", "events"):
                first.wait()
            elif name in ("consume", "produce"):
                second.wait()
        return scripted(role, context, timeout)

    monkeypatch.setattr(codex, "invoke", concurrent)
    rid = begin(tmp_path, store, "--build", "--budget", "5")
    assert show(rid)["gate"] == "story"
    plan = decide(rid)
    assert plan["gate"] == "brief" and not plan["run"]["deliveries"]
    # A new commit or catalog edit must not change approved inputs.
    git(
        tmp_path / "web",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "user.name=Test",
        "commit",
        "-qam",
        "next",
    )
    catalog(
        tmp_path / "factory.db",
        store.model_copy(update={"repositories": store.repositories[:1]}),
        replace=True,
    )
    paused = decide(rid)
    assert paused["gate"] == "budget" and len(paused["run"]["deliveries"]) == 2
    review = decide(rid, "extend", "--budget", "8")
    assert review["gate"] == "review"
    assert [a["task"] for a in review["run"]["attempts"][3:]] == [t.id for t in BRIEF.tasks]
    out = tmp_path / "patches"
    cli("export", rid, str(out), ok=False)
    assert not out.exists()
    assert decide(rid)["run"]["stage"] == "complete"
    cli("export", rid, str(out))
    assert {f.stem for f in out.glob("*.patch")} == {"web", "common", "orders", "notifications"}
    assert not (tmp_path / "notifications").exists()
    assert (tmp_path / "orders/src/value.txt").read_bytes() == b"work in progress"
    assert "never share this" not in (out / "review.json").read_text()
    for name in ("orders", "notifications"):
        clean = tmp_path / ("test-" + name)
        clean.mkdir()
        if name == "orders":
            (clean / "src").mkdir()
            (clean / "src/value.txt").write_bytes(b"old")
        git(clean, "apply", str(out / f"{name}.patch"))
        if name == "orders":
            assert (clean / "src/added.txt").read_text() == "adapter\n"
            assert (clean / "src/value.txt").read_text() == "produce\n"
        else:
            assert (clean / "worker.py").read_text() == "consume\n"
    cli("publish", rid, "org/example", ok=False)


def test_wrong_repo_retry_keeps_completed_peer(store, tmp_path, monkeypatch):
    def wrong(role, context, timeout):
        attempt, raw = scripted(role, context, timeout)
        if role == Role.FRONTEND:
            raw = json.dumps(json.loads(raw) | {"repository": "orders"})
        return attempt, raw

    monkeypatch.setattr(codex, "invoke", wrong)
    rid = begin(tmp_path, store, "--build")
    decide(rid)
    blocked = decide(rid)
    assert blocked["gate"] == "blocked"
    assert [d["task"] for d in blocked["run"]["deliveries"]] == ["events"]
    monkeypatch.setattr(codex, "invoke", scripted)
    review = decide(rid, "retry")
    assert review["gate"] == "review"
    assert sum(a["task"] == "events" for a in review["run"]["attempts"]) == 1
    revised = decide(rid, "revise", "--comment", "Keep the existing services")
    assert revised["gate"] == "brief" and revised["run"]["deliveries"] == []


def test_selection_and_link_only_plans(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "products.db"))
    monkeypatch.setattr(codex, "executable", lambda: "codex")
    product = Product(
        name="shop",
        repositories=tuple(
            Repository(id=r, url=f"https://example.org/team/{r}", owners=("backend",), purpose=r)
            for r in ("orders", "inventory")
        ),
    )

    def plan(role, context, timeout):
        assert [r["id"] for r in context["repositories"]] == ["orders"]
        if role == Role.MANAGER:
            doc = BRIEF.model_copy(
                update={"tasks": (task("service", "orders"),), "new_repositories": ()}
            )
            return codex.Attempt(role=role), doc.model_dump_json()
        return scripted(role, context, timeout)

    monkeypatch.setattr(codex, "invoke", plan)
    rid = begin(tmp_path, product, "--repo", "orders")
    assert decide(rid)["gate"] == "brief"
    assert decide(rid)["run"]["stage"] == "planned"
    cli("product", "shop", "request", "--repo", "unknown", ok=False)


@pytest.mark.parametrize(
    "tasks",
    [
        (task("x", "unlisted"),),
        (task("x", "web"),),
        (task("x", "orders", path="src/else.py"),),
        (task("x", "orders", deps=("other",)),),
        (task("x", "orders", deps=("y",)), task("y", "common", deps=("x",))),
        (task("x", "orders"), task("y", "orders")),
        (task("x", "orders"), task("x", "common")),
    ],
)
def test_manager_scope(tasks):
    repos = {
        name: snapshot(
            Repository(
                id=name,
                url=f"https://example.org/org/{name}",
                purpose=name,
                owners=(owner,),
                files=("src/value.txt",),
            )
        )
        for name, owner in (("orders", "backend"), ("common", "backend"), ("web", "frontend"))
    }
    with pytest.raises((ValueError, baseline.Blocked)):
        BRIEF.model_copy(update={"tasks": tasks, "new_repositories": ()}).validate_scope(
            repos, (), STORY, False
        )


def test_reject_new_repo_collision_and_missing_checkout():
    r = Repository(
        id="orders", url="https://example.org/org/orders", purpose="Orders", owners=("backend",)
    )
    with pytest.raises(baseline.Blocked, match="duplicates"):
        BRIEF.validate_scope({}, ("notifications",), STORY, False)
    with pytest.raises(baseline.Blocked, match="checkout"):
        BRIEF.model_copy(
            update={"tasks": (task("x", "orders"),), "new_repositories": ()}
        ).validate_scope({"orders": snapshot(r)}, (), STORY, True)


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "/.env",
        "C:/a.py",
        "src/.git/config",
        "src/key.pem",
        "src/.env",
        "nul.py",
        "a\\b",
    ],
)
def test_unsafe_paths(path):
    with pytest.raises(ValueError):
        checked_patch({path: None}, {path: "some data"})


def test_product_schema():
    for role in (Role.FRONTEND, Role.BACKEND, Role.WRITER, Role.MANAGER, Role.RESEARCHER):
        schema = codex.output_schema(role, product=True)
        assert "task_reference" in schema["required"]
        assert codex.load_persona(role).product_instructions
    assert (
        "repository"
        in codex.output_schema(Role.MANAGER, product=True)["$defs"]["Assignment"]["required"]
    )
