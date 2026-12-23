"""Makes a registry's data again from a copy of its site, such as the public one: every archive with its record, and nothing proved again.

The text of the packages is read from the archives, as when they were published. Accounts and tokens aren't on a site, so they are new.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from collections.abc import Callable
from graphlib import TopologicalSorter
from urllib.parse import quote

from .db import Database
from .manifest import RULES
from .server import ingest


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as answer:
        return answer.read()


def restore(db: Database, site: str, user: str = "local", fetch: Callable[[str], bytes] = fetch, say: Callable[[str], None] = print) -> int:
    if db.packages():
        raise ValueError("this registry has packages already: give a new folder with --data")
    account = db.user_of(db.add_user(user, admin=True, verifier=True))
    # The list doesn't name the rules package, which every other one is built with.
    listed = [RULES] + [p["name"] for p in json.loads(fetch(f"{site}/api/v1/packages.json"))["packages"] if not p["builtin"]]
    versions = {(name, v["version"]): v for name in listed for v in json.loads(fetch(f"{site}/api/v1/packages/{quote(name)}"))["versions"]}
    needs = {name: set() for name in listed}
    for (name, _), v in versions.items():
        needs[name] |= {n for key in ("dependencies", "test_dependencies", "theories") for n in v[key]} & set(listed)
        needs[name] |= {RULES} - {name}
    order = {name: at for at, name in enumerate(TopologicalSorter(needs).static_order())}
    for (name, version), v in sorted(versions.items(), key=lambda it: (order[it[0][0]], it[1]["published"])):
        data = fetch(f"{site}/dl/{name.replace('/', '.')}/{version}.tar.gz")
        if hashlib.sha256(data).hexdigest() != v["archive_sha256"]:
            raise ValueError(f"{name} {version} isn't the archive that the site lists")
        ingest(db, data, account)
        if v["record"]:
            db.add_record(name, version, v["record"])
        if v["yanked"]:
            db.yank(name, version, v["yanked"], account)
        with db.db:
            db.db.execute("UPDATE versions SET published = ? WHERE package = ? AND version = ?", (v["published"], name, version))
        say(f"{name} {version}")
    return len(versions)
