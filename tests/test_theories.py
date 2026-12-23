"""AnTT libraries and the rules package: the generated files byte for byte, what is refused, publishing, the API and the pages."""

from __future__ import annotations

import pytest
from test_server import RATTLE, auth, make, make_rules, record, site  # noqa: F401 (`site` is a fixture)

from maston import archive
from maston.manifest import Manifest, ManifestError, parse

ALL = ["std", "native", "text", "collections", "seplogic", "reals", "reals_classical"]


def toml(name="acme/six", kind="theory", toolchain='rules = "0.1.0"\nantt = []\n', tables=""):
    return (f'[package]\nname = "{name}"\nversion = "0.1.0"\ndescription = "Six"\nlicense = "MIT"\nkind = "{kind}"\n\n'
            f'[toolchain]\nrattle = "{RATTLE}"\n{toolchain}{tables}')


def theory(name="acme/six", version="0.1.0", **more) -> Manifest:
    return Manifest(name, version, "Six", "MIT", RATTLE, kind="theory", rules="0.1.0", **more).check()


def files_of(manifest: Manifest, **sources) -> dict[str, bytes]:
    files = {"maston.toml": manifest.to_toml(), "MODULE.bazel": manifest.module_bazel(), "BUILD.bazel": manifest.build_bazel()}
    if manifest.kind == "theory":
        files |= {"antt-project.json": manifest.antt_project(), "src/Lib.antt": "pub six : ℕ\nsix = 6\n"}
    if manifest.kind == "rules":
        files["defs.bzl"] = "# rules\n"
    if manifest.kind == "library":
        files["src/lib.rt"] = "fn f() {}\n"
    return {k: v.encode() for k, v in (files | sources).items()}


def pack(manifest: Manifest, **sources) -> bytes:
    return archive.write(files_of(manifest, **sources))


LAWS = "-- Six is six.\npub six-six : six ≡ six\nsix-six = refl\n"
SIX = {"src/Lib.antt": "pub six : ℕ\nsix = 6\n", "src/Laws.antt": LAWS}


# Names


@pytest.mark.parametrize("name, library", [("acme/six", "acme_six"), ("acme/big_nat", "acme_big_nat"), ("antt/solver", "solver")])
def test_library_names(name, library):
    assert theory(name).library_name == library


@pytest.mark.parametrize("kind", ["theory", "library"])
def test_a_scope_has_no_underscore(kind):
    with pytest.raises(ManifestError, match="`_` only in CRATE"):
        parse(toml("a_b/six", kind, 'rules = "0.1.0"\n' + ("antt = []\n" if kind == "theory" else "")))


# maston.toml


def test_canonical_den_toml():
    manifest = theory(antt=["reals", "std"], theories={"b/two": "0.2.0", "a/one": "0.1.0"}, build={"axioms": ["Prim.Axiom.lem"]})
    assert manifest.antt == ["std", "reals"]
    assert manifest.to_toml() == (
        '[package]\nname = "acme/six"\nversion = "0.1.0"\ndescription = "Six"\nlicense = "MIT"\nkind = "theory"\n\n'
        f'[toolchain]\nrattle = "{RATTLE}"\nrules = "0.1.0"\nantt = ["std", "reals"]\n\n'
        '[theories]\n"a/one" = "0.1.0"\n"b/two" = "0.2.0"\n\n[build]\naxioms = ["Prim.Axiom.lem"]\n'
    )
    assert parse(manifest.to_toml()) == manifest
    assert parse(toml(toolchain='antt = ["reals", "std"]\nrules = "0.1.0"\n')).antt == ["std", "reals"]
    assert "antt = []\n" in theory().to_toml() and "[theories]" not in theory().to_toml()


def test_theories_stand_after_test_dependencies():
    tables = '[theories]\n"a/t" = "0.1.0"\n[build]\nlarge = true\n[test-dependencies]\n"a/c" = "0.1.0"\n'
    text = parse(toml(kind="library", toolchain='rules = "0.1.0"\n', tables=tables)).to_toml()
    assert text.index("[test-dependencies]") < text.index("[theories]") < text.index("[build]")


