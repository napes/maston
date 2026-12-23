"""The registry's server: Bazel's protocol, the API, and the site."""

from __future__ import annotations

import json
import math
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from . import archive as archives
from . import render
from .db import Database, Refused, kind_of, verdict
from .index import Item, index_antt_library, index_package
from .manifest import library_name, package_name

HERE = Path(__file__).parent
MOST_UPLOAD = 200 * 1024 * 1024
KINDS = ("theorem", "function", "definition", "type", "axiom", "ruleset")

VERDICTS = {
    "proved": "Linked into a verified program, with no axioms and no unproved modules.",
    "conditional": "Linked into a verified program, but it rests on what is listed here.",
    "pending": "Published, and not checked by Maston yet. Your own build still proves it.",
    "failed": "Its proofs or its tests didn't pass when Maston checked it.",
}
THEORY_VERDICTS = {
    "proved": "AnTT accepts it and everything below it, with no axioms and no holes.",
    "conditional": "AnTT accepts it, but it rests on the axioms listed here.",
    "pending": "Published, and not checked by Maston yet. Your own build still checks it.",
    "failed": "AnTT didn't accept it when Maston checked it.",
}


def lines_in(files: dict[str, bytes], folder: str) -> int:
    return sum(data.count(b"\n") for name, data in files.items() if name.startswith(folder + "/"))


# The most that one page shows. A package with more has a page for each module.
MOST_ITEMS = 1000


def item_url(item) -> str:
    query = urlencode({"module": item["module"], "name": item["name"]})
    return f"/p/{item['package']}/{item['version']}/item?{query}"


class Links(dict):
    """The page of each item of a version, by name. It asks the database only for names that a statement has."""

    def __init__(self, db, package: str, version: str):
        super().__init__()
        self.of = (db, package, version)

    def get(self, name, default=None):
        if name not in self:
            db, package, version = self.of
            item = db.named(package, version, name)
            self[name] = item_url(item) if item else None
        return self[name] or default


