"""Publishes what changed in a repository since its packages were last published. Nothing is compiled for that.

Each member of the repository's maston-workspace.toml is packed and compared with its latest version. One that differs gets the next
version: a compatible one if everything that others could rely on is still there, word for word, and a breaking one if not. That is read
from the source, so `maston verify` still has the last word on whether it proves.
"""

from __future__ import annotations

import io
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from . import archive
from .manifest import Manifest
from .server import examine

GENERATED = ("maston.toml", "MODULE.bazel", "BUILD.bazel", "antt-project.json")
WORKSPACE = "maston-workspace.toml"


@dataclass
class Change:
    name: str
    old: str  # "" for a new package
    new: str
    why: str
    data: bytes
    needs: dict[str, str]


def next_version(version: str, breaks: bool) -> str:
    """As Julia and Cargo read them: before 1.0, the second number is the one that says a version breaks something."""
    major, minor, patch = (int(n) for n in version.split("-")[0].split("."))
    if not breaks:
        return f"{major}.{minor}.{patch + 1}"
    return f"{major + 1}.0.0" if major else f"0.{minor + 1}.0"


def compatible(old: str, new: str) -> bool:
    """Whether what relies on `old` can take `new` instead."""
    (a, b, *_), (c, d, *_) = (version.split("-")[0].split(".") for version in (old, new))
    return a == c and (a != "0" or b == d)


def promises(manifest: Manifest, files: dict[str, bytes]) -> set[tuple]:
    """What a dependent's code and proofs can rely on: each exported statement, and each definition's body, but no proof."""
    _, items = examine(manifest, files)
    return {
        (it.kind, it.module, it.name, it.statement, tuple(map(tuple, it.clauses)), "" if it.kind in ("theorem", "function") else it.source)
        for it in items if it.exported
    }


def _own(files: dict[str, bytes]) -> dict[str, bytes]:
    return {name: data for name, data in files.items() if name not in GENERATED}


def _settings(manifest: Manifest) -> Manifest:
    """The manifest but for versions, which this sets itself."""
    blank = {key: dict.fromkeys(getattr(manifest, key), "0.0.0") for key in ("dependencies", "test_dependencies", "theories")}
    return replace(manifest, version="0.0.0", **blank)


def repack(manifest: Manifest, files: dict[str, bytes]) -> bytes:
    made = {"maston.toml": manifest.to_toml(), "MODULE.bazel": manifest.module_bazel(), "BUILD.bazel": manifest.build_bazel()}
    if manifest.kind == "theory":
        made["antt-project.json"] = manifest.antt_project()
    return archive.write(_own(files) | {name: text.encode() for name, text in made.items()})


def changes(packed: dict[str, bytes], latest) -> list[Change]:
    """What to publish, each after what it needs. `latest(name)` is the archive of a package's latest version, or None."""
    fresh = {name: archive.read(data) for name, data in packed.items()}
    order: list[str] = []
    entered: set[str] = set()

    def needs(manifest: Manifest) -> dict[str, str]:
        return manifest.dependencies | manifest.test_dependencies | manifest.theories

    def visit(name: str) -> None:
        if name in fresh and name not in entered:
            entered.add(name)
            for other in sorted(needs(fresh[name][0])):
                visit(other)
            order.append(name)

    for name in sorted(fresh):
        visit(name)

    found, versions = [], {}
    for name in order:
        manifest, files = fresh[name]
        data = latest(name)
        old = archive.read(data) if data else None
        # Against what was published, and not only what this run publishes: an earlier run can have ended between the two.
        held = (old[0].dependencies | old[0].theories) if old else {}
        moved = sorted(n for n in manifest.dependencies | manifest.theories if n in held and n in versions and not compatible(held[n], versions[n]))
        reasons, breaks = [], False
        if old is None:
            reasons = ["new"]
        else:
            if _own(old[1]) != _own(files) or _settings(old[0]) != _settings(manifest):
                breaks = bool(promises(*old) - promises(manifest, files))
                reasons = ["changes or drops what others rely on" if breaks else "changes nothing that others rely on"]
            if moved:
                breaks, reasons = True, [*reasons, f"needs a breaking version of {', '.join(moved)}"]
        if not reasons:
            versions[name] = old[0].version
            continue
        version = manifest.version if old is None else next_version(old[0].version, breaks)
        versions[name] = version
        # A dependency is at least at the version that this source was written against.
        now = {key: {n: versions.get(n, v) for n, v in getattr(manifest, key).items()} for key in ("dependencies", "test_dependencies", "theories")}
        manifest = replace(manifest, version=version, **now).check()
        found.append(Change(name, old[0].version if old else "", version, "; ".join(reasons), repack(manifest, files), needs(manifest)))
    return found


def source(repository: Path, ref: str, folder: Path) -> str:
    """The files of a commit, without touching the checkout. Returns the commit."""
    commit = subprocess.run(["git", "-C", str(repository), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True, text=True, check=False).stdout.strip()
    if not commit:
        raise ValueError(f"{repository} has no commit called {ref}")
    data = subprocess.run(["git", "-C", str(repository), "archive", commit], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(folder, filter="data")
    if not (folder / WORKSPACE).is_file():
        raise ValueError(f"{ref} has no {WORKSPACE}")
    return commit


def pack_all(tool: list[str], workspace: Path) -> dict[str, bytes]:
    """Every member of a workspace, packed by Verne's tool."""
    import tomllib

    listed = tomllib.loads(workspace.read_text())
    packed = {}
    with tempfile.TemporaryDirectory() as folder:
        for crate in sorted([*listed.get("members", {}), *listed.get("theories", {})]):
            target = Path(folder, f"{crate}.tar.gz")
            done = subprocess.run([*tool, "pack", "--workspace", str(workspace), "--member", crate, "-o", str(target)], capture_output=True, text=True, check=False)
            if done.returncode:
                raise ValueError(f"{crate} can't be packed: {(done.stderr or done.stdout).strip()}")
            packed[f"{listed['workspace']['scope']}/{crate}"] = target.read_bytes()
    return packed
