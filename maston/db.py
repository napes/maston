"""The registry's database: the schema, and every query."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .index import Item
from .manifest import RESERVED_SCOPES, RULES, Manifest, crate_name, version_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, admin INTEGER NOT NULL DEFAULT 0,
  verifier INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (sha256 TEXT PRIMARY KEY, user INTEGER NOT NULL REFERENCES users, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scopes (name TEXT PRIMARY KEY, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scope_owners (scope TEXT NOT NULL REFERENCES scopes, user INTEGER NOT NULL REFERENCES users,
  PRIMARY KEY (scope, user));
CREATE TABLE IF NOT EXISTS packages (name TEXT PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes, crate TEXT NOT NULL,
  latest TEXT NOT NULL, created REAL NOT NULL, builtin INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS versions (package TEXT NOT NULL REFERENCES packages, version TEXT NOT NULL,
  archive_sha256 TEXT NOT NULL, integrity TEXT NOT NULL, size INTEGER NOT NULL, manifest TEXT NOT NULL,
  module_bazel TEXT NOT NULL, readme TEXT NOT NULL, stats TEXT NOT NULL, publisher TEXT NOT NULL, published REAL NOT NULL,
  yanked TEXT NOT NULL DEFAULT '', downloads INTEGER NOT NULL DEFAULT 0, record TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (package, version));
CREATE TABLE IF NOT EXISTS dependencies (package TEXT NOT NULL, version TEXT NOT NULL, needs TEXT NOT NULL,
  least TEXT NOT NULL, test INTEGER NOT NULL, PRIMARY KEY (package, version, needs));
CREATE INDEX IF NOT EXISTS dependents ON dependencies (needs);
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, package TEXT NOT NULL, version TEXT NOT NULL, kind TEXT NOT NULL,
  name TEXT NOT NULL, module TEXT NOT NULL, statement TEXT NOT NULL, clauses TEXT NOT NULL, doc TEXT NOT NULL,
  source TEXT NOT NULL, file TEXT NOT NULL, line INTEGER NOT NULL, exported INTEGER NOT NULL,
  size INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS items_of ON items (package, version, module, name);
CREATE INDEX IF NOT EXISTS items_named ON items (package, version, name);
CREATE INDEX IF NOT EXISTS items_counted ON items (package, version, kind, exported);
CREATE TABLE IF NOT EXISTS symbols (symbol TEXT NOT NULL, item INTEGER NOT NULL REFERENCES items ON DELETE CASCADE, count INTEGER NOT NULL,
  PRIMARY KEY (symbol, item)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS symbols_of ON symbols (item);
"""

TOKEN = re.compile(r"[\w?'-]+|[^\s\w()]+")
PIECES = re.compile(r"[-_:.◌]+")


