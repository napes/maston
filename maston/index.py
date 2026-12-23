"""The index of a package's public items, read from its unpacked source (docs/FORMATS.md).

This reads the text of Rattle and AnTT files; nothing is elaborated. Both readers are linear in the
size of a file.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Item:
    kind: str
    name: str
    module: str
    statement: str
    clauses: list[list[str]]
    doc: str
    source: str
    file: str
    line: int
    exported: bool
    symbols: list[str]


TOKEN = re.compile(r"[\w?'-]+|[^\s\w()]+")


def _symbols(statement, clauses=()):
    text = " ".join([statement, *(c[2] for c in clauses)])
    return list(dict.fromkeys(TOKEN.findall(text)))


def _squash(text):
    return " ".join(text.split())


def index_package(root: Path, crate: str) -> list[Item]:
    root = Path(root)
    items = _index_rust(root, crate)
    trees = (
        ("specs", f"Rattle.{crate}.specs", True),
        ("lemmas", f"Rattle.{crate}.specs.Lemmas", True),
        ("proofs", f"Rattle.{crate}.crate.proofs", False),
    )
    for directory, prefix, exported in trees:
        items += _index_antt_tree(root / directory, prefix, root, exported)
    return items


def index_antt_library(src: Path, prefix: str, root: Path | None = None) -> list[Item]:
    """A plain AnTT library, such as AnTT's `std` or a theory: every public item is exported. Files are named from `root`, or else `src`."""
    src = Path(src)
    return _index_antt_tree(src, prefix, Path(root or src), True)


# ---------------------------------------------------------------------------------------------------
# AnTT

# `--` starts a comment where a token starts; `a--b` is a name. Strings are matched so as to skip them.
_ANTT_COMMENT = re.compile(r'"(?:[^"\\\n]|\\.)*"|(?<![^\s(){}\[\]⟨⟩;.,])(--.*)')
_MODIFIERS = re.compile(r"(?:(?:pub|abbrev|unfoldable|private|instance)(?:\s+|$))*")
_NAME = re.compile(r"[^\s(){}⦃⦄]+")
_COMMANDS = {"from", "use", "mod", "open", "import", "mutual", "infix", "infixl", "infixr", "prefix",
             "postfix", "notation", "syntax", "macro", "attribute", "variable", "opening"}
_RULE = re.compile(r"\s*(?:[-=]{3,}|[─━═]{2,})")
_OPEN = {"(": ")", "{": "}", "[": "]", "⟨": "⟩", "⦃": "⦄", "⟦": "⟧"}
_CLOSE = set(_OPEN.values())


def _index_antt_tree(directory, prefix, root, exported):
    items = []
    if not directory.is_dir():
        return items
    for path in sorted(directory.rglob("*.antt")):
        if not path.is_file():
            continue
        parts = path.relative_to(directory).with_suffix("").parts
        module = ".".join([prefix, *(p for p in parts if p != "Lib")])
        text = path.read_text(encoding="utf-8", errors="replace")
        items += _index_antt(text, module, path.relative_to(root).as_posix(), exported)
    return items


def _strip_comment(line):
    if "--" not in line:
        return line.rstrip()
    for m in _ANTT_COMMENT.finditer(line):
        if m.group(1) is not None:
            return line[:m.start()].rstrip()
    return line.rstrip()


def _indent(line):
    return len(line) - len(line.lstrip())


def _chunks(code):
    """Splits the lines into (first, last, is_container): a line with the lines indented under it.
    The contents of a `mod .. where` or `mutual` block are chunks of their own."""
    significant = [i for i, line in enumerate(code) if line]
    k = 0
    while k < len(significant):
        first = last = significant[k]
        depth = _indent(code[first])
        words = code[first].split()
        head = [w for w in words if w not in ("pub", "private", "abbrev", "unfoldable", "instance")]
        k += 1
        if head and head[0] in ("mod", "mutual"):
            if head[0] == "mod":
                # A header may go over several lines, up to its `where`.
                j, end = k, first
                while (code[end].split()[-1] != "where" and j < len(significant)
                       and _indent(code[significant[j]]) > depth):
                    end = significant[j]
                    j += 1
                if code[end].split()[-1] == "where":
                    k, last = j, end
            yield first, last, True
            continue
        while k < len(significant):
            line = code[significant[k]]
            d = _indent(line)
            if d > depth or (d == depth and line.lstrip()[0] in "})]⟩⦄|"):
                last = significant[k]
                k += 1
            else:
                break
        yield first, last, False


