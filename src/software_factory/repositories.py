"""Product catalogs, read-only Git snapshots and repository-relative patch files."""

import difflib
import io
import os
import re
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, model_validator

from .baseline import Blocked, digest
from .contracts import Record, Role, Text

type Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")]
type Owner = Literal[Role.BACKEND, Role.FRONTEND]
MAX_BYTES = 65536


def check_paths(paths):
    """Keep Git paths literal, portable and disjoint, including on Windows."""
    seen = set()
    for path in paths:
        parts = path.casefold().split("/")
        if len(path) > 220 or any(
            not re.fullmatch(r"[a-z0-9_@+()\[\]$-][a-z0-9_@+.()\[\]$-]*", p)
            or p.split(".")[0] in {"secrets", "credentials", "id_rsa", "id_ed25519"}
            or re.match(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", p)
            or p.endswith((".", ".pem", ".key", ".pfx", ".env"))
            for p in parts
        ):
            raise ValueError(f"Unsafe or unsupported file path: {path}")
        key = path.casefold()
        if any(
            key == old or key.startswith(old + "/") or old.startswith(key + "/") for old in seen
        ):
            raise ValueError("Duplicate or overlapping file paths")
        seen.add(key)


class Repository(Record):
    id: Slug
    purpose: Text
    owners: tuple[Owner, ...] = Field(min_length=1, max_length=2)
    url: str = ""
    checkout: str = ""
    files: tuple[Text, ...] = Field(default=(), max_length=100)

    @model_validator(mode="after")
    def validate_location(self) -> Self:
        check_paths([self.id])
        if len(set(self.owners)) != len(self.owners):
            raise ValueError("Duplicate engineer")
        if not self.url and not self.checkout:
            raise ValueError("Specify a repository link or local Git root")
        if self.url:
            url = urlsplit(self.url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or not re.fullmatch(r"https://[a-zA-Z0-9.:-]+/[\w./~-]+", self.url)
                or ".." in url.path.split("/")
            ):
                raise ValueError("Use a credential-free HTTPS repository link")
        if self.checkout and (
            not Path(self.checkout).is_absolute() or self.checkout.startswith(("\\\\", "//"))
        ):
            raise ValueError("Use an absolute local Git root")
        if self.checkout and not self.files:
            raise ValueError("List exact files to share from a local repository")
        check_paths(self.files)
        return self

    def metadata(self):
        return self.model_dump(mode="json", exclude={"checkout"})


class Product(Record):
    name: Slug
    repositories: tuple[Repository, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def unique(self) -> Self:
        for attr in ("id", "url", "checkout"):
            values = [getattr(r, attr) for r in self.repositories if getattr(r, attr)]
            keys = {
                os.path.normcase(os.path.normpath(x))
                if attr == "checkout"
                else x.casefold().rstrip("/").removesuffix(".git")
                for x in values
            }
            if len(keys) != len(values):
                raise ValueError(f"Duplicate repository {attr}")
        return self

    def select(self, ids: tuple[str, ...]):
        if not ids:
            return self.repositories
        selected = tuple(r for r in self.repositories if r.id in ids)
        if len(selected) != len(ids):
            raise Blocked("Unknown or repeated repository selection")
        return selected


def catalog(
    path: Path, save: Product | None = None, replace=False, *, expected: str = ""
) -> dict[str, Product]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS factory_products(name TEXT PRIMARY KEY, spec TEXT NOT NULL)"
        )
        if save:
            if expected:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute(
                    "SELECT spec FROM factory_products WHERE name=?", (save.name,)
                ).fetchone()
                if (
                    not old
                    or digest(Product.model_validate_json(old[0]).model_dump(mode="json"))
                    != expected
                ):
                    raise Blocked("Product changed. Reopen the catalog to edit it.")
                replace = True
            try:
                conn.execute(
                    "INSERT INTO factory_products VALUES (?,?)"
                    + (" ON CONFLICT(name) DO UPDATE SET spec=excluded.spec" if replace else ""),
                    (save.name, save.model_dump_json()),
                )
            except sqlite3.IntegrityError as exc:
                raise Blocked(
                    "Product already exists. Edit the existing catalog to replace it."
                ) from exc
        return {
            name: Product.model_validate_json(spec)
            for name, spec in conn.execute("SELECT name,spec FROM factory_products ORDER BY name")
        }


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
    )
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", *args],
            cwd=root,
            env=env,
            input=data,
            capture_output=True,
            check=True,
            timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise Blocked(
            "Local Git operation failed. Check the repository, commit and file scope."
        ) from exc


