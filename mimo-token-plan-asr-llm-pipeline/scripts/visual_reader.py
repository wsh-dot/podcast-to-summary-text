import hashlib
import html
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

from interview import highlight
from pipeline_cache import digest

from visual_brief import ManifestValidationError, validate_visual_brief
from visual_remote import source_time_url
from timeline_text import core_table_rows, split_report_sections


@dataclass(frozen=True)
class VisualBriefResult:
    html_path: Path
    assets_dir: Optional[Path]


class VisualStageError(RuntimeError):
    pass


class _OfflineHTMLValidator(HTMLParser):
    def __init__(self, assets_name):
        super().__init__()
        self.assets_name = assets_name
        self.has_details = False
        self.has_viewport = False
        self.has_main = False
        self.has_compact_editorial = False
        self.errors = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = attributes.get("class", "").split()
        if "compact-editorial" in classes:
            self.has_compact_editorial = True
        if tag == "details":
            self.has_details = True
        elif tag == "main":
            self.has_main = True
        elif tag == "meta" and attributes.get("name") == "viewport":
            self.has_viewport = True
        elif tag == "link":
            self.errors.append("external link resources are forbidden")
        elif tag == "script" and attributes.get("src"):
            self.errors.append("external scripts are forbidden")
        elif tag == "img":
            source = attributes.get("src", "")
            path = Path(source)
            if not self.assets_name:
                self.errors.append("images are forbidden in compact editorial output")
            elif path.is_absolute() or ".." in path.parts or not source.startswith(f"{self.assets_name}/"):
                self.errors.append("image paths must be confined to the sibling asset directory")


def _text(value):
    return html.escape(str(value), quote=True)


def _claim_text(value):
    return _text(value["text"])


def _source_attrs(value):
    windows = value.get("source_windows", [])
    joined = " ".join(windows)
    readable = ", ".join(windows)
    return f' data-source-windows="{_text(joined)}" title="Sources: {_text(readable)}"'


def _single_source_attrs(window):
    return _source_attrs({"source_windows": [window]})


def _window_start_seconds(window):
    start = window.split("-", 1)[0]
    hours, minutes = map(int, start.split(":"))
    return (hours * 60 + minutes) * 60


def _render_quote(visual):
    title = visual["title"]
    return (
        '<figure class="editorial-visual quote-visual">'
        f'<figcaption{_source_attrs(title)}>{_claim_text(title)}</figcaption>'
        f'<blockquote{_single_source_attrs(visual["source_window"])}>'
        f'{_text(visual["quote"])}</blockquote></figure>'
    )


def _is_compact_profile(blocks, metadata):
    text = "".join(
        block.get("text", "") if isinstance(block, dict) else getattr(block, "text", "")
        for block in blocks
    )
    cjk_count = sum("\u4e00" <= char <= "\u9fff" for char in text)
    latin_count = sum(char.isascii() and char.isalpha() for char in text)
    duration = metadata.get("duration_seconds")
    long_form = isinstance(duration, (int, float)) and duration > 3600
    if not long_form:
        long_form = len(blocks) > 20
    return long_form and cjk_count > 0 and cjk_count >= latin_count


def _relationship_is_cycle(items):
    if len(items) < 3:
        return False
    outgoing = {item.get("from"): item.get("to") for item in items}
    start = items[0].get("from")
    current = start
    visited = set()
    for _ in range(len(items)):
        if current in visited or current not in outgoing:
            return False
        visited.add(current)
        current = outgoing[current]
    return current == start and len(visited) == len(items)


