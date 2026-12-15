from __future__ import annotations

import os
import zipfile

from src import parse_file, parse_manifest


SPONGE_AUTHOR_ROLES = {"author", "owner", "creator", "developer", "lead", "maintainer"}


def _split_sponge_contributors(contributors_value):
    """
    Split Sponge contributors list (objects with name/description or plain strings)
    into (author_str, contributors_str).
    """
    if not isinstance(contributors_value, list):
        return parse_file.normalize_authors_field(contributors_value), ""

    authors = []
    contributors = []
    all_names = []

    for item in contributors_value:
        if isinstance(item, dict):
            name = str(item.get("name", "") or "").strip()
            desc = str(item.get("description", "") or "").strip()
            if not name:
                continue
            all_names.append(name)
            if desc and any(keyword in desc.lower() for keyword in SPONGE_AUTHOR_ROLES):
                authors.append(name)
            else:
                contributors.append(f"{name} ({desc})" if desc else name)
        elif item:
            name = str(item).strip()
            if name:
                all_names.append(name)
                contributors.append(name)

    if not authors and all_names:
        return ", ".join(all_names), ""

    return ", ".join(authors), ", ".join(contributors)


def _resolve_sponge_branding(branding: dict, lower_names: set):
    """Resolve Sponge branding.icon (list) and branding.logo (detail panel banner)."""
    raw_icon = parse_file.normalize_icon_field(branding.get("icon", ""))
    raw_logo = parse_file.normalize_icon_field(branding.get("logo", ""))

    valid_icon = raw_icon if raw_icon and raw_icon.lower() in lower_names else ""
    valid_logo = raw_logo if raw_logo and raw_logo.lower() in lower_names else ""

    if valid_icon:
        banner = valid_logo if (valid_logo and valid_logo.lower() != valid_icon.lower()) else ""
        return valid_icon, banner
    if valid_logo:
        return valid_logo, ""
    return "", ""


def get_sponge_mod_info(
    jar_file: zipfile.ZipFile,
    jar_path: str,
    file_data: str = "META-INF/sponge_plugins.json",
) -> list:
    """Parse Sponge API 8+ plugin metadata from META-INF/sponge_plugins.json."""
    data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
    if not isinstance(data, dict):
        return []

    plugins = data.get("plugins", [])
    if not isinstance(plugins, list) or not plugins:
        return []

    global_cfg = data.get("global") if isinstance(data.get("global"), dict) else {}
    top_license = data.get("license", "")
    global_version = str(global_cfg.get("version", "") or "")
    global_desc = str(global_cfg.get("description", "") or "")
    global_links = global_cfg.get("links") if isinstance(global_cfg.get("links"), dict) else {}
    global_contributors = global_cfg.get("contributors", [])
    global_branding = global_cfg.get("branding") if isinstance(global_cfg.get("branding"), dict) else {}

    lower_names = {n.replace("\\", "/").lstrip("./").lower() for n in jar_file.namelist()}
    manifest_ver = None
    entries = []

    for plugin in plugins:
        if not isinstance(plugin, dict):
            continue

        modid = str(plugin.get("id", "") or "")
        name = str(plugin.get("name") or modid or os.path.basename(jar_path))

        version = str(plugin.get("version") or global_version or "")
        if not parse_file.is_valid_metadata_value(version):
            if manifest_ver is None:
                manifest_ver = parse_manifest.read_manifest_version(jar_file)
            version = manifest_ver

        plugin_links = plugin.get("links") if isinstance(plugin.get("links"), dict) else {}
        links = {**global_links, **plugin_links}

        homepage_url = parse_file.ensure_https(
            parse_file.fix_curseforge_url(str(links.get("homepage", "") or ""))
        )
        source_url = parse_file.ensure_https(str(links.get("source", "") or ""))
        url = homepage_url or source_url

        raw_issues = str(links.get("issues", "") or "")
        if raw_issues:
            issues = parse_file.ensure_https(raw_issues)
        else:
            issues = parse_file.infer_issues_url(homepage_url) or parse_file.infer_issues_url(source_url)

        raw_contributors = plugin.get("contributors") or global_contributors
        author_str, contributors_str = _split_sponge_contributors(raw_contributors)

        plugin_branding = plugin.get("branding") if isinstance(plugin.get("branding"), dict) else {}
        branding = {**global_branding, **plugin_branding}
        icon, banner = _resolve_sponge_branding(branding, lower_names)

        entries.append(
            {
                "parsed": "sponge_plugins.json",
                "file": os.path.basename(jar_path),
                "modid": modid,
                "name": name,
                "version": version,
                "icon": icon,
                "banner": banner,
                "url": url,
                "issues": issues,
                "author": author_str,
                "contributors": contributors_str,
                "description": str(plugin.get("description") or global_desc or ""),
                "license": parse_file.normalize_license_field(plugin.get("license") or top_license),
            }
        )

    return entries


