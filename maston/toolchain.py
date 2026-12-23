"""Indexes what comes with Rattle, so that a search also finds the lemmas that need no package."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .db import Database
from .index import Item, index_antt_library, index_package
from .manifest import Manifest

LICENSE = "Apache-2.0"


def libraries(rattle: Path) -> list[tuple[str, str, Path, list[Item]]]:
    """Each library's package name, its description, its folder and its items."""
    antt = rattle.parent / "antt/lib"
    found = [
        ("antt/std", "AnTT's standard library", antt, index_antt_library(antt / "src", "std")),
        ("antt/native", "AnTT's library over native naturals, lists and strings", antt / "native", index_antt_library(antt / "native/src", "native")),
    ]
    for folder in sorted((rattle / "library").iterdir()):
        if (folder / "specs").is_dir() and (folder / "src").is_dir():
            items = [it for it in index_package(folder, folder.name) if it.exported]
            found.append((f"rattle/{folder.name}", f"Rattle's {folder.name} library, with its specs", folder, items))
    return found


def index_toolchain(db: Database, rattle: Path) -> list[str]:
    """Adds each library as a built-in package, at a version named after the commit."""
    commit = subprocess.run(["git", "-C", str(rattle), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    version, added = f"0.0.0-{commit[:10]}", []
    user = db.db.execute("SELECT * FROM users WHERE admin").fetchone()
    if user is None:
        raise ValueError("make an administrator first, with `maston token NAME --admin`")
    for name, description, folder, items in libraries(rattle):
        # AnTT's libraries are theories. None is built from maston's rules, so their version of them stands for nothing.
        kind = {"antt/std": {"kind": "theory"}, "antt/native": {"kind": "theory", "antt": ["std"]}}.get(name, {})
        manifest = Manifest(name, version, description, LICENSE, commit, "https://github.com/anthropics/rattle", rules="0.0.0", **kind).check()
        stats = {kind: sum(1 for it in items if it.kind == kind) for kind in ("theorem", "function", "definition", "type", "axiom", "ruleset")}
        stats["contracts"] = sum(1 for it in items if it.kind == "function" and it.clauses)
        code = sum(p.read_bytes().count(b"\n") for p in (folder / "src").rglob("*") if p.is_file() and p.suffix in (".rt", ".rs", ".antt"))
        stats |= {"code_lines": code, "spec_lines": 0, "lemma_lines": 0, "proof_lines": 0}
        readme = (folder / "README.md").read_text() if (folder / "README.md").is_file() else ""
        # It has no archive. These bytes only make indexing the same commit twice a no-op.
        stand_in = f"{name} {hashlib.sha256(commit.encode()).hexdigest()}".encode()
        if db.publish(manifest, stand_in, "", readme, stats, items, user, builtin=True):
            added.append(f"{name} ({len(items):,} items)")
    return added