def _after_binders(text, at):
    """The position of the `:` that follows the name and its binder groups, or None."""
    n = len(text)
    while True:
        while at < n and text[at].isspace():
            at += 1
        if at < n and text[at] in "({⦃":
            depth = 0
            while at < n:
                if text[at] in _OPEN:
                    depth += 1
                elif text[at] in _CLOSE:
                    depth -= 1
                    if depth == 0:
                        break
                at += 1
            at += 1
            continue
        if at < n and text[at] == ":" and (at + 1 == n or text[at + 1].isspace()):
            return at
        return None


def _type_text(body, name):
    """The type that starts `body`'s first line, up to the clauses, if they are indented under it."""
    lines = body.split("\n")
    kept = lines[:1]
    for line in lines[1:]:
        words = line.split()
        if not words:
            continue
        if words[0] == "unfolding" or (words[0] == name and ":" not in words[1:2]):
            break
        kept.append(line)
    return _squash(" ".join(kept))


def _classify(text):
    """(what, kind, name, statement) of a chunk's text, comments stripped."""
    text = text.strip()
    modifiers = _MODIFIERS.match(text)
    public = "pub" in modifiers.group().split()
    rest = text[modifiers.end():]
    words = rest.split(None, 2)
    if not words:
        return "other", None, None, None
    word = words[0]
    if word == "unfolding":
        return "unfolding", None, None, None
    if word in _COMMANDS:
        return "other", None, None, None
    if word in ("data", "record", "ruleset", "axiom"):
        found = _NAME.match(rest, len(word) + len(rest[len(word):]) - len(rest[len(word):].lstrip()))
        if not found or not (public or word == "axiom"):
            return "other", None, None, None
        name, after = found.group(), rest[found.end():]
        if word == "ruleset":
            statement = _squash(after).removeprefix("=").strip()
            if statement.startswith("(") and statement.endswith(")"):
                statement = statement[1:-1].strip()
            return "item", "ruleset", name, statement
        if word == "axiom":
            colon = _after_binders(after, 0)
            statement = after[colon + 1:] if colon is not None else after
            return "item", "axiom", name, _squash(statement)
        header = re.split(r"(?<!\S)where(?!\S)", _squash(after), maxsplit=1)[0]
        return "item", "type", name, header.strip().removeprefix(":").strip()
    found = _NAME.match(rest)
    if found:
        name = found.group()
        colon = _after_binders(rest, found.end())
        if colon is not None:
            if not public:
                return "private", None, name, None
            return "item", None, name, _type_text(rest[colon + 1:].lstrip(), name)
        return "clause", None, name, None
    return "clause", None, None, None


def _doc(lines, at):
    """The comment block right above line `at`."""
    block = []
    i = at - 1
    while i >= 0 and lines[i].lstrip().startswith("--"):
        block.append(lines[i].lstrip()[2:])
        i -= 1
    block.reverse()
    if any("Copyright" in line or "SPDX-" in line for line in block):
        return ""
    kept = []
    for line in block:
        if _RULE.match(line):
            kept = []
        else:
            kept.append(line.removeprefix(" ").rstrip())
    return "\n".join(kept).strip("\n")


