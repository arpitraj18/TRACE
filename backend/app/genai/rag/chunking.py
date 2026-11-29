"""Split markdown documents into chunks for retrieval.

Why chunk at all? An embedding summarises a whole text in one vector. A 3-page
runbook about "payment troubleshooting" covers many topics, so one vector would
be vague. Smaller chunks (a few paragraphs) each have a focused meaning and can
be retrieved precisely.

* chunk_size (default 800 characters, roughly 150 words) is the maximum length
  of one chunk.
* chunk_overlap (default 150 characters) repeats the end of one chunk at the
  start of the next, so a sentence cut at a boundary still appears whole in one
  of the two chunks.

We first split on markdown headings (sections are natural topic boundaries) and
only apply the sliding window inside sections that are too long.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Chunk:
    index: int
    heading: str
    content: str


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Parse a minimal `---\\nkey: value\\n---` header (no YAML dependency needed)."""
    meta: dict[str, str] = {}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip('"').strip("'")
            text = text[end + 4:].lstrip("\n")
    return meta, text


def split_sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    path: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append((" > ".join(path), body))
        buf.clear()

    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = path[: level - 1] + [m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    return sections


def _window(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    words = text.split(" ")
    chunks, current = [], ""
    for w in words:
        if current and len(current) + 1 + len(w) > size:
            chunks.append(current)
            tail = current[-overlap:]
            current = tail[tail.find(" ") + 1:] if " " in tail else tail
        current = f"{current} {w}".strip()
    if current:
        chunks.append(current)
    return chunks


def chunk_markdown(text: str, chunk_size: int = 800, overlap: int = 150) -> list[Chunk]:
    if overlap >= chunk_size:
        raise ValueError("chunk overlap must be smaller than chunk size")
    out: list[Chunk] = []
    for heading, body in split_sections(text):
        for piece in _window(body, chunk_size, overlap):
            out.append(Chunk(index=len(out), heading=heading, content=piece))
    return out
