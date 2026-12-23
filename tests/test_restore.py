"""A registry made again from its site has the same packages, records and items."""

import json

import pytest
from test_server import auth, make, record, site  # noqa: F401

from maston.db import Database
from maston.restore import restore

ITEMS = "SELECT package, version, kind, name, module, statement, clauses, doc, source, file, line, exported FROM items ORDER BY 1, 2, 5, 4, 11"
VERSIONS = "SELECT package, version, archive_sha256, record, yanked, published FROM versions ORDER BY 1, 2"


@pytest.fixture
def full(site):  # noqa: F811
    one = make("acme/lists")
    for data in (one, make("acme/more", deps={"acme/lists": "0.1.0"}, lemmas=""), make("acme/lists", "0.1.1")):
        assert site.publish("ann", data).status_code == 201
    site.post("/api/v1/packages/acme/lists/0.1.0/record", json=record(one), headers=auth(site, "prover"))
    site.post("/api/v1/packages/acme/lists/0.1.1/yank", json={"reason": "a mistake"}, headers=auth(site, "ann"))
    return site


def reader(site):  # noqa: F811
    return lambda url: site.get(url.removeprefix("https://a.site").replace("packages.json", "packages")).content


def rows(folder, query):
    found = [dict(row) for row in Database(folder).db.execute(query)]
    return [row | ({"record": json.loads(row["record"] or "{}")} if "record" in row else {}) for row in found]


def test_everything_comes_back(full, tmp_path):
    assert restore(Database(tmp_path / "again"), "https://a.site", fetch=reader(full), say=lambda _: None) >= 3
    for query in (ITEMS, VERSIONS):
        old = rows(tmp_path, query)
        assert old and rows(tmp_path / "again", query) == old


def test_a_changed_archive_is_refused(full, tmp_path):
    read = reader(full)
    with pytest.raises(ValueError, match="isn't the archive"):
        restore(Database(tmp_path / "again"), "https://a.site", fetch=lambda url: read(url) + (b"x" if "/dl/" in url else b""))


def test_it_adds_to_no_other_registry(full, tmp_path):
    with pytest.raises(ValueError, match="has packages already"):
        restore(Database(tmp_path), "https://a.site", fetch=reader(full))
