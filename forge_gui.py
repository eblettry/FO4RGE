"""
FO4RGE window: edit a project, run the build stages, set tool paths, start new projects.
Runs as FO4RGE.exe (build_exe.bat) or with Python 3.11+:  python forge_gui.py

The stage code (forge.py, stages\\, forgelib\\) is read from the folder next to the exe, not
baked into it, so updating those files updates FO4RGE without rebuilding the exe.
"""
import weakref, contextlib, importlib, io, json, os, queue, re, shutil, sys, threading, traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
# Standard modules the stage code uses. Imported here so PyInstaller packs them into the exe.
import fnmatch, glob, hashlib, math, struct, subprocess, time, tomllib, zipfile  # noqa: F401

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PROJECTS = os.path.join(HERE, "projects")
TOOLS_FILE = os.path.join(HERE, "tools.toml")
APP = "FO4RGE"


def lib(name):
    """stage code is loaded from disk at run time (see the docstring)"""
    return importlib.import_module(name)


# ============================================================== project file schema
class F:
    """one field: dotted path in the TOML, label, kind, help"""
    def __init__(self, path, label, kind="str", help="", choices=None, default=None, filetypes=None,
                 width=40, relative=True, types=None):
        self.path, self.label, self.kind, self.help = path, label, kind, help
        self.choices, self.default, self.filetypes, self.width = choices, default, filetypes, width
        self.relative = relative
        self.types = types              # object types this column is for (None = all)


class T:
    """a table: a list of rows (TOML [[array]]); cols are fields relative to each row"""
    def __init__(self, path, label, cols, help="", new=None):
        self.path, self.label, self.cols, self.help, self.new = path, label, cols, help, new or {}
        self.kind = "table"


MENUS = ["Decorations", "Furniture", "Structures", "Power", "Defense", "Resources", "Crafting"]
BLENDS = ["", "none", "standard", "additive", "multiplicative"]
TYPES = ["static", "container", "furniture", "bed", "light", "switch", "door", "boat", "vehicle", "helicopter", "plane"]

