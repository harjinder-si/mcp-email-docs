"""Small Markdown subset → stripped text + Google Docs batchUpdate requests.

Supported, line by line (everything else is plain text):

- ``# x`` / ``## x`` / ``### x`` → HEADING_1 / HEADING_2 / HEADING_3
- ``- x`` / ``• x`` → bulleted list paragraph
- ``1. x`` → numbered list paragraph
- ``**x**`` anywhere in a line → bold run (several per line allowed)

All offsets are UTF-16 code units relative to the start of the stripped text,
because the Docs API indexes documents in UTF-16.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

BULLET_PRESET = "BULLET_DISC_CIRCLE_SQUARE"
NUMBERED_PRESET = "NUMBERED_DECIMAL_ALPHA_ROMAN"

_HEADING_RE = re.compile(r"^(#{1,3}) +(.+)$")
_BULLET_RE = re.compile(r"^[-•] +(.+)$")
_NUMBERED_RE = re.compile(r"^\d+\. +(.+)$")
# Content must not start or end with "*" so "****" and stray asterisks pass through.
_BOLD_RE = re.compile(r"\*\*([^*](?:.*?[^*])??)\*\*")

_HEADING_STYLES = {1: "HEADING_1", 2: "HEADING_2", 3: "HEADING_3"}

# Listed fields without a value reset to the named style's default; deleteParagraphBullets
# leaves the list indent behind, so indents are reset too.
_PARAGRAPH_RESET_FIELDS = (
    "namedStyleType,alignment,indentStart,indentEnd,indentFirstLine,"
    "spaceAbove,spaceBelow,lineSpacing"
)


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@dataclass(frozen=True)
class Span:
    """Half-open [start, end) range in UTF-16 code units."""

    start: int
    end: int


@dataclass(frozen=True)
class ParagraphStyle:
    span: Span
    named_style: str


@dataclass(frozen=True)
class ListRun:
    """Consecutive list paragraphs of one kind (one Docs list)."""

    span: Span
    preset: str


@dataclass
class ParsedMarkdown:
    text: str
    headings: list[ParagraphStyle] = field(default_factory=list)
    bold: list[Span] = field(default_factory=list)
    lists: list[ListRun] = field(default_factory=list)


def _strip_bold(line: str) -> tuple[str, list[tuple[int, int]]]:
    """Remove matched ``**`` pairs; return text and bold ranges (UTF-16, line-relative)."""
    out: list[str] = []
    ranges: list[tuple[int, int]] = []
    pos = 0
    cursor = 0
    for match in _BOLD_RE.finditer(line):
        before = line[pos : match.start()]
        out.append(before)
        cursor += utf16_len(before)
        inner = match.group(1)
        out.append(inner)
        ranges.append((cursor, cursor + utf16_len(inner)))
        cursor += utf16_len(inner)
        pos = match.end()
    out.append(line[pos:])
    return "".join(out), ranges


def parse_markdown(source: str) -> ParsedMarkdown:
    """Parse the supported subset. Line endings are normalized to ``\\n``."""
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parsed_lines: list[str] = []
    result = ParsedMarkdown(text="")
    open_list: tuple[str, int, int] | None = None  # (preset, start, end)
    offset = 0

    def close_list() -> None:
        nonlocal open_list
        if open_list is not None:
            preset, start, end = open_list
            result.lists.append(ListRun(Span(start, end), preset))
            open_list = None

    for line in lines:
        named_style: str | None = None
        preset: str | None = None
        content = line

        if heading := _HEADING_RE.match(line):
            named_style = _HEADING_STYLES[len(heading.group(1))]
            content = heading.group(2)
        elif bullet := _BULLET_RE.match(line):
            preset = BULLET_PRESET
            content = bullet.group(1)
        elif numbered := _NUMBERED_RE.match(line):
            preset = NUMBERED_PRESET
            content = numbered.group(1)

        stripped, bold_ranges = _strip_bold(content)
        length = utf16_len(stripped)
        line_span = Span(offset, offset + length)

        if named_style:
            result.headings.append(ParagraphStyle(line_span, named_style))
        result.bold.extend(Span(offset + s, offset + e) for s, e in bold_ranges)

        if preset is None or (open_list is not None and open_list[0] != preset):
            close_list()
        if preset is not None:
            if open_list is None:
                open_list = (preset, line_span.start, line_span.end)
            else:
                open_list = (preset, open_list[1], line_span.end)

        parsed_lines.append(stripped)
        offset += length + 1  # newline

    close_list()
    result.text = "\n".join(parsed_lines)
    return result


def _range(span: Span, base: int) -> dict[str, int]:
    return {"startIndex": base + span.start, "endIndex": base + span.end}


def build_markdown_requests(
    parsed: ParsedMarkdown, *, index: int = 1, reset_styles: bool = False
) -> list[dict[str, Any]]:
    """Requests that insert ``parsed.text`` at ``index`` and apply its formatting.

    With ``reset_styles``, paragraph styles, bullets and text styles inherited from
    previous content are cleared first (the trailing paragraph Docs keeps after a
    body delete included).
    """
    length = utf16_len(parsed.text)
    requests: list[dict[str, Any]] = [
        {"insertText": {"text": parsed.text, "location": {"index": index}}}
    ]

    if reset_styles:
        paragraphs = {"startIndex": index, "endIndex": index + length + 1}
        requests.extend(
            [
                {"deleteParagraphBullets": {"range": paragraphs}},
                {
                    "updateParagraphStyle": {
                        "range": paragraphs,
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "fields": _PARAGRAPH_RESET_FIELDS,
                    }
                },
            ]
        )
        if length:
            requests.append(
                {
                    "updateTextStyle": {
                        "range": {"startIndex": index, "endIndex": index + length},
                        "textStyle": {},
                        "fields": "*",
                    }
                }
            )

    for heading in parsed.headings:
        requests.append(
            {
                "updateParagraphStyle": {
                    "range": _range(heading.span, index),
                    "paragraphStyle": {"namedStyleType": heading.named_style},
                    "fields": "namedStyleType",
                }
            }
        )
    for span in parsed.bold:
        requests.append(
            {
                "updateTextStyle": {
                    "range": _range(span, index),
                    "textStyle": {"bold": True},
                    "fields": "bold",
                }
            }
        )
    for run in parsed.lists:
        requests.append(
            {
                "createParagraphBullets": {
                    "range": _range(run.span, index),
                    "bulletPreset": run.preset,
                }
            }
        )
    return requests
