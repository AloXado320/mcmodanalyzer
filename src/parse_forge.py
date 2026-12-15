from __future__ import annotations

import os
import zipfile

from src import parse_file, parse_manifest


FML_MOD_ANNOTATIONS = {
    "Lnet/minecraftforge/fml/common/Mod;",
    "Lcpw/mods/fml/common/Mod;",
}

FML_PLUGIN_NAME_ANNOTATIONS = {
    "Lnet/minecraftforge/fml/relauncher/IFMLLoadingPlugin$Name;",
    "Lcpw/mods/fml/relauncher/IFMLLoadingPlugin$Name;",
}


def _parse_optional_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    return None


def _resolve_toml_bool(mod: dict, data: dict, *keys):
    """Look up boolean keys in [[mods]] first, then top-level TOML; return None if unset."""
    for key in keys:
        if key in mod:
            parsed = _parse_optional_bool(mod[key])
            if parsed is not None:
                return parsed
    for key in keys:
        if key in data:
            parsed = _parse_optional_bool(data[key])
            if parsed is not None:
                return parsed
    return None


def _extract_single_annotation_value(annotation: dict) -> str:
    """Extract string value from FML annotation entries like {'value': {'value': '...'}}."""
    raw_val = annotation.get("value")
    if isinstance(raw_val, dict):
        val = raw_val.get("value", "")
        if isinstance(val, str):
            return val
    elif isinstance(raw_val, str):
        return raw_val

    raw_values = annotation.get("values")
    if isinstance(raw_values, dict):
        nested = raw_values.get("value")
        if isinstance(nested, dict) and isinstance(nested.get("value"), str):
            return nested["value"]
        if isinstance(nested, str):
            return nested
    return ""


def _resolve_toml_images(mod: dict, data: dict, jar_file: zipfile.ZipFile, lower_names: set):
    """
    Resolve list icon + blur flag and detail banner for Forge/NeoForge TOML:
    - Legacy: logoFile / logoBlur
    - Modern NeoForge: iconFile / iconBlur (list) and bannerFile (detail panel)
    """
    raw_icon = parse_file.normalize_icon_field(mod.get("iconFile", data.get("iconFile", "")))
    raw_logo = parse_file.normalize_icon_field(mod.get("logoFile", data.get("logoFile", "")))
    raw_banner = parse_file.normalize_icon_field(mod.get("bannerFile", data.get("bannerFile", "")))

    valid_icon = raw_icon if raw_icon and raw_icon.lower() in lower_names else ""
    valid_logo = raw_logo if raw_logo and raw_logo.lower() in lower_names else ""
    valid_banner = raw_banner if raw_banner and raw_banner.lower() in lower_names else ""

    # List icon selection & iconBlur/logoBlur
    if valid_icon:
        icon = valid_icon
        icon_blur = _resolve_toml_bool(mod, data, "iconBlur", "logoBlur")
    elif valid_logo:
        icon = valid_logo
        icon_blur = _resolve_toml_bool(mod, data, "logoBlur", "iconBlur")
    else:
        fallback_icon = parse_file.find_fallback_icon(jar_file)
        if fallback_icon:
            icon = fallback_icon
            icon_blur = _resolve_toml_bool(mod, data, "iconBlur", "logoBlur")
        elif valid_banner:
            icon = valid_banner
            icon_blur = _resolve_toml_bool(mod, data, "logoBlur", "iconBlur")
        else:
            icon = ""
            icon_blur = None

    # Detail panel banner (falls back to icon + iconBlur/logoBlur in UI if empty/invalid)
    if valid_banner:
        banner = valid_banner
    elif valid_icon and valid_logo and valid_logo.lower() != valid_icon.lower():
        banner = valid_logo
    else:
        banner = ""

    return icon, icon_blur, banner


