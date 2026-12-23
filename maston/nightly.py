"""The nightly run: publishes what changed on Verne's main, proves it, and puts the site up again only if everything is proved.

It works in a clone of its own, so it touches nobody's checkout. A run that finds nothing new takes seconds. A step that fails ends
the run with an error and leaves the public site as it is. The next night tries again what isn't proved or put up yet.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

from .update import WORKSPACE

RULES = "tools/typescript/lib/packages/rules"
PROVED = ("proved", "conditional")


def fetch(folder: Path, repository: str, branch: str) -> str:
    """The newest commit of the branch, checked out in a clone that only this uses."""

    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, check=True).stdout.strip()

    if not (folder / ".git").is_dir():
        subprocess.run(["git", "clone", "-q", "--branch", branch, repository, str(folder)], check=True)
    git("fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    git("checkout", "-q", "--force", "--detach", f"origin/{branch}")
    return git("rev-parse", "HEAD")


def pinned(folder: Path) -> str | None:
    """The Rattle commit that Verne's packages are for, or None if it doesn't list its packages yet."""
    file = folder / WORKSPACE
    return tomllib.loads(file.read_text())["workspace"]["rattle"] if file.is_file() else None


def unproved(packages: list[dict]) -> list[str]:
    return sorted(f"{p['name']} {p['version']} is {p['verdict']}" for p in packages if not p["builtin"] and p["verdict"] not in PROVED)


def fingerprint(packages: list[dict]) -> str:
    """What the site shows of the packages, so that it is made again only when that has changed."""
    return hashlib.sha256(json.dumps(sorted([p["name"], p["version"], p["verdict"]] for p in packages)).encode()).hexdigest()


def run(
    data: Path,
    rattle: str,
    packages: Callable[[], list[dict]],
    publish_rules: Callable[[Path], None],
    update: Callable[[Path], int],
    verify: Callable[[Path], int],
    publish_site: Callable[[], int],
    fetch: Callable[[Path], str],
    say: Callable[[str], None] = print,
) -> int:
    with open(data / "nightly.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say("another nightly run is going")
            return 1
        verne = data / "verne"
        say(f"Verne is at {fetch(verne)[:10]}")
        wanted = pinned(verne)
        if wanted is None:
            say(f"it has no {WORKSPACE} yet, so there is nothing to publish")
            return 0
        if wanted != rattle:
            say(f"it is for Rattle {wanted[:10]}, and the Rattle here is {rattle[:10]}: move that first, by hand, since everything is proved again")
            return 1
        publish_rules(verne / RULES)
        if update(verne):
            return 1
        if any(p["verdict"] == "pending" and not p["builtin"] for p in packages()):
            verify(verne)
        found = packages()
        if left := unproved(found):
            say("the site stays as it is: " + ", ".join(left))
            return 1
        shown, now = data / "site.published", fingerprint(found)
        if shown.is_file() and shown.read_text() == now:
            say("the site is up to date")
            return 0
        if publish_site():
            say("the site couldn't be put up")
            return 1
        shown.write_text(now)
        return 0
