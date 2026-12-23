"""The `maston` command."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from .client import Client, ClientError, check_package, check_url, check_version
from .manifest import (
    ManifestError,
    version_key,
)

DEFAULT_REGISTRY = "http://127.0.0.1:8737"
BCR = "https://bcr.bazel.build"
TOKEN_FILE = "~/.config/maston/token"


class MastonError(Exception):
    """An expected failure, shown as one line."""


def clean(text: object) -> str:
    """A stranger's string, made safe to print on one line."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())


# Settings


def data_folder(args) -> Path:
    return Path(args.data or os.environ.get("MASTON_DATA") or "~/.local/share/maston").expanduser()


def rattle_path(given: str | None) -> Path:
    """The folder with Rattle's MODULE.bazel."""
    chosen = given or os.environ.get("RATTLE") or "../rattle/rattle"
    path = Path(chosen).expanduser().resolve()
    if not (path / "MODULE.bazel").is_file():
        raise MastonError(f"{path} has no MODULE.bazel; give Rattle's folder with --rattle or $RATTLE")
    return path


# Commands


def serve(args) -> int:
    import socket

    import uvicorn

    from .server import create_app

    hosts = args.host or ["127.0.0.1"]
    bases = [check_url(url) for url in args.base_url or [f"http://{host}:{args.port}" for host in hosts]]
    sockets = []
    for host in hosts:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        one = socket.socket(family)
        one.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        one.bind((host, args.port))
        sockets.append(one)
    for base in bases:
        print(f"maston: serving at {base}", flush=True)
    uvicorn.Server(uvicorn.Config(create_app(data_folder(args), bases[0], bases[1:]))).run(sockets=sockets)
    return 0


def token(args) -> int:
    from .db import Database

    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.name):
        raise MastonError("a user's name has letters, digits, `_`, `.` and `-`")
    folder = data_folder(args)
    print(Database(folder).add_user(args.name, admin=args.admin, verifier=args.verifier))
    print(f"maston: a token for {args.name} in {folder}; keep it in {TOKEN_FILE} or $MASTON_TOKEN", file=sys.stderr)
    return 0


def reindex(args) -> int:
    from .db import Database
    from .server import reindex as index_again

    print(f"indexed {index_again(Database(data_folder(args)))} versions")
    return 0


def site(args) -> int:
    from .site import build

    build(data_folder(args), Path(args.folder), check_url(args.base_url), args.jobs)
    return 0


def restore(args) -> int:
    from .restore import restore as make_again

    print(f"{make_again(data_folder(args), args.site.rstrip('/'))} versions; `maston token` makes a token, `maston index-toolchain` adds AnTT's and Rattle's own libraries")
    return 0


def index_toolchain(args) -> int:
    from .db import Database
    from .toolchain import index_toolchain as index

    for line in index(Database(data_folder(args)), rattle_path(args.rattle)):
        print(line)
    return 0


# What the registry says


def split_spec(spec: str) -> tuple[str, str]:
    """`scope/crate@1.2.3` as its name and version; the version may be empty."""
    name, at, version = spec.partition("@")
    check_package(name)
    if at:
        check_version(version)
    return name, version


def dependencies_of(entry: dict) -> dict[str, str]:
    """A version's dependencies and test dependencies, as name to least version."""
    found = {}
    for key in ("dependencies", "test_dependencies"):
        value = entry.get(key) or {}
        if isinstance(value, list):
            value = {
                d.get("name", d.get("needs")): d.get("version", d.get("least"))
                for d in value
                if isinstance(d, dict)
            }
        if not isinstance(value, dict):
            raise ClientError(f"the registry's {key} aren't a table")
        for name, version in value.items():
            found[check_package(name)] = check_version(version)
    return found


def version_entry(info: dict, name: str, version: str) -> dict:
    for entry in info["versions"]:
        if entry["version"] == version:
            return entry
    raise MastonError(f"there is no {name} {version}")


