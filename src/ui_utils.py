from __future__ import annotations

import html
import re

# Pure-ASCII Unicode escape so file encoding never corrupts the section sign
SECTION_SIGN = "\u00a7"
MC_COLOR_PATTERN = re.compile(rf"{SECTION_SIGN}[0-9a-fk-or]", re.IGNORECASE)
MC_SPLIT_PATTERN = re.compile(rf"({SECTION_SIGN}[0-9a-fk-or])", re.IGNORECASE)
URL_SPLIT_PATTERN = re.compile(r"(https?://[^\s<>\"']+)", re.IGNORECASE)

MC_COLOR_MAP = {
    "0": "#000000",  # Black
    "1": "#0000aa",  # Dark Blue
    "2": "#00aa00",  # Dark Green
    "3": "#00aaaa",  # Dark Aqua
    "4": "#aa0000",  # Dark Red
    "5": "#aa00aa",  # Dark Purple
    "6": "#ffaa00",  # Gold
    "7": "#aaaaaa",  # Gray
    "8": "#555555",  # Dark Gray
    "9": "#5555ff",  # Blue
    "a": "#55ff55",  # Green
    "b": "#55ffff",  # Aqua
    "c": "#ff5555",  # Red
    "d": "#ff55ff",  # Light Purple
    "e": "#ffff55",  # Yellow
    "f": "#ffffff",  # White
}

LOADER_DISPLAY_NAMES = {
    "fabric.mod.json": "Fabric",
    "quilt.mod.json": "Quilt",
    "neoforge.mods.toml": "NeoForge",
    "mods.toml": "Forge",
    "mcmod.info": "Forge (Legacy)",
    "fml_cache_annotation.json": "Forge (FML Cache)",
    "litemod.json": "LiteLoader",
    "riftmod.json": "Rift",
    "plugin.yml": "Spigot",
    "paper-plugin.yml": "Paper",
    "sponge_plugins.json": "Sponge",
    "horizon-mod.toml": "Horizon",
    "velocity-plugin.json": "Velocity",
    "bungee.yml": "BungeeCord",
    "Class (RML)": "ModLoader (RML)",
    "Filename": "Filename",
    "Invalid Archive": "Invalid Archive",
}


def get_loader_display_name(
    parsed_source: str, friendly: bool = True, custom_friendly: str = ""
) -> str:
    if not friendly:
        return parsed_source
    if custom_friendly:
        return custom_friendly
    if not parsed_source:
        return parsed_source
    if parsed_source in LOADER_DISPLAY_NAMES:
        return LOADER_DISPLAY_NAMES[parsed_source]
    if parsed_source.lower().endswith(".info"):
        return "Forge (Legacy)"
    if parsed_source.lower().endswith(".class"):
        return "Forge (Class)"
    return parsed_source


def has_mc_colors(text: str) -> bool:
    return bool(text and MC_COLOR_PATTERN.search(text))


def strip_mc_colors(text: str) -> str:
    return MC_COLOR_PATTERN.sub("", text) if text else ""


def get_sort_name(name: str, ignore_definite: bool = False) -> str:
    clean = strip_mc_colors(name).strip()
    if ignore_definite and clean.lower().startswith("the "):
        clean = clean[4:]
    return clean.lower()


def _trim_url_trailing_punctuation(raw_url: str):
    """Separate trailing sentence punctuation from a detected URL."""
    url = raw_url
    trailing = ""
    while url:
        last = url[-1]
        if last in ".,;:!?":
            trailing = last + trailing
            url = url[:-1]
        elif last == ")" and url.count(")") > url.count("("):
            trailing = last + trailing
            url = url[:-1]
        elif last == "]" and url.count("]") > url.count("["):
            trailing = last + trailing
            url = url[:-1]
        elif last == "}" and url.count("}") > url.count("{"):
            trailing = last + trailing
            url = url[:-1]
        else:
            break
    return url, trailing


def _render_text_segment(
    text: str,
    preserve_newlines: bool = False,
    linkify: bool = False,
    span_style: str = "",
) -> str:
    def wrap_plain(chunk: str) -> str:
        if not chunk:
            return ""
        escaped = html.escape(chunk)
        if preserve_newlines:
            escaped = escaped.replace("\n", "<br>")
        if span_style:
            return f'<span style="{span_style}">{escaped}</span>'
        return escaped

    if not linkify or "http" not in text.lower():
        return wrap_plain(text)

    result = []
    for piece in URL_SPLIT_PATTERN.split(text):
        if not piece:
            continue
        if URL_SPLIT_PATTERN.fullmatch(piece):
            url, trailing = _trim_url_trailing_punctuation(piece)
            if url:
                safe_url = html.escape(url, quote=True)
                result.append(
                    f'<a href="{safe_url}" style="text-decoration: underline; color: #4ea1ff;">{safe_url}</a>'
                )
            if trailing:
                result.append(wrap_plain(trailing))
        else:
            result.append(wrap_plain(piece))
    return "".join(result)


def mc_colors_to_html(
    color_text: str,
    preserve_newlines: bool = False,
    linkify: bool = False,
) -> str:
    if not color_text:
        return ""

    current_color = None
    is_bold = is_italic = is_underline = is_strikethrough = False

    parts = MC_SPLIT_PATTERN.split(color_text)
    html_parts = []

    for part in parts:
        if len(part) == 2 and part[0] == SECTION_SIGN:
            code = part[1].lower()
            if code in MC_COLOR_MAP:
                current_color = MC_COLOR_MAP[code]
                is_bold = is_italic = is_underline = is_strikethrough = False
            elif code == "l":
                is_bold = True
            elif code == "o":
                is_italic = True
            elif code == "n":
                is_underline = True
            elif code == "m":
                is_strikethrough = True
            elif code == "r":
                current_color = None
                is_bold = is_italic = is_underline = is_strikethrough = False
        elif part:
            styles = []
            if current_color:
                styles.append(f"color: {current_color};")
            if is_bold:
                styles.append("font-weight: bold;")
            if is_italic:
                styles.append("font-style: italic;")
            decorations = []
            if is_underline:
                decorations.append("underline")
            if is_strikethrough:
                decorations.append("line-through")
            if decorations:
                styles.append(f"text-decoration: {' '.join(decorations)};")

            html_parts.append(
                _render_text_segment(
                    part,
                    preserve_newlines=preserve_newlines,
                    linkify=linkify,
                    span_style=" ".join(styles),
                )
            )

    return "".join(html_parts)


def format_display_html(
    text: str,
    enable_colors: bool = False,
    preserve_newlines: bool = False,
    linkify: bool = False,
) -> str:
    if not text:
        return ""
    if enable_colors and has_mc_colors(text):
        return mc_colors_to_html(text, preserve_newlines=preserve_newlines, linkify=linkify)
    clean = strip_mc_colors(text)
    return _render_text_segment(clean, preserve_newlines=preserve_newlines, linkify=linkify)

def group_entries_by_source(entries: list) -> list:
    """Group mod entries by metadata source file, preserving discovery order."""
    grouped = []
    index_map = {}
    for mod_info in entries:
        src = mod_info.get("parsed", "")
        if src not in index_map:
            index_map[src] = len(grouped)
            grouped.append((src, [mod_info]))
        else:
            grouped[index_map[src]][1].append(mod_info)
    return grouped
