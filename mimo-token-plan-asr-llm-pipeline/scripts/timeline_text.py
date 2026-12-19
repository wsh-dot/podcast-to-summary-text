"""Shared readers for validated Markdown sections and the evidence table."""
import re

import global_summary


SECTION_RE = re.compile(
    r"(?ms)^##\s+(\d{2}:\d{2}-\d{2}:\d{2})\s+.*?"
    r"(?=^##\s+(?:\d{2}:\d{2}-\d{2}:\d{2}\s+|核心观点速览\b)|\Z)"
)


def split_report_sections(markdown):
    sections = {}
    duplicates = []
    for match in SECTION_RE.finditer(markdown or ""):
        window = match.group(1)
        section = global_summary.remove_anchors(match.group(0)).strip()
        if window in sections:
            duplicates.append(window)
            continue
        sections[window] = section
    return sections, duplicates


def parse_markdown_table_row(line):
    stripped = (line or "").strip()
    if not (stripped.startswith("|") and stripped.endswith("|")):
        return None
    cells = [
        cell.strip().replace("\\|", "|")
        for cell in re.split(r"(?<!\\)\|", stripped[1:-1])
    ]
    return cells if len(cells) == 4 else None


def core_table_rows(markdown):
    heading = re.search(r"^##\s+核心观点速览\b.*$", markdown or "", flags=re.MULTILINE)
    if not heading:
        return [], ["missing core table heading"]
    rows = []
    errors = []
    table_started = False
    for line in (markdown or "")[heading.end():].splitlines():
        if not line.strip():
            if table_started:
                break
            continue
        if not line.lstrip().startswith("|"):
            if table_started:
                break
            continue
        table_started = True
        cells = parse_markdown_table_row(line)
        if cells is None:
            errors.append(f"malformed table row: {line[:80]}")
            continue
        if cells == ["时间", "章节", "核心观点", "关键论据 / 金句"]:
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        rows.append(cells)
    if not table_started:
        errors.append("missing Markdown table")
    return rows, errors