def default_version(info: dict, name: str) -> str:
    """The registry's latest, or the newest that isn't yanked."""
    usable = sorted(
        (v["version"] for v in info["versions"] if not v.get("yanked")), key=version_key, reverse=True
    )
    if info.get("latest") in usable:
        return info["latest"]
    releases = [v for v in usable if "-" not in v]
    if not usable:
        raise MastonError(f"every version of {name} is yanked")
    return (releases or usable)[0]


def search(args) -> int:
    found = Client(args.registry).packages(" ".join(args.words))
    for p in found:
        counts = f"{p.get('theorems', 0)} theorems, {p.get('dependents', 0)} dependents"
        name, version, verdict = (clean(p.get(k, "")) for k in ("name", "version", "verdict"))
        print(f"{name} {version}  [{verdict or 'pending'}]  {counts}")
        print(f"    {clean(p.get('description', ''))}")
    if not found:
        print("no packages match")
    return 0


def theorem(args) -> int:
    if args.limit < 1:
        raise MastonError("--limit has to be at least 1")
    data = Client(args.registry).theorems(" ".join(args.words), args.kind, args.package, args.limit)
    for item in data["items"]:
        kind, name, module = (clean(item.get(k, "")) for k in ("kind", "name", "module"))
        print(f"{kind} {name}  ({clean(item.get('package'))} {clean(item.get('version'))})")
        print(f"    use {module}::{name};" if kind == "function" else f"    from {module} use {name}")
        print(f"    maston add {clean(item.get('package'))}")
        print(f"    {clean(item.get('statement', ''))}")
        for clause in item.get("clauses") or []:
            keyword, label, text = (clean(c) for c in clause)
            print(f"      {keyword} {label + ': ' if label else ''}{text}")
        print()
    total = data.get("total", len(data["items"]))
    print(f"{len(data['items'])} of {total}" if data["items"] else "nothing matches")
    return 0


def info(args) -> int:
    name, wanted = split_spec(args.package)
    data = Client(args.registry).package(name)
    version = wanted or default_version(data, name)
    entry = version_entry(data, name, version)
    kind = {"theory": "  AnTT library", "rules": "  Bazel rules"}.get(entry.get("kind"), "")
    print(f"{name} {version}  [{clean(entry.get('verdict', 'pending'))}]{kind}")
    if entry.get("yanked"):
        print(f"  yanked: {clean(entry['yanked'])}")
    print(f"  rattle: {clean(entry.get('rattle', ''))}")
    print(f"  sha256: {clean(entry.get('archive_sha256', ''))}")
    for key in ("dependencies", "test_dependencies"):
        deps = dependencies_of({key: entry.get(key)})
        if deps:
            print(f"  {key.replace('_', ' ')}: " + ", ".join(f"{n} {v}" for n, v in sorted(deps.items())))
    if theories := dependencies_of({"dependencies": entry.get("theories")}):
        print("  theories: " + ", ".join(f"{n} {v}" for n, v in sorted(theories.items())))
    record = entry.get("record") or {}
    for key in ("axioms", "unproved_modules"):
        if record.get(key):
            print(f"  {key.replace('_', ' ')}: " + ", ".join(clean(a) for a in record[key]))
    others = [f"{v['version']}{' (yanked)' if v.get('yanked') else ''}" for v in data["versions"]]
    print("  versions: " + ", ".join(others))
    print(f"  add: maston add {name}@{version}")
    return 0


# Packaging, which is Verne's tool


PACKAGING = {
    "pack": "write a package's archive",
    "publish": "publish a package, or a workspace's members",
    "add": "depend on a package, from the folder that uses it",
    "new": "start a package",
    "sync": "write the Bazel files from maston.toml",
    "verify": "prove published versions and upload the records",
}
TOOL = "tools/typescript/src/packages.ts"


