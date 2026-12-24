# Software Factory

Software Factory plans features across [product repositories](#work-across-product-repositories) and produces one reviewable patch per affected repository. The bundled CSV application demonstrates the full eight-agent workflow with isolated tests.

![Animated SQLite workflow. After story and brief approval, the frontend starts alongside database optimization. The backend waits for the migration. Both paths converge for integration checks, verification, validation and final approval.](docs/agent-flow.svg)

This example uses the [SQLite build](#include-an-indexed-sqlite-migration). In the standard build, the backend and frontend can start together as soon as you approve the brief.

The [first release stack](docs/implementation-plan.md#technology-stack) pairs **GPT-6.3 Astra** (`gpt-6.3-astra`) through the locally installed Codex CLI with Python 3.14, LangGraph, Pydantic, and SQLite.

## Open the dashboard

From the repository root, install [uv](https://docs.astral.sh/uv/) and run the following command.

```sh
uv run --locked factory ui
```

Visit [Software Factory](http://127.0.0.1:8787) and keep the terminal open. Use `--port 8788` to choose a different port. Stop the server with Ctrl+C.

The browser and CLI share `~/.software-factory/demo.sqlite3`. To use another database, set `FACTORY_DB` before starting either interface. When the database has no runs, the dashboard creates one **offline demo** and pauses at story approval. This uses scripted data and makes no model calls.

| Task | In the dashboard |
| --- | --- |
| Configure repositories | Open **Products** and choose **Add product**. Add clients, backend services and shared libraries. Choose **New product run** to select a subset and describe the feature. |
| Start a sample run | Choose **New run**, give it an optional label, and choose **Offline demo**, **Codex plan**, or **Codex build**. Set the total attempt limit. All three use the bundled CSV request. |
| Monitor work | Open a run in **Graph** view. Select a robot to see its persona, handoffs, attempts, and reported usage. Select a diamond to inspect a decision. **Compact** switches back to the agent strip. |
| Make decisions | **Approvals** lists every pending decision. Review the requirements, technical brief, and final candidate. You can record a note, change the export scope, extend the budget, retry a failed worker, or cancel at a decision point. Notes stay in the decision history. |
| Review an implementation | Open **Changes** for the live build diff. Choose **Start verification** from Overview and inspect **Checks** for the criterion results and validator findings. Demo runs show simulated summaries. |
| Save the result | Approving a verified build enables **Download patch**. [GitHub publication](#export-or-publish-a-draft) remains a separate CLI action with its own approval. |

Use one operator and one active run at a time. Independent assignments within a run can execute together. Avoid advancing the same run from the CLI while the dashboard is working on it. The server listens on the local machine only. It has no account login and is intended for a trusted, single-user computer. Keep it off shared networks and public tunnels.

Live product runs need local Git and a signed-in Codex CLI. Live sample runs also need [Docker](#run-the-local-agents). The browser uses packaged HTML, CSS, JavaScript, and SVG with no separate frontend installation.

To exercise the UI with scripted agents, install Chrome and set `FACTORY_BROWSER_TEST=1` for `uv run --locked --with playwright pytest -q tests/test_dashboard.py`. The test uses a temporary database and never publishes.

## Work across product repositories

In **Products → Add product**, give the product a short ID such as `storefront`. For each repository, describe its responsibility and choose **Frontend**, **Backend**, or **Both**. Use a credential-free HTTPS link for planning. For code changes, supply an absolute local Git root and list exact files the factory may read and change, one per line.

1. Select **New product run**. Describe the feature and select the repositories available to the project manager. **Product plan** stops after brief approval. **Product patches** also runs the assigned engineers.
2. Review the research and story. The manager selects affected repositories and specifies owners, files, dependencies, acceptance criteria, interfaces, checks and rollback. A proposed new repository must explain why existing services are unsuitable. Request changes to challenge the split.
3. Approve the brief. The frontend can build a tracking screen while the backend updates a shared events library. Once the library task finishes, separate backend assignments can update the producer and consumer in parallel. Each task has its own ID. Up to four ready tasks run per batch. Successful results survive a peer failure.
4. Review and approve the patches. Download them individually or export all patches with a review manifest. A proposed repository gets a starter patch for an empty directory. The factory leaves checkouts and remote repositories untouched.

**Source sharing.** Saving the catalog only stores settings locally. Starting either mode shares the request, selected metadata, listed committed text and relevant handoffs with hosted Codex. Revision requests are shared too. Snapshots and decisions persist in local SQLite. Exclude secrets and share only authorized files. Links are descriptive and never cloned. The factory reads pinned Git HEAD commits, ignoring uncommitted work. Missing listed paths allow new files. Catalog edits apply to future runs.

**Checks.** The host validates ownership, paths, dependencies and patch applicability with `git apply --check` in disposable folders. Project tests are listed for the reviewer. Product runs do not execute them or use the sample’s Docker checks, test verifier, validator or GitHub publication flow.

### Product CLI

Import the [example catalog](docs/product.example.json) to try a metadata-only plan. Its links are placeholders. These commands assume the project virtual environment is active.

```sh
factory configure docs/product.example.json
factory products
factory product storefront "Show delivery status in order history"
```

For patch generation, edit the saved product in the dashboard or add local checkouts and files to a copy of the catalog. A library entry might look like this.

```json
{
  "id": "order-events",
  "purpose": "Shared library that defines order event types",
  "owners": ["backend"],
  "checkout": "D:/Projects/order-events",
  "files": ["src/events.ts", "tests/events.test.ts"]
}
```

```sh
factory configure my-product.json --replace
factory product storefront "Add a tracking event" --build --repo orders-api --repo order-events --budget 8
factory show RUN_ID
factory decide RUN_ID TICKET approve
factory export RUN_ID NEW_FOLDER
```

Use the fresh ticket printed at each stop. Choose `revise --comment "Keep the worker in the existing service"` to request a revision. Omit `--repo` to include a whole product. Budget for three planning attempts plus one per task and any retries. IDs use lowercase letters, digits, underscores and hyphens. Each product supports up to 64 repositories and 100 exact paths per repository. Use regular UTF-8 files up to 64 KiB each, within 256 KiB of combined JSON source data. Hidden paths, symlinks and traversal are excluded.

### Read the sample LangGraph workflow

Follow the arrows across the top row and back along the second row. On phones the graph runs vertically. Green marks completed steps, blue marks running work, amber marks a pause for input, and red marks a failure or blocked review. The link below the graph takes you to the pending task. Selecting a node never approves it.

- **Scope revisions** send a changed requirement back to the story writer. Select the revision count to see the originating gate and operator note.
- **Repair loops** appear on Codex builds. Dashed purple paths show possible returns. Solid purple paths show recorded routing. Select the loop count to inspect the finding, responsible agent, correction requested, and result of the next validation. Repeated findings or two unsuccessful rounds stop automatic repair.
- **Planning** ends at brief approval. **Offline demos** use simulated handoffs and manual scope revisions. Only a build pauses for explicit verification and supports automatic repair.

Start work from the dashboard to see running assignments. The visible tab watches the shared SQLite database for new LangGraph checkpoints, including changes saved from the CLI. A refresh restores the graph from the saved run. Model tokens are not streamed.

## Codex subagents

The CSV pilot has eight [project personas](.codex/agents/), including an optional Database Engineer. They define each subagent’s description, instructions, model, and reasoning effort. Edit the corresponding TOML file and run `uv run --locked factory agents` to validate the definitions and see their revision IDs. This command makes no model calls. Source checkouts read the files on each invocation. Rebuild and reinstall a packaged release to pick up changes.

Codex orchestrates each live assignment. It starts the named subagent in a fresh context, waits for its result, and relays the structured response. LangGraph keeps the workflow checkpoint and human decisions between assignments. The factory checks the child completion event and a task reference supplied through the selected persona before accepting a handoff.

## Run the local agents

Use your existing ChatGPT sign-in for local Codex orchestration. The parent, subagents, Docker tests, and SQLite history run locally. **Inference is hosted by OpenAI.** The pilot sends the CSV request, the [bundled synthetic sample](src/software_factory/sample), and relevant handoffs to Codex. Builds and reviews also send proposed source, tests, diffs, and check results. For other repositories, use the product workflow above.

Install [uv](https://docs.astral.sh/uv/), Docker with Linux containers, and a recent [Codex CLI](https://developers.openai.com/codex/cli/) with access to GPT-6.3 Astra. From the repository root, run the following commands.

```sh
uv sync --locked
uv run --locked factory agents
codex login status
docker pull python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
uv run --locked factory baseline
uv run --locked factory plan --budget 3 --timeout 120
```

The baseline runs three tests in a network-disabled container without mounting the repository. The plan command repeats those checks before starting Codex. The budget counts assignments, including failed attempts. Each assignment uses a parent and a child, so three assignments can use more than three model turns. The timeout applies to each process in seconds. No separate API key is required.

Follow the commands printed at each stop. Prefix them with `uv run --locked` if your virtual environment is inactive.

1. **Research** — Check the cited source and choose `answer --scope all` for 300 matches or `answer --scope page` for the 20 visible rows.
2. **Story** — Review the acceptance criteria. Approve the story or revise the export scope. A revision starts a new story and may require a budget extension.
3. **Brief** — Review the affected paths, interface, risk, rollback, and checks. Approval ends in `planned`. No application files are changed and no pull request is opened.

Use `uv run --locked factory show RUN_ID --json` for the checkpoint history, including token counts when Codex reports them. A failed worker stops for an explicit retry or cancellation. Check the error and usage before retrying. The factory never substitutes another model.

On Windows the factory prefers the desktop app's bundled Codex executable when it is on PATH. If an older installation is selected, set `FACTORY_CODEX_BIN` to the absolute path of the newer executable. For example, in Windows PowerShell with the desktop app installed through the Microsoft Store, run the following command.

```powershell
$env:FACTORY_CODEX_BIN = Join-Path (Get-AppxPackage -Name OpenAI.Codex).InstallLocation 'app\resources\codex.exe'
```

The default test suite skips live inference. To run the [live acceptance test](tests/test_live.py), set `FACTORY_LIVE_TEST=1` for `uv run --locked pytest -q tests/test_live.py`. It uses a temporary database, scripted decisions, and up to three delegated assignments against the bundled sample.

### Build a candidate with the engineering agents

After setup, use `uv run --locked factory build --budget 7 --timeout 240` for a new run with implementation enabled. The separate `plan` command still ends at brief approval. In a build, approving the brief authorizes the scoped engineering assignments. Five attempts cover planning and the engineers. Two more cover verification and validation.

The project manager declares task dependencies in the technical brief. Independent backend and frontend assignments run concurrently against the same snapshot. When the backend is pending, the host tests the frontend against a temporary implementation of the approved interface. The host checks the combined changes with the real backend before verification. If a worker fails, its successful peer keeps its handoff. Each attempt counts against the budget.

#### Include an indexed SQLite migration

Select **Add indexed SQLite storage and query optimization** in a new Codex build, or run `uv run --locked factory build --database --budget 9 --timeout 240`. The standard CSV build keeps its in-memory list.

1. After brief approval, the Database Engineer compares SQLite `EXPLAIN QUERY PLAN` output for a scan and two composite index orders. The host uses the sample distribution and checks both sort directions with and without pagination. The frontend can start simultaneously.
2. The factory checkpoints the chosen index, tradeoffs and rollback plan. A separate Database Engineer assignment proposes `database/001_results.sql`. The Docker check applies it twice, checks data preservation, validates columns and the selected index, and requires a covering index search without a temporary sort.
3. The backend uses the checked schema and seed data in temporary SQLite storage. The integration check traces the export query and checks the downloaded CSV. Verification and validation cover the combined patch.

These two database assignments raise the normal budget from seven to nine attempts. A repair may need additional attempts. No application migration runs against a persistent database. The factory’s checkpoint database is separate.

Each check runs in a fresh Docker container using a disposable filesystem. The host keeps accepted content and digests in the run database. The original sample stays unchanged. At `built`, inspect the unified diff with `uv run --locked factory show RUN_ID`. A failed check pauses the affected assignment. Review the problem before retrying or extending the budget.

Set `FACTORY_DOCKER_TEST=1` for the isolated regression tests without inference. Set `FACTORY_LIVE_BUILD=1` for the five-agent version of the live test.

### Verify and approve

Run `uv run --locked factory verify RUN_ID` after the build. The test verifier proposes a single acceptance test module. The host checks the final tree, runs each test in its own container, and gives an independent validator the diff, source, and results. The candidate digest covers the implementation and acceptance tests together.

Blocking findings go back to their owners for up to two repair rounds. The same unresolved finding stops the loop. Earlier results stay in the checkpoint history. A budget pause needs an explicit extension before further Codex calls. At review, inspect the complete diff and the result for every requirement. The printed approve command binds the decision to the checked candidate. This step has no remote effects.

Set `FACTORY_LIVE_REVIEW=1` for `uv run --locked pytest -q tests/test_live.py` to exercise the seven standard roles and local export with scripted decisions on a temporary sample. This allows up to 13 Codex assignments including repairs. It never publishes to GitHub.

### Export or publish a draft

After review approval, `uv run --locked factory export RUN_ID NEW_FOLDER` writes a Git-compatible `candidate.patch` and a local `review.json` record. Keep that record private because it includes local usernames, comments, and run history. The command refuses to overwrite an existing folder.

The optional draft PR pilot requires Git and an authenticated [GitHub CLI](https://cli.github.com/). Set `FACTORY_GH_BIN` to the executable path if `gh` is outside PATH. Use a **separate test repository** whose main branch contains exactly the three unchanged sample files. To prepare those files locally, run `uv run --locked factory seed NEW_FOLDER`. Initialize that folder as the pilot repository keeping the normalized LF contents. Do not point publication at the factory’s own repository.

1. Run `uv run --locked factory publish RUN_ID OWNER/REPO` to fetch and check main and preview the branch, commit, title and body. The preview writes nothing remotely.
2. Review the destination and proposal. Only the printed command with `--approve DIGEST` can push the candidate branch and open one draft PR. A changed base, different destination, conflicting branch or mismatched draft stops publication.
3. If interrupted, repeat the same approved command. It checks existing remote state and records the matching PR URL in SQLite. It never force-pushes, merges or deploys.

The publication tests use a disposable Git remote and a simulated GitHub endpoint. They cover a lost response after PR creation, replay, branch conflicts, modified evidence, and patch application on LF and CRLF checkouts.

## Run the offline walkthrough

Milestones 1 and 2 are available. Seven scripted agents take a CSV export request through three human decisions. All code changes and test results shown in the walkthrough are synthetic. It requires no API key, makes no model calls, and cannot edit a target repository or publish a pull request.

With [uv](https://docs.astral.sh/uv/) installed, run these commands from the repository root.

```sh
uv sync --locked
uv run --locked factory demo
```

The CLI prints the run ID and the available commands at each stop. Prefix the printed `factory` commands with `uv run --locked` when the virtual environment is inactive. Each decision ticket is specific to the pending revision.

1. **Story** — Approve all 300 matching rows or use `revise --scope page` to choose only the 20 visible rows. Revising retires the earlier criterion and returns to story approval.
2. **Brief** — Check the proposed API, affected paths, and checks. Approval runs the simulated engineers, verifier, and validator.
3. **Review** — Inspect the evidence and approve to finish locally. Use `cancel` at any stop to end the run and retain its history.

| To try | Command |
| --- | --- |
| Inspect the pending decision | `uv run --locked factory show RUN_ID` |
| Read the full review packet | `uv run --locked factory show RUN_ID --json` |
| Continue after interruption | `uv run --locked factory resume RUN_ID` |
| Exercise a blocked review | `uv run --locked factory demo --short-export` and approve the all-rows story and brief |
| Exercise the budget pause | `uv run --locked factory demo --budget 2` and approve the story |
| Run the automated checks | `uv run --locked pytest -q` and `uv run --locked ruff check src tests` |

Each simulated agent step consumes one budget unit. Revising a story can require extending the budget. Checkpoints, local usernames, and decision comments stay in `~/.software-factory/demo.sqlite3` by default. Set `FACTORY_DB` to use a different local file. Use one operator process per run at a time.

## Agent roles

| Agent | What it hands off |
| --- | --- |
| [Researcher](.codex/agents/researcher.toml) | A map of relevant code, existing behavior, and open questions |
| [Story writer](.codex/agents/story-writer.toml) | A user story with testable acceptance criteria |
| [Project manager](.codex/agents/project-manager.toml) | A technical brief covering scope, interfaces, and risks |
| [Database engineer](.codex/agents/database-engineer.toml) | Query plan comparison, index choice, rollback plan and checked SQLite migration |
| [Backend engineer](.codex/agents/backend-engineer.toml) | Service changes, unit tests, and an API contract |
| [Frontend engineer](.codex/agents/frontend-engineer.toml) | User-facing changes that follow the agreed contract |
| [Test verifier](.codex/agents/test-verifier.toml) | A pass, failure, or untested result for each acceptance criterion |
| [Validator](.codex/agents/validator.toml) | An independent review that links each gap to the responsible agent |

## Human decisions

1. **Approve the story.** Does it describe the right outcome? Resolve ambiguity before planning.
2. **Approve the technical brief.** Check the proposed interfaces and scope before any engineer changes files.
3. **Review the evidence.** Send gaps back to the responsible agent and repeat the affected checks. Decide whether to open a pull request.

## Inspiration

The workflow draws on Ray Fu’s [YouTube Short](https://www.youtube.com/shorts/CVtd7Me_uP4) and [companion guide](https://www.raycfu.com/guides/software-factory-claude-agents).
