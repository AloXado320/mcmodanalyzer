import html
import json
import re

# Pure-ASCII Unicode escape so file encoding never corrupts the section sign
SECTION_SIGN = "\u00a7"
MC_COLOR_PATTERN = re.compile(rf"{SECTION_SIGN}[0-9a-fk-or]", re.IGNORECASE)
MC_SPLIT_PATTERN = re.compile(rf"({SECTION_SIGN}[0-9a-fk-or])", re.IGNORECASE)
PLACEHOLDER_PATTERN = re.compile(r"^(\$\{[^}]+\}|@[^@]+@)$")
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
    "Class (RML)": "ModLoader (RML)",
    "Filename": "Filename",
    "Invalid Archive": "Invalid Archive",
}

QUILT_AUTHOR_ROLES = {"author", "owner", "creator", "developer", "lead"}


def get_loader_display_name(parsed_source: str, friendly: bool = True) -> str:
    if not friendly or not parsed_source:
        return parsed_source
    if parsed_source in LOADER_DISPLAY_NAMES:
        return LOADER_DISPLAY_NAMES[parsed_source]
    if parsed_source.lower().endswith(".info"):
        return "Forge (Legacy)"
    return parsed_source


def sanitize_toml(text: str) -> str:
    """
    Normalize multiline/triple-quoted TOML strings ('''...''' and \"\"\"...\"\"\") into
    standard single-line TOML basic strings so legacy parsers (e.g. uiri/toml) do not fail
    on inline comments after closing quotes, embedded apostrophes, or single-line triple quotes.
    """
    out = []
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]

        # Preserve full-line and inline comments outside strings
        if ch == "#":
            end = text.find("\n", i)
            if end == -1:
                out.append(text[i:])
                break
            out.append(text[i:end])
            i = end
            continue

        # Multiline literal string: '''...'''
        if text[i : i + 3] == "'''":
            i += 3
            if i < n and text[i] == "\n":
                i += 1
            content = []
            while i < n:
                if text[i : i + 3] == "'''":
                    quote_count = 3
                    while i + quote_count < n and text[i + quote_count] == "'":
                        quote_count += 1
                    extra = min(quote_count - 3, 2)
                    if extra:
                        content.append("'" * extra)
                    i += 3 + extra
                    break
                content.append(text[i])
                i += 1

            out.append(json.dumps("".join(content), ensure_ascii=False))

            # Strip trailing inline comment on the closing line (breaks legacy toml)
            ws_end = i
            while ws_end < n and text[ws_end] in (" ", "\t"):
                ws_end += 1
            if ws_end < n and text[ws_end] == "#":
                nl = text.find("\n", ws_end)
                i = n if nl == -1 else nl
            continue

        # Multiline basic string: """..."""
        if text[i : i + 3] == '"""':
            i += 3
            if i < n and text[i] == "\n":
                i += 1
            parts = []
            while i < n:
                c = text[i]
                if c == "\\":
                    # Line-ending backslash trims newline and leading whitespace
                    j = i + 1
                    while j < n and text[j] in (" ", "\t"):
                        j += 1
                    if j < n and text[j] == "\n":
                        j += 1
                        while j < n and text[j] in (" ", "\t", "\n", "\r"):
                            j += 1
                        i = j
                        continue
                    if i + 1 < n:
                        nxt = text[i + 1]
                        if nxt in ('"', "\\", "b", "t", "n", "f", "r"):
                            parts.append("\\" + nxt)
                            i += 2
                            continue
                        if nxt == "u" and i + 5 < n:
                            parts.append(text[i : i + 6])
                            i += 6
                            continue
                        if nxt == "U" and i + 9 < n:
                            parts.append(text[i : i + 10])
                            i += 10
                            continue
                    parts.append("\\\\")
                    i += 1
                    continue

                if text[i : i + 3] == '"""':
                    quote_count = 3
                    while i + quote_count < n and text[i + quote_count] == '"':
                        quote_count += 1
                    extra = min(quote_count - 3, 2)
                    if extra:
                        parts.append('\\"' * extra)
                    i += 3 + extra
                    break

                if c == '"':
                    parts.append('\\"')
                elif c == "\n":
                    parts.append("\\n")
                elif c == "\r":
                    parts.append("\\r")
                elif c == "\t":
                    parts.append("\\t")
                elif ord(c) < 0x20:
                    parts.append(f"\\u{ord(c):04x}")
                else:
                    parts.append(c)
                i += 1

            out.append('"' + "".join(parts) + '"')

            ws_end = i
            while ws_end < n and text[ws_end] in (" ", "\t"):
                ws_end += 1
            if ws_end < n and text[ws_end] == "#":
                nl = text.find("\n", ws_end)
                i = n if nl == -1 else nl
            continue

        # Single-line basic string: "..."
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                i += 1
                if c == "\\" and i < n:
                    out.append(text[i])
                    i += 1
                elif c in ('"', "\n"):
                    break
            continue

        # Single-line literal string: '...'
        if ch == "'":
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                i += 1
                if c in ("'", "\n"):
                    break
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def is_valid_metadata_value(value) -> bool:
    if not value or not isinstance(value, str):
        return False
    cleaned = strip_mc_colors(value).strip()
    if not cleaned or cleaned.upper() in ("NONE", "NULL", "UNKNOWN", "N/A"):
        return False
    if PLACEHOLDER_PATTERN.match(cleaned):
        return False
    return True


