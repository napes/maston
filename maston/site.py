"""The site as plain files, for a host such as GitHub Pages: Bazel's protocol, the API, the pages, and a search that runs in the browser.

The pages are the server's own, with their links changed to where each page's file is. An item has no page of its own: it is
a place on its module's page.
"""

from __future__ import annotations

import json
import multiprocessing
import re
import shutil
from collections import defaultdict
from html import escape, unescape
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from . import render
from .db import Database
from .manifest import module_name
from .server import HERE, KINDS, MOST_ITEMS, create_app

SHARDS = 2048  # files of the search's symbols
BLOCK = 128  # items in one file of the search's results
_LINK = re.compile(r'\b(href|action|src)="(/[^"]*)"')


def shard(word: str) -> int:
    """FNV-1a, as site.js has it."""
    at = 0x811C9DC5
    for byte in word.encode():
        at = (at ^ byte) * 0x01000193 & 0xFFFFFFFF
    return at % SHARDS


class Places:
    """Where the page of each of the server's URLs is among the files."""

    def __init__(self, db: Database, prefix: str):
        self.prefix, self.big = prefix, {}
        for row in db.db.execute("SELECT package, version, SUM(exported) AS items FROM items GROUP BY package, version"):
            self.big[row["package"], row["version"]] = (row["items"] or 0) > MOST_ITEMS

    def of(self, url: str) -> str:
        parts = urlsplit(url)
        path, query = parts.path.strip("/"), {k: v[0] for k, v in parse_qs(parts.query).items()}
        fragment = f"#{parts.fragment}" if parts.fragment else ""
        steps = path.split("/")
        if steps[0] == "static":
            return f"{self.prefix}/{path}"
        if steps[0] == "p" and len(steps) >= 4:
            package, version = "/".join(steps[1:3]), steps[3]
            here = f"{self.prefix}/p/{package}/{version}/"
            is_big = self.big.get((package, version), False)
            if steps[4:] == ["item"]:
                module, name = query["module"], query["name"]
                return f"{here}promises/{quote(module)}/#{quote(name)}" if is_big else f"{here}promises/#{quote(f'{module}.{name}')}"
            view, module = query.get("view", "readme"), query.get("module", "")
            return here + ("" if view == "readme" else f"{view}/") + (f"{quote(module)}/" if module else "") + fragment
        return f"{self.prefix}/{path}/".replace("//", "/") + (f"?{parts.query}" if parts.query else "") + fragment

    def page(self, html: str) -> str:
        return _LINK.sub(lambda m: f'{m[1]}="{escape(self.of(unescape(m[2])))}"', html)


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)


# The pages of a big package's modules. There are thousands, so each is made from one query, by several processes.

_state: dict = {}


def _module_page(module: str) -> int:
    s = _state
    links = _Targets(s["names"], module)
    out = []
    for it in s["db"].items(s["package"], s["version"], module=module):
        out.append(f'<article class="item" id="{escape(it["name"])}"><div class="line"><span class="title"><a href="#{quote(it["name"])}">{escape(it["name"])}</a></span>'
                   f'<span class="kind">{it["kind"]}</span></div><p class="st">{_statement(it["statement"], links, it["name"])}</p>')
        for word, label, text in json.loads(it["clauses"]):
            out.append(f'<p class="st"><b>{escape(word)}{" " + escape(label) if label else ""}</b> {_statement(text, links, it["name"])}</p>')
        if it["doc"]:
            out.append(f'<p class="quiet small">{render.comment(it["doc"])}</p>')
        if it["source"] and it["kind"] != "function" and s["proofs"]:
            out.append(f'<details class="small"><summary>{"Proof" if it["kind"] == "theorem" else "Definition"}</summary><pre>{render.code(it["source"], it["file"])}</pre></details>')
        out.append("</article>\n")
    html = s["frame"].replace("@TITLE@", escape(module)).replace("@ITEMS@", '<noscript><p class="quiet">The links in these statements need JavaScript.</p></noscript>' + "".join(out) + f'<script type="application/json" id="targets">{links.table()}</script>')
    write(s["out"] / module / "index.html", html)
    return len(html.encode())


class _Targets:
    """The items that one module's page links to. Mathlib's links are most of its pages' size, so a page has each address once, at
    its end, and each link has only its number there. site.js puts them together."""

    def __init__(self, names: dict[str, str], module: str):
        self.names, self.module, self.found = names, module, {}

    def get(self, name, default=None):
        return self.found.setdefault(name, len(self.found)) if name in self.names else default

    def table(self) -> str:
        """[[module, name], …], with "" for this page's own module, and 0 for the one before."""
        rows, last = [], None
        for name in self.found:
            module = self.names[name]
            rows.append([0 if module == last else "" if module == self.module else module, name])
            last = module
        return json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _statement(text: str, links: _Targets, own: str) -> str:
    return re.sub(r'<a href="(\d+)">', r"<a data-to=\1>", render.statement(text, links, own))


def _start(data: Path, state: dict) -> None:
    _state.update(state, db=Database(data))


def module_pages(db: Database, data: Path, out: Path, frame: str, package: str, version: str, proofs: bool, jobs: int) -> int:
    rows = db.db.execute("SELECT name, module FROM items WHERE package = ? AND version = ? AND exported ORDER BY file, line", (package, version))
    names = {r["name"]: r["module"] for r in rows}
    state = {"out": out, "frame": frame, "package": package, "version": version, "names": names, "proofs": proofs}
    modules = [r["module"] for r in db.modules(package, version)]
    with multiprocessing.get_context("fork").Pool(jobs, _start, (data, state)) as pool:
        return sum(pool.imap_unordered(_module_page, modules, 16))


