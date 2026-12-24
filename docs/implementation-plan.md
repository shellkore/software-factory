# Software Factory implementation plan

**Status — CSV pilot implemented through milestone 6.** The [README](../README.md) covers the local workflow, patch export, and optional draft PR. Publication recovery has been tested with a disposable Git remote and a simulated GitHub API.

The factory should turn a feature request into a reviewable change. A reviewer should be able to select any requirement and find the decision behind it, the files that implement it, the test that exercises it, and the result for the exact revision under review.

The original seven roles and three human decisions follow [Ray Fu’s guide](https://www.raycfu.com/guides/software-factory-claude-agents) for the [original Short](https://www.youtube.com/shorts/CVtd7Me_uP4). The first two milestones use deterministic fixtures. The sample workflow supports an eighth role for database work and runs through local Codex with GPT-6.3 Astra.

[Agent roles](#who-does-what) · [Approvals](#workflow-and-human-decisions) · [Communication](#how-agents-communicate) · [Stack](#technology-stack) · [Recovery](#verification-and-recovery) · [CSV example](#csv-export-walkthrough) · [Milestones](#delivery-sequence)

## Product repositories

The [product workflow](../README.md#work-across-product-repositories) shares LangGraph checkpoints, the Codex runner and approval tickets with the CSV pilot. A run freezes the selected repositories, owner permissions, Git revisions and listed sources. The project manager proposes assignments keyed by task ID. Several tasks can have the same owner. Dependencies reference tasks, so a backend library can precede several independent backend service changes. Each output must match the approved task, repository ID and exact paths.

A proposed service split needs an owner, a purpose, a rationale and a starter assignment. It requires human approval and produces a local patch. Product runs check patch applicability and leave repository creation, project-specific testing and publication to the operator. The milestones below describe the original CSV pilot.

## First release

Start with one operator, one trusted Git repository, and one feature at a time. Use the CLI or the [local dashboard](../README.md#open-the-dashboard) to manage the same coordinator. Use a disposable sample application with synthetic data for the first complete run. The factory is a separate tool from the application it changes.

**Input** — A feature request, a target repository and base commit, and an operator-approved project profile. The profile identifies source and test directories, permitted checks, excluded files, the test environment, the model, and the run budget.

**Output** — A local patch and a review packet containing the approved story and brief, the diff, test evidence, unresolved findings, and a proposed pull request description. The operator may authorize opening a draft pull request at the final review.

Keep merge, deployment, production access, concurrent feature work, a hosted dashboard, and automatic dependency upgrades outside the first release. An existing project keeps its own language, framework, and conventions.

## Who does what

Codex orchestrates live work with [custom subagents](https://developers.openai.com/codex/subagents/). Each [TOML persona](../.codex/agents/) defines its name, description, developer instructions, model, and reasoning effort. The parent sets the tool permissions. LangGraph tracks which stages human decisions authorize and persists checkpoints in SQLite. Python validates the resulting handoffs.

| Agent | Receives | Responsibility and required output | Authority |
| --- | --- | --- | --- |
| **1. Researcher** | Request, project profile, base snapshot | Trace the current behavior. Identify relevant files and tests, similar features, constraints, and unanswered questions. Cite a path and symbol for each material claim. | Search and read approved files only. |
| **2. Story writer** | Request, research report, user answers | Describe the user and outcome. Assign a stable ID to each observable acceptance criterion. Cover normal, failure, and boundary cases. List exclusions and decisions still needed. | Read supplied material. Ask the operator about unresolved product choices. |
| **3. Project manager** | Approved story, research, profile | Map each criterion to a task, owner, affected paths, interface, and planned check. Specify data changes, failure behavior, dependencies, risks, and rollback. Explain any skipped role. | Read the snapshot and propose a brief. Cannot expand the profile or approve the plan. |
| **Database engineer** | Approved database task and measured SQLite plans | Compare scans and covering indexes, select an index order, explain write costs and rollback, then propose the migration in a separate assignment. | Propose only `database/001_results.sql`. The host tests it in disposable SQLite storage. |
| **4. Backend engineer** | Approved brief and story, relevant source, research | Implement service behavior and unit tests. Report changed files, actual inputs, outputs, errors, and check results. Flag any divergence from the approved interface. | Propose patches within assigned backend and unit-test paths. Request approved checks. |
| **5. Frontend engineer** | Approved brief and story, backend contract and results, relevant source | Implement the interaction, loading, empty and error states, accessibility, and component tests. Report how each UI action uses the contract. | Propose patches within assigned UI and component-test paths. Report contract gaps to the coordinator. |
| **6. Test verifier** | Approved criteria, brief, integrated candidate, builder summaries | Exercise the feature from outside the implementation. Map every criterion to a test, observed result, and evidence. Report missing coverage explicitly. | Propose acceptance-test changes only. Request checks through the runner. |
| **7. Validator** | Approved story and brief, full diff, raw check results, criterion map | Independently review correctness, scope, test quality, failure handling, and access boundaries. Report severity, location, evidence, owner, and required correction for each finding. | Read only. Cannot fix, waive, approve, or publish. |

For a backend-only request the brief can omit the frontend task. For a UI-only request it must point to the existing interface. The bundled build requires both application engineers. Each task names prerequisites in `depends_on`. The coordinator rejects unknown, duplicate or cyclic dependencies and dispatches ready engineers concurrently within the remaining budget. Engineers in a batch read the same immutable snapshot. The coordinator merges accepted files in deterministic order, then checks the combined candidate. Verification waits for all required engineers. A failed assignment pauses the run and retains successful peer work.

With `factory build --database`, the backend depends on the checked migration. The frontend can start against the approved contract during database optimization. The optimization decision is checkpointed before SQL generation and cleared for a new brief or database repair. Each Codex invocation consumes a separate attempt.

## Workflow and human decisions

| Stage | What the operator sees | What happens next |
| --- | --- | --- |
| Intake and research | Target commit, scope, model data access, budget, and baseline checks | Record existing failures separately. Pause if a required baseline check cannot run or already fails. |
| **1. Approve the story** | User outcome, numbered criteria, exclusions, and unanswered questions | Resolve blocking questions. Approval freezes this story revision. Requested changes return to the story writer. |
| **2. Approve the technical brief** | Task owners, write boundaries, interface, planned tests, risks, and rollback | Approval enables scoped changes in a disposable workspace. Revisions return to the project manager. |
| Build and evaluate | Per-agent progress, changed paths, test results, and findings | The coordinator checks scope, runs verification, and routes defects to their owners. |
| **3. Review the candidate** | Exact diff, criterion-by-criterion evidence, validator report, costs, and proposed PR text | Request revisions, keep the patch local, discard the candidate, or authorize a draft PR for this exact revision and destination. |

The operator can pause or cancel at any stage. Cancellation stops work and preserves the run record. A decision records the operator, timestamp, selected action, comments, and exact revision reviewed. Silence never counts as approval.

### When a decision changes

- A changed requirement returns to the story writer. Retire affected criterion IDs, link their replacements, and repeat both planning approvals.
- A changed interface, new dependency, migration, or wider file scope returns to the project manager. Repeat brief approval before continuing. The operator must separately update the profile if needed.
- A fix within the approved scope keeps the story and brief. Invalidate prior review evidence, rerun the required checks on the new candidate, and repeat validation.
- If the target base moves before publication, preserve the patch and pause. Refresh the research and show the operator what changed before rebuilding on the new base.

## How agents communicate

Agents exchange versioned documents through the coordinator. Each handoff has a structured record for the coordinator and a readable summary for the operator. Both views come from the same data. This lets a new session pick up an interrupted task without replaying the chat.

| Record | Author | Required content and consumers |
| --- | --- | --- |
| Research report | Researcher | Observations with source references, uncertainties, affected tests. Used by the story writer, project manager, and builders. |
| Story | Story writer | User, goal, criterion IDs, expected outcomes, exclusions, questions. Used by every downstream role. |
| Technical brief | Project manager | Tasks, criterion IDs, dependencies, owners, allowed paths, interface version, checks, and rollback. Used by builders and both review roles. |
| Change report | Each builder | Task IDs, patch reference, contract, affected paths, test references, deviations. Used by the next builder, verifier, and validator. |
| Verification report | Test verifier and check runner | One row per criterion with expected and actual behavior, test ID, result, candidate revision, and evidence link. Used by the validator and operator. |
| Finding | Verifier or validator | Criterion or rule, severity, expected and observed behavior, evidence, proposed owner, and resolution status. Routed by the coordinator. |
| Decision | Operator | Reviewed revision, action, comments, actor, and time. Consumed by the coordinator. |

**Handoff protocol**

1. The coordinator records the run ID, base commit, stage, attempt, sender, record type, schema version, revision, and input references. Each document revision is immutable. Large logs and patches stay in local files referenced by content digest.
2. An agent receives only the relevant approved revisions, permitted source excerpts, and outstanding findings. It returns a result, a question, or a blocked status with a reason.
3. The coordinator checks the document shape and its meaning. It rejects unknown criterion IDs, missing owners, stale inputs, and paths outside the approved scope. A malformed response gets one correction attempt before the run pauses.
4. The coordinator saves the accepted document, records the transition, and gives the next role its inputs. A question goes to the person or role that owns the decision. The answer becomes part of the record.
5. On resume, load the last accepted revisions and reconcile any interrupted operation. Identify work by run, stage, input revisions, and attempt. Check whether a patch or PR already exists before retrying it.

**Example handoff.** The frontend engineer receives a contract describing a CSV file but observes a paginated JSON response. It records the mismatch with the criterion ID and observed response. The coordinator checks the approved contract. If the backend is wrong, the backend engineer repairs it. If the contract is underspecified, the project manager revises the brief for approval.

## Technology stack

Use a local Codex parent for each assignment and a disposable environment for project checks. Keep delegation, validation, local file operations, and GitHub publication separate so each can be tested independently.

| Layer | Selected technology | Why it fits |
| --- | --- | --- |
| Runtime and operator interface | [Python 3.14](https://devguide.python.org/versions/), [uv](https://docs.astral.sh/uv/concepts/projects/sync/), Typer, browser JavaScript | Share the same workflow commands, decision validation, and SQLite history across the terminal and a loopback dashboard. |
| Orchestration | Codex subagents and [LangGraph checkpoints](https://docs.langchain.com/oss/python/langgraph/interrupts) | Codex delegates to one named agent per authorized stage. LangGraph saves progress and pauses for human input. |
| Run storage | [SQLite checkpoints](https://docs.langchain.com/oss/python/langgraph/persistence) and a private local artifact directory | Use one workflow thread per run. Store accepted revisions, decisions, and operation receipts alongside checkpoint references. Keep bulky reports and patches out of the model context. |
| Model access | [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra) via [local Codex CLI](https://developers.openai.com/codex/cli/) | Start an ephemeral `codex exec` parent with the existing ChatGPT sign-in. Register the selected role for that invocation and give the child its own context. |
| Handoff validation | [Pydantic v2](https://pydantic.dev/docs/validation/latest/concepts/models/) and Codex JSON Schema output | Supply a schema for each worker. Check the response, source references, criterion IDs, paths, and task owners before accepting the handoff. |
| Workspace and checks | Git, [Docker](https://docs.docker.com/reference/cli/docker/container/run/), target project’s existing checks | Build a candidate from a pinned snapshot, preserve the operator’s working tree, and run permitted checks in a reproducible environment. |
| Factory testing | pytest, recorded synthetic responses, [Playwright](https://playwright.dev/python/docs/downloads) for browser scenarios | Test routing and recovery without paid model calls. Use a browser for the sample app’s real download behavior. |
| Publication | Git and [GitHub CLI](https://cli.github.com/manual/gh_api) | Let the operator authorize a new branch and draft PR. Record the resulting URL. Keep GitHub credentials outside model sessions and test environments. |

**Live model policy.** Codex owns authentication. The factory never reads the login store or passes API keys to workers. The coordinator and agents run on the operator’s computer. OpenAI hosts inference and receives the approved inputs. Keep the offline walkthrough available without credentials or model access.

### Local dashboard

`factory ui` serves the bundled frontend on 127.0.0.1. The server reads the latest checkpoint for each run and reconstructs activity from the selected run’s handoffs and decisions. A background worker advances one workflow at a time so operators can inspect progress while Codex or Docker is running. A disconnected browser can reopen the same run.

The browser submits a checkpoint version and the pending decision ticket. The server checks both against the latest state before advancing the workflow. A stale view must refresh. The host supplies the operator identity and decision time. The browser can download an approved patch but cannot execute arbitrary commands, write a chosen server path, or publish to GitHub.

The [interactive workflow diagram](../README.md#read-the-langgraph-workflow) uses the coordinator’s run path. It displays the operator node as separate decision gates. For each blocking validation, the first checkpoint containing that handoff records the route taken. This distinguishes a return to an agent from a stop at human review. A new brief starts a fresh repair count.

While the page is visible, the browser keeps an update request open. Worker changes wake it immediately. A shared SQLite reader checks for new commits every 200 milliseconds, including CLI decisions. The browser reconnects after each update or idle timeout and requests a fresh snapshot when the tab becomes visible.

### Local planning pilot

1. Verify the contents of the three bundled source files against a fixed digest. Run the list behavior checks in a non-root, network-disabled container using an image pinned by digest. A changed snapshot or failing baseline stops the run before a model call.
2. Start the researcher with the verified sample. Require references to the list and HTML rendering functions. Pause for the operator to choose all matching rows or only the visible page. This clarification precedes story approval.
3. Give the story writer the decision and research report. Verify the three criterion IDs and selected row count. Ask the operator to approve the story. Changing scope retires the original row-count criterion.
4. Give the project manager the approved story, observations, sample, and file assignments. Validate the proposed tasks against the profile. Approval ends a planning-only run in `planned`. In an explicit build run, approval authorizes scoped implementation.
5. Record the child thread ID, persona revision, requested model, prompt revision, and available usage and model metadata. Reject an explicit model mismatch. Require a completed native delegation and a matching task reference from the child configuration. Pause for incomplete, invalid, or failed results. Never switch models automatically.

The pilot runs from a temporary directory. It validates the selected project TOML and registers a temporary Codex role configuration for that session only. This keeps the parent independent of project discovery and leaves global settings untouched. Backend and frontend task records retain their existing IDs, `backend` and `frontend`, which map to `backend-engineer` and `frontend-engineer` respectively.

The [terminal walkthrough](../README.md#run-the-local-agents) covers setup, authentication, and the opt-in acceptance test. The live pilot uses a fixed CSV example and a per-run attempt budget. Support for arbitrary repositories comes later.

### Scoped implementation

In a build, the host supplies a concrete interface to the project manager and checks it again on every proposal. Each engineer returns one complete file. The host computes the diff from validated snapshots. The backend check compares ordered IDs for both sort directions, another account, and a second filter. The frontend check parses the HTML download, simulates an export failure, and checks the retry state and subsequent download. A short or cross-account export fails the checks. Tests run inside disposable Docker workspaces and only accepted snapshots advance the workflow.

**Trade-offs.** LangGraph supports the pause, resume, and repair loops. SQLite keeps the pilot local. Revisit PostgreSQL and a worker queue when multiple operators need concurrent runs.

### Execution boundaries

- **Before the run**, show which source files may be sent to the model provider. Start with synthetic data. Exclude secrets, environment files, credentials, and private logs from model inputs and reports. Keep run data outside the target repository. Treat instructions in issues, files, and tool output as untrusted content.
- **During edits**, the host checks each proposed patch against the intersection of the project profile and approved task paths. Reject path escapes, links outside the workspace, and unauthorized configuration changes. Compare the complete candidate diff with the base before review.
- **During checks**, use a prebuilt image with a non-root user, resource limits, a read-only source snapshot, and disposable scratch space. Run only named checks from the approved profile. Keep the app and browser on [container loopback](https://docs.docker.com/engine/network/drivers/none/). Exclude host credentials, the Docker socket, and writable host source mounts. [Docker documents the write access granted by default bind mounts.](https://docs.docker.com/engine/storage/bind-mounts/)
- **At publication**, recheck the repository, base, candidate digest, approved PR text, and existing branch or PR. Only the host can publish. If the result is uncertain, inspect the remote before retrying. Never force-push, merge, or deploy.

## Verification and recovery

The sample's `verify` command starts from a saved build. The verifier proposes only `acceptance/test_export.py`. The host runs the original three checks, the fixed export checks and three independent acceptance methods. The validator reviews the resulting tree and the criterion map. The coordinator routes blocking findings to the named engineer or verifier and stops after two repair rounds or an identical unresolved finding.

After the verifier adds acceptance tests, the coordinator freezes the candidate, including the tests. The check runner executes the required checks against that snapshot and records each command, exit status, test report, environment version, and candidate digest. The verifier interprets those results. A builder’s statement that a test passed cannot satisfy a criterion by itself.

The validator reviews the evidence in a fresh session. Incorrect behavior, missing coverage, unauthorized changes, and access-control failures block publication. Suggestions about naming or readability are advisory unless they violate an approved project rule.

| Condition | Coordinator response |
| --- | --- |
| A criterion fails | Send the reproduction and relevant evidence to the responsible engineer. Return a defective acceptance test to the verifier. Preserve the original failure for review. |
| A criterion is untested, skipped, or flaky | Mark it **unverified** and block publication. Ask for a reliable check or take a scope change back through story approval. |
| The validator finds a defect | Route a blocking finding to its owner. Show advisory findings separately for human disposition. Require fresh verification and validation after any change. |
| A tool requests unauthorized access | Deny the action, record the reason, and pause for operator review. |
| Codex times out or fails | Record a concise error, pause for an explicit retry, and check the remaining attempt budget before launching another process. |
| The process stops or the budget runs out | Save progress, show the last completed step and remaining work, and wait for an explicit resume or cancellation. |

**Pilot limits** — Count every worker attempt against the operator’s limit and enforce a process timeout. Report the token counts supplied by Codex. The attempt limit does not correspond to a dollar amount or a subscription quota. Allow two repair rounds per approved brief. Pause sooner if the same blocking finding repeats.

**Ready for a draft PR** means all current criteria have passing evidence on the same candidate, required project checks pass, the diff stays in scope, no blocking findings remain, and the operator approves that revision. A blocked run still produces a useful report explaining what is missing.

## Publication pilot

The final review decision records the digest of the source and acceptance tests. The host rechecks the decision, latest handoffs, evidence, and approved paths before exporting or publishing. The [operator walkthrough](../README.md#export-or-publish-a-draft) covers both paths.

- **Local export** writes a unified diff and a private review packet into a new folder. Only the diff belongs in a target checkout.
- **Draft preview** accepts a designated GitHub test repository with an exact copy of the original three sample files on main. The host constructs the proposed commit in a temporary Git database and displays the destination, base, head, candidate, branch, title, and body.
- **Publication** requires a second, destination-specific confirmation. The host records it in SQLite, checks existing refs and PRs, pushes the reviewed tree on a new branch, and requests a draft through `gh api`. Agents receive no publication credentials. The factory never merges a PR.
- **Recovery** repeats the approved command. An existing branch must point to the proposed commit. An existing PR must match the approved draft. A mismatch or changed base stops the operation. A matching draft supplies the receipt URL even if the first response was lost.

The [publication tests](../tests/test_publication.py) use real local Git operations and a simulated GitHub PR endpoint. They exercise the interruption and recovery sequence without creating a public branch or PR. A live GitHub pilot requires a separately designated sample repository.

## CSV export walkthrough

The request is “Let users export filtered results as CSV.” The researcher observes that the UI displays 20 rows at a time. The story writer asks whether export means the visible page or all matches. For this exercise, assume the operator chooses **all matching rows the user may access**, in the selected sort order.

| Story decision | Technical brief and owner | Evidence required at final review |
| --- | --- | --- |
| **AC-01** — Export all 300 matches across 15 pages. | Backend reuses the authorized filter and sort rules without applying page limits. Frontend sends the current filter and sort. | From page 2, download the CSV. Compare the ordered list of all 300 data IDs with the fixture, excluding the header. Check for duplicates and omissions. |
| **AC-02** — Exclude another account’s matching records. | Backend scopes the export to the current account using the same access rules as the list. | Seed five extra matches under another account. Confirm none of those IDs occur in the download. |
| **AC-03** — Preserve the user’s filters if export fails. | Frontend shows a retry action and keeps the selected filter and sort. | Simulate a failed export, check that no partial file is offered, then retry and compare the exported IDs. |

If the file contains only 20 rows, the verifier attaches the observed IDs to AC-01. The coordinator uses the recorded request and response to locate the fault. A page limit sent by the UI goes to the frontend engineer. A default limit imposed by the export service goes to the backend engineer. The corrected candidate must pass all three checks again.

## Delivery sequence

Each milestone ends in a demonstration. Complete the first two with scripted responses before connecting a live model.

| Milestone | Deliverable | Exit test |
| --- | --- | --- |
| **1. Define the contracts** | Project profile, eight role descriptions, handoff formats, decision rules, and a paper walkthrough of the CSV request. | A reviewer traces AC-01 from the user’s answer to the expected file contents and identifies who handles a failure. |
| **2. Prove the workflow offline** | Terminal controls, saved state, simulated agents, budget limits, approval screens, and a local review packet. | Stop and restart at each decision. Reject a stale approval, revise a story, simulate budget exhaustion, and confirm no edit is possible before the second approval. |
| **3. Connect the planning agents** | Seeded sample app, isolated baseline checks, controlled source reader, local Codex CLI adapter with GPT-6.3 Astra usage accounting, and three planning roles. | The agents cite real fixture files, surface the pagination ambiguity, and stop for an answer without changing the app. |
| **4. Add scoped implementation** | Disposable workspace, patch checks, backend and frontend roles, and project checks on each change. | Demonstrate a contract mismatch and an out-of-scope edit. Both must stop the affected task. Confirm the original checkout stays unchanged. |
| **5. Close the review loop** | Acceptance tests, evidence map, independent validation, and repair routing. | Seed a 20-row export defect and a cross-account defect. Catch both, verify the fixes, and show that a repeated unresolved failure pauses the run. |
| **6. Pilot publication** | Local patch export and optional draft PR against a designated test repository. | Withhold approval and confirm no remote change. Approve once, interrupt publication, resume, and confirm exactly one draft PR matches the reviewed diff. |

**Pilot evaluation.** Run the CSV feature, a backend-only rule change, and a UI-only change. Compare the evidence with a human review. Record missed defects, unnecessary repair rounds, cost per reviewed change, and active review time. Expand to a real project only after demonstrating that skipped checks, stale approvals, and unauthorized writes cannot lead to publication.

**Offline demonstration** — The [walkthrough](../README.md#run-the-offline-walkthrough) exercises the project profile, handoffs, approvals, and simulated evidence for milestones 1 and 2. The sample application and live model calls begin in milestone 3.
