"""Makes a registry's data again from a copy of its site, such as the public one: every archive with its record, and nothing proved again.

The text of the packages is read from the archives, as when they were published. Accounts and tokens aren't on a site, so they are new.
It is all made in a folder of its own first, so that one that was interrupted can just be started again.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from collections.abc import Callable
from graphlib import TopologicalSorter
from pathlib import Path
from urllib.parse import quote

from . import archive
from .db import Database
from .manifest import RULES
from .server import ingest


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as answer:
        return answer.read()


def restore(folder: Path, site: str, user: str = "local", fetch: Callable[[str], bytes] = fetch, say: Callable[[str], None] = print) -> int:
    if (folder / "maston.sqlite").exists() or (folder / "archives").exists():
        raise ValueError(f"{folder} holds a registry already: give a new folder with --data")
    partial = folder / "restoring"
    shutil.rmtree(partial, ignore_errors=True)
    db = Database(partial)
    count = _fill(db, site, user, fetch, say)
    db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.db.close()
    for name in ("archives", "maston.sqlite"):
        (partial / name).rename(folder / name)
    shutil.rmtree(partial)
    return count


def _fill(db: Database, site: str, user: str, fetch: Callable[[str], bytes], say: Callable[[str], None]) -> int:
    account = db.user_of(db.add_user(user, admin=True, verifier=True))
    # The list doesn't name the rules package, which every other one is built with.
    listed = [RULES] + [p["name"] for p in json.loads(fetch(f"{site}/api/v1/packages.json"))["packages"] if not p["builtin"]]
    versions = {(name, v["version"]): v for name in listed for v in json.loads(fetch(f"{site}/api/v1/packages/{quote(name)}"))["versions"]}
    # By version, not by package: a package can come to need one that needed an earlier version of it.
    needs = {
        (name, version): {it for key in ("dependencies", "test_dependencies", "theories") for it in v[key].items()} | ({(RULES, v["rules"])} if v["rules"] else set())
        for (name, version), v in versions.items()
    }
    for name, version in TopologicalSorter(needs).static_order():
        if (name, version) not in versions:
            raise ValueError(f"the site lists no {name} {version}, which others need")
        v = versions[name, version]
        data = fetch(f"{site}/dl/{name.replace('/', '.')}/{version}.tar.gz")
        if hashlib.sha256(data).hexdigest() != v["archive_sha256"]:
            raise ValueError(f"{name} {version} isn't the archive that the site lists")
        manifest, _ = archive.read(data)
        if (manifest.name, manifest.version) != (name, version):
            raise ValueError(f"the archive of {name} {version} is of {manifest.name} {manifest.version}")
        ingest(db, data, account)
        if v["record"]:
            db.add_record(name, version, v["record"])
        if v["yanked"]:
            db.yank(name, version, v["yanked"], account)
        with db.db:
            db.db.execute("UPDATE versions SET published = ? WHERE package = ? AND version = ?", (v["published"], name, version))
        say(f"{name} {version}")
    return len(versions)