class Refused(Exception):
    """A request that the registry turns down, with an HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def kind_of(row) -> str:
    """The kind of a version's package. All of a package's versions have one."""
    return json.loads(row["manifest"])["kind"]


def verdict(row) -> str:
    return json.loads(row["record"])["verdict"] if row["record"] else "pending"


class Database:
    def __init__(self, folder: Path):
        self.folder = folder
        (folder / "archives").mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        # The index can always be made again from the archives, so a change to its tables drops it (`maston reindex`).
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(items)")}
        if columns and "size" not in columns:
            self.db.executescript("DROP TABLE symbols; DROP TABLE items;")
        self.db.executescript(SCHEMA)

    @property
    def db(self) -> sqlite3.Connection:
        """This thread's connection. The server answers from several threads, and a transaction belongs to a connection."""
        if not hasattr(self._local, "db"):
            db = sqlite3.connect(self.folder / "maston.sqlite", timeout=30)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("PRAGMA foreign_keys = ON")
            self._local.db = db
        return self._local.db

    # Users, tokens and scopes

    def add_user(self, name: str, admin=False, verifier=False) -> str:
        """Makes the user if there is none, and gives a new token, which is kept only as a hash."""
        token = "maston_" + secrets.token_urlsafe(32)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO users (name, admin, verifier, created) VALUES (?, ?, ?, ?)", (name, admin, verifier, time.time()))
            self.db.execute("UPDATE users SET admin = admin OR ?, verifier = verifier OR ? WHERE name = ?", (admin, verifier, name))
            user = self.db.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()["id"]
            self.db.execute("INSERT INTO tokens VALUES (?, ?, ?)", (hashlib.sha256(token.encode()).hexdigest(), user, time.time()))
        return token

    def user_of(self, token: str):
        digest = hashlib.sha256(token.encode()).hexdigest()
        return self.db.execute("SELECT users.* FROM tokens JOIN users ON users.id = tokens.user WHERE sha256 = ?", (digest,)).fetchone()

    def _claim_scope(self, scope: str, user) -> None:
        """The first to publish to a scope owns it. A reserved one is for administrators."""
        if user["admin"]:
            self.db.execute("INSERT OR IGNORE INTO scopes VALUES (?, ?)", (scope, time.time()))
            return
        if scope in RESERVED_SCOPES:
            raise Refused(403, f"the scope `{scope}` is reserved")
        if self.db.execute("INSERT OR IGNORE INTO scopes VALUES (?, ?)", (scope, time.time())).rowcount:
            self.db.execute("INSERT INTO scope_owners VALUES (?, ?)", (scope, user["id"]))
        elif not self.db.execute("SELECT 1 FROM scope_owners WHERE scope = ? AND user = ?", (scope, user["id"])).fetchone():
            raise Refused(403, f"the scope `{scope}` belongs to someone else")

    # Publishing

    def publish(self, manifest: Manifest, archive: bytes, integrity: str, readme: str, stats: dict, items: list[Item], user, builtin=False) -> bool:
        """Adds a version. False if these very bytes were published already."""
        digest = hashlib.sha256(archive).hexdigest()
        with self.db:
            old = self.version(manifest.name, manifest.version)
            if old:
                if old["archive_sha256"] == digest:
                    return False
                raise Refused(409, f"{manifest.name} {manifest.version} is published already, and a version never changes")
            self._claim_scope(manifest.scope, user)
            package = self.package(manifest.name)
            if package and (kind := kind_of(self.version(manifest.name, package["latest"]))) != manifest.kind:
                raise Refused(409, f"{manifest.name} is of kind {kind}, and a package can't change its kind")
            crates = manifest.dependencies | manifest.test_dependencies
            for table, kind, wanted in (("dependencies", "library", crates), ("theories", "theory", manifest.theories)):
                for name, version in wanted.items():
                    row = self.version(name, version)
                    if not row:
                        raise Refused(422, f"it depends on {name} {version}, which isn't published")
                    if kind_of(row) != kind:
                        raise Refused(422, f"{name} is of kind {kind_of(row)}, and {table} holds only kind {kind}")
                    if self.package(name)["builtin"]:
                        raise Refused(422, f"{name} comes with the toolchain, so it isn't a package to depend on (a theory lists it in toolchain.antt)")
            # The toolchain's libraries are only indexed, and never built from maston's rules.
            if manifest.rules and not builtin:
                row = self.version(RULES, manifest.rules)
                if not row or kind_of(row) != "rules":
                    raise Refused(422, f"it is built with {RULES} {manifest.rules}, which isn't published")
            if package is None:
                self.db.execute("INSERT INTO packages VALUES (?, ?, ?, ?, ?, ?)", (manifest.name, manifest.scope, manifest.crate, manifest.version, time.time(), builtin))
            path = self.archive_path(manifest.name, manifest.version)
            path.write_bytes(archive)
            self.db.execute(
                "INSERT INTO versions (package, version, archive_sha256, integrity, size, manifest, module_bazel, readme, stats, publisher, published)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (manifest.name, manifest.version, digest, integrity, len(archive), json.dumps(asdict(manifest)), manifest.module_bazel(), readme,
                 json.dumps(stats), user["name"], time.time()),
            )
            # maston/rules isn't among these: every package is built with it.
            for name, version in (crates | manifest.theories).items():
                test = name in manifest.test_dependencies and name not in manifest.dependencies
                self.db.execute("INSERT INTO dependencies VALUES (?, ?, ?, ?, ?)", (manifest.name, manifest.version, name, version, test))
            self._add_items(manifest.name, manifest.version, items)
            self._choose_latest(manifest.name)
        return True

    def _add_items(self, name: str, version: str, items: list[Item]) -> None:
        for item in items:
            text = " ".join([item.statement, *(c[2] for c in item.clauses)])
            counts = Counter(TOKEN.findall(text))
            cursor = self.db.execute(
                "INSERT INTO items (package, version, kind, name, module, statement, clauses, doc, source, file, line, exported, size)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, version, item.kind, item.name, item.module, item.statement, json.dumps(item.clauses, ensure_ascii=False),
                 item.doc, item.source, item.file, item.line, item.exported, counts.total()),
            )
            counts[item.name] += 1
            for piece in PIECES.split(item.name):
                if piece and piece not in counts:
                    counts[piece] = 1
            self.db.executemany("INSERT INTO symbols VALUES (?, ?, ?)", [(s, cursor.lastrowid, n) for s, n in counts.items()])

    def replace_items(self, name: str, version: str, stats: dict, items: list[Item]) -> None:
        """Indexes a version again, for a better indexer. Nothing that was published changes."""
        with self.db:
            self.db.execute("DELETE FROM items WHERE package = ? AND version = ?", (name, version))
            self.db.execute("UPDATE versions SET stats = ? WHERE package = ? AND version = ?", (json.dumps(stats), name, version))
            self._add_items(name, version, items)

    def _choose_latest(self, name: str) -> None:
        """The version that people get by default: not one that failed or was yanked, nor a prerelease, if there is another."""

        def rank(row):
            return verdict(row) != "failed" and not row["yanked"], "-" not in row["version"], version_key(row["version"])

        best = max(self.db.execute("SELECT * FROM versions WHERE package = ?", (name,)), key=rank)
        self.db.execute("UPDATE packages SET latest = ? WHERE name = ?", (best["version"], name))

    def add_record(self, name: str, version: str, record: dict) -> None:
        row = self.version(name, version)
        if not row:
            raise Refused(404, f"there is no {name} {version}")
        if record.get("archive_sha256") != row["archive_sha256"]:
            raise Refused(409, "the record is of another archive")
        if record.get("verdict") not in ("proved", "conditional", "failed"):
            raise Refused(422, "a record's verdict is proved, conditional or failed")
        with self.db:
            self.db.execute("UPDATE versions SET record = ? WHERE package = ? AND version = ?", (json.dumps(record), name, version))
            self._choose_latest(name)

    def yank(self, name: str, version: str, reason: str, user) -> None:
        if not self.version(name, version):
            raise Refused(404, f"there is no {name} {version}")
        owns = self.db.execute("SELECT 1 FROM scope_owners WHERE scope = ? AND user = ?", (name.split("/")[0], user["id"])).fetchone()
        if not (owns or user["admin"]):
            raise Refused(403, f"{name} belongs to someone else")
        with self.db:
            self.db.execute("UPDATE versions SET yanked = ? WHERE package = ? AND version = ?", (reason, name, version))
            self._choose_latest(name)

    # Reading

    def archive_path(self, name: str, version: str) -> Path:
        return self.folder / "archives" / f"{name.replace('/', '.')}-{version}.tar.gz"

    def count_download(self, name: str, version: str) -> None:
        with self.db:
            self.db.execute("UPDATE versions SET downloads = downloads + 1 WHERE package = ? AND version = ?", (name, version))

    def version(self, name: str, version: str):
        return self.db.execute("SELECT * FROM versions WHERE package = ? AND version = ?", (name, version)).fetchone()

    def package(self, name: str):
        return self.db.execute("SELECT * FROM packages WHERE name = ?", (name,)).fetchone()

    def versions(self, name: str) -> list:
        """Newest first."""
        rows = self.db.execute("SELECT * FROM versions WHERE package = ?", (name,)).fetchall()
        return sorted(rows, key=lambda r: version_key(r["version"]), reverse=True)

    def packages(self, query: str = "", scope: str = "", kind: str = "") -> list[dict]:
        """Every package that matches all of the query's words in its name, description or keywords, at its latest version.
        The rules package isn't listed.

        Exact crate names come first, then other names, then the most depended on."""
        rows = self.db.execute(
            "SELECT p.name, p.scope, p.crate, p.builtin, v.*, (SELECT COUNT(DISTINCT package) FROM dependencies WHERE needs = p.name AND test = 0) AS dependents,"
            " (SELECT SUM(downloads) FROM versions WHERE package = p.name) AS total_downloads,"
            " (SELECT COUNT(*) FROM items i WHERE i.package = p.name AND i.version = p.latest AND i.kind = 'theorem' AND i.exported) AS theorems"
            " FROM packages p JOIN versions v ON v.package = p.name AND v.version = p.latest WHERE p.name != ?", (RULES,)
        ).fetchall()
        words, found = query.lower().split(), []
        for row in rows:
            manifest = json.loads(row["manifest"])
            text = " ".join([row["name"], manifest["description"], *manifest["keywords"]]).lower()
            if (not scope or row["scope"] == scope) and (not kind or manifest["kind"] == kind) and all(w in text for w in words):
                in_name = all(w in row["name"] for w in words)
                rank = (words != [row["crate"]] and query.lower() != row["name"], not in_name, -row["dependents"], row["name"])
                found.append((rank, dict(row) | {"manifest": manifest, "verdict": verdict(row), "stats": json.loads(row["stats"])}))
        return [it for _, it in sorted(found, key=lambda f: f[0])]

    def needs(self, name: str, version: str) -> list:
        return self.db.execute("SELECT * FROM dependencies WHERE package = ? AND version = ? ORDER BY test, needs", (name, version)).fetchall()

    def dependents(self, name: str) -> list:
        """The packages whose latest version depends on this one."""
        return self.db.execute(
            "SELECT d.* FROM dependencies d JOIN packages p ON p.name = d.package AND p.latest = d.version WHERE needs = ? ORDER BY test, d.package", (name,)
        ).fetchall()

    def resolve(self, name: str, version: str) -> dict[str, str]:
        """What Bazel's resolution picks below a version: for each package, the greatest of the least versions asked for."""
        chosen, queue = {name: version}, [(name, version)]
        while queue:
            for row in self.needs(*queue.pop()):
                if row["needs"] not in chosen or version_key(row["least"]) > version_key(chosen[row["needs"]]):
                    chosen[row["needs"]] = row["least"]
                    queue.append((row["needs"], row["least"]))
        # A version that lost can have asked for something that nothing needs any more, as Bazel prunes too.
        reached, queue = {name}, [name]
        while queue:
            at = queue.pop()
            for row in self.needs(at, chosen[at]):
                if row["needs"] not in reached:
                    reached.add(row["needs"])
                    queue.append(row["needs"])
        return {n: v for n, v in sorted(chosen.items()) if n in reached and n != name}

    def items(self, name: str, version: str, exported_only=True, module: str = "") -> list:
        extra = " AND exported" if exported_only else ""
        one = " AND module = ?" if module else ""
        arguments = (name, version, module) if module else (name, version)
        return self.db.execute(f"SELECT * FROM items WHERE package = ? AND version = ?{one}{extra} ORDER BY file, line", arguments).fetchall()

    def modules(self, name: str, version: str) -> list:
        """The modules that export something, each with how many items."""
        return self.db.execute(
            "SELECT module, COUNT(*) AS items FROM items WHERE package = ? AND version = ? AND exported GROUP BY module ORDER BY module", (name, version)
        ).fetchall()

    def named(self, name: str, version: str, item: str):
        """An exported item of this name. Of several, the last in the order of `items`."""
        return self.db.execute(
            "SELECT package, version, module, name FROM items WHERE package = ? AND version = ? AND name = ? AND exported ORDER BY file DESC, line DESC LIMIT 1",
            (name, version, item),
        ).fetchone()

    def item(self, name: str, version: str, module: str, item: str):
        return self.db.execute("SELECT * FROM items WHERE package = ? AND version = ? AND module = ? AND name = ?", (name, version, module, item)).fetchone()

    def users_of(self, item, limit=40) -> list:
        """Items in latest versions whose statement mentions this item's name. Names aren't resolved, so this can include another of the same name."""
        return self.db.execute(
            "SELECT i.* FROM symbols s JOIN items i ON i.id = s.item JOIN packages p ON p.name = i.package AND p.latest = i.version"
            " WHERE s.symbol = ? AND i.exported AND NOT (i.package = ? AND i.name = ? AND i.module = ?) ORDER BY i.package != ?, i.package LIMIT ?",
            (item["name"], item["package"], item["name"], item["module"], item["package"], limit),
        ).fetchall()

    def search_items(self, query: str, kind: str = "", package: str = "", limit: int = 50) -> tuple[list, int]:
        """Exported items of latest versions that mention every word, as often as the query does: `drop drop` finds
        `drop m (drop n l)`. An item with the very name comes first, then those of which the query covers the most."""
        wanted = Counter(TOKEN.findall(query))
        if not wanted:
            return [], 0
        joins = "".join(f" JOIN symbols s{n} ON s{n}.item = i.id AND s{n}.symbol = ? AND s{n}.count >= ?" for n in range(len(wanted)))
        arguments = [a for pair in wanted.items() for a in pair]
        where = " WHERE i.exported"
        if kind:
            where, arguments = where + " AND i.kind = ?", arguments + [kind]
        if package:
            where, arguments = where + " AND i.package = ?", arguments + [package]
        tables = f"FROM items i JOIN packages p ON p.name = i.package AND p.latest = i.version{joins}{where}"
        total = self.db.execute(f"SELECT COUNT(*) {tables}", arguments).fetchone()[0]
        order = "ORDER BY i.name != ?, i.kind != 'theorem', i.size, i.name LIMIT ?"
        best = [r["id"] for r in self.db.execute(f"SELECT i.id {tables} {order}", [*arguments, query.strip(), limit])]
        rows = {r["id"]: r for r in self.db.execute(f"SELECT * FROM items WHERE id IN ({','.join('?' * len(best))})", best)}
        return [rows[it] for it in best], total

    def totals(self) -> dict:
        one = self.db.execute(
            "SELECT (SELECT COUNT(*) FROM packages WHERE NOT builtin AND name != :rules) AS packages,"
            " (SELECT COUNT(*) FROM versions WHERE package != :rules) AS versions,"
            " (SELECT COUNT(*) FROM items i JOIN packages p ON p.name = i.package AND p.latest = i.version WHERE kind = 'theorem' AND exported) AS theorems,"
            " (SELECT COUNT(*) FROM items i JOIN packages p ON p.name = i.package AND p.latest = i.version WHERE kind = 'function' AND clauses != '[]') AS contracts",
            {"rules": RULES},
        ).fetchone()
        return dict(one)


__all__ = ["Database", "Refused", "crate_name", "verdict"]
