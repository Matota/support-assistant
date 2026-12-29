"""Reads the customer's documents and cuts them into pieces to search."""

import hashlib
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CUTTING = 2  # raise it when chunks() cuts differently, so that all documents are loaded again
EVERYONE = "everyone"  # every signed-in agent


@dataclass(frozen=True)
class Document:
    path: str
    title: str
    url: str
    groups: tuple[str, ...]
    text: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(json.dumps([self.title, self.text]).encode()).hexdigest()


class BadDocument(ValueError):
    """A document that cannot be loaded as it is. Somebody must fix it."""


def help_center(folder: Path) -> Iterator[Document]:
    """Public help articles, written in MDX. Every agent may read them."""
    for file in sorted((folder / "docs").glob("*.mdx")):
        header, text = _front_matter(file)
        yield Document(
            path=file.stem,
            title=str(header["title"]),
            url=f"https://zulip.com/help/{file.stem}",
            groups=(EVERYONE,),
            text=_plain_markdown(text, file.parent),
        )


def internal_notes(folder: Path) -> Iterator[Document]:
    """Notes for staff. Each must say which groups may read it."""
    for file in sorted(folder.glob("*.md")):
        header, text = _front_matter(file)
        yield Document(
            path=file.stem,
            title=str(header["title"]),
            url=f"https://wiki.example.com/{file.stem}",
            groups=_groups(header, file.name),
            text=text.strip(),
        )


def solved_tickets(folder: Path) -> Iterator[Document]:
    """Old tickets and how they were solved, one JSON object on each line."""
    for number, line in enumerate((folder / "tickets.jsonl").read_text().splitlines(), start=1):
        ticket = json.loads(line)
        yield Document(
            path=str(ticket["id"]),
            title=ticket["subject"],
            url=f"https://support.example.com/a/tickets/{ticket['id']}",
            groups=_groups(ticket, f"tickets.jsonl line {number}"),
            text=f"## Question\n\n{ticket['question']}\n\n## Solution\n\n{ticket['solution']}",
        )


def _groups(fields: dict[str, Any], where: str) -> tuple[str, ...]:
    # Never guess. A document that is open to everyone by mistake is a leak.
    groups = fields.get("groups")
    if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g for g in groups):
        raise BadDocument(f"{where} does not say which groups may read it")
    return tuple(sorted(set(groups)))


def _front_matter(file: Path) -> tuple[dict[str, Any], str]:
    parts = file.read_text().split("---\n", 2)
    header = yaml.safe_load(parts[1]) if len(parts) == 3 and not parts[0] else None
    if not isinstance(header, dict) or not header.get("title"):
        raise BadDocument(f"{file.name} has no title")
    return header, parts[2]


_IMPORT = re.compile(r'^import\s+(\w+)\s+from\s+"([^"]+)";?\n', re.MULTILINE)
_ANY_IMPORT = re.compile(r'^import\s+(?:\w+|\{[^}]*\})\s+from\s+"[^"]+";?\n', re.MULTILINE)
_LINK = re.compile(r"(?<!!)\[([^\[\]]+)\]\([^()\s]+\)")
_TAB = re.compile(r'<TabItem label="([^"]+)"[^>]*>')
_MENU = re.compile(r'<NavigationSteps\s+target="([^"]+)"\s*/>')
_COMPONENT = re.compile(r"</?[A-Za-z][^<>]*?>", re.DOTALL)
_CODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)


def _plain_markdown(text: str, folder: Path) -> str:
    """Puts shared parts in place and removes page layout, but keeps the words."""
    parts = {name: folder / path for name, path in _IMPORT.findall(text) if path.endswith(".mdx")}
    text = _ANY_IMPORT.sub("", text)
    for name, path in parts.items():
        shared = _plain_markdown(path.read_text(), path.parent)
        text = re.sub(rf"<{name}\s*/>", lambda _, shared=shared: shared, text)  # type: ignore[misc]
    pieces = _CODE.split(text)
    # The odd pieces are code, where <something> is not layout.
    pieces[::2] = [_without_layout(piece) for piece in pieces[::2]]
    return re.sub(r"\n\s*\n+", "\n\n", "".join(pieces)).strip()


def _without_layout(text: str) -> str:
    text = _TAB.sub(r"**\1:**", text)
    text = _MENU.sub(lambda found: "1. Go to " + found[1].replace("/", ", ").replace("-", " ") + ".", text)
    text = _COMPONENT.sub("", text)
    text = _LINK.sub(r"\1", text)  # an address says little, and often names another article
    return re.sub(r"\{/\*.*?\*/\}", "", text, flags=re.DOTALL)


@dataclass(frozen=True)
class Chunk:
    heading: str
    body: str


def chunks(document: Document, count_tokens: Callable[[str], int], limit: int) -> list[Chunk]:
    """Cuts at headings first, then between paragraphs, so that each piece fits the model."""
    result = []
    for section, text in _sections(document.text):
        if section == "Related articles":
            continue  # only links, which match everything a little
        heading = f"{document.title}: {section}" if section else document.title
        room = limit - count_tokens(heading)
        for body in _fit(re.split(r"\n\s*\n", text), count_tokens, room):
            if re.search(r"\w", body):  # not only the line under a table header
                result.append(Chunk(heading, body))
    if not result:
        raise BadDocument(f"{document.path} has no text")
    return result


def _sections(text: str) -> Iterator[tuple[str, str]]:
    # A line that starts with # inside a code block is not a heading.
    section, in_code = "", False
    lines: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        heading = None if in_code else re.match(r"#{1,6}\s+(.+)", line)
        if heading:
            if "".join(lines).strip():
                yield section, "\n".join(lines)
            section, lines = heading[1].strip(), []
        else:
            lines.append(line)
    if "".join(lines).strip():
        yield section, "\n".join(lines)


def _fit(paragraphs: list[str], count_tokens: Callable[[str], int], limit: int) -> Iterator[str]:
    current = ""
    for paragraph in paragraphs:
        paragraph = paragraph.strip("\n")
        if not paragraph.strip():
            continue
        joined = f"{current}\n\n{paragraph}" if current else paragraph
        if count_tokens(joined) <= limit:
            current = joined
            continue
        if current:
            yield current
        current = paragraph
        while count_tokens(current) > limit:
            # A single long paragraph or table: cut it between words.
            words = current.split(" ")
            low, high = 1, len(words)
            while low < high:
                middle = (low + high + 1) // 2
                if count_tokens(" ".join(words[:middle])) <= limit:
                    low = middle
                else:
                    high = middle - 1
            if low == len(words):
                break  # one endless word; the model reads its start
            yield " ".join(words[:low])
            current = " ".join(words[low:])
    if current:
        yield current