def ago(seconds: float) -> str:
    passed = time.time() - seconds
    for size, name in ((86400 * 365, "year"), (86400 * 30, "month"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if passed >= size:
            n = int(passed // size)
            return f"{n} {name}{'' if n == 1 else 's'} ago"
    return "just now"


def day(seconds: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


NO_RECORD = {"steps": {}, "axioms": [], "unproved_modules": [], "resolved": {}, "rattle": "", "started": "", "seconds": 0,
             "contracts_sha256": "", "interface_sha256": "", "log_tail": "", "extensions": []}


def record_of(row) -> dict | None:
    """A version's record, with a value for each field that the pages read. Verifiers of other ages may leave some out."""
    return NO_RECORD | json.loads(row["record"]) if row["record"] else None


def diamond(state: str, size: int = 14) -> render.Markup:
    """The verdict's mark: filled if proved, half filled if conditional, hollow if pending, crossed if failed."""
    inner = {"proved": '<path class="in" d="M10 5 15 10 10 15 5 10Z"/>', "conditional": '<path class="in" d="M10 5 15 10 5 10Z"/>',
             "failed": '<path class="x" d="M7 7l6 6M13 7l-6 6"/>'}.get(state, "")
    return render.Markup(f'<svg class="dia {state}" width="{size}" height="{size}" viewBox="0 0 20 20" role="img" aria-label="{state}">'
                         f'<path class="out" d="M10 1 19 10 10 19 1 10Z"/>{inner}</svg>')


def examine(manifest: archives.Manifest, files: dict[str, bytes]) -> tuple[dict, list[Item]]:
    """What an unpacked package holds: its line and item counts, and its items."""
    with tempfile.TemporaryDirectory() as folder:
        for name, data in files.items():
            path = Path(folder, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if manifest.kind == "theory":
            items = index_antt_library(Path(folder, "src"), manifest.library_name, Path(folder))
        else:
            items = index_package(Path(folder), manifest.crate)
    stats = {f"{name}_lines": lines_in(files, folder) for name, folder in (("code", "src"), ("spec", "specs"), ("lemma", "lemmas"), ("proof", "proofs"))}
    for kind in KINDS:
        stats[kind] = sum(1 for it in items if it.kind == kind and it.exported)
    stats["contracts"] = sum(1 for it in items if it.kind == "function" and it.clauses)
    return stats, items


def ingest(db: Database, data: bytes, user) -> tuple[archives.Manifest, bool]:
    """Checks an archive, indexes it and adds it."""
    manifest, files = archives.read(data)
    stats, items = examine(manifest, files)
    readme = files.get("README.md", b"").decode(errors="replace")
    return manifest, db.publish(manifest, data, archives.integrity(data), readme, stats, items, user)


def reindex(db: Database) -> int:
    """Indexes every published archive again. The toolchain's libraries have none: `maston index-toolchain` does those."""
    rows = db.db.execute("SELECT v.package, v.version FROM versions v JOIN packages p ON p.name = v.package WHERE NOT builtin").fetchall()
    for name, version in rows:
        manifest, files = archives.read(db.archive_path(name, version).read_bytes())
        db.replace_items(name, version, *examine(manifest, files))
    return len(rows)


def create_app(data: Path, base_url: str, others: list[str] = (), static: bool = False) -> FastAPI:
    """The site. A page or a file's URL names the address that the reader came by, if it is one of ours. With `static`, its pages
    are for site.py, which writes them to files."""
    app = FastAPI(title="Maston", docs_url="/api/docs", redoc_url=None)
    db = Database(data)
    known = {urlsplit(url).netloc: url.rstrip("/") for url in [*others, base_url]}
    canonical = base_url.rstrip("/")

    def base_for(request: Request) -> str:
        return known.get(request.headers.get("host", ""), canonical)

    app.state.db = db
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.globals |= {"diamond": diamond, "item_url": item_url, "ago": day if static else ago, "static": static, "VERDICTS": VERDICTS, "THEORY_VERDICTS": THEORY_VERDICTS, "KINDS": KINDS, "code": render.code}
    env.filters |= {"n": lambda n: f"{n:,}", "fromjson": json.loads, "comment": render.comment}

    def page(name: str, status: int = 200, **context) -> HTMLResponse:
        response = HTMLResponse(env.get_template(name).render(**({"q": "", "tab": "", "title": "Maston"} | context)), status_code=status)
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
        return response

    def is_api(request: Request) -> bool:
        return request.url.path.startswith(("/api", "/bazel", "/dl"))

    @app.exception_handler(Refused)
    async def refused(request: Request, error: Refused):
        if is_api(request):
            return JSONResponse({"error": str(error)}, error.status)
        return page("missing.html", error.status, message=str(error), title="Not found")

    @app.exception_handler(archives.ArchiveError)
    async def bad_archive(request: Request, error: archives.ArchiveError):
        return JSONResponse({"error": str(error)}, 422)

    @app.exception_handler(404)
    async def missing(request: Request, error):
        if is_api(request):
            return JSONResponse({"error": "not found"}, 404)
        return page("missing.html", 404, message="There is no such page.", title="Not found")

    def signed_in(request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        user = db.user_of(token.strip()) if scheme.lower() == "bearer" else None
        if not user:
            raise Refused(401, "this needs a token, as `Authorization: Bearer TOKEN`")
        return user

    def found(name: str, version: str = ""):
        package = db.package(name)
        row = package and db.version(name, version or package["latest"])
        if not row:
            raise Refused(404, f"There is no {name} {version}".strip() + ".")
        return package, row

    # What Bazel reads

    @app.get("/bazel/bazel_registry.json")
    def bazel_registry():
        return {}

    @app.get("/bazel/modules/{module}/metadata.json")
    def metadata(module: str):
        package, _ = found(package_name(module))
        if package["builtin"]:
            raise Refused(404, f"{module} comes with the toolchain")
        rows = db.versions(package["name"])[::-1]
        return {"versions": [r["version"] for r in rows], "yanked_versions": {r["version"]: r["yanked"] for r in rows if r["yanked"]}}

    @app.get("/bazel/modules/{module}/{version}/MODULE.bazel")
    def module_file(module: str, version: str):
        package, row = found(package_name(module), version)
        if package["builtin"]:
            raise Refused(404, f"{module} comes with the toolchain")
        return PlainTextResponse(row["module_bazel"])

    @app.get("/bazel/modules/{module}/{version}/source.json")
    def source(module: str, version: str, request: Request):
        _, row = found(package_name(module), version)
        return {"url": f"{base_for(request)}/dl/{module}/{version}.tar.gz", "integrity": row["integrity"]}

    @app.get("/dl/{module}/{file}")
    def download(module: str, file: str):
        name, version = package_name(module), file.removesuffix(".tar.gz")
        package, _ = found(name, version)
        if package["builtin"]:
            raise Refused(404, f"{module} comes with the toolchain")
        db.count_download(name, version)
        return FileResponse(db.archive_path(name, version), media_type="application/gzip", filename=f"{module}-{version}.tar.gz")

    # The API

    def brief(row: dict) -> dict:
        return {"name": row["name"], "kind": row["manifest"]["kind"], "version": row["version"], "description": row["manifest"]["description"], "verdict": row["verdict"],
                "theorems": row["theorems"], "dependents": row["dependents"], "downloads": row["total_downloads"], "builtin": bool(row["builtin"])}

    def shown(item, base: str) -> dict:
        keys = ("kind", "name", "module", "statement", "doc", "package", "version", "file", "line")
        return {k: item[k] for k in keys} | {"clauses": json.loads(item["clauses"]), "url": base + item_url(item)}

    @app.get("/api/v1/packages")
    def api_packages(q: str = "", scope: str = ""):
        return {"packages": [brief(r) for r in db.packages(q, scope)]}

    @app.get("/api/v1/packages/{scope}/{crate}")
    def api_package(scope: str, crate: str):
        package, _ = found(f"{scope}/{crate}")
        versions = []
        for row in db.versions(package["name"]):
            manifest = json.loads(row["manifest"])
            versions.append({
                "version": row["version"], "kind": manifest["kind"], "theories": manifest["theories"], "rules": manifest["rules"], "archive_sha256": row["archive_sha256"], "verdict": verdict(row), "yanked": row["yanked"],
                "published": row["published"], "publisher": row["publisher"], "rattle": manifest["rattle"], "dependencies": manifest["dependencies"],
                "test_dependencies": manifest["test_dependencies"], "stats": json.loads(row["stats"]), "record": json.loads(row["record"] or "null"),
            })
        kind = kind_of(db.version(package["name"], package["latest"]))
        return {"name": package["name"], "kind": kind, "latest": package["latest"], "builtin": bool(package["builtin"]), "versions": versions}

    @app.get("/api/v1/theorems")
    def api_theorems(request: Request, q: str, kind: str = "", package: str = "", limit: int = 50):
        items, total = db.search_items(q, kind, package, max(1, min(limit, 200)))
        return {"total": total, "items": [shown(it, base_for(request)) for it in items]}

    async def body(request: Request, most: int) -> bytes:
        parts, size = [], 0
        async for part in request.stream():
            size += len(part)
            if size > most:
                raise Refused(413, f"the upload is over {most >> 20} MB")
            parts.append(part)
        return b"".join(parts)

    @app.post("/api/v1/publish")
    async def publish(request: Request):
        user = signed_in(request)
        manifest, new = ingest(db, await body(request, MOST_UPLOAD), user)
        url = f"{base_for(request)}/p/{manifest.name}/{manifest.version}"
        return JSONResponse({"name": manifest.name, "version": manifest.version, "new": new, "url": url}, 201 if new else 200)

    async def json_body(request: Request) -> dict:
        try:
            value = json.loads(await body(request, 1024 * 1024))
        except ValueError:
            raise Refused(400, "the body isn't JSON") from None
        if not isinstance(value, dict):
            raise Refused(400, "the body isn't a JSON object")
        return value

    @app.post("/api/v1/packages/{scope}/{crate}/{version}/record")
    async def record(scope: str, crate: str, version: str, request: Request):
        user = signed_in(request)
        if not (user["verifier"] or user["admin"]):
            raise Refused(403, "only a verifier can post a record")
        db.add_record(f"{scope}/{crate}", version, await json_body(request))
        return {"ok": True}

    @app.post("/api/v1/packages/{scope}/{crate}/{version}/yank")
    async def yank(scope: str, crate: str, version: str, request: Request):
        user = signed_in(request)
        db.yank(f"{scope}/{crate}", version, str((await json_body(request)).get("reason", "")), user)
        return {"ok": True}

    # The site

    @app.get("/")
    def home():
        packages = [p for p in db.packages() if not p["builtin"]]
        recent = sorted(packages, key=lambda p: -p["published"])[:6]
        largest = max([p["theorems"] for p in packages], default=0)
        band = [(p, round(16 + 24 * math.sqrt(p["theorems"] / largest)) if largest else 16) for p in sorted(packages, key=lambda p: p["name"])]
        return page("home.html", totals=db.totals(), recent=recent, band=band, relied=packages[:6])

    @app.get("/packages")
    def packages(q: str = "", scope: str = "", kind: str = ""):
        kind = kind if kind in ("library", "theory") else ""
        return page("packages.html", packages=db.packages(q, scope, kind), q=q, scope=scope, kind=kind, tab="packages", title="Packages")

    @app.get("/p/{scope}")
    def scope_page(scope: str):
        rows = db.packages("", scope)
        if not rows:
            raise Refused(404, f"There are no packages to list in the namespace {scope}.")
        return page("packages.html", packages=rows, scope=scope, tab="packages", title=scope)

    @app.get("/theorems")
    def theorems(q: str = "", kind: str = "", package: str = ""):
        items, total = db.search_items(q, kind if kind in KINDS else "", package, 60)
        return page("theorems.html", items=items, total=total, q=q, kind=kind, package=package, tab="theorems", title="Theorems", big=[r["package"] for r in db.db.execute("SELECT package FROM items GROUP BY package, version HAVING SUM(exported) > ?", (MOST_ITEMS,))] if static else [])

    @app.get("/p/{scope}/{crate}")
    @app.get("/p/{scope}/{crate}/{version}")
    def package_page(scope: str, crate: str, version: str = "", view: str = "readme", module: str = ""):
        package, row = found(f"{scope}/{crate}", version)
        name, version = package["name"], row["version"]
        links, contents = Links(db, name, version), []
        modules: dict[str, list] = {}
        if view == "promises":
            # A page of all that Mathlib has would be hundreds of megabytes.
            contents = db.modules(name, version)
            if sum(it["items"] for it in contents) <= MOST_ITEMS:
                contents = []
            elif module and not (static and module == "@") and module not in {it["module"] for it in contents}:
                raise Refused(404, f"{name} {version} exports nothing from {module}.")
            if module or not contents:
                for it in db.items(name, version, module=module):
                    modules.setdefault(it["module"], []).append(it)
        resolved = []
        for below, at in db.resolve(name, version).items():
            other = db.version(below, at)
            resolved.append({"name": below, "version": at, "verdict": verdict(other) if other else "pending"})
        return page(
            "package.html", package=package, row=row, manifest=json.loads(row["manifest"]), stats=json.loads(row["stats"]), verdict=verdict(row),
            record=record_of(row), record_of=record_of, versions=[(v, verdict(v)) for v in db.versions(name)], modules=modules, contents=contents, module=module, resolved=resolved,
            needs=db.needs(name, version), dependents=db.dependents(name), readme=render.readme(row["readme"]), view=view, clauses=json.loads,
            statement=lambda text, own="": render.statement(text, links, own), title=name, module_id=name.replace("/", "."), tab="packages",
            library=library_name(name),
        )

    @app.get("/p/{scope}/{crate}/{version}/item")
    def item_page(scope: str, crate: str, version: str, module: str, name: str):
        package, row = found(f"{scope}/{crate}", version)
        item = db.item(package["name"], row["version"], module, name)
        if not item:
            raise Refused(404, f"{package['name']} {version} has no {module}.{name}.")
        links = Links(db, package["name"], row["version"])
        return page("item.html", package=package, row=row, item=item, clauses=json.loads(item["clauses"]), verdict=verdict(row), used=db.users_of(item),
                    statement=lambda text, own="": render.statement(text, links, own), title=name, module_id=package["name"].replace("/", "."), tab="theorems",
                    quote=quote, kind=kind_of(row))

    @app.get("/guide")
    def guide(request: Request):
        return page("guide.html", base_url=base_for(request), title="Guide", tab="guide")

    return app
