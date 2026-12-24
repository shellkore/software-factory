"""A checkpointed product run. Only local, human-reviewed patches leave the run."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import PositiveInt

from . import baseline, codex
from .baseline import Blocked
from .contracts import Decision, Record, Research, Role, Story, Text
from .product_contracts import PRODUCT_OUTPUTS, Assignment, Edits, ProductBrief
from .repositories import Product, Slug, Snapshot, checked_patch, snapshot


class ProductAttempt(codex.Attempt):
    task: str = ""
    repository: str = ""


class ProductRun(Record):
    kind: Literal["product"] = "product"
    id: str
    label: str
    request: Text
    product: Slug
    repos: dict[str, Snapshot]
    reserved: tuple[str, ...]
    implement: bool
    budget: PositiveInt
    timeout: PositiveInt
    stage: str = Role.RESEARCHER.value
    attempts: tuple[ProductAttempt, ...] = ()
    decisions: tuple[Decision, ...] = ()
    blocked: bool = False
    research: Research | None = None
    story: Story | None = None
    brief: ProductBrief | None = None
    previous_brief: ProductBrief | None = None
    deliveries: tuple[Edits, ...] = ()

    @property
    def used(self):
        return len(self.attempts)

    @property
    def revision(self):
        return self.used

    @property
    def waiting(self):
        if self.stage in ("complete", "planned", "cancelled"):
            return None
        if self.blocked:
            return "blocked"
        if self.stage in ("story", "brief", "review"):
            return self.stage
        return "budget" if self.used >= self.budget else None

    def ready_tasks(self):
        if not self.brief:
            return ()
        done = {d.task for d in self.deliveries}
        return tuple(t for t in self.brief.tasks if t.id not in done and set(t.depends_on) <= done)

    def batch(self):
        if self.stage not in (Role.BACKEND, Role.FRONTEND) or self.waiting:
            return ()
        return self.ready_tasks()[: min(4, self.budget - self.used)]

    def metadata(self):
        return [r.metadata() for r in self.repos.values()]

    def fingerprint(self, gate):
        packet = {
            "request": self.request,
            "product": self.product,
            "implement": self.implement,
            "repos": self.metadata(),
            "snapshots": {key: baseline.digest(r.sources) for key, r in self.repos.items()},
            "story": self.story.model_dump(mode="json"),
        }
        if gate != "story":
            packet["brief"] = self.brief.model_dump(mode="json")
        if gate == "review":
            packet["changes"] = [d.model_dump(mode="json") for d in self.deliveries]
        return baseline.digest(packet)

    def approved(self, gate):
        latest = next((d for d in reversed(self.decisions) if d.gate == gate), None)
        return latest and latest.action == "approve" and latest.candidate == self.fingerprint(gate)

    def check_brief(self):
        if not self.story or not self.brief or not self.approved("story"):
            raise Blocked("Missing approved product story or brief")
        self.brief.validate_scope(self.repos, self.reserved, self.story, self.implement)

    def patch_for(self, task, edits, check=True):
        edits.validate_scope(task)
        repo = self.repos.get(task.repository)
        before = repo.sources if repo else dict.fromkeys(task.paths)
        return checked_patch(before, {e.path: e.content for e in edits.files}, check=check)

    def patches(self, *, complete=False, check=True):
        self.check_brief()
        if not self.implement or not self.approved("brief"):
            raise Blocked("An approved product build brief is required")
        tasks = {t.id: t for t in self.brief.tasks}
        done = set()
        result = {}
        for delivery in self.deliveries:
            t = tasks.get(delivery.task)
            if not t or t.id in done or not set(t.depends_on) <= done:
                raise Blocked("Missing, duplicated or out-of-order task")
            patch = self.patch_for(t, delivery, check)
            result[t.repository] = result.get(t.repository, "") + patch
            done.add(t.id)
        if complete and done != tasks.keys():
            raise Blocked("Not all assignments are complete")
        return result

    def decide(self, d: Decision):
        if (
            d.gate != self.waiting
            or d.revision != self.revision
            or d.scope
            or (d.budget and d.action != "extend")
        ):
            raise ValueError("Decision does not match this product run")
        update = {}
        if d.action == "cancel":
            update.update(stage="cancelled", blocked=False)
        elif d.action == "extend" and d.gate == "budget" and (d.budget or 0) > self.budget:
            update["budget"] = d.budget
        elif d.action == "retry" and d.gate == "blocked":
            update["blocked"] = False
        elif d.action == "revise" and d.gate in ("story", "brief", "review"):
            if not d.comment.strip():
                raise ValueError("Describe the requested revision")
            update.update(
                previous_brief=self.brief, brief=None, deliveries=(), stage=Role.MANAGER.value
            )
            if d.gate == "story":
                update["stage"] = Role.WRITER.value
        elif d.action == "approve" and d.gate in ("story", "brief", "review"):
            if d.gate == "story":
                update["stage"] = Role.MANAGER.value
            elif d.gate == "brief":
                self.check_brief()
                update["stage"] = self.ready_tasks()[0].owner.value if self.implement else "planned"
            else:
                self.patches(complete=True)
                update["stage"] = "complete"
            d = d.model_copy(update={"candidate": self.fingerprint(d.gate)})
        else:
            raise ValueError("Invalid decision for this product stage")
        return self.model_copy(update=update | {"decisions": (*self.decisions, d)})

    def context(self, task: Assignment | None):
        ctx = {
            "workflow": "product",
            "product": self.product,
            "request": self.request,
            "repositories": self.metadata(),
            "mode": "patches" if self.implement else "plan",
        }
        retry = next(
            (
                a
                for a in reversed(self.attempts)
                if (a.task == task.id if task else a.role == self.stage)
            ),
            None,
        )
        if retry and retry.problem:
            ctx["previous_problem"] = retry.problem
        if self.research:
            ctx["research"] = self.research.model_dump(mode="json")
        if self.story:
            ctx["story"] = self.story.model_dump(mode="json")
        if not task:
            if self.stage != Role.WRITER:
                ctx["sources"] = {key: s.sources for key, s in self.repos.items()}
            if self.previous_brief and self.stage == Role.MANAGER:
                ctx["previous_brief"] = self.previous_brief.model_dump(mode="json")
            ctx["revision_requests"] = [d.comment for d in self.decisions if d.action == "revise"]
        else:
            repo = self.repos.get(task.repository)
            ctx.update(
                assignment=task.model_dump(mode="json"),
                brief=self.brief.model_dump(mode="json"),
                source=repo.sources if repo else {},
                dependencies=[
                    d.model_dump(mode="json") for d in self.deliveries if d.task in task.depends_on
                ],
            )
        return ctx

    def invoke(self, task: Assignment | None):
        role = task.owner if task else Role(self.stage)
        attempt = codex.Attempt(role=role)
        doc = None
        try:
            attempt, response = codex.invoke(role, self.context(task), self.timeout)
            if attempt.problem:
                raise Blocked(attempt.problem)
            if attempt.role != role:
                raise Blocked("Unexpected product agent")
            doc = PRODUCT_OUTPUTS[role].model_validate_json(response)
            if isinstance(doc, ProductBrief):
                doc.validate_scope(self.repos, self.reserved, self.story, self.implement)
            if task:
                self.patch_for(task, doc)
        except (ValueError, Blocked, OSError) as exc:
            doc = None
            problem = (
                str(exc)
                if isinstance(exc, Blocked)
                else "Invalid product handoff or scope. Check paths, dependencies and output."
            )
            attempt = attempt.model_copy(update={"problem": problem})
        return ProductAttempt(
            **attempt.model_dump(),
            task=task.id if task else "",
            repository=task.repository if task else "",
        ), doc

    def advance(self):
        if self.waiting or self.stage not in Role:
            raise ValueError("No product assignment is authorized")
        if self.stage in (Role.FRONTEND, Role.BACKEND):
            self.check_brief()
            tasks = self.batch()
            if (
                not self.implement
                or not self.approved("brief")
                or not tasks
                or tasks[0].owner != self.stage
            ):
                raise Blocked("Product work requires an approved brief and ready assignments")
            with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
                results = list(pool.map(self.invoke, tasks))
            run = self.model_copy(
                update={
                    "attempts": (*self.attempts, *(a for a, _ in results)),
                    "deliveries": (*self.deliveries, *(d for _, d in results if d)),
                    "blocked": any(a.problem for a, _ in results),
                }
            )
            ready = run.ready_tasks()
            return run.model_copy(update={"stage": ready[0].owner.value if ready else "review"})
        if self.stage == Role.MANAGER and not self.approved("story"):
            raise Blocked("Story approval required")
        attempt, doc = self.invoke(None)
        update = {"attempts": (*self.attempts, attempt), "blocked": doc is None}
        if isinstance(doc, Research):
            update.update(research=doc, stage=Role.WRITER.value)
        elif isinstance(doc, Story):
            update.update(story=doc, stage="story")
        elif isinstance(doc, ProductBrief):
            update.update(brief=doc, stage="brief")
        return self.model_copy(update=update)

    def export(self, folder: Path):
        if self.stage != "complete" or not self.approved("review"):
            raise Blocked("Final approval is required to export product patches")
        patches = self.patches(complete=True)
        folder.mkdir(parents=True, exist_ok=False)
        for repo, patch in patches.items():
            (folder / f"{repo}.patch").write_bytes(patch.encode())
        manifest = {
            "product": self.product,
            "request": self.request,
            "repositories": self.metadata(),
            "story": self.story.model_dump(mode="json"),
            "brief": self.brief.model_dump(mode="json"),
            "decisions": [d.model_dump(mode="json") for d in self.decisions],
            "validation": "git apply --check against pinned files only. Project tests have not run.",
        }
        (folder / "review.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return folder


def create(
    product: Product,
    selected: tuple[str, ...],
    request: str,
    implement: bool,
    run_id: str,
    label: str,
    budget: int,
    timeout: int,
) -> ProductRun:
    if not request.strip():
        raise Blocked("A product request is required")
    repos = {}
    size = 0
    for repo in product.select(selected):
        repos[repo.id] = snapshot(repo)
        size += len(json.dumps(repos[repo.id].sources).encode())
        if size > 256 * 1024:
            raise Blocked("Reduce the selected source scope to 256 KiB of JSON")
    codex.executable()
    return ProductRun(
        id=run_id,
        label=label or product.name,
        request=request,
        product=product.name,
        repos=repos,
        reserved=tuple(r.id for r in product.repositories),
        implement=implement,
        budget=budget,
        timeout=timeout,
    )