def _compact_visual_body(visual):
    visual_type = visual["type"]
    items = visual.get("items", [])
    accent = (
        '<svg class="diagram-accent" viewBox="0 0 120 12" aria-hidden="true">'
        '<path d="M2 6H112"/><path d="m106 2 6 4-6 4"/></svg>'
    )
    if visual_type == "process":
        diagram_class = "flow-diagram" if len(items) <= 4 else "timeline-diagram"
        nodes = "".join(
            f'<div class="diagram-node"{_source_attrs(item)}><span>{index:02d}</span>'
            f'<strong>{_claim_text(item)}</strong></div>'
            for index, item in enumerate(items, start=1)
        )
        return f'{accent}<div class="{diagram_class}">{nodes}</div>'
    if visual_type == "comparison":
        nodes = "".join(
            f'<div{_source_attrs(item)}><span>{_text(item["label"])}</span>'
            f'<strong>{_text(item["value"])}</strong></div>'
            for item in items
        )
        return f'{accent}<div class="comparison-diagram">{nodes}</div>'
    if visual_type == "relationship":
        diagram_class = "flywheel-diagram" if _relationship_is_cycle(items) else "network-diagram"
        nodes = "".join(
            f'<div{_source_attrs(item)}><strong>{_text(item["from"])}</strong>'
            f'<span>{_text(item["label"])}</span><strong>{_text(item["to"])}</strong></div>'
            for item in items
        )
        return f'{accent}<div class="{diagram_class}">{nodes}</div>'
    if visual_type == "metrics":
        nodes = "".join(
            f'<div{_single_source_attrs(item["source_window"])}><strong>{_text(item["value"])}</strong>'
            f'<span>{_text(item["label"])}</span></div>'
            for item in items
        )
        return f'{accent}<div class="metrics-diagram">{nodes}</div>'
    nodes = "".join(
        f'<div{_source_attrs(item)}><span>{index:02d}</span><strong>{_claim_text(item)}</strong></div>'
        for index, item in enumerate(items, start=1)
    )
    return f'{accent}<div class="layered-diagram">{nodes}</div>'


def _render_compact_visual(visual):
    title = visual["title"]
    return (
        f'<figure class="editorial-visual {_text(visual["type"])}-visual">'
        f'<figcaption{_source_attrs(title)}>{_claim_text(title)}</figcaption>'
        f'{_compact_visual_body(visual)}</figure>'
    )


def _render_interpretation_items(items, class_name):
    return "".join(
        f'<article class="interpretation-card {class_name}"{_source_attrs(item)}>'
        f'<h3>{_text(item["title"])}</h3><p>{_text(item["text"])}</p></article>'
        for item in items
    )


def _render_interpretation_sections(manifest, language="zh-CN"):
    if manifest.get("version") != 2:
        return ""
    is_chinese = language.lower().startswith("zh")
    labels = (
        ("从内容到行动", "给 AI 应用开发者的启发", "需要验证的假设", "值得继续探索")
        if is_chinese
        else ("From insight to action", "For AI application developers", "Assumptions to validate", "Questions to explore")
    )
    takeaways = _render_interpretation_items(
        manifest["developer_takeaways"], "takeaway-card"
    )
    critical = _render_interpretation_items(
        manifest["critical_thinking"], "critical-card"
    )
    questions = _render_interpretation_items(
        manifest["further_questions"], "question-card"
    )
    return (
        '<section class="deep-interpretation">'
        f'<p class="section-label">{_text(labels[0])}</p>'
        f'<h2>{_text(labels[1])}</h2><div class="takeaway-grid">{takeaways}</div>'
        '<div class="reflection-grid">'
        f'<section><h2>{_text(labels[2])}</h2><div class="reflection-list">{critical}</div></section>'
        f'<section><h2>{_text(labels[3])}</h2><div class="reflection-list">{questions}</div></section>'
        '</div></section>'
    )


def _source_link(url, window, zh):
    if not url:
        return ""
    start = window.split("-")[0]
    target = source_time_url(url, _window_start_seconds(window))
    label = "查看原片" if zh else "Open original source"
    if target != url:
        label = f"原片 {start}" if zh else f"Open source at {start}"
    return (f'<a class="source" href="{_text(target)}" target="_blank" '
            f'rel="noopener noreferrer">{label} ↗</a>')


