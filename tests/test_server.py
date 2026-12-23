"""The server, over a registry with a few small packages."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from maston import archive, server
from maston.manifest import Manifest
from maston.server import create_app

RATTLE = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
RULES = "0.1.0"
LEMMAS = """-- Something pushed at the end is the head of the reverse.
pub snoc-rev : {A : Type 0} (xs : List A) (x : A) → reverse (xs ++ [ x ]) ≡ x ∷ reverse xs
snoc-rev xs x = grind
"""


def make(name="acme/lists", version="0.1.0", deps=None, readme="# lists", lemmas=LEMMAS, code="pub fn one() -> u8\n    ensures { result ≡ 1 }\n{\n    1\n}\n"):
    manifest = Manifest(name, version, "Lists <b>and</b> more", "MIT", RATTLE, rules=RULES, dependencies=deps or {}).check()
    files = {
        "maston.toml": manifest.to_toml(), "MODULE.bazel": manifest.module_bazel(), "BUILD.bazel": manifest.build_bazel(),
        "README.md": readme, "src/lib.rt": code, "lemmas/Lists.antt": lemmas,
    }
    return archive.write({k: v.encode() for k, v in files.items()})


def make_rules(version=RULES):
    manifest = Manifest("maston/rules", version, "The Bazel rules", "MIT", RATTLE, kind="rules").check()
    files = {"maston.toml": manifest.to_toml(), "MODULE.bazel": manifest.module_bazel(), "BUILD.bazel": manifest.build_bazel(), "defs.bzl": "# rules\n"}
    return archive.write({k: v.encode() for k, v in files.items()})


@pytest.fixture
def site(tmp_path):
    app = create_app(tmp_path, "http://maston.test")
    client = TestClient(app, raise_server_exceptions=True)
    db = app.state.db
    client.tokens = {
        "ann": db.add_user("ann"), "bob": db.add_user("bob"), "root": db.add_user("root", admin=True), "prover": db.add_user("prover", verifier=True),
    }
    client.publish = lambda who, data: client.post("/api/v1/publish", content=data, headers=auth(client, who))
    assert client.publish("root", make_rules()).status_code == 201
    return client


def auth(client, who):
    return {"Authorization": f"Bearer {client.tokens[who]}"}


def record(data, verdict="proved", **more):
    return {"archive_sha256": hashlib.sha256(data).hexdigest(), "verdict": verdict, **more}


def test_publish_needs_a_token(site):
    assert site.post("/api/v1/publish", content=make()).status_code == 401
    assert site.post("/api/v1/publish", content=make(), headers={"Authorization": "Bearer nope"}).status_code == 401


def test_a_scope_belongs_to_its_first_publisher(site):
    assert site.publish("ann", make()).status_code == 201
    assert site.publish("bob", make("acme/other")).status_code == 403
    assert site.publish("bob", make("rattle/core")).status_code == 403
    assert site.publish("root", make("rattle/core")).status_code == 201


def test_a_refused_publish_leaves_nothing(site):
    assert site.publish("ann", make("fresh/a", deps={"nobody/b": "1.0.0"})).status_code == 422
    assert site.get("/api/v1/packages/fresh/a").status_code == 404
    assert site.publish("bob", make("fresh/a")).status_code == 201  # ann's failure didn't claim the scope


def test_versions_never_change(site):
    first = make()
    assert site.publish("ann", first).json()["new"]
    again = site.publish("ann", first)
    assert again.status_code == 200 and not again.json()["new"]
    assert site.publish("ann", make(readme="# changed")).status_code == 409
    assert site.get("/dl/acme.lists/0.1.0.tar.gz").content == first


def test_a_large_package_has_a_page_for_each_module(site, monkeypatch):
    site.publish("ann", make())
    whole = site.get("/p/acme/lists?view=promises").text
    module = site.get("/api/v1/theorems?q=reverse").json()["items"][0]["module"]
    monkeypatch.setattr(server, "MOST_ITEMS", 0)
    contents = site.get("/p/acme/lists?view=promises").text
    assert f"module={module}" in contents and 'class="item"' not in contents and 'class="item"' in whole
    one = site.get("/p/acme/lists", params={"view": "promises", "module": module}).text
    assert 0 < one.count('class="item"') <= whole.count('class="item"') and "All modules" in one
    assert site.get("/p/acme/lists?view=promises&module=nowhere").status_code == 404


def test_bad_archives_are_refused(site, monkeypatch):
    assert site.publish("ann", b"not a tarball").status_code == 422
    files = archive.read(make())[1] | {"BUILD.bazel": b"load(':evil.bzl', 'x')"}
    assert site.publish("ann", archive.write(files)).status_code == 422
    monkeypatch.setattr(server, "MOST_UPLOAD", 1024)
    assert site.publish("ann", b"0" * 1025).status_code == 413


def test_what_bazel_reads(site):
    data = make()
    site.publish("ann", data)
    site.publish("ann", make(version="0.2.0"))
    assert site.get("/bazel/modules/acme.lists/metadata.json").json()["versions"] == ["0.1.0", "0.2.0"]
    source = site.get("/bazel/modules/acme.lists/0.1.0/source.json").json()
    assert source == {"url": "http://maston.test/dl/acme.lists/0.1.0.tar.gz", "integrity": archive.integrity(data)}
    assert 'version = "0.1.0"' in site.get("/bazel/modules/acme.lists/0.1.0/MODULE.bazel").text
    assert site.get("/bazel/modules/rules_cc/metadata.json").status_code == 404  # Bazel then asks the next registry


def test_yanking(site):
    site.publish("ann", make())
    path = "/api/v1/packages/acme/lists/0.1.0/yank"
    assert site.post(path, json={"reason": "wrong"}, headers=auth(site, "bob")).status_code == 403
    assert site.post(path, json={"reason": "wrong"}, headers=auth(site, "ann")).status_code == 200
    assert site.get("/bazel/modules/acme.lists/metadata.json").json()["yanked_versions"] == {"0.1.0": "wrong"}


def test_records(site):
    data = make()
    site.publish("ann", data)
    path = "/api/v1/packages/acme/lists/0.1.0/record"
    assert site.post(path, json=record(data), headers=auth(site, "ann")).status_code == 403
    assert site.post(path, json=record(b"other"), headers=auth(site, "prover")).status_code == 409
    assert site.post(path, json=record(data, "splendid"), headers=auth(site, "prover")).status_code == 422
    for verdict, more in (("proved", {}), ("conditional", {"axioms": ["Prim.Axiom.lem"]}), ("failed", {"steps": {"library": "fail"}, "log_tail": "<script>"})):
        assert site.post(path, json=record(data, verdict, **more), headers=auth(site, "prover")).status_code == 200
        for view in ("readme", "promises", "dependencies", "versions"):
            page = site.get(f"/p/acme/lists?view={view}")
            assert page.status_code == 200 and verdict in page.text and "<script" not in page.text


def test_every_page(site):
    site.publish("ann", make())
    site.publish("ann", make("acme/user", deps={"acme/lists": "0.1.0"}))
    site.app.state.db.add_record("acme/lists", "0.1.0", record(make()))
    item = "/p/acme/lists/0.1.0/item?module=Rattle.lists.specs.Lemmas.Lists&name=snoc-rev"
    for path in ("/", "/packages", "/packages?q=lists", "/theorems", "/theorems?q=reverse+%2B%2B", "/p/acme", "/p/acme/user?view=dependencies", item, "/guide"):
        page = site.get(path)
        assert page.status_code == 200, path
        assert "<b>and</b>" not in page.text
    assert "acme/user" in site.get("/p/acme/lists?view=dependencies").text
    for path in ("/nope", "/p/acme/nope", "/p/nobody", "/p/acme/lists/9.9.9"):
        assert site.get(path).status_code == 404


def test_a_readme_cannot_run_anything(site):
    readme = "<script>alert(1)</script>\n\n[x](javascript:alert(1)) [y](//evil.test) ![z](https://evil.test/a.png) <img src=x onerror=alert(1)>"
    site.publish("ann", make(readme=readme))
    page = site.get("/p/acme/lists").text
    assert "<script" not in page and "<img" not in page and "evil.test" not in page.replace("[image: ", "") and 'href="javascript' not in page


def test_theorem_search(site):
    site.publish("ann", make())
    found = site.get("/api/v1/theorems", params={"q": "reverse ++"}).json()
    assert [it["name"] for it in found["items"]] == ["snoc-rev"]
    assert found["items"][0]["module"] == "Rattle.lists.specs.Lemmas.Lists"
    assert site.get("/api/v1/theorems", params={"q": "reverse reverse reverse"}).json()["total"] == 0
    assert site.get("/api/v1/theorems", params={"q": "one", "kind": "function"}).json()["items"][0]["clauses"] == [["ensures", "", "result ≡ 1"]]
    for q in ("", '"', "' OR 1=1", "%", "🐍"):
        assert site.get("/api/v1/theorems", params={"q": q}).status_code == 200


def test_search_reads_only_the_latest(site):
    site.publish("ann", make())
    site.publish("ann", make(version="0.2.0", lemmas=LEMMAS.replace("snoc-rev", "push-rev")))
    site.publish("ann", make(version="0.3.0-rc.1", lemmas=LEMMAS.replace("snoc-rev", "next-rev")))
    names = [it["name"] for it in site.get("/api/v1/theorems", params={"q": "reverse"}).json()["items"]]
    assert names == ["push-rev"]


def test_resolution_takes_the_greatest_least_version(site):
    db = site.app.state.db
    for v in ("0.1.0", "0.2.0"):
        site.publish("ann", make("a/base", v))
    site.publish("ann", make("a/left", deps={"a/base": "0.1.0"}))
    site.publish("ann", make("a/right", deps={"a/base": "0.2.0"}))
    site.publish("ann", make("a/top", deps={"a/left": "0.1.0", "a/right": "0.1.0"}))
    assert db.resolve("a/top", "0.1.0") == {"a/base": "0.2.0", "a/left": "0.1.0", "a/right": "0.1.0"}
    assert json.loads(db.version("a/top", "0.1.0")["manifest"])["dependencies"]["a/left"] == "0.1.0"


def test_a_failed_or_yanked_version_is_not_the_latest(site):
    for v in ("0.1.0", "0.2.0", "0.3.0"):
        site.publish("ann", make(version=v))
    latest = lambda: site.get("/api/v1/packages/acme/lists").json()["latest"]
    assert latest() == "0.3.0"
    site.app.state.db.add_record("acme/lists", "0.3.0", record(make(version="0.3.0"), "failed"))
    assert latest() == "0.2.0"
    site.post("/api/v1/packages/acme/lists/0.2.0/yank", json={"reason": "wrong"}, headers=auth(site, "ann"))
    assert latest() == "0.1.0"
    site.post("/api/v1/packages/acme/lists/0.2.0/yank", json={"reason": ""}, headers=auth(site, "ann"))
    assert latest() == "0.2.0"
