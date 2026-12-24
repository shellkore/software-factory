"""Scoped engineer proposals for the bundled sample. Never import candidate code here."""

import difflib
import sqlite3

from . import baseline
from .baseline import Blocked
from .contracts import Brief, Change, Handoff, ProjectProfile, Proposal, QueryPlan, Role, Scope

SERVER, WEB, _ = baseline.FILES
SQL = "database/001_results.sql"
PATHS = {Role.DATABASE: SQL, Role.BACKEND: SERVER, Role.FRONTEND: WEB}


def query_plans():
    """Measure only host-defined alternatives against the known seed distribution."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute(
            "CREATE TABLE results(id INTEGER PRIMARY KEY, account TEXT NOT NULL, status TEXT NOT NULL)"
        )
        db.executemany(
            "INSERT INTO results VALUES(?,?,?)",
            [(i, "north", "open") for i in range(1, 301)]
            + [(i, "south", "open") for i in range(301, 306)]
            + [(306, "north", "closed")],
        )
        plans = {}
        for columns in ("none", "account,status", "status,account"):
            db.execute("DROP INDEX IF EXISTS lookup")
            if columns != "none":
                db.execute(f"CREATE INDEX lookup ON results({columns})")
            plans[columns] = {}
            for order in ("ASC", "DESC"):
                for limit in ("", " LIMIT 20 OFFSET 20"):
                    query = f"SELECT id FROM results WHERE account=? AND status=? ORDER BY id {order}{limit}"
                    plans[columns][query] = [
                        r[3] for r in db.execute("EXPLAIN QUERY PLAN " + query, ("north", "open"))
                    ]
        return plans
    finally:
        db.close()


MIGRATION_CHECK = """
import sqlite3, sys, pathlib
db = sqlite3.connect(':memory:')
sql = pathlib.Path('/work/database/001_results.sql').read_text()
db.executescript(sql)
db.execute("INSERT INTO results VALUES (1,'north','open')")
db.executescript(sql)
assert db.execute("SELECT * FROM results").fetchall() == [(1,'north','open')]
assert [r[1:4] for r in db.execute("PRAGMA table_info(results)")] == [
    ('id','INTEGER',0), ('account','TEXT',1), ('status','TEXT',1)]
assert db.execute("PRAGMA table_info(results)").fetchone()[5] == 1
assert sorted(r[0] for r in db.execute("SELECT type FROM sqlite_master")) == ['index','table']
idx, = db.execute("PRAGMA index_list(results)")
assert not idx[2] and not idx[4]
assert [r[0] for r in db.execute("SELECT name FROM pragma_index_info(?)",(idx[1],))] == COLUMNS
for direction in ('ASC','DESC'):
    for limit in ('',' LIMIT 20 OFFSET 20'):
        query = 'SELECT id FROM results WHERE account=? AND status=? ORDER BY id '+direction+limit
        plan = list(db.execute('EXPLAIN QUERY PLAN '+query,('north','open')))
        assert len(plan)==1 and 'SEARCH results USING COVERING INDEX' in plan[0][3]
print('OK', file=sys.stderr)
"""

# Only used inside the isolated frontend check before the backend exists.
STUB = """
def export_csv(account,status,page,descending=False):
    values = sorted((r.id for r in ROWS if r.account==account and r.status==status),reverse=descending)
    if PAGE_ONLY:
        values = values[(page-1)*20:page*20]
    return chr(10).join(['id', *map(str,values)])
"""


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
        path = PATHS[doc.role]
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
    optimization: QueryPlan | None = None,
    has_backend=False,
    has_frontend=False,
) -> Change:
    path = PATHS.get(role)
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
        or content == files.get(path)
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
    if role == Role.DATABASE:
        if not optimization:
            raise Blocked("Missing query optimization")
        harness = f"COLUMNS={optimization.index_columns.split(',')!r}\n" + MIGRATION_CHECK
        baseline.run_checks(candidate | {"_contract.py": harness}, timeout, "_contract.py")
        return change.model_copy(update={"checks": (check,)})
    if role == Role.FRONTEND and not has_backend:
        candidate[SERVER] += STUB.replace("PAGE_ONLY", str(scope == "page"))
    baseline.run_checks(candidate, timeout)
    check_contract(
        candidate,
        scope,
        role == Role.FRONTEND or has_frontend,
        timeout,
        role == Role.BACKEND or has_backend,
    )
    return change.model_copy(update={"checks": ("baseline", check)})


# The harness is fixed by the host. Only the generated source runs in Docker.
CONTRACT = """
import csv, io, sys
from html.parser import HTMLParser
from urllib.parse import unquote
from unittest.mock import patch
import pathlib, sqlite3
statements = []
connect = sqlite3.connect
def traced_connect(*args, **kwargs):
    db = connect(*args, **kwargs)
    db.set_trace_callback(statements.append)
    return db
if pathlib.Path('/work/database/001_results.sql').exists():
    sqlite3.connect = traced_connect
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
    statements.clear()
    assert ids(results.export_csv(*args)) == expected
    if pathlib.Path('/work/database/001_results.sql').exists() and CHECK_DATABASE:
        assert any(all(word in ' '.join(q.lower().split()) for word in
                   ('select','results','where','account','status','order by')) for q in statements)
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


def check_contract(
    files: dict[str, str], scope: Scope, frontend: bool, timeout: int, check_database=True
):
    harness = (
        f"CHECK_DATABASE = {check_database}\nPAGE_ONLY = {scope == 'page'}\nWITH_UI = {frontend}\n"
        + CONTRACT
    )
    baseline.run_checks(files | {"_contract.py": harness}, timeout, "_contract.py")
