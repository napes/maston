"""What `maston update` publishes, and at which versions."""

import hashlib
from dataclasses import replace

import pytest
from test_server import make

from maston import archive
from maston.update import changes, next_version, repack

BASE = "from core use reverse\n\npub first : (n : ℕ) → n ≡ n\nfirst n = refl\n\npub abbrev size : ℕ\nsize = 3\n"


def published(*packages):
    old = {archive.read(data)[0].name: data for data in packages}
    return old.get


def said(found):
    return [(it.name, it.old, it.new) for it in found]


def pack(name, deps=None, lemmas=BASE, version="0.1.0", **more):
    return make(name, version, deps, lemmas=lemmas, **more)


def test_nothing_changed():
    old = pack("a/one", version="0.3.2")
    assert changes({"a/one": pack("a/one")}, published(old)) == []


@pytest.mark.parametrize(
    ("text", "new"),
    [
        (BASE.replace("first n = refl", "first n = grind"), "0.1.1"),  # another proof
        (BASE + "\npub second : (n : ℕ) → n ≡ n\nsecond n = refl\n", "0.1.1"),  # one more statement
        (BASE.replace("n ≡ n", "n + 0 ≡ n"), "0.2.0"),  # another statement
        (BASE.replace("size = 3", "size = 4"), "0.2.0"),  # a definition's body, which a proof can use
        (BASE.replace("pub first", "first"), "0.2.0"),  # no longer exported
    ],
)
def test_the_version_says_what_others_can_rely_on(text, new):
    (it,) = changes({"a/one": pack("a/one", lemmas=text)}, published(pack("a/one")))
    assert (it.old, it.new) == ("0.1.0", new)
    manifest, files = archive.read(it.data)
    assert manifest.version == new and files["lemmas/Lists.antt"].decode() == text


def test_contracts_count_and_bodies_do_not():
    code = "pub fn one() -> u8\n    ensures { result ≡ 1 }\n{\n    1\n}\n"
    body, contract = code.replace("    1\n}", "    2 - 1\n}"), code.replace("≡ 1", "≤ 1")
    old = published(pack("a/one", code=code))
    assert [changes({"a/one": pack("a/one", code=it)}, old)[0].new for it in (body, contract)] == ["0.1.1", "0.2.0"]


def test_dependents_follow_a_breaking_version_and_no_other():
    old = published(pack("a/one"), pack("a/two", {"a/one": "0.1.0"}), pack("a/three", {"a/two": "0.1.0"}))
    fresh = {"a/two": pack("a/two", {"a/one": "0.1.0"}), "a/three": pack("a/three", {"a/two": "0.1.0"})}
    small = changes(fresh | {"a/one": pack("a/one", lemmas=BASE.replace("= refl", "= grind"))}, old)
    assert said(small) == [("a/one", "0.1.0", "0.1.1")]
    large = changes(fresh | {"a/one": pack("a/one", lemmas=BASE.replace("size = 3", "size = 4"))}, old)
    assert said(large) == [("a/one", "0.1.0", "0.2.0"), ("a/two", "0.1.0", "0.2.0"), ("a/three", "0.1.0", "0.2.0")]
    assert archive.read(large[1].data)[0].dependencies == {"a/one": "0.2.0"}


def test_a_new_package_needs_the_versions_that_there_are():
    old = published(pack("a/one", version="0.4.1"))
    found = changes({"a/one": pack("a/one"), "a/new": pack("a/new", {"a/one": "0.1.0"})}, old)
    assert said(found) == [("a/new", "", "0.1.0")] and archive.read(found[0].data)[0].dependencies == {"a/one": "0.4.1"}


def test_a_manifest_counts():
    manifest, files = archive.read(pack("a/one"))
    changed = repack(replace(manifest, description="Another", rattle="1" * 40), files)
    assert said(changes({"a/one": changed}, published(pack("a/one")))) == [("a/one", "0.1.0", "0.1.1")]


def test_numbers():
    assert [next_version(*it) for it in (("0.1.9", False), ("0.1.9", True), ("1.2.3", False), ("1.2.3", True))] == ["0.1.10", "0.2.0", "1.2.4", "2.0.0"]


def test_repacking_changes_nothing():
    data = pack("a/one")
    assert hashlib.sha256(repack(*archive.read(data))).digest() == hashlib.sha256(data).digest()


def test_dependents_follow_a_breaking_version_that_an_earlier_run_published():
    old = published(pack("a/one", lemmas=BASE.replace("size = 3", "size = 4"), version="0.2.0"), pack("a/two", {"a/one": "0.1.0"}))
    fresh = {"a/one": pack("a/one", lemmas=BASE.replace("size = 3", "size = 4")), "a/two": pack("a/two", {"a/one": "0.1.0"})}
    found = changes(fresh, old)
    assert said(found) == [("a/two", "0.1.0", "0.2.0")] and archive.read(found[0].data)[0].dependencies == {"a/one": "0.2.0"}