def get_velocity_mod_info(
    jar_file: zipfile.ZipFile,
    jar_path: str,
    file_data: str = "velocity-plugin.json",
) -> list:
    """Parse Velocity proxy plugin metadata from velocity-plugin.json."""
    data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
    if not isinstance(data, dict):
        return []

    modid = str(data.get("id", "") or "")
    name = str(data.get("name") or modid or os.path.basename(jar_path))

    version = str(data.get("version", "") or "")
    if not parse_file.is_valid_metadata_value(version):
        version = parse_manifest.read_manifest_version(jar_file)

    raw_url = str(data.get("url") or data.get("website") or "")
    fixed_url = parse_file.ensure_https(parse_file.fix_curseforge_url(raw_url)) if raw_url else ""

    return [
        {
            "parsed": "velocity-plugin.json",
            "file": os.path.basename(jar_path),
            "modid": modid,
            "name": name,
            "version": version,
            "icon": parse_file.normalize_icon_field(data.get("icon", "")),
            "url": fixed_url,
            "issues": parse_file.infer_issues_url(fixed_url),
            "author": parse_file.normalize_authors_field(
                data.get("authors", data.get("author", []))
            ),
            "contributors": parse_file.normalize_authors_field(data.get("contributors", [])),
            "description": str(data.get("description", "") or ""),
            "license": parse_file.normalize_license_field(data.get("license", "")),
        }
    ]


def get_yml_mod_info(jar_file: zipfile.ZipFile, jar_path: str, file_data: str) -> list:
    """Parse Spigot / Paper / BungeeCord plugin metadata from YAML descriptors."""
    data = parse_file.load_yaml_from_jar(jar_file, file_data, jar_path)
    if not isinstance(data, dict):
        return []

    author_str = parse_file.normalize_authors_field(data.get("authors") or data.get("author") or "")
    contributors_str = parse_file.normalize_authors_field(data.get("contributors", []))
    raw_url = str(data.get("website") or data.get("url") or "")
    url = parse_file.ensure_https(raw_url) if raw_url else ""

    return [
        {
            "name": str(data.get("name", os.path.basename(jar_path))),
            "version": str(data.get("version", "")),
            "icon": "",
            "parsed": os.path.basename(file_data),
            "file": os.path.basename(jar_path),
            "author": author_str,
            "contributors": contributors_str,
            "description": str(data.get("description", "") or ""),
            "url": url,
            "issues": parse_file.infer_issues_url(url),
        }
    ]


def get_plugin_mod_info(jar_file: zipfile.ZipFile, jar_path: str, names: set = None) -> list:
    """Parse all supported server/proxy plugin metadata formats present in the archive."""
    if names is None:
        names = set(jar_file.namelist())

    entries = []

    # Sponge (JSON)
    sponge_entry = parse_file.find_entry_case_insensitive(jar_file, "META-INF/sponge_plugins.json")
    if sponge_entry:
        entries.extend(get_sponge_mod_info(jar_file, jar_path, sponge_entry))

    # Velocity (JSON)
    velocity_entry = parse_file.find_entry_case_insensitive(jar_file, "velocity-plugin.json")
    if velocity_entry:
        entries.extend(get_velocity_mod_info(jar_file, jar_path, velocity_entry))

    # Spigot / Paper / BungeeCord (YAML)
    if parse_file.HAS_YAML:
        for yml_name in ("paper-plugin.yml", "plugin.yml", "bungee.yml"):
            if yml_name in names:
                entries.extend(get_yml_mod_info(jar_file, jar_path, yml_name))

    return entries
