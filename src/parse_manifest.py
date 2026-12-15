from __future__ import annotations

import os
import zipfile

from src import parse_file

FORGE_MANIFEST_PREFIXES = ("fmlcoreplugin", "fmlmodtype", "fmlat", "tweak")

def read_manifest_from_jar(jar_file: zipfile.ZipFile) -> dict:
    """Parse main-section key/value attributes from META-INF/MANIFEST.MF."""
    manifest_entry = parse_file.find_entry_case_insensitive(jar_file, "META-INF/MANIFEST.MF")
    if not manifest_entry:
        return {}

    try:
        with jar_file.open(manifest_entry, "r") as f:
            raw = f.read()
        text = raw.decode("utf-8-sig", errors="replace")
    except Exception:
        return {}

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    attrs = {}
    current_key = None

    for line in text.split("\n"):
        if not line.strip():
            # Stop at the first blank line after reading the main section
            if attrs:
                break
            continue

        if line.startswith(" ") and current_key is not None:
            attrs[current_key] += line[1:]
        elif ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            if key:
                attrs[key] = value.strip()
                current_key = key

    return attrs


def read_manifest_version(jar_file: zipfile.ZipFile) -> str:
    """Return the best available version string from META-INF/MANIFEST.MF."""
    manifest = read_manifest_from_jar(jar_file)
    if not manifest:
        return ""
    lower_map = {k.lower(): v for k, v in manifest.items()}
    for key in ("implementation-version", "specification-version", "tweakversion"):
        val = lower_map.get(key, "")
        if parse_file.is_valid_metadata_value(val):
            return val
    return ""


def _first_valid_attr(lower_manifest: dict, *keys) -> str:
    for key in keys:
        val = lower_manifest.get(key.lower(), "")
        if parse_file.is_valid_metadata_value(val):
            return val
    return ""


def _parse_automatic_module_name(raw_value: str) -> str:
    """Extract the final dot-separated segment from Automatic-Module-Name."""
    if not parse_file.is_valid_metadata_value(raw_value):
        return ""
    parts = [part.strip() for part in raw_value.split(".") if part.strip()]
    if not parts:
        return ""
    candidate = parts[-1]
    return candidate if parse_file.is_valid_metadata_value(candidate) else ""


def _find_tweak_meta_entry(jar_file: zipfile.ZipFile, meta_filename: str):
    cleaned = meta_filename.replace("\\", "/").lstrip("/")
    if not cleaned:
        return None
    candidates = (
        [cleaned]
        if cleaned.lower().startswith("meta-inf/")
        else [f"META-INF/{cleaned}", cleaned]
    )
    for candidate in candidates:
        matched = parse_file.find_entry_case_insensitive(jar_file, candidate)
        if matched:
            return matched
    return None


