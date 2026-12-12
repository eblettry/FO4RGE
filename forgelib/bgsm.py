"""
Read/write Fallout 4 .bgsm material files. A field-for-field port of ousnius' Material Editor
(MaterialLib/BaseMaterialFile.cs + BGSM.cs), every version branch included, so a file read and
written back comes out byte-identical. Colours are kept as the raw float triples.
"""
import struct

SIGNATURE = 0x4D534742  # b"BGSM"
BLEND_MODES = {"unknown": (0, 6, 7), "none": (0, 0, 0), "standard": (1, 6, 7),
               "additive": (1, 6, 0), "multiplicative": (1, 4, 1)}
_BLEND_BY_RAW = {v: k for k, v in BLEND_MODES.items()}


class _R:
    def __init__(self, data):
        self.d, self.i = data, 0

    def take(self, fmt):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def u32(self): return self.take("I")
    def f32(self): return self.take("f")
    def u8(self): return self.take("B")
    def b(self): return self.take("B") != 0
    def color(self): return list(self.take("3f"))

    def s(self):
        n = self.u32()
        raw = self.d[self.i:self.i + n]
        self.i += n
        if raw.endswith(b"\0"):
            raw = raw[:-1]
        return raw.decode("utf-8", "replace")


class _W:
    def __init__(self):
        self.parts = []

    def put(self, fmt, *v): self.parts.append(struct.pack("<" + fmt, *v))
    def u32(self, v): self.put("I", int(v))
    def f32(self, v): self.put("f", float(v))
    def u8(self, v): self.put("B", int(v))
    def b(self, v): self.put("B", 1 if v else 0)
    def color(self, c): self.put("3f", *[float(x) for x in c])

    def s(self, v):
        raw = (v or "").encode("utf-8") + b"\0"
        self.u32(len(raw))
        self.parts.append(raw)

    def data(self): return b"".join(self.parts)


def defaults():
    """A new material, as Material Editor's SetDefaults makes it (Version 2 = Fallout 4)."""
    return dict(
        Version=2, TileU=True, TileV=True, UOffset=0.0, VOffset=0.0, UScale=1.0, VScale=1.0,
        Alpha=1.0, AlphaBlendMode="none", AlphaTestRef=128, AlphaTest=False,
        ZBufferWrite=True, ZBufferTest=True, ScreenSpaceReflections=False,
        WetnessControlScreenSpaceReflections=False, Decal=False, TwoSided=False,
        DecalNoFade=False, NonOccluder=False, Refraction=False, RefractionFalloff=False,
        RefractionPower=0.0, EnvironmentMapping=False, EnvironmentMappingMaskScale=1.0,
        DepthBias=False, GrayscaleToPaletteColor=False, MaskWrites=63,
        DiffuseTexture="", NormalTexture="", SmoothSpecTexture="", GreyscaleTexture="",
        EnvmapTexture="", GlowTexture="", InnerLayerTexture="", WrinklesTexture="",
        DisplacementTexture="", SpecularTexture="", LightingTexture="", FlowTexture="",
        DistanceFieldAlphaTexture="", EnableEditorAlphaRef=False,
        Translucency=False, TranslucencyThickObject=False,
        TranslucencyMixAlbedoWithSubsurfaceColor=False, TranslucencySubsurfaceColor=[0.0, 0.0, 0.0],
        TranslucencyTransmissiveScale=0.0, TranslucencyTurbulence=0.0,
        RimLighting=False, RimPower=2.0, BackLightPower=0.0, SubsurfaceLighting=False,
        SubsurfaceLightingRolloff=0.3, SpecularEnabled=False, SpecularColor=[1.0, 1.0, 1.0],
        SpecularMult=1.0, Smoothness=1.0, FresnelPower=5.0, WetnessControlSpecScale=-1.0,
        WetnessControlSpecPowerScale=-1.0, WetnessControlSpecMinvar=-1.0,
        WetnessControlEnvMapScale=-1.0, WetnessControlFresnelPower=-1.0,
        WetnessControlMetalness=-1.0, PBR=False, CustomPorosity=False, PorosityValue=0.0,
        RootMaterialPath="", AnisoLighting=False, EmitEnabled=False,
        EmittanceColor=[1.0, 1.0, 1.0], EmittanceMult=1.0, ModelSpaceNormals=False,
        ExternalEmittance=False, LumEmittance=0.0, UseAdaptativeEmissive=False,
        AdaptativeEmissive_ExposureOffset=0.0, AdaptativeEmissive_FinalExposureMin=0.0,
        AdaptativeEmissive_FinalExposureMax=0.0, BackLighting=False, ReceiveShadows=False,
        HideSecret=False, CastShadows=False, DissolveFade=False, AssumeShadowmask=False,
        Glowmap=False, EnvironmentMappingWindow=False, EnvironmentMappingEye=False, Hair=False,
        HairTintColor=[128 / 255, 128 / 255, 128 / 255], Tree=False, Facegen=False, SkinTint=False,
        Tessellate=False, DisplacementTextureBias=-0.5, DisplacementTextureScale=10.0,
        TessellationPnScale=1.0, TessellationBaseFactor=1.0, TessellationFadeDistance=0.0,
        GrayscaleToPaletteScale=1.0, SkewSpecularAlpha=False, Terrain=False, UnkInt1=0,
        TerrainThresholdFalloff=0.0, TerrainTilingDistance=0.0, TerrainRotationAngle=0.0)