def _window_entries(blocks, report, url, zh, first_turn=None):
    """Display validated analysis, never the entire calibrated transcript."""
    report = report if isinstance(report, str) else ""
    sections, _ = split_report_sections(report)
    rows, _ = core_table_rows(report)
    records = {row[0]: row[1:] for row in rows}
    entries = {}
    for block in blocks:
        w = block.window
        heading, _, body = sections.get(w, "").partition("\n")
        title, claim, support = records.get(w, ("", "", ""))
        title = title or heading.split(w, 1)[-1].strip()
        match = re.search(r'(?:依据|原话)[：:]\s*[“"](.+?)[”"]', support)
        quote = ""
        if match and match[1] in block.text:
            label = "校对稿摘录" if zh else "Verified excerpt"
            quote = f'<blockquote><small>{label}</small>{_text(match[1])}</blockquote>'
        paragraphs = "".join(f"<p>{_text(p)}</p>" for p in body.split("\n\n") if p.strip())
        back = ""
        if first_turn and w in first_turn:
            label = "看本段访谈" if zh else "Read this exchange"
            back = f'<a class="exchange" href="#turn-{first_turn[w]}">{label} →</a>'
        entries[w] = (
            f'<details class="entry" id="time-{_text(w)}" data-window="{_text(w)}">'
            f'<summary><time>{_text(w)}</time><span>{_text(title or claim)}</span></summary>'
            f'<div>{quote}<strong>{_text(claim)}</strong>{paragraphs}'
            f'{_source_link(url, w, zh)}{back}</div></details>'
        )
    return entries


def _frame_html(frame, assets_name):
    if not frame:
        return ""
    return (
        '<figure class="source-frame">'
        f'<img src="{_text(assets_name)}/frames/{_text(frame["filename"])}" '
        f'width="{frame["width"]}" height="{frame["height"]}" '
        f'alt="{_text(frame["alt"])}" loading="lazy" decoding="async">'
        f'<figcaption>{_text(frame["caption"])}</figcaption></figure>'
    )


def _chapter_body(chapter, zh):
    cards = chapter.get("summary_cards")
    if cards:
        content = "".join(
            f'<article class="summary-card"{_source_attrs(card["text"])}>'
            f'<h3{_source_attrs(card["title"])}>{_claim_text(card["title"])}</h3>'
            f'<p>{_claim_text(card["text"])}</p></article>'
            for card in cards
        )
    else:
        s = chapter["summary"]
        content = f'<p class="plain"{_source_attrs(s)}>{_claim_text(s)}</p>'
    figures = "".join(
        (_render_quote(v) if v["type"] == "quote" else _render_compact_visual(v))
        for v in chapter["visuals"]
    )
    if not figures:
        content = f'<div class="editorial-insight">{content}</div>'
    evidence = "".join(
        f'<li><a href="#time-{_text(item["window"])}">'
        f'<time>{_text(item["window"])}</time>{_text(item["label"])}</a></li>'
        for item in chapter["evidence"]
    )
    if evidence:
        label = "本章论据" if zh else "Chapter evidence"
        evidence = f'<h3>{label}</h3><ul class="evidence">{evidence}</ul>'
    return f'<div class="summary-card-grid">{content}</div>{figures}{evidence}'