def fix_curseforge_url(url: str) -> str:
    prefixes = (
        "http://minecraft.curseforge.com/projects/",
        "https://minecraft.curseforge.com/projects/",
    )
    if url.startswith(prefixes):
        project_name = url.rstrip("/").split("/")[-1]
        return f"https://www.curseforge.com/minecraft/mc-mods/{project_name}"
    return url


def ensure_https(url: str) -> str:
    if url and not url.startswith(("http://", "https://")):
        return f"https://{url}"
    return url


def infer_issues_url(url: str) -> str:
    if url and url.startswith("https://github.com/"):
        return f"{url.rstrip('/')}/issues"
    return ""


def resolve_manifest_version(jar_file) -> str:
    if "META-INF/MANIFEST.MF" not in jar_file.namelist():
        return ""
    spec_version = ""
    try:
        with jar_file.open("META-INF/MANIFEST.MF") as manifest_file:
            for raw_line in manifest_file:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if line.startswith("Implementation-Version:"):
                    val = line.split(":", 1)[1].strip()
                    if is_valid_metadata_value(val):
                        return val
                elif line.startswith("Specification-Version:") and not spec_version:
                    val = line.split(":", 1)[1].strip()
                    if is_valid_metadata_value(val):
                        spec_version = val
    except Exception:
        return ""
    return spec_version


def find_fallback_icon(jar_file) -> str:
    for file_info in jar_file.infolist():
        if file_info.filename.startswith("assets/") and file_info.filename.endswith("/icon.png"):
            return file_info.filename
    return ""


def normalize_icon_field(icon_value) -> str:
    if isinstance(icon_value, str):
        return icon_value.replace("\\", "/").lstrip("/")
    if isinstance(icon_value, dict) and icon_value:
        try:
            best_key = max(icon_value.keys(), key=lambda k: int(k))
            return str(icon_value[best_key]).replace("\\", "/").lstrip("/")
        except (ValueError, TypeError):
            return str(next(iter(icon_value.values()))).replace("\\", "/").lstrip("/")
    return ""


def normalize_license_field(license_value) -> str:
    if isinstance(license_value, list):
        return ", ".join(str(item) for item in license_value if item)
    return str(license_value) if license_value else ""


def normalize_authors_field(authors_value) -> str:
    if isinstance(authors_value, str):
        return authors_value
    if isinstance(authors_value, list):
        names = []
        for author in authors_value:
            if isinstance(author, dict) and "name" in author:
                names.append(str(author["name"]))
            elif author:
                names.append(str(author))
        return ", ".join(names)
    return ""


def split_quilt_contributors(contributors_value):
    """Split Quilt metadata.contributors into (authors_str, contributors_str)."""
    if isinstance(contributors_value, dict):
        authors = []
        contributors = []
        for person, roles in contributors_value.items():
            role_list = roles if isinstance(roles, list) else [roles]
            role_tokens = [str(r).strip() for r in role_list if r]
            is_author = any(
                any(keyword in token.lower() for keyword in QUILT_AUTHOR_ROLES)
                for token in role_tokens
            )
            if is_author:
                authors.append(str(person))
            else:
                role_suffix = f" ({', '.join(role_tokens)})" if role_tokens else ""
                contributors.append(f"{person}{role_suffix}")
        return ", ".join(authors), ", ".join(contributors)

    return "", normalize_authors_field(contributors_value)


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
