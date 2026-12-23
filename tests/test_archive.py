"""Archives: equal bytes for equal files, a round trip, and everything that is refused."""

from __future__ import annotations

import gzip
import io
import os
import shutil
import subprocess
import tarfile

import pytest

from maston import archive, cli
from maston.manifest import Manifest

MANIFEST = Manifest("acme/thing", "1.0.0", "A thing", "MIT", "a" * 40, rules="0.1.0").check()


@pytest.fixture
def crate(tmp_path):
    folder = tmp_path / "crate"
    for name, text in {
        "src/lib.rt": "fn f() {}\n",
        "specs/Lib.antt": "-- s\n",
        "proofs/P.antt": "-- p\n",
        "README.md": "# thing\n",
        "LICENSE": "MIT\n",
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


def packed(folder) -> bytes:
    files = {f.relative_to(folder).as_posix(): f.read_bytes() for f in folder.rglob("*") if f.is_file()}
    files |= {
        "maston.toml": MANIFEST.to_toml().encode(),
        "MODULE.bazel": MANIFEST.module_bazel().encode(),
        "BUILD.bazel": MANIFEST.build_bazel().encode(),
    }
    return archive.write(files)


def files_of(folder) -> dict[str, bytes]:
    return archive.read(packed(folder))[1]


def raw(entries: list[tuple[str, bytes]], kind: bytes = tarfile.REGTYPE, link: str = "") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = kind, link
            info.size = len(data) if kind == tarfile.REGTYPE else 0
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(out.getvalue())


def test_round_trip_and_determinism(crate):
    first = packed(crate)
    os.utime(crate / "src/lib.rt", (1, 1))
    (crate / "src/lib.rt").chmod(0o700)
    assert packed(crate) == first
    manifest, files = archive.read(first)
    assert manifest == MANIFEST
    assert files["src/lib.rt"] == b"fn f() {}\n"
    assert {"maston.toml", "MODULE.bazel", "BUILD.bazel", "LICENSE", "README.md", "proofs/P.antt"} <= set(files)
    assert archive.write(files) == first


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE])
def test_refuses_links_and_other_kinds(kind):
    with pytest.raises(archive.ArchiveError, match="plain file"):
        archive.read(raw([("src/lib.rt", b"")], kind, "/etc/passwd"))


@pytest.mark.parametrize(
    "name",
    [
        "/etc/passwd",
        "../x",
        "src/../../x",
        "src//x.rt",
        "./src/x.rt",
        "src\\x.rt",
        "src/a\nb",
        "other/x",
        "src",
    ],
)
def test_refuses_paths(crate, name):
    files = files_of(crate) | {name: b""}
    with pytest.raises(archive.ArchiveError):
        archive.read(archive.write(files))


@pytest.mark.parametrize(
    "name",
    [
        "src/BUILD",
        "src/BUILD.bazel",
        "src/defs.bzl",
        "proofs/WORKSPACE",
        "src/MODULE.bazel",
        "src/REPO.bazel",
    ],
)
def test_refuses_own_build_files(crate, name):
    with pytest.raises(archive.ArchiveError, match="build file"):
        archive.check(files_of(crate) | {name: b""})


@pytest.mark.parametrize("name", ["BUILD.bazel", "MODULE.bazel"])
def test_refuses_changed_build_files(crate, name):
    files = files_of(crate)
    files[name] += b"genrule()\n"
    with pytest.raises(archive.ArchiveError, match="maston writes"):
        archive.read(archive.write(files))


@pytest.mark.parametrize("name", ["proofs/run.sh", "specs/x.rt", "lemmas/x"])
def test_only_antt_beside_source(crate, name):
    (crate / name).parent.mkdir(exist_ok=True)
    (crate / name).write_text("x")
    with pytest.raises(archive.ArchiveError, match="antt"):
        archive.read(packed(crate))


def test_refuses_duplicates():
    with pytest.raises(archive.ArchiveError, match="twice"):
        archive.read(raw([("src/lib.rt", b"a"), ("src/lib.rt", b"b")]))


def test_refuses_oversize(monkeypatch):
    monkeypatch.setattr(archive, "MOST_BYTES", 1024 * 1024)
    with pytest.raises(archive.ArchiveError, match="over"):
        archive.read(raw([("src/lib.rt", bytes(archive.MOST_BYTES + 1))]))


def test_a_license_may_stand_in_any_folder(crate):
    (crate / "NOTICE.md").write_text("n")
    (crate / "specs").mkdir(exist_ok=True)
    (crate / "specs/LICENSE").write_text("l")
    assert {"NOTICE.md", "specs/LICENSE"} <= set(archive.read(packed(crate))[1])


@pytest.mark.parametrize("data", [b"", b"nonsense", gzip.compress(b"nonsense" * 100)])
def test_refuses_garbage(data):
    with pytest.raises(archive.ArchiveError):
        archive.read(data)


def test_reads_what_the_packaging_tool_writes(tmp_path):
    """The two write and check one format, in two languages."""
    try:
        tool = cli.packages_tool()
    except cli.MastonError:
        pytest.skip("there's no Verne checkout with the packaging tool")
    if not shutil.which("bun"):
        pytest.skip("there's no Bun")
    root = tool.parents[3]
    out = tmp_path / "nat.tar.gz"
    subprocess.run(["bun", str(tool), "pack", "--workspace", "maston-workspace.toml", "--member", "nat", "-o", str(out)], cwd=root, check=True)
    manifest, files = archive.read(out.read_bytes())
    assert manifest.name == "verne/nat" and "src/lib.rt" in files
