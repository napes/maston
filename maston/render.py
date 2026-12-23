"""HTML from source, READMEs and statements. Everything here escapes what it's given."""

from __future__ import annotations

import re
from html import escape

from markdown_it import MarkdownIt
from markupsafe import Markup

_ANTT = re.compile(
    r"(?P<c>--[^\n]*)|(?P<s>\"(?:[^\"\\\n]|\\.)*\")"
    r"|(?P<k>(?<![\w'-])(?:from|use|pub|mod|data|record|where|let|in|abbrev|unfoldable|unfolding|mutual|ruleset|axiom|instance|elim|λ)(?![\w'-]))"
    r"|(?P<t>(?<![\w'-])(?:grind|omega|rw|simp|refl|absurd|Type)(?![\w'-]))"
)
_RATTLE = re.compile(
    r"(?P<d>///[^\n]*|//![^\n]*)|(?P<c>//[^\n]*)|(?P<s>\"(?:[^\"\\\n]|\\.)*\")"
    r"|(?P<t>\b(?:requires|ensures|always|decreases|specs)\b)"
    r"|(?P<k>\b(?:pub|fn|let|mut|if|else|while|for|loop|match|return|struct|enum|impl|trait|use|mod|const|static|self|Self|as|in|where|unsafe|move|ref|break|continue|type)\b)"
    r"|(?P<a>#!?\[[^\]\n]*\])"
)
_WORD = re.compile(r"[\w?'-]+|[^\s\w()]+")


def code(text: str, file: str = "x.antt") -> Markup:
    """Source with its comments, keywords and contracts marked."""
    pattern, out, at = (_RATTLE if file.endswith((".rt", ".rs")) else _ANTT), [], 0
    for m in pattern.finditer(text):
        out += [escape(text[at : m.start()]), f'<i class="{m.lastgroup}">{escape(m.group())}</i>']
        at = m.end()
    return Markup("".join([*out, escape(text[at:])]))


def statement(text: str, links: dict[str, str], own: str = "") -> Markup:
    """A statement whose words link to the items they may name. Names aren't resolved, so the page says so."""
    out, at = [], 0
    for m in _WORD.finditer(text):
        out.append(escape(text[at : m.start()]))
        word = m.group()
        target = links.get(word) if word != own else None
        out.append(f'<a href="{escape(str(target))}">{escape(word)}</a>' if target is not None else escape(word))
        at = m.end()
    return Markup("".join([*out, escape(text[at:])]))


def comment(text: str) -> Markup:
    """A source comment, with what it has between backquotes as code."""
    return Markup(re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escape(text)))


_markdown = MarkdownIt("commonmark", {"html": False}).enable("table")


def readme(text: str, source_link: str = "") -> Markup:
    """A README, with no HTML of its own. Its relative links go to the package's source page, and it loads no images."""
    tokens = _markdown.parse(text)
    for token in tokens:
        for child in token.children or []:
            if child.type == "link_open":
                href = str(child.attrGet("href") or "")
                if not re.match(r"^(https?://|#)", href):
                    child.attrSet("href", source_link or "#")
                child.attrSet("rel", "nofollow noopener")
            elif child.type == "image":
                child.type, child.tag, child.content = "text", "", f"[image: {child.content}]"
                child.children = None
    return Markup(_markdown.renderer.render(tokens, _markdown.options, {}))