@pytest.mark.parametrize(
    "name, kind, toolchain, tables",
    [
        ("acme/six", "proofs", 'rules = "0.1.0"\n', ""),
        ("acme/six", "rules", "", ""),
        ("maston/rules", "library", 'rules = "0.1.0"\n', ""),
        ("acme/six", "theory", "antt = []\n", ""),
        ("acme/six", "library", "", ""),
        ("acme/six", "theory", 'rules = "one"\nantt = []\n', ""),
        ("acme/six", "theory", "rules = 1\nantt = []\n", ""),
        ("maston/rules", "rules", 'rules = "0.1.0"\n', ""),
        ("maston/rules", "rules", 'rules = ""\n', ""),
        ("acme/six", "theory", 'rules = "0.1.0"\n', ""),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = "std"\n', ""),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = [1]\n', ""),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = ["cubical"]\n', ""),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = ["std", "std"]\n', ""),
        ("acme/six", "library", 'rules = "0.1.0"\nantt = []\n', ""),
        ("maston/rules", "rules", "antt = []\n", ""),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[dependencies]\n"a/b" = "0.1.0"\n'),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', "[test-dependencies]\n"),
        ("maston/rules", "rules", "", "[dependencies]\n"),
        ("maston/rules", "rules", "", "[theories]\n"),
        ("maston/rules", "rules", "", "[build]\n"),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', "[build]\nstd = true\n"),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', "[build]\nstd = false\n"),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', "[build]\nlarge = true\n"),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[build]\naxioms = ["lem"]\n'),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[theories]\n"one" = "0.1.0"\n'),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[theories]\n"a/one" = "1"\n'),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[theories]\n"a/one" = 1\n'),
        ("acme/six", "theory", 'rules = "0.1.0"\nantt = []\n', '[theories]\n"acme/six" = "0.1.0"\n'),
        ("acme/six", "library", 'rules = "0.1.0"\n', '[theories]\n"a/one" = "0.1.0"\n[dependencies]\n"a/one" = "0.1.0"\n'),
        ("acme/six", "library", 'rules = "0.1.0"\n', '[theories]\n"a/one" = "0.1.0"\n[test-dependencies]\n"a/one" = "0.1.0"\n'),
    ],
)
def test_refused_manifests(name, kind, toolchain, tables):
    with pytest.raises(ManifestError):
        parse(toml(name, kind, toolchain, tables))


def test_theories_dont_share_the_crate_names():
    tables = '[dependencies]\n"a/six" = "0.1.0"\n[theories]\n"b/six" = "0.1.0"\n'
    parse(toml("acme/thing", "library", 'rules = "0.1.0"\n', tables))
    parse(toml("acme/six", "library", 'rules = "0.1.0"\n', '[theories]\n"b/six" = "0.1.0"\n'))
    parse(toml(tables='[theories]\n"b/six" = "0.1.0"\n"c/six" = "0.1.0"\n'))


# Generated files


def test_a_theory_with_theories():
    manifest = theory(theories={"other/numbers": "0.1.0", "acme/numbers": "0.1.0"}, antt=["std", "reals"], build={"axioms": ["Prim.Axiom.lem"]})
    assert manifest.module_bazel() == (
        'module(name = "acme.six", version = "0.1.0")\n\nbazel_dep(name = "rattle")\nbazel_dep(name = "maston.rules", version = "0.1.0")\n'
        'bazel_dep(name = "acme.numbers", version = "0.1.0")\nbazel_dep(name = "other.numbers", version = "0.1.0")\n'
    )
    assert manifest.build_bazel() == """load("@maston.rules//:defs.bzl", "antt_theory")

antt_theory(
    name = "six",
    visibility = ["//visibility:public"],
    library_name = "acme_six",
    folder = "theories/acme/six",
    theories = ["@acme.numbers//:numbers", "@other.numbers//:numbers"],
    toolchain = ["@rattle//antt:reals"],
    axioms = ["Prim.Axiom.lem"],
)
"""
    assert manifest.antt_project() == """{
  "name": "acme_six",
  "mounts": {
    "std": "../../../antt/lib",
    "reals": "../../../antt/lib/reals",
    "acme_numbers": "../../acme/numbers",
    "other_numbers": "../../other/numbers"
  },
  "native-extensions": [
    "nat"
  ],
  "axioms": [
    "Prim.Axiom.lem"
  ]
}
"""


