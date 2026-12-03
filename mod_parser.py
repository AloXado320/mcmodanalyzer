import io
import json
import os
import re
import zipfile

import json_repair
import view_utils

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


class ModParser:
    SUPPORTED_EXTENSIONS = (
        ".jar",
        ".zip",
        ".litemod",
        ".jar.disabled",
        ".zip.disabled",
        ".litemod.disabled",
    )

    def __init__(self, jar_in_jar: bool = False, max_jij_depth: int = 3):
        self.jar_in_jar = jar_in_jar
        self.max_jij_depth = max_jij_depth

    @staticmethod
    def is_supported_file(filename: str) -> bool:
        return filename.lower().endswith(ModParser.SUPPORTED_EXTENSIONS)

    def parse_file(self, jar_path: str):
        """Open the archive from disk and extract all mod metadata + icon bytes."""
        try:
            with zipfile.ZipFile(jar_path, "r") as jar_file:
                return self.get_mod_info(jar_file, jar_path, depth=0)
        except (zipfile.BadZipFile, OSError) as e:
            print(f"Error opening archive \"{os.path.basename(jar_path)}\": {e}")
            return [
                {
                    "name": os.path.basename(jar_path),
                    "version": "",
                    "icon": "",
                    "icon_data": None,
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
        if HAS_TOML:
            if "META-INF/neoforge.mods.toml" in names:
                self.get_toml_mod_info(mod_info_list, jar_file, jar_path, "META-INF/neoforge.mods.toml")
            if "META-INF/mods.toml" in names:
                self.get_toml_mod_info(mod_info_list, jar_file, jar_path, "META-INF/mods.toml")

        # Forge / NeoForge Jar-in-Jar metadata
        if self.jar_in_jar and "META-INF/jarjar/metadata.json" in names:
            nested_paths.extend(self.get_jarjar_paths(jar_file, "META-INF/jarjar/metadata.json"))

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
        if HAS_YAML:
            for yml_name in ("paper-plugin.yml", "plugin.yml"):
                if yml_name in names:
                    self.get_yml_mod_info(mod_info_list, jar_file, jar_path, yml_name)

        # Fallback 1: Forge FML annotation cache (only if no primary metadata was found)
        if not mod_info_list and "META-INF/fml_cache_annotation.json" in names:
            self.get_fml_cache_fallback_entries(mod_info_list, jar_file, jar_path)

        # Fallback 2: Risugami's ModLoader
        if not mod_info_list:
            rml_pattern = re.compile(r"^mod_(\w+)\.class$")
            self.get_rml_name(mod_info_list, jar_file, jar_path, rml_pattern)

        # Fallback 3: Raw filename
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
            if view_utils.is_valid_metadata_value(m.get("version", ""))
        }
        for entry in mod_info_list:
            if not view_utils.is_valid_metadata_value(entry.get("version", "")):
                entry["version"] = known_versions.get(entry["name"], "NONE")
            entry["icon_data"] = self.read_icon_bytes(jar_file, entry.get("icon", ""))
            entry["nested_mods"] = []

        # Parse declared JAR-in-JAR entries in memory (no temp files)
        if self.jar_in_jar and nested_paths and depth < self.max_jij_depth:
            nested_results = self.parse_nested_jars(jar_file, nested_paths, depth + 1)
            mod_info_list[0]["nested_mods"] = nested_results

        return mod_info_list

    # ------------------------------------------------------------------
    # Forge fallback chain: Forge metadata -> fml_cache_annotation -> MANIFEST.MF
    # ------------------------------------------------------------------
    def _read_fml_cache_annotations(self, jar_file: zipfile.ZipFile) -> list:
        file_data = "META-INF/fml_cache_annotation.json"
        if file_data not in jar_file.namelist():
            return []
        try:
            with jar_file.open(file_data) as f:
                data = json.load(f)
        except Exception:
            return []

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

    def _apply_forge_fallbacks(self, entry: dict, jar_file: zipfile.ZipFile, fml_cache_holder: list):
        """Resolve invalid/missing Forge name or version via FML cache, then MANIFEST.MF."""
        name_valid = view_utils.is_valid_metadata_value(entry.get("name", ""))
        ver_valid = view_utils.is_valid_metadata_value(entry.get("version", ""))

        if name_valid and ver_valid:
            return

        if fml_cache_holder[0] is None:
            fml_cache_holder[0] = self._read_fml_cache_annotations(jar_file)

        match = self._find_fml_cache_match(fml_cache_holder[0], entry.get("modid", ""))

        if not name_valid:
            if match and view_utils.is_valid_metadata_value(match.get("name", "")):
                entry["name"] = match["name"]
            elif match and view_utils.is_valid_metadata_value(match.get("modid", "")):
                entry["name"] = match["modid"]
            elif view_utils.is_valid_metadata_value(entry.get("modid", "")):
                entry["name"] = entry["modid"]
            else:
                entry["name"] = entry.get("file", "")

        if not ver_valid:
            if match and view_utils.is_valid_metadata_value(match.get("version", "")):
                entry["version"] = match["version"]
            else:
                manifest_ver = view_utils.resolve_manifest_version(jar_file)
                entry["version"] = manifest_ver if manifest_ver else ""

    def get_fml_cache_fallback_entries(self, mod_info, jar_file, jar_path):
        fml_entries = self._read_fml_cache_annotations(jar_file)
        if not fml_entries:
            return

        manifest_ver = None
        for item in fml_entries:
            name = (
                item.get("name")
                if view_utils.is_valid_metadata_value(item.get("name", ""))
                else item.get("modid", "")
            )
            if not view_utils.is_valid_metadata_value(name):
                name = os.path.basename(jar_path)

            version = item.get("version", "")
            if not view_utils.is_valid_metadata_value(version):
                if manifest_ver is None:
                    manifest_ver = view_utils.resolve_manifest_version(jar_file)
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
                print(f"Error reading nested JAR \"{clean_path}\": {e}")

        return nested_mods

    def get_jarjar_paths(self, jar_file: zipfile.ZipFile, file_data: str) -> list:
        content = self.read_json_diff_encoding(jar_file, file_data)
        if not content:
            return []
        try:
            data = json_repair.loads(content)
            if isinstance(data, dict):
                return [
                    item.get("path", "")
                    for item in data.get("jars", [])
                    if isinstance(item, dict) and item.get("path")
                ]
        except Exception as e:
            print(f"Error parsing \"{file_data}\": {e}")
        return []

    # ------------------------------------------------------------------
    # Metadata parsers
    # ------------------------------------------------------------------
    def get_json_mod_info(self, mod_info, jar_file, jar_path, file_data, nested_paths):
        content = self.read_json_diff_encoding(jar_file, file_data)
        if not content:
            return

        try:
            data = json_repair.loads(content)
            if not isinstance(data, dict):
                return
        except Exception as e:
            print(f"Error decoding \"{file_data}\" inside \"{os.path.basename(jar_path)}\": {e}")
            return

        entry_info = {"parsed": file_data, "file": os.path.basename(jar_path)}

        if file_data == "quilt.mod.json":
            quilt_loader = data.get("quilt_loader", {})
            metadata = quilt_loader.get("metadata", {})
            contact = metadata.get("contact", {})

            entry_info["name"] = metadata.get("name", quilt_loader.get("id", ""))
            entry_info["version"] = quilt_loader.get("version", "")
            entry_info["icon"] = view_utils.normalize_icon_field(metadata.get("icon", ""))
            entry_info["description"] = metadata.get("description", "")
            entry_info["license"] = view_utils.normalize_license_field(metadata.get("license", ""))
            entry_info["url"] = view_utils.ensure_https(contact.get("homepage", ""))
            entry_info["issues"] = view_utils.ensure_https(contact.get("issues", ""))

            authors_str, contribs_str = view_utils.split_quilt_contributors(
                metadata.get("contributors", {})
            )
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
            entry_info["icon"] = view_utils.normalize_icon_field(data.get(icon_key, ""))
            entry_info["url"] = view_utils.ensure_https(contact.get("homepage", data.get("url", "")))
            entry_info["issues"] = view_utils.ensure_https(contact.get("issues", ""))
            entry_info["description"] = data.get("description", "")
            entry_info["license"] = view_utils.normalize_license_field(data.get("license", ""))
            entry_info["author"] = view_utils.normalize_authors_field(
                data.get("authors", data.get("author", []))
            )
            entry_info["contributors"] = view_utils.normalize_authors_field(
                data.get("contributors", [])
            )

            # Fabric declares embedded JARs in "jars": [{"file": "META-INF/jars/..."}]
            if self.jar_in_jar:
                for item in data.get("jars", []):
                    if isinstance(item, dict) and item.get("file"):
                        nested_paths.append(item["file"])
                    elif isinstance(item, str):
                        nested_paths.append(item)

        mod_info.append(entry_info)

    def _load_toml(self, raw_bytes: bytes) -> dict:
        text = raw_bytes.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
        try:
            return _toml_loader.loads(text)
        except Exception:
            sanitized = view_utils.sanitize_toml(text)
            return _toml_loader.loads(sanitized)

    def get_toml_mod_info(self, mod_info, jar_file, jar_path, file_data):
        try:
            with jar_file.open(file_data, "r") as f:
                data = self._load_toml(f.read())
        except Exception as e:
            print(f"Error decoding \"{file_data}\" inside \"{os.path.basename(jar_path)}\": {e}")
            return

        file_data_name = file_data.split("/")[-1]
        names = set(jar_file.namelist())
        fml_cache_holder = [None]

        for mod in data.get("mods", []):
            icon = view_utils.normalize_icon_field(mod.get("logoFile", data.get("logoFile", "")))
            if not icon or icon not in names:
                icon = view_utils.find_fallback_icon(jar_file)

            entry_info = {
                "parsed": file_data_name,
                "file": os.path.basename(jar_path),
                "modid": mod.get("modId", ""),
                "name": mod.get("displayName", ""),
                "version": mod.get("version", ""),
                "icon": icon,
                "url": view_utils.ensure_https(mod.get("displayURL", data.get("displayURL", ""))),
                "author": view_utils.normalize_authors_field(mod.get("authors", data.get("authors", ""))),
                "description": mod.get("description", data.get("description", "")),
                "credits": mod.get("credits", data.get("credits", "")),
                "license": view_utils.normalize_license_field(data.get("license", "")),
                "issues": view_utils.ensure_https(data.get("issueTrackerURL", "")),
            }
            self._apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder)
            mod_info.append(entry_info)

    def get_fml_mcmod_info(self, mod_info, jar_file, jar_path, file_data):
        content = self.read_json_diff_encoding(jar_file, file_data)
        if not content:
            return

        try:
            data = json_repair.loads(content)
        except Exception as e:
            print(f"Error decoding \"{file_data}\" inside \"{os.path.basename(jar_path)}\": {e}")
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
            fixed_url = view_utils.ensure_https(view_utils.fix_curseforge_url(raw_url))
            raw_authors = mod_entry.get("authorList") or mod_entry.get("authors") or []

            entry_info = {
                "parsed": file_data,
                "file": os.path.basename(jar_path),
                "modid": mod_entry.get("modid", ""),
                "name": mod_entry.get("name", ""),
                "version": mod_entry.get("version", ""),
                "icon": view_utils.normalize_icon_field(mod_entry.get("logoFile", "")),
                "url": fixed_url,
                "author": view_utils.normalize_authors_field(raw_authors),
                "description": mod_entry.get("description", ""),
                "credits": mod_entry.get("credits", ""),
                "issues": view_utils.infer_issues_url(fixed_url),
            }
            self._apply_forge_fallbacks(entry_info, jar_file, fml_cache_holder)
            mod_info.append(entry_info)

    def get_yml_mod_info(self, mod_info, jar_file, jar_path, file_data):
        try:
            with jar_file.open(file_data) as f:
                data = yaml.safe_load(f)
            if not isinstance(data, dict):
                return
        except Exception as e:
            print(f"Error decoding \"{file_data}\" inside \"{os.path.basename(jar_path)}\": {e}")
            return

        author_str = view_utils.normalize_authors_field(
            data.get("authors") or data.get("author") or ""
        )
        url = view_utils.ensure_https(str(data.get("website", "") or ""))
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
                "issues": view_utils.infer_issues_url(url),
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

    def read_icon_bytes(self, jar_file: zipfile.ZipFile, icon_file: str):
        if not icon_file:
            return None
        target = icon_file.replace("\\", "/").lstrip("./").lower()
        try:
            for name in jar_file.namelist():
                if name.replace("\\", "/").lstrip("./").lower() == target:
                    with jar_file.open(name) as f:
                        return f.read()
        except Exception as e:
            print(f"Error reading icon {icon_file}: {e}")
        return None

    def read_json_diff_encoding(self, jar_file: zipfile.ZipFile, file_data: str):
        with jar_file.open(file_data, "r") as f:
            raw = f.read()
        for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        print(f"Error: Unable to decode {file_data}.")
        return None
