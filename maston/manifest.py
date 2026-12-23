"""The manifest, maston.toml: reading it, checking it, and writing the files that it stands for (docs/FORMATS.md)."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field

# A scope has no `_`, so that a library name, SCOPE_CRATE, splits one way only.
NAME = re.compile(r"^[a-z][a-z0-9]*/[a-z][a-z0-9_]*$")
VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$", re.ASCII)
COMMIT = re.compile(r"^[0-9a-f]{40}$")
RESERVED_SCOPES = {"rattle", "antt", "maston", "std", "core", "bazel", "rules", "boost", "reals", "native", "text", "collections", "seplogic", "prim"}
KINDS = ("library", "theory", "rules")
RULES = "maston/rules"  # the one package of kind rules

# AnTT's own libraries that a theory may mount, in the order that they are written, each with its folder in AnTT's.
ANTT = {
    "std": "lib",
    "native": "lib/native",
    "text": "lib/native-text",
    "collections": "port/collections",
    "seplogic": "port/seplogic",
    "reals": "lib/reals",
    "reals_classical": "lib/reals-classical",
}

# The attributes of rattle_library that a package may set, with what each has to be. The rest either name files or
# labels, which maston writes itself, or would weaken a build (`proved`).
BUILD_KEYS = {
    "const_eval": bool,
    "needs_type_depth": int,
    "large": bool,
    "proof_megabytes": int,
    "sliced": bool,
    "threads": int,
    "unproved": list,
    "unproved_tests": list,
    "axioms": list,
}
SAFE_STRING = re.compile(r"^[A-Za-z0-9_.:*-]+$")


class ManifestError(ValueError):
    pass


def module_name(package: str) -> str:
    """`verne/nat` as a Bazel module: `verne.nat`."""
    return package.replace("/", ".")


def package_name(module: str) -> str:
    return module.replace(".", "/", 1)


def crate_name(package: str) -> str:
    return package.split("/")[1]


def library_name(package: str) -> str:
    """What AnTT texts call a theory: `acme/six` is `acme_six`, and `antt/solver`, one of AnTT's own, is `solver`."""
    scope, crate = package.split("/")
    return crate if scope == "antt" else f"{scope}_{crate}"


def version_key(version: str) -> tuple:
    """Orders versions as Bazel and SemVer do: a prerelease comes before its release."""
    m = VERSION.fullmatch(version)
    if not m:
        raise ManifestError(f"{version!r} isn't a version like 1.2.3")
    pre = m.group(4)
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return (int(m[1]), int(m[2]), int(m[3]), pre is None, parts)