def get_manifest_mod_info(jar_file: zipfile.ZipFile, jar_path: str):
    """
    Extract fallback mod metadata from META-INF/MANIFEST.MF:
    1. Implementation-* / Specification-* (Title, Version, Vendor)
    2. TweakMetaFile JSON (e.g. META-INF/betterfps.json) filled with Tweak* / Automatic-Module-Name
    3. Direct TweakName / TweakVersion / TweakAuthor attributes
    4. Automatic-Module-Name fallback (uses the last dot-separated segment for modid and name)
    5. Partial Implementation/Specification version or vendor
    6. FMLCorePlugin / Tweak* presence (always tagged as "Forge (Manifest)")
    """
    manifest = read_manifest_from_jar(jar_file)
    if not manifest:
        return None

    lower_manifest = {k.lower(): v for k, v in manifest.items()}
    is_forge_manifest = any(k.startswith(FORGE_MANIFEST_PREFIXES) for k in lower_manifest)
    loader_name = "Forge (Manifest)" if is_forge_manifest else "Manifest"

    impl_title = _first_valid_attr(lower_manifest, "implementation-title", "specification-title")
    impl_version = _first_valid_attr(lower_manifest, "implementation-version", "specification-version")
    impl_vendor = _first_valid_attr(lower_manifest, "implementation-vendor", "specification-vendor")

    tweak_name = _first_valid_attr(lower_manifest, "tweakname")
    tweak_version = _first_valid_attr(lower_manifest, "tweakversion")
    tweak_author = _first_valid_attr(lower_manifest, "tweakauthor")
    tweak_meta_file = lower_manifest.get("tweakmetafile", "").strip()
    auto_module_name = _parse_automatic_module_name(lower_manifest.get("automatic-module-name", ""))

    # 1. Standard Implementation / Specification metadata
    if impl_title:
        return {
            "modid": auto_module_name,
            "name": impl_title,
            "version": impl_version or tweak_version,
            "author": impl_vendor or tweak_author,
            "icon": "",
            "parsed": "MANIFEST.MF",
            "loader_name": loader_name,
            "file": os.path.basename(jar_path),
        }

    # 2. Special TweakMetaFile JSON (e.g. META-INF/betterfps.json)
    if tweak_meta_file:
        meta_entry = _find_tweak_meta_entry(jar_file, tweak_meta_file)
        if meta_entry:
            data = parse_file.load_json_from_jar(jar_file, meta_entry, jar_path)
            if isinstance(data, dict):
                contact = data.get("contact", {}) if isinstance(data.get("contact"), dict) else {}
                raw_url = data.get("url") or contact.get("homepage") or ""
                fixed_url = (
                    parse_file.ensure_https(parse_file.fix_curseforge_url(str(raw_url)))
                    if raw_url
                    else ""
                )
                raw_issues = data.get("issues") or contact.get("issues") or ""
                issues_url = (
                    parse_file.ensure_https(str(raw_issues))
                    if raw_issues
                    else parse_file.infer_issues_url(fixed_url)
                )

                modid = str(data.get("id", "") or "") or auto_module_name
                name = data.get("name") or data.get("id") or ""
                if not parse_file.is_valid_metadata_value(name):
                    name = tweak_name or auto_module_name or os.path.basename(jar_path)

                version = data.get("version") or ""
                if not parse_file.is_valid_metadata_value(version):
                    version = tweak_version or impl_version

                raw_authors = data.get("authors") or data.get("authorList") or data.get("author") or ""
                author = parse_file.normalize_authors_field(raw_authors)
                if not parse_file.is_valid_metadata_value(author):
                    author = tweak_author or impl_vendor

                return {
                    "modid": modid,
                    "name": name,
                    "version": version,
                    "author": author,
                    "description": str(data.get("description", "") or ""),
                    "credits": str(data.get("credits", "") or ""),
                    "contributors": parse_file.normalize_authors_field(data.get("contributors", [])),
                    "license": parse_file.normalize_license_field(data.get("license", "")),
                    "url": fixed_url,
                    "issues": issues_url,
                    "icon": parse_file.normalize_icon_field(data.get("icon") or data.get("logoFile") or ""),
                    "parsed": os.path.basename(meta_entry),
                    "loader_name": "Forge (Manifest)",
                    "file": os.path.basename(jar_path),
                }

    # 3. Direct TweakName / TweakVersion / TweakAuthor fallback
    if tweak_name or tweak_version or tweak_author:
        return {
            "modid": auto_module_name,
            "name": tweak_name or auto_module_name or os.path.basename(jar_path),
            "version": tweak_version or impl_version,
            "author": tweak_author or impl_vendor,
            "icon": "",
            "parsed": "MANIFEST.MF",
            "loader_name": "Forge (Manifest)",
            "file": os.path.basename(jar_path),
        }

    # 4. Automatic-Module-Name fallback (e.g. MixinBootstrap, Kotlin for Forge)
    if auto_module_name:
        return {
            "modid": auto_module_name,
            "name": auto_module_name,
            "version": impl_version or tweak_version,
            "author": impl_vendor or tweak_author,
            "icon": "",
            "parsed": "MANIFEST.MF",
            "loader_name": loader_name,
            "file": os.path.basename(jar_path),
        }

    # 5. Partial Implementation / Specification fallback (version or vendor without title)
    if impl_version or impl_vendor:
        return {
            "name": os.path.basename(jar_path),
            "version": impl_version,
            "author": impl_vendor,
            "icon": "",
            "parsed": "MANIFEST.MF",
            "loader_name": loader_name,
            "file": os.path.basename(jar_path),
        }

    # 6. FMLCorePlugin or Tweak* marker without extra attributes -> still classify as Forge (Manifest)
    if is_forge_manifest:
        return {
            "name": os.path.basename(jar_path),
            "version": "",
            "author": "",
            "icon": "",
            "parsed": "MANIFEST.MF",
            "loader_name": "Forge (Manifest)",
            "file": os.path.basename(jar_path),
        }

    return None