def packages_tool() -> Path:
    """Verne's packages.ts: in the checkout that $VERNE names, or in one near this repository."""
    here = Path(__file__).resolve().parent.parent
    near = [here.parent / "verne", here.parent.parent / "crutcher/verne", here.parent.parent / "crutcher/jattle"]  # jattle is what Verne was called
    given = os.environ.get("VERNE")
    for checkout in [Path(given).expanduser()] if given else near:
        # Until crutcher/verne#891 is merged, the tool is on the branch `packaging`, which may be checked out as a worktree.
        for folder in (checkout, checkout / ".claude/worktrees/packaging"):
            if (folder / TOOL).is_file():
                return folder / TOOL
    raise MastonError(f"there is no {TOOL} near here; set $VERNE to a checkout of Verne that has it")


def the_token() -> str:
    file = Path(TOKEN_FILE).expanduser()
    token = os.environ.get("MASTON_TOKEN") or (file.read_text().strip() if file.is_file() else "")
    if not token:
        raise MastonError(f"this needs a token, in $MASTON_TOKEN or {TOKEN_FILE}")
    return token


def bun() -> str:
    found = shutil.which("bun")
    if not found:
        raise MastonError("this needs Bun (https://bun.sh)")
    return found


def update(args) -> int:
    import tempfile

    from .update import WORKSPACE, changes, pack_all, source

    tool = packages_tool()
    repository = Path(args.repository).expanduser() if args.repository else tool.parents[3]
    client = Client(args.registry, None if args.dry_run else the_token())
    with tempfile.TemporaryDirectory() as folder:
        commit = source(repository, args.ref, Path(folder))
        print(f"{args.ref} is {commit[:10]}", flush=True)
        found = changes(pack_all([bun(), str(tool)], Path(folder, WORKSPACE)), client.latest_archive)
    for it in found:
        print(f"{it.name} {it.old + ' -> ' if it.old else ''}{it.new}: {it.why}", flush=True)
        if not args.dry_run:
            client.publish(it.data)
    print(f"{len(found)} {'to publish' if args.dry_run else 'published'}", flush=True)
    if args.dry_run or args.no_verify:
        return 0
    status = 0
    for it in found:
        extra = ["--work", args.work] if args.work else []
        status |= packaging(["verify", f"{it.name}@{it.new}", "--registry", args.registry, *extra, *(["--cpus", args.cpus] if args.cpus else [])])
    return status