@dataclass
class Manifest:
    name: str
    version: str
    description: str
    license: str
    rattle: str
    repository: str = ""
    keywords: list[str] = field(default_factory=list)
    kind: str = "library"
    std: bool = True
    dependencies: dict[str, str] = field(default_factory=dict)
    test_dependencies: dict[str, str] = field(default_factory=dict)
    build: dict = field(default_factory=dict)
    rules: str = ""
    antt: list[str] = field(default_factory=list)
    theories: dict[str, str] = field(default_factory=dict)

    @property
    def library_name(self) -> str:
        return library_name(self.name)

    @property
    def crate(self) -> str:
        return crate_name(self.name)

    @property
    def module(self) -> str:
        return module_name(self.name)

    @property
    def scope(self) -> str:
        return self.name.split("/")[0]

    def check(self) -> Manifest:
        def need(ok, message):
            if not ok:
                raise ManifestError(message)

        need(NAME.fullmatch(self.name), f"the name {self.name!r} isn't SCOPE/CRATE in lowercase and digits, with `_` only in CRATE")
        version_key(self.version)
        need(self.description.strip(), "the package needs a description")
        need(len(self.description) <= 300, "the description is over 300 characters")
        need(self.license.strip(), "the package needs a license")
        need(self.kind in KINDS, f"package.kind is library, theory or rules, not {self.kind!r}")
        need((self.kind == "rules") == (self.name == RULES), f"the kind `rules` is for the package {RULES}, and that package has no other kind")
        need(COMMIT.fullmatch(self.rattle), "toolchain.rattle has to be a full commit of the Rattle repository")
        if self.kind == "rules":
            need(not self.rules, "the rules package doesn't name a version of itself in toolchain.rules")
        else:
            need(self.rules, f"toolchain.rules has to name the version of {RULES}")
            version_key(self.rules)
        if self.kind == "theory":
            need(all(a in ANTT for a in self.antt), f"toolchain.antt may hold only {' '.join(ANTT)}")
            need(len(set(self.antt)) == len(self.antt), "toolchain.antt names a library twice")
            self.antt = [a for a in ANTT if a in self.antt]
        else:
            need(not self.antt, "only a theory has toolchain.antt")
        need(not self.repository or self.repository.startswith("https://"), "the repository has to be an https URL")
        need(len(self.keywords) <= 8, "at most 8 keywords")
        need(all(isinstance(k, str) and re.fullmatch(r"[a-z0-9-]{1,24}", k) for k in self.keywords), "a keyword has lowercase letters, digits and `-`")
        if self.kind != "library":
            need(not self.dependencies and not self.test_dependencies, "only a crate depends on crates")
        crates = {self.crate: self.name}
        for name, version in [*self.dependencies.items(), *self.test_dependencies.items()]:
            need(NAME.fullmatch(name), f"the dependency {name!r} isn't SCOPE/CRATE")
            version_key(version)
            need(name != self.name, f"{name} can't depend on itself")
            other = crates.setdefault(crate_name(name), name)
            need(self.has_id or other == name, f"{other} and {name} are both crates named `{crate_name(name)}`, which needs maston/rules 0.2.0")
        if self.kind == "rules":
            need(not self.theories and not self.build and self.std, "the rules package has no [theories] or [build]")
        if self.kind == "theory":
            need(set(self.build) <= {"axioms"} and self.std, "a theory's [build] takes only `axioms`")
        for name, version in self.theories.items():
            need(NAME.fullmatch(name), f"the theory {name!r} isn't SCOPE/CRATE")
            version_key(version)
            need(name != self.name, f"{name} can't depend on itself")
            need(name not in self.dependencies and name not in self.test_dependencies, f"{name} is in [theories] and among the crates")
        for key, value in self.build.items():
            need(key in BUILD_KEYS, f"[build] doesn't take `{key}`")
            need(type(value) is BUILD_KEYS[key], f"build.{key} has to be a {BUILD_KEYS[key].__name__}")
            if isinstance(value, list):
                need(all(isinstance(v, str) and SAFE_STRING.fullmatch(v) for v in value), f"build.{key} has a bad name in it")
        if self.kind == "theory":
            need(all("." in a for a in self.build.get("axioms", [])), "a theory's axiom is a full name, with a `.` in it")
        return self

    def to_toml(self) -> str:
        """The canonical maston.toml, which is what an archive holds."""

        def show(value):
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, int):
                return str(value)
            if isinstance(value, list):
                return "[" + ", ".join(show(v) for v in value) + "]"
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            escaped = re.sub(r"[\x00-\x1f\x7f]", lambda m: f"\\u{ord(m[0]):04x}", escaped)
            return f'"{escaped}"'

        lines = ["[package]"]
        for key in ("name", "version", "description", "license", "repository", "keywords"):
            if getattr(self, key):
                lines.append(f"{key} = {show(getattr(self, key))}")
        lines += [f"kind = {show(self.kind)}", "", "[toolchain]", f"rattle = {show(self.rattle)}"]
        if self.rules:
            lines.append(f"rules = {show(self.rules)}")
        if self.kind == "theory":
            lines.append(f"antt = {show(self.antt)}")
        for title, deps in (("dependencies", self.dependencies), ("test-dependencies", self.test_dependencies), ("theories", self.theories)):
            if deps:
                lines += ["", f"[{title}]"] + [f"{show(n)} = {show(v)}" for n, v in sorted(deps.items())]
        build = dict(sorted(self.build.items())) | ({} if self.std else {"std": False})
        if build:
            lines += ["", "[build]"] + [f"{k} = {show(v)}" for k, v in build.items()]
        return "\n".join(lines) + "\n"

    def module_bazel(self) -> str:
        """Test dependencies are ordinary ones here, since Rattle proves a crate's tests whenever it builds the crate."""
        lines = [f'module(name = "{self.module}", version = "{self.version}")', "", 'bazel_dep(name = "rattle")']
        if self.rules:
            lines.append(f'bazel_dep(name = "{module_name(RULES)}", version = "{self.rules}")')
        for name, version in sorted((self.dependencies | self.test_dependencies | self.theories).items()):
            lines.append(f'bazel_dep(name = "{module_name(name)}", version = "{version}")')
        return "\n".join(lines) + "\n"

    @property
    def has_id(self) -> bool:
        """Whether the crate has an identity apart from its name, which these rules give it (Rattle's `crate_id`)."""
        return self.kind == "library" and bool(self.rules) and version_key(self.rules) >= version_key("0.2.0")

    def build_bazel(self) -> str:
        if self.kind == "rules":
            return 'exports_files(["defs.bzl"])\n'

        def labels(deps):
            return [f"@{module_name(n)}//:{crate_name(n)}" for n in sorted(deps)]

        def show(value):
            if isinstance(value, list):
                return "[" + ", ".join(f'"{v}"' for v in value) + "]"
            return repr(value)

        rule = "rattle_library" if self.kind == "library" else "antt_theory"
        attributes = {"name": f'"{self.crate}"', "visibility": '["//visibility:public"]'}
        if self.has_id:
            attributes["crate_id"] = f'"{self.name.replace("/", "_")}"'
        if self.kind == "library":
            attributes["deps"] = show(labels(self.dependencies) + (["@rattle//library/std"] if self.std else []))
            if self.test_dependencies:
                attributes["test_deps"] = show(labels(self.test_dependencies))
        else:
            attributes |= {"library_name": f'"{self.library_name}"', "folder": f'"theories/{self.name}"'}
        if self.theories:
            attributes["theories"] = show(labels(self.theories))
        if reals := [f"@rattle//antt:{a}" for a in self.antt if a.startswith("reals")]:
            attributes["toolchain"] = show(reals)
        attributes |= {k: show(v) for k, v in sorted(self.build.items()) if self.kind == "library" or v}
        body = "".join(f"    {k} = {v},\n" for k, v in attributes.items())
        return f'load("@{module_name(RULES)}//:defs.bzl", "{rule}")\n\n{rule}(\n{body})\n'

    def antt_project(self) -> str:
        """A theory's antt-project.json, for a project that stands at theories/SCOPE/CRATE, beside AnTT's folder, antt."""
        mounts = {a: f"../../../antt/{ANTT[a]}" for a in self.antt}
        mounts |= {library_name(n): f"../../{n}" for n in sorted(self.theories)}
        extensions = ["nat", "char", "string"] if "text" in self.antt else ["nat"] if {"native", "reals", "reals_classical"} & set(self.antt) else []
        project = {"name": self.library_name, "mounts": mounts, "native-extensions": extensions, "axioms": self.build.get("axioms", [])}
        return json.dumps({k: v for k, v in project.items() if v}, indent=2) + "\n"