def _interview_view(edition, blocks, tr):
    if not edition:
        return "", "", "", {}
    if edition["transcript_digest"] != digest([vars(b) for b in blocks]):
        raise ValueError("精编稿与图文速览的校对稿不一致")
    chapters, roles = edition["chapters"], edition["roles"]
    label = tr("深度访谈精编", "Interview")
    nav, sections, first_turn = [], [], {}
    number = 0
    for i, chapter in enumerate(chapters, 1):
        name = _text(chapter["title"])
        parts = chapter["sections"]
        start = parts[0]["turns"][0]["window"][:5]
        end = parts[-1]["turns"][-1]["window"][-5:]
        nav.append(f'<a href="#interview-{i}"><small>{i:02}</small><span>{name}</span></a>')
        sections.append(
            f'<section class="talk-chapter" id="interview-{i}" data-index="{i}">'
            f'<div class="chapter-meta"><span>INTERVIEW {i:02}　 /　<time>{start} – {end}</time></span></div>'
            f'<h2>{name}</h2>'
        )
        if i == 1:
            note = tr("按主题精编，发言人由文字推断。时间以小时和分钟标注，引用前请核对录音。",
                      "Edited by topic. Speakers inferred from text. Times are HH:MM. Check audio before quoting.")
            if edition["translated"]:
                note = tr("中文译编 · ", "Chinese translation · ") + note
            if edition["gaps"]:
                note += " " + _text("、".join(edition["gaps"])) + tr(" 无可用转写。", " unavailable.")
            sections.append(f'<p class="editor-note">{note}</p>')
        for j, part in enumerate(parts, 1):
            sections.append(f'<h3><small>{i}.{j}</small> {_text(part["title"])}</h3>')
            for turn in part["turns"]:
                number += 1
                window = turn["window"]
                first_turn.setdefault(window, number)
                speaker = roles.get(turn["speaker"], turn["speaker"])
                style = "host" if speaker == roles["主持"] else "guest"
                if speaker in ("编注", "未定"):
                    style = "editor"
                source = blocks[turn["id"] - 1]
                if source.window != window:
                    raise ValueError("访谈来源时间窗不一致")
                original = highlight(source.text, turn["spans"])
                sections.append(
                    f'<article id="turn-{number}" class="turn {style}" tabindex="-1">'
                    f'<b>{_text(speaker)}</b><div><p class="speech">{_text(turn["text"])}</p>'
                    f'<div class="turn-tools"><details><summary>{tr("核对原文","Check source")}</summary>'
                    f'<p>{original}</p></details>'
                    f'<a href="#time-{_text(window)}"><time>{_text(window)}</time> {tr("解读","Analysis")} ↗</a>'
                    f'</div></div></article>'
                )
        prev = f'<a href="#interview-{i-1}">← {tr("上一章","Previous")}</a>' if i > 1 else ""
        nxt = (f'<a href="#interview-{i+1}">{tr("下一章","Next")} →</a>' if i < len(chapters)
               else f'<a href="#home">{tr("返回首页","Home")} ↑</a>')
        sections.append(f'<div class="chapter-foot">{prev}{nxt}</div></section>')
    link = f'<a id="talk-link" href="#interview">{label}</a>'
    menu = f'<nav class="talk-menu" aria-label="{label}">{"".join(nav)}</nav>'
    return link, menu, f'<section id="interview" aria-label="{label}">{"".join(sections)}</section>', first_turn