class Snapshot(Record):
    repo: Repository
    commit: str = ""
    sources: dict[str, str | None] = Field(default_factory=dict)

    def metadata(self):
        return self.repo.metadata() | {"commit": self.commit or None}


def snapshot(repo: Repository) -> Snapshot:
    if not repo.checkout:
        return Snapshot(repo=repo)
    root = Path(repo.checkout)
    if not (root / ".git").exists() or git(root, "rev-parse", "--show-prefix").strip():
        raise Blocked(f"{repo.id} must point to a local Git root")
    commit = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    # Resolve only exact paths. Batch the blob reads so larger scopes don't
    # launch a separate Git process per file.
    entries = git(root, "ls-tree", "-lz", commit, "--", *repo.files)
    blobs = {}
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        path = name.decode()
        mode, _, oid, size = meta.split()
        if path not in repo.files or mode not in (b"100644", b"100755"):
            raise Blocked(f"Expected a regular file at {repo.id}/{path}")
        if int(size) > MAX_BYTES:
            raise Blocked(f"File over 64 KiB: {repo.id}/{path}")
        blobs[path] = oid
    sources = dict.fromkeys(repo.files)
    for path in sources.keys() - blobs.keys():
        # A missing leaf below a symlink, file or submodule is not a new file.
        for parent in Path(path).parents:
            if parent == Path("."):
                break
            item = git(root, "ls-tree", "-z", commit, "--", parent.as_posix())
            if item:
                if not item.startswith(b"040000 "):
                    raise Blocked(f"Invalid directory in {repo.id}/{path}")
                break
    if blobs:
        stream = io.BytesIO(
            git(root, "cat-file", "--batch", data=b"\n".join(blobs.values()) + b"\n")
        )
        for path, oid in blobs.items():
            header = stream.readline().split()
            if len(header) != 3 or header[:2] != [oid, b"blob"]:
                raise Blocked(f"Missing Git blob for {repo.id}/{path}")
            try:
                text = stream.read(int(header[2])).decode("utf-8")
            except UnicodeError as exc:
                raise Blocked(f"Expected UTF-8 in {repo.id}/{path}") from exc
            if stream.read(1) != b"\n" or "\x00" in text:
                raise Blocked(f"Invalid text file in {repo.id}/{path}")
            sources[path] = text
    return Snapshot(repo=repo, commit=commit, sources=sources)


def checked_patch(before: dict[str, str | None], after: dict[str, str], *, check=True) -> str:
    """Build a repository-relative diff. Check it in isolation before acceptance."""
    check_paths(after)
    diff = []
    for path, content in sorted(after.items()):
        original = before[path]
        if (
            not content.strip()
            or "\x00" in content
            or len(content.encode()) > MAX_BYTES
            or content == original
        ):
            raise Blocked(f"Invalid or unchanged content for {path}")
        for line in difflib.unified_diff(
            (original or "").splitlines(True),
            content.splitlines(True),
            fromfile="a/" + path if original is not None else "/dev/null",
            tofile="b/" + path,
        ):
            diff.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    patch = "".join(diff)
    if check:
        with tempfile.TemporaryDirectory(prefix="factory-diff-") as tmp:
            root = Path(tmp)
            for path in after:
                if before[path] is not None:
                    target = root / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(before[path].encode())
            git(root, "apply", "--check", "--whitespace=nowarn", "-", data=patch.encode())
    return patch
