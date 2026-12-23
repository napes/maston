# Formats and interfaces

What the parts of maston agree on. Change this page in the same commit as the code.

## Names

A package is `SCOPE/CRATE`, such as `verne/nat`. SCOPE is `[a-z][a-z0-9]*`, with no `_`, for every kind. CRATE is
`[a-z][a-z0-9_]*`. As a Bazel module the package is `SCOPE.CRATE`, and its label is `@SCOPE.CRATE//:CRATE`.

There are three kinds of package:

| `package.kind` | What it is |
|---|---|
| `library` | a Rattle crate. CRATE is the name that code writes in `use nat::...` |
| `theory` | an AnTT library |
| `rules` | the Bazel rules. Only the package `maston/rules` has this kind, and it has no other |

A theory's **library name** is what AnTT texts use. It is `SCOPE_CRATE`: `acme/six` is `acme_six`, as in
`from acme_six.Laws use f`. A scope has no `_`, so the name splits one way only. In the scope `antt` it is the crate's
name alone (`antt/solver` is `solver`), since those are AnTT's own libraries.

Rattle allows one crate of each name in a program, so `verne/types` and `acme/types` can both be
published, and can't both be linked. The scope keeps the registry's namespace fair; it doesn't lift that rule.

Reserved scopes: `rattle`, `antt`, `maston`, `std`, `core`, `bazel`, `rules`, `boost`, `reals`, `native`, `text`,
`collections`, `seplogic`, `prim`, and any prefix before a dot in the Bazel Central Registry. Only an administrator's
token publishes to a reserved scope. The server doesn't yet check the Central Registry's prefixes.

Versions are `MAJOR.MINOR.PATCH` with an optional `-PRERELEASE`. No build metadata.

## The manifest, `maston.toml`

```toml
[package]
name = "verne/nat"
version = "0.1.0"
description = "Natural numbers of any size, with every operation proved"
license = "MIT"
repository = "https://github.com/crutcher/verne"   # optional
keywords = ["bignum", "arithmetic"]                # optional, at most 8
kind = "library"                                   # library, theory or rules

[toolchain]
rattle = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
rules = "0.1.0"         # the version of maston/rules. Required in a library and a theory, refused in rules
antt = ["std"]          # theory only: the libraries of AnTT's own that it mounts. Required there, and may be empty

[dependencies]          # crates; library only. The least version that works, as Bazel resolves it
"verne/facts" = "0.1.0"

[test-dependencies]     # crates that only #[test] functions use; library only
"verne/expect" = "0.1.0"

[theories]              # AnTT libraries; library and theory
"acme/numbers" = "0.1.0"

[build]                 # optional
const_eval = true
needs_type_depth = 2
```

`antt` may hold `std`, `native`, `text`, `collections`, `seplogic`, `reals` and `reals_classical`, each once. It is kept
in that order: a manifest with another order is accepted, and the canonical text has this one.

`[build]` of a library takes `const_eval`, `needs_type_depth`, `large`, `proof_megabytes`, `sliced`, `threads`, `unproved`,
`unproved_tests` and `axioms`, which are attributes of `rattle_library`, and `std = false`, which leaves out
`@rattle//library/std`. A theory's takes only `axioms`, each with a `.` in its name. The rules have no `[build]`.

Rattle allows one crate of each name in a program, so the crates in `[dependencies]` and `[test-dependencies]`, and the
package itself if it is a library, all differ in crate name. Theories aren't in that rule, since their library names
differ already. A name can't be in `[theories]` and also in one of the other two tables.

The canonical text, which an archive holds, has `rules` after `rattle` and then `antt`. `[theories]` stands after
`[test-dependencies]` and before `[build]`, sorted, and is left out when empty.

## The generated files

Maston writes these from the manifest, byte for byte. An archive whose files differ is refused.

**`MODULE.bazel`** of a library or a theory. After `maston.rules` come all of `dependencies`, `test-dependencies` and
`theories`, sorted by package name. The rules package has only the `module` line and the `rattle` line.

```starlark
module(name = "acme.six", version = "0.1.0")

bazel_dep(name = "rattle")
bazel_dep(name = "maston.rules", version = "0.1.0")
bazel_dep(name = "acme.numbers", version = "0.1.0")
```

**`BUILD.bazel`** of a library. `theories`, if there are any, stands after `deps` and `test_deps`, sorted, and before the
`[build]` attributes.

```starlark
load("@maston.rules//:defs.bzl", "rattle_library")

rattle_library(
    name = "thing",
    visibility = ["//visibility:public"],
    deps = ["@verne.facts//:facts", "@rattle//library/std"],
    theories = ["@acme.six//:six"],
)
```

