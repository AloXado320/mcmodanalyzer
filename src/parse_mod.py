import io
import os
import re
import zipfile

from src import parse_file

QUILT_AUTHOR_ROLES = {"author", "owner", "creator", "developer", "lead"}


def _fix_curseforge_url(url: str) -> str:
    prefixes = (
        "http://minecraft.curseforge.com/projects/",
        "https://minecraft.curseforge.com/projects/",
    )
    if url.startswith(prefixes):
        project_name = url.rstrip("/").split("/")[-1]
        return f"https://www.curseforge.com/minecraft/mc-mods/{project_name}"
    return url


def _ensure_https(url: str) -> str:
    if url and not url.startswith(("http://", "https://")):
        return f"https://{url}"
    return url


def _infer_issues_url(url: str) -> str:
    if url and url.startswith("https://github.com/"):
        return f"{url.rstrip('/')}/issues"
    return ""


def _normalize_icon_field(icon_value) -> str:
    if isinstance(icon_value, str):
        return icon_value.replace("\\", "/").lstrip("/")
    if isinstance(icon_value, dict) and icon_value:
        try:
            best_key = max(icon_value.keys(), key=lambda k: int(k))
            return str(icon_value[best_key]).replace("\\", "/").lstrip("/")
        except (ValueError, TypeError):
            return str(next(iter(icon_value.values()))).replace("\\", "/").lstrip("/")
    return ""


def _normalize_license_field(license_value) -> str:
    if isinstance(license_value, list):
        return ", ".join(str(item) for item in license_value if item)
    return str(license_value) if license_value else ""


def _normalize_authors_field(authors_value) -> str:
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


def _split_quilt_contributors(contributors_value):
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

    return "", _normalize_authors_field(contributors_value)


def _first_valid_attr(lower_manifest: dict, *keys) -> str:
    for key in keys:
        val = lower_manifest.get(key.lower(), "")
        if parse_file.is_valid_metadata_value(val):
            return val
    return ""