def _index_antt(text, module, file, exported):
    lines = text.split("\n")
    code = [_strip_comment(line) for line in lines]
    found = []  # [item, indent, [[first, last], ..]]
    current = None
    names = {}  # (indent, name) -> entry of `found`, or None for a private declaration
    unfolding = None
    for first, last, container in _chunks(code):
        if container:
            current, unfolding = None, None
            names.clear()
            continue
        depth = _indent(code[first])
        body = "\n".join(line for line in code[first:last + 1] if line)
        what, kind, name, statement = _classify(body)
        if what == "unfolding":
            unfolding = first if unfolding is None else unfolding
            continue
        if what == "clause":
            start = first if unfolding is None else unfolding
            owner = current
            if not (current and (name == current[0].name or "◌" in current[0].name)):
                # In a `mutual` block, the clauses may be far from their signature.
                owner = names.get((depth, name), current)
            if owner and owner[1] == depth and owner[0].kind in ("theorem", "definition"):
                if owner is current:
                    owner[2][-1][1] = last
                else:
                    owner[2].append([start, last])
            current, unfolding = owner, None
            continue
        current, unfolding = None, None
        if what == "private":
            names[depth, name] = None
        if what != "item":
            continue
        if kind is None:
            kind = "theorem" if _is_proposition(statement) else "definition"
        item = Item(kind, name, module, statement, [], _doc(lines, first), "", file, first + 1,
                    exported, _symbols(statement))
        current = [item, depth, [[first, last]]]
        names[depth, name] = current
        found.append(current)
    for item, _, spans in found:
        item.source = "\n\n".join("\n".join(lines[a:b + 1]).rstrip() for a, b in spans)
    return [item for item, _, _ in found]


# Theorem or definition: a reading of the type.

_PIECE = re.compile(r"[(){}\[\]⟨⟩⦃⦄⟦⟧,]|[^\s(){}\[\]⟨⟩⦃⦄⟦⟧,]+")
_RELATIONS = {"≡", "≤", "<", "≢", "∈", "↔", "∣"}
# An order at another type or under its module, as `≤ℝ`, `≤±`, `<ₙ` and `Q.◌≤◌` are. Not `≤ᵇ`: a Bool.
_ORDER = re.compile(r"(?:[\w-]+\.)*◌?(?:≤|<)[±ℝℚℕℤₙᶠᶻ]*◌?")


def _is_relation(word):
    return word in _RELATIONS or word == "◌≡◌" or bool(_ORDER.fullmatch(word))


def _top_level(text):
    """(word, start, end) of the words and groups outside every bracket; a group is one "word"."""
    depth = 0
    start = 0
    for m in _PIECE.finditer(text):
        piece = m.group()
        if piece in _OPEN:
            if depth == 0:
                start = m.start()
            depth += 1
        elif piece in _CLOSE:
            depth -= 1
            if depth == 0:
                yield text[start], start, m.end()
            depth = max(depth, 0)
        elif depth == 0:
            yield piece, m.start(), m.end()


def _split(text, words, separators):
    parts, at = [], 0
    for word, start, end in words:
        if word in separators:
            parts.append(text[at:start].strip())
            at = end
    parts.append(text[at:].strip())
    return parts


def _is_binder(text, words):
    """Whether `text` is nothing but binder groups, as `(x y : A)` is."""
    return bool(words) and all(
        w in ("(", "{", "⦃") and any(x == ":" for x, _, _ in _top_level(text[s + 1:e - 1]))
        for w, s, e in words)


def _is_proposition(text, depth=0):
    if depth > 40:
        return False
    words = list(_top_level(text))
    text = _split(text, words, {"→", "->"})[-1]
    words = list(_top_level(text))
    ins = [end for word, _, end in words if word == "in"]
    if ins and any(word == "let" for word, _, _ in words):
        text = text[ins[-1]:].strip()
        words = list(_top_level(text))
    # Binder groups with no arrow after them: `{x : A} x ≡ x`. A group before an operator, as in
    # `(x : A) × B`, is that operator's operand.
    while len(words) > 1 and words[1][0] not in ("×", "⊎", "∨₁") and _is_binder(text, words[:1]):
        text = text[words[0][2]:].strip()
        words = list(_top_level(text))
    if not words:
        return False
    if words[0][0] == "(" and len(words) == 1:
        return _is_proposition(text[1:-1].strip(), depth + 1)
    # One truncation around the whole: what it truncates decides.
    if words[0][0] == "∥" and sum(word.startswith("∥") for word, _, _ in words) == 2 \
            and words[-1][0].startswith("∥"):
        return _is_proposition(text[words[0][2]:words[-1][1]].strip(), depth + 1)
    if any(_is_relation(word) for word, _, _ in words) or words[0][0] in ("Path", "PathP"):
        return True
    for operators, every in ((("⊎", "∨₁"), True), (("×",), False)):
        if any(word in operators for word, _, _ in words):
            parts = _split(text, words, operators)
            parts = [p for p in parts if not _is_binder(p, list(_top_level(p)))]
            test = all if every else any
            return bool(parts) and test(_is_proposition(p, depth + 1) for p in parts)
    head = words[0][0]
    if head.startswith("¬") or head == "⊥" and len(words) == 1:
        return True
    if head in ("Σ", "∃"):
        return any(_is_relation(m.group()) for m in _PIECE.finditer(text))
    return False


