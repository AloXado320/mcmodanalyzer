import io
import os
import re
import zipfile

from src import parse_class, parse_file, parse_manifest

QUILT_AUTHOR_ROLES = {"author", "owner", "creator", "developer", "lead"}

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

    return "", parse_file.normalize_authors_field(contributors_value)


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


class ModParser:
    def __init__(
        self,
        jar_in_jar: bool = False,
        enable_class_parsing: bool = False,
        max_jij_depth: int = 3,
    ):
        self.jar_in_jar = jar_in_jar
        self.enable_class_parsing = enable_class_parsing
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
        fml_cache_entry = parse_file.find_entry_case_insensitive(
            jar_file, "META-INF/fml_cache_annotation.json"
        )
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

        fml_cache_holder = [None]

        # Fallback 0: Compiled .class ModMetadata via lookup tables (opt-in)
        if not mod_info_list and self.enable_class_parsing:
            if fml_cache_entry:
                fml_cache_holder[0] = self._read_fml_cache_annotations(jar_file, jar_path)
            class_entries = parse_class.get_class_mod_info(
                jar_file, jar_path, fml_entries=fml_cache_holder[0]
            )
            if class_entries:
                for entry in class_entries:
                    self._apply_forge_fallbacks(entry, jar_file, fml_cache_holder, jar_path)
                    mod_info_list.append(entry)

        # Fallback 1: Forge FML annotation cache (@Mod or IFMLLoadingPlugin$Name)
        if not mod_info_list and fml_cache_entry:
            self.get_fml_cache_fallback_entries(
                mod_info_list, jar_file, jar_path, fml_entries=fml_cache_holder[0]
            )

        # Fallback 2: META-INF/MANIFEST.MF (Implementation/Specification, Tweak*, Automatic-Module-Name, FMLCorePlugin)
        if not mod_info_list:
            manifest_entry = parse_manifest.get_manifest_mod_info(jar_file, jar_path)
            if manifest_entry:
                mod_info_list.append(manifest_entry)

        # Fallback 3: Empty MANIFEST.MF + fml_cache_annotation.json present -> Forge (FML Cache) with filename
        if not mod_info_list and fml_cache_entry:
            mod_info_list.append(
                {
                    "name": os.path.basename(jar_path),
                    "version": parse_manifest.read_manifest_version(jar_file),
                    "icon": "",
                    "parsed": "fml_cache_annotation.json",
                    "file": os.path.basename(jar_path),
                }
            )

        # Fallback 4: Risugami's ModLoader
        if not mod_info_list:
            rml_pattern = re.compile(r"^mod_(\w+)\.class$")
            self.get_rml_name(mod_info_list, jar_file, jar_path, rml_pattern)

        # Fallback 5: Raw filename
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

        # Fill remaining missing versions and resolve icons (with generic icon.png/logo.png fallback)
        known_versions = {
            m["name"]: m["version"]
            for m in mod_info_list
            if parse_file.is_valid_metadata_value(m.get("version", ""))
        }
        generic_icon_checked = False
        generic_icon_path = ""
        generic_icon_bytes = None

        for entry in mod_info_list:
            if not parse_file.is_valid_metadata_value(entry.get("version", "")):
                entry["version"] = known_versions.get(entry["name"], "NONE")

            icon_name = entry.get("icon", "")
            banner_name = entry.get("banner", "")
            entry.setdefault("icon_blur", None)
            entry.setdefault("banner", "")

            icon_data = parse_file.read_icon_bytes(jar_file, icon_name) if icon_name else None
            if not icon_data:
                if not generic_icon_checked:
                    generic_icon_checked = True
                    generic_icon_path = parse_file.find_fallback_icon(jar_file)
                    if generic_icon_path:
                        generic_icon_bytes = parse_file.read_icon_bytes(jar_file, generic_icon_path)
                if generic_icon_bytes:
                    entry["icon"] = generic_icon_path
                    icon_name = generic_icon_path
                    icon_data = generic_icon_bytes

            entry["icon_data"] = icon_data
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
                manifest_ver = parse_manifest.read_manifest_version(jar_file)
                entry["version"] = manifest_ver if manifest_ver else ""

    def get_fml_cache_fallback_entries(self, mod_info, jar_file, jar_path, fml_entries=None):
        if fml_entries is None:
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
                    manifest_ver = parse_manifest.read_manifest_version(jar_file)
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
            entry_info["icon"] = parse_file.normalize_icon_field(metadata.get("icon", ""))
            entry_info["description"] = metadata.get("description", "")
            entry_info["license"] = parse_file.normalize_license_field(metadata.get("license", ""))
            entry_info["url"] = parse_file.ensure_https(contact.get("homepage", ""))
            entry_info["issues"] = parse_file.ensure_https(contact.get("issues", ""))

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
            entry_info["icon"] = parse_file.normalize_icon_field(data.get(icon_key, ""))
            entry_info["url"] = parse_file.ensure_https(contact.get("homepage", data.get("url", "")))
            entry_info["issues"] = parse_file.ensure_https(contact.get("issues", ""))
            entry_info["description"] = data.get("description", "")
            entry_info["license"] = parse_file.normalize_license_field(data.get("license", ""))
            entry_info["author"] = parse_file.normalize_authors_field(
                data.get("authors", data.get("author", []))
            )
            entry_info["contributors"] = parse_file.normalize_authors_field(data.get("contributors", []))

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
                "url": parse_file.ensure_https(mod.get("displayURL", data.get("displayURL", ""))),
                "author": parse_file.normalize_authors_field(mod.get("authors", data.get("authors", ""))),
                "description": mod.get("description", data.get("description", "")),
                "credits": mod.get("credits", data.get("credits", "")),
                "license": parse_file.normalize_license_field(data.get("license", "")),
                "issues": parse_file.ensure_https(data.get("issueTrackerURL", "")),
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
            self._apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder, jar_path)
            mod_info.append(entry_info)

    def get_yml_mod_info(self, mod_info, jar_file, jar_path, file_data):
        data = parse_file.load_yaml_from_jar(jar_file, file_data, jar_path)
        if not isinstance(data, dict):
            return

        author_str = parse_file.normalize_authors_field(data.get("authors") or data.get("author") or "")
        url = parse_file.ensure_https(str(data.get("website", "") or ""))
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
                "issues": parse_file.infer_issues_url(url),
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
