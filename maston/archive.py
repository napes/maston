"""Archives: checking and unpacking what someone else packed (Verne's packages.ts packs them)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import re
import tarfile
from pathlib import PurePosixPath

from .manifest import Manifest, ManifestError, parse

# For each kind: the files that it may have at the top, beside a license, and its folders.
PLACES = {
    "library": ({"maston.toml", "MODULE.bazel", "BUILD.bazel", "README.md", "PROOFS.md"}, ("src", "specs", "lemmas", "proofs")),
    "theory": ({"maston.toml", "MODULE.bazel", "BUILD.bazel", "antt-project.json", "README.md", "PROOFS.md"}, ("src",)),
    "rules": ({"maston.toml", "MODULE.bazel", "BUILD.bazel", "defs.bzl", "README.md"}, ()),
}
LEGAL = re.compile(r"(LICENSE|NOTICE|COPYING)[A-Za-z0-9._-]*")
ANTT_ONLY = {"specs", "lemmas", "proofs"}
# AnTT's translation of Mathlib is 350 MB in 11,000 files.
MOST_BYTES = 512 * 1024 * 1024
MOST_FILES = 50_000


class ArchiveError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def integrity(data: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def _check_path(name: str) -> None:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or str(path) != name:
        raise ArchiveError(f"{name!r} isn't a plain relative path")
    if any(ord(c) < 32 for c in name):
        raise ArchiveError(f"{name!r} has a control character")
    try:
        name.encode()
    except UnicodeEncodeError:
        raise ArchiveError(f"{name!r} isn't UTF-8") from None


def _check_place(name: str, kind: str) -> None:
    """Whether a package of this kind has a place for the file."""
    path, (top, folders) = PurePosixPath(name), PLACES[kind]
    if name in top or (len(path.parts) == 1 and LEGAL.fullmatch(name) and path.suffix != ".bzl"):
        return
    if len(path.parts) < 2 or path.parts[0] not in folders:
        has = ", ".join([*sorted(top), *(f"{f}/" for f in folders)])
        raise ArchiveError(f"a {kind} package has no place for {name}: only {has} and a license")
    if path.name in ("BUILD", "BUILD.bazel", "WORKSPACE", "WORKSPACE.bazel", "MODULE.bazel", "REPO.bazel") or path.suffix == ".bzl":
        raise ArchiveError(f"{name} is a build file, and a package can't have its own")
    if (kind == "theory" or path.parts[0] in ANTT_ONLY) and path.suffix != ".antt" and not LEGAL.fullmatch(path.name):
        raise ArchiveError(f"{name}: {path.parts[0]}/ may hold only .antt files and licenses")


def write(files: dict[str, bytes]) -> bytes:
    """The archive of these files. Equal files give equal bytes."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(files):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(files[name]), 0o644, 0
            tar.addfile(info, io.BytesIO(files[name]))
    return gzip.compress(raw.getvalue(), 9, mtime=0)


def check(files: dict[str, bytes]) -> Manifest:
    """Refuses files that a package of its kind may not have, and generated files that aren't what its manifest gives."""
    for name in files:
        _check_path(name)
    folders = {str(folder) for name in files for folder in PurePosixPath(name).parents}
    if both := folders & set(files):
        raise ArchiveError(f"{min(both)} is both a file and a folder")
    if "maston.toml" not in files:
        raise ArchiveError("the archive has no maston.toml")
    try:
        manifest = parse(files["maston.toml"].decode())
    except (ManifestError, UnicodeDecodeError) as e:
        raise ArchiveError(str(e)) from None
    for name in files:
        _check_place(name, manifest.kind)
    if manifest.kind == "library" and not any(name in files for name in ("src/lib.rt", "src/lib.rs")):
        raise ArchiveError("a library needs a src/lib.rt")
    if manifest.kind == "theory" and "src/Lib.antt" not in files:
        raise ArchiveError("a theory needs a src/Lib.antt")
    if manifest.kind == "rules" and "defs.bzl" not in files:
        raise ArchiveError("the rules package needs a defs.bzl")
    generated = {"MODULE.bazel": manifest.module_bazel(), "BUILD.bazel": manifest.build_bazel()}
    if manifest.kind == "theory":
        generated["antt-project.json"] = manifest.antt_project()
    for name, text in generated.items():
        if files.get(name) != text.encode():
            raise ArchiveError(f"{name} isn't the one that maston writes for this manifest")
    return manifest


def read(data: bytes) -> tuple[Manifest, dict[str, bytes]]:
    """Unpacks an archive in memory, checking everything about it."""
    files, total = {}, 0
    try:
        # Reading a stream member by member never holds more than the limit, whatever a small archive expands to.
        with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz", encoding="utf-8") as tar:
            for info in tar:
                if not info.isreg():
                    raise ArchiveError(f"{info.name} isn't a plain file")
                total += info.size
                if total > MOST_BYTES or len(files) >= MOST_FILES:
                    raise ArchiveError(f"the package is over {MOST_BYTES >> 20} MB or {MOST_FILES} files")
                if info.name in files:
                    raise ArchiveError(f"{info.name} is there twice")
                files[info.name] = tar.extractfile(info).read()
    except (tarfile.TarError, OSError, EOFError) as e:
        raise ArchiveError(f"this isn't a .tar.gz archive: {e}") from None
    return check(files), files
