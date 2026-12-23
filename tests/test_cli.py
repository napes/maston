"""The command and the client, against a stub registry."""

from __future__ import annotations

import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from maston import archive, cli
from maston.client import Client, ClientError

COMMIT = "a" * 40
OTHER = "b" * 40


def version(number: str = "0.1.0", deps: dict | None = None, **more) -> dict:
    return {
        "version": number,
        "archive_sha256": "0" * 64,
        "verdict": "pending",
        "yanked": "",
        "rattle": COMMIT,
        "dependencies": deps or {},
        "test_dependencies": {},
        "record": None,
    } | more


class Stub:
    """A registry that holds its packages in a dictionary and remembers what it was sent."""

    def __init__(self):
        self.packages: dict[str, dict] = {}
        self.posts: list[tuple[str, str, bytes]] = []
        self.theorems: list[dict] = []
        self.answer: tuple[int, bytes] | None = None

    def add(self, name: str, *versions: dict) -> None:
        self.packages[name] = {"name": name, "latest": versions[0]["version"], "versions": list(versions)}

    def reply(self, method: str, path: str, body: bytes, token: str) -> tuple[int, object]:
        url = urlsplit(path)
        if method == "POST":
            self.posts.append((url.path, token, body))
            if url.path == "/api/v1/publish":
                if token != "Bearer secret-token":
                    return 401, {"error": "this needs a token"}
                manifest, _ = archive.read(body)
                self.add(manifest.name, version(manifest.version, archive_sha256=archive.sha256(body)))
                return 201, {"new": True}
            return 200, {"ok": True}
        if url.path == "/api/v1/packages":
            return 200, {
                "packages": [
                    {
                        "name": n,
                        "version": p["latest"],
                        "description": "a\x1b[31m thing",
                        "verdict": "proved",
                        "theorems": 2,
                        "dependents": 1,
                    }
                    for n, p in self.packages.items()
                ]
            }
        if url.path == "/api/v1/theorems":
            assert parse_qs(url.query)["q"] == ["reverse ++"]
            return 200, {"total": len(self.theorems), "items": self.theorems}
        name = url.path.removeprefix("/api/v1/packages/")
        return (
            (200, self.packages[name])
            if name in self.packages
            else (404, {"error": "There is no such package."})
        )


@pytest.fixture
def stub(tmp_path, monkeypatch):
    registry = Stub()

    class Handler(BaseHTTPRequestHandler):
        def do(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if registry.answer:
                status, data = registry.answer
            else:
                status, value = registry.reply(
                    self.command, self.path, body, self.headers.get("Authorization", "")
                )
                data = json.dumps(value).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    registry.url = f"http://127.0.0.1:{server.server_address[1]}"
    for name in ("MASTON_TOKEN", "RATTLE", "MASTON_DATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MASTON_REGISTRY", registry.url)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    yield registry
    server.shutdown()
    server.server_close()


@pytest.fixture
def rattle(tmp_path, monkeypatch):
    folder = tmp_path / "rattle"
    folder.mkdir()
    (folder / "MODULE.bazel").write_text('module(name = "rattle")\n')
    monkeypatch.setattr(cli, "rattle_commit", lambda path: COMMIT)
    monkeypatch.setenv("RATTLE", str(folder))
    return folder


@pytest.fixture
def here(tmp_path, monkeypatch):
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def package(folder: Path, name: str = "acme/thing", tables: str = "") -> Path:
    (folder / "src").mkdir(parents=True, exist_ok=True)
    (folder / "src/lib.rt").write_text("fn f() {}\n")
    (folder / "maston.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\ndescription = "A thing"\nlicense = "MIT"\n\n'
        f'[toolchain]\nrattle = "{COMMIT}"\n{tables}'
    )
    return folder


def fails(capsys, *argv: str) -> str:
    assert cli.main(list(argv)) == 1
    err = capsys.readouterr().err
    assert err.strip().splitlines()[-1].startswith("maston: ") and "Traceback" not in err
    return err


def test_search_theorem_info(stub, capsys):
    stub.add("acme/list", version(deps={"acme/nat": "0.1.0"}, record={"axioms": ["Prim.Axiom.lem"]}))
    stub.theorems = [
        {
            "kind": "theorem",
            "name": "reverse-append",
            "module": "Rattle.list.specs.Lib",
            "statement": "reverse (a ++ b) ≡ x",
            "clauses": [],
            "package": "acme/list",
            "version": "0.1.0",
            "url": "u",
        },
        {
            "kind": "function",
            "name": "rev",
            "module": "list",
            "statement": "pub fn rev()",
            "package": "acme/list",
            "clauses": [["ensures", "len", "true"]],
            "version": "0.1.0",
            "url": "u",
        },
    ]
    assert cli.main(["search", "list"]) == 0
    out = capsys.readouterr().out
    assert "acme/list 0.1.0  [proved]" in out and "\x1b" not in out
    assert cli.main(["theorem", "reverse", "++"]) == 0
    out = capsys.readouterr().out
    assert "from Rattle.list.specs.Lib use reverse-append" in out and "maston add acme/list" in out
    assert "use list::rev;" in out and "ensures len: true" in out
    assert cli.main(["info", "acme/list", "--registry", stub.url]) == 0
    out = capsys.readouterr().out
    assert "acme/nat 0.1.0" in out and "Prim.Axiom.lem" in out


@pytest.mark.parametrize(
    "answer", [(500, b"<html>"), (200, b"[1]"), (200, b"{}"), (404, b'{"error": "two\\nlines"}'), (302, b"")]
)
def test_bad_answers_are_one_line(stub, capsys, answer):
    stub.answer = answer
    assert len(fails(capsys, "info", "acme/thing").strip().splitlines()) == 1


def test_no_registry_and_bad_names(stub, capsys):
    assert "can't reach" in fails(capsys, "search", "x", "--registry", "http://127.0.0.1:1")
    assert "registry URL" in fails(capsys, "search", "x", "--registry", "file:///etc")
    fails(capsys, "info", "../../x")
    fails(capsys, "info", "acme/thing@one")
    with pytest.raises(ClientError) as caught:
        Client(stub.url, "bad token\nsecond")
    assert "bad token" not in str(caught.value)


def test_packaging_goes_to_vernes_tool(tmp_path, monkeypatch, capsys):
    tool = tmp_path / cli.TOOL
    tool.parent.mkdir(parents=True)
    tool.write_text("")
    ran = []
    monkeypatch.setenv("VERNE", str(tmp_path))
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/bin/bun")
    monkeypatch.setattr(cli.subprocess, "run", lambda command, **_: ran.append(command) or types.SimpleNamespace(returncode=3))
    assert cli.main(["add", "acme/lists", "--test"]) == 3
    assert ran == [["/bin/bun", str(tool), "add", "acme/lists", "--test"]]
    tool.unlink()
    assert cli.main(["publish"]) == 1
    assert "set $VERNE" in capsys.readouterr().err


def test_token(stub, tmp_path, capsys):
    pytest.importorskip("maston.index")
    from maston.db import Database

    data = tmp_path / "data"
    assert cli.main(["token", "me", "--data", str(data)]) == 0
    first = capsys.readouterr().out.strip()
    assert cli.main(["token", "me", "--verifier", "--data", str(data)]) == 0
    assert Database(data).user_of(first)["verifier"] == 1
