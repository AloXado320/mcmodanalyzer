from __future__ import annotations

import json
import os
import re
import zipfile

from src.lib import json_repair

# Optional TOML support (prefer stdlib tomllib -> tomli -> legacy toml)
_toml_loader = None
HAS_TOML = False
for _mod_name in ("tomllib", "tomli", "toml"):
    try:
        _toml_loader = __import__(_mod_name)
        HAS_TOML = True
        break
    except ImportError:
        continue

# Optional YAML support (required for Spigot/Paper plugins)
try:
    import yaml
    HAS_YAML = True
except ImportError:
    yaml = None
    HAS_YAML = False


SUPPORTED_EXTENSIONS = (
    ".jar",
    ".zip",
    ".litemod",
    ".hmod",
    ".jar.disabled",
    ".zip.disabled",
    ".litemod.disabled",
    ".hmod.disabled",
)

_MC_COLOR_RE = re.compile(r"\u00a7[0-9a-fk-or]", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"^(\$\{[^}]+\}|@[^@]+@)$")


def is_supported_file(filename: str) -> bool:
    return filename.lower().endswith(SUPPORTED_EXTENSIONS)


def is_valid_metadata_value(value) -> bool:
    if not value or not isinstance(value, str):
        return False
    cleaned = _MC_COLOR_RE.sub("", value).strip()
    if not cleaned or cleaned.upper() in ("NONE", "NULL", "UNKNOWN", "N/A"):
        return False
    if _PLACEHOLDER_RE.match(cleaned):
        return False
    return True


# ------------------------------------------------------------------
# Shared metadata field helpers
# ------------------------------------------------------------------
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
        parts = [p for p in url[len("https://github.com/"):].split("/") if p]
        if len(parts) >= 2:
            return f"https://github.com/{parts[0]}/{parts[1]}/issues"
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


# ------------------------------------------------------------------
# Archive & format readers (JSON, TOML, YAML, icons)
# ------------------------------------------------------------------
def find_entry_case_insensitive(jar_file: zipfile.ZipFile, target_path: str):
    """Return the exact archive member name matching target_path case-insensitively."""
    if not target_path:
        return None
    target = target_path.replace("\\", "/").lstrip("./").lower()
    for name in jar_file.namelist():
        if name.replace("\\", "/").lstrip("./").lower() == target:
            return name
    return None


def read_text_with_fallback(jar_file: zipfile.ZipFile, file_path: str):
    """Read a text entry from an archive, trying UTF-8 before legacy codepages."""
    with jar_file.open(file_path, "r") as f:
        raw = f.read()
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    print(f"Error: Unable to decode {file_path}.")
    return None


def load_json_from_jar(jar_file: zipfile.ZipFile, file_path: str, jar_path: str = ""):
    content = read_text_with_fallback(jar_file, file_path)
    if not content:
        return None
    try:
        return json_repair.loads(content)
    except Exception as e:
        archive_name = os.path.basename(jar_path) if jar_path else ""
        print(f'Error decoding "{file_path}" inside "{archive_name}": {e}')
        return None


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


def load_toml_from_jar(jar_file: zipfile.ZipFile, file_path: str, jar_path: str = ""):
    if not HAS_TOML:
        return None
    try:
        with jar_file.open(file_path, "r") as f:
            text = f.read().decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
        try:
            return _toml_loader.loads(text)
        except Exception:
            return _toml_loader.loads(sanitize_toml(text))
    except Exception as e:
        archive_name = os.path.basename(jar_path) if jar_path else ""
        print(f'Error decoding "{file_path}" inside "{archive_name}": {e}')
        return None


def load_yaml_from_jar(jar_file: zipfile.ZipFile, file_path: str, jar_path: str = ""):
    if not HAS_YAML:
        return None
    try:
        with jar_file.open(file_path, "r") as f:
            return yaml.safe_load(f)
    except Exception as e:
        archive_name = os.path.basename(jar_path) if jar_path else ""
        print(f'Error decoding "{file_path}" inside "{archive_name}": {e}')
        return None


def read_icon_bytes(jar_file: zipfile.ZipFile, icon_file: str):
    if not icon_file:
        return None
    matched = find_entry_case_insensitive(jar_file, icon_file)
    if not matched:
        return None
    try:
        with jar_file.open(matched) as f:
            return f.read()
    except Exception as e:
        print(f"Error reading icon {icon_file}: {e}")
        return None


ICON_PARTIAL_TOKENS = ("icon_", "_icon")
LOGO_PARTIAL_TOKENS = ("logo_", "_logo")


def _get_fallback_icon_name_rank(filename: str):
    """Return priority rank for generic icon/logo PNG filenames, or None if not a match."""
    if not filename.endswith(".png"):
        return None

    stem = filename[:-4]
    if stem == "icon":
        return 0
    if stem == "logo":
        return 1
    if any(token in stem for token in ICON_PARTIAL_TOKENS):
        return 2
    if any(token in stem for token in LOGO_PARTIAL_TOKENS):
        return 3
    return None


def find_fallback_icon(jar_file: zipfile.ZipFile) -> str:
    """
    Generically search for icon/logo PNG files inside the archive (fallback only):
    - Skips paths containing a 'textures' directory to avoid in-game texture false positives.
    - Matches exact icon.png / logo.png and names containing icon_, _icon, logo_, or _logo.
    - Prefers root -> assets/<mod>/ -> deeper assets/ -> other folders.
    """
    candidates = []

    for file_info in jar_file.infolist():
        raw_name = file_info.filename
        if raw_name.endswith("/"):
            continue

        clean = raw_name.replace("\\", "/").lstrip("./")
        lower_clean = clean.lower()
        if lower_clean.startswith("meta-inf/jars/"):
            continue

        parts = lower_clean.split("/")
        if "textures" in parts[:-1]:
            continue

        name_rank = _get_fallback_icon_name_rank(parts[-1])
        if name_rank is None:
            continue

        if len(parts) == 1:
            location_rank = 0  # Root
        elif parts[0] == "assets" and len(parts) == 3:
            location_rank = 1  # assets/<modid>/<file>.png
        elif parts[0] == "assets":
            location_rank = 2  # Deeper inside assets/ (without 'textures')
        else:
            location_rank = 3  # Anywhere else

        candidates.append((location_rank, name_rank, len(parts), lower_clean, raw_name))

    if not candidates:
        return ""

    candidates.sort()
    return candidates[0][4]