# ---------------------------------------------------------------------------------------------------
# Rattle

# Comments and literals. ` -- ` is a comment of the AnTT inside clauses and proofs.
_LEX = re.compile(
    r"""(?P<comment>//[^\n]*|(?<!\S)--(?!\S)[^\n]*)
      | (?P<block>/\*)
      | (?<![\w'])[bc]?r(?P<hashes>\#*)"(?P<raw>.*?)"(?P=hashes)
      | "(?P<string>(?:[^"\\]|\\.)*)"
      | (?<![\w'])b?'(?P<char>\\[^'\n]+|\\'|[^\\'\n])'
    """, re.VERBOSE | re.DOTALL)
_NEST = re.compile(r"/\*|\*/")
_SPACE = re.compile(r"\s*")
_ITEM_END = re.compile(r"[(\[{;]")
_VISIBILITY = re.compile(r"pub\b(\s*\([^)]*\))?\s*")
_MODIFIER = re.compile(
    r'(?:(?:unsafe|async|safe|default|auto)\b|const\b(?=\s+(?:fn|unsafe|async|extern)\b)'
    r'|extern\b(?!\s+crate)(?:\s*"[^"]*")?)\s*')
_KEYWORD = re.compile(r"(fn|impl|trait|mod|struct|enum|union|use|const|static|type|extern)\b\s*")
_IDENT = re.compile(r"(?:r#)?\w+")
_MACRO = re.compile(r"[\w:$]+\s*!\s*(?:[\w$]+\s*)?")
_CLAUSE = re.compile(
    r"(?P<keyword>(?:requires|ensures|panics_only_if|total_if|always|canceled|spec|ghost)\b\*?)"
    r"\s*(?:(?P<label>[^\s{}()=:]+)\s*:?\s*)?(?:=\s*)?(?=\{)")
_HEADER = re.compile(
    r"""[(\[{;<>]|->|=>|(?<![\w.:'-])for\s*(?=")|(?<![\w.:'-])"""
    r"""(?=requires|ensures|panics_only_if|total_if|always|canceled|spec|ghost)\w+""")


def _blank(text):
    return re.sub(r"[^\n]", " ", text)


def _mask(text):
    """Two copies of `text` of the same length: without comments, and without comments or the
    contents of literals."""
    code, skeleton = [], []
    at = copied = 0
    while m := _LEX.search(text, at):
        start, end = m.span()
        group = next(g for g in ("comment", "block", "raw", "string", "char") if m.group(g) is not None)
        if group == "block":
            depth = 1
            while depth and (n := _NEST.search(text, end)):
                depth += 1 if n.group() == "/*" else -1
                end = n.end()
            if depth:
                end = len(text)
        if group in ("comment", "block"):
            gap = _blank(text[start:end])
            code += [text[copied:start], gap]
            skeleton += [text[copied:start], gap]
        else:
            a, b = m.span(group)
            code.append(text[copied:end])
            skeleton += [text[copied:a], _blank(text[a:b]), text[b:end]]
        at = copied = end
    code.append(text[copied:])
    skeleton.append(text[copied:])
    return "".join(code), "".join(skeleton)


