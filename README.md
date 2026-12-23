# Maston

![J.-T. Maston, with a net, chases three laughing zeros over the Arctic ice](maston/static/zeros.svg)

A registry for Rattle crates and AnTT libraries, and a search engine for the theorems in them. A prototype, not an official
part of Rattle.

## The name, and three zeros

J.-T. Maston is the secretary of the Gun Club in Jules Verne's *From the Earth to the Moon*, and its great calculator. In a later
novel, *Sans dessus dessous* (1889; in English, *The Purchase of the North Pole*), the club plans to fire a cannon so large that its
recoil shifts the Earth's axis and thaws the Arctic, and Maston works out the shot alone at his blackboard.

He has just written the Earth's circumference, 40,000,000 metres, when lightning comes down the telephone line and knocks over both him
and the board. The number is smudged, so he starts to write it again. He has got as far as 40,000 when the telephone rings a second time.
He answers it, goes back to work, and never adds the last three zeros.

An official commission then studies his formulas, and finds them so precise that it doesn't doubt them. The world panics, the cannon
fires, and the pole moves by three microns. Three zeros lost at the start had become twelve in the result.

His reasoning was sound, and it was even reviewed. What nobody looked at again was the number that it started from. So a package here
shows what is proved, by which toolchain, and what it assumes, and whoever uses it proves it again.

(The details are from chapters VI, XI and XX of the [French text](https://fr.wikisource.org/wiki/Sans_dessus_dessous).)

## Where to start

- [docs/PLAN.md](docs/PLAN.md): what it is for, the decisions, and the stages.
- [docs/FORMATS.md](docs/FORMATS.md): the manifest, the archive, the records and the API.

## What is here, and what is in Verne

This repository has the registry's server, its database, the theorem index and the website. Everything about making,
publishing, using and proving packages is in Verne's repository: `tools/typescript/src/packages.ts`, with
`docs/PACKAGING.md`. It is on the branch `packaging` until that is merged. The commands `maston pack`, `publish`, `add`, `new`,
`sync` and `verify` run it, from the checkout that `$VERNE` names, or `../verne`, and need Bun.

`maston/manifest.py` and `maston/archive.py` check uploads, so they write a package's Bazel files again and compare. A test
reads what Verne's tool packs, so that the two keep to one format.

## Try it

```sh
uv run maston serve --data data                       # http://127.0.0.1:8737, on this machine only
uv run maston token me --admin --verifier --data data # prints a token, for $MASTON_TOKEN
uv run maston index-toolchain --data data             # makes AnTT's and Rattle's own libraries searchable
uv run maston publish --workspace $VERNE/maston-workspace.toml
uv run maston verify --all --parallel 4 --jobs 4 --cpus 16-31
```

## Keep it up to date

```sh
git -C $VERNE fetch
uv run maston update --dry-run                     # what changed on Verne's main since the last time
uv run maston update --cpus 16-31                  # publishes that, and proves it
```

`update` reads a commit, not the checkout, and compiles nothing to see what changed. It packs each crate and compares it with its latest
version. If everything that others could rely on is still there, word for word, the new version is a compatible one, and otherwise a
breaking one, which its dependents then follow. The verifier proves only the new versions, and takes the rest from its cache. Moving to
another Rattle is the exception: everything is proved again.

## As plain files

```sh
uv run maston site OUT --data data --base-url https://USER.github.io/maston
```

This writes the whole site to a folder, for a host such as GitHub Pages: Bazel's protocol, the API, the pages, and a search that runs in the
browser. With all of Mathlib it is about 625 MB in 16,650 files, and takes a minute. Pages allows 1 GB. Nothing can be published to it:
publish here, and write it again.

```sh
tools/publish_site.sh                              # writes it and puts it on https://napes.github.io/maston
```

The script leaves the files on the release `site`, and starts the workflow that hands them to Pages.

## Every night

```sh
tools/install_nightly.sh                           # the registry as a service, and a timer for the nightly run
systemctl --user start maston-nightly              # a run now
journalctl --user -u maston-nightly -n 50          # what the last run did
```

`maston nightly` fetches Verne's main into a clone of its own, publishes the packages that changed, proves them, and puts the site up again.
With nothing new it ends in seconds. If a proof fails, the public site stays as it is, the unit shows as failed, and the next night tries it
again, since the network or the disk can have been the reason. When Verne moves to
another Rattle it stops and says so, since everything has to be proved again: do that by hand.

## If the data is lost

```sh
uv run maston restore --data data                  # from the public site: every archive with its record, nothing proved again
(umask 077; uv run maston token me --admin --verifier --data data > data/token)
uv run maston index-toolchain --data data          # AnTT's and Rattle's own libraries, from a Rattle checkout
```

The database isn't in this repository. The public site holds all that is needed to make it again, up to the last time it was put up.

## From another computer

Forward the port and open the same address:

```sh
ssh -N -L 8737:127.0.0.1:8737 USER@THIS-MACHINE
```

Then, in another Bazel module that uses Rattle, `maston theorem reverse ++` and `maston add verne/nat`.

## How it works

Maston serves Bazel's own registry protocol, so Bazel does the resolving, fetching and hash checking, and
nothing in Rattle has to change. Packages are named `scope/crate`. A package has no build files of its own: Maston writes them
from its manifest. The one exception is `maston/rules`, which holds the Bazel rules that build the rest. The verifier builds each version in a clean workspace, links it into a small program, and
posts what it found. Whoever uses a package proves it again in their own build.

## What isn't safe yet

The verifier runs the package's tests on this machine, with only Bazel's sandbox around them. Don't point it at packages from people
you don't know, and don't put the server on a public address: it has no rate limits, accounts or HTTPS.

## Working on it

```sh
uv run --group dev python -m pytest
uv run ruff check maston tests
```

## License

[MIT](LICENSE). The two fonts in `maston/static` are under the SIL Open Font License, in the files beside them. Each published package
keeps its own license, which its page names.
