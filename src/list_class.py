# Primary lookup table: match against META-INF/MANIFEST.MF attributes
# Format: (manifest_attribute, value_substring, class_path_inside_jar)
CLASS_MANIFEST_RULES = [
    ("FMLCorePlugin", "MorePlanetsPlugin", "com/stevekung/moreplanets/core/MorePlanetsMod.class"),
    ("FMLCorePlugin", "ObfuscatePlugin", "com/mrcrayfish/obfuscate/Obfuscate.class"),
    ("FMLCorePlugin", "multihotbar.asm.FmlLoadingPlugin", "com/rolandoislas/multihotbar/asm/ModContainer.class"),
    ("Implementation-Title", "Bansoukou", "zone/rong/bansoukou/BansoukouCoreMod$Container.class"),
]

# Secondary lookup table: direct .class paths checked when CLASS_MANIFEST_RULES finds no match
CLASS_DIRECT_PATHS = [
    "com/brandon3055/csg/CSG.class",
    "thelm/wrapup/WrapUp.class",
]