def test_a_bare_theory():
    manifest = theory()
    assert manifest.antt_project() == '{\n  "name": "acme_six"\n}\n'
    assert manifest.build_bazel() == (
        'load("@maston.rules//:defs.bzl", "antt_theory")\n\nantt_theory(\n    name = "six",\n    visibility = ["//visibility:public"],\n'
        '    library_name = "acme_six",\n    folder = "theories/acme/six",\n)\n'
    )
    assert "axioms" not in theory(build={"axioms": []}).build_bazel()


def test_every_toolchain_library():
    manifest = theory(antt=ALL[::-1], build={"axioms": ["Prim.Axiom.lem", "Prim.Axiom.ac"]})
    assert 'toolchain = ["@rattle//antt:reals", "@rattle//antt:reals_classical"],\n    axioms = ["Prim.Axiom.lem", "Prim.Axiom.ac"],' in manifest.build_bazel()
    mounts = ["lib", "lib/native", "lib/native-text", "port/collections", "port/seplogic", "lib/reals", "lib/reals-classical"]
    wanted = ",\n".join(f'    "{a}": "../../../antt/{p}"' for a, p in zip(ALL, mounts))
    assert f'"mounts": {{\n{wanted}\n  }},' in manifest.antt_project()


@pytest.mark.parametrize(
    "antt, extensions",
    [([], []), (["std", "collections", "seplogic"], []), (["native"], ["nat"]), (["reals"], ["nat"]), (["reals_classical"], ["nat"]),
     (["text"], ["nat", "char", "string"]), (["text", "native"], ["nat", "char", "string"])],
)
def test_native_extensions(antt, extensions):
    import json

    assert json.loads(theory(antt=antt).antt_project()).get("native-extensions", []) == extensions


def test_a_crate_that_uses_theories():
    manifest = Manifest("acme/thing", "1.0.0", "A thing", "MIT", RATTLE, rules="0.2.0", dependencies={"z/crate": "0.1.0"},
                        test_dependencies={"a/test": "0.1.0"}, theories={"acme/six": "0.1.0"}, build={"large": True}).check()
    assert manifest.module_bazel() == (
        'module(name = "acme.thing", version = "1.0.0")\n\nbazel_dep(name = "rattle")\nbazel_dep(name = "maston.rules", version = "0.2.0")\n'
        'bazel_dep(name = "a.test", version = "0.1.0")\nbazel_dep(name = "acme.six", version = "0.1.0")\n'
        'bazel_dep(name = "z.crate", version = "0.1.0")\n'
    )
    assert manifest.build_bazel() == """load("@maston.rules//:defs.bzl", "rattle_library")

rattle_library(
    name = "thing",
    visibility = ["//visibility:public"],
    crate_id = "acme_thing",
    deps = ["@z.crate//:crate", "@rattle//library/std"],
    test_deps = ["@a.test//:test"],
    theories = ["@acme.six//:six"],
    large = True,
)
"""


