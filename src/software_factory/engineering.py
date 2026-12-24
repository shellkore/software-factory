"""Scoped engineer proposals for the bundled sample. Never import candidate code here."""

import difflib

from . import baseline
from .baseline import Blocked
from .contracts import Brief, Change, Handoff, ProjectProfile, Proposal, Role, Scope

SERVER, WEB, _ = baseline.FILES


def interface(scope: Scope) -> str:
    rows = "all matching rows across pages" if scope == "all" else "only the requested page of 20"
    return (
        "server.results.export_csv(account, status, page, descending=False) returns CSV text "
        f"with header id and {rows}, preserving account, filter and sort. "
        "web.results.render_results keeps its list and adds a download link with a "
        "percent-encoded data:text/csv URI. On export exception show no download, "
        "only a Retry button using location.reload() to retain page state."
    )


def current_build(history: tuple[Handoff, ...]) -> tuple[Handoff, ...]:
    for index in range(len(history) - 1, -1, -1):
        if history[index].document.role == Role.WRITER:
            # A revised story retires the previous brief and its changes immediately.
            return ()
        if history[index].document.role == Role.MANAGER:
            return history[index + 1 :]
    return ()


def snapshot(history: tuple[Handoff, ...]) -> dict[str, str]:
    files = baseline.read_sample()
    for handoff in current_build(history):
        doc = handoff.document
        if not isinstance(doc, Change):
            continue
        path = SERVER if doc.role == Role.BACKEND else WEB
        if doc.paths != (path,) or not doc.content:
            raise Blocked("Invalid recorded candidate path")
        files[path] = doc.content
        if baseline.digest(files) != doc.candidate:
            raise Blocked("Recorded content no longer matches its checked snapshot")
    return files


def patch(files: dict[str, str]) -> str:
    original = baseline.read_sample()
    return "".join(
        line
        for name in sorted(files)
        for line in difflib.unified_diff(
            original.get(name, "").splitlines(True),
            files[name].splitlines(True),
            fromfile=f"a/{name}" if name in original else "/dev/null",
            tofile=f"b/{name}",
        )
    )


def accept(
    role: Role,
    proposal: Proposal,
    project: ProjectProfile,
    brief: Brief,
    scope: Scope,
    files: dict[str, str],
    timeout: int,
) -> Change:
    paths = {Role.BACKEND: SERVER, Role.FRONTEND: WEB}
    path = paths.get(role)
    if path is None or proposal.path != path or not project.permits(role, path):
        raise Blocked("Proposed file outside the assigned scope")
    if proposal.interface != brief.interface or brief.interface != interface(scope):
        raise Blocked("Proposed interface differs from the approved contract")
    content = proposal.content.replace("\r\n", "\n").rstrip() + "\n"
    if (
        not content.strip()
        or "\x00" in content
        or "\r" in content
        or len(content.encode()) > 32768
        or content == files[path]
    ):
        raise Blocked("Invalid or unchanged proposal")
    candidate = files | {path: content}
    change = Change(
        role=role,
        paths=(path,),
        interface=proposal.interface,
        summary=proposal.summary,
        content=content,
        candidate=baseline.digest(candidate),
    )
    change.check_scope(brief)
    check = next(t.check for t in brief.tasks if t.owner == role)
    if check not in project.checks:
        raise Blocked("Unapproved project check")
    baseline.run_checks(candidate, timeout)
    check_contract(candidate, scope, role == Role.FRONTEND, timeout)
    return change.model_copy(update={"checks": ("baseline", check)})


# The harness is fixed by the host. Only the generated source runs in Docker.
CONTRACT = """
import csv, io, sys
from html.parser import HTMLParser
from urllib.parse import unquote
from unittest.mock import patch
from server import results

def ids(text):
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ['id']
    return rows[1:]

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.downloads = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and 'download' in attrs:
            self.downloads.append(attrs['href'])

for reverse in (False, True):
    expected = [str(n) for n in range(1, 301)]
    if reverse:
        expected.reverse()
    if PAGE_ONLY:
        expected = expected[20:40]
    expected = [[n] for n in expected]
    args = ('north', 'open', 2, reverse)
    assert ids(results.export_csv(*args)) == expected
    assert ids(results.export_csv('south', 'open', 1)) == [[str(n)] for n in range(301,306)]
    assert ids(results.export_csv('north', 'closed', 1)) == [['306']]
    if WITH_UI:
        from web.results import render_results
        def download():
            parser = Links()
            parser.feed(render_results(*args))
            url, = parser.downloads
            assert url.startswith('data:text/csv')
            assert ids(unquote(url.split(',',1)[1])) == expected
        download()
        with patch.object(results, 'export_csv', side_effect=RuntimeError('sample failure')):
            error = render_results(*args)
            assert 'data:text/csv' not in error and 'retry' in error.lower()
            assert 'location.reload()' in error and '<button' in error
        download()
print('OK', file=sys.stderr)
"""


def check_contract(files: dict[str, str], scope: Scope, frontend: bool, timeout: int):
    harness = f"PAGE_ONLY = {scope == 'page'}\nWITH_UI = {frontend}\n" + CONTRACT
    baseline.run_checks(files | {"_contract.py": harness}, timeout, "_contract.py")