class ModParser:
    def __init__(self, jar_in_jar: bool = False, max_jij_depth: int = 3):
        self.jar_in_jar = jar_in_jar
        self.max_jij_depth = max_jij_depth

    @staticmethod
    def is_supported_file(filename: str) -> bool:
        return parse_file.is_supported_file(filename)

    def parse_file(self, jar_path: str):
        """Open the archive from disk and extract all mod metadata + image bytes."""
        try:
            with zipfile.ZipFile(jar_path, "r") as jar_file:
                return self.get_mod_info(jar_file, jar_path, depth=0)
        except (zipfile.BadZipFile, OSError) as e:
            print(f'Error opening archive "{os.path.basename(jar_path)}": {e}')
            return [
                {
                    "name": os.path.basename(jar_path),
                    "version": "",
                    "icon": "",
                    "icon_data": None,
                    "icon_blur": None,
                    "banner": "",
                    "banner_data": None,
                    "parsed": "Invalid Archive",
                    "file": os.path.basename(jar_path),
                    "nested_mods": [],
                }
            ]

    def get_mod_info(self, jar_file: zipfile.ZipFile, jar_path: str, depth: int = 0):
        mod_info_list = []
        nested_paths = []
        names = set(jar_file.namelist())
        print("File loading: " + os.path.basename(jar_path))

        # Fabric
        if "fabric.mod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "fabric.mod.json", nested_paths)

        # Quilt
        if "quilt.mod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "quilt.mod.json", nested_paths)

        # NeoForge & Forge (TOML)
        if parse_file.HAS_TOML:
            if "META-INF/neoforge.mods.toml" in names:
                self.get_toml_mod_info(mod_info_list, jar_file, jar_path, "META-INF/neoforge.mods.toml")
            if "META-INF/mods.toml" in names:
                self.get_toml_mod_info(mod_info_list, jar_file, jar_path, "META-INF/mods.toml")

        # Forge / NeoForge Jar-in-Jar metadata
        if self.jar_in_jar and "META-INF/jarjar/metadata.json" in names:
            nested_paths.extend(self.get_jarjar_paths(jar_file, jar_path, "META-INF/jarjar/metadata.json"))

        # Legacy Forge (mcmod.info or other root *.info)
        if "mcmod.info" in names:
            self.get_fml_mcmod_info(mod_info_list, jar_file, jar_path, "mcmod.info")
        else:
            root_info_files = [n for n in names if n.endswith(".info") and "/" not in n]
            if root_info_files:
                self.get_fml_mcmod_info(mod_info_list, jar_file, jar_path, root_info_files[0])

        # LiteLoader
        if "litemod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "litemod.json", nested_paths)

        # Spigot / Paper plugins (YAML)
        if parse_file.HAS_YAML:
            for yml_name in ("paper-plugin.yml", "plugin.yml"):
                if yml_name in names:
                    self.get_yml_mod_info(mod_info_list, jar_file, jar_path, yml_name)

        # Fallback 1: Forge FML annotation cache (only if no primary metadata was found)
        if not mod_info_list and "META-INF/fml_cache_annotation.json" in names:
            self.get_fml_cache_fallback_entries(mod_info_list, jar_file, jar_path)

        # Fallback 2: META-INF/MANIFEST.MF (Implementation/Specification or TweakMetaFile/Tweak*)
        if not mod_info_list:
            self.get_manifest_mod_info(mod_info_list, jar_file, jar_path)

        # Fallback 3: Risugami's ModLoader
        if not mod_info_list:
            rml_pattern = re.compile(r"^mod_(\w+)\.class$")
            self.get_rml_name(mod_info_list, jar_file, jar_path, rml_pattern)

        # Fallback 4: Raw filename
        if not mod_info_list:
            mod_info_list.append(
                {
                    "name": os.path.basename(jar_path),
                    "version": "",
                    "icon": "",
                    "parsed": "Filename",
                    "file": os.path.basename(jar_path),
                }
            )

        # Fill remaining missing versions across entries from the same archive
        known_versions = {
            m["name"]: m["version"]
            for m in mod_info_list
            if parse_file.is_valid_metadata_value(m.get("version", ""))
        }
        for entry in mod_info_list:
            if not parse_file.is_valid_metadata_value(entry.get("version", "")):
                entry["version"] = known_versions.get(entry["name"], "NONE")

            icon_name = entry.get("icon", "")
            banner_name = entry.get("banner", "")
            entry.setdefault("icon_blur", None)
            entry.setdefault("banner", "")

            entry["icon_data"] = parse_file.read_icon_bytes(jar_file, icon_name)
            if banner_name and banner_name.lower() != icon_name.lower():
                entry["banner_data"] = parse_file.read_icon_bytes(jar_file, banner_name)
            else:
                entry["banner_data"] = None
            entry["nested_mods"] = []

        # Parse declared JAR-in-JAR entries in memory (no temp files)
        if self.jar_in_jar and nested_paths and depth < self.max_jij_depth:
            nested_results = self.parse_nested_jars(jar_file, nested_paths, depth + 1)
            mod_info_list[0]["nested_mods"] = nested_results

        return mod_info_list

    # ------------------------------------------------------------------
    # Forge fallback chain: Forge metadata -> fml_cache_annotation -> MANIFEST.MF
    # ------------------------------------------------------------------
    def _read_fml_cache_annotations(self, jar_file: zipfile.ZipFile, jar_path: str = "") -> list:
        file_data = "META-INF/fml_cache_annotation.json"
        if file_data not in jar_file.namelist():
            return []

        data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
        results = []
        if not isinstance(data, dict):
            return results

        for value in data.values():
            if not isinstance(value, dict):
                continue
            for annotation in value.get("annotations", []):
                if (
                    annotation.get("type") == "CLASS"
                    and annotation.get("name") == "Lnet/minecraftforge/fml/common/Mod;"
                ):
                    values = annotation.get("values", {})
                    modid = values.get("modid", {}).get("value", "")
                    name = values.get("name", {}).get("value", "")
                    version = values.get("version", {}).get("value", "")
                    if modid or name or version:
                        results.append({"modid": modid, "name": name, "version": version})
        return results

    @staticmethod
    def _find_fml_cache_match(fml_entries: list, modid: str):
        if not fml_entries:
            return None
        if modid:
            target = modid.lower()
            for item in fml_entries:
                if item.get("modid", "").lower() == target:
                    return item
        return fml_entries[0]

    def _apply_forge_fallbacks(
        self, entry: dict, jar_file: zipfile.ZipFile, fml_cache_holder: list, jar_path: str = ""
    ):
        """Resolve invalid/missing Forge name or version via FML cache, then MANIFEST.MF."""
        name_valid = parse_file.is_valid_metadata_value(entry.get("name", ""))
        ver_valid = parse_file.is_valid_metadata_value(entry.get("version", ""))

        if name_valid and ver_valid:
            return

        if fml_cache_holder[0] is None:
            fml_cache_holder[0] = self._read_fml_cache_annotations(jar_file, jar_path)

        match = self._find_fml_cache_match(fml_cache_holder[0], entry.get("modid", ""))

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
                manifest_ver = parse_file.read_manifest_version(jar_file)
                entry["version"] = manifest_ver if manifest_ver else ""

    def get_fml_cache_fallback_entries(self, mod_info, jar_file, jar_path):
        fml_entries = self._read_fml_cache_annotations(jar_file, jar_path)
        if not fml_entries:
            return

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
                    manifest_ver = parse_file.read_manifest_version(jar_file)
                version = manifest_ver

            mod_info.append(
                {
                    "modid": item.get("modid", ""),
                    "name": name,
                    "version": version,
                    "icon": "",
                    "parsed": "fml_cache_annotation.json",
                    "file": os.path.basename(jar_path),
                }
            )

    # ------------------------------------------------------------------
    # MANIFEST.MF fallback (Implementation/Specification -> TweakMetaFile -> Tweak*)
    # ------------------------------------------------------------------
    def _find_tweak_meta_entry(self, jar_file: zipfile.ZipFile, meta_filename: str):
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

    def get_manifest_mod_info(self, mod_info, jar_file: zipfile.ZipFile, jar_path: str):
        manifest = parse_file.read_manifest_from_jar(jar_file)
        if not manifest:
            return

        lower_manifest = {k.lower(): v for k, v in manifest.items()}
        has_fml_core_plugin = any(k.startswith("fmlcoreplugin") for k in lower_manifest)
        loader_name = "Forge (Manifest)" if has_fml_core_plugin else "Manifest"

        impl_title = _first_valid_attr(lower_manifest, "implementation-title", "specification-title")
        impl_version = _first_valid_attr(lower_manifest, "implementation-version", "specification-version")
        impl_vendor = _first_valid_attr(lower_manifest, "implementation-vendor", "specification-vendor")

        tweak_name = _first_valid_attr(lower_manifest, "tweakname")
        tweak_version = _first_valid_attr(lower_manifest, "tweakversion")
        tweak_author = _first_valid_attr(lower_manifest, "tweakauthor")
        tweak_meta_file = lower_manifest.get("tweakmetafile", "").strip()

        # 1. Standard Implementation / Specification metadata
        if impl_title:
            mod_info.append(
                {
                    "name": impl_title,
                    "version": impl_version or tweak_version,
                    "author": impl_vendor or tweak_author,
                    "icon": "",
                    "parsed": "MANIFEST.MF",
                    "loader_name": loader_name,
                    "file": os.path.basename(jar_path),
                }
            )
            return

        # 2. Special TweakMetaFile JSON (e.g. META-INF/betterfps.json)
        if tweak_meta_file:
            meta_entry = self._find_tweak_meta_entry(jar_file, tweak_meta_file)
            if meta_entry:
                data = parse_file.load_json_from_jar(jar_file, meta_entry, jar_path)
                if isinstance(data, dict):
                    contact = data.get("contact", {}) if isinstance(data.get("contact"), dict) else {}
                    raw_url = data.get("url") or contact.get("homepage") or ""
                    fixed_url = _ensure_https(_fix_curseforge_url(str(raw_url))) if raw_url else ""
                    raw_issues = data.get("issues") or contact.get("issues") or ""
                    issues_url = _ensure_https(str(raw_issues)) if raw_issues else _infer_issues_url(fixed_url)

                    name = data.get("name") or data.get("id") or ""
                    if not parse_file.is_valid_metadata_value(name):
                        name = tweak_name or os.path.basename(jar_path)

                    version = data.get("version") or ""
                    if not parse_file.is_valid_metadata_value(version):
                        version = tweak_version or impl_version

                    raw_authors = data.get("authors") or data.get("authorList") or data.get("author") or ""
                    author = _normalize_authors_field(raw_authors)
                    if not parse_file.is_valid_metadata_value(author):
                        author = tweak_author or impl_vendor

                    mod_info.append(
                        {
                            "modid": str(data.get("id", "") or ""),
                            "name": name,
                            "version": version,
                            "author": author,
                            "description": str(data.get("description", "") or ""),
                            "credits": str(data.get("credits", "") or ""),
                            "contributors": _normalize_authors_field(data.get("contributors", [])),
                            "license": _normalize_license_field(data.get("license", "")),
                            "url": fixed_url,
                            "issues": issues_url,
                            "icon": _normalize_icon_field(data.get("icon") or data.get("logoFile") or ""),
                            "parsed": os.path.basename(meta_entry),
                            "loader_name": loader_name,
                            "file": os.path.basename(jar_path),
                        }
                    )
                    return

        # 3. Direct TweakName / TweakVersion / TweakAuthor fallback
        if tweak_name or tweak_version or tweak_author:
            mod_info.append(
                {
                    "name": tweak_name or os.path.basename(jar_path),
                    "version": tweak_version or impl_version,
                    "author": tweak_author or impl_vendor,
                    "icon": "",
                    "parsed": "MANIFEST.MF",
                    "loader_name": loader_name,
                    "file": os.path.basename(jar_path),
                }
            )
            return

        # 4. Partial Implementation / Specification fallback (version or vendor without title)
        if impl_version or impl_vendor:
            mod_info.append(
                {
                    "name": os.path.basename(jar_path),
                    "version": impl_version,
                    "author": impl_vendor,
                    "icon": "",
                    "parsed": "MANIFEST.MF",
                    "loader_name": loader_name,
                    "file": os.path.basename(jar_path),
                }
            )

    # ------------------------------------------------------------------
    # JAR-in-JAR parsing
    # ------------------------------------------------------------------
    def parse_nested_jars(self, parent_jar: zipfile.ZipFile, nested_paths: list, depth: int):
        nested_mods = []
        seen = set()
        available_names = set(parent_jar.namelist())

        for raw_path in nested_paths:
            clean_path = raw_path.lstrip("/")
            if not clean_path or clean_path in seen or clean_path not in available_names:
                continue
            seen.add(clean_path)

            try:
                nested_bytes = parent_jar.read(clean_path)
                with zipfile.ZipFile(io.BytesIO(nested_bytes), "r") as child_jar:
                    child_entries = self.get_mod_info(child_jar, clean_path, depth=depth)
                    if child_entries:
                        primary = child_entries[0]
                        primary["jar_path_in_parent"] = clean_path
                        nested_mods.append(primary)
                        if primary.get("nested_mods"):
                            nested_mods.extend(primary["nested_mods"])
            except (zipfile.BadZipFile, OSError, KeyError) as e:
                print(f'Error reading nested JAR "{clean_path}": {e}')

        return nested_mods

    def get_jarjar_paths(self, jar_file: zipfile.ZipFile, jar_path: str, file_data: str) -> list:
        data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
        if isinstance(data, dict):
            return [
                item.get("path", "")
                for item in data.get("jars", [])
                if isinstance(item, dict) and item.get("path")
            ]
        return []

    # ------------------------------------------------------------------
    # Loader metadata parsers
    # ------------------------------------------------------------------
    def get_json_mod_info(self, mod_info, jar_file, jar_path, file_data, nested_paths):
        data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
        if not isinstance(data, dict):
            return

        entry_info = {"parsed": file_data, "file": os.path.basename(jar_path)}

        if file_data == "quilt.mod.json":
            quilt_loader = data.get("quilt_loader", {})
            metadata = quilt_loader.get("metadata", {})
            contact = metadata.get("contact", {})

            entry_info["name"] = metadata.get("name", quilt_loader.get("id", ""))
            entry_info["version"] = quilt_loader.get("version", "")
            entry_info["icon"] = _normalize_icon_field(metadata.get("icon", ""))
            entry_info["description"] = metadata.get("description", "")
            entry_info["license"] = _normalize_license_field(metadata.get("license", ""))
            entry_info["url"] = _ensure_https(contact.get("homepage", ""))
            entry_info["issues"] = _ensure_https(contact.get("issues", ""))

            authors_str, contribs_str = _split_quilt_contributors(metadata.get("contributors", {}))
            entry_info["author"] = authors_str
            entry_info["contributors"] = contribs_str

            if self.jar_in_jar:
                for item in quilt_loader.get("jars", []):
                    if isinstance(item, str):
                        nested_paths.append(item)
        else:
            contact = data.get("contact", {}) if isinstance(data.get("contact"), dict) else {}
            entry_info["name"] = data.get("name", data.get("id", ""))
            entry_info["version"] = data.get("version", "")
            icon_key = "icon_file" if file_data == "riftmod.json" else "icon"
            entry_info["icon"] = _normalize_icon_field(data.get(icon_key, ""))
            entry_info["url"] = _ensure_https(contact.get("homepage", data.get("url", "")))
            entry_info["issues"] = _ensure_https(contact.get("issues", ""))
            entry_info["description"] = data.get("description", "")
            entry_info["license"] = _normalize_license_field(data.get("license", ""))
            entry_info["author"] = _normalize_authors_field(
                data.get("authors", data.get("author", []))
            )
            entry_info["contributors"] = _normalize_authors_field(data.get("contributors", []))

            # Fabric declares embedded JARs in "jars": [{"file": "META-INF/jars/..."}]
            if self.jar_in_jar:
                for item in data.get("jars", []):
                    if isinstance(item, dict) and item.get("file"):
                        nested_paths.append(item["file"])
                    elif isinstance(item, str):
                        nested_paths.append(item)

        mod_info.append(entry_info)

    def _resolve_toml_images(self, mod: dict, data: dict, jar_file: zipfile.ZipFile, lower_names: set):
        """
        Resolve list icon + blur flag and detail banner for Forge/NeoForge TOML:
        - Legacy: logoFile / logoBlur
        - Modern NeoForge: iconFile / iconBlur (list) and bannerFile (detail panel)
        """
        raw_icon = _normalize_icon_field(mod.get("iconFile", data.get("iconFile", "")))
        raw_logo = _normalize_icon_field(mod.get("logoFile", data.get("logoFile", "")))
        raw_banner = _normalize_icon_field(mod.get("bannerFile", data.get("bannerFile", "")))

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

    def get_toml_mod_info(self, mod_info, jar_file, jar_path, file_data):
        data = parse_file.load_toml_from_jar(jar_file, file_data, jar_path)
        if not isinstance(data, dict):
            return

        file_data_name = file_data.split("/")[-1]
        lower_names = {n.replace("\\", "/").lstrip("./").lower() for n in jar_file.namelist()}
        fml_cache_holder = [None]

        for mod in data.get("mods", []):
            icon, icon_blur, banner = self._resolve_toml_images(
                mod, data, jar_file, lower_names
            )

            entry_info = {
                "parsed": file_data_name,
                "file": os.path.basename(jar_path),
                "modid": mod.get("modId", ""),
                "name": mod.get("displayName", ""),
                "version": mod.get("version", ""),
                "icon": icon,
                "icon_blur": icon_blur,
                "banner": banner,
                "url": _ensure_https(mod.get("displayURL", data.get("displayURL", ""))),
                "author": _normalize_authors_field(mod.get("authors", data.get("authors", ""))),
                "description": mod.get("description", data.get("description", "")),
                "credits": mod.get("credits", data.get("credits", "")),
                "license": _normalize_license_field(data.get("license", "")),
                "issues": _ensure_https(data.get("issueTrackerURL", "")),
            }
            self._apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder, jar_path)
            mod_info.append(entry_info)

    def get_fml_mcmod_info(self, mod_info, jar_file, jar_path, file_data):
        data = parse_file.load_json_from_jar(jar_file, file_data, jar_path)
        if data is None:
            return

        if isinstance(data, dict):
            mod_list = data.get("modList", data.get("modlist", []))
        elif isinstance(data, list):
            mod_list = data
        else:
            return

        fml_cache_holder = [None]

        for mod_entry in mod_list:
            if not isinstance(mod_entry, dict):
                continue

            raw_url = mod_entry.get("url", "")
            fixed_url = _ensure_https(_fix_curseforge_url(raw_url))
            raw_authors = mod_entry.get("authorList") or mod_entry.get("authors") or []

            entry_info = {
                "parsed": file_data,
                "file": os.path.basename(jar_path),
                "modid": mod_entry.get("modid", ""),
                "name": mod_entry.get("name", ""),
                "version": mod_entry.get("version", ""),
                "icon": _normalize_icon_field(mod_entry.get("logoFile", "")),
                "url": fixed_url,
                "author": _normalize_authors_field(raw_authors),
                "description": mod_entry.get("description", ""),
                "credits": mod_entry.get("credits", ""),
                "issues": _infer_issues_url(fixed_url),
            }
            self._apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder, jar_path)
            mod_info.append(entry_info)

    def get_yml_mod_info(self, mod_info, jar_file, jar_path, file_data):
        data = parse_file.load_yaml_from_jar(jar_file, file_data, jar_path)
        if not isinstance(data, dict):
            return

        author_str = _normalize_authors_field(data.get("authors") or data.get("author") or "")
        url = _ensure_https(str(data.get("website", "") or ""))
        mod_info.append(
            {
                "name": str(data.get("name", os.path.basename(jar_path))),
                "version": str(data.get("version", "")),
                "icon": "",
                "parsed": file_data,
                "file": os.path.basename(jar_path),
                "author": author_str,
                "description": str(data.get("description", "") or ""),
                "url": url,
                "issues": _infer_issues_url(url),
            }
        )

    def get_rml_name(self, mod_info, jar_file, jar_path, pattern):
        for file_info in jar_file.infolist():
            match = pattern.match(file_info.filename)
            if match:
                mod_info.append(
                    {
                        "name": match.group(1),
                        "version": "",
                        "icon": "",
                        "parsed": "Class (RML)",
                        "file": os.path.basename(jar_path),
                    }
                )
                return
