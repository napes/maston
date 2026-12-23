"""The site as plain files, from the registry of test_server."""

import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from test_server import auth, make, record, site  # noqa: F401

from maston import server
from maston import site as files
from maston.db import Database

BASE = "https://someone.github.io/maston"


@pytest.fixture
def built(site, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "MOST_ITEMS", 1)
    monkeypatch.setattr(files, "MOST_ITEMS", 1)
    data = make("acme/lists")
    for one in (data, make("acme/more", deps={"acme/lists": "0.1.0"}, lemmas="")):
        assert site.publish("ann", one).status_code == 201
    site.post("/api/v1/packages/acme/lists/0.1.0/record", json=record(data), headers=auth(site, "prover"))
    files.build(tmp_path, tmp_path / "out", BASE, jobs=2, say=lambda _: None)
    return tmp_path / "out"


def test_every_link_leads_somewhere(built):
    pages = sorted(built.rglob("*.html"))
    assert len(pages) > 15
    broken = []
    for page in pages:
        for link in re.findall(r'(?:href|src|action)="([^"]*)"', page.read_text()):
            at = urlsplit(link)
            if at.scheme or not at.path:
                continue
            path = unquote(at.path)
            target = built / path.removeprefix("/maston/") if path.startswith("/maston/") else page.parent / path
            if not (target.is_file() or (target / "index.html").is_file()):
                broken.append((str(page.relative_to(built)), link))
    assert broken == []


def test_an_items_place_is_on_its_page(built):
    whole = (built / "p/acme/more/0.1.0/promises/index.html").read_text()
    assert 'id="more.one"' in whole
    (one,) = [p for p in (built / "p/acme/lists/0.1.0/promises").glob("*/index.html") if 'id="snoc-rev"' in p.read_text()]
    table = json.loads(re.search(r'id="targets">(.*?)</script>', one.read_text())[1])
    assert all(len(row) == 2 for row in table) and "<details" in one.read_text()


def test_bazel_and_the_tool_can_read_it(built):
    source = json.loads((built / "bazel/modules/acme.lists/0.1.0/source.json").read_text())
    assert source["url"] == f"{BASE}/dl/acme.lists/0.1.0.tar.gz" and (built / "dl/acme.lists/0.1.0.tar.gz").is_file()
    assert json.loads((built / "api/v1/packages/acme/lists").read_text())["versions"][0]["verdict"] == "proved"
    assert {p["name"] for p in json.loads((built / "api/v1/packages.json").read_text())["packages"]} >= {"acme/lists", "acme/more"}


def test_the_search_finds_what_the_server_does(built, tmp_path):
    about = json.loads((built / "search/about.json").read_text())
    word = "reverse"
    text = json.loads((built / f"search/s/{files.shard(word)}.json").read_text())["s"][word]
    at, found = 0, []
    for one in text.split():
        gap, _, count = one.partition("x")
        at += int(gap)
        found.append((at, int(count or 1)))
    items = json.loads((built / "search/i/0.json").read_text())
    names = {(items[n][1], about["packages"][items[n][3]]) for n, _ in found}
    expected, total = Database(tmp_path).search_items(word)
    assert names == {(it["name"], it["package"]) for it in expected} and len(found) == total
    assert max(count for _, count in found) == 2 and sum(run for _, run in about["runs"]) == about["items"]


def test_it_replaces_only_its_own(tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine/file").write_text("keep")
    with pytest.raises(ValueError, match="isn't a site that this made"):
        files.build(tmp_path, tmp_path / "mine", BASE)
    assert Path(tmp_path / "mine/file").read_text() == "keep"
