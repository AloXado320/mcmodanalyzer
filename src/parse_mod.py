import io
import os
import re
import zipfile

from src import parse_class, parse_file, parse_forge, parse_manifest

QUILT_AUTHOR_ROLES = {"author", "owner", "creator", "developer", "lead"}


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
        fml_cache_holder = [None]
        print("File loading: " + os.path.basename(jar_path))

        # Fabric
        if "fabric.mod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "fabric.mod.json", nested_paths)

        # Quilt
        if "quilt.mod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "quilt.mod.json", nested_paths)

        # NeoForge, Forge & Horizon (TOML)
        if parse_file.HAS_TOML:
            if "META-INF/neoforge.mods.toml" in names:
                mod_info_list.extend(
                    parse_forge.get_toml_mod_info(
                        jar_file, jar_path, "META-INF/neoforge.mods.toml", fml_cache_holder
                    )
                )
            if "META-INF/mods.toml" in names:
                mod_info_list.extend(
                    parse_forge.get_toml_mod_info(
                        jar_file, jar_path, "META-INF/mods.toml", fml_cache_holder
                    )
                )
            horizon_entry = parse_file.find_entry_case_insensitive(jar_file, "horizon-mod.toml")
            if horizon_entry:
                self.get_horizon_mod_info(mod_info_list, jar_file, jar_path, horizon_entry)

        # Forge / NeoForge Jar-in-Jar metadata
        if self.jar_in_jar and "META-INF/jarjar/metadata.json" in names:
            nested_paths.extend(parse_forge.get_jarjar_paths(jar_file, jar_path))

        # Legacy Forge (mcmod.info or other root *.info)
        if "mcmod.info" in names:
            mod_info_list.extend(
                parse_forge.get_fml_mcmod_info(jar_file, jar_path, "mcmod.info", fml_cache_holder)
            )
        else:
            root_info_files = [n for n in names if n.endswith(".info") and "/" not in n]
            if root_info_files:
                mod_info_list.extend(
                    parse_forge.get_fml_mcmod_info(
                        jar_file, jar_path, root_info_files[0], fml_cache_holder
                    )
                )

        # LiteLoader
        if "litemod.json" in names:
            self.get_json_mod_info(mod_info_list, jar_file, jar_path, "litemod.json", nested_paths)

        # Spigot / Paper plugins (YAML)
        if parse_file.HAS_YAML:
            for yml_name in ("paper-plugin.yml", "plugin.yml"):
                if yml_name in names:
                    self.get_yml_mod_info(mod_info_list, jar_file, jar_path, yml_name)

        # Fallback 0: Compiled .class ModMetadata via lookup tables (opt-in)
        if not mod_info_list and self.enable_class_parsing:
            if fml_cache_entry and fml_cache_holder[0] is None:
                fml_cache_holder[0] = parse_forge.read_fml_cache_annotations(jar_file, jar_path)
            class_entries = parse_class.get_class_mod_info(
                jar_file, jar_path, fml_entries=fml_cache_holder[0]
            )
            if class_entries:
                for entry in class_entries:
                    parse_forge.apply_forge_fallbacks(entry, jar_file, fml_cache_holder, jar_path)
                    mod_info_list.append(entry)

        # Fallback 1: Forge FML annotation cache (@Mod or IFMLLoadingPlugin$Name)
        if not mod_info_list and fml_cache_entry:
            mod_info_list.extend(
                parse_forge.get_fml_cache_fallback_entries(
                    jar_file, jar_path, fml_entries=fml_cache_holder[0]
                )
            )

        # Fallback 2: META-INF/MANIFEST.MF (Implementation/Specification, Tweak*, Automatic-Module-Name, FML*)
        if not mod_info_list:
            manifest_entry = parse_manifest.get_manifest_mod_info(jar_file, jar_path)
            if manifest_entry:
                mod_info_list.append(manifest_entry)

        # Fallback 3: Empty MANIFEST.MF + fml_cache_annotation.json present -> Forge (FML Cache) with filename
        if not mod_info_list and fml_cache_entry:
            mod_info_list.append(parse_forge.build_fml_cache_filename_entry(jar_file, jar_path))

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

    # ------------------------------------------------------------------
    # Non-Forge metadata parsers (Fabric, Quilt, LiteLoader, Spigot, RML)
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

    def get_horizon_mod_info(self, mod_info, jar_file, jar_path, file_data):
        data = parse_file.load_toml_from_jar(jar_file, file_data, jar_path)
        if not isinstance(data, dict):
            return

        raw_url = str(data.get("homepage") or data.get("url") or "")
        fixed_url = parse_file.ensure_https(raw_url) if raw_url else ""
        raw_issues = str(data.get("issues") or data.get("issueTracker") or "")
        issues_url = (
            parse_file.ensure_https(raw_issues)
            if raw_issues
            else parse_file.infer_issues_url(fixed_url)
        )

        mod_info.append(
            {
                "parsed": "horizon-mod.toml",
                "file": os.path.basename(jar_path),
                "modid": str(data.get("id", "") or ""),
                "name": str(data.get("name") or data.get("id") or os.path.basename(jar_path)),
                "version": str(data.get("version", "") or ""),
                "icon": parse_file.normalize_icon_field(data.get("icon") or data.get("logo") or ""),
                "url": fixed_url,
                "issues": issues_url,
                "author": parse_file.normalize_authors_field(
                    data.get("authors", data.get("author", []))
                ),
                "contributors": parse_file.normalize_authors_field(data.get("contributors", [])),
                "credits": str(data.get("credits", "") or ""),
                "description": str(data.get("description", "") or ""),
                "license": parse_file.normalize_license_field(data.get("license", "")),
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