def _render_page(blocks, timeline_report, metadata, media_source, manifest,
                 frames_by_chapter, assets_name, edition):
    scripts = Path(__file__).parent
    css = (scripts / "reader.css").read_text(encoding="utf-8")
    js = (scripts / "reader.js").read_text(encoding="utf-8")
    sync = (scripts / "reader_sync.js").read_text(encoding="utf-8")
    js = js.replace("/* reader_sync */", sync)
    project, publishable = _sync_config()
    default_language = "zh-CN" if re.search(r"[\u4e00-\u9fff]", manifest["overview"]["text"]) else "en"
    language = metadata.get("language") or default_language
    zh = language.lower().startswith("zh")

    def tr(cn, en):
        return cn if zh else en

    title = _text(metadata.get("title") or tr("图文解读", "Visual brief"))
    url = media_source.get("url")
    talk_link, talk_menu, interview, first_turn = _interview_view(edition, blocks, tr)
    entries = _window_entries(blocks, timeline_report, url, zh, first_turn)
    placeholder = (tr("搜索章节、解读、访谈或笔记…", "Search chapters, analysis, interview or notes…")
                   if edition else tr("搜索章节、解读或笔记…", "Search chapters, analysis or notes…"))
    one_line = manifest.get("one_line_overview", manifest["overview"])
    overview = manifest["overview"]
    lead = "" if one_line == overview else f'<p{_source_attrs(overview)}>{_claim_text(overview)}</p>'
    insights = "".join(
        f'<li{_source_attrs(item)}><b>{i:02d}</b><p>{_claim_text(item)}</p></li>'
        for i, item in enumerate(manifest["core_insights"], 1)
    )
    chapters = manifest["chapters"]
    tiles, links, sections = [], [], []
    for i, chapter in enumerate(chapters, 1):
        windows = chapter["source_windows"]
        span = windows[0].split("-")[0] + " – " + windows[-1].split("-")[1]
        name = _claim_text(chapter["title"])
        attrs = _source_attrs(chapter["title"])
        cards = chapter.get("summary_cards")
        teaser = ""
        if cards:
            caption = cards[0]["title"]
            teaser = f'<span class="teaser"{_source_attrs(caption)}>{_claim_text(caption)}</span>'
        tiles.append(
            f'<article class="tile theme-{(i-1)%5}" data-index="{i}">'
            f'<a href="#read-{i}" class="pick"><span class="id"><b>{i:02d}</b>'
            f'<time>{span}</time></span><span class="pic" aria-hidden="true"></span>'
            f'<h2{attrs}>{name}</h2>{teaser}'
            f'<span class="enter">↗　{tr("读本章","Read")}</span></a></article>'
        )
        links.append(
            f'<a href="#read-{i}"><small>{i:02d}</small><span>{name}</span></a>'
        )
        previous = (f'<a href="#read-{i-1}">← {tr("上一章","Previous")}</a>' if i > 1 else "")
        following = (f'<a href="#read-{i+1}">{tr("下一章","Next")} →</a>'
                     if i < len(chapters) else f'<a href="#ideas">{tr("核心观点","Core insights")} →</a>')
        frame = _frame_html(frames_by_chapter.get(chapter["id"]), assets_name)
        times = "".join(entries[w] for w in windows)
        sections.append(
            f'<section class="chapter-section" id="read-{i}" data-index="{i}">'
            f'<div class="chapter-meta"><span>CHAPTER {i:02d}　 /　{span}</span>'
            f'{_source_link(url, windows[0], zh)}</div>'
            f'<h2{attrs}>{name}</h2><div class="copy">{frame}{_chapter_body(chapter, zh)}</div>'
            f'<div class="timeline"><h3>{tr("时间段解读","Timeline")} · {len(windows)}</h3>{times}</div>'
            f'<div class="chapter-foot">{previous}{following}</div></section>'
        )
    nav = "".join(links)
    profile = "compact-editorial" if not assets_name else "standard"
    # Keep saved notes separate when different episodes have the same title.
    identity = hashlib.sha256()
    for block in blocks:
        identity.update((block.window + "\0" + block.text + "\0").encode("utf-8"))
    return f"""<!doctype html>
<html lang="{_text(language)}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src {project}; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title}</title><style>{css}</style></head>
<body class="{profile}" data-report="{identity.hexdigest()[:24]}">
<a href="#main" class="skip">{tr("跳至正文","Skip to content")}</a>
<svg width="0" height="0" class="defs" aria-hidden="true"><symbol id="bookmark" viewBox="0 0 24 24"><path d="M6 4h12v17l-6-4-6 4Z"/></symbol></svg>
<header class="mast"><div>
<a class="brand" href="#home"><span id="logo"></span>{tr("切片","Slices")}</a>
<nav><a href="#home">{tr("首页","Home")}</a><a id="reading" href="#read-1">{tr("章节精读","Read")}</a>
{talk_link}<a class="enhance" href="#atlas">{tr("知识探索","Explore")}</a></nav>
<button class="enhance search" aria-label="{tr("搜索","Search")}"><svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg></button>
<button class="enhance" id="sync-open" aria-label="{tr("同步与备份","Sync and backup")}" aria-haspopup="dialog">
<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M6 18a5 5 0 0 1-1-10 7 7 0 0 1 13 1 4.5 4.5 0 0 1 0 9M12 21V11m-4 4 4-4 4 4"/></svg><span>{tr("同步","Sync")}</span></button>
{f'<a class="original" href="{_text(url)}" rel="noopener noreferrer" target="_blank">{tr("原片","Source")} ↗</a>' if url else ""}
</div></header>
<main id="main" tabindex="-1">
<section id="home">
<div class="intro"><div><h1>{title}</h1><p class="one-line-overview"{_source_attrs(one_line)}>{_claim_text(one_line)}</p></div>
<div class="tools enhance"><button id="all" aria-pressed="true">{tr("图文章节" if edition else "全部章节","Brief" if edition else "All")} {len(chapters)}</button>
<button id="saved">{tr("收藏","Saved")}</button><button id="layout">{tr("列表","List")}</button></div></div>
<div id="wall" class="count-{min(5,len(chapters))}">{"".join(tiles)}</div>
<div id="saved-talks" hidden></div>
<p id="empty" hidden>{tr("还没有收藏，点击卡片右上角的书签即可收藏。","Choose a bookmark on a chapter to save it.")}</p>
<section id="ideas"><h2>{tr("核心观点","Core insights")}</h2>{lead}<ol class="insight-grid">{insights}</ol></section>
{_render_interpretation_sections(manifest, language)}
</section>
<section id="atlas" class="enhance">
<p class="eyebrow">{tr("知识探索","Topic atlas")}　 /　{len(chapters)} {tr("个章节","chapters")}</p>
<h1>{title}</h1><div class="canvas"><div id="map"></div><section id="feature" aria-live="polite"></section></div>
<div id="topics">{nav}</div></section>
<section id="reader">
<aside class="rail"><div id="wire"></div><strong>{title}</strong>
<h2>{tr("章节目录","Chapter navigation")}</h2><nav>{nav}</nav>{talk_menu}<a href="#ideas">{tr("核心观点","Core insights")} ↗</a></aside>
<div class="center">
<details class="mobile-chapter-nav"><summary>{tr("章节目录","Chapter navigation")}</summary><nav>{nav}</nav>{talk_menu}</details>
<div class="tabs enhance"><button data-mode="copy">{tr("章节精读","Current chapter")}</button>
<button data-mode="timeline">{tr("时间段解读","Timeline")}</button><button data-mode="notes">{tr("我的笔记","Notes")}</button>
<button id="font" aria-label="{tr("调整字号","Text size")}">Aa</button></div>
<div class="chapter-stack">{"".join(sections)}{interview}</div>
</div>
<aside class="margin enhance"><div class="proof"><strong>{tr("阅读旁注","Sources")}</strong><div id="proof"></div></div>
<div id="notes"><label for="note">{tr("本章笔记","Chapter notes")}</label>
<textarea rows="6" id="note" maxlength="100000" placeholder="{tr("记下你的想法…","Write a note…")}"></textarea>
<div><small role="status" id="status"></small><button id="export">{tr("导出笔记","Export")}</button></div></div></aside>
</section></main>
<dialog id="find"><form method="dialog"><input type="search" placeholder="{placeholder}" aria-label="{tr("搜索","Search")}"><button aria-label="{tr("关闭","Close")}">×</button></form><div id="hits"></div></dialog>
<dialog id="refs"><form method="dialog"><strong>{tr("来源时间段","Source windows")}</strong><button aria-label="{tr("关闭","Close")}">×</button></form><div id="sources"></div></dialog>
<dialog id="sync" aria-labelledby="sync-title" data-project="{project}" data-publishable="{publishable}">
<header><h2 id="sync-title">{tr("同步与备份","Sync and backup")}</h2><button id="sync-close" aria-label="{tr("关闭","Close")}">×</button></header>
<p id="sync-state" role="status"></p><p id="sync-detail"></p>
<form id="sync-login">
<p>{tr("登录后仅同步本篇的收藏、笔记和定位编号。无需登录即可离线阅读和备份。","Sign in to sync bookmarks, notes and identifiers for this report. Offline reading and backups require no account.")}</p>
<label>{tr("阅读器邮箱","Reader email")}<input id="sync-email" type="email" autocomplete="username" required></label>
<label>{tr("阅读器密码","Reader password")}<input id="sync-password" type="password" autocomplete="current-password" required minlength="6"></label>
<label id="merge-label"><input type="checkbox" id="merge-guest"> {tr("合并并上传当前本机收藏和笔记","Merge and upload local bookmarks and notes")}</label>
<div class="sync-actions"><button class="primary" type="submit">{tr("登录并同步","Sign in and sync")}</button>
<button id="sync-register" type="button">{tr("注册阅读账号","Sign up")}</button></div>
<small>{tr("请为阅读器设置独立密码。默认邮件仅发给 Supabase 项目成员，其他邮箱请联系管理员开通。","Use a separate reader password. Default email delivery is limited to Supabase team members. Contact the owner for access.")}</small>
<small>{tr("同步服务","Sync host")} · {project[8:]}</small>
</form>
<section id="sync-account" hidden><label><input type="checkbox" id="sync-auto"> {tr("自动同步","Automatic sync")}</label>
<div class="sync-actions"><button id="sync-now" class="primary">{tr("立即同步","Sync now")}</button><button id="sync-out">{tr("退出登录","Sign out")}</button></div></section>
<section id="sync-conflicts"></section>
<section><h3>{tr("本篇备份","Report backup")}</h3>
<p>{tr("JSON 文件包含明文笔记和收藏。恢复时合并收藏，保留不同版本的笔记。","JSON includes plain-text notes and bookmarks. Restore merges bookmarks and retains differing notes.")}</p>
<div class="sync-actions"><button id="sync-export">{tr("导出 JSON","Export JSON")}</button><button id="sync-import">{tr("恢复 JSON","Restore JSON")}</button></div>
<input id="sync-file" type="file" accept=".json,application/json" hidden><p id="sync-message" role="status"></p></section>
</dialog>
<script>{js}</script></body></html>"""