# ------------------------------------------------------------------
# FML annotation cache & Forge fallback chain
# ------------------------------------------------------------------
def read_fml_cache_annotations(jar_file: zipfile.ZipFile, jar_path: str = "") -> list:
    """Read @Mod or IFMLLoadingPlugin$Name entries from META-INF/fml_cache_annotation.json."""
    file_data = parse_file.find_entry_case_insensitive(
        jar_file, "META-INF/fml_cache_annotation.json"
    )
    if not file_data:
        return []

    data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
    if not isinstance(data, dict):
        return []

    mod_entries = []
    plugin_name_entries = []

    for value in data.values():
        if not isinstance(value, dict):
            continue
        for annotation in value.get("annotations", []):
            if annotation.get("type") != "CLASS":
                continue

            ann_name = annotation.get("name", "")
            if ann_name in FML_MOD_ANNOTATIONS:
                values = annotation.get("values", {})
                modid = values.get("modid", {}).get("value", "")
                name = values.get("name", {}).get("value", "")
                version = values.get("version", {}).get("value", "")
                if modid or name or version:
                    mod_entries.append({"modid": modid, "name": name, "version": version})
            elif ann_name in FML_PLUGIN_NAME_ANNOTATIONS:
                plugin_name = _extract_single_annotation_value(annotation)
                if parse_file.is_valid_metadata_value(plugin_name):
                    plugin_name_entries.append({"modid": "", "name": plugin_name, "version": ""})

    # Prefer @Mod entries when present; fall back to IFMLLoadingPlugin$Name
    return mod_entries if mod_entries else plugin_name_entries


def _find_fml_cache_match(fml_entries: list, modid: str):
    if not fml_entries:
        return None
    if modid:
        target = modid.lower()
        for item in fml_entries:
            if item.get("modid", "").lower() == target:
                return item
    return fml_entries[0]


def apply_forge_fallbacks(
    entry: dict, jar_file: zipfile.ZipFile, fml_cache_holder: list, jar_path: str = ""
):
    """Resolve invalid/missing Forge name or version via FML cache, then MANIFEST.MF."""
    name_valid = parse_file.is_valid_metadata_value(entry.get("name", ""))
    ver_valid = parse_file.is_valid_metadata_value(entry.get("version", ""))

    if name_valid and ver_valid:
        return

    if fml_cache_holder[0] is None:
        fml_cache_holder[0] = read_fml_cache_annotations(jar_file, jar_path)

    match = _find_fml_cache_match(fml_cache_holder[0], entry.get("modid", ""))

    if not name_valid:
        if match and parse_file.is_valid_metadata_value(match.get("name", "")):
            entry["name"] = match["name"]
        elif match and parse_file.is_valid_metadata_value(match.get("modid", "")):
            entry["name"] = match["modid"]
        elif parse_file.is_valid_metadata_value(entry.get("modid", "")):
            entry["name"] = entry["modid"]
        else:
            entry["name"] = entry.get("file", "")

    if not ver_valid:
        if match and parse_file.is_valid_metadata_value(match.get("version", "")):
            entry["version"] = match["version"]
        else:
            manifest_ver = parse_manifest.read_manifest_version(jar_file)
            entry["version"] = manifest_ver if manifest_ver else ""


def get_fml_cache_fallback_entries(
    jar_file: zipfile.ZipFile, jar_path: str, fml_entries: list = None
) -> list:
    if fml_entries is None:
        fml_entries = read_fml_cache_annotations(jar_file, jar_path)
    if not fml_entries:
        return []

    entries = []
    manifest_ver = None
    for item in fml_entries:
        name = (
            item.get("name")
            if parse_file.is_valid_metadata_value(item.get("name", ""))
            else item.get("modid", "")
        )
        if not parse_file.is_valid_metadata_value(name):
            name = os.path.basename(jar_path)

        version = item.get("version", "")
        if not parse_file.is_valid_metadata_value(version):
            if manifest_ver is None:
                manifest_ver = parse_manifest.read_manifest_version(jar_file)
            version = manifest_ver

        entries.append(
            {
                "modid": item.get("modid", ""),
                "name": name,
                "version": version,
                "icon": "",
                "parsed": "fml_cache_annotation.json",
                "file": os.path.basename(jar_path),
            }
        )
    return entries