class _RustFile:
    def __init__(self, text, file):
        self.text, self.file = text, file
        self.code, self.skel = _mask(text)
        self.items = []
        self.test_mods = []  # the `#[cfg(test)] mod x;` declarations, whose files aren't indexed
        self.is_test = False
        self.newlines = [m.start() for m in re.finditer("\n", text)]
        self.match = {}
        stack = []
        for m in re.finditer(r"[()\[\]{}]", self.skel):
            if m.group() in "([{":
                stack.append(m.start())
            elif stack:
                self.match[stack.pop()] = m.start()

    def close(self, at):
        """The position of the bracket that closes the one at `at`."""
        return self.match.get(at, len(self.skel) - 1)

    def semicolon(self, at, end):
        """Past the `;` that ends the item at `at`, over any brackets."""
        while m := _ITEM_END.search(self.skel, at, end):
            if m.group() == ";":
                return m.end()
            at = self.close(m.start()) + 1
        return end

    def header(self, at, end):
        """(where the signature stops, the body's `{` or the `;`, or `end`), at or after `at`."""
        angle = 0
        while m := _HEADER.search(self.skel, at, end):
            piece, start = m.group(), m.start()
            at = m.end()
            if piece in ("(", "["):
                at = self.close(start) + 1
            elif piece == "{":
                if angle <= 0:
                    return start, start
                at = self.close(start) + 1
            elif piece == ";":
                return start, start
            elif piece == "<":
                angle += 1
            elif piece == ">":
                angle -= 1
            elif piece.startswith("for"):
                if angle <= 0:
                    return start, self._body(at, end)
            elif piece not in ("->", "=>") and angle <= 0 and _CLAUSE.match(self.skel, start):
                return start, self._body(start, end)
        return end, end

    def _body(self, at, end):
        """The body's `{`, or the `;`, after the clauses that start at `at`."""
        while True:
            at = _SPACE.match(self.skel, at).end()
            if clause := _CLAUSE.match(self.skel, at):
                at = self.close(clause.end()) + 1
                continue
            m = _ITEM_END.search(self.skel, at, end)
            if not m:
                return end
            if m.group() in "{;":
                return m.start()
            at = self.close(m.start()) + 1

    def clauses(self, at, end):
        found = []
        while at < end:
            at = _SPACE.match(self.skel, at).end()
            if clause := _CLAUSE.match(self.skel, at):
                brace = clause.end()
                close = self.close(brace)
                label = self.code[slice(*clause.span("label"))] if clause["label"] else ""
                found.append([clause["keyword"], label, _squash(self.code[brace + 1:close])])
                at = close + 1
            else:
                at += 1
        return found

    def line(self, at):
        return bisect_right(self.newlines, at) + 1

    def add(self, kind, name, module, start, stop, end, clauses, docs):
        statement = _squash(self.code[start:stop])
        self.items.append(Item(
            kind, name, module, statement, clauses, "\n".join(docs).strip("\n"),
            self.text[start:end], self.file, self.line(start), True, _symbols(statement, clauses)))

    def scan(self, at, end, module, owner=None):
        """Reads the items between `at` and `end`."""
        skel = self.skel
        docs, attributes = [], []
        while at < end:
            after = _SPACE.match(skel, at, end).end()
            for line in self.text[at:after].split("\n"):
                line = line.strip()
                if line.startswith("///") and not line.startswith("////"):
                    docs.append(line[3:].removeprefix(" "))
            at = after
            if at >= end:
                return
            if skel[at] == "#":
                bracket = skel.find("[", at, end)
                if bracket >= 0 and skel[at + 1:bracket].strip() in ("", "!"):
                    close = self.close(bracket)
                    attribute = _squash(skel[bracket + 1:close])
                    test = re.match(r"cfg ?\((?!.*\bnot ?\( ?test\b).*\btest\b", attribute)
                    if skel[at + 1:bracket].strip() == "!":
                        self.is_test |= bool(test) and owner is None
                        docs = []
                    else:
                        attributes.append("test" if test or attribute == "test" else attribute)
                    at = close + 1
                    continue
            at = self.item(at, end, module, owner, docs, "test" in attributes)
            docs, attributes = [], []

    def item(self, start, end, module, owner, docs, is_test):
        """Reads the item at `start` and returns where it ends."""
        skel = self.skel
        at = start
        public = False
        if m := _VISIBILITY.match(skel, at):
            public = not m.group(1)
            at = m.end()
        while m := _MODIFIER.match(self.code, at):
            at = m.end()
        keyword = _KEYWORD.match(skel, at)
        if not keyword:
            if skel.startswith("{", at):  # an `extern` block
                self.scan(at + 1, self.close(at), module, owner)
                return self.close(at) + 1
            if m := _MACRO.match(skel, at):
                opened = m.end()
                if opened < end and skel[opened] in "([{":
                    return self.close(opened) + 1
            if at < end and skel[at] in "([{":
                return self.close(at) + 1
            word = _IDENT.match(skel, at)
            return word.end() if word else at + 1
        word, at = keyword.group(1), keyword.end()
        if word in ("use", "const", "static", "type", "extern"):
            return self.semicolon(at, end)
        if word == "impl":
            stop, body = self.header(at, end)
            if body >= end or skel[body] != "{":
                return body + 1
            if not is_test:
                self.scan(body + 1, self.close(body), module, _type_name(self.code[at:stop]))
            return self.close(body) + 1
        name = _IDENT.match(skel, at)
        if not name:
            return at
        stop, body = self.header(name.end(), end)
        braced = body < end and skel[body] == "{"
        after = self.close(body) + 1 if braced else body + 1
        name = name.group()
        if word == "mod":
            if is_test:
                if not braced:
                    self.test_mods.append((module, name))
            elif braced:
                self.scan(body + 1, self.close(body), f"{module}::{name}")
            return after
        if word != "fn" and not braced:
            # A tuple struct may have a `where` after its fields; `header` stopped at the `;`.
            stop = body
        if public and not is_test:
            if word == "fn":
                clauses = self.clauses(stop, body)
                full = f"{owner}::{name}" if owner else name
                self.add("function", full, module, start, stop, min(after, end), clauses, docs)
            else:
                self.add("type", name, module, start, stop, min(after, end), [], docs)
        return after