**`BUILD.bazel`** of a theory. `theories` and `axioms` are written only if there are any, axioms in the manifest's order.
`toolchain` is written only if `antt` has `reals` or `reals_classical`.

```starlark
load("@maston.rules//:defs.bzl", "antt_theory")

antt_theory(
    name = "six",
    visibility = ["//visibility:public"],
    library_name = "acme_six",
    folder = "theories/acme/six",
    theories = ["@acme.numbers//:numbers", "@other.numbers//:numbers"],
    toolchain = ["@rattle//antt:reals"],
    axioms = ["Prim.Axiom.lem"],
)
```

With `rules` 0.2.0 or later, a crate's file has `    crate_id = "SCOPE_CRATE",` after `visibility`. Older ones are as they were.

**`BUILD.bazel`** of the rules: `exports_files(["defs.bzl"])` and a newline.

**`antt-project.json`**, of a theory only, is `json.dumps(value, indent=2) + "\n"` (in JavaScript,
`JSON.stringify(value, null, 2) + "\n"`) of this. A key with nothing in it is left out.

```
{"name": LIBRARY_NAME,
 "mounts": {AnTT's libraries in the order of antt, then theories sorted by package name},
 "native-extensions": [...],
 "axioms": [...]}
```

The project stands at `theories/SCOPE/CRATE`, and AnTT's folder at `antt`. The theory `acme/numbers` is mounted as
`"acme_numbers": "../../acme/numbers"`, and AnTT's libraries so:

| `antt` | Mounted from |
|---|---|
| `std` | `../../../antt/lib` |
| `native` | `../../../antt/lib/native` |
| `text` | `../../../antt/lib/native-text` |
| `collections` | `../../../antt/port/collections` |
| `seplogic` | `../../../antt/port/seplogic` |
| `reals` | `../../../antt/lib/reals` |
| `reals_classical` | `../../../antt/lib/reals-classical` |

Native extensions are `["nat", "char", "string"]` if `antt` has `text`, else `["nat"]` if it has `native`, `reals` or
`reals_classical`, else none.

A repository of many crates may have a `maston-workspace.toml`:

```toml
[workspace]
scope = "verne"
version = "0.1.0"
license = "MIT"
repository = "https://github.com/crutcher/verne"
rattle = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
bazel_std = "@rattle//library/std"    # how its BUILD files name std

[members]               # crate directory, relative to this file or to `root`
nat = "crates/math/nat"
```

With one, maston reads each member's `BUILD.bazel` for its dependencies, so the repository needs no `maston.toml` per crate.

## The archive

`SCOPE.CRATE-VERSION.tar.gz`, with sorted entries, zeroed times and owners, and mode 0644, so equal contents have
equal bytes. Paths are UTF-8, and may hold letters beyond ASCII (`src/S¹.antt`).

| Kind | Must have | May also have |
|---|---|---|
| `library` | `maston.toml`, `MODULE.bazel`, `BUILD.bazel`, `src/lib.rt` | `src/**`, `specs/**`, `lemmas/**`, `proofs/**`, `README.md`, `PROOFS.md`, `LICENSE*`, `NOTICE*`, `COPYING*` |
| `theory` | `maston.toml`, `MODULE.bazel`, `BUILD.bazel`, `antt-project.json`, `src/Lib.antt` | `src/**.antt`, `README.md`, `PROOFS.md`, `LICENSE*`, `NOTICE*`, `COPYING*` |
| `rules` | `maston.toml`, `MODULE.bazel`, `BUILD.bazel`, `defs.bzl` | `README.md`, `LICENSE*`, `NOTICE*`, `COPYING*` |

`specs/`, `lemmas/`, `proofs/` and a theory's `src/` hold only `.antt` files and licenses.

The registry refuses an archive with a link, an absolute path, a `..`, a file that its kind has no place for, a build
file of its own (`BUILD`, `BUILD.bazel`, `*.bzl`, `WORKSPACE`, `MODULE.bazel`), a generated file that differs from what
it writes itself, or more than 512 MB or 50,000 files unpacked. So only the rules package brings build code.

## The index (maston/index.py)

`index_package(root: Path, crate: str) -> list[Item]`, from a crate's unpacked source. A theory is read by
`index_antt_library`: the `pub` items of `src/**.antt`, in modules named from its library name (`src/Lib.antt` is
`acme_six`, and `src/Laws.antt` is `acme_six.Laws`). The rules package has no items.

`Item` fields:

| Field | Meaning |
|---|---|
| `kind` | `theorem`, `definition`, `axiom`, `type`, `ruleset` (AnTT) or `function` (Rattle) |
| `name` | as declared: `replicate-snoc`, `Nat::from_u64` |
| `module` | what to import from: `Rattle.facts.specs.Lemmas.Lists`, or `acme_six.Laws`; for a function, `nat` or `nat::sub` |
| `statement` | the type, on one line with single spaces; for a function, its signature without the body or clauses |
| `clauses` | for a function, a list of `[keyword, label, text]`: `["ensures", "fits", "self.now < 2 ^ 64 → ..."]`; else empty |
| `doc` | the comment right above it |
| `source` | for a theorem or definition, the full declaration with its proof or body, as written |
| `file`, `line` | relative to the package root |
| `exported` | false for items of `proofs/`, which no other crate can import |
| `symbols` | the tokens of the statement and clauses, for search |

A `pub` declaration is a `theorem` if its result type (after the last top-level `→`) states a proposition: it has a
top-level `≡`, `≤`, `<`, `≢`, `∈`, `↔`, or is a product, sum, `Σ`, negation or `⊥` over such. Orders at other types (`≤ℝ`, `<ₙ`), `∣`, `Path` and `PathP` count too, and Bool-valued ones (`≤ᵇ`) don't.
Otherwise it is a `definition`, so a theorem stated by a named predicate, such as `IsProp A`, is listed as one.
This is a reading of the text. Elaborated types from `antt print --json` come later.

## The database (SQLite)

See `maston/db.py`, which holds the schema and every query.

## The verification record

`maston verify` proves one version in a clean workspace and writes:

```json
{
  "package": "verne/nat", "version": "0.1.0", "archive_sha256": "...",
  "rattle": "3237c14...", "verdict": "proved",
  "steps": {"library": "pass", "linked": "pass", "tests": "pass|none|fail"},
  "axioms": [], "unproved_modules": [],
  "resolved": {"verne/facts": "0.1.0"},
  "contracts_sha256": "...", "interface_sha256": "...",
  "seconds": 212.4, "started": "2026-12-23T09:00:00Z", "log_tail": "only on failure"
}
```

`verdict` is `proved`, `conditional` (proved, but it has axioms or unproved modules) or `failed`. A version with
no record is `pending`.

- **library:** `bazel build` of the package, which checks its theorem and its tests' theorem.
- **linked:** a small program that depends on the package gets a verdict. Rattle's threat model says to rely on a
  library's contracts only from a verified program, so a library that merely builds isn't called proved.
- **tests:** its `#[test]` functions, run.

A theory's record differs:

- `steps` has `library` (AnTT accepted it and all below it, from their sources, in an empty cache) and `crates`
  (Rattle's build takes it).
- `axioms` are what it rests on, and `extensions` are AnTT's native extensions that it was checked with.
- `interface_sha256` is a fingerprint of what it shows to others: its statements and open definitions. A proof can
  change without changing it.
- There is no `contracts_sha256` and no `tests`.

The rules package has no record.

## HTTP

Everything under `/bazel` and `/dl` is what Bazel itself reads.

| Method and path | Answer |
|---|---|
| `GET /bazel/bazel_registry.json` | `{}` |
| `GET /bazel/modules/M/metadata.json` | `versions`, `yanked_versions` |
| `GET /bazel/modules/M/V/MODULE.bazel` | the generated module file |
| `GET /bazel/modules/M/V/source.json` | `url` under `/dl`, and `integrity` |
| `GET /dl/M/V.tar.gz` | the archive; counts a download |
| `GET /api/v1/packages?q=&scope=` | packages, each with its `kind`. The rules package isn't listed |
| `GET /api/v1/packages/SCOPE/CRATE` | one package with its `kind` and versions; each version has `kind`, `theories` (name to least version) and `rules` |
| `GET /api/v1/theorems?q=&kind=&package=&limit=` | items, best first |
| `POST /api/v1/publish` | the archive as the body, `Authorization: Bearer TOKEN` |
| `POST /api/v1/packages/SCOPE/CRATE/VERSION/record` | a verification record; needs a verifier's token |
| `POST /api/v1/packages/SCOPE/CRATE/VERSION/yank` | `{"reason": "..."}`; an empty reason undoes it |

Publishing needs what the manifest names, or the answer is 422. `[dependencies]` and `[test-dependencies]` must be
published packages of kind `library`. `[theories]` must be published packages of kind `theory`; the toolchain's are
mounted with `antt` instead. `maston/rules` must be published at the `rules` version. A package can't change its kind
between versions (409).

On the site, `/packages?kind=library` or `kind=theory` lists one kind.

A package's latest version is the greatest that neither failed nor was yanked, and a prerelease only if there is nothing else.
A published version never changes. Publishing the same bytes again is a no-op, and other bytes get a 409.