def build_fml_cache_filename_entry(jar_file: zipfile.ZipFile, jar_path: str) -> dict:
    """Fallback entry when fml_cache_annotation.json exists but yields no annotations."""
    return {
        "name": os.path.basename(jar_path),
        "version": parse_manifest.read_manifest_version(jar_file),
        "icon": "",
        "parsed": "fml_cache_annotation.json",
        "file": os.path.basename(jar_path),
    }


# ------------------------------------------------------------------
# Forge / NeoForge metadata parsers (TOML, mcmod.info, Jar-in-Jar)
# ------------------------------------------------------------------
def get_jarjar_paths(
    jar_file: zipfile.ZipFile,
    jar_path: str,
    file_data: str = "META-INF/jarjar/metadata.json",
) -> list:
    data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
    if isinstance(data, dict):
        return [
            item.get("path", "")
            for item in data.get("jars", [])
            if isinstance(item, dict) and item.get("path")
        ]
    return []


def get_toml_mod_info(
    jar_file: zipfile.ZipFile,
    jar_path: str,
    file_data: str,
    fml_cache_holder: list = None,
) -> list:
    data = parse_file.load_toml_from_jar(jar_file, file_data, jar_path)
    if not isinstance(data, dict):
        return []

    file_data_name = file_data.split("/")[-1]
    lower_names = {n.replace("\\", "/").lstrip("./").lower() for n in jar_file.namelist()}
    if fml_cache_holder is None:
        fml_cache_holder = [None]

    entries = []
    for mod in data.get("mods", []):
        icon, icon_blur, banner = _resolve_toml_images(mod, data, jar_file, lower_names)

        entry_info = {
            "parsed": file_data_name,
            "file": os.path.basename(jar_path),
            "modid": mod.get("modId", ""),
            "name": mod.get("displayName", ""),
            "version": mod.get("version", ""),
            "icon": icon,
            "icon_blur": icon_blur,
            "banner": banner,
            "url": parse_file.ensure_https(mod.get("displayURL", data.get("displayURL", ""))),
            "author": parse_file.normalize_authors_field(mod.get("authors", data.get("authors", ""))),
            "description": mod.get("description", data.get("description", "")),
            "credits": mod.get("credits", data.get("credits", "")),
            "license": parse_file.normalize_license_field(data.get("license", "")),
            "issues": parse_file.ensure_https(data.get("issueTrackerURL", "")),
        }
        apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder, jar_path)
        entries.append(entry_info)

    return entries


def get_fml_mcmod_info(
    jar_file: zipfile.ZipFile,
    jar_path: str,
    file_data: str,
    fml_cache_holder: list = None,
) -> list:
    data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
    if data is None:
        return []

    if isinstance(data, dict):
        mod_list = data.get("modList", data.get("modlist", []))
    elif isinstance(data, list):
        mod_list = data
    else:
        return []

    if fml_cache_holder is None:
        fml_cache_holder = [None]

    entries = []
    for mod_entry in mod_list:
        if not isinstance(mod_entry, dict):
            continue

        raw_url = mod_entry.get("url", "")
        fixed_url = parse_file.ensure_https(parse_file.fix_curseforge_url(raw_url))
        raw_authors = mod_entry.get("authorList") or mod_entry.get("authors") or []

        entry_info = {
            "parsed": file_data,
            "file": os.path.basename(jar_path),
            "modid": mod_entry.get("modid", ""),
            "name": mod_entry.get("name", ""),
            "version": mod_entry.get("version", ""),
            "icon": parse_file.normalize_icon_field(mod_entry.get("logoFile", "")),
            "url": fixed_url,
            "author": parse_file.normalize_authors_field(raw_authors),
            "description": mod_entry.get("description", ""),
            "credits": mod_entry.get("credits", ""),
            "issues": parse_file.infer_issues_url(fixed_url),
        }
        apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder, jar_path)
        entries.append(entry_info)

    return entries
