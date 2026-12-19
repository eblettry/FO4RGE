# FO4RGE — Fallout 4 Rapid Generation Engine

FO4RGE turns a 3D model into a Fallout 4 object you can build in the workshop or place in the Creation Kit. Give it a `.blend`, `.glb`, `.fbx`, `.obj`, `.dae` or similar model, or a game mesh (`.nif`) you already have, and it makes:

- the **.nif**: scaled, centred, with collision, snap points and animations;
- the **DDS textures**, found in the model even when they're misnamed, with normal maps converted to the game's format;
- the **.bgsm materials**;
- the **plugin** (.esp/.esl): the object, its recipe, workshop menu tab and icon;
- a **release zip** with every file checked and a mod page text.

It drives the tools modders already use: Blender with PyNifly, texconv and FO4Edit.

## Video tutorial

Watch FO4RGE take a model into the game, step by step: **[FO4RGE tutorial on YouTube](https://youtu.be/jJhxJOZAtFQ)**

## Object types

Statics, containers, furniture, beds, lights, power switches and doors: swinging, sliding, lifting, sectional garage doors and doors with their own animation, single or double.

Cars and trucks you can drive with [Fusion Vehicles](https://github.com/Bryant-21/b21_vehicles): FO4RGE finds the wheels and puts each in the node that spins and steers it, cuts the collision at the axles, seats the driver behind the steering wheel with their feet on the floor, and lights the headlamps and tail lamps. An unnamed steering wheel is found by its shape.

Helicopters you can fly with Fusion Vehicles: FO4RGE finds the main and tail rotors and spins them, seats the pilot with their hands on the stick (tandem cockpits put a follower in the gunner's seat), seats followers on Passenger empties, lands flat on the skids and sets up the rotor flight. A nose turret or twin side guns fire explosive rounds, rocket or missile pods fire missiles as a second weapon (Q switches), and glass canopies are see-through like the vertibird's. Planes fly too: FO4RGE finds the landing gear (it folds up by itself in flight), puts a wheel on each leg, seats you under the canopy and lights the afterburners. Health sets how much damage any drivable vehicle takes. A Face budget thins models made for renders or other games.

Boats you can drive with [Fusion Vehicles](https://github.com/Bryant-21/b21_vehicles): FO4RGE makes the model, the furniture record and the vehicle's catalog file. It finds the driver's seat, lets the driver reach the wheel, turns the steering wheel as you steer and spins the propellers as you drive. Skins become paint jobs in Fusion Vehicles' Customize menu.

Workshop menus: your own tab, a New submenu anywhere, a new top-level menu next to Structures and Decorations, or a submenu inside a category (the category becomes a menu holding it), all added by RobCo Patcher without editing vanilla records.

Glowing parts can keep their texture's colours (screens, gauges) and blink (beacons, warning lights). Statics can get a bobbing copy that rocks gently, for boats moored on the water. **Plugin contents** lists everything in a plugin, flags leftovers and duplicates, shows which of your mods depend on it, and deletes records.

Game meshes (`.nif`) keep each shape's own material, decals and logos included; materials that came with the mesh aren't packed into your release.

**Keep your plugin's name.** Saves remember a mod's objects by its plugin's file name, so a renamed plugin breaks saves made with the old one. FO4RGE asks before it releases a plugin under a new name.

## Getting it

Download the latest release, unzip it and start **FO4RGE.exe**. You'll also need Blender with the PyNifly add-on, texconv and FO4Edit. Read **[FO4RGE Guide.md](FO4RGE%20Guide.md)** for setup and every setting.

## Running from source

Needs Python 3.11 or newer with Tk.

- `python forge_gui.py` starts the window.
- `build_exe.bat` builds FO4RGE.exe with PyInstaller.
- `make_release.bat` builds the exe and zips a release without your own projects and settings.

## Licence

GNU General Public License v3.0: see [LICENSE](LICENSE).