def test_the_rules_package():
    manifest = Manifest("maston/rules", "0.1.0", "Rules", "MIT", RATTLE, kind="rules").check()
    assert manifest.module_bazel() == 'module(name = "maston.rules", version = "0.1.0")\n\nbazel_dep(name = "rattle")\n'
    assert manifest.build_bazel() == 'exports_files(["defs.bzl"])\n'
    assert manifest.to_toml().endswith(f'kind = "rules"\n\n[toolchain]\nrattle = "{RATTLE}"\n')
    assert parse(manifest.to_toml()) == manifest
    assert archive.read(pack(manifest, **{"README.md": "r", "LICENSE": "l"}))[0] == manifest


# Archives


def test_a_theory_archive():
    data = pack(theory(), **{"src/S¹.antt": "", "src/Deep/Er.antt": "", "README.md": "r", "PROOFS.md": "p", "LICENSE-MIT": "l"})
    manifest, files = archive.read(data)
    assert manifest.kind == "theory" and "src/S¹.antt" in files
    assert archive.write(files) == data


@pytest.mark.parametrize("name", ["src/lib.rt", "src/BUILD", "src/x", "specs/Lib.antt", "lemmas/L.antt", "proofs/P.antt", "defs.bzl", "other.antt"])
def test_a_theory_has_no_place_for(name):
    with pytest.raises(archive.ArchiveError):
        archive.check(files_of(theory()) | {name: b""})


@pytest.mark.parametrize("name", ["src/Lib.antt", "PROOFS.md", "antt-project.json", "specs/Lib.antt", "x/defs.bzl"])
def test_the_rules_package_has_no_place_for(name):
    manifest = Manifest("maston/rules", "0.1.0", "Rules", "MIT", RATTLE, kind="rules").check()
    with pytest.raises(archive.ArchiveError, match="no place"):
        archive.check(files_of(manifest) | {name: b""})


@pytest.mark.parametrize("name", ["antt-project.json", "defs.bzl"])
def test_a_crate_has_no_place_for(name):
    manifest = Manifest("acme/thing", "1.0.0", "A thing", "MIT", RATTLE, rules="0.1.0").check()
    with pytest.raises(archive.ArchiveError, match="no place"):
        archive.check(files_of(manifest) | {name: b""})


@pytest.mark.parametrize("name", ["maston.toml", "MODULE.bazel", "BUILD.bazel", "antt-project.json", "src/Lib.antt"])
def test_a_theory_needs(name):
    files = files_of(theory())
    del files[name]
    with pytest.raises(archive.ArchiveError):
        archive.check(files)


def test_the_rules_package_needs_defs():
    files = files_of(Manifest("maston/rules", "0.1.0", "Rules", "MIT", RATTLE, kind="rules").check())
    del files["defs.bzl"]
    with pytest.raises(archive.ArchiveError, match="defs.bzl"):
        archive.check(files)


@pytest.mark.parametrize("name", ["MODULE.bazel", "BUILD.bazel", "antt-project.json"])
def test_a_changed_generated_file(name):
    files = files_of(theory())
    files[name] += b"\n"
    with pytest.raises(archive.ArchiveError, match="maston writes"):
        archive.check(files)


def test_a_file_that_is_also_a_folder():
    with pytest.raises(archive.ArchiveError, match="both a file and a folder"):
        archive.read(archive.write(files_of(theory()) | {"src/A.antt": b"", "src/A.antt/B.antt": b""}))


def test_a_name_that_is_not_utf8():
    with pytest.raises(archive.ArchiveError, match="UTF-8"):
        archive.check(files_of(theory()) | {"src/\udcff.antt": b""})


# Publishing


def six(version="0.1.0", **more) -> bytes:
    return pack(theory(version=version, **more), **SIX)


def crate(name="acme/user", **more) -> bytes:
    return pack(Manifest(name, "0.1.0", "Uses six", "MIT", RATTLE, rules="0.1.0", **more).check())