def _fields(io, m, reading):
    """Walks the file layout once. io is a _R (reading: fills m) or _W (writing: reads m)."""
    def f(kind, name):
        if reading:
            m[name] = getattr(io, kind)()
        else:
            getattr(io, kind)(m[name])

    v = lambda: m["Version"]
    # ---- BaseMaterialFile
    if reading:
        if io.u32() != SIGNATURE:
            raise ValueError("not a BGSM file")
        m["Version"] = io.u32()
        tile = io.u32()
        m["TileU"], m["TileV"] = bool(tile & 2), bool(tile & 1)
    else:
        io.u32(SIGNATURE)
        io.u32(m["Version"])
        io.u32((2 if m["TileU"] else 0) + (1 if m["TileV"] else 0))
    for n in ("UOffset", "VOffset", "UScale", "VScale", "Alpha"):
        f("f32", n)
    if reading:
        raw = (io.u8(), io.u32(), io.u32())
        if raw not in _BLEND_BY_RAW:
            raise ValueError(f"unknown alpha blend mode {raw}")
        m["AlphaBlendMode"] = _BLEND_BY_RAW[raw]
    else:
        a, b, c = BLEND_MODES[m["AlphaBlendMode"].lower()]
        io.u8(a); io.u32(b); io.u32(c)
    f("u8", "AlphaTestRef")
    for n in ("AlphaTest", "ZBufferWrite", "ZBufferTest", "ScreenSpaceReflections",
              "WetnessControlScreenSpaceReflections", "Decal", "TwoSided", "DecalNoFade",
              "NonOccluder", "Refraction", "RefractionFalloff"):
        f("b", n)
    f("f32", "RefractionPower")
    if v() < 10:
        f("b", "EnvironmentMapping"); f("f32", "EnvironmentMappingMaskScale")
    else:
        f("b", "DepthBias")
    f("b", "GrayscaleToPaletteColor")
    if v() >= 6:
        f("u8", "MaskWrites")
    # ---- BGSM
    for n in ("DiffuseTexture", "NormalTexture", "SmoothSpecTexture", "GreyscaleTexture"):
        f("s", n)
    if v() > 2:
        for n in ("GlowTexture", "WrinklesTexture", "SpecularTexture", "LightingTexture", "FlowTexture"):
            f("s", n)
        if v() >= 17:
            f("s", "DistanceFieldAlphaTexture")
    else:
        for n in ("EnvmapTexture", "GlowTexture", "InnerLayerTexture", "WrinklesTexture", "DisplacementTexture"):
            f("s", n)
    f("b", "EnableEditorAlphaRef")
    if v() >= 8:
        f("b", "Translucency"); f("b", "TranslucencyThickObject")
        f("b", "TranslucencyMixAlbedoWithSubsurfaceColor"); f("color", "TranslucencySubsurfaceColor")
        f("f32", "TranslucencyTransmissiveScale"); f("f32", "TranslucencyTurbulence")
    else:
        f("b", "RimLighting"); f("f32", "RimPower"); f("f32", "BackLightPower")
        f("b", "SubsurfaceLighting"); f("f32", "SubsurfaceLightingRolloff")
    f("b", "SpecularEnabled"); f("color", "SpecularColor"); f("f32", "SpecularMult")
    f("f32", "Smoothness"); f("f32", "FresnelPower"); f("f32", "WetnessControlSpecScale")
    f("f32", "WetnessControlSpecPowerScale"); f("f32", "WetnessControlSpecMinvar")
    if v() < 10:
        f("f32", "WetnessControlEnvMapScale")
    f("f32", "WetnessControlFresnelPower"); f("f32", "WetnessControlMetalness")
    if v() > 2:
        f("b", "PBR")
        if v() >= 9:
            f("b", "CustomPorosity"); f("f32", "PorosityValue")
    f("s", "RootMaterialPath")
    f("b", "AnisoLighting"); f("b", "EmitEnabled")
    if m["EmitEnabled"]:
        f("color", "EmittanceColor")
    f("f32", "EmittanceMult"); f("b", "ModelSpaceNormals"); f("b", "ExternalEmittance")
    if v() >= 12:
        f("f32", "LumEmittance")
    if v() >= 13:
        f("b", "UseAdaptativeEmissive"); f("f32", "AdaptativeEmissive_ExposureOffset")
        f("f32", "AdaptativeEmissive_FinalExposureMin"); f("f32", "AdaptativeEmissive_FinalExposureMax")
    if v() < 8:
        f("b", "BackLighting")
    for n in ("ReceiveShadows", "HideSecret", "CastShadows", "DissolveFade", "AssumeShadowmask", "Glowmap"):
        f("b", n)
    if v() < 7:
        f("b", "EnvironmentMappingWindow"); f("b", "EnvironmentMappingEye")
    f("b", "Hair"); f("color", "HairTintColor")
    for n in ("Tree", "Facegen", "SkinTint", "Tessellate"):
        f("b", n)
    if v() < 3:
        for n in ("DisplacementTextureBias", "DisplacementTextureScale", "TessellationPnScale",
                  "TessellationBaseFactor", "TessellationFadeDistance"):
            f("f32", n)
    f("f32", "GrayscaleToPaletteScale")
    if v() >= 1:
        f("b", "SkewSpecularAlpha")
    if v() >= 3:
        f("b", "Terrain")
        if m["Terrain"]:
            if v() == 3:
                f("u32", "UnkInt1")
            f("f32", "TerrainThresholdFalloff"); f("f32", "TerrainTilingDistance"); f("f32", "TerrainRotationAngle")


def loads(data):
    m = defaults()
    r = _R(data)
    _fields(r, m, True)
    if r.i != len(data):
        raise ValueError(f"{len(data) - r.i} unread bytes at the end: unsupported layout")
    return m


def dumps(m):
    full = defaults()
    full.update(m)
    w = _W()
    _fields(w, full, False)
    return w.data()


def load(path):
    with open(path, "rb") as f:
        return loads(f.read())


def save(path, m):
    with open(path, "wb") as f:
        f.write(dumps(m))
