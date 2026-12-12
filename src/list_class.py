# 1. FML cache lookup table: match against name or modid parsed from fml_cache_annotation.json
# Format: (fml_cache_name_or_modid, class_path_inside_jar)
CLASS_FMLCACHE_RULES = [
    ("Just Enough HarvestCraft", "net/pearx/jehc/Jehc.class"),
    ("Minecart AI Fix", "nge/lk/mods/minecartaifix/MinecartAIFixModContainer.class"),
]

# 2. MANIFEST.MF lookup table: match against META-INF/MANIFEST.MF attributes
# Format: (manifest_attribute, value_substring, class_path_inside_jar)
CLASS_MANIFEST_RULES = [
    ("AccessTransformer", "micdoodlecore_at", "micdoodle8/mods/miccore/MicdoodleModContainer.class"),
    ("FMLAT", "minechem_at", "minechem/Minechem.class"),
    ("FMLAT", "moreplanets_at", "com/stevekung/moreplanets/core/MorePlanetsMod.class"),
    ("FMLAT", "moreplanets_at", "stevekung/mods/moreplanets/core/MorePlanetsCore.class"),
    ("FMLAT", "moreplanets_at", "stevekung/mods/moreplanets/core/MorePlanetsMod.class"),
    ("FMLAT", "stevekunglib_at", "stevekung/mods/stevekunglib/core/SteveKunGLib.class"),
    ("FMLAT", "stevekung_lib_at", "com/stevekung/lib/core/SteveKunGLib.class"),
    ("FMLCorePlugin", "AssetMoverCore", "com/cleanroommc/assetmover/AssetMoverModContainer.class"),
    ("FMLCorePlugin", "BiomeTweakerCore", "me/superckl/biometweakercore/ModBiomeTweakerCore.class"),
    ("FMLCorePlugin", "FlarePlugin", "com/cleanroommc/flare/core/FlareMod.class"),
    ("FMLCorePlugin", "MixinBooterPlugin", "zone/rong/mixinbooter/MixinBooterPlugin$Container.class"),
    ("FMLCorePlugin", "NMCLCCoreMod", "com/henrikstabell/nmclc/NMCLCMod.class"),
    ("FMLCorePlugin", "ObfuscatePlugin", "com/mrcrayfish/obfuscate/Obfuscate.class"),
    ("FMLCorePlugin", "multihotbar.asm.FmlLoadingPlugin", "com/rolandoislas/multihotbar/asm/ModContainer.class"),
    ("Implementation-Title", "Bansoukou", "zone/rong/bansoukou/BansoukouCoreMod$Container.class"),
    ("Implementation-Title", "PackagedAuto", "thelm/packagedauto/PackagedAuto.class"),
]

# 3. Direct lookup table: .class paths checked when previous tables find no match
CLASS_DIRECT_PATHS = [
    "com/brandon3055/csg/CSG.class",
    "cyano/lootable/LootableBodies.class",
    "stevekung/mods/moreplanets/core/MorePlanetsCore.class",
    "thelm/wrapup/WrapUp.class",
]