def nightly(args) -> int:
    from .nightly import fetch, run

    here = Path(__file__).resolve().parent.parent
    data, client = data_folder(args), Client(args.registry)
    os.environ.setdefault("MASTON_TOKEN", (data / "token").read_text().strip() if (data / "token").is_file() else the_token())
    rattle = rattle_path(args.rattle).resolve()
    commit = subprocess.run(["git", "-C", str(rattle), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    def tool(verne: Path, *words: str) -> int:
        return subprocess.run([bun(), str(verne / TOOL), *words, "--registry", args.registry], check=False).returncode

    def publish_rules(folder: Path) -> None:
        import tomllib

        version = tomllib.loads((folder / "maston.toml").read_text())["package"]["version"]
        if version not in [v["version"] for v in client.package("maston/rules")["versions"]] and tool(folder.parents[4], "publish", str(folder)):
            raise MastonError(f"can't publish maston/rules {version}")

    def update_from(verne: Path) -> int:
        words = argparse.Namespace(registry=args.registry, repository=str(verne), ref="HEAD", dry_run=False, no_verify=True, work=None, cpus=None)
        os.environ["VERNE"] = str(verne)
        return update(words)

    def versions() -> list[dict]:
        names = [p["name"] for p in client.packages() if not p["builtin"]]
        return [{key: v[key] for key in ("version", "verdict", "yanked")} | {"name": name} for name in names for v in client.package(name)["versions"]]

    def verify(verne: Path, which: str) -> int:
        words = ["--work", str(Path(args.work).expanduser()), "--jobs", str(args.jobs), "--rattle", str(rattle), *(["--cpus", args.cpus] if args.cpus else [])]
        return tool(verne, "verify", which, *words)

    return run(
        data, commit, versions, publish_rules, update_from, verify,
        lambda: 0 if args.no_site else subprocess.run([str(here / "tools/publish_site.sh")], check=False).returncode,
        lambda folder: fetch(folder, args.repository, args.branch),
    )


def packaging(argv: list[str]) -> int:
    return subprocess.run([bun(), str(packages_tool()), *argv], check=False).returncode


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--registry",
        default=os.environ.get("MASTON_REGISTRY") or DEFAULT_REGISTRY,
        help=f"the registry (default $MASTON_REGISTRY or {DEFAULT_REGISTRY}); "
        f"the token is $MASTON_TOKEN or {TOKEN_FILE}",
    )
    top = argparse.ArgumentParser(prog="maston", description="A package registry and theorem index for Rattle.")
    commands = top.add_subparsers(dest="command", required=True)

    def command(name: str, run, help: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help, description=help, parents=[common])
        sub.set_defaults(run=run)
        return sub

    p = command("serve", serve, "run a registry")
    p.add_argument("--data")
    p.add_argument("--host", action="append", help="an address to listen on; more than one may be given")
    p.add_argument("--port", type=int, default=8737)
    p.add_argument("--base-url", action="append", help="where people reach it; the first is the one that pages show elsewhere")
    p = command("token", token, "make a user and print a token, on the database itself")
    p.add_argument("name")
    p.add_argument("--admin", action="store_true")
    p.add_argument("--verifier", action="store_true")
    p.add_argument("--data")
    p = command("reindex", reindex, "read every published archive's theorems again, on the database itself")
    p.add_argument("--data")
    p = command("site", site, "write the whole site as plain files, for a host such as GitHub Pages")
    p.add_argument("folder")
    p.add_argument("--base-url", required=True, help="where it will be, such as https://USER.github.io/maston")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--data")
    p = command("restore", restore, "make a registry's data again from a site, with nothing proved again")
    p.add_argument("--data")
    p.add_argument("--site", default="https://napes.github.io/maston")
    p = command("index-toolchain", index_toolchain, "make AnTT's and Rattle's own libraries searchable")
    p.add_argument("--data")
    p.add_argument("--rattle")
    p = command("update", update, "publish what changed in a repository since its packages were last published, and prove only that")
    p.add_argument("--ref", default="origin/main", help="the commit to publish from (default origin/main, as last fetched)")
    p.add_argument("--repository", help="the checkout that has it (default Verne's); its files aren't touched")
    p.add_argument("--dry-run", action="store_true", help="only say what would be published")
    p.add_argument("--no-verify", action="store_true", help="leave the proofs for later: `maston verify --all`")
    p.add_argument("--work", help="the verifier's folder")
    p.add_argument("--cpus", help="the CPUs that the verifier may use, such as 16-31")
    p = command("nightly", nightly, "publish, prove and put up what changed on Verne's main, for a timer")
    p.add_argument("--data")
    p.add_argument("--rattle")
    p.add_argument("--work", default="~/.cache/maston", help="the verifier's folder")
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--cpus")
    p.add_argument("--repository", default="https://github.com/crutcher/verne.git")
    p.add_argument("--branch", default="main")
    p.add_argument("--no-site", action="store_true", help="leave the public site as it is")
    p = command("search", search, "find packages")
    p.add_argument("words", nargs="+")
    p = command("theorem", theorem, "find theorems, definitions and contracts")
    p.add_argument("words", nargs="+")
    p.add_argument("--kind", default="")
    p.add_argument("--package", default="")
    p.add_argument("--limit", type=int, default=20)
    p = command("info", info, "show a package")
    p.add_argument("package")
    for name, help in PACKAGING.items():
        commands.add_parser(name, help=help, add_help=False)
    return top


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv and argv[0] in PACKAGING:
            return packaging(argv)
        args = parser().parse_args(argv)
        return args.run(args)
    except (
        MastonError,
        ClientError,
        ManifestError,
        OSError,
        ValueError,
        UnicodeDecodeError,
        sqlite3.Error,
    ) as e:
        message = str(e)
    except ImportError as e:
        message = f"a part of maston is missing: {e}"
    except KeyboardInterrupt:
        message = "interrupted"
    print(f"maston: {clean(message)}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