# The search. Items are numbered in the order that results have, so whatever is found first is shown first.


def search_files(db: Database, out: Path) -> dict:
    kinds = {k: n for n, k in enumerate(KINDS)}
    rows = db.db.execute("SELECT i.id, i.kind, i.name, i.size, i.package FROM items i JOIN packages p ON p.name = i.package AND p.latest = i.version WHERE exported").fetchall()
    rows.sort(key=lambda r: (kinds[r["kind"]], r["size"], r["name"], r["id"]))
    number = {r["id"]: n for n, r in enumerate(rows)}
    packages = sorted({r["package"] for r in rows})
    index = {p: n for n, p in enumerate(packages)}
    ends, runs = {}, []
    for n, r in enumerate(rows):
        ends[r["kind"]] = n + 1
        if runs and runs[-1][0] == index[r["package"]]:
            runs[-1][1] += 1
        else:
            runs.append([index[r["package"]], 1])

    shards: list[dict] = [{"s": {}, "n": {}} for _ in range(SHARDS)]
    names = defaultdict(list)
    for n, r in enumerate(rows):
        names[r["name"]].append(n)
    for name, found in names.items():
        shards[shard(name)]["n"][name] = found

    def put(symbol: str, found: list[tuple[int, int]]) -> None:
        found.sort()
        text, last = [], 0
        for n, count in found:
            text.append(f"{n - last}x{count}" if count > 1 else str(n - last))
            last = n
        shards[shard(symbol)]["s"][symbol] = " ".join(text)

    symbol, found = None, []
    for word, item, count in db.db.execute("SELECT symbol, item, count FROM symbols ORDER BY symbol"):
        if word != symbol:
            if found:
                put(symbol, found)
            symbol, found = word, []
        if item in number:
            found.append((number[item], count))
    if found:
        put(symbol, found)
    dumps = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    for n, one in enumerate(shards):
        write(out / "s" / f"{n}.json", dumps(one))

    block: list = []
    for n, r in enumerate(rows):
        it = db.db.execute("SELECT * FROM items WHERE id = ?", (r["id"],)).fetchone()
        doc = it["doc"] if len(it["doc"]) <= 220 else it["doc"][:217] + "..."
        block.append([it["kind"], it["name"], it["module"], index[it["package"]], it["version"], it["statement"], json.loads(it["clauses"]), doc])
        if len(block) == BLOCK or n == len(rows) - 1:
            write(out / "i" / f"{n // BLOCK}.json", dumps(block))
            block = []
    return {"packages": packages, "ends": ends, "runs": runs, "block": BLOCK, "shards": SHARDS, "items": len(rows)}


def build(data: Path, out: Path, base_url: str, jobs: int = 4, say=print) -> None:
    """Writes the whole site to `out`, a folder that doesn't exist or that this made before."""
    from starlette.testclient import TestClient

    if out.exists():
        if not (out / ".nojekyll").is_file():
            raise ValueError(f"{out} exists, and isn't a site that this made")
        shutil.rmtree(out)
    base_url = base_url.rstrip("/")
    prefix = urlsplit(base_url).path
    db, places = Database(data), Places(Database(data), prefix)
    client = TestClient(create_app(data, base_url, static=True), base_url="http://site")

    def page(url: str, at: str = "") -> str:
        answer = client.get(url)
        if answer.status_code != 200:
            raise ValueError(f"{url} answers {answer.status_code}")
        html = places.page(answer.text)
        target = (at or places.of(url).split("?")[0]).removeprefix(prefix).strip("/")
        write(out / target / "index.html", html)
        return html

    write(out / ".nojekyll", "")
    shutil.copytree(HERE / "static", out / "static")
    write(out / "404.html", places.page(client.get("/no-such-page").text))
    for url in ("/", "/packages", "/theorems", "/guide"):
        page(url)
    say("packages")
    write(out / "api/v1/packages.json", client.get("/api/v1/packages").content)
    write(out / "bazel/bazel_registry.json", client.get("/bazel/bazel_registry.json").content)
    rows = db.db.execute("SELECT * FROM packages ORDER BY name").fetchall()
    for scope in sorted({r["scope"] for r in rows if r["name"] != "maston/rules"}):
        page(f"/p/{scope}")
    for row in rows:
        name, module = row["name"], module_name(row["name"])
        write(out / "api/v1/packages" / name, client.get(f"/api/v1/packages/{name}").content)
        page(f"/p/{name}")
        for one in db.versions(name):
            version = one["version"]
            here = f"/p/{name}/{version}"
            for view in ("readme", "dependencies", "versions", "promises"):
                page(f"{here}?view={view}")
            if places.big.get((name, version)):
                frame = client.get(f"{here}?view=promises&module=@").text
                size = module_pages(db, data, out / here.strip("/") / "promises", places.page(frame), name, version, name != "antt/mathlib", jobs)
                say(f"{name}: {size / 1e6:,.0f} MB of module pages")
            if not row["builtin"]:
                for file in ("MODULE.bazel", "source.json"):
                    write(out / f"bazel/modules/{module}/{version}/{file}", client.get(f"/bazel/modules/{module}/{version}/{file}").content)
                target = out / f"dl/{module}/{version}.tar.gz"
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(db.archive_path(name, version), target)
        if not row["builtin"]:
            write(out / f"bazel/modules/{module}/metadata.json", client.get(f"/bazel/modules/{module}/metadata.json").content)
    say("search")
    write(out / "search/about.json", json.dumps(search_files(db, out / "search"), separators=(",", ":")))
