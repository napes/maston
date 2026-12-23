# Maston: a registry for Rattle code and theorems

The plan. [FORMATS.md](FORMATS.md) has the exact formats. The [README](../README.md) says where the name is from.

## What it is for

Rattle has no package manager. Today a crate from Verne can be used elsewhere only by copying it or
by checking out the repository beside yours. Maston lets someone:

1. **find** a crate, or a theorem, by what it says;
2. **judge** it, by reading what is promised and what is assumed, without reading its proofs;
3. **use** it with one line, at a fixed version, and have their own build prove it again;
4. **publish** their own, under a namespace that they own.

The second is where this differs from crates.io. A Rust crate's page can say what it does. A Rattle
crate's page can say what has been *proved*, by which toolchain, resting on which axioms.

## The main decisions

### 1. A package is a Bazel module, and Maston is a Bazel registry

Rattle is built by Bazel, and a Rattle crate is a Bazel target. Bazel already has versions,
resolution, lockfiles, integrity hashes, yanking and an open registry protocol made of static files.
So Maston serves that protocol, and nothing in Rattle or Bazel has to change:

```
common --registry=https://MASTON/bazel --registry=https://bcr.bazel.build     # .bazelrc
bazel_dep(name = "verne.nat", version = "0.1.0")                           # MODULE.bazel
deps = ["@verne.nat//:nat"]                                                # BUILD.bazel
```

Bazel picks one version of each module, the least that satisfies everyone. Rattle allows one crate of
each name per program, so the two rules agree. Cargo's rule, which can link two versions, would not work here.

### 2. Every package has a namespace

Packages are `SCOPE/CRATE`. There is no flat namespace, and no way to publish without a scope. The first
publisher of a scope owns it, owners can add others, and toolchain names are reserved. Verne's crates have names like `types`,
`base` and `check`, which nobody should own globally.

Rattle at Verne's pin tells crates apart by their bare names, so there two crates of one name can't be in one program. A changed Rattle
(branch `crate-ids`) takes an identity from its build rules, `acme_types` for `acme/types`, which `maston/rules` 0.2.0 gives.

### 3. No package runs build code

Rattle's threat model doesn't defend against hostile build files. So a package has none: maston generates
`BUILD.bazel` and `MODULE.bazel` from the manifest, allows a short list of build attributes, and refuses an archive whose files
differ. `proofs/`, `specs/` and `lemmas/` may hold only `.antt` files.

### 4. "Proved" means linked into a verified program

Rattle warns that a library that merely builds can still have a false contract, since some checks run
only on a whole program. So the verifier builds the package, links it into a small program, demands a
verdict, runs its tests, and records the toolchain, the resolved dependencies and every axiom. The site shows one of:

| Badge | Meaning |
|---|---|
| proved | linked verdict, no axioms, no unproved modules |
| conditional | linked verdict, but with the axioms and modules that its page lists |
| pending | not checked by maston yet |
| failed | its proofs or tests don't pass |

The badge is evidence, not authority. Whoever depends on a package proves it again in their own build, by default.

### 5. Theorems are searched like packages

The index reads every public lemma, definition and contract. A search such as `reverse ++` finds statements that
mention both symbols, and gives the import line and the package to add. AnTT's own libraries
are indexed too, so a search shows what the toolchain already has. This is Verne's `lemmas.py`, over everything published.

### 6. Versions follow contracts

Dependents' proofs read a crate's contracts and never its bodies or proofs. So "does this update break
anyone?" can be computed: if the compiled contracts and interface are unchanged, it can't break a dependent's proof. maston
records a fingerprint of both for each version. Stage 2 uses it to refuse a patch release that changes them.

This was tested on `verne/utf8`. Its fingerprints are the same bytes when Verne's repository builds it and when maston does. A
rewritten body kept them, a new function with a contract changed them, and an off-by-one bug failed to prove.

### 7. A theory is a package of its own kind

Much of what is worth sharing is mathematics: AnTT with no Rattle code, no foreign functions, and nothing that depends
on a machine. Those have `kind = "theory"`, and are simpler than crates.

| | Crate (`library`) | Theory (`theory`) |
|---|---|---|
| Holds | `src/`, `specs/`, `lemmas/`, `proofs/` | `src/**/*.antt` |
| Pinned to | a Rattle commit, x86-64 Linux | a Rattle commit, for the AnTT in it; any machine |
| May depend on | crates and theories | theories |
| Rests on | the front end, the machine model, any foreign contracts | AnTT's kernel, native extensions, any axioms |

- **Names.** `acme/graphs` is the package, and `acme_graphs` is the library name that imports use. Scopes have no `_`,
  so two packages never give one library name.
- **Bazel.** A theory is a Bazel module like a crate. A third kind, `rules`, is the one package `maston/rules`, whose
  `antt_theory` and `rattle_library` build every package. A crate lists its theories in `theories`.