def _sync_config():
    project = os.environ.get("SLICES_SUPABASE_URL")
    public_key = os.environ.get("SLICES_SUPABASE_PUBLISHABLE_KEY")
    if project is None and public_key is None:
        return ("https://vulkokptrcqdwmnfxgut.supabase.co",
                "sb_publishable_kRyeh38vDC1VEJcjYC-6DQ_IQL0XYaN")
    if not (re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co", project or "")
            and re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]{20,100}", public_key or "")):
        raise VisualStageError("Supply a Supabase project URL and its publishable key together")
    return project, public_key


def _validate_staged_html(path, assets_name=None):
    content = path.read_text(encoding="utf-8")
    validator = _OfflineHTMLValidator(assets_name)
    validator.feed(content)
    if not content.lower().startswith("<!doctype html>"):
        validator.errors.append("HTML doctype is missing")
    if '<meta charset="utf-8">' not in content.lower():
        validator.errors.append("UTF-8 charset is missing")
    if not validator.has_viewport:
        validator.errors.append("viewport metadata is missing")
    if not validator.has_main or (not validator.has_details and not validator.has_compact_editorial):
        validator.errors.append("core semantic reader content is missing")
    if validator.errors:
        raise VisualStageError(f"visual static validation failed: {'; '.join(validator.errors)}")


