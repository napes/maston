"""The manifest: names, versions, unknown keys, and strings that try to reach the generated Starlark."""

from __future__ import annotations

import ast

import pytest

from maston.manifest import Manifest, ManifestError, parse, version_key

COMMIT = "a" * 40


def text(package: str = "", tables: str = "", **change: str) -> str:
    fields = {
        "name": '"acme/thing"',
        "version": '"1.2.3"',
        "description": '"A thing"',
        "license": '"MIT"',
    } | change
    body = "".join(f"{k} = {v}\n" for k, v in fields.items())
    return f'[package]\n{body}{package}[toolchain]\nrattle = "{COMMIT}"\nrules = "0.1.0"\n{tables}'


def test_round_trip():
    deps = '[dependencies]\n"a/b" = "0.1.0"\n[test-dependencies]\n"a/c" = "0.2.0"\n'
    tables = deps + "[build]\nconst_eval = true\nstd = false\n"
    manifest = parse(text(tables=tables, package='keywords = ["x"]\nrepository = "https://example.com/r"\n'))
    assert parse(manifest.to_toml()) == manifest
    assert manifest.to_toml() == parse(manifest.to_toml()).to_toml()


@pytest.mark.parametrize(
    "name", ["thing", "Acme/thing", "acme/thing/x", "acme/", "/thing", "acme/th-ing", "acme/thing\\n"]
)
def test_names_are_scoped(name):
    with pytest.raises(ManifestError):
        parse(text(name=f'"{name}"'))


@pytest.mark.parametrize(
    "tables",
    [
        '[dependencies]\n"thing" = "0.1.0"\n',
        '[dependencies]\n"a/types" = "0.1.0"\n"b/types" = "0.1.0"\n',
        '[dependencies]\n"a/types" = "0.1.0"\n[test-dependencies]\n"b/types" = "0.1.0"\n',
        '[dependencies]\n"b/thing" = "0.1.0"\n',
        '[dependencies]\n"acme/thing" = "0.1.0"\n',
    ],
)
def test_dependency_names(tables):
    with pytest.raises(ManifestError):
        parse(text(tables=tables))


def test_both_tables_versions_are_checked():
    tables = '[dependencies]\n"a/b" = "nonsense"\n[test-dependencies]\n"a/b" = "0.1.0"\n'
    with pytest.raises(ManifestError):
        parse(text(tables=tables))


def test_version_order():
    order = [
        "0.9.0",
        "1.0.0-1",
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
        "1.0.1",
        "1.2.0",
        "1.10.0",
        "2.0.0",
    ]
    assert sorted(order[1::2] + order[::2], key=version_key) == order


@pytest.mark.parametrize("version", ["1.2", "01.2.3", "1.2.3+build", "v1.2.3", "1.2.3-", "1.2.3\n", "١.0.0"])
def test_bad_versions(version):
    with pytest.raises(ManifestError):
        version_key(version)


@pytest.mark.parametrize(
    "description",
    [
        'x")\nprint("pwned")\n#',
        'quote " and \\ backslash',
        "tab\tcr\r nul\x00 del\x7f",
        '"""',
        "[build]\nstd = false",
    ],
)
def test_description_stays_out_of_starlark(description):
    manifest = Manifest("acme/thing", "1.0.0", description, "MIT", COMMIT, rules="0.1.0").check()
    assert parse(manifest.to_toml()) == manifest
    for generated in (manifest.module_bazel(), manifest.build_bazel()):
        assert "pwned" not in generated and description not in generated
        ast.parse(generated)


@pytest.mark.parametrize(
    "line",
    [
        'axioms = ["a\\"], evil = [\\""]',
        'unproved = ["a\\nprint(1)"]',
        'unproved = ["a\\n"]',
        "unproved_tests = [1]",
        'needs_type_depth = "1"',
        "needs_type_depth = true",
        'const_eval = "True, srcs = []"',
        'srcs = ["x"]',
        "proved = false",
        '"name = 1, x" = true',
        'std = "no"',
    ],
)
def test_build_refuses(line):
    with pytest.raises(ManifestError):
        parse(text(tables=f"[build]\n{line}\n"))


@pytest.mark.parametrize(
    "document",
    [
        text(tables="[scripts]\n"),
        text(package='authors = "me"\n'),
        text(tables='extra = "x"\n'),
        text(keywords="[1]"),
        text(keywords='["a\\n"]'),
        text(description="1"),
        'dependencies = "a"\n' + text(),
        "package = 1\n",
        "[package\n",
    ],
)
def test_unknown_keys_and_types(document):
    with pytest.raises(ManifestError):
        parse(document)