SECTIONS = [
    ("Mod", "Name, version and what the mod page says.", [
        F("mod.name", "Mod name", help="used for the release zip's name"),
        F("package.version", "Version", width=12),
        F("package.description", "Description", "text", help="first lines of the mod-page text file"),
        F("package.requires", "Requirements", "lines", help="one per line"),
        F("package.plugin_name", "Plugin name in release", width=24,
          help="the plugin's file name in the release zip, e.g. DoorsMerged.esp; empty = as built. The "
               "menu inis in the zip are changed to match (renaming the plugin by hand breaks them: its "
               "objects' menu tabs don't show). Set it before the first public release and never change it after: "
               "saves remember objects by the plugin's file name, so a renamed plugin breaks saves made with the old one"),
        F("package.remove_old", "Remove earlier releases", "bool", default=True,
          help="when packaging, delete this project's earlier release zips that have another name (e.g. "
               "from before it was added to another plugin), so only the current one is left. Older "
               "versions under the same name stay. Untick to keep everything"),
    ]),
    ("Model", "The Blender file and how the .nif is made from it.", [
        F("nif.blend", "Blender file", "file", filetypes=[("Blender file", "*.blend")],
          help="forge opens it in the background and never saves it"),
        F("nif.source", "Original model file", "file",
          filetypes=[("3D models", "*.nif *.glb *.gltf *.fbx *.obj *.ply *.stl *.usd *.usda *.usdc *.usdz *.abc")],
          help="a .glb/.fbx/.obj... the Blender file was made from: when it changes, the next build makes the "
               "Blender file from it again (your edits to that .blend are then replaced); empty = none"),
        F("nif.output", "Mesh path", help="under Data\\Meshes, e.g. MyMod\\thing.nif"),
        F("nif.root", "Root node name", width=24),
        F("nif.bsx", "BSX flags", default="HAVOC | ARTICULATED", help="HAVOC | ARTICULATED = 130, like vanilla statics"),
        F("nif.scale", "Scale", "float", width=10,
          help="size multiplier; 70 if your model is in meters (1 game unit = 1.43 cm), empty = 1"),
        F("nif.z_offset", "Height offset", "float", width=10, help="game units added to every vertex (70 = 1 m)"),
        F("nif.collision", "Collision", "choice", choices=["auto", ""], width=24,
          help='"auto" = made from the meshes below; or the name of a collision mesh in the blend; empty = none'),
        F("nif.collision_decimate", "Simplify auto collision", "float", width=10,
          help="1 = full detail, 0.3 = keep 30% of the faces"),
        F("nif.face_budget", "Face budget", "int", width=10,
          help="the most triangles the model may have in game; above it the big parts are thinned (small ones "
               "are kept whole). Empty = 200000 for a model over 300000 (models made for renders or other "
               "games), else all kept; 0 = keep every face"),
        F("nif.bob", "Bob", "bool", default=False,
          help="also make a copy of the mesh that rocks gently for ever, like a boat moored on the water: "
               "<mesh>_bob.nif (e.g. MyMod\\boat_bob.nif). Give that Mesh to the objects that should bob and "
               "keep the still one for the others (on land, on a trailer). Every placed copy rocks in step; "
               "the collision stays still. Not for drivable boats: Fusion Vehicles floats those itself"),
        F("nif.bob_height", "Bob height (m)", "float", width=6,
          help="Bob: how far it rises and falls from the middle, in metres; empty = 0.03 (3 cm)"),
        F("nif.bob_roll", "Bob roll (deg)", "float", width=6,
          help="Bob: how far it rolls side to side, in degrees (it pitches 2/3 of that); empty = 1.5"),
        F("nif.bob_period", "Bob every (s)", "float", width=6,
          help="Bob: seconds for one rise and fall; empty = 5. Roll and pitch run on slightly different "
               "beats so the motion doesn't look like an obvious loop"),
        T("nif.shapes", "Meshes", [
            F("object", "Blender object", width=22),
            F("material_slot", "Material slot", "int", width=6,
              help="empty = the whole mesh; a number = only the faces using that material (0 = first)"),
            F("name", "Part name", width=20, help="name of the split part in the nif"),
            F("material", "Material (.bgsm)", width=28, help="under Data\\Materials"),
            F("textures", "Texture base", width=24, help="under Data\\Textures, + _d/_n/_s.dds"),
            F("cast_shadows", "Shadows", "bool", default=True),
            F("glow", "Glow", "bool", default=False,
              help="lights: this part glows (bulb, tube, lampshade); it gets its own <material>_glow.bgsm"),
            F("glow_strength", "Glow strength", "float", width=8,
              help="how bright a Glow part is; empty = 20 (about like vanilla lights). Lower is dimmer"),
            F("blink", "Blink", "bool", default=False,
              help="a Glow part flashes on and off all the time (beacons, warning lights)"),
            F("blink_pattern", "Blink pattern", "choice", choices=["", "double", "flash", "strobe"],
              help="double (empty) = two quick flashes, as emergency beacons; flash = on half the time; strobe = one short flash"),
            F("blink_period", "Blink every (s)", "float", width=6,
              help="seconds from one flash (or pair of flashes) to the next; empty = 1"),
            F("glow_keep", "Glow keeps texture", "bool", default=False,
              help="screens, gauges, signs: the part glows in its own texture's colours (bright parts glow, "
                   "dark parts stay dark). Off: it glows plain white, like a bulb. Use a low Glow strength, e.g. 1.5"),
            F("collision", "In auto collision", "bool", default=True),
        ], help="each Blender mesh that goes in the .nif, one material each"),
    ]),
    ("Textures", "Your baked PNGs, converted to DDS.", [
        F("textures.source", "PNG folder", "dir", help="name them <base>_d.png, _n.png, _s.png"),
        F("textures.include", "Which PNGs", width=16, help="file pattern, e.g. rib_* or *"),
        F("textures.dir", "Folder in Data\\Textures", width=24),
        F("textures.from_blend", "Take them from the .blend", "bool", default=False,
          help="Blender writes the PNGs from each material's own images first; a PNG newer than the .blend is kept"),
        F("textures.search", "Where to look for images", "lines",
          help="folders searched for images the .blend can't find (one per line), e.g. where the model came from"),
        F("textures.max_size", "Largest size", "int", width=8, help="pixels, default 2048"),
        T("textures.adjust", "Colour adjust", [
            F("textures", "Texture base", width=24, help="the Texture base of the meshes, e.g. liebherr"),
            F("brightness", "Brightness", "float", width=8, help="1 = as is, 1.2 = 20% brighter, 0.8 = darker"),
            F("saturation", "Saturation", "float", width=8, help="1 = as is, 0.7 = less colourful, 1.3 = more"),
            F("hue", "Hue shift", "float", width=8,
              help="degrees, 0 = as is; + goes red > orange > yellow > green, - the other way (orange to yellow: about +8)"),
        ], help="change a colour texture's colour before it goes in game; your PNGs aren't changed",
           new={"brightness": 1.0, "saturation": 1.0, "hue": 0.0}),
    ]),
    ("Materials", "The .bgsm files. Each set is one material, written once per skin.", [
        F("materials.templates_from", "Template folder", width=24,
          help="folder under your game's Data\\Materials whose .bgsm settings are kept; empty = defaults"),
        F("materials.cast_shadows", "Cast shadows", "bool", default=True),
        F("materials.receive_shadows", "Receive shadows", "bool", default=True),
        T("materials.set", "Material sets", [
            F("name", "Name", width=18),
            F("dir", "Folder", width=12),
            F("textures", "Texture base", width=24),
            F("cast_shadows", "Shadows", "bool", default=True),
            F("bgsm.alpha_test", "Cut out", "bool", default=False,
              help="see-through holes: pixels whose colour texture is clear (alpha below 128) aren't drawn, "
                   "for leaves, fences, chains. New project ticks it when the model's material uses its "
                   "texture's alpha. Untick it if parts of your model are missing in game: some models keep "
                   "a mask in the alpha channel that isn't meant as see-through"),
            F("bgsm.alpha_blend", "Alpha blend", "choice", choices=BLENDS, width=14),
            F("bgsm.alpha", "Alpha", "float", width=8, help="0 = invisible, 1 = solid"),
            F("bgsm.two_sided", "Two-sided", "bool", default=False),
        ]),
    ]),
    ("Skins", "Color variants. Each non-default skin becomes a Material Swap in the plugin.", [
        T("materials.skins", "Skins", [
            F("suffix", "Suffix", width=10, help='empty = the default skin; e.g. _mm makes rib_hull_mm.bgsm'),
            F("swap", "Material swap EditorID", width=24,
              help="the name of this skin's Material Swap record in the plugin; empty = made for you "
                   "(<project>_Swap<suffix>, e.g. RIBs_Swap_bos)"),
            F("sets", "Material sets it changes", "list", width=36,
              help="which materials this skin replaces: Names from the Material sets table in the Materials "
                   "section, comma-separated, e.g. rib_hull, rib_outboard. Empty = all of them. The sets left "
                   "out keep the default look"),
            F("own_maps", "Own normal/spec maps", "bool", default=False),
            F("textures_from", "Textures from", width=30,
              help="optional: sets that use another skin's image files instead of their own, as set=suffix, "
                   "comma-separated, e.g. rib_fittings=_pw, rib_outboard=_pw (uses rib_fittings_pw_d/_n/_s). "
                   "Lets several skins share one set of textures"),
        ], new={"suffix": "_new", "own_maps": False}),
    ]),
    ("Plugin", "The .esp: where the objects show up in the workshop and what they cost.", [
        F("plugin.file", "Plugin file", width=30,
          help="the plugin's file name, e.g. MyMod.esp. Keep it once people play with the mod: saves remember "
               "objects by this name, so renaming it breaks saves made with the old one"),
        F("plugin.merge_into", "Add to existing plugin", "file",
          filetypes=[("Plugin", "*.esp *.esl *.esm")],
          help="optional: put this project's objects into a plugin you already have (one of your mods, "
               "or another FO4RGE project's) instead of a plugin of its own. Its other records are left "
               "alone, it keeps its name and ESL flag (Plugin file, Plugin to update and ESL-flagged are "
               "then not used), and it's saved back where it is, with a backup in build\\_work\\backups. "
               "Several projects can share one plugin: give each project its own name"),
        F("plugin.start_from", "Plugin to update", "file", filetypes=[("Plugin", "*.esp *.esl")],
          help="your copy of the plugin; the first run copies it from Data if missing"),
        F("plugin.esl", "ESL-flagged", "bool", default=True, help="takes no load-order slot"),
        F("plugin.place", "Workshop menu", "place", width=44,
          help="where your objects go: pick a menu (a top-level one such as Structures, or any submenu: "
               "FO4RGE's tab goes in it) or an existing category (your objects go straight in, no tab of "
               "their own). The list comes from your load order, saved by each plugin build"),
        F("plugin.submenu", "New submenu", width=24,
          help="optional, for grouping several tabs: the name of a new submenu FO4RGE makes in the menu above "
               "(Workshop menu); your tab goes inside it, one level deeper. "
               "With Tab name empty, this name is your tab instead: one level, your objects in it. The submenu gets "
               "the tab icon as its icon. Other "
               "projects can put their tabs in it too: give the same name in a project added to the same "
               "plugin, or pick it in Workshop menu after a build. With a category picked in Workshop menu (e.g. "
               "Furniture > Chairs, which holds objects, not submenus), FO4RGE turns the category into a menu "
               "of the same name holding the original category and your submenu. With Main menu picked, it's a "
               "new top-level menu, next to Structures and Decorations"),
        F("plugin.absorb_menus", "Absorb menus from", width=40,
          help="optional, to share a top-level menu between your mods: plugins of yours (comma-separated, e.g. "
               "CommonwealthRIBsDriveable.esp) whose own top-level menu has the same name as this one's. When "
               "players have both, their tabs move into this plugin's menu and their own copy leaves the main menu, "
               "so there's one menu; each mod still works alone. FO4RGE reads them from your projects' builds (or "
               "Data), so build those first, and update this mod when you add one"),
        F("plugin.tab.name", "Tab name", width=24,
          help="the name of FO4RGE's own tab, the category your objects show in, in the menu above (e.g. "
               "Chairz in Furniture: Furniture > Chairz > your objects). Empty = New submenu's name if it has one, "
               "else the mod's name"),
        F("plugin.tab.keyword", "Tab keyword EditorID", width=30),
        F("plugin.tab.icon", "Tab icon EditorID", width=30),
        F("plugin.tab.icon_mesh", "Tab icon mesh", width=30, help="under Data\\Meshes"),
        F("plugin.components", "Recipe cost", "dict", help="component EditorID and count, e.g. c_Steel 10"),
    ]),
    ("Objects", "What you can build. One row per object; skins share one mesh.", [
        T("plugin.objects", "Objects", [
            F("type", "Type", "choice", choices=TYPES, default="static", width=10),
            F("name", "Name in game", width=20),
            F("static", "EditorID", width=22),
            F("model", "Mesh", width=22, help="under Data\\Meshes"),
            F("skin", "Skin suffix", width=8, help="empty = default skin"),
            F("recipe", "Recipe EditorID", width=26),
            F("icon", "Item icon EditorID", width=22),
            F("description", "Menu text", width=30,
              help="shown at the top of the workshop menu when the object is selected; empty = none"),
            F("powered", "Powered", "bool", default=True, width=6,
              help="lights only: yes = on when a powered conduit or pylon is near, like vanilla workshop "
                   "lights; no = always on, like a lantern", types=["light"]),
            F("mount", "Mount", "choice", choices=["floor", "ceiling", "wall"], width=7,
              help="lights only: ceiling = it hangs from its top (FO4RGE moves it so); floor = stands on its base", types=["light"]),
            F("light_colour", "Light colour", width=10,
              help="lights only: warm, white, cool, yellow, red, green, blue, #ffcc88 or R, G, B; "
                   "empty = the vanilla light's colour", types=["light"]),
            F("light_range", "Range (m)", width=7,
              help="lights only: how far the light reaches, in meters; empty = the vanilla light's", types=["light"]),
            F("brightness", "Brightness", width=7,
              help="lights only: 1 = normal, 2 = twice as bright; empty = the vanilla light's", types=["light"]),
            F("moving_part", "Moving part", width=14,
              help="switches: the Blender object(s) that flip, comma-separated; empty = the one named "
                   "Switch, Toggle, Lever, Handle, Button, Knob or Rocker. Doors: the parts that open, "
                   "comma-separated, with ';' between the leaves of a double door (e.g. DoorL, HandleL; "
                   "DoorR, HandleR); empty = everything but parts named Frame, Jamb, Wall...",
              types=["switch", "door"]),
            F("door_motion", "Opens by", "choice", choices=["swing", "slide", "lift", "garage", "animated"], width=8,
              help="doors: swing = on hinges, slide = sideways (sliding doors), lift = straight up in one piece, "
                   "garage = a sectional garage door: horizontal panels roll up, round a track at the top and "
                   "slide back flat under the ceiling, as the vanilla garage door (the back is away from you "
                   "in Blender's Front view), animated = the model's own animation in the .blend (keyframed "
                   "parts: its first movement is Open, its second Close)",
              types=["door"]),
            F("anim_frames", "Animation frames", width=10,
              help="doors with their own animation: the blend's frames of Open and Close, e.g. 0-60, 150-210 "
                   "(one range: Close is Open backwards). Empty = found by themselves: the first movement "
                   "is Open, the second Close", types=["door"]),
            F("leaves", "Leaves", "choice", choices=["", "1", "2"], width=4,
              help="doors: a double door modelled as one part is split in two down the middle by itself "
                   "when nothing crosses it. 1 = keep it one door, 2 = cut it in two even where parts cross "
                   "the middle. Empty = by itself. (Several parts: name each leaf's in Moving part instead)",
              types=["door"]),
            F("door_height", "Door height", width=6,
              help="doors: how tall the door comes out, in metres, whatever Scale says; empty = as vanilla "
                   "(2.4 m, garage doors 3.43 m), so it fits the vanilla door frames. Garage and animated doors: "
                   "the height of the moving parts, without the frame or track. 0 = use Scale",
              types=["door"]),
            F("panels", "Panels", width=4,
              help="garage doors: how many panels the door is cut into, by height (cut along your model's "
                   "seams if it has them). Empty = about 0.7 m each, as vanilla. Or name each panel's parts "
                   "in Moving part, bottom to top, with ';' between them", types=["door"]),
            F("hinge", "Hinge side", "choice", choices=["left", "right"], width=6,
              help="doors with one leaf: the side its hinges are on (sliding: the side it slides to), seen "
                   "from the front (Blender's Front view). Double doors: each leaf uses its outer side",
              types=["door"]),
            F("open_angle", "Open angle", width=6,
              help="swinging doors: how far it opens, in degrees; negative = opens towards you instead of "
                   "away. Empty = 90", types=["door"]),
            F("switch_angle", "Switch angle", width=7,
              help="switches only: how far the moving part turns (degrees, around the left-right axis) when "
                   "switched off; negative = the other way. Empty = 30", types=["switch"]),
            F("perks", "Needs perks", width=24,
              help="perk EditorIDs the player needs to build it, comma-separated, e.g. LocalLeader01 or "
                   "Science02, Gunsmith01 (all are needed; each rank is its own perk: LocalLeader02 = rank 2)"),
            F("gives", "Gives", width=22,
              help="what it adds to the settlement, e.g. Defense 2, Water 3. Also: Food, Power, Happiness, Beds. "
                   "A static that gives something is made as a vanilla-style resource object (an activator "
                   "with the workshop script), because only those count in the settlement"),
            F("template", "Copy from", width=26,
              help="containers and furniture: the vanilla record whose sounds and settings yours gets, e.g. "
                   "WorkshopFootlocker01 or a vanilla chair; empty = a buildable vanilla one. Used when it is first made. "
                   "Statics that give something: a vanilla activator with WorkshopObjectScript", types=["static", "container", "furniture", "bed", "light", "switch", "door"]),
            F("seats", "Seats", "int", width=6,
              help="furniture: how many seats, spread evenly along the model; beds: how many sleepers side by "
                   "side (2 = double bed). Ignored if your blend has empties named Seat (chairs) or Bed (beds)", types=["furniture", "bed"]),
            F("facing", "Facing", "choice", choices=["-Y", "+Y", "+X", "-X"], width=6,
              help="furniture: the side people sit facing out of; beds: the head end (pillow side). "
                   "-Y = the side you see in Blender's Front view, +Y = the back", types=["furniture", "bed"]),
            F("bow", "Front", "choice", choices=["", "-Y", "+Y", "+X", "-X"], width=5,
              help="boats and vehicles: which way the front points in your blend (-Y = towards you in "
                   "Blender's Front view). Empty = found by itself: a boat's bow is away from a part named "
                   "Outboard, Motor or Engine; a vehicle's front is where parts named Front, Hood, Grille or "
                   "Headlight are (and Rear, Trunk, Exhaust aren't), else the side its steering wheel is on. "
                   "A helicopter's nose is away from its tail (parts named Tail, or the tail rotor); a plane's is where its "
                   "cockpit is (parts named Canopy, Cockpit or HUD, or glass). "
                   "The driver sits on an empty named Seat in your blend if there is one", types=["boat", "vehicle", "helicopter", "plane"]),
            F("length", "Length (m)", width=6,
              help="vehicles: how long it is in game, in metres (a car is 4 to 5); empty = its size in your "
                   "blend if that's a believable vehicle, else 4.5", types=["vehicle"]),
            F("top_speed", "Top speed (km/h)", width=7,
              help="the fastest it goes, in km/h; empty = 50 for a boat (Fusion Vehicles' jet boat does 70, "
                   "the fishing boat 30), 110 for a vehicle (the sedan does 125), 100 for a helicopter (its boost; "
                   "it cruises at two thirds of it; the vertibird boosts to 113, the Ka-26 to 140; faster makes the "
                   "game stutter as it streams the world in), 300 for a plane (Fusion Vehicles' jet does 500, the "
                   "StingRay 200)", types=["boat", "vehicle", "helicopter", "plane"]),
            F("stall_speed", "Stall speed (km/h)", width=7,
              help="planes: below this speed it can't fly (it needs this much runway speed to take off, and drops "
                   "out of the sky slower); empty = 40% of Top speed. Fusion Vehicles' jet: 180, the StingRay 90",
              types=["plane"]),
            F("first_person", "First person", "choice", choices=["", "yes"], width=6,
              help="planes fly from the chase view only, as Fusion Vehicles' own jets: the game's first-person "
                   "camera can't roll, so in a bank or a loop the view swings out of the cockpit. yes = allow "
                   "first person anyway", types=["plane"]),
            F("bay_doors", "Bay doors", "choice", choices=["", "missiles"], width=8,
              help="a plane's weapons bay doors (parts named WeaponBayDoor): empty = they swing shut as the gear "
                   "goes up and open as it comes down; missiles = they open while missiles are selected (Q) and "
                   "shut on the gun. 'missiles' needs a Fusion Vehicles build with weapon 'opens' (an older one "
                   "leaves the doors as modelled: open)", types=["plane"]),
            F("mass", "Mass (kg)", width=7,
              help="its weight in kilograms; empty = worked out from its size (a sedan is about 1800)",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("fuel", "Fuel", "choice", choices=["", "none", "coolant", "oil", "fusion_core"], width=9,
              help="what its engine burns (the player carries it); empty = coolant for a boat, fusion "
                   "cores for a vehicle, as Fusion Vehicles' own; none = runs on nothing", types=["boat", "vehicle", "helicopter", "plane"]),
            F("followers", "Followers", width=4,
              help="how many followers (companions, Dogmeat) ride along; empty = boats: up to 4 standing on open "
                   "deck around the driver, vehicles: one beside the driver; 0 = none. Empties named "
                   "PassengerStand (on the deck) or Passenger (on a cushion) in Blender place them yourself",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("seat_up", "Seat up (cm)", width=4,
              help="Seat adjust: moves the driver up, in cm (negative = down); a helicopter's riders move with them. "
                   "Empty = helicopters -13 (a tight cockpit: heads clear the canopy), others 0",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("seat_right", "Seat right (cm)", width=4,
              help="Seat adjust: moves the driver right, in cm (negative = left)",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("seat_forward", "Seat forward (cm)", width=4,
              help="Seat adjust: moves the driver forward, in cm (negative = back)",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("weapon", "Weapon", "choice", choices=["", "unlimited", "none"], width=9,
              help="helicopters: the gun on the model (parts named Gun, Cannon or Turret; Barrel parts spin while it "
                   "fires) fires the vertibird's minigun where you aim, with 5mm rounds from your inventory. "
                   "unlimited = no ammo needed; none = no gun", types=["helicopter", "plane"]),
            F("health", "Health", width=5,
              help="how much damage the vehicle takes before it blows up. Empty = FO4RGE's: boats 1000, ground "
                   "vehicles 900, helicopters 1500 (Fusion Vehicles' APC has 3000, its tank 4000)",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("rounds", "Rounds", "choice", choices=["", "explosive", "bullets"], width=9,
              help="helicopters: what the gun fires. explosive (empty = this) = cannon rounds that burst where they "
                   "hit, a few metres round; bullets = the vertibird minigun's plain 5mm", types=["helicopter", "plane"]),
            F("round_damage", "Round damage", width=4,
              help="helicopters with explosive rounds: each burst's damage (empty = 30)", types=["helicopter", "plane"]),
            F("missiles", "Missiles", "choice", choices=["", "none", "unlimited"], width=9,
              help="helicopters with missile pods (parts named Missile, Rocket, Hellfire or Pod, or empties named "
                   "Missile at each pod's mouth): the game's missile launcher fires from them, Q switches to it in "
                   "flight. Empty = on, using Missiles from your inventory; unlimited = no ammo needed; none = off",
              types=["helicopter", "plane"]),
            F("beam_reach", "Beam reach (m)", width=5,
              help="how far the headlight reaches, in metres; empty = the vanilla workshop spotlight's, about 15 m. "
                   "A longer reach also aims the beam further out, flatter. Try 40 to 60 for a boat",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("beam_angle", "Beam angle", width=4,
              help="how wide the headlight's cone is, in degrees; empty = vanilla, 70. Narrower (30 to 40) "
                   "looks like a searchlight",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("beam_brightness", "Beam brightness", width=4,
              help="how bright the headlight is, times the vanilla beam; empty = 1. Try 1.5 to 3 for a longer reach",
              types=["boat", "vehicle", "helicopter", "plane"]),
            F("hull_top", "Hull top (m)", width=6,
              help="boats: how high above the keel the hull's collision goes, in metres; empty = found by "
                   "itself, at the widest part of the hull (the gunwale or the tubes). Cabins, consoles and "
                   "masts above it are left out, as Fusion Vehicles asks", types=["boat"]),
        ], new={"type": "static", "skin": ""},
        help="static = scenery; container = you can store items in it; furniture = you can sit on it; "
             "bed = you and settlers can sleep in it; light = a lamp that lights up its surroundings; "
             "switch = a wall power switch: wire it between a generator and what it powers; "
             "door = opens and closes (swinging, sliding, lifting or a garage door); "
             "boat = a boat you can drive; vehicle = a car or truck you can drive; helicopter = a helicopter you "
             "can fly; plane = a plane you can fly, with landing gear that folds away (all four need Fusion Vehicles)"),
    ]),
]


def get_path(d, path, default=None):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def set_path(d, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    if value is None:
        d.pop(keys[-1], None)
    else:
        d[keys[-1]] = value


def prune(d):
    """drop empty sub-tables left behind by cleared fields"""
    for k in list(d):
        if isinstance(d[k], dict):
            prune(d[k])
            if not d[k]:
                del d[k]
    return d


def to_text(f, v):
    if v is None:
        v = f.default
    if v is None:
        return ""
    if f.kind == "list":
        return ", ".join(str(x) for x in v)
    if f.kind == "lines":
        return "\n".join(str(x) for x in v)
    return str(v)


def from_text(f, s):
    """text -> value; None = leave the key out; raises ValueError"""
    if f.kind in ("str", "file", "dir", "choice"):
        return s.strip() or None
    if f.kind == "text":
        return s.strip() or None
    if f.kind == "lines":
        lines = [l.strip() for l in s.splitlines() if l.strip()]
        return lines or None
    if f.kind == "list":
        items = [x.strip() for x in s.split(",") if x.strip()]
        return items or None
    if f.kind == "int":
        return int(s) if s.strip() else None
    if f.kind == "float":
        if not s.strip():
            return None
        v = float(s)
        return int(v) if v == int(v) and "." not in s else v
    raise ValueError(f.kind)


# ============================================================== field widgets
def submenu_warning(sub, place):
    """New submenu + a category picked in Workshop menu: the category becomes a menu to hold it"""
    nm = place.get('label') or place_text(place)
    if not place.get("parent_file"):
        return (f"{nm} is a category: it holds objects, not submenus. To put the new submenu \"{sub}\" in it, "
                "FO4RGE turns it into a menu, and for that it needs to know which menu the category is in: "
                "pick it again in Workshop menu (press Scan my load order first if it isn't listed).")
    return (f"{nm} is a category: it holds objects, not submenus. To put the new submenu \"{sub}\" in it, "
            f"FO4RGE turns it into a menu of the same name, holding the original {nm.split(' > ')[-1]} (everything "
            f"in it stays there) and your \"{sub}\".\n\n"
            "In game it moves to the end of its menu. Other mods that add to the category keep working.")


class FieldRow:
    """label + editor for one field, bound to (getter, setter)"""
    def __init__(self, parent, row, f, get, put, pdir_fn, on_change):
        self.f, self.get, self.put, self.pdir_fn, self.on_change = f, get, put, pdir_fn, on_change
        lab = ttk.Label(parent, text=f.label)
        lab.grid(row=row, column=0, sticky="nw", padx=(0, 10), pady=3)
        box = ttk.Frame(parent)
        box.grid(row=row, column=1, sticky="w", pady=3)
        self.widgets = [lab, box]
        self.err = ttk.Label(box, foreground=C["bad"])
        v = get()
        if f.kind == "bool":
            self.var = tk.BooleanVar(value=bool(f.default if v is None else v))
            ttk.Checkbutton(box, variable=self.var, command=self.changed).pack(side="left")
        elif f.kind in ("text", "lines"):
            self.txt = tk.Text(box, width=60, height=4, wrap="word", font=(C["font"], 9),
                               bg=C["field"], fg=C["fg"], insertbackground=C["fg"],
                               **(dict(relief="solid", borderwidth=1) if C.get("native") else
                                  dict(relief="flat", borderwidth=4, highlightthickness=1,
                                       highlightbackground=C["border"], highlightcolor=C["accent"])))
            self.txt.insert("1.0", to_text(f, v))
            self.txt.edit_modified(False)
            self.txt.bind("<<Modified>>", self._text_mod)
            self.txt.pack(side="left")
        elif f.kind == "dict":
            DictTable(box, f, get, put, on_change).pack(side="left")
        elif f.kind == "place":
            self._app = box.winfo_toplevel()
            self.lbl = ttk.Label(box, text=place_text(v, self._menu()), width=f.width)
            self.lbl.pack(side="left")
            ttk.Button(box, text="Pick…", command=self.pick_place).pack(side="left", padx=4)
            ttk.Button(box, text="Clear", command=lambda: self.set_place(None)).pack(side="left")
        else:
            self.var = tk.StringVar(value=to_text(f, v))
            if f.kind == "choice":
                w = ttk.Combobox(box, textvariable=self.var, values=f.choices, width=f.width)
            else:
                w = ttk.Entry(box, textvariable=self.var, width=f.width)
            w.pack(side="left")
            self.var.trace_add("write", lambda *a: self.changed())
            if f.path == "plugin.merge_into":
                ttk.Button(box, text="Pick…", command=self.pick_plugin).pack(side="left", padx=(4, 0))
                ttk.Button(box, text="Clear", command=lambda: self.var.set("")).pack(side="left", padx=(4, 0))
            if f.kind in ("file", "dir"):
                ttk.Button(box, text="Browse…", command=self.browse).pack(side="left", padx=4)
        self.err.pack(side="left", padx=6)
        if f.help:
            hl = ttk.Label(parent, text=f.help, foreground=C["hint"], wraplength=520)
            hl.grid(row=row + 1, column=1, sticky="w", pady=(0, 4))
            self.widgets.append(hl)

    def _menu(self):
        """the top-level menu used when nothing is picked (plugin.menu; Decorations if unset)"""
        cfg = getattr(getattr(self, "_app", None), "cfg", None) or {}
        return str(get_path(cfg, "plugin.menu") or "Decorations")

    def pick_place(self):
        v = MenuPicker(self.lbl.winfo_toplevel(), self.get()).result
        if v is not None:
            app = self.lbl.winfo_toplevel()
            sub = str(get_path(getattr(app, "cfg", {}) or {}, "plugin.submenu") or "").strip()
            if v.get("kind") == "category" and sub:
                messagebox.showinfo(APP, submenu_warning(sub, v), parent=app)
            self.set_place(v)

    def set_place(self, v):
        self.put(v)
        self.lbl.config(text=place_text(v, self._menu()))
        self.on_change()

    def show(self, on):
        for w in self.widgets:
            w.grid() if on else w.grid_remove()

    def _text_mod(self, e):
        if self.txt.edit_modified():
            self.txt.edit_modified(False)
            self.changed()

    def changed(self):
        try:
            if self.f.kind == "bool":
                val = bool(self.var.get())
            elif self.f.kind in ("text", "lines"):
                val = from_text(self.f, self.txt.get("1.0", "end-1c"))
            else:
                val = from_text(self.f, self.var.get())
        except ValueError:
            self.err.config(text="not a number")
            return
        self.err.config(text="")
        self.put(val)
        self.on_change()

    def pick_plugin(self):
        v = PluginPicker(self.err.winfo_toplevel(),
                         self.pdir_fn(), self.var.get().strip()).result
        if v is not None:
            self.var.set(v.replace("\\", "/"))

    def browse(self):
        pdir = self.pdir_fn()
        cur = self.var.get().strip()
        start = os.path.dirname(os.path.join(pdir, cur)) if cur else pdir
        if not cur and self.f.path == "plugin.merge_into" and os.path.isdir(read_tools().get("data_dir", "")):
            start = read_tools()["data_dir"]            # plugins live in the game's Data folder
        if self.f.kind == "dir":
            p = filedialog.askdirectory(initialdir=start)
        else:
            p = filedialog.askopenfilename(initialdir=start, filetypes=(self.f.filetypes or []) + [("All files", "*.*")])
        if not p:
            return
        p = os.path.abspath(p)
        if self.f.relative:
            try:
                rel = os.path.relpath(p, pdir)
                if not rel.startswith(".."):
                    p = rel
            except ValueError:
                pass                                       # other drive: keep absolute
        self.var.set(p.replace("\\", "/"))


VANILLA_FILES = {"fallout4.esm", "dlcrobot.esm", "dlcworkshop01.esm", "dlccoast.esm", "dlcworkshop02.esm",
                 "dlcworkshop03.esm", "dlcnukaworld.esm"}


def place_text(v, menu="Decorations"):
    if not v:
        return f"own tab in {menu or 'Decorations'} (top level)"
    how = "straight into " if v.get("kind") == "category" else "own tab in "
    extra = "" if str(v.get("file", "")).lower() in VANILLA_FILES else f"  [from {v.get('file')}]"
    return how + v.get("label", "?") + extra


def load_menus():
    try:
        return plugin_mod().read_menus()
    except Exception as e:                                   # noqa: BLE001
        print("menu picker:", e)
        return {}, []


def plugin_mod():
    return importlib.import_module("stages.plugin")


def read_tools():
    try:
        with open(TOOLS_FILE, "rb") as fh:
            return tomllib.load(fh)
    except Exception:                                        # noqa: BLE001
        return {}


class PluginContents(tk.Toplevel):
    """everything in a plugin, what looks wrong in it, which of your mods need it; tick records and
    Delete removes them (with FO4Edit, a backup kept)"""
    def __init__(self, parent, path, pdir, work):
        super().__init__(parent)
        self.title("Plugin contents")
        self.configure(bg=C["bg"])
        self.transient(parent)
        self.pdir, self.work, self.recs = pdir, work, {}
        top = ttk.Frame(self, padding=10)
        top.pack(fill="both", expand=True)
        row = ttk.Frame(top)
        row.pack(fill="x")
        ttk.Label(row, text="Plugin").pack(side="left")
        self.var = tk.StringVar(value=path)
        ttk.Entry(row, textvariable=self.var, width=70).pack(side="left", padx=6, fill="x", expand=True)
        ttk.Button(row, text="Browse…", command=self.browse).pack(side="left")
        ttk.Button(row, text="Reload", command=self.load).pack(side="left", padx=4)
        ttk.Label(top, foreground=C["hint"], wraplength=900, text=(
            "Everything in the plugin, by type. Lines marked ! look wrong: records no recipe builds "
            "(leftovers of earlier builds), EditorIDs used twice, recipes that build nothing. Select records "
            "(Ctrl/Shift for several) and press Delete to remove them. A record your project still has in its "
            "Objects comes back at its next build: delete its row there too.")).pack(anchor="w", pady=(6, 4))
        pw = ttk.PanedWindow(top, orient="vertical")
        pw.pack(fill="both", expand=True)
        tf = ttk.Frame(pw)
        self.tree = ttk.Treeview(tf, columns=("id", "name", "mesh", "notes"), height=16, selectmode="extended")
        for c, t, w in (("#0", "EditorID", 230), ("id", "FormID", 70), ("name", "Name", 150),
                        ("mesh", "Mesh", 200), ("notes", "Notes", 330)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=w, anchor="w", stretch=(c == "notes"))
        self.tree.tag_configure("warn", foreground=C["bad"])
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        pw.add(tf, weight=3)
        bf = ttk.Frame(pw)
        self.info = tk.Text(bf, height=9, wrap="word", font=("Consolas", 9), bg=C["log_bg"], fg=C["log_fg"])
        self.info.pack(fill="both", expand=True)
        self.info.tag_configure("bad", foreground=C["lbad"])
        self.info.tag_configure("head", foreground=C["lhead"])
        pw.add(bf, weight=1)
        bar = ttk.Frame(top)
        bar.pack(fill="x", pady=(8, 0))
        self.del_btn = ttk.Button(bar, text="Delete selected…", command=self.delete)
        self.del_btn.pack(side="left")
        ttk.Button(bar, text="Close", command=self.destroy, width=10).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry(f"{min(1100, self.winfo_screenwidth() - 80)}x{min(720, self.winfo_screenheight() - 120)}")
        dress(self)
        self.load()

    def browse(self):
        cur = self.var.get().strip()
        p = filedialog.askopenfilename(parent=self, initialdir=os.path.dirname(cur) if cur else self.pdir,
                                       filetypes=[("Plugin", "*.esp *.esl *.esm"), ("All files", "*.*")])
        if p:
            self.var.set(os.path.abspath(p))
            self.load()

    def put(self, text, tag=None):
        self.info.insert("end", text + "\n", tag)
        self.info.see("end")

    def load(self):
        er = lib("forgelib.esp_read")
        self.tree.delete(*self.tree.get_children())
        self.info.delete("1.0", "end")
        self.recs = {}
        path = self.var.get().strip()
        if not path or not os.path.isfile(path):
            self.put(f"No plugin at '{path}'. Build the project once, or Browse to one.", "bad")
            return
        tools = read_tools()
        data = tools.get("data_dir", "")
        mesh_dirs = [d for d in glob.glob(os.path.join(self.pdir, "build", "*", "Data"))] + ([data] if data else [])
        try:
            a = er.analyse(path, data, mesh_dirs)
        except Exception as e:                               # noqa: BLE001
            self.put(f"Can't read {path}: {e}", "bad")
            return
        p = a["plugin"]
        for sig in sorted(a["groups"], key=lambda k: (k not in er.OBJECT_SIGS, er.NAMES.get(k, k))):
            rs = a["groups"][sig]
            g = self.tree.insert("", "end", text=f"{er.NAMES.get(sig, sig)} ({sig}): {len(rs)}", open=True)
            for r in sorted(rs, key=lambda r: r.edid.lower()):
                ns = a["notes"].get(id(r), [])
                bad = any(("left over" in n or "twice" in n or "nothing" in n or "isn't in" in n) for n in ns)
                iid = self.tree.insert(g, "end", text=("! " if bad else "") + (r.edid or "(no EditorID)"),
                                       values=(f"{r.obj_id:06X}" if r.is_own else f"{p.owner_of(r.fid)}:{r.obj_id:06X}",
                                               r.full, r.model, "; ".join(ns)), tags=("warn",) if bad else ())
                self.recs[iid] = r
        flags = ("ESL-flagged, " if p.esl else "") + f"masters: {', '.join(p.masters) or 'none'}"
        self.put(f"{p.name}: {len(p.records)} records ({flags})", "head")
        if a["problems"]:
            self.put(f"{len(a['problems'])} thing(s) look wrong:", "bad")
            for x in a["problems"]:
                self.put("  ! " + x, "bad")
        else:
            self.put("Nothing looks wrong.")
        if data:
            if a["dependents"]:
                self.put(f"Plugins in your Data folder that need {p.name} (it's their master: the game "
                         "crashes if they're on and it's off):", "head")
                for fn, uses in a["dependents"]:
                    self.put(f"  {fn}: " + "; ".join(uses))
            else:
                self.put(f"No plugin in your Data folder needs {p.name}.")
        if data and os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(data)) + os.sep):
            self.put("This is the copy in your game's Data folder: Delete won't change it (see Delete). "
                     "Open your project's own copy instead.", "bad")

    def delete(self):
        sel = [self.recs[i] for i in self.tree.selection() if i in self.recs]
        if not sel:
            messagebox.showinfo(APP, "Select the records to delete first.", parent=self)
            return
        path = self.var.get().strip()
        tools = read_tools()
        data = tools.get("data_dir", "")
        if data and os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(data)) + os.sep):
            messagebox.showwarning(APP, "This plugin is in your game's Data folder. If a mod manager installed "
                                   "it, changing it there leaves a changed file the mod manager won't remove "
                                   "(that's how leftovers stay behind after uninstalling).\n\nOpen the copy "
                                   "your project builds from (its Plugin to update) and delete there; then "
                                   "rebuild and reinstall.", parent=self)
            return
        own = [r for r in sel if r.is_own]
        if len(own) < len(sel):
            messagebox.showinfo(APP, "Some selected records belong to another plugin (this one only changes "
                                "them); only this plugin's own records can be deleted here.", parent=self)
        if not own:
            return
        ids = {id(r) for r in own}
        orphan = [x for x in self.recs.values() if x.sig == "COBJ" and id(x) not in ids
                  and any(id(t) in ids for t in own if x.ids("CNAM") and t.fid == x.ids("CNAM")[0])]
        msg = "Delete these from " + os.path.basename(path) + "?\n\n" + "\n".join(
            f"  {r.sig} {r.edid}" for r in own[:25]) + ("\n  ..." if len(own) > 25 else "")
        if orphan:
            msg += ("\n\nThese recipes build them and would then build nothing; select them too:\n" +
                    "\n".join(f"  {x.edid}" for x in orphan))
        msg += "\n\nA backup of the plugin is kept in build\\_work\\backups. FO4Edit opens: press OK, then close it."
        if not messagebox.askyesno(APP, msg, parent=self):
            return
        items = [(r.sig, r.edid, r.obj_id) for r in own]
        self.del_btn.state(["disabled"])
        q = queue.Queue()

        def work():
            try:
                rc = lib("stages.plugin_edit").remove_records(path, items, tools, self.work, say=q.put)
            except Exception as e:                           # noqa: BLE001
                q.put(f"!! {e}")
                rc = 1
            q.put(("done", rc))

        def poll():
            try:
                while True:
                    m = q.get_nowait()
                    if isinstance(m, tuple):
                        self.del_btn.state(["!disabled"])
                        if m[1] == 0:
                            self.load()
                            self.put(f"Deleted {len(items)} record(s).", "head")
                        return
                    self.put(m, "bad" if m.startswith("!!") else None)
            except queue.Empty:
                pass
            self.after(200, poll)

        threading.Thread(target=work, daemon=True).start()
        poll()


class PluginPicker(tk.Toplevel):
    """the plugins a project can be added to: your FO4RGE projects' (their own copy, which their builds
    start from) and the mods' in your Data folder. result = the path to store, or None (cancel)."""
    def __init__(self, parent, pdir, cur):
        super().__init__(parent)
        self.title("Add to which plugin?")
        self.configure(bg=C["bg"])
        self.result = None
        self.transient(parent)
        top = ttk.Frame(self, padding=10)
        top.pack(fill="both", expand=True)
        ttk.Label(top, wraplength=560, text=(
            "This project's objects go into the plugin you pick; everything else in it stays as it is. "
            "Pick one of your FO4RGE projects to ship them together in that project's release, or a mod in "
            "your Data folder (FO4RGE copies it into projects\\plugins and adds to the copy). Browse… finds "
            "one anywhere else.")
                  ).pack(anchor="w", pady=(0, 6))
        bar = ttk.Frame(top)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(bar, text="Browse…", command=self.browse).pack(side="left")
        ttk.Button(bar, text="OK", command=self.ok, width=10).pack(side="right")
        ttk.Button(bar, text="Cancel", command=self.destroy, width=10).pack(side="right", padx=6)
        fr = ttk.Frame(top)
        fr.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(fr, show="tree", height=16, selectmode="browse")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.pdir, self.paths = pdir, {}
        self.fill(cur)
        self.update_idletasks()
        w = min(max(top.winfo_reqwidth() + 20, 560), self.winfo_screenwidth() - 80)
        h = min(top.winfo_reqheight() + 40, self.winfo_screenheight() - 120)
        ptop = parent.winfo_toplevel()
        x = max(0, min(ptop.winfo_rootx() + (ptop.winfo_width() - w) // 2, self.winfo_screenwidth() - w - 10))
        y = max(0, min(ptop.winfo_rooty() + (ptop.winfo_height() - h) // 3, self.winfo_screenheight() - h - 60))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(w, 420), min(h, 300))
        dress(self)
        self.grab_set()
        self.wait_window()

    def fill(self, cur):
        import glob
        curn = os.path.normcase(os.path.abspath(os.path.join(self.pdir, cur))) if cur else ""
        mine = self.tree.insert("", "end", text="Your FO4RGE projects", open=True)
        names = set()
        for tf in sorted(glob.glob(os.path.join(self.pdir, "*.toml"))):
            try:
                with open(tf, "rb") as fh:
                    pc = tomllib.load(fh).get("plugin", {})
            except Exception:                                # noqa: BLE001
                continue
            if not pc.get("file") or pc.get("merge_into"):
                continue
            proj = os.path.splitext(os.path.basename(tf))[0]
            try:
                rel = lib("stages.package").release_name(pc["file"], self.pdir)
            except Exception:                                # noqa: BLE001
                rel = ""
            if rel and os.path.splitext(rel)[1].lower() not in (".esp", ".esl", ".esm"):
                rel += os.path.splitext(pc["file"])[1]
            shown = f"{rel}  (built as {pc['file']})" if rel and rel.lower() != pc["file"].lower() else pc["file"]
            if pc.get("start_from"):
                iid = self.tree.insert(mine, "end", text=f"{shown}    (project {proj})")
                self.paths[iid] = pc["start_from"]
            else:
                # no copy of its own: the name is enough, the build finds the plugin that project made
                iid = self.tree.insert(mine, "end", text=f"{shown}    (project {proj}; it has no Plugin to "
                                                         "update: set one so its next build keeps what you add)")
                self.paths[iid] = pc["file"]
            names.add(pc["file"].lower())
            if curn and os.path.normcase(os.path.abspath(os.path.join(self.pdir, self.paths[iid]))) == curn:
                self.tree.selection_set(iid)
        if not self.tree.get_children(mine):
            self.tree.insert(mine, "end", text="(none yet)")
        data = read_tools().get("data_dir", "")
        dat = self.tree.insert("", "end", text="In your Data folder" + ("" if os.path.isdir(data) else
                                                                     " (set data_dir in Settings)"), open=True)
        if os.path.isdir(data):
            for fn in sorted(os.listdir(data), key=str.lower):
                low = fn.lower()
                if not low.endswith((".esp", ".esl", ".esm")) or low in VANILLA_FILES or low in names:
                    continue
                if low.startswith("cc") and low.endswith(".esl"):          # Creation Club content
                    continue
                iid = self.tree.insert(dat, "end", text=fn)
                self.paths[iid] = os.path.join(data, fn)
                if curn and os.path.normcase(os.path.join(data, fn)) == curn:
                    self.tree.selection_set(iid)
        sel = self.tree.selection()
        if sel:
            self.tree.see(sel[0])

    def browse(self):
        data = read_tools().get("data_dir", "")
        p = filedialog.askopenfilename(parent=self, initialdir=data if os.path.isdir(data) else self.pdir,
                                       filetypes=[("Plugin", "*.esp *.esl *.esm"), ("All files", "*.*")])
        if p:
            p = self.own_copy(os.path.abspath(p))
            if p:
                self.result = p
                self.destroy()

    def own_copy(self, p):
        """a plugin in the game's Data folder: copied into projects\\plugins, and the copy is used. A
        build saves the plugin it adds to, and a mod manager doesn't remove a file changed behind its
        back: it would stay in Data after uninstalling. None = cancelled"""
        data = read_tools().get("data_dir", "")
        if not data or not os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(os.path.abspath(data)) + os.sep):
            return p
        dst = os.path.join(self.pdir, "plugins", os.path.basename(p))
        rel = os.path.relpath(dst, self.pdir).replace("\\", "/")
        if os.path.isfile(dst):
            if not messagebox.askyesno(APP, f"{os.path.basename(p)} is in your game's Data folder; FO4RGE adds to "
                                       f"a copy of it instead, and you already have one:\n{dst}\n\nUse that copy? "
                                       "(No = cancel; to start again from the Data one, delete the copy first)",
                                       parent=self):
                return None
            return rel
        if not messagebox.askokcancel(APP, f"{os.path.basename(p)} is in your game's Data folder. FO4RGE will copy "
                                      f"it to\n{dst}\nand add to that copy. Your builds then never change the "
                                      "file your mod manager installed (a changed file stays behind in Data when "
                                      "you uninstall the mod).\n\nInstall what you build through your mod manager.",
                                      parent=self):
            return None
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(p, dst)
        return rel

    def ok(self):
        sel = self.tree.selection()
        if sel and sel[0] in self.paths:
            p = self.own_copy(self.paths[sel[0]]) if os.path.isabs(self.paths[sel[0]]) else self.paths[sel[0]]
            if p:
                self.result = p
                self.destroy()


class MenuPicker(tk.Toplevel):
    """tree of the workshop menus in the user's load order; result = place dict, or None (cancel).
    Scans the load order with FO4Edit by itself only when there's no list yet; after that only
    the Scan button does."""
    def __init__(self, parent, cur):
        super().__init__(parent)
        self.title("Pick a workshop submenu")
        self.configure(bg=C["bg"])
        self.result = None
        self.cur = cur
        self.transient(parent)
        top = ttk.Frame(self, padding=10)
        top.pack(fill="both", expand=True)
        ttk.Label(top, wraplength=580, text=(
            "Pick a menu (a folder) to put FO4RGE's own tab inside it, or a category to put your objects "
            "straight into it. [mod name] = added by that mod. Players without that mod "
            "won't find your objects in the workshop, and a category from a mod also makes that mod a "
            "master of your plugin. Vanilla and DLC menus are always safe.")).pack(anchor="w", pady=(0, 6))
        # buttons and status go in first (at the bottom) so a small window squeezes the tree, not them
        bar = ttk.Frame(top)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        self.scan_btn = ttk.Button(bar, text="Scan my load order", command=self.scan)
        self.scan_btn.pack(side="left")
        ttk.Button(bar, text="OK", command=self.ok, width=10).pack(side="right")
        ttk.Button(bar, text="Cancel", command=self.destroy, width=10).pack(side="right", padx=6)
        self.status = ttk.Label(top, foreground=C["hint"], wraplength=580)
        self.status.pack(side="bottom", anchor="w", pady=(6, 0))
        fr = ttk.Frame(top)
        fr.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(fr, show="tree", height=18, selectmode="browse")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.status.config(text="Vanilla and DLC menus, plus your mods' after a scan.")
        self.update_idletasks()                         # open big enough for everything, on any scaling
        w = min(max(top.winfo_reqwidth() + 20, 620), self.winfo_screenwidth() - 80)
        h = min(top.winfo_reqheight() + 40, self.winfo_screenheight() - 120)
        ptop = parent.winfo_toplevel()
        x = max(0, ptop.winfo_rootx() + (ptop.winfo_width() - w) // 2)
        y = max(0, ptop.winfo_rooty() + (ptop.winfo_height() - h) // 3)
        x = max(0, min(x, self.winfo_screenwidth() - w - 10))          # all of it on screen
        y = max(0, min(y, self.winfo_screenheight() - h - 60))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(w, 480), min(h, 360))
        dress(self)
        self.info = {}
        self.fill()
        # scanned once, never again by itself (each scan opens FO4Edit): only Scan my load order
        # does it again. With no menu list at all, it scans the first time.
        try:
            pm = plugin_mod()
            have = os.path.isfile(pm.MENUS_CACHE)
            changed = have and pm.menus_stale()
        except Exception:                                    # noqa: BLE001
            have, changed = True, False
        if not have:
            self.after(200, self.scan)
        elif changed and self.info:
            self.status.config(text=self.status.cget("text").rstrip(".") + ". Your load order changed "
                               "since the last scan: press Scan my load order if a new mod's menus are missing.")
        self.grab_set()
        self.wait_window()

    def fill(self):
        self.tree.delete(*self.tree.get_children(""))
        self.info = {}
        lists, roots = load_menus()
        cur = self.cur
        if not lists:
            self.status.config(text="No menu list yet: press Scan my load order.")
            return
        main = [k for k in roots if lists[k]["edid"].lower() == "workshopmenumain"]
        other = [k for k in roots if k not in main]
        mods = sorted({v["file"] for v in lists.values() if v["file"].lower() not in VANILLA_FILES})

        def label(v):
            nm = v["name"] or v["edid"]
            if v["file"].lower() not in VANILLA_FILES:
                nm += f"  [{v['file']}]"
            return nm + ("" if v["sig"] == "KYWD" else "  ▸")

        def add(parent, k, path, seen, pk=None):
            v = lists[k]
            nm = v["name"] or v["edid"]
            iid = self.tree.insert(parent, "end", text=label(v))
            p = path + [nm]
            self.info[iid] = dict(kind="category" if v["sig"] == "KYWD" else "list",
                                  file=v["file"], id=v["id"], label=" > ".join(p))
            if pk is not None and v["sig"] == "KYWD":
                # the menu it's in: a New submenu here turns the category into a menu (WrapCategory)
                self.info[iid].update(parent_file=lists[pk]["file"], parent_id=lists[pk]["id"])
            if cur and cur.get("file", "").lower() == v["file"].lower() and \
                    cur.get("id", "").lower() == v["id"].lower():
                self.tree.see(iid)
                self.tree.selection_set(iid)
            if k in seen:
                return
            for _, c in v["kids"]:
                add(iid, c, p, seen | {k}, k)
        for k in main:
            # the main workshop menu itself (Structures, Decorations... are in it): pick it to make a
            # top-level menu or tab of your own
            v = lists[k]
            top = self.tree.insert("", "end", text="Main menu (top level)  ▸", open=True)
            self.info[top] = dict(kind="list", file=v["file"], id=v["id"], label="Main menu")
            if cur and cur.get("file", "").lower() == v["file"].lower() and cur.get("id", "").lower() == v["id"].lower():
                self.tree.see(top)
                self.tree.selection_set(top)
            for _, c in v["kids"]:
                add(top, c, [], {k}, k)
        if other:
            o = self.tree.insert("", "end", text="Other menu lists")
            for k in sorted(other, key=lambda k: lists[k]["name"] or lists[k]["edid"]):
                add(o, k, [], set())
        self.status.config(text=f"{len(lists)} menus and categories" + (f", from {len(mods)} mod(s) too" if mods else
                                                               ", vanilla and DLC only") +
                           ". Added or removed mods? Press Scan my load order.")

    def scan(self):
        self.scan_btn.state(["disabled"])
        msgs = queue.Queue()
        self.status.config(text="Starting FO4Edit…")

        def work():
            try:
                ok = plugin_mod().scan_menus(read_tools(), say=msgs.put)
            except Exception as e:                           # noqa: BLE001
                msgs.put(f"scan failed: {e}")
                ok = False
            msgs.put(("done", ok))
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if not self.winfo_exists():
                return
            done = None
            while not msgs.empty():
                m = msgs.get()
                if isinstance(m, tuple):
                    done = m
                else:
                    self.status.config(text=m)
            if done is None:
                self.after(300, poll)
                return
            self.scan_btn.state(["!disabled"])
            if done[1]:
                self.fill()
        poll()

    def ok(self):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.info:
            return
        self.result = dict(self.info[sel[0]])
        self.destroy()


class DictTable(ttk.Frame):
    """key = number pairs (recipe components)"""
    def __init__(self, parent, f, get, put, on_change):
        super().__init__(parent)
        self.f, self.get, self.put, self.on_change = f, get, put, on_change
        self.tree = ttk.Treeview(self, columns=("k", "v"), show="headings", height=6, selectmode="browse")
        self.tree.heading("k", text="Component EditorID")
        self.tree.heading("v", text="Count")
        self.tree.column("k", width=200)
        self.tree.column("v", width=70, anchor="e")
        self.tree.grid(row=0, column=0, rowspan=4)
        self.tree.bind("<Double-1>", lambda e: self.edit())
        for i, (t, c) in enumerate((("Add", self.add), ("Edit", self.edit), ("Remove", self.remove))):
            ttk.Button(self, text=t, command=c, width=9).grid(row=i, column=1, padx=6, sticky="n")
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        for k, v in (self.get() or {}).items():
            self.tree.insert("", "end", iid=k, values=(k, v))

    def ask(self, k="", v=""):
        d = Dialog(self, "Recipe component", [F("k", "Component EditorID", width=24, help="e.g. c_Steel, c_Wood, c_Rubber"),
                                              F("v", "Count", "int", width=8)], {"k": k, "v": v})
        return d.result

    def add(self):
        r = self.ask()
        if r and r.get("k"):
            d = dict(self.get() or {})
            d[r["k"]] = int(r.get("v") or 1)
            self.put(d); self.fill(); self.on_change()

    def edit(self):
        sel = self.tree.selection()
        if not sel:
            return
        old = sel[0]
        d = dict(self.get() or {})
        r = self.ask(old, d.get(old, ""))
        if r and r.get("k"):
            d = {(r["k"] if k == old else k): (int(r.get("v") or 1) if k == old else v) for k, v in d.items()}
            self.put(d); self.fill(); self.on_change()

    def remove(self):
        sel = self.tree.selection()
        if sel:
            d = dict(self.get() or {})
            d.pop(sel[0], None)
            self.put(d or None); self.fill(); self.on_change()


class Dialog(tk.Toplevel):
    """modal form for one table row"""
    def __init__(self, parent, title, cols, row):
        super().__init__(parent)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.result = None
        self.row = json.loads(json.dumps(row))         # deep copy
        btns = ttk.Frame(self, padding=(14, 6, 14, 14))
        btns.pack(side="bottom", fill="x")              # buttons first: they always stay visible
        self.sf = ScrollFrame(self)                     # long forms scroll
        self.sf.pack(fill="both", expand=True)
        body = self.sf.inner
        r = 0
        self.frows = []
        for f in cols:
            self.frows.append(FieldRow(body, r, f, lambda f=f: get_path(self.row, f.path),
                                       lambda v, f=f: set_path(self.row, f.path, v), lambda: HERE,
                                       self.by_type))
            r += 2
        self.by_type()
        ttk.Button(btns, text="OK", command=self.ok, width=10).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy, width=10).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok() if not isinstance(e.widget, tk.Text) else None)
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()                         # open big enough to show every field and button
        w = min(body.winfo_reqwidth() + 40, self.winfo_screenwidth() - 80)
        h = min(body.winfo_reqheight() + btns.winfo_reqheight() + 30, self.winfo_screenheight() - 120)
        top = parent.winfo_toplevel()
        x = max(0, top.winfo_rootx() + (top.winfo_width() - w) // 2)
        y = max(0, top.winfo_rooty() + (top.winfo_height() - h) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(w, min(h, 300))
        self._sized = True
        dress(self)
        self.grab_set()
        self.wait_window()

    def by_type(self):
        """only the fields that make sense for this row's object type"""
        t = self.row.get("type", "static")
        for fr in self.frows:
            if fr.f.types:
                fr.show(t in fr.f.types)
        if getattr(self, "_sized", False):              # grow the window if more fields appeared
            self.update_idletasks()
            need = min(self.sf.inner.winfo_reqheight() + 90, self.winfo_screenheight() - 120)
            if need > self.winfo_height():
                self.geometry(f"{self.winfo_width()}x{need}")

    def ok(self):
        self.result = prune(self.row)
        self.destroy()


class Table(ttk.Frame):
    """list-of-rows editor"""
    def __init__(self, parent, t, get_list, put_list, on_change):
        super().__init__(parent)
        self.t, self.get_list, self.put_list, self.on_change = t, get_list, put_list, on_change
        cols = [c.path for c in t.cols]
        # the table gets the width the window has (wide tables scroll sideways instead of pushing
        # the buttons and the rest of the page off the window)
        self.holder = ttk.Frame(self)
        self.holder.grid(row=0, column=0, rowspan=7, sticky="nw")
        self.tree = ttk.Treeview(self.holder, columns=cols, show="headings", height=8, selectmode="browse")
        for c in t.cols:
            self.tree.heading(c.path, text=c.label)
            self.tree.column(c.path, width=max(60, min(c.width * 7, 220)), stretch=False)
        self.tree.place(x=0, y=0, relwidth=1, relheight=1)
        sb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=sb.set)
        sb.grid(row=7, column=0, sticky="ew")
        self.full_w = sum(self.tree.column(c, "width") for c in cols) + 4
        self.holder.configure(width=min(self.full_w, 700), height=self.tree.winfo_reqheight())
        top = self.winfo_toplevel()
        if not getattr(top, "_tables", None):              # one window binding for all tables
            top._tables = weakref.WeakSet()
            top.bind("<Configure>", lambda e: [t.after_idle(t.fit) for t in list(top._tables)
                                               if t.winfo_exists()], add="+")
        top._tables.add(self)
        self.after_idle(self.fit)
        self.tree.bind("<Double-1>", lambda e: self.edit())
        for i, (txt, cmd) in enumerate((("Add", self.add), ("Edit", self.edit), ("Duplicate", self.dup),
                                         ("Remove", self.remove), ("Move up", lambda: self.move(-1)),
                                         ("Move down", lambda: self.move(1)))):
            ttk.Button(self, text=txt, command=cmd, width=10).grid(row=i, column=1, padx=6, pady=1, sticky="n")
        self.fill()

    def fit(self):
        """make the table as wide as the page allows (never wider than its columns)"""
        try:
            if not self.winfo_exists():
                return
            canvas = self.master.master if isinstance(self.master.master, tk.Canvas) else None
            right = (canvas.winfo_rootx() + canvas.winfo_width()) if canvas else \
                (self.winfo_toplevel().winfo_rootx() + self.winfo_toplevel().winfo_width())
            btn_w = max((w.winfo_reqwidth() for w in self.grid_slaves(column=1)), default=100) + 12
            avail = right - self.winfo_rootx() - btn_w - 24
            w = max(260, min(self.full_w, avail))
            if abs(int(self.holder.cget("width")) - w) > 2:
                self.holder.configure(width=w)
        except tk.TclError:
            pass

    def rows(self):
        return list(self.get_list() or [])

    def fill(self, select=None):
        if any(c.types for c in self.t.cols):           # only the columns some row's type uses
            used = {str(r.get("type", "static")) for r in self.rows()} or {"static"}
            show = [c.path for c in self.t.cols if not c.types or used & set(c.types)]
            self.tree.configure(displaycolumns=show)
            self.full_w = sum(self.tree.column(c, "width") for c in show) + 4
            self.after_idle(self.fit)
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.rows()):
            vals = []
            for c in self.t.cols:
                v = get_path(r, c.path)
                if c.kind == "bool":
                    v = c.default if v is None else v
                    vals.append("yes" if v else "no")
                else:
                    s = to_text(c, v)
                    vals.append('""' if c.path in ("suffix", "skin") and s == "" else s)
            self.tree.insert("", "end", iid=str(i), values=vals)
        if select is not None and 0 <= select < len(self.rows()):
            self.tree.selection_set(str(select))
            self.tree.see(str(select))

    def idx(self):
        s = self.tree.selection()
        return int(s[0]) if s else None

    def save(self, rows, sel=None):
        self.put_list(rows or None)
        self.fill(sel)
        self.on_change()

    def add(self):
        d = Dialog(self, "Add: " + self.t.label, self.t.cols, dict(self.t.new))
        if d.result is not None:
            rows = self.rows(); rows.append(d.result); self.save(rows, len(rows) - 1)

    def edit(self):
        i = self.idx()
        if i is None:
            return
        rows = self.rows()
        d = Dialog(self, "Edit: " + self.t.label, self.t.cols, rows[i])
        if d.result is not None:
            rows[i] = d.result; self.save(rows, i)

    def dup(self):
        i = self.idx()
        if i is not None:
            rows = self.rows(); rows.insert(i + 1, json.loads(json.dumps(rows[i]))); self.save(rows, i + 1)

    def remove(self):
        i = self.idx()
        if i is not None and messagebox.askyesno(APP, "Remove this row?", parent=self):
            rows = self.rows(); rows.pop(i); self.save(rows, min(i, len(rows) - 1))

    def move(self, step):
        i = self.idx()
        rows = self.rows()
        if i is None or not 0 <= i + step < len(rows):
            return
        rows[i], rows[i + step] = rows[i + step], rows[i]
        self.save(rows, i + step)


class ScrollFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=(16, 10))
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("content")))
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw", tags="content")
        self._sb, self.mark_id = sb, None
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.canvas.bind("<Configure>", lambda e: self._place_mark(), add="+")
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self._wheel, add="+")

    def set_mark(self, img):
        """a faded emblem pinned to the bottom-right of the view, under the page"""
        if img is not None:
            self.mark_id = self.canvas.create_image(0, 0, image=img, anchor="se")
            self.canvas.tag_lower(self.mark_id)
            self._place_mark()

    def _place_mark(self):
        if self.mark_id is not None:
            c = self.canvas
            c.coords(self.mark_id, c.canvasx(c.winfo_width()) - 24, c.canvasy(c.winfo_height()) - 20)

    def _scrolled(self, lo, hi):
        self._sb.set(lo, hi)
        self._place_mark()

    def _wheel(self, e):
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
            while w is not None:
                if w is self.canvas:
                    self.canvas.yview_scroll(int(-e.delta / 120), "units")
                    return
                w = w.master
        except (tk.TclError, KeyError):             # this frame's window is gone (a closed dialog)
            pass


# ============================================================== stage runner
class QueueWriter(io.TextIOBase):
    def __init__(self, q):
        self.q, self.buf = q, ""

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.q.put(("log", line))
        return len(s)

    def flush(self):
        if self.buf:
            self.q.put(("log", self.buf))
            self.buf = ""


STAGES = [("nif", "Model", ".nif with Blender + PyNifly"),
          ("textures", "Textures", "PNG → DDS with texconv"),
          ("materials", "Materials", ".bgsm for every skin"),
          ("plugin", "Plugin", ".esp with FO4Edit"),
          ("package", "Package", "check + release zip")]
# ============================================================== looks (Settings > Look)
LOOK_FILE = os.path.join(HERE, "look.json")
_LOG = {"lbad": "#ff6b6b", "lgood": "#6bdc8b", "lnote": "#f0c674", "lhead": "#82aaff", "ldim": "#888888"}
THEMES = {
    "Classic": dict(native=True, dark=False, font="Segoe UI", bg="#f0f0f0", panel="#ffffff", field="#ffffff",
                    fg="#000000", muted="#555555", hint="#777777", dim="#999999", accent="#2e86de",
                    accent_fg="#ffffff", border="#c8c8c8", sel="#0078d7", sel_fg="#ffffff", good="#27ae60",
                    bad="#c0392b", warn="#d35400", info="#2e86de", log_bg="#1e1f22", log_fg="#d4d4d4", **_LOG),
    "Midnight": dict(dark=True, font="Segoe UI", bg="#16171b", panel="#1e2026", field="#25272e", fg="#e6e7ea",
                     muted="#a3a8b3", hint="#7d828c", dim="#5c616b", accent="#5b8def", accent_fg="#ffffff",
                     border="#30333b", sel="#2c4677", sel_fg="#ffffff", good="#5fd38d", bad="#ff6b6b",
                     warn="#f0a35e", info="#6fa8ff", log_bg="#0f1013", log_fg="#d4d6db", **_LOG),
    "Vault": dict(dark=True, font="Segoe UI", bg="#0d1626", panel="#132038", field="#192a48", fg="#e9eef7",
                  muted="#a3b4d0", hint="#7d8fae", dim="#56688a", accent="#f2c230", accent_fg="#0d1626",
                  border="#22365a", sel="#2a4c85", sel_fg="#ffffff", good="#6bdc8b", bad="#ff6b6b",
                  warn="#f2c230", info="#7fb2ff", log_bg="#09101c", log_fg="#d8deea",
                  lbad="#ff6b6b", lgood="#6bdc8b", lnote="#f2c230", lhead="#f2c230", ldim="#6f7f9c"),
    "Terminal": dict(dark=True, font="Consolas", bg="#060b07", panel="#0b140e", field="#0f1d13", fg="#9dffbf",
                     muted="#5fcf8a", hint="#46a36c", dim="#2c6b45", accent="#3dff8a", accent_fg="#04110a",
                     border="#1b3a25", sel="#1b4a2c", sel_fg="#d9ffe6", good="#3dff8a", bad="#ff6b5b",
                     warn="#ffd25b", info="#7dffc0", log_bg="#040805", log_fg="#7dffad",
                     lbad="#ff6b5b", lgood="#3dff8a", lnote="#ffd25b", lhead="#d0ffe0", ldim="#2f7a4c"),
    "Ember": dict(dark=True, font="Segoe UI", bg="#191513", panel="#221c19", field="#2a231f", fg="#f2e8e2",
                  muted="#b8a89e", hint="#93837a", dim="#6c5e56", accent="#ff7a3d", accent_fg="#1a0f08",
                  border="#3a2f2a", sel="#5c3421", sel_fg="#ffffff", good="#7fd48a", bad="#ff6b6b",
                  warn="#ffb03d", info="#ffa26b", log_bg="#110e0c", log_fg="#e6dad2",
                  lbad="#ff6b6b", lgood="#7fd48a", lnote="#ffb03d", lhead="#ff9a62", ldim="#7d6e65"),
    "Frost": dict(dark=False, font="Segoe UI", bg="#f3f5f8", panel="#ffffff", field="#ffffff", fg="#1f2328",
                  muted="#57606a", hint="#7a838d", dim="#a0a8b1", accent="#2f6fdc", accent_fg="#ffffff",
                  border="#d4dae1", sel="#d3e3fc", sel_fg="#0b1f44", good="#1f883d", bad="#cf222e",
                  warn="#bc4c00", info="#2f6fdc", log_bg="#fbfcfd", log_fg="#24292f",
                  lbad="#cf222e", lgood="#1f883d", lnote="#9a6700", lhead="#2f6fdc", ldim="#8c959f"),
}
C = dict(THEMES["Classic"])         # the palette in use; widgets read it when they're made


def load_look():
    try:
        with open(LOOK_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        d = {}
    if d.get("theme") not in THEMES:
        d["theme"] = "Classic"
    try:
        d["opacity"] = max(50, min(100, int(d.get("opacity", 100))))
    except (TypeError, ValueError):
        d["opacity"] = 100
    return d


def save_look(d):
    with open(LOOK_FILE, "w", encoding="utf-8") as fh:
        json.dump(d, fh)


def dress(win):
    """per-window touches: opacity, and a dark title bar on Windows for dark themes"""
    ico = os.path.join(HERE, "fo4rge.ico")
    if os.name == "nt" and os.path.isfile(ico):
        try:
            win.iconbitmap(ico)
        except tk.TclError:
            pass
    try:
        win.attributes("-alpha", LOOK.get("opacity", 100) / 100)
    except tk.TclError:
        pass
    if os.name == "nt" and C.get("dark"):
        try:
            import ctypes
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            on = ctypes.c_int(1)
            for attr in (20, 19):           # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older Windows 10)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on)) == 0:
                    break
        except Exception:
            pass
    if not C.get("native"):
        try:
            win.configure(bg=C["bg"])
        except tk.TclError:
            pass


def apply_theme(root, name):
    C.clear()
    C.update(THEMES.get(name) or THEMES["Classic"])
    st = ttk.Style(root)
    F9, F10 = (C["font"], 9), (C["font"], 10)
    if C.get("native"):
        if "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        st.configure("Head.TLabel", font=(C["font"], 13, "bold"))
        st.configure("Big.TButton", font=(C["font"], 10, "bold"), padding=8)
        return
    bg, panel, field, fg, accent = C["bg"], C["panel"], C["field"], C["fg"], C["accent"]
    st.theme_use("clam")
    st.configure(".", background=bg, foreground=fg, fieldbackground=field, bordercolor=C["border"],
                 darkcolor=bg, lightcolor=bg, troughcolor=panel, selectbackground=C["sel"],
                 selectforeground=C["sel_fg"], insertcolor=fg, focuscolor=accent, font=F9)
    st.map(".", foreground=[("disabled", C["dim"])])
    st.configure("TFrame", background=bg)
    st.configure("TLabel", background=bg, foreground=fg)
    st.configure("Head.TLabel", font=(C["font"], 13, "bold"), foreground=accent)
    st.configure("TButton", background=panel, foreground=fg, bordercolor=C["border"], lightcolor=panel,
                 darkcolor=panel, padding=(10, 4), focusthickness=0)
    st.map("TButton", background=[("pressed", C["sel"]), ("active", field)],
           bordercolor=[("active", accent), ("focus", accent)])
    st.configure("Big.TButton", font=(C["font"], 10, "bold"), padding=8, background=accent,
                 foreground=C["accent_fg"], bordercolor=accent, lightcolor=accent, darkcolor=accent)
    st.map("Big.TButton", background=[("pressed", C["sel"]), ("active", C["info"])],
           foreground=[("pressed", C["sel_fg"])])
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(w, fieldbackground=field, foreground=fg, insertcolor=fg, bordercolor=C["border"],
                     lightcolor=field, darkcolor=field, arrowcolor=C["muted"], background=panel, padding=3)
        st.map(w, bordercolor=[("focus", accent)], lightcolor=[("focus", accent)],
               fieldbackground=[("readonly", field), ("disabled", panel)],
               foreground=[("readonly", fg)], selectbackground=[("readonly", field)],
               selectforeground=[("readonly", fg)])
    st.configure("TCheckbutton", background=bg, foreground=fg, indicatorbackground=field,
                 indicatorforeground=C["accent_fg"], indicatorcolor=field, focuscolor=bg)
    st.map("TCheckbutton", indicatorcolor=[("selected", accent)], background=[("active", bg)],
           indicatorbackground=[("selected", accent)])
    st.configure("TRadiobutton", background=bg, foreground=fg, indicatorcolor=field)
    st.map("TRadiobutton", indicatorcolor=[("selected", accent)], background=[("active", bg)])
    st.configure("TNotebook", background=bg, borderwidth=0, tabmargins=(0, 4, 0, 0))
    st.configure("TNotebook.Tab", background=bg, foreground=C["muted"], padding=(14, 6), borderwidth=0,
                 lightcolor=bg, darkcolor=bg, bordercolor=bg, font=F10)
    st.map("TNotebook.Tab", background=[("selected", panel), ("active", panel)],
           foreground=[("selected", accent), ("active", fg)],
           lightcolor=[("selected", accent)], bordercolor=[("selected", bg)])
    st.configure("Treeview", background=panel, fieldbackground=panel, foreground=fg, bordercolor=C["border"],
                 rowheight=22, lightcolor=panel, darkcolor=panel)
    st.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", C["sel_fg"])])
    st.configure("Treeview.Heading", background=field, foreground=C["muted"], bordercolor=C["border"],
                 lightcolor=field, darkcolor=field, relief="flat", font=(C["font"], 9, "bold"))
    st.map("Treeview.Heading", background=[("active", C["border"])], foreground=[("active", fg)])
    for o in ("Vertical", "Horizontal"):
        st.configure(o + ".TScrollbar", background=field, troughcolor=bg, bordercolor=bg, arrowcolor=C["muted"],
                     lightcolor=field, darkcolor=field, gripcount=0)
        st.map(o + ".TScrollbar", background=[("active", C["border"])])
    st.configure("TLabelframe", background=bg, bordercolor=C["border"], lightcolor=bg, darkcolor=bg)
    st.configure("TLabelframe.Label", background=bg, foreground=accent, font=(C["font"], 9, "bold"))
    st.configure("TSeparator", background=C["border"])
    st.configure("Horizontal.TScale", background=accent, troughcolor=field, bordercolor=C["border"],
                 lightcolor=accent, darkcolor=accent)
    st.configure("TProgressbar", background=accent, troughcolor=field)
    # classic Tk widgets (Text, Listbox, Canvas, Label, Toplevel) take these when they're made
    for k, v in (("*Background", bg), ("*Foreground", fg), ("*selectBackground", C["sel"]),
                 ("*selectForeground", C["sel_fg"]), ("*insertBackground", fg), ("*highlightBackground", bg),
                 ("*highlightColor", accent), ("*Text.Background", field), ("*Listbox.Background", panel),
                 ("*TCombobox*Listbox.Background", field), ("*TCombobox*Listbox.Foreground", fg),
                 ("*TCombobox*Listbox.selectBackground", C["sel"]), ("*TCombobox*Listbox.font", F9),
                 ("*Menu.Background", panel), ("*Menu.activeBackground", C["sel"])):
        root.option_add(k, v)
    root.configure(bg=bg)


LOOK = load_look()
SUBTITLE = "Fallout 4 Rapid Generation Engine"
_IMAGES = []                        # Tk forgets images nobody holds on to


def mark_image(size):
    """the emblem, faded into the theme's background (assets/mark_<theme>_<size>.png)"""
    p = os.path.join(HERE, "assets", f"mark_{LOOK['theme'].lower()}_{size}.png")
    if not os.path.isfile(p):
        return None
    try:
        img = tk.PhotoImage(file=p)
    except tk.TclError:
        return None
    _IMAGES.append(img)
    return img


def pin_mark(parent, size, **place):
    """the emblem in a page's empty corner, behind everything else on it"""
    img = mark_image(size)
    if img is None:
        return
    lbl = tk.Label(parent, image=img, borderwidth=0, highlightthickness=0, bg=C["bg"])
    lbl.place(**place)
    lbl.lower()

MARK = {"idle": ("○", "dim"), "run": ("◐", "info"), "pass": ("✔", "good"),
        "fail": ("✖", "bad"), "skip": ("–", "dim")}


# ============================================================== main window
class App(tk.Tk):
    def __init__(self, start=None):
        super().__init__()
        self.title(f"{APP} — {SUBTITLE}")
        w, h = min(1300, self.winfo_screenwidth() - 80), min(860, self.winfo_screenheight() - 100)
        self.geometry(f"{w}x{h}+{max(0, (self.winfo_screenwidth() - w) // 2)}+{max(0, (self.winfo_screenheight() - h) // 3)}")
        self.minsize(900, 600)
        apply_theme(self, LOOK["theme"])
        self.q = queue.Queue()
        self.cfg, self.path, self.dirty, self.busy = {}, None, False, False
        self.status = {}

        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Project").pack(side="left")
        self.proj_var = tk.StringVar()
        self.proj_box = ttk.Combobox(top, textvariable=self.proj_var, state="readonly", width=40)
        self.proj_box.pack(side="left", padx=6)
        self.proj_box.bind("<<ComboboxSelected>>", lambda e: self.open_project(
            os.path.join(PROJECTS, self.proj_var.get())))
        ttk.Button(top, text="Open…", command=self.open_dialog).pack(side="left")
        ttk.Button(top, text="New project…", command=self.new_project).pack(side="left", padx=6)
        self.save_btn = ttk.Button(top, text="Save", command=self.save_project)
        self.save_btn.pack(side="left")
        self.dirty_lbl = ttk.Label(top, foreground=C["bad"])
        self.dirty_lbl.pack(side="left", padx=8)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tab_project = ttk.Frame(self.nb)
        self.tab_build = ttk.Frame(self.nb)
        self.tab_settings = ttk.Frame(self.nb)
        self.nb.add(self.tab_project, text="  Project  ")
        self.nb.add(self.tab_build, text="  Build  ")
        self.nb.add(self.tab_settings, text="  Settings  ")
        self.build_project_tab()
        self.build_build_tab()
        self.build_settings_tab()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.bind("<Control-s>", lambda e: self.save_project())
        self.after(80, self.pump)

        self.refresh_projects()
        names = self.proj_box["values"]
        if start and os.path.isfile(start):
            self.open_project(start)
        elif names:
            self.open_project(os.path.join(PROJECTS, names[0]))
        dress(self)
        if not os.path.isfile(TOOLS_FILE):
            self.nb.select(self.tab_settings)
            self.after(300, lambda: messagebox.showinfo(APP, "Welcome! First tell FO4RGE where your tools are "
                                                        "(Settings tab), then Save.", parent=self))

    # ---------------------------------------------------------- project tab
    def build_project_tab(self):
        left = ttk.Frame(self.tab_project, padding=(6, 10))
        left.pack(side="left", fill="y")
        self.sec_list = tk.Listbox(left, width=16, activestyle="none", font=(C["font"], 10),
                                   bg=C["panel"], fg=C["fg"], selectbackground=C["sel"],
                                   selectforeground=C["sel_fg"],
                                   exportselection=False, relief="flat", highlightthickness=0)
        for name, _, _ in SECTIONS:
            self.sec_list.insert("end", "  " + name)
        self.sec_list.pack(fill="y", expand=True)
        self.sec_list.bind("<<ListboxSelect>>", lambda e: self.show_section())
        if C.get("native"):
            ttk.Separator(self.tab_project, orient="vertical").pack(side="left", fill="y")
        else:
            tk.Frame(self.tab_project, width=1, bg=C["border"]).pack(side="left", fill="y")
        self.form = ScrollFrame(self.tab_project)
        self.form.pack(side="left", fill="both", expand=True)
        self.form.set_mark(mark_image(300))
        self.sec_list.selection_set(0)

    def show_section(self):
        sel = self.sec_list.curselection()
        i = sel[0] if sel else 0
        for w in self.form.inner.winfo_children():
            w.destroy()
        name, blurb, fields = SECTIONS[i]
        ttk.Label(self.form.inner, text=name, style="Head.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(self.form.inner, text=blurb, foreground=C["muted"]).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
        if not self.path:
            ttk.Label(self.form.inner, text="No project open. Use New project… or Open….").grid(row=2, column=0)
            return
        r = 2
        if i == 0:
            self.checklist(self.form.inner, r)
            r += 1
        for f in fields:
            if f.kind == "table":
                ttk.Label(self.form.inner, text=f.label).grid(row=r, column=0, sticky="nw", pady=6)
                Table(self.form.inner, f, lambda f=f: get_path(self.cfg, f.path),
                      lambda v, f=f: set_path(self.cfg, f.path, v), self.mark_dirty).grid(
                    row=r, column=1, sticky="w", pady=6)
                if f.help:
                    ttk.Label(self.form.inner, text=f.help, foreground=C["hint"]).grid(row=r + 1, column=1, sticky="w")
            else:
                FieldRow(self.form.inner, r, f, lambda f=f: get_path(self.cfg, f.path),
                         lambda v, f=f: set_path(self.cfg, f.path, v), self.pdir, self.mark_dirty)
            r += 2
        self.form.canvas.yview_moveto(0)

    def expected_pngs(self):
        """the PNG names the textures stage will look for, from the material sets and skins"""
        mc = self.cfg.get("materials", {})
        out = []
        for st in mc.get("set", []):
            base = os.path.basename(st.get("textures", st.get("name", "")).replace("\\", "/"))
            for sk in mc.get("skins", [{"suffix": ""}]):
                suf = sk.get("suffix", "")
                if suf and st.get("name") not in (sk.get("sets") or [x.get("name") for x in mc.get("set", [])]):
                    continue
                out.append(f"{base}{suf}_d.png")
                if not suf or sk.get("own_maps"):
                    out += [f"{base}{suf}_n.png", f"{base}{suf}_s.png"]
        return out

    def checklist(self, parent, row):
        box = ttk.LabelFrame(parent, text=" Next steps ", padding=10)
        box.grid(row=row, column=0, columnspan=2, sticky="we", pady=(0, 12))
        pdir = self.pdir()
        items = []
        blend = get_path(self.cfg, "nif.blend", "")
        items.append((bool(blend) and os.path.isfile(os.path.join(pdir, blend)),
                      "Blender file found" if blend else "Set the Blender file (Model page)"))
        src = os.path.join(pdir, get_path(self.cfg, "textures.source", "") or "-")
        want = self.expected_pngs()
        have = {n.lower() for n in os.listdir(src)} if os.path.isdir(src) else set()
        missing = [w for w in want if w.lower() not in have]
        items.append((not missing, f"Textures: {len(want) - len(missing)} of {len(want)} PNGs in "
                      f"{get_path(self.cfg, 'textures.source', '?')}" +
                      (f"  (missing: {', '.join(missing[:4])}{' …' if len(missing) > 4 else ''})" if missing else "")))
        items.append((os.path.isfile(TOOLS_FILE), "Tools set (Settings tab)"))
        rel = os.path.join(self.build_dir(), "release")
        zips = [n for n in os.listdir(rel) if n.endswith(".zip")] if os.path.isdir(rel) else []
        items.append((bool(zips), f"Built: {zips[-1]}" if zips else "Build → Build all"))
        for k, (ok, text) in enumerate(items):
            tk.Label(box, text="✔" if ok else "○", fg=C["good"] if ok else C["dim"],
                     font=(C["font"], 11)).grid(row=k, column=0, sticky="w")
            ttk.Label(box, text=text, wraplength=640).grid(row=k, column=1, sticky="w", padx=6)
        ttk.Button(box, text="Open textures folder",
                   command=lambda: (os.makedirs(src, exist_ok=True), self.open_path(src))).grid(
            row=len(items), column=1, sticky="w", pady=(8, 0), padx=6)

    def open_path(self, p):
        if os.name == "nt":
            os.startfile(p)
        else:
            subprocess.Popen(["xdg-open", p])

    def pdir(self):
        return os.path.dirname(self.path) if self.path else PROJECTS

    def mark_dirty(self):
        self.dirty = True
        self.dirty_lbl.config(text="● unsaved changes")
        self.update_title()

    def update_title(self):
        n = os.path.basename(self.path) if self.path else "no project"
        self.title(f"{APP} — {n}{' *' if self.dirty else ''}")

    def refresh_projects(self):
        os.makedirs(PROJECTS, exist_ok=True)
        names = sorted(n for n in os.listdir(PROJECTS) if n.lower().endswith(".toml"))
        self.proj_box["values"] = names

    def confirm_discard(self):
        if not self.dirty:
            return True
        a = messagebox.askyesnocancel(APP, "Save changes to the current project first?", parent=self)
        if a is None:
            return False
        if a:
            return self.save_project()
        return True

    def open_dialog(self):
        p = filedialog.askopenfilename(initialdir=PROJECTS, filetypes=[("FO4RGE project", "*.toml")])
        if p:
            self.open_project(p)

    def open_project(self, path):
        if path == self.path:
            return
        if not self.confirm_discard():
            self.proj_var.set(os.path.basename(self.path) if self.path else "")
            return
        try:
            with open(path, "rb") as f:
                self.cfg = tomllib.load(f)
        except Exception as e:
            messagebox.showerror(APP, f"Can't read {path}:\n{e}", parent=self)
            return
        self.path, self.dirty = os.path.abspath(path), False
        self.dirty_lbl.config(text="")
        self.refresh_projects()
        self.proj_var.set(os.path.basename(path) if os.path.dirname(self.path) == os.path.abspath(PROJECTS) else path)
        for k in self.status:
            self.set_status(k, "idle")
        self.update_title()
        self.show_section()

    def save_project(self):
        if not self.path:
            return False
        tomlw = lib("forgelib.tomlw")
        bak = self.path + ".bak"
        if os.path.isfile(self.path) and not os.path.isfile(bak):
            shutil.copy2(self.path, bak)                  # first save keeps your hand-written file
        try:
            tomlw.save(self.path, prune(self.cfg),
                       "FO4RGE project file. Edit it in FO4RGE (or by hand). Paths are relative to this file.")
        except Exception as e:
            messagebox.showerror(APP, f"Couldn't save:\n{e}", parent=self)
            return False
        self.dirty = False
        self.dirty_lbl.config(text="")
        self.update_title()
        return True

    # ---------------------------------------------------------- build tab
    def build_build_tab(self):
        left = ttk.Frame(self.tab_build, padding=12)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Stages", style="Head.TLabel").pack(anchor="w", pady=(0, 8))
        self.stage_btns = []
        for key, name, desc in STAGES:
            row = ttk.Frame(left)
            row.pack(fill="x", pady=3)
            lbl = tk.Label(row, text="○", font=(C["font"], 14), fg=C["dim"], width=2)
            lbl.pack(side="left")
            box = ttk.Frame(row)
            box.pack(side="left", fill="x", expand=True)
            ttk.Label(box, text=name, font=(C["font"], 10, "bold")).pack(anchor="w")
            ttk.Label(box, text=desc, foreground=C["hint"]).pack(anchor="w")
            b = ttk.Button(row, text="Run", width=6, command=lambda k=key: self.run_stages([k]))
            b.pack(side="right", padx=(10, 0))
            self.stage_btns.append(b)
            self.status[key] = lbl
        self.force_tex = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Redo all textures", variable=self.force_tex).pack(anchor="w", pady=(10, 0))
        self.all_btn = ttk.Button(left, text="Build all", style="Big.TButton",
                                  command=lambda: self.run_stages([k for k, _, _ in STAGES]))
        self.all_btn.pack(fill="x", pady=12)
        ttk.Button(left, text="Open build folder", command=lambda: self.open_folder("Data")).pack(fill="x", pady=2)
        ttk.Button(left, text="Open release folder", command=lambda: self.open_folder("release")).pack(fill="x", pady=2)
        ttk.Button(left, text="Plugin contents…", command=self.plugin_contents).pack(fill="x", pady=2)
        ttk.Button(left, text="Clear log", command=lambda: self.log.delete("1.0", "end")).pack(fill="x", pady=2)
        pin_mark(left, 200, relx=0.5, rely=1.0, anchor="s", y=-4)

        right = ttk.Frame(self.tab_build, padding=(0, 12, 12, 12))
        right.pack(side="left", fill="both", expand=True)
        self.log = tk.Text(right, wrap="none", font=("Consolas", 9), bg=C["log_bg"], fg=C["log_fg"],
                           insertbackground=C["log_fg"], relief="flat", padx=8, pady=6)
        ys = ttk.Scrollbar(right, orient="vertical", command=self.log.yview)
        xs = ttk.Scrollbar(right, orient="horizontal", command=self.log.xview)
        self.log.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        for tag, color in (("bad", C["lbad"]), ("good", C["lgood"]), ("note", C["lnote"]),
                           ("head", C["lhead"]), ("dim", C["ldim"])):
            self.log.tag_configure(tag, foreground=color)
        self.log.tag_configure("big", font=("Consolas", 10, "bold"))

    def build_dir(self):
        stem = os.path.splitext(os.path.basename(self.path))[0] if self.path else "_"
        return os.path.join(self.pdir(), "build", stem)

    def project_plugin(self):
        """this project's plugin as its builds use it: the one it's added to, its own copy (Plugin to
        update), else the one its last build made"""
        pc = (self.cfg or {}).get("plugin") or {}
        if not pc:
            return ""
        if pc.get("merge_into"):
            try:
                return lib("stages.plugin").merge_target(dict(self.cfg, _build=self.build_dir()), self.pdir())[1] or ""
            except Exception:                                # noqa: BLE001
                return ""
        if pc.get("start_from") and os.path.isfile(os.path.join(self.pdir(), pc["start_from"])):
            return os.path.join(self.pdir(), pc["start_from"])
        return os.path.join(self.build_dir(), "Data", pc.get("file", "")) if pc.get("file") else ""

    def plugin_contents(self):
        if not self.path:
            messagebox.showinfo(APP, "Open or create a project first.", parent=self)
            return
        PluginContents(self, self.project_plugin(), self.pdir(), os.path.join(self.build_dir(), "_work"))

    def open_folder(self, *parts):
        p = os.path.join(self.build_dir(), *parts)
        if not os.path.isdir(p):
            messagebox.showinfo(APP, f"{p}\ndoesn't exist yet: run a build first.", parent=self)
            return
        if os.name == "nt":
            os.startfile(p)
        else:
            subprocess.Popen(["xdg-open", p])

    def set_status(self, key, state):
        ch, col = MARK[state]
        self.status[key].config(text=ch, fg=C[col])

    def add_log(self, line):
        tag = ()
        low = line.lower()
        if line.startswith("==="):
            tag = ("head", "big")
        elif "!!" in line or "failed" in low or "traceback" in low or "error" in low:
            tag = ("bad",)
        elif " pass" in low or low.startswith("pass"):
            tag = ("good",)
        elif "note" in low or "warning" in low:
            tag = ("note",)
        elif line.startswith(">"):
            tag = ("dim",)
        at_end = self.log.yview()[1] > 0.999
        self.log.insert("end", line + "\n", tag)
        if at_end:
            self.log.see("end")

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.add_log(val)
                elif kind == "status":
                    self.set_status(*val)
                elif kind == "done":
                    self.busy = False
                    for b in self.stage_btns + [self.all_btn]:
                        b.state(["!disabled"])
                    if val:
                        val()
        except queue.Empty:
            pass
        self.after(60, self.pump)

    def run_in_worker(self, fn, then=None):
        """fn runs in a thread with print() going to the log"""
        if self.busy:
            return
        self.busy = True
        for b in self.stage_btns + [self.all_btn]:
            b.state(["disabled"])

        def work():
            w = QueueWriter(self.q)
            with contextlib.redirect_stdout(w), contextlib.redirect_stderr(w):
                try:
                    fn()
                except SystemExit as e:
                    if e.code not in (None, 0):
                        print(f"!! {e.code}")
                except Exception:
                    print("!! " + traceback.format_exc())
                w.flush()
            self.q.put(("done", then))
        threading.Thread(target=work, daemon=True).start()

    def run_stages(self, keys):
        if not self.path:
            messagebox.showinfo(APP, "Open or create a project first.", parent=self)
            return
        if self.dirty and not self.save_project():
            return
        if not os.path.isfile(TOOLS_FILE):
            messagebox.showinfo(APP, "Set your tool paths in Settings first.", parent=self)
            self.nb.select(self.tab_settings)
            return
        self.nb.select(self.tab_build)
        for k in keys:
            self.set_status(k, "idle")
        project, cfg, force = self.path, json.loads(json.dumps(self.cfg)), self.force_tex.get()
        _pl = cfg.get("plugin") or {}
        if "plugin" in keys and str(_pl.get("submenu", "") or "").strip() and \
                (_pl.get("place") or {}).get("kind") == "category" and not (_pl.get("place") or {}).get("parent_file"):
            messagebox.showwarning(APP, submenu_warning(str(_pl["submenu"]).strip(), _pl["place"]), parent=self)
            return
        if "package" in keys:
            try:
                forge0 = lib("forge")
                sys.path.insert(0, os.path.dirname(os.path.abspath(forge0.__file__)))
                from stages import package as _pkg
                importlib.reload(_pkg)
                ren = _pkg.plugin_renamed(forge0.load(project), os.path.dirname(os.path.abspath(project)))
            except Exception:
                ren = None
            if ren and not messagebox.askyesno(
                    APP, f"The plugin's name has changed since the last release:\n\n"
                         f"    last release:  {ren[0]}\n    this release:  {ren[1]}\n\n"
                         f"Saves remember a mod's objects by its plugin's file name. Anyone who updates "
                         f"from {ren[0]} to {ren[1]} loses everything from it in their save: placed "
                         f"objects vanish and items disappear.\n\n"
                         f"To keep saves working, press No and set Plugin name in release (or Plugin "
                         f"file) back to {ren[0]}.\n\nRelease under the new name anyway?",
                    icon="warning", default="no", parent=self):
                return
        if "plugin" in keys and "plugin" in cfg:
            messagebox.showinfo(APP, "FO4Edit will open during the Plugin stage. In FO4Edit 4.1.5:\n\n"
                                "1. Module Selection: press OK\n"
                                "2. When it says 'You can close this application now', close it.\n"
                                "    It saves the plugin by itself as it closes.", parent=self)

        def job():
            forge = lib("forge")
            importlib.reload(forge)                         # pick up edited stage code
            t = forge.tools()
            fns = {"nif": forge.cmd_nif, "materials": forge.cmd_materials, "textures": forge.cmd_textures,
                   "plugin": forge.cmd_plugin, "package": forge.cmd_package}
            print(f"=== {os.path.basename(project)}")
            for k in keys:
                if k != "package" and k not in cfg:
                    print(f"=== {k}: not in this project, skipped")
                    self.q.put(("status", (k, "skip")))
                    continue
                print(f"=== {dict((a, b) for a, b, _ in STAGES)[k]}")
                self.q.put(("status", (k, "run")))
                extra = ["--force"] if (k == "textures" and force) else []
                try:
                    rc = fns[k](t, project, *extra)
                except SystemExit as e:
                    rc = e.code if isinstance(e.code, int) else 1
                    if not isinstance(e.code, int) and e.code:
                        print(f"!! {e.code}")
                except Exception:
                    print("!! " + traceback.format_exc())
                    rc = 1
                self.q.put(("status", (k, "fail" if rc else "pass")))
                if rc:
                    print(f"=== stopped: {k} failed")
                    return
            print("=== all done" if len(keys) > 1 else "=== done")
        self.run_in_worker(job)

    # ---------------------------------------------------------- settings tab
    TOOL_FIELDS = [
        F("blender", "Blender", "file", filetypes=[("blender.exe", "blender.exe")], width=60, relative=False,
          help="with the PyNifly add-on enabled"),
        F("texconv", "texconv", "file", filetypes=[("texconv.exe", "texconv.exe")], width=60, relative=False,
          help="Microsoft DirectXTex texconv.exe"),
        F("xedit", "FO4Edit", "file", filetypes=[("FO4Edit.exe", "*.exe")], width=60, relative=False),
        F("data_dir", "Fallout 4 Data folder", "dir", width=60, relative=False),
    ]

    def build_settings_tab(self):
        f = ttk.Frame(self.tab_settings, padding=16)
        f.pack(fill="both", expand=True)
        pin_mark(f, 300, relx=1.0, rely=1.0, anchor="se", x=-8, y=-4)
        ttk.Label(f, text="Tools", style="Head.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Where your programs are. Saved in tools.toml next to FO4RGE.",
                  foreground=C["muted"]).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.tools_cfg = {}
        if os.path.isfile(TOOLS_FILE):
            try:
                with open(TOOLS_FILE, "rb") as fh:
                    self.tools_cfg = tomllib.load(fh)
            except Exception as e:
                messagebox.showerror(APP, f"tools.toml can't be read:\n{e}")
        self.tool_rows = {}
        r = 2
        for fld in self.TOOL_FIELDS:
            self.tool_rows[fld.path] = FieldRow(f, r, fld, lambda k=fld.path: self.tools_cfg.get(k),
                                                lambda v, k=fld.path: self.tools_cfg.__setitem__(k, v or ""),
                                                lambda: HERE, lambda: None)
            r += 2
        btns = ttk.Frame(f)
        btns.grid(row=r, column=1, sticky="w", pady=10)
        ttk.Button(btns, text="Find automatically", command=self.autodetect).pack(side="left")
        ttk.Button(btns, text="Save", command=self.save_tools).pack(side="left", padx=6)
        ttk.Button(btns, text="Check", command=self.check_tools).pack(side="left")
        self.check_out = tk.Text(f, height=8, width=90, font=("Consolas", 9), relief="flat", bg=C["log_bg"], fg=C["log_fg"])
        self.check_out.grid(row=r + 1, column=0, columnspan=2, sticky="w")
        self.build_look(f, r + 2)

    def build_look(self, f, r):
        ttk.Label(f, text="Look", style="Head.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", pady=(18, 0))
        ttk.Label(f, text="Saved in look.json next to FO4RGE.", foreground=C["muted"]).grid(
            row=r + 1, column=0, columnspan=2, sticky="w", pady=(0, 8))
        ttk.Label(f, text="Theme").grid(row=r + 2, column=0, sticky="w", padx=(0, 10))
        row = ttk.Frame(f)
        row.grid(row=r + 2, column=1, sticky="w", pady=3)
        self.theme_var = tk.StringVar(value=LOOK["theme"])
        box = ttk.Combobox(row, textvariable=self.theme_var, values=list(THEMES), state="readonly", width=14)
        box.pack(side="left")
        self.swatch = tk.Canvas(row, width=150, height=22, highlightthickness=0, bd=0)
        self.swatch.pack(side="left", padx=10)
        ttk.Button(row, text="Apply (restarts FO4RGE)", command=self.apply_look).pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda e: self.draw_swatch())
        self.draw_swatch()
        ttk.Label(f, text="Window opacity").grid(row=r + 3, column=0, sticky="w", padx=(0, 10))
        orow = ttk.Frame(f)
        orow.grid(row=r + 3, column=1, sticky="w", pady=3)
        self.opacity = tk.IntVar(value=LOOK["opacity"])
        self.op_lbl = ttk.Label(orow, text=f"{LOOK['opacity']}%", width=5)
        sc = ttk.Scale(orow, from_=50, to=100, orient="horizontal", length=220,
                       command=lambda v: self.set_opacity(int(float(v))))
        sc.set(LOOK["opacity"])
        sc.pack(side="left")
        self.op_lbl.pack(side="left", padx=8)
        ttk.Label(orow, text="applies at once", foreground=C["hint"]).pack(side="left")

    def draw_swatch(self):
        t = THEMES[self.theme_var.get()]
        self.swatch.delete("all")
        self.swatch.configure(bg=t["bg"])
        for i, k in enumerate(("bg", "panel", "fg", "accent", "good", "bad")):
            self.swatch.create_rectangle(2 + i * 24, 2, 22 + i * 24, 20, fill=t[k], outline=t["border"])

    def set_opacity(self, v):
        LOOK["opacity"] = v
        self.op_lbl.config(text=f"{v}%")
        for w in [self] + [x for x in self.winfo_children() if isinstance(x, tk.Toplevel)]:
            try:
                w.attributes("-alpha", v / 100)
            except tk.TclError:
                pass
        try:
            save_look(LOOK)
        except OSError:
            pass

    def apply_look(self):
        name = self.theme_var.get()
        if name == LOOK["theme"]:
            return
        if self.busy:
            messagebox.showinfo(APP, "Wait for the build to finish first.", parent=self)
            return
        if not self.confirm_discard():
            return
        LOOK["theme"] = name
        save_look(LOOK)
        args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
        if self.path:
            args.append(self.path)
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")      # a fresh copy of the exe
        try:
            subprocess.Popen(args, cwd=HERE, env=env, close_fds=True)
        except OSError as e:
            messagebox.showerror(APP, f"Couldn't restart: {e}\nThe new theme shows next time you open FO4RGE.",
                                 parent=self)
            return
        self.destroy()

    def autodetect(self):
        found = []
        if os.name == "nt":
            pf = os.environ.get("ProgramFiles", r"C:\Program Files")
            bl = sorted(glob.glob(os.path.join(pf, "Blender Foundation", "Blender*", "blender.exe")),
                        key=lambda p: [int(x) for x in re.findall(r"\d+", os.path.dirname(p))] or [0])
            if bl and not self.tools_cfg.get("blender"):
                self.tool_rows["blender"].var.set(bl[-1]); found.append("Blender")
            try:
                import winreg
                for root in (r"SOFTWARE\WOW6432Node\Bethesda Softworks\Fallout4", r"SOFTWARE\Bethesda Softworks\Fallout4"):
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as k:
                            inst = winreg.QueryValueEx(k, "installed path")[0]
                        d = os.path.join(inst, "Data")
                        if os.path.isfile(os.path.join(d, "Fallout4.esm")) and not self.tools_cfg.get("data_dir"):
                            self.tool_rows["data_dir"].var.set(d); found.append("Fallout 4")
                        break
                    except OSError:
                        continue
            except ImportError:
                pass
        for name, exe in (("texconv", "texconv.exe"), ("xedit", "FO4Edit.exe")):
            if self.tools_cfg.get(name):
                continue
            for d in (HERE, os.path.join(HERE, "tools"), os.path.dirname(self.tools_cfg.get("data_dir", "") or ".")):
                p = os.path.join(d, exe)
                if os.path.isfile(p):
                    self.tool_rows[name].var.set(p); found.append(exe); break
        messagebox.showinfo(APP, ("Found: " + ", ".join(found)) if found else
                            "Nothing new found. Use Browse… for the rest.", parent=self)

    def save_tools(self):
        lib("forgelib.tomlw").save(TOOLS_FILE, {k: v for k, v in self.tools_cfg.items() if v},
                                   "FO4RGE tool paths (Settings tab)")
        self.check_tools()

    def check_tools(self):
        self.check_out.delete("1.0", "end")
        for fld in self.TOOL_FIELDS:
            p = self.tools_cfg.get(fld.path, "")
            ok = bool(p) and (os.path.isdir(p) if fld.kind == "dir" else os.path.isfile(p))
            if fld.path == "data_dir" and ok:
                ok = os.path.isfile(os.path.join(p, "Fallout4.esm"))
            self.check_out.insert("end", f"{'ok     ' if ok else 'MISSING'}  {fld.label:22s} {p}\n")
        if not os.path.isfile(TOOLS_FILE):
            self.check_out.insert("end", "\n(not saved yet: press Save)\n")

    # ---------------------------------------------------------- new project
    def new_project(self):
        if not self.confirm_discard():
            return
        blender = self.tools_cfg.get("blender", "")
        if not os.path.isfile(blender):
            messagebox.showinfo(APP, "Set Blender in Settings first: FO4RGE uses it to read your .blend.", parent=self)
            self.nb.select(self.tab_settings)
            return
        w = NewProject(self, blender)
        if w.created:
            self.dirty = False
            self.path = None
            self.open_project(w.created)
            self.nb.select(self.tab_project)
            messagebox.showinfo(APP, w.next_steps, parent=self)

    def quit_app(self):
        if self.busy and not messagebox.askyesno(APP, "A build is running. Quit anyway?", parent=self):
            return
        if self.confirm_discard():
            self.destroy()


# ============================================================== new project wizard
def ident(s, maxlen=24):
    parts = re.findall(r"[A-Za-z0-9]+", s)
    out = "".join(p[:1].upper() + p[1:] for p in parts)
    if out and out[0].isdigit():
        out = "M" + out
    return out[:maxlen]


def base_name(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "mesh"


class NewProject(tk.Toplevel):
    ROLES = ("Mesh", "Collision", "Skip")

    def __init__(self, app, blender):
        super().__init__(app)
        self.app, self.blender = app, blender
        self.title("New project")
        self.transient(app)
        self.geometry("860x640")
        dress(self)
        self.created, self.next_steps, self.meshes, self.roles = None, "", [], {}
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="1. Your Blender model", style="Head.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        self.blend = tk.StringVar()
        self.source = None              # the .glb/.fbx/... the .blend was converted from
        ttk.Entry(f, textvariable=self.blend, width=70).grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Button(f, text="Browse…", command=self.pick_blend).grid(row=1, column=2, padx=6)
        self.read_lbl = ttk.Label(f, foreground=C["muted"], text="Pick a .blend (or a .glb, .fbx, .obj...): FO4RGE lists the meshes in it.")
        self.read_lbl.grid(row=2, column=0, columnspan=3, sticky="w")

        cols = ("role", "name", "verts", "size", "notes")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", height=9, selectmode="extended")
        for c, t, wdt in (("role", "Use as", 80), ("name", "Object", 180), ("verts", "Vertices", 70),
                          ("size", "Size (m)", 130), ("notes", "Notes", 330)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=wdt, stretch=c == "notes")
        self.tree.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=6)
        f.rowconfigure(3, weight=1)
        rb = ttk.Frame(f)
        rb.grid(row=3, column=2, sticky="n", pady=6)
        ttk.Label(rb, text="Selected:").pack(anchor="w")
        for role in self.ROLES:
            ttk.Button(rb, text=role, width=10, command=lambda r=role: self.set_role(r)).pack(pady=2)

        ttk.Label(f, text="2. Names", style="Head.TLabel").grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))
        g = ttk.Frame(f)
        g.grid(row=5, column=0, columnspan=3, sticky="w")
        self.mod = tk.StringVar()
        self.short = tk.StringVar()
        self.objname = tk.StringVar()
        self.menu = tk.StringVar(value="Decorations")
        self.copy = tk.BooleanVar(value=True)
        rows = (("Mod name", self.mod, "e.g. Commonwealth Benches"),
                ("Short name", self.short, "no spaces; used for folders, file names and EditorIDs"),
                ("Object name in game", self.objname, "what the workshop menu shows"))
        for i, (lbl, var, hint) in enumerate(rows):
            ttk.Label(g, text=lbl).grid(row=i, column=0, sticky="w", padx=(0, 10), pady=2)
            ttk.Entry(g, textvariable=var, width=34).grid(row=i, column=1, sticky="w")
            ttk.Label(g, text=hint, foreground=C["hint"]).grid(row=i, column=2, sticky="w", padx=8)
        self.scale = tk.StringVar(value="1")
        self.width = tk.StringVar()
        ttk.Label(g, text="Width in game (m)").grid(row=5, column=0, sticky="w", pady=2)
        sz = ttk.Frame(g)
        sz.grid(row=5, column=1, columnspan=2, sticky="w")
        ttk.Entry(sz, textvariable=self.width, width=8).pack(side="left")
        ttk.Label(sz, text="  = Scale").pack(side="left")
        ttk.Entry(sz, textvariable=self.scale, width=10).pack(side="left", padx=4)
        self.scale_note = ttk.Label(sz, foreground=C["hint"], text="type the width you want; FO4RGE works out the scale")
        self.scale_note.pack(side="left", padx=8)
        self._sync = False
        self.width.trace_add("write", self._width_changed)
        self.scale.trace_add("write", self._scale_changed)
        self.split = tk.BooleanVar(value=True)
        self.use_tex = tk.BooleanVar(value=True)
        ttk.Checkbutton(g, text="Split meshes by material (each material becomes its own part)",
                        variable=self.split, command=lambda: self.redraw() if self.meshes else None).grid(
            row=6, column=1, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Checkbutton(g, text="Use the textures inside the .blend (no baking needed)",
                        variable=self.use_tex).grid(row=7, column=1, columnspan=2, sticky="w")
        ttk.Label(g, text="Workshop menu").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Combobox(g, textvariable=self.menu, values=MENUS, width=31).grid(row=3, column=1, sticky="w")
        tf = ttk.Frame(g)
        tf.grid(row=3, column=2, sticky="w", padx=8)
        self.otype = tk.StringVar(value="static")
        ttk.Label(tf, text="Type").pack(side="left")
        ttk.Combobox(tf, textvariable=self.otype, values=TYPES, state="readonly", width=10).pack(side="left", padx=6)
        ttk.Label(tf, text="container = holds items, furniture = sit on it, bed = sleep in it, light = lamp, switch = power switch, door",
                  foreground=C["hint"]).pack(side="left")
        def type_menu(*a):                       # vanilla keeps these in their own build menus
            want = {"container": "Furniture", "furniture": "Furniture", "bed": "Furniture",
                    "light": "Power", "switch": "Power", "door": "Structures"}.get(self.otype.get())
            if want and self.menu.get() in ("Decorations", "Furniture", "Power"):
                self.menu.set(want)
        self.otype.trace_add("write", type_menu)
        ttk.Checkbutton(g, text="Copy the .blend into the project folder (recommended)", variable=self.copy).grid(
            row=4, column=1, columnspan=2, sticky="w", pady=4)
        self.mod.trace_add("write", self._auto_names)

        b = ttk.Frame(f)
        b.grid(row=6, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Create project", style="Big.TButton", command=self.create).pack(side="right")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.grab_set()
        self.wait_window()

    def model_width(self):
        """widest horizontal extent of everything used as Mesh, in blend units"""
        ms = [m for m in self.meshes if self.roles.get(m["name"]) == "Mesh"]
        if not ms:
            return 0.0
        lo = [min(m["min"][i] for m in ms) for i in range(2)]
        hi = [max(m["max"][i] for m in ms) for i in range(2)]
        return max(hi[0] - lo[0], hi[1] - lo[1])

    def ground_offset(self, scale):
        """height offset (game units) that puts the lowest point of the Mesh parts on the ground"""
        ms = [m for m in self.meshes if self.roles.get(m["name"]) == "Mesh"]
        if not ms:
            return 0
        return round(-min(m["min"][2] for m in ms) * scale, 2)

    def _width_changed(self, *a):
        if self._sync:
            return
        try:
            w, W = float(self.width.get()), self.model_width()
        except ValueError:
            return
        if w > 0 and W > 0:
            self._sync = True
            self.scale.set(f"{w * 70 / W:.4g}")
            self._sync = False

    def _scale_changed(self, *a):
        if self.meshes:
            self.redraw()
        if self._sync:
            return
        W = self.model_width()
        if W > 0:
            self._sync = True
            self.width.set(f"{W * self.get_scale() / 70:.2f}")
            self._sync = False

    def _auto_names(self, *a):
        m = self.mod.get()
        self.short.set(ident(m, 20))
        if not self.objname.get() or self._last_obj == self.objname.get():
            self.objname.set(m)
            self._last_obj = m

    _last_obj = ""

    def pick_blend(self):
        convert = lib("forgelib.convert")
        p = filedialog.askopenfilename(parent=self, filetypes=convert.FILETYPES)
        if not p:
            return
        if not self.mod.get():
            self.mod.set(os.path.splitext(os.path.basename(p))[0].replace("_", " ").title())
        if not convert.needs_import(p):
            self.source = None
            self.blend.set(p)
            self.read_meshes(p)
            return
        dst = convert.converted_name(p)
        self.read_lbl.config(text=f"Converting {os.path.basename(p)} to a .blend with Blender… (can take a minute)",
                             foreground=C["info"])
        self.tree.delete(*self.tree.get_children())
        q = queue.Queue()

        def work():
            log = []
            try:
                ok = convert.convert(self.blender, p, dst, echo=log.append)
            except Exception as e:
                ok = False
                log.append(str(e))
            q.put((ok, log))

        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                ok, log = q.get_nowait()
            except queue.Empty:
                self.after(200, poll)
                return
            if not ok:
                self.read_lbl.config(text="Couldn't convert it.", foreground=C["bad"])
                messagebox.showerror(APP, "Blender couldn't convert the model:\n\n" + "\n".join(log[-25:]), parent=self)
                return
            self.source = p
            self.blend.set(dst)
            self.read_meshes(dst)
        poll()

    def read_meshes(self, path):
        self.read_lbl.config(text="Reading the .blend with Blender… (a few seconds)", foreground=C["info"])
        self.tree.delete(*self.tree.get_children())
        script = os.path.join(HERE, "forgelib", "list_blend.py")
        q = queue.Queue()

        def work():
            try:
                proc = lib("forgelib.proc")
                r = proc.run_quiet([self.blender, "--background", path, "--python-exit-code", "1", "--python", script])
                line = next((l for l in r.stdout.splitlines() if l.startswith("FORGE-OBJECTS ")), None)
                q.put(json.loads(line[14:]) if line else RuntimeError((r.stdout + r.stderr)[-1500:]))
            except Exception as e:
                q.put(e)

        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                res = q.get_nowait()
            except queue.Empty:
                self.after(150, poll)
                return
            if isinstance(res, Exception):
                self.read_lbl.config(text="Couldn't read it.", foreground=C["bad"])
                messagebox.showerror(APP, f"Blender couldn't list the meshes:\n\n{res}", parent=self)
                return
            self.fill(res)
        poll()

    @staticmethod
    def prop_kind(m, meshes):
        """'ground' for a flat sheet much wider than everything else, 'backdrop' for something
        much bigger than the rest; render scenes have these around the actual model"""
        others = [x for x in meshes if x is not m and not x.get("rig_widget") and x["faces"] > 0]
        if not others:
            return ""
        span = lambda lo, hi: max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
        olo = [min(x["min"][i] for x in others) for i in range(3)]
        ohi = [max(x["max"][i] for x in others) for i in range(3)]
        rest = sorted(span(x["min"], x["max"]) for x in others)
        typical = rest[len(rest) // 2] or 1e-9
        mine = span(m["min"], m["max"])
        flat = min(m["size"]) <= 0.01 * max(max(m["size"]), 1e-9)
        if flat and m["faces"] <= 64 and mine > 20 * typical:
            return "ground"
        # a shadow/ground sheet just under the model (Sketchfab-style baked shadow planes)
        if flat and m["faces"] <= 64:
            name = m["name"].lower()
            named = any(w in name for w in ("shadow", "ground", "floor", "backdrop", "groundplane"))
            height = max(ohi[2] - olo[2], 1e-9)
            under = m["max"][2] <= olo[2] + 0.05 * height
            covers = all((m["max"][i] - m["min"][i]) >= 0.7 * (ohi[i] - olo[i]) for i in (0, 1))
            if (named and (under or covers)) or (under and covers):
                return "shadow"

        if mine > 20 * typical and mine >= 0.8 * span(olo, ohi):
            return "backdrop"
        return ""

    def fill(self, meshes):
        self.meshes = meshes
        self.roles = {}
        have_col = False
        for m in meshes:
            low = m["name"].lower()
            if not have_col and ("collision" in low or low.startswith(("bhk", "col_", "ucx_"))):
                role, have_col = "Collision", True
            elif m["hidden"] or m.get("rig_widget") or self.prop_kind(m, meshes) in ("ground", "shadow"):
                role = "Skip"
            else:
                role = "Mesh"
            self.roles[m["name"]] = role
        W = self.model_width()
        if 0 < W < 30:          # tiny: almost surely not in game units
            self.scale_note.config(text=f"at Scale 1 it's only {W / 70 * 100:.1f} cm wide: type the width you want",
                                   foreground=C["warn"])
        else:
            self.scale_note.config(text="type the width you want; FO4RGE works out the scale", foreground=C["hint"])
        self.scale.set("1")
        self._scale_changed()
        # image textures, or plain material colours (the Textures step turns those into flat maps)
        self.use_tex.set(any(sl["images"] or (sl.get("material") and not sl.get("game_bgsm"))
                             for m in meshes for sl in m.get("slots", [])))
        self.redraw()
        n = len(meshes)
        self.read_lbl.config(foreground=C["muted"], text=f"{n} mesh{'es' if n != 1 else ''}. Pick rows and use the "
                             "buttons to change what each is used as. No collision mesh = FO4RGE makes one.")

    def redraw(self):
        self.tree.delete(*self.tree.get_children())
        for m in self.meshes:
            notes = []
            role = self.roles[m["name"]]
            if role == "Mesh":
                if not m["uv"]:
                    notes.append("no UV map: textures won't fit")
                used = len(m.get("slots", [])) or m["materials"]
                if used > 1:
                    notes.append(f"{used} materials → {used} parts" if self.split.get() else
                                 f"{used} materials: only the first is used (tick Split)")
            kind = self.prop_kind(m, self.meshes)
            if kind == "ground":
                notes.append("looks like a ground plane from a render scene (skipped)")
            elif kind == "shadow":
                notes.append("a flat sheet under the model: a baked shadow or ground plane (skipped)")
            elif kind == "backdrop":
                notes.append("much bigger than the rest: a backdrop or scene prop? Skip it if so")
            if m.get("rig_widget"):
                notes.append("a rig's bone shape, not part of the model")
            elif not m.get("in_scene", True):
                notes.append("not in the scene (excluded collection)")
            elif m["hidden"]:
                cols = ", ".join(m.get("collections", []))
                notes.append(f"hidden in Blender" + (f" (collection {cols})" if cols else ""))
            if m["verts"] > 65000:
                notes.append("very heavy for a game object")
            size = " × ".join(f"{s * self.get_scale() / 70:.1f}" for s in m["size"])
            self.tree.insert("", "end", iid=m["name"], values=(role, m["name"], m["verts"], size, "; ".join(notes)))

    def get_scale(self):
        try:
            v = float(self.scale.get())
            return v if v > 0 else 1.0
        except ValueError:
            return 1.0

    def set_role(self, role):
        for iid in self.tree.selection():
            if role == "Collision":
                for k, v in self.roles.items():
                    if v == "Collision":
                        self.roles[k] = "Skip"
            self.roles[iid] = role
        sel = self.tree.selection()
        self.redraw()
        self.tree.selection_set(sel)

    def create(self):
        blend, mod, short, obj = self.blend.get().strip(), self.mod.get().strip(), self.short.get().strip(), self.objname.get().strip()
        shapes = [m["name"] for m in self.meshes if self.roles.get(m["name"]) == "Mesh"]
        col = next((n for n, r in self.roles.items() if r == "Collision"), None)
        problems = []
        if not os.path.isfile(blend):
            problems.append("pick a .blend file")
        if not shapes:
            problems.append("at least one mesh must be used as Mesh")
        if not mod:
            problems.append("give the mod a name")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,23}", short or ""):
            problems.append("short name: 2-24 letters/digits, starting with a letter, no spaces")
        if not obj:
            problems.append("give the object a name")
        toml_path = os.path.join(PROJECTS, short + ".toml")
        folder = os.path.join(PROJECTS, short)
        if short and (os.path.exists(toml_path) or os.path.exists(folder)):
            problems.append(f"projects\\{short} already exists: pick another short name")
        if problems:
            messagebox.showwarning(APP, "Before creating:\n\n• " + "\n• ".join(problems), parent=self)
            return

        os.makedirs(os.path.join(folder, "textures"), exist_ok=True)
        if self.copy.get():
            dst = os.path.join(folder, os.path.basename(blend))
            shutil.copy2(blend, dst)
            blend_rel = f"{short}/{os.path.basename(blend)}"
        else:
            try:
                blend_rel = os.path.relpath(blend, PROJECTS).replace("\\", "/")
            except ValueError:
                blend_rel = blend.replace("\\", "/")
        source_rel = None
        if self.source and os.path.abspath(blend) == os.path.abspath(lib("forgelib.convert").converted_name(self.source)):
            try:
                source_rel = os.path.relpath(self.source, PROJECTS).replace("\\", "/")
            except ValueError:
                source_rel = self.source.replace("\\", "/")
        mesh_path = f"{short}\\{short.lower()}.nif"
        scale = self.get_scale()
        faces = sum(m["faces"] for m in self.meshes if self.roles.get(m["name"]) == "Mesh")
        parts = []                      # (shape row, base name, alpha)
        by_name = {m["name"]: m for m in self.meshes}
        rows = []                       # (object, slot or None, material name, alpha)
        game = {}                       # (object, slot) -> a game mesh's own .bgsm, kept as it is
        for s in shapes:
            slots = by_name[s].get("slots") or [{"index": 0, "material": "", "alpha": False}]
            split = self.split.get() and len(slots) > 1
            for sl in (slots if split else slots[:1]):
                rows.append((s, sl["index"] if split else None, sl.get("material", ""), sl.get("alpha", False)))
                gb = (sl.get("game_bgsm") or "").replace("/", "\\")
                i = gb.lower().rfind("materials\\")     # "c:\projects\...\data\materials\x.bgsm" -> "x.bgsm"
                if i >= 0:
                    gb = gb[i + len("materials\\"):]
                if gb.lower().endswith((".bgsm", ".bgem")) or (not gb and sl.get("game_tex")):
                    game[(s, sl["index"] if split else None)] = gb
        # a Blender material used by several parts -> one shared .bgsm and texture set
        uses = {}
        for _, _, mat, _ in rows:
            if mat:
                uses[mat] = uses.get(mat, 0) + 1
        mat_base, taken, part_names = {}, set(), set()
        for mesh, slot, mat, alpha in rows:
            if (mesh, slot) in game:            # its own game material: no texture set of ours
                row = {"object": mesh, "game_material": True}
                if slot is not None:
                    row.update(material_slot=slot, name=base_name(f"{mesh}_{slot}"))
                parts.append((row, "\0" + game[(mesh, slot)], alpha))
                continue
            if mat and uses[mat] > 1:
                if mat not in mat_base:
                    b = base_name(mat)
                    while b in taken:
                        b += "_2"
                    taken.add(b)
                    mat_base[mat] = b
                b = mat_base[mat]
            else:
                b = base_name(f"{mesh}_{mat or slot}" if slot is not None else mesh)
                while b in taken:
                    b += "_2"
                taken.add(b)
            row = {"object": mesh}
            if self.otype.get() == "light" and re.search(
                    r"bulb|tube|glass|glow|emiss|neon|led|shade|diffus|flame|filament|light", f"{mesh} {mat}", re.I):
                row["glow"] = True                     # looks like the part that lights up
            if slot is not None:
                pn = base_name(f"{mesh}_{mat or slot}")
                while pn in part_names:
                    pn += "_2"
                part_names.add(pn)
                row.update(material_slot=slot, name=pn)
            parts.append((row, b, alpha))
        sets, seen = [], set()
        for _, b, alpha in parts:
            if b.startswith("\0"):
                continue
            if b not in seen:
                seen.add(b)
                sets.append((b, alpha))
        cfg = {
            "mod": {"name": mod, "plugin": short + ".esp"},
            "nif": {"blend": blend_rel, **({"source": source_rel} if source_rel else {}), "output": mesh_path, "root": short, "bsx": "HAVOC | ARTICULATED",
                    "z_offset": self.ground_offset(scale), "collision": col or "auto",
                    **({"scale": scale} if scale != 1 else {}),
                    **({"collision_decimate": max(0.05, round(6000 / faces, 2))} if not col and faces > 8000 else {}),
                    "shapes": [dict(row, material=b[1:], textures="") if b.startswith("\0") else
                               dict(row, material=f"{short}\\{b}.bgsm", textures=f"{short}\\{b}")
                               for row, b, _ in parts]},
            "textures": {"source": f"{short}/textures", "include": "*", "dir": short,
                         **({"from_blend": True, "search": [os.path.dirname(os.path.abspath(blend)).replace("\\", "/")]}
                            if self.use_tex.get() else {})},
            "materials": {"cast_shadows": True, "receive_shadows": True,
                          "skins": [{"suffix": ""}],
                          "set": [{"name": b, "dir": short, "textures": f"{short}\\{b}",
                                   **({"bgsm": {"alpha_test": True, "alpha_test_ref": 128}} if alpha else {})}
                                  for b, alpha in sets]},
            "plugin": {"file": short + ".esp", "start_from": f"{short}/{short}.esp", "esl": True,
                       "menu": self.menu.get() or "Decorations",
                       "tab": {"keyword": f"{short}_WorkshopFilter", "name": mod, "icon": f"{short}_WorkshopMenuArt",
                               "icon_mesh": mesh_path},
                       "components": {"c_Steel": 5},
                       "objects": [{"type": self.otype.get(), "static": f"{short}_{ident(obj, 30)}", "name": obj,
                                    "model": mesh_path, "skin": "", "recipe": f"workshop_co_{short}",
                                    "icon": f"{short}_ItemArt",
                                    **({"seats": 1, "facing": "-Y"} if self.otype.get() == "furniture" else
                                       {"seats": 1, "facing": "+Y"} if self.otype.get() == "bed" else
                                       {"powered": True, "mount": "floor"} if self.otype.get() == "light" else {})}]},
            "package": {"version": "1.0", "description": "", "requires": ["F4SE", "RobCo Patcher"]},
        }
        lib("forgelib.tomlw").save(toml_path, cfg, f"FO4RGE project: {mod}. Paths are relative to this file.")
        pngs = [f"{b}_{c}.png" for b, _ in sets for c in "dns"]
        with open(os.path.join(folder, "textures", "README.txt"), "w", encoding="utf-8") as fh:
            fh.write(("The Textures stage writes these from the .blend's own materials. Put your own PNG\n"
                      "here with the same name to replace one (newer than the .blend = kept):\n\n"
                      if self.use_tex.get() else "Put your baked textures here as PNG:\n\n")
                     + "\n".join("  " + p for p in pngs) +
                     "\n\n_d = color (diffuse), _n = normal map, _s = specular/smoothness.\n")
        self.created = toml_path
        first = ("1. Nothing to bake: the Textures stage takes them from the .blend\n" if self.use_tex.get() else
                 f"1. Bake your textures as PNG into projects\\{short}\\textures\\\n   ("
                 + ", ".join(pngs[:3]) + (" …" if len(pngs) > 3 else "") + ")\n")
        self.next_steps = (f"Created projects\\{short}.toml ({len(parts)} parts, {len(sets)} materials)\n\nNext:\n" + first +
                           "2. Check the Plugin and Objects pages (cost, names)\n"
                           "3. Build tab → Build all")
        self.destroy()


def main():
    start = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".toml") else None
    app = App(start)
    app.mainloop()


if __name__ == "__main__":
    main()
