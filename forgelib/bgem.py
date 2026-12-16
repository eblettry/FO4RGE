"""
Write Fallout 4 .bgem effect materials (Version 2), as ousnius' Material Editor (BGEM.cs) lays them
out: the same BaseMaterialFile header as a .bgsm, then the effect shader's own fields. FO4RGE uses
them for glass: the game blends an effect shader, as the vanilla vertibird's canopy
(Materials\\Vehicles\\Vertibird\\VertibirdGlass.BGEM), but draws blended lit (.bgsm) glass as nothing.
"""
import struct
from forgelib.bgsm import BLEND_MODES, _W, _R

SIGNATURE = 0x4D454742  # b"BGEM"


def defaults():
    return dict(
        Version=2, TileU=True, TileV=True, UOffset=0.0, VOffset=0.0, UScale=1.0, VScale=1.0,
        Alpha=1.0, AlphaBlendMode="standard", AlphaTestRef=128, AlphaTest=False,
        ZBufferWrite=False, ZBufferTest=True, ScreenSpaceReflections=False,
        WetnessControlScreenSpaceReflections=False, Decal=False, TwoSided=True,
        DecalNoFade=False, NonOccluder=False, Refraction=False, RefractionFalloff=False,
        RefractionPower=0.0, EnvironmentMapping=False, EnvironmentMappingMaskScale=1.0,
        GrayscaleToPaletteColor=False,
        BaseTexture="", GrayscaleTexture="", EnvmapTexture="", NormalTexture="", EnvmapMaskTexture="",
        BloodEnabled=False, EffectLightingEnabled=True, FalloffEnabled=False,
        FalloffColorEnabled=False, GrayscaleToPaletteAlpha=False, SoftEnabled=False,
        BaseColor=[1.0, 1.0, 1.0], BaseColorScale=1.0, FalloffStartAngle=1.0, FalloffStopAngle=1.0,
        FalloffStartOpacity=0.0, FalloffStopOpacity=0.0, LightingInfluence=1.0, EnvmapMinLOD=0,
        SoftDepth=100.0)


def _fields(io, m, reading):
    def f(kind, name):
        if reading:
            m[name] = getattr(io, kind)()
        else:
            getattr(io, kind)(m[name])
    if reading:
        if io.u32() != SIGNATURE:
            raise ValueError("not a BGEM file")
        m["Version"] = io.u32()
        if m["Version"] != 2:
            raise ValueError(f"BGEM version {m['Version']}: only Fallout 4's (2) is supported")
        tile = io.u32()
        m["TileU"], m["TileV"] = bool(tile & 2), bool(tile & 1)
    else:
        io.u32(SIGNATURE); io.u32(2)
        io.u32((2 if m["TileU"] else 0) + (1 if m["TileV"] else 0))
    for n in ("UOffset", "VOffset", "UScale", "VScale", "Alpha"):
        f("f32", n)
    if reading:
        raw = (io.u8(), io.u32(), io.u32())
        m["AlphaBlendMode"] = {v: k for k, v in BLEND_MODES.items()}.get(raw, "unknown")
    else:
        a, b, c = BLEND_MODES[m["AlphaBlendMode"].lower()]
        io.u8(a); io.u32(b); io.u32(c)
    f("u8", "AlphaTestRef")
    for n in ("AlphaTest", "ZBufferWrite", "ZBufferTest", "ScreenSpaceReflections",
              "WetnessControlScreenSpaceReflections", "Decal", "TwoSided", "DecalNoFade",
              "NonOccluder", "Refraction", "RefractionFalloff"):
        f("b", n)
    f("f32", "RefractionPower")
    f("b", "EnvironmentMapping"); f("f32", "EnvironmentMappingMaskScale")   # version < 10
    f("b", "GrayscaleToPaletteColor")
    # ---- BGEM
    for n in ("BaseTexture", "GrayscaleTexture", "EnvmapTexture", "NormalTexture", "EnvmapMaskTexture"):
        f("s", n)
    for n in ("BloodEnabled", "EffectLightingEnabled", "FalloffEnabled", "FalloffColorEnabled",
              "GrayscaleToPaletteAlpha", "SoftEnabled"):
        f("b", n)
    f("color", "BaseColor"); f("f32", "BaseColorScale")
    for n in ("FalloffStartAngle", "FalloffStopAngle", "FalloffStartOpacity", "FalloffStopOpacity",
              "LightingInfluence"):
        f("f32", n)
    f("u8", "EnvmapMinLOD"); f("f32", "SoftDepth")


def dumps(m):
    full = defaults(); full.update(m)
    w = _W(); _fields(w, full, False)
    return w.data()


def loads(data):
    m = defaults(); r = _R(data); _fields(r, m, True)
    if r.i != len(data):
        raise ValueError(f"{len(data) - r.i} unread bytes at the end: unsupported layout")
    return m


def load(path):
    with open(path, "rb") as f:
        return loads(f.read())


def save(path, m):
    with open(path, "wb") as f:
        f.write(dumps(m))