def parse(text: str) -> Manifest:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ManifestError(f"maston.toml doesn't parse: {e}") from None
    known = {"package", "toolchain", "dependencies", "test-dependencies", "theories", "build"}
    if extra := set(data) - known:
        raise ManifestError(f"maston.toml has an unknown table: {', '.join(sorted(extra))}")
    if not all(isinstance(v, dict) for v in data.values()):
        raise ManifestError("maston.toml has a value where a table belongs")
    toolchain = data.get("toolchain", {})
    if extra := set(toolchain) - {"rattle", "rules", "antt"}:
        raise ManifestError(f"[toolchain] has an unknown key: {', '.join(sorted(extra))}")
    package = data.get("package", {})
    fields = {"name", "version", "description", "license", "repository", "keywords", "kind"}
    if extra := set(package) - fields:
        raise ManifestError(f"[package] has an unknown key: {', '.join(sorted(extra))}")
    if missing := {"name", "version", "description", "license"} - set(package):
        raise ManifestError(f"[package] needs {', '.join(sorted(missing))}")
    build = dict(data.get("build", {}))
    kind = package.get("kind", "library")
    keywords = package.get("keywords", [])
    antt = toolchain.get("antt", [])
    strings = [v for k, v in package.items() if k != "keywords"] + [toolchain.get("rattle", ""), toolchain.get("rules", "")]
    strings += [v for table in ("dependencies", "test-dependencies", "theories") for v in data.get(table, {}).values()]
    if (not all(isinstance(s, str) for s in strings) or not isinstance(keywords, list) or not isinstance(build.get("std", True), bool)
            or not isinstance(antt, list) or not all(isinstance(a, str) for a in antt)):
        raise ManifestError("maston.toml has a value of the wrong type")
    # What a kind doesn't take is refused even when it is empty.
    if kind == "theory":
        if "antt" not in toolchain:
            raise ManifestError("a theory needs toolchain.antt, a list of AnTT's own libraries that it mounts, which may be empty")
        if extra := set(data) & {"dependencies", "test-dependencies"}:
            raise ManifestError(f"a theory has no [{min(extra)}]; only a crate depends on crates")
        if extra := set(build) - {"axioms"}:
            raise ManifestError(f"a theory's [build] takes only `axioms`, not `{min(extra)}`")
    elif "antt" in toolchain:
        raise ManifestError("only a theory has toolchain.antt")
    if kind == "rules":
        if "rules" in toolchain:
            raise ManifestError("the rules package doesn't name a version of itself in toolchain.rules")
        if extra := set(data) - {"package", "toolchain"}:
            raise ManifestError(f"the rules package has no [{min(extra)}]")
    std = build.pop("std", True)
    return Manifest(
        **{k: v for k, v in package.items()},
        rattle=toolchain.get("rattle", ""),
        rules=toolchain.get("rules", ""),
        antt=antt,
        std=std,
        dependencies=data.get("dependencies", {}),
        test_dependencies=data.get("test-dependencies", {}),
        theories=data.get("theories", {}),
        build=build,
    ).check()