def _remove_path(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _stage_frame_assets(frame_assets, blocks, manifest, staged_assets):
    if not frame_assets:
        return {}
    known_windows = {block.window for block in blocks}
    chapter_windows = {
        chapter["id"]: set(chapter["source_windows"])
        for chapter in manifest["chapters"]
    }
    frames_by_chapter = {}
    for index, record in enumerate(frame_assets, start=1):
        chapter_id = record.get("chapter_id")
        source_window = record.get("source_window")
        source = Path(record.get("path", ""))
        if chapter_id not in chapter_windows or source_window not in known_windows:
            raise VisualStageError("visual frame references an unknown chapter or source window")
        if source_window not in chapter_windows[chapter_id]:
            raise VisualStageError("visual frame source window does not belong to its chapter")
        if not source.is_file() or source.stat().st_size == 0 or source.suffix.lower() != ".webp":
            raise VisualStageError("visual frame must be a non-empty WebP file")
        width = record.get("width")
        height = record.get("height")
        if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
            raise VisualStageError("visual frame dimensions must be positive integers")
        start_label, end_label = source_window.split("-", 1)
        filename = (
            f"{index:03d}_{start_label.replace(':', '-')}_"
            f"{end_label.replace(':', '-')}.webp"
        )
        shutil.copy2(source, staged_assets / "frames" / filename)
        frames_by_chapter[chapter_id] = {
            "filename": filename,
            "width": width,
            "height": height,
            "alt": record.get("alt", chapter_id),
            "caption": record.get("caption", chapter_id),
        }
    return frames_by_chapter


def _publish_staged(staged_html, staged_assets, destination, assets_dir, stage_root):
    backup_html = stage_root / "previous.html"
    backup_assets = stage_root / "previous_assets"
    had_html = destination.exists()
    had_assets = assets_dir.exists()
    published_html = False
    published_assets = False
    try:
        if had_html:
            os.replace(destination, backup_html)
        if had_assets:
            os.replace(assets_dir, backup_assets)
        os.replace(staged_assets, assets_dir)
        published_assets = True
        os.replace(staged_html, destination)
        published_html = True
    except OSError as exc:
        if published_html:
            _remove_path(destination)
        if published_assets:
            _remove_path(assets_dir)
        try:
            if had_assets and backup_assets.exists():
                os.replace(backup_assets, assets_dir)
            if had_html and backup_html.exists():
                os.replace(backup_html, destination)
        except OSError as rollback_exc:
            raise VisualStageError(
                f"visual publication failed and rollback failed: {rollback_exc}"
            ) from exc
        raise VisualStageError(f"visual publication failed: {exc}") from exc


def _publish_compact_html(staged_html, destination, assets_dir, stage_root):
    backup_html = stage_root / "previous.html"
    backup_assets = stage_root / "previous_assets"
    had_html = destination.exists()
    had_assets = assets_dir.exists()
    published_html = False
    try:
        if had_html:
            os.replace(destination, backup_html)
        if had_assets:
            os.replace(assets_dir, backup_assets)
        os.replace(staged_html, destination)
        published_html = True
    except OSError as exc:
        if published_html:
            _remove_path(destination)
        try:
            if had_assets and backup_assets.exists():
                os.replace(backup_assets, assets_dir)
            if had_html and backup_html.exists():
                os.replace(backup_html, destination)
        except OSError as rollback_exc:
            raise VisualStageError(
                f"visual publication failed and rollback failed: {rollback_exc}"
            ) from exc
        raise VisualStageError(f"visual publication failed: {exc}") from exc


def render_visual_brief(*, calibrated_transcript_blocks, validated_timeline_report,
                        trusted_metadata, media_source, manifest, output_destination,
                        frame_assets=None, edition=None):
    destination = Path(output_destination)
    assets_dir = destination.with_name(f"{destination.stem}_assets")
    try:
        stage_root = Path(tempfile.mkdtemp(prefix=f".{destination.stem}-", dir=destination.parent))
    except OSError as exc:
        raise VisualStageError(f"visual staging failed: {exc}") from exc
    try:
        blocks = validate_visual_brief(calibrated_transcript_blocks, manifest, media_source)
        staged_html = stage_root / destination.name
        compact = _is_compact_profile(blocks, trusted_metadata)
        # An offline interview replay may lack the video used for the first render.
        # Never replace a frame-bearing reader with a partial or text-only version.
        if edition and assets_dir.is_dir():
            existing = {p.name.split("_", 1)[-1] for p in (assets_dir / "frames").glob("*.webp")}
            incoming = {f["source_window"].replace("-", "_").replace(":", "-") + ".webp"
                        for f in frame_assets or []}
            if existing - incoming:
                raise VisualStageError("未能恢复原有视频帧，已保留图文速览。请指定 --visual-video-input 或另选输出目录。")
        if compact:
            if any(
                not isinstance(chapter.get("summary_cards"), list)
                or not 3 <= len(chapter["summary_cards"]) <= 5
                for chapter in manifest["chapters"]
            ):
                raise VisualStageError(
                    "compact editorial output requires 3-5 interpretive summary cards per chapter"
                )
            if frame_assets:
                raise VisualStageError("compact editorial output rejects frame assets")
            if any(
                visual.get("type") == "quote"
                for chapter in manifest["chapters"]
                for visual in chapter.get("visuals", [])
            ):
                raise VisualStageError("compact editorial output rejects quote visuals")
            if any("frame_priority" in chapter for chapter in manifest["chapters"]):
                raise VisualStageError("compact editorial output rejects frame_priority")
            staged_html.write_text(
                _render_page(blocks, validated_timeline_report, trusted_metadata,
                             media_source, manifest, {}, None, edition),
                encoding="utf-8",
            )
            _validate_staged_html(staged_html)
            _publish_compact_html(staged_html, destination, assets_dir, stage_root)
            return VisualBriefResult(destination, None)
        staged_assets = stage_root / assets_dir.name
        (staged_assets / "frames").mkdir(parents=True)
        frames_by_chapter = _stage_frame_assets(frame_assets, blocks, manifest, staged_assets)
        staged_html.write_text(
            _render_page(
                blocks,
                validated_timeline_report,
                trusted_metadata,
                media_source,
                manifest,
                frames_by_chapter,
                assets_dir.name,
                edition,
            ),
            encoding="utf-8",
        )
        _validate_staged_html(staged_html, assets_dir.name)
        _publish_staged(staged_html, staged_assets, destination, assets_dir, stage_root)
        return VisualBriefResult(destination, assets_dir)
    except (ManifestValidationError, KeyError, TypeError, ValueError) as exc:
        raise VisualStageError(f"visual validation failed: {exc}") from exc
    except OSError as exc:
        raise VisualStageError(f"visual rendering failed: {exc}") from exc
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
