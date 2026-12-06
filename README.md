# MC Mod Analyzer
A Python GUI tool to analyze MC mod metadata with a familiar interface.

![screenshot](https://raw.githubusercontent.com/AloXado320/mcmodanalyzer/main/screenshot.png)

<p align="center"><sub>Fabulously Optimized 14.1.2 mod list loaded in MC Mod Analyzer.</sub></p>

---
## Features
- Support for most mod metadata files (Fabric, Quilt, Forge, NeoForge)
- Extra fallbacks if a name and/or version fails to parse in the main metadata file.
- Multiple parsing fixes for mods with malformed metadata.
- Config options such as colored text and credits/collaborators view.
- Real time list refresh when a mod it's added or removed.
- Checkbox to disable/enable mod entries.
- Toggle to view Jar-in-Jar file list inside a mod (as Embedded JARs).
- Toggle to view metadata from class files from some older Forge mods using a lookup table.

---
## Requirements
Tested on Python 3.10 using PySide2, though PySide6 can be used on later versions. It's recommended to use a virtual environment.

```sh
$ python3 -m venv mcmodanalyze
$ source mcmodanalyze/bin/activate
$ pip install pyside2
$ pip install tomli
$ pip install yaml
```

---
## Running
To run the tool from your system's command-line and try it out, you can execute the following command:

```sh
$ git clone https://github.com/AloXado320/mcmodanalyzer.git
$ cd mcmodanalyzer
$ python3 main.py
```

---
## Third-Party Code
| **Program**    | **Version** | **Author**  | **License** | **Comment**                                                                            |
|----------------|-------------|-------------|-------------|----------------------------------------------------------------------------------------|
| classfile.py   | N/A         | joelhockey  | MIT         | To parse metadata stored in class files in some old Forge mods, forked and updated.    |
| json_repair.py | 0.29.2      | mangiucugna | MIT         | To fix malformed json files in mods, last version with a single file, slightly edited. |