def _type_name(header):
    """`TYPE` of `impl<..> TYPE` or `impl<..> Trait for TYPE where ..`."""
    text = _squash(header)
    if text.startswith("<"):
        depth = 0
        for m in re.finditer(r"->|[<>]", text):
            depth += {"<": 1, ">": -1}.get(m.group(), 0)
            if depth == 0:
                text = text[m.end():].strip()
                break
    depth = 0
    begin, stop = 0, len(text)
    for m in re.finditer(r"->|[<>(\[\])]|\bfor\b(?!\s*<)|\bwhere\b", text):
        piece = m.group()
        if piece in ("<", "(", "["):
            depth += 1
        elif piece in (">", ")", "]"):
            depth -= 1
        elif depth == 0 and piece == "for":
            begin = m.end()
        elif depth == 0 and piece == "where":
            stop = m.start()
            break
    text = text[begin:stop].strip()
    path = re.fullmatch(r"(?:dyn )?(?:\$?\w+ ?:: ?)*(\$?\w+)(?: ?<.*>)?", text)
    return path.group(1) if path else text


def _index_rust(root, crate):
    src = root / "src"
    if not src.is_dir():
        return []
    files = []
    excluded = []
    for path in sorted(src.rglob("*.rt")):
        if not path.is_file():
            continue
        parts = list(path.relative_to(src).with_suffix("").parts)
        if parts[-1] == "mod" or parts in (["lib"], ["main"]):
            parts.pop()
        module = "::".join([crate, *parts])
        parsed = _RustFile(path.read_text(encoding="utf-8", errors="replace"),
                           path.relative_to(root).as_posix())
        parsed.scan(0, len(parsed.skel), module)
        files.append((module, parsed))
        excluded += [f"{m}::{name}" for m, name in parsed.test_mods]
        if parsed.is_test:
            excluded.append(module)
    return [item for module, parsed in files
            if not any(module == x or module.startswith(x + "::") for x in excluded)
            for item in parsed.items]