def test_what_publishing_needs(site):  # noqa: F811
    assert site.publish("ann", six()).status_code == 201
    assert site.publish("ann", make()).status_code == 201
    for data, why in (
        (crate(dependencies={"acme/six": "0.1.0"}), "dependencies holds only kind library"),
        (crate(test_dependencies={"acme/six": "0.1.0"}), "dependencies holds only kind library"),
        (crate(theories={"acme/lists": "0.1.0"}), "theories holds only kind theory"),
        (crate(theories={"acme/six": "0.9.0"}), "isn't published"),
        (pack(Manifest("acme/user", "0.1.0", "x", "MIT", RATTLE, rules="0.9.0").check()), "maston/rules 0.9.0, which isn't published"),
        (pack(theory("acme/user", theories={"maston/rules": "0.1.0"})), "theories holds only kind theory"),
    ):
        answer = site.publish("ann", data)
        assert answer.status_code == 422 and why in answer.json()["error"], answer.json()
    assert site.publish("ann", crate(theories={"acme/six": "0.1.0"})).status_code == 201


def test_a_package_keeps_its_kind(site):  # noqa: F811
    assert site.publish("ann", six()).status_code == 201
    answer = site.publish("ann", make("acme/six", "0.2.0"))
    assert answer.status_code == 409 and "kind" in answer.json()["error"]
    assert site.publish("ann", six("0.2.0")).status_code == 201


def test_reserved_scopes(site):  # noqa: F811
    for scope in ("maston", "antt", "reals", "native", "text", "collections", "seplogic", "prim"):
        assert site.publish("ann", pack(theory(f"{scope}/x"))).status_code == 403, scope


def test_toolchain_theories_are_mounted_not_depended_on(site):  # noqa: F811
    db = site.app.state.db
    builtin = Manifest("antt/std", "0.0.0-abc", "std", "MIT", RATTLE, kind="theory", rules="0.0.0").check()
    db.publish(builtin, b"std", "", "", {"theorem": 0, "contracts": 0, "code_lines": 1}, [], db.user_of(site.tokens["root"]), builtin=True)
    answer = site.publish("ann", six(theories={"antt/std": "0.0.0-abc"}))
    assert answer.status_code == 422 and "toolchain.antt" in answer.json()["error"]


def test_no_crate_depends_on_the_toolchains(site):  # noqa: F811
    db = site.app.state.db
    db.publish(Manifest("rattle/std", "0.0.0-abc", "std", "MIT", RATTLE, rules="0.0.0").check(), b"std", "", "", {"theorem": 0, "contracts": 0, "code_lines": 1}, [], db.user_of(site.tokens["root"]), builtin=True)
    answer = site.publish("ann", crate(dependencies={"rattle/std": "0.0.0-abc"}))
    assert answer.status_code == 422 and "comes with the toolchain" in answer.json()["error"]


def test_resolution_and_dependents(site):  # noqa: F811
    db = site.app.state.db
    site.publish("ann", pack(theory("acme/base")))
    site.publish("ann", six(theories={"acme/base": "0.1.0"}))
    site.publish("ann", crate(theories={"acme/six": "0.1.0"}))
    assert db.resolve("acme/user", "0.1.0") == {"acme/base": "0.1.0", "acme/six": "0.1.0"}
    assert [d["package"] for d in db.dependents("acme/six")] == ["acme/user"]
    assert [d["needs"] for d in db.needs("acme/user", "0.1.0")] == ["acme/six"]
    assert db.dependents("maston/rules") == []
    page = site.get("/p/acme/user?view=dependencies").text
    assert "AnTT libraries that it uses" in page and "acme/base" in page and "maston/rules" not in page


def test_the_api_says_the_kind(site):  # noqa: F811
    site.publish("ann", six())
    site.publish("ann", crate(theories={"acme/six": "0.1.0"}))
    listed = {p["name"]: p["kind"] for p in site.get("/api/v1/packages").json()["packages"]}
    assert listed == {"acme/six": "theory", "acme/user": "library"}
    user = site.get("/api/v1/packages/acme/user").json()
    assert user["kind"] == "library"
    assert user["versions"][0]["kind"] == "library" and user["versions"][0]["theories"] == {"acme/six": "0.1.0"}
    assert user["versions"][0]["rules"] == "0.1.0"
    assert site.get("/api/v1/packages/maston/rules").json()["kind"] == "rules"