- **AnTT alone.** A theory holds an `antt-project.json` that mounts AnTT's libraries and the theories below it, from
  their places in one tree (`theories/SCOPE/CRATE`, and `antt`).
- **Axioms and AnTT's own libraries** are declared in the manifest and shown on the page.

- **One order.** Rattle asks each crate to list every AnTT library at or below it, all in one order. `maston/rules` collects them as
  Bazel loads the build, and orders them by depth and then name, which is the same for any two crates.

**Built:** all of the above. The rules, the packing, the verifier and `add` for a project with no Bazel are Verne's part. It was tested
with AnTT's own `solver` and `cubical`, with a library that uses two of the same crate name from two scopes, and with a program above
two crates that use different theories. A hole, and an axiom hidden in a library below, are refused.

**Then, from a comparison with Julia's Pkg** (Verne's docs/PACKAGING.md has it): `maston.lock`, `update`, a registry that is only a folder
or a git repository, and limits of 512 MB and 50,000 files, so that Mathlib's port (349 MB) is one package.

**With a changed Rattle:** its rules take `crate_id`, so `acme/types` and `other/types` fit in one program, from `maston/rules` 0.2.0 on. That
Rattle isn't the one that Verne pins.

This also gives Verne's `facts`, which is a crate with an empty `src/lib.rt`, a more honest home.

## Parts

Packaging belongs with Verne, and the website doesn't have to. So there are two repositories.

| Part | What it does | Where |
|---|---|---|
| Manifest and archive | `maston.toml`, generated Bazel files, reproducible archives | Verne, `tools/typescript/lib/packages/` |
| Workspace reader | packages from a repository of many crates, from its own Bazel files | Verne, `lib/packages/workspace.ts` |
| Verifier | clean-workspace proof, and the record | Verne, `lib/packages/verify.ts` |
| Packaging command | `pack`, `publish`, `add`, `new`, `sync`, `verify` | Verne, `tools/typescript/src/packages.ts` |
| Upload checks | the same format, checked again on arrival | here, `maston/manifest.py`, `maston/archive.py` |
| Index | theorems, definitions and contracts from source | here, `maston/index.py` |
| Database and server | the Bazel protocol, the API and the site | here, `maston/db.py`, `maston/server.py`, `maston/templates/` |

Verne's part is TypeScript on Bun, as its tooling is moving there (crutcher/verne#829). This part is Python and SQLite, to get
something working soon. The protocol is static files and small JSON, so the server can be replaced without changing any client.

## Stages

**1. Prototype (now).** All of the above, on one machine, with real crates from Verne and Rattle published
and proved, and an outside project that depends on one. The registry also takes theories and the rules package
(decision 7).

**2. Good enough to rely on.**
- Fingerprints enforced: a patch keeps contracts, and the page shows what a new version changed in them.
- Elaborated statements from `antt print --json`, so that search and links resolve names instead of matching text.
- Theories (decision 7) end to end: published, checked and used, in AnTT projects and below Rattle crates.
- Packages from a git tag by CI, with short-lived credentials in place of tokens.
- Binaries and the crates that maston can't package yet: conformance suites, embedded data.

**3. Public.** Needs the owners' agreement (see below).
- Accounts through GitHub; scopes tied to GitHub organizations.
- The verifier in a disposable virtual machine with no network. It compiles strangers' code and runs their
  tests, so Bazel's sandbox isn't enough.
- Archives and index on object storage behind a CDN, an append-only log of published hashes, and signed records.
- Several toolchains: each version has a record per Rattle commit, and a new commit re-proves everything (a "crater run").

**4. With Rattle upstream.** Crate identities, so that namespaces hold inside a program too. A native `rattle add`.

## Open questions

- **Who owns it, and where it lives.** Rattle's README says it takes no contributions, so maston stands apart from it and
  can't be presented as official.
- **Verne's part.** Whether Verne develops its shared crates in its own repository and publishes them (assumed here), or
  consumes them from maston. The first changes nothing in Verne.
- **What counts as a theorem worth a page.** Everything public is indexed. Curation, such as "the lemma for X", may be worth more than count.
- **Toolchain pins.** Each package names one Rattle commit, and proofs can break on the next. Whether a dependent on another commit
  should be refused or warned is open; the prototype warns.

## Risks

| Risk | What answers it |
|---|---|
| Proving is slow for users | A shared proof cache is possible, but trusting it means trusting whoever filled it. Default off. |
| A misleading contract gets a green badge | The page puts contracts and specs first, and the badge says what was checked, not that it is right |
| Rattle changes under it | maston touches only public rules (`rattle_library`, `rattle_binary`, `rattle_test`) |
| Dependency confusion with Bazel's central registry | Every maston module has a dot after its scope, and maston's registry is listed first |
