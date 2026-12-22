# FO4RGE Guide

**FO4RGE** (Fallout 4 Rapid Generation Engine) turns a 3D model into a workshop object you can build in Fallout 4. You give it a model; it makes the mesh, textures, materials and plugin, and packs them into a release zip ready to install or upload.

It does this by driving programs you already use for modding: Blender (with PyNifly) for the mesh, texconv for the textures and FO4Edit for the plugin.

Prefer to watch? The **[video tutorial](https://youtu.be/jJhxJOZAtFQ)** shows the whole process, from setup to a working object in game.

## Contents

1. [What you need](#1-what-you-need)
2. [Installing FO4RGE](#2-installing-fo4rge)
3. [Your first object](#3-your-first-object)
4. [The FO4RGE window](#4-the-fo4rge-window)
5. [Building](#5-building)
6. [Where objects go in the workshop menu](#6-where-objects-go-in-the-workshop-menu)
7. [Object types](#7-object-types)
8. [Doors](#8-doors)
9. [Several objects in one plugin](#9-several-objects-in-one-plugin)
10. [Releasing your mod](#10-releasing-your-mod)
11. [Settings reference](#11-settings-reference)
12. [Troubleshooting](#12-troubleshooting)

---

## 1. What you need

| Program | What FO4RGE uses it for | Where to get it |
|---|---|---|
| **Blender** 4.x or 5.x | reads your model and writes the .nif | blender.org |
| **PyNifly** add-on for Blender | the .nif export | Nexus Mods (PyNifly by BadDog) |
| **texconv.exe** | converts textures to DDS | Microsoft's DirectXTex releases on GitHub |
| **FO4Edit** 4.1.5 or newer | writes the plugin (.esp/.esl) | Nexus Mods (xEdit) |
| **Fallout 4** | its Data folder and vanilla records | |

Players of your mod need **F4SE** and **RobCo Patcher** when your objects get a menu tab of their own (see [section 6](#6-where-objects-go-in-the-workshop-menu)). Objects you place straight into a vanilla category need neither.

## 2. Installing FO4RGE

1. Unzip the `FO4RGE` folder anywhere, for example `D:\Tools\FO4RGE`. Keep everything in it together: FO4RGE.exe needs the `_internal`, `stages` and `forgelib` folders next to it.
2. Start **FO4RGE.exe**. You don't need Python.
   Windows may show *Windows protected your PC*, because FO4RGE.exe isn't signed by a paid certificate. Click **More info**, then **Run anyway**. Windows only asks the first time.
3. Open the **Settings** tab. Press **Find automatically**, fix any path it couldn't find, then press **Save** and **Check**.

The paths are saved in `tools.toml` next to FO4RGE:

| Setting | Example |
|---|---|
| blender | `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe` |
| texconv | `D:\Tools\texconv.exe` |
| xedit | `D:\Tools\FO4Edit\FO4Edit.exe` |
| data_dir | your game's `Fallout 4\Data` folder |

**Updating FO4RGE:** unzip the new version over your install. Your projects, tool paths and look settings aren't in the download, so they stay.

## 3. Your first object

1. Press **New project…**.
2. **Your Blender model:** pick a `.blend`, or a `.glb`, `.gltf`, `.fbx`, `.obj`, `.dae`, `.ply`, `.stl`, `.usd` or `.abc`. Other formats are converted to a `.blend` for you. FO4RGE lists the meshes it found. The converted `.blend` (`<name>_converted.blend`) is made again only when the original file changes; once you edit it in Blender (or replace it with an edited copy), an FO4RGE update leaves it alone. Delete it to convert the original again.

   You can also pick a game mesh (`.nif`), for example to make a static prop from another mod drivable. Its parts keep their own materials and textures, so FO4RGE makes none for them, and the mod those come from has to stay installed. Use other people's meshes for your own testing only, unless their authors allow you to release them.
3. In the list, mark each mesh as **Mesh** (goes in the model), **Collision** (what the player bumps into) or **Skip**. With no collision mesh, FO4RGE makes one from the model.
4. **Names:**
   - **Mod name:** shown on the release, e.g. `Commonwealth Benches`.
   - **Short name:** no spaces; used for folders, file names and EditorIDs. Each project needs its own.
   - **Object name in game:** what the workshop menu shows.
   - **Workshop menu** and **Type**: where it goes and what it is. Both can be changed later.
   - **Width in game:** type the width you want in metres and FO4RGE works out the scale.
5. Leave **Use the textures inside the .blend** ticked if your model already has textures. FO4RGE also finds loose texture files next to the model, such as `Chair_BaseColor.png` and `Chair_Normal.png`.
6. Press **Create project**, then go to the **Build** tab and press **Build all**.
7. When FO4Edit opens: press **OK** in Module Selection. When it says *You can close this application now*, close it. (Newer FO4Edit builds do both by themselves.)
8. The finished zip is in the project's **release** folder (**Open release folder** on the Build tab). Install it with your mod manager and look for your object in the workshop.

## 4. The FO4RGE window

- **Project tab:** every setting of the open project, grouped in sections (Mod, Model, Textures, Materials, Skins, Plugin, Objects). Each setting's help is shown in small text under it. **Next steps** at the top shows what's still missing. Press **Save** after changes; the title shows *unsaved changes* until you do.
- **Build tab:** runs the build. See [section 5](#5-building).
- **Settings tab:** program paths (see [section 2](#2-installing-fo4rge)) and **Look**: theme and window opacity.

Projects live in the `projects` folder: one `.toml` file per project, a folder with its model and textures, and `projects\build\<project>` with everything a build makes.

## 5. Building

A build has five steps. **Build all** runs them in order; each also has its own **Run** button.

| Step | What it does |
|---|---|
| **Model** | opens your .blend in Blender (in the background, never saving it) and writes the .nif: meshes, collision, animations and snap points |
| **Textures** | converts the textures to DDS with texconv (colour, normal and specular maps) |
| **Materials** | writes a .bgsm material for each part, and one per skin |
| **Plugin** | runs FO4Edit to make or update the plugin: the object, its recipe, its menu tab and icon |
| **Package** | checks that every file the mod needs is there and writes the release zip and a mod page text |

Each step checks its own result and prints **PASS** or the reason it failed. The log colours problems red and notes yellow. A failed step stops the build.

- **Redo all textures:** converts every texture again, even ones that are up to date.
- The model step re-imports the .nif it wrote and checks it: size, animations, collisions, furniture markers.
- If you set an **Original model file** (Model section), the .blend is made from it again whenever it changes. Edits you made to that .blend are then replaced.
- The plugin step needs FO4Edit's two clicks (step 7 in [section 3](#3-your-first-object)). A first run with a large load order can take several minutes.

## 6. Where objects go in the workshop menu

### How the game's menu works

The workshop menu is a tree:

- **Menus and submenus** (form lists in FO4Edit) hold other entries: more submenus, or categories. Build menus such as *Furniture* or *Structures* are menus. They can nest as deep as you like.
- **Categories** (keywords) are the last level. They hold the objects. *Furniture > Chairs* is a category. A category can't hold a submenu.

### Choosing a place

In the Plugin section, **Workshop menu** has a **Pick…** button. The picker lists the vanilla and DLC menus, and your mods' menus once you've scanned your load order. **Clear** goes back to the top level of Decorations.

| You pick | Your object ends up | Players need |
|---|---|---|
| nothing | in a tab of its own at the top level of Decorations | F4SE + RobCo Patcher |
| a menu or submenu, e.g. **Furniture** | in a tab of its own inside it: *Furniture > your tab > object* | F4SE + RobCo Patcher |
| a category, e.g. **Furniture > Chairs** | straight in it, with the vanilla chairs; no tab | nothing |
| **Main menu (top level)** | a tab of its own next to Structures, Decorations, Furniture... | F4SE + RobCo Patcher |

Entries with children in the picker are menus. The others are categories.

**Scan my load order** (in the picker) runs FO4Edit to read every menu in your load order, including your other mods' tabs. The picker scans by itself only the first time. After that it opens with the saved list and tells you if your load order has changed; press Scan yourself when a mod's menus are missing. Each build also updates the saved list with what it sees.

### Your tab

- **Tab name:** the name of the tab your objects show in. Empty = the New submenu's name if you set one, otherwise the mod name.
- **Tab icon mesh:** the model shown for the tab in the menu. FO4RGE uses your object's mesh by default.

### New submenus

**New submenu** makes a new submenu inside the Workshop menu you picked:

| New submenu | Tab name | Result (Workshop menu = Furniture) |
|---|---|---|
| `Chairz` | *(empty)* | Furniture > **Chairz** > objects |
| `Chairz` | `Folding` | Furniture > **Chairz** > **Folding** > objects |
| *(empty)* | `Chairz` | Furniture > **Chairz** > objects |
| *(empty)* | *(empty)* | Furniture > *mod name* > objects |

Use a New submenu with a Tab name when you want several tabs grouped together, for example *Furniture > My Mod > Chairs / Tables / Beds*. Other projects can add their tabs to it: give the same New submenu name in a project in the same plugin, or pick the submenu in Workshop menu after a build.

**A top-level menu:** pick **Main menu (top level)** at the top of the picker and give a New submenu name (say `Aircraft`): it sits next to Structures and Decorations, with your tab(s) inside.

**One top-level menu shared by several of your mods (Absorb menus from):** give each mod its own top-level menu with the same name (say `SSGSS Vehicles`), so each works alone. Then pick one mod as the hub and, in its Plugin tab, list the others' plugin files in **Absorb menus from** (e.g. `CommonwealthRIBsDriveable.esp`). Build those first: FO4RGE reads their menu and tabs from your projects' builds (or your Data folder). The hub's release gets `zzz_<plugin>_MenuHub.ini`. When a player has both mods, it moves the other mod's tabs into the hub's menu and takes the other copy off the main menu, so there's one menu. When they have only one, the lines name a plugin that isn't loaded and RobCo Patcher skips them. The `zzz_` name makes RobCo read it after the other mods' inis; that order matters. Adding another mod later means adding it to the list and updating the hub mod.

**A submenu in a category:** a category (e.g. *Furniture > Chairs*) holds objects, not submenus. Pick one with a New submenu set and FO4RGE turns it into a menu of the same name and icon, holding the original category (everything in it stays there, other mods' chairs included) and your submenu: *Furniture > Chairs > Chairs / Chairz*. RobCo Patcher swaps it in while the game runs, so no vanilla or other mod's record is edited. In game it moves to the end of its menu. Projects that put a submenu in the same category share the one menu. Needs RobCo Patcher 2.8 or later. If FO4RGE asks you to pick the category again, it's a place picked with an older FO4RGE: pick it again in the menu picker.

## 7. Object types

Set **Type** for each row in the Objects section.

| Type | What it is | Its own settings |
|---|---|---|
| **static** | scenery: walls, props, decoration | none |
| **container** | stores items | Copy from |
| **furniture** | settlers and the player can sit on it | Seats, Facing, Copy from |
| **bed** | settlers and the player can sleep in it | Seats (sleepers side by side), Facing (pillow end), Copy from |
| **light** | a lamp that lights its surroundings | Powered, Mount, Light colour, Range, Brightness |
| **switch** | a wall power switch | Moving part, Switch angle |
| **door** | opens and closes | see [section 8](#8-doors) |
| **boat** | a boat you can drive, with Fusion Vehicles | Front, Top speed, Mass, Fuel, Followers, Hull top: see [Boats](#boats) |
| **vehicle** | a car or truck you can drive, with Fusion Vehicles | Front, Length, Top speed, Mass, Fuel: see [Vehicles](#vehicles) |

Every object also has a **Name in game**, a **Menu text** (shown when it's selected in the workshop), **Needs perks** (e.g. `LocalLeader01`), **Gives** (e.g. `Defense 2, Water 3`; also Food, Power, Happiness, Beds. A static that gives something is built as a vanilla-style resource object, an activator with the workshop script, because only those count in the settlement) and the plugin's **Recipe cost** (e.g. `c_Steel 10`).

### Furniture and beds

FO4RGE puts the seats or sleeping spots for you, spread evenly along the model. To place them yourself, add empties named **Seat** (chairs) or **Bed** (beds) in Blender. **Facing** is the side people sit facing out of, or the pillow end of a bed; `-Y` is the side you see in Blender's Front view.

### Lights

- **Powered:** on = it lights up near a powered conduit or pylon, like vanilla workshop lights. Off = always on, like a lantern.
- **Mount:** floor, wall or ceiling. Ceiling lights hang from their top.
- **Light colour:** `warm`, `white`, `cool`, `yellow`, `red`, `green`, `blue`, `#ffcc88` or `R, G, B`.
- In the Meshes table, tick **Glow** for the parts that should glow (bulb, tube, lampshade).
- To make a glowing part flash (beacons, warning lights), tick **Blink**. **Blink pattern** is *double* (two quick flashes, like emergency beacons), *flash* (on half the time) or *strobe* (one short flash); **Blink every (s)** is the time from one flash to the next.
- For screens, gauges and signs, also tick **Glow keeps texture**: the part glows in its texture's own colours instead of plain white. Use a low Glow strength, such as 1.5.

### Switches

Wire a switch between a generator and what it powers. The part that flips is found by name (Switch, Toggle, Lever, Handle, Button, Knob or Rocker), or set **Moving part**. **Switch angle** is how far it turns; empty = 30°.

### Containers, furniture, lights, switches and doors: Copy from

These copy their sounds and settings from a vanilla record. Empty = a buildable vanilla one FO4RGE picks; the log names it. Type an EditorID, such as `WorkshopFootlocker01`, to choose your own.

### Skins

The Skins section makes colour variants that share one mesh. Each skin other than the default becomes a Material Swap in the plugin, and each needs its own row in Objects with its **Skin suffix**.

### Boats

A boat is made drivable with **Fusion Vehicles** ([github.com/Bryant-21/b21_vehicles](https://github.com/Bryant-21/b21_vehicles)), which players need installed, with F4SE. FO4RGE does everything that mod's guide asks for:

- **The model:** turned so the bow points forward (+Y) with the origin under the keel; BSX flags 706; a collision that is one convex hull of the hull, on the moving (ANIMSTATIC) layer; four empty `BoatWheel` nodes at the hull's corners; and the driver's seat marker.
- **The plugin:** a furniture record copied from the vanilla chair `NpcChairAirplaneSit01`, as Fusion Vehicles asks, plus its recipe and menu entry as for any object.
- **The catalog:** `Data\F4SE\Plugins\B21_Vehicles\FO4RGE_<plugin>.json`, with the boat's size, draft, speed, sounds and fuel. Your skins become paint jobs you switch in Fusion Vehicles' Customize menu.

Settings:

- **Front:** which way the bow points in your blend. Empty = found by itself: along the longest side, away from a part named Outboard, Motor or Engine. The log says what it found.
- **Top speed (km/h):** empty = 50.
- **Mass (kg):** empty = worked out from the deck's size.
- **Fuel:** coolant (default), oil, fusion_core, or none.
- **Followers:** how many followers (companions, Dogmeat) ride along. Empty = up to 4 on a boat, standing on open deck around the driver; one beside the driver in a vehicle. 0 = none.
- **Hull top (m):** how high the collision goes above the keel. Empty = the top of the hull's widest part (the gunwale, or a RIB's tubes). Consoles, seats and masts above it are left out, as Fusion Vehicles asks.

FO4RGE finds the driver's seat by looking down the middle of the boat, a little behind centre, for a cushion 20 to 60 units (0.3 to 0.85 m) above the deck. The log says what it found. To choose yourself, put an empty named **Seat** (or Helm) on the cushion in your blend. Your own collision object works too: FO4RGE turns it into one convex hull.

**Headlights:** name a part **Headlight**, **Searchlight** or **Spotlight** (the lens glass, not its housing) and it lights up when you switch the headlights on (R in Fusion Vehicles); the beam starts there and shines over the bow. Without one, the beam starts at the bow and nothing on the model lights up. Give the lens a plain material of its own (not a glowing one): Fusion Vehicles makes it glow itself. Like every material, it needs a row in the Materials table; it can use another set's textures (e.g. a pale patch of your fittings texture).

**The beam:** by default it is the vanilla workshop spotlight's, about 15 m. **Beam reach (m)**, **Beam angle** and **Beam brightness** (on boat and vehicle rows) give the vehicle a beam of its own: a copy of that light in your plugin. A longer reach also aims it further out. For a boat's searchlight try reach 50, angle 35, brightness 2. Works for cars too.

Followers ride standing on the deck. FO4RGE looks for open floor at the driver's deck height, inside the hull, with nothing overhead and room to stand, and picks the spots nearest the driver, in pairs, one each side. Dogmeat sits on the deck. To place them yourself, add empties named **PassengerStand** (on the deck, where they stand) or **Passenger** (on a cushion, where they sit); they work for vehicles too. Name several **Passenger_1**, **Passenger_2** and so on; they fill in that order. Each faces the way its empty's Y arrow points (rotate it about Z in Blender), so a follower can sit sideways on a bench with their legs over the side. Sitters also move up or down with your Seat adjust. Put empties under a Passenger empty (parent them to it) to say more about that place: one named **Feet** is where a sitter's feet go (on the ground, or hanging below a door sill so their legs go over the side), and one named **Dog** is where Dogmeat sits if he takes that place.

**Steering wheel and propellers that move:** give the steering wheel's mesh a name with *Wheel*, *Steering* or *Helm* in it, and each propeller's a name with *Prop* or *Screw* in it, and list them in the Meshes table. FO4RGE puts each one in its own node (`SteeringWheel`, `B21Veh_Propeller`, or `B21Veh_PropellerL` and `B21Veh_PropellerR` for twin outboards) and adds them to the catalog. Fusion Vehicles then turns the wheel as you steer, with the driver's hands on the rim, and spins the propellers as you drive. Each part turns about its origin, so in Blender set the origin at the wheel's hub and at each propeller's hub (Object > Set Origin > Origin to 3D Cursor). Without one, FO4RGE uses the middle of the part.

To fine-tune how it handles (turning, thrust, draft), edit the catalog file; its settings are explained in Fusion Vehicles' [vehicle reference](https://github.com/Bryant-21/b21_vehicles/blob/main/docs/CUSTOM_VEHICLES.md). FO4RGE writes it again on every build, so changes you make there are replaced by the next build. (Don't copy it under another name: two catalogs listing the same boat clash.)

### Vehicles

Cars, trucks, buggies and anything else that drives on three or more wheels work the same way as boats, with Fusion Vehicles and F4SE. Pick the type **vehicle**. FO4RGE finds the wheels and turns your model into what Fusion Vehicles' guide asks for:

- **The wheels:** parts named *Wheel*, *Tire*, *Tyre* or *Rim* (objects, or faces with a material so named) are cut out, one wheel per tyre, with anything inside it (hub, bolts) turning with it. All four wheels in one object is fine. Each goes in its own node at its hub: `WheelFL`, `WheelFR`, `WheelRL`, `WheelRR` (front left, front right, rear left, rear right; a middle axle is `WheelM1L`... and twin tyres `WheelRL1`, `WheelRL2`). The front wheels steer; the rear ones hold the handbrake. With nothing named like a wheel, FO4RGE takes the round parts standing on the ground for the tyres.
- **The body:** the origin on the ground under the middle; a collision that is one convex hull of the body above the axles, as Fusion Vehicles asks (the wheels carry it, and nothing low scrapes the ground).
- **The driver:** the steering wheel (a part named *Steering*, else the ring between the axles tilted towards the driver) in its own node, turning as you steer with the driver's hands on it. The driver sits behind it, on the cushion FO4RGE finds there. Put an empty named **Seat** on the cushion to choose yourself. A passenger seat goes beside the driver, and the driver ducks under the roof if there is one.
- **The lamps:** parts named *Headlight* or *Headlamp* light up with the headlights (R in game), and parts named *Taillight* or *Brake light* light up red with the handbrake. The headlight beams start from the headlamps.
- **The catalog:** wheels, suspension, weight, top speed, headlights and the sounds of Fusion Vehicles' sedan. Your skins become paint jobs in Customize.

Settings:

- **Front:** which way the front points in your blend. Empty = found by itself: where parts named Front, Hood, Grille, Windshield or Headlight are, away from Rear, Trunk, Tail or Exhaust; else the side of the middle the steering wheel is on. The log says what it found.
- **Length (m):** how long it is in game. Empty = its size in your blend, taken as metres (most models are made in metres); a model of an odd size becomes 4.5 m, a car's length.
- **Top speed (km/h):** empty = 110.
- **Mass (kg):** empty = worked out from its size (a sedan is about 1800).
- **Fuel:** fusion_core (default, as Fusion Vehicles' cars), coolant, oil, or none.

Not supported yet: motorbikes and bicycles (two wheels in a line lean into turns, which needs the model built round a lean node), tank tracks and turrets.

### Helicopters

Helicopters you fly with Fusion Vehicles' rotor flight, as its Ka-26 and vertibirds. Pick the type **helicopter**. FO4RGE sets up the model the way Fusion Vehicles asks:

- **The rotors:** parts named *Rotor*, *Prop* or *Blade*. The flat one lying down is the main rotor, the one standing up the tail rotor. Each rotor goes in its own node (`RotorMain`, `RotorTail`) at its hub, and Fusion Vehicles spins them. Several parts can make up one rotor (separate blades, the hub).
- **The body:** the origin on the ground under the middle of the body. The collision is one convex hull of the body, without the rotors.
- **Where it stands:** four empty wheel nodes at the corners of its lowest parts (the skids or the wheels), for landing.
- **The seats:** found from the parts named *Seat* and the cockpit's width.
  - Narrow cockpit (seats one behind the other, as attack helicopters): you fly from the back and a follower takes the front gunner's seat. The canopy tells which seat the model has: the other one is where more of the glass is. A seat the model doesn't have is placed 1.2 m away, the back one 0.3 m higher.
  - Wide cockpit: a follower sits on your right.
  - Put empties named **Seat** (you) and **Passenger** (a follower) on the cushions to choose yourself. Once you add Passenger empties, they replace the seats FO4RGE finds, so put one on the co-pilot's cushion too. Their Y arrow is the way each follower faces.
  - A tail rotor always spins about the side-to-side axis.
  - The pilot's hands go on the stick where it actually is at grip height, so a bent or leaning stick is held at its grip.
  - If the pilot sits too far back (clipping the seat back), put an empty named **Seat** on the cushion a little further forward; the other Seat parts stay followers' places.
  - Two guns, one on each side (pods on a plank or stub wings), both fire in turn and stay fixed facing forward, aiming only a few degrees, so the rounds stay clear of the helicopter. The collision stops inboard of them, so their rounds don't start inside it. A single gun near the nose is a turret and turns to where you aim.
- **Health:** how much damage the vehicle takes before it blows up. Empty = FO4RGE's: boats 1000, ground vehicles 900, helicopters 1500 (for comparison, Fusion Vehicles' APC has 3000 and its tank 4000). Works for boats, ground vehicles and helicopters.
- **Seat adjust:** **Seat up**, **Seat right** and **Seat forward (cm)** on the object move the driver's seat (negative = down, left, back), for boats, ground vehicles and helicopters. A helicopter's follower moves up and down with the pilot. Left empty, a helicopter's seats are 13 cm under the cushion FO4RGE finds, so heads clear the canopy, and a plane's 20 cm.
- **The stick:** a part named *Stick* or *Cyclic* at your seat goes in a node that tilts as you fly, with your hands on it. A side stick (beside the seat, as in attack helicopters) gets one hand; the other rests on the collective on the other side.
- **The gun:** parts named *Gun*, *Cannon* or *Turret* (the group nearest the nose; wing pods stay as they are) aim where you aim, and parts named *Barrel* spin while it fires. It fires explosive cannon rounds that burst where they hit (about 1.7 m round, 30 damage each; **Round damage** changes it), about 400 a minute, loading 5mm rounds from your inventory. FO4RGE adds the round and its burst to your plugin, copied from a small vanilla explosion. **Rounds:** `bullets` for the vertibird minigun's plain 5mm instead. **Weapon:** `unlimited` for no ammo, `none` for no gun.
- **Missiles:** a helicopter with missile or rocket pods fires the game's missile launcher from them, as a second weapon: press **Q** in flight to switch between the gun and the missiles. FO4RGE finds the pods from parts named *Missile*, *Rocket*, *Hellfire* or *Pod* (one launcher each side, firing from the front of the part), or, if the pods are part of the body, from empties you name *Missile* (*Missile_L*, *Missile_R*…) at each pod's mouth. They fire straight along the nose (fixed, whatever the gun aims at: point the helicopter at the target), in turn, two per pod per charge, refilling in 12 s, and take Missiles from your inventory. **Missiles:** `unlimited` for no ammo, `none` for no missiles. Pods out to the side are left out of the collision, like side guns, so the missiles don't hit the helicopter. The missiles fly at 6000 units a second, about three times the game's own missile, so a helicopter turning at full speed doesn't fly into its own missile. They also start just ahead of whatever is beside the pods (stub wings, fuselage sides), so a banked turn can't swing the pod's mouth inside the helicopter's collision as they fire.
- **Water:** Fusion Vehicles floods a helicopter only once it's down (landed or floating). In flight, even underwater, it keeps flying; that's the framework's choice, and nothing in the catalog changes it.
- **The catalog:** cruise and boost speeds, climb, sink and turn rates after the Ka-26, the rotors turning slower the more blades the main rotor has (so they don't look still when the frame rate drops), physics scaled to its weight, the vertibird's sounds and a headlight under the nose (or from a part named *Searchlight* or *Spotlight*). Your skins become paint jobs in Customize.

Settings: **Front** (empty = away from the tail: parts named *Tail*, or the tail rotor), **Top speed** (its boost; empty = 100 km/h; it cruises at two thirds of it; faster makes the game stutter as it streams the world in), **Mass** (empty = about 400 kg per metre of length), **Fuel** (coolant by default), **Followers** and the beam settings, as for boats.

Glass: a material whose Alpha is turned down in Blender (no image) comes out as see-through glass (at least 27% opaque) that casts no shadow, so a canopy can be flown through in first person. Keep **Split meshes by material** ticked when you make the project, so the glass is its own part. Glass is any material that blends: one whose Alpha is turned down in Blender, one set to blend in the Materials table (`bgsm = { alpha_blend = "standard", alpha = 0.3 }`), or one whose image alpha the model itself blends. FO4RGE makes it as the game's own glass (the vertibird's canopy): an effect shader with a `.bgem` material next to the `.bgsm`, drawn from both sides with a faint reflection. The game draws blended `.bgsm` glass as nothing at all.

Models made for renders or other games often have hundreds of thousands of faces. **Face budget** (Model section) thins the big parts until the whole model fits, and keeps the small ones whole. Left empty, a model over 300,000 triangles is thinned to 200,000. Set 0 to keep every face.

### Planes

Jets and propeller planes you fly with Fusion Vehicles' plane flight, as its jet and Stingray. Pick the type **plane**. FO4RGE sets up:

- **The nose:** found from the canopy (parts or materials named *Canopy*, *Cockpit*, *HUD*, *Windscreen*, *Nose*, or the glass). **Front** sets it yourself.
- **Landing gear:** parts named *Gear*, *Landing* or *Undercarriage*. The gear itself goes in node `GearDown`, which hides once the gear is up; gear doors (those also named *Door*, *Off*, *Closed*, *Bay* or *Up*) go in `GearDoors`, shown only once the gear is up. Fusion Vehicles raises and lowers it by itself with height and speed. A model with the gear down and the closed doors as separate parts (as most do) works as it is.
- **Where it stands:** a wheel node on each gear leg, found from the gear's lowest points: the front one steers, the back ones brake. A model with fewer than three legs gets four corner nodes instead, as a helicopter.
- **The collision:** one convex hull of the body above the gear, so it rolls on its wheels.
- **The seat:** an empty named **Seat** on the cushion, or found under the canopy on the centreline (the rearmost seat, for a two-seater). No follower seats unless you add **Passenger** empties.
- **Afterburner flames:** from empties named *Nozzle* or *Exhaust* at each nozzle, or found at the back of the body (two side by side, or one in the middle). The game scales a flame the same every way, so for a flat nozzle (as the F-22's) stretch its empty wide in Blender (scale it sideways, flatter than tall): FO4RGE puts up to five smaller flames side by side across it, which reads as one flat exhaust. The automatic guess can land on the tail planes' trailing edges, which reach further back than the engines on most jets; Nozzle empties fix that.
- **Gun on a plane:** an empty named *Gun* (or *Cannon*; *Gun_L*, *Gun_R* for more than one) where the muzzle is: it fires from there, fixed along the nose, with explosive rounds. Missile empties (*Missile_L*, *Missile_R*) under the body fire straight ahead from where they are: put them under a weapons bay so the missiles seem to come out of it. A turning jet slides belly first onto what it fires, so FO4RGE starts them lower, far enough under the body that they pass under it all the way past the nose; with too little room under a low plane they start just in front of the nose instead (the Model log says which).
- **Weapons bay:** parts named *WeaponBay...* (open bay doors, dummy missiles for show) are drawn but kept out of the collision, so open doors hanging under the belly don't make the plane sit on them, and dummy missiles aren't taken for missile pods. Model the doors open: each swings shut about its top edge, flat toward the middle of the belly, as the gear folds up after take-off, and opens again as it comes down to land What's inside the bay (dummy missiles) hides once the gear is up. With **Bay doors** = *missiles* (Objects tab) the doors use Fusion Vehicles' own bomb bay doors instead: FO4RGE saves them shut in the nif, and they open while the missiles are selected (Q) in the air and shut on the gun; the dummy missiles stay visible. Opening for missiles needs a Fusion Vehicles build with the weapon `bay` option (sent to its author); without it the doors simply stay shut, and the missiles still fire.
- **Stick, gun, missiles, headlight, glass, Health, Seat adjust:** as for helicopters.

Settings: **Top speed** (empty = 300 km/h; the game stutters above about 300 as it streams the world in), **Stall speed** (below it the plane can't stay up; empty = 40% of Top speed), **Mass** (empty = about 400 kg per metre of length, at least 1500), **Fuel** (coolant by default). Ailerons, flaps, elevators and rudders don't move yet.

First person: planes fly from the chase view only (V does nothing), as Fusion Vehicles' own jet and Stingray. The game's first-person camera can't roll, so in a bank or a loop the view swings out of the cockpit, whatever the settings. **First person** = `yes` allows it anyway.

Weapons: an aircraft with no gun or pods gets no cannon round or missile records in its plugin.

## 8. Doors

Set **Type** to `door` and choose how it opens in **Opens by**.

| Opens by | Movement |
|---|---|
| **swing** | on hinges |
| **slide** | sideways, like a sliding door |
| **lift** | straight up in one piece |
| **garage** | a sectional garage door: panels roll up, round a curved track and slide back under the ceiling, like the vanilla garage door |
| **animated** | the model's own animation from the .blend |

### What FO4RGE does for you

- **Size:** doors come out at vanilla height whatever Scale says: 2.4 m, or 3.43 m for garage doors (the opening, without the track). Set **Door height** in metres to change it, or `0` to use Scale.
- **Snapping:** single and double doors get the vanilla door's snap point, so they snap into vanilla doorways (1.37 m wide). The log warns you if a door is too wide to fit one. Garage doors place freely.
- **Frame:** parts named Frame, Jamb or Wall stay put, as does a part that goes round all the others. Everything else moves. Name the moving parts in **Moving part** to choose yourself.
- **Double doors:** a door whose two leaves are one mesh is split down the middle when nothing crosses it. **Leaves**: `1` keeps it one door, `2` cuts it in two anyway. With separate parts, list each leaf's parts in Moving part with `;` between leaves: `DoorL, HandleL; DoorR, HandleR`.
- **Sideways models:** a door modelled facing the wrong way is turned to face the front.
- **Collision** moves with the door, so you can walk through it when it's open.
- **Sounds** come from a vanilla door (the garage door's for garage doors).

### Settings

- **Hinge side:** `left` or `right`, seen from Blender's Front view. For slide, the side it slides to. Double doors use each leaf's outer side.
- **Open angle:** how far a swinging door opens; empty = 90°. Negative = opens towards you.
- **Panels** (garage): how many panels the door is cut into by height. Empty = about 0.7 m each. Match it to your model's seams if it has them, or list the panels bottom to top in Moving part: `Panel1; Panel2; Panel3`.
- **Animation frames** (animated): the frames of Open and Close, e.g. `0-60, 150-210`. Empty = the first movement in the .blend is Open and the second is Close; with only one, Close is Open played backwards.

## 9. Several objects in one plugin

**Add to existing plugin** (Plugin section) puts this project's objects into a plugin you already have instead of one of its own. Give it the same **Tab name** as a tab already in that plugin and its objects go in that tab, so you get one tab, not two of the same name. The plugin's own project is the one that puts that tab in the workshop menu, so build it at least once after the others. Press **Pick…** to choose:

- **Your FO4RGE projects:** a plugin another project builds. FO4RGE adds to that project's own copy, so its next build keeps your objects. The picker shows its release name, e.g. `DoorsMerged.esp (built as WoodDoor.esp)`.
- **In your Data folder:** any other plugin. FO4RGE copies it to `projects\plugins` and adds to the copy, never to the file in Data: a mod manager doesn't remove a file changed behind its back, so it would stay in Data after you uninstall the mod and keep loading. Install what you build through your mod manager.

How it works:

1. Before each build, the plugin is backed up to `build\<project>\_work\backups` (the last 10 are kept).
2. FO4Edit adds this project's records. It finds them by EditorID, so rebuilding updates them without duplicates. Other records are left alone.
3. The plugin keeps its name and ESL flag. Plugin file, Plugin to update and ESL-flagged aren't used.
4. It's only saved if the build succeeds.
5. The project gets its own menu ini, e.g. `WoodDoor_Garagedoor.ini`.

Give each project in a shared plugin its own short name, because EditorIDs start with it.

Two separate plugins are often simpler than one shared one. A FOMOD installer can offer "A only", "B only" and "both" by installing one plugin or both, as long as they use different EditorIDs and mesh folders. ESL-flagged plugins take no load-order slot.

### Plugin contents

**Plugin contents…** on the Build tab shows everything in the project's plugin (or any plugin: Browse), by type. Lines marked **!** look wrong:

- records no recipe builds: usually leftovers of an earlier build, e.g. from changing an object's type;
- an EditorID used by two records;
- recipes that build nothing.

Below the list are the plugins in your Data folder that need this one as a master, and what they use from it, e.g. `Switch.esp: puts Switch_Switch in your tab RIB_WorkshopFilter`. If they're on and this plugin is off, the game crashes at the main menu.

Select records and press **Delete selected…** to remove them. FO4Edit opens to do it: press OK, then close it. A backup goes to `build\<project>\_work\backups`. Delete the object's row in your project too, or its next build makes it again. Plugins in the game's Data folder can't be changed here: open your project's own copy.

## 10. Releasing your mod

The Package step writes the zip and `<name> - mod page.txt` (description, plugin, requirements and file list) into the project's `release` folder.

- **Version** (Mod section) is added to the zip's name.
- **Requirements** go on the mod page text. Add F4SE and RobCo Patcher when your objects have a tab of their own.
- **Plugin name in release:** the plugin's name in the zip, e.g. `DoorsMerged`. The menu inis in the zip are changed to match, and the zip is named after it. **Don't rename a plugin by hand**: the menu inis name it, and its tabs disappear.

> **Renaming a plugin breaks saves.** A save remembers every object from a mod by the plugin's file name. If an update ships the plugin under another name (a new Plugin name in release, a new Plugin file, or a rename by hand), the game treats it as a different mod: everything placed from the old one vanishes from the save. Pick the name before the first public release and keep it. FO4RGE warns in the Package step when a release's plugin name differs from the last one.
- **Remove earlier releases** (on by default): deletes earlier zips this project made under another name, so only the current one is left. Older versions under the same name stay, and zips you put in the folder yourself are never removed.

### Merged plugins

When a project is added to a plugin another of your projects builds, its release is the **whole plugin**: the plugin plus the files of every project in it. Packaging any of those projects gives the same complete zip. Build each project at least once before packaging; FO4RGE stops and tells you if one is missing.

## 11. Settings reference

### Mod

| Setting | Meaning |
|---|---|
| Mod name | the release's name |
| Version | added to the zip's name |
| Description | first lines of the mod page text |
| Requirements | one per line, listed on the mod page text |
| Plugin name in release | the plugin's file name in the zip; empty = as built |
| Remove earlier releases | delete this project's earlier zips under another name |

### Model

| Setting | Meaning |
|---|---|
| Blender file | the .blend the .nif is made from |
| Original model file | the .glb/.fbx/... the .blend was made from; when it changes, the .blend is made again |
| Mesh path | under `Data\Meshes`, e.g. `MyMod\thing.nif` |
| Root node name | the nif's root node |
| BSX flags | default `HAVOC \| ARTICULATED`, like vanilla statics |
| Scale | size multiplier; 70 if your model is in metres (70 game units = 1 m) |
| Height offset | game units added to every vertex |
| Collision | `auto` = made from the meshes; or a collision mesh's name; empty = none |
| Simplify auto collision | 1 = full detail, 0.3 = keep 30% of the faces |
| Bob | also makes `<mesh>_bob.nif`, a copy that rocks gently for ever, like a boat moored on the water. Give that Mesh to the objects that should bob; keep the still one for the others |
| Bob height (m), Bob roll (deg), Bob every (s) | how far it rises and falls (default 0.03), how far it rolls (default 1.5; it pitches 2/3 of that), and the seconds for one rise and fall (default 5) |
| Meshes | one row per Blender mesh: object, material slot, part name, material, texture base, shadows, glow, in auto collision |

### Textures

| Setting | Meaning |
|---|---|
| PNG folder | your PNGs, named `<base>_d.png`, `_n.png`, `_s.png` |
| Which PNGs | file pattern, e.g. `rib_*` |
| Folder in Data\Textures | where the DDS files go |
| Take them from the .blend | Blender writes the PNGs from each material's images first |
| Where to look for images | folders searched for images the .blend can't find |
| Largest size | pixels, default 2048 |
| Colour adjust | brightness, saturation and hue per texture; your PNGs aren't changed |

### Materials and Skins

| Setting | Meaning |
|---|---|
| Template folder | a folder under `Data\Materials` whose .bgsm settings are copied; empty = defaults |
| Cast / receive shadows | for every material |
| Material sets | one row per material: alpha blend, alpha, two-sided |
| Skins | suffix, Material Swap EditorID, which sets it changes, own normal/spec maps, Textures from (sets that use another skin's image files, e.g. `rib_fittings=_pw`, so several skins share one set) |

### Plugin

| Setting | Meaning |
|---|---|
| Plugin file | the plugin's file name |
| Add to existing plugin | see [section 9](#9-several-objects-in-one-plugin) |
| Plugin to update | your copy of the plugin |
| ESL-flagged | takes no load order slot |
| Workshop menu | see [section 6](#6-where-objects-go-in-the-workshop-menu) |
| New submenu | a new submenu in the Workshop menu |
| Tab name / keyword / icon / icon mesh | your tab |
| Recipe cost | component EditorID and count |

## 12. Troubleshooting

**The object is the wrong size.** The log prints its size in game. Set **Scale** (or **Width in game** in New project). For doors, use **Door height**.

**Textures are flat grey or missing.** Look at the Textures part of the log: it names each image it used and each one it couldn't find. Add the folder with your images to **Where to look for images**.

**The tab doesn't show in game.** Check that F4SE and RobCo Patcher are installed, and that the plugin hasn't been renamed by hand. Use **Plugin name in release** instead.

**A mod's menus are missing from the picker.** Press **Scan my load order** in the picker.

**FO4Edit seems stuck.** It's waiting for you: press OK in Module Selection, and close it when it says you can.

**The plugin step says the plugin is unchanged.** Usually it was already up to date. If you changed something, check that FO4Edit said *Done saving* when it closed.

**Package says a file is missing.** The step before it failed, or a project in a merged plugin hasn't been built yet. Build it, then package again.

**A door won't snap into a doorway.** Check the log for a warning that it's too wide, and that the door isn't a garage door (those place freely).