def test_the_rules_are_served_but_not_listed(site):  # noqa: F811
    assert site.app.state.db.totals()["packages"] == 0 and site.app.state.db.totals()["versions"] == 0
    for path in ("/", "/packages", "/packages?q=rules", "/api/v1/packages"):
        assert "maston/rules" not in site.get(path).text, path
    assert site.get("/bazel/modules/maston.rules/metadata.json").json()["versions"] == ["0.1.0"]
    assert site.get("/bazel/modules/maston.rules/0.1.0/MODULE.bazel").status_code == 200
    assert site.get("/dl/maston.rules/0.1.0.tar.gz").content == make_rules()
    for view in ("readme", "versions", "promises", "dependencies"):
        page = site.get(f"/p/maston/rules?view={view}")
        assert page.status_code == 200 and "Bazel rules" in page.text and "maston add" not in page.text and 'class="verdict' not in page.text


def test_a_theory_is_indexed(site):  # noqa: F811
    site.publish("ann", six())
    found = site.get("/api/v1/theorems", params={"q": "six", "package": "acme/six"}).json()["items"]
    assert {(i["name"], i["module"], i["file"]) for i in found} == {
        ("six", "acme_six", "src/Lib.antt"), ("six-six", "acme_six.Laws", "src/Laws.antt")}
    stats = site.get("/api/v1/packages/acme/six").json()["versions"][0]["stats"]
    assert stats["code_lines"] == 5 and stats["theorem"] == 1


def test_a_theorys_pages(site):  # noqa: F811
    data = six(antt=["std"])
    site.publish("ann", data)
    page = site.get("/p/acme/six").text
    for text in ("AnTT library", "maston add acme/six", "from acme_six use …", 'theories = ["@acme.six//:six"]', "works on any machine",
                 "What to review", "5 lines of AnTT in all", "Your own build still checks it."):
        assert text in page, text
    assert "Contracts" not in page and "Tests" not in page
    assert "std" in site.get("/p/acme/six?view=dependencies").text
    verdicts = {
        "proved": "AnTT accepts it and everything below it, with no axioms and no holes.",
        "conditional": "AnTT accepts it, but it rests on the axioms listed here.",
        "failed": "AnTT didn&#39;t accept it",
    }
    for verdict, text in verdicts.items():
        more = {"steps": {"library": "pass", "crates": "pass"}, "extensions": ["nat"], "interface_sha256": "f" * 64}
        path = "/api/v1/packages/acme/six/0.1.0/record"
        assert site.post(path, json=record(data, verdict, **more), headers=auth(site, "prover")).status_code == 200
        page = site.get("/p/acme/six").text
        assert text in page and "Native extensions" in page and "Tests" not in page
    versions = site.get("/p/acme/six?view=versions").text
    assert "Interface" in versions and "f" * 12 in versions and "Contracts" not in versions
    item = site.get("/p/acme/six/0.1.0/item?module=acme_six.Laws&name=six-six").text
    assert "from acme_six.Laws use six-six" in item and "AnTT library" in item and "AnTT didn" in item
    assert "AnTT libraries" in site.get("/guide").text


def test_the_list_filters_by_kind(site):  # noqa: F811
    site.publish("ann", six())
    site.publish("ann", make())
    for kind, there, gone in (("theory", "acme/</span>six", "acme/</span>lists"), ("library", "acme/</span>lists", "acme/</span>six")):
        page = site.get(f"/packages?kind={kind}").text
        assert there in page and gone not in page
    page = site.get("/packages?kind=nonsense").text
    assert "Rattle crate" in page and "AnTT library" in page and "0 functions" not in page.split("acme/</span>six")[1].split("</li>")[0]
    assert "functions with contracts" not in site.get("/packages?kind=theory").text
