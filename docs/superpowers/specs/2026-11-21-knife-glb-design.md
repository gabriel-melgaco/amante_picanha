# Knife No. 7 — Blender-authored GLB for the landing page

Date: 2026-11-21
Status: awaiting approval

## Why

`FERRO — Chef’s Knife No. 7.html` is a hand-coded three.js product page (r128,
global `THREE`). Its knife is fake geometry: an extruded 2D outline plus a
bevel, a second extrusion for the handle, three cylinders for pins, and canvas
textures generated at runtime. It reads as a flat cutout.

The user wants the same page, but the knife looking realistic, using
`knife-model.jpg` as the material reference and
`Gemini_Generated_Image_j8auaj8auaj8auaj.jpeg` — an orthographic side/top/bottom
sheet of the same hunter — as the geometry and material reference. The page
copy, layout, scroll story and camera path must not change.

Revision after approval: the user supplied the ortho sheet and said to use it
too. The modelled knife is therefore the hunter in both references, not the
page's chef's knife. Copy stays untouched, so the page will describe a chef's
knife while showing the hunter; flagged to the user, not silently changed.

## What exists

| File | Role |
|---|---|
| `FERRO — Chef’s Knife No. 7.html` | everything: DOM, CSS, three.js scene, procedural knife |
| `knife-model.jpg` | 800×800 product photo: stonewashed blade, burl handle, bone pommel, black leather |
| `Gemini_Generated_Image_j8auaj8auaj8auaj.jpeg` | 2048×2048 ortho sheet: side, top and bottom views of the same hunter |

No mesh, no UVs, no texture maps, no build step, no package manifest.

## Goals

1. Replace the procedural knife with a real Blender-modelled mesh loaded as a
   glTF binary, at the same position, scale and orientation.
2. Materials derived from the references: stonewashed steel (photo), burl
   wood, bone pommel and honeycomb spacer (ortho sheet).
3. Keep the page working if the GLB fails to load (procedural knife stays as
   fallback).
4. Keep the scroll route, camera path, pointer parallax, dust and copy intact.

## Non-goals

- Changing the page copy. The page will still say chef’s knife; the mesh is
  the hunter, per the user’s ortho sheet.
- Photorealism of the leather background.
- Blender rigs, animation, LODs, texture streaming, or a bundler.
- Mobile-specific assets. One GLB for all viewports.

## Anti-goals

- A page that needs a dev server, npm install, or a build step.
- A 20 MB asset or a Draco decoder dependency.
- Shipping something that renders as a grey untextured knife when a texture
  path breaks.

## Approaches considered

1. **Texture-only upgrade in the page** — keep procedural geometry, swap in
   photo crops. Smallest change, but the silhouette stays a cutout.
2. **Rebuild the photo’s hunter in the page** — changes what the page sells.
3. **Blender-authored GLB** *(chosen)* — real volume, real bevels, real UVs,
   baked material maps; reusable for other listings later.

The user chose 3.

## Design

### Assets and scripts

| Path | Purpose |
|---|---|
| `tools/make_textures.py` | system Python + PIL: crop `knife-model.jpg` into texture sources, write PNGs to `assets/tex/` |
| `tools/build_knife.py` | runs in Blender 4.0 headless: builds mesh, assigns materials, UVs, exports GLB |
| `assets/knife-no7.glb` | the shipped asset, textures embedded, target < 4 MB |
| `assets/tex/*.png` | intermediate maps, regenerable |

Both scripts are deterministic and re-runnable. Nothing is edited by hand in
Blender, so a dimension or material change is one line + one command.

Command: `blender -b -P tools/build_knife.py`

### Model

Origin at the guard/heel junction (the point where the page’s `knife` group
already pivots). Blade along +X, edge toward −Z, thickness on Y, in metres.
That mapping is what glTF’s +Y-up conversion turns into edge-down, thickness
on Z, so the page needs no rotation.

- Blade: 210 mm long, 52 mm tall at the heel, 3.0 mm at the spine tapering to
  0.8 mm at 80%, clip point, long shallow belly. Cross-section built from 16
  stations × 12 points, lofted; full flat grind, small convex secondary bevel.
  Jimping: 8 teeth on the spine between 0.78 and 0.94 of the blade length.
- Guard: 12 mm finger guard tab at the heel, dropping below the edge line and
  curving into the handle, integral with the blade.
- Handle: 146 mm, widest 21 × 26 mm, waisted rounded profile with a slight
  palm swell, butt cap rounded. Zones: burl wood 0–0.58, honeycomb spacer
  0.58–0.64, bone pommel 0.64–1.0.
- Pins: one 5 mm mosaic pin through the wood at 0.30 of the handle.
- Budget: under 60k triangles.
- Total length 356 mm; the page scales the whole model to its existing
  5.3 scene units, so the camera path frames it as before.

### Materials

All Principled BSDF, exported as glTF metallic-roughness.

- **Steel**: base `#C9CDD2`, metallic 1.0, roughness from a map built off the
  photo’s blade patch (0.28–0.55), normal from the same patch’s high-frequency
  detail (strength 0.2). The photo is used for roughness and micro-normal only,
  never as the base color — its baked highlights would fight the scene lights.
- **Wood**: albedo crop of the burl handle from the ortho sheet, roughness
  0.45, subtle normal from the grain.
- **Bone**: albedo crop of the pommel, roughness 0.5.
- **Spacer**: albedo crop of the honeycomb band, roughness 0.4.
- **Brass**: base `#B08D57`, metallic 1.0, roughness 0.3, no maps (pin only).

Texture resolution 1024², PNG, JPEG-quality export where the exporter allows.
UVs: `Smart UV Project`, 66°, margin 0.02, applied per mesh part.

### Export

`bpy.ops.export_scene.gltf` with `export_format='GLB'`, +Y up, apply modifiers,
cameras and lights excluded, images embedded, no Draco. Verify by re-importing
the GLB into a clean Blender scene and checking bounds, material count and
image count.

### Page integration

- Add one `<script>` for `GLTFLoader.js` at the same r128 version as
  `three.min.js` (CDN, `examples/js/loaders/`). Non-module, same style as today.
- Build the procedural knife exactly as now, but keep its meshes in a `fallback`
  group. Start it visible.
- `new THREE.GLTFLoader().load('./assets/knife-no7.glb', …)`: on success, add
  the loaded scene to `knife`, hide `fallback`; on error, log and leave the
  fallback visible.
- Scale the GLB so its total length equals the procedural knife’s (5.3 scene
  units), keep `knife.position.x = -0.9`, so the camera path frames it
  identically.
- No changes to `camPath`, `tgtPath`, `rig.rotation`, the float animation,
  dust, fog, DOM or CSS.

### Verification

1. `blender -b -P tools/build_knife.py` exits 0 and writes the GLB.
2. Re-import check prints expected bounds (~0.356 m long) and 5 materials.
3. Blender render sheet via the MCP `look` tool, front/side/close-up, judged
   before the GLB is wired in.
4. Headless Chrome screenshot of the page at the story’s start and at the
   handle chapter; compare against the current page opened the same way.
5. Load once with `assets/knife-no7.glb` renamed, confirm the fallback knife
   still shows and no console error escapes the handler.

## Decisions left to the builder

- Exact station table for the blade loft and handle swell.
- Whether the bolster is a separate object or merged into the blade loft.
- Texture crop coordinates inside `knife-model.jpg`.
- GLB texture encoding (PNG vs JPEG) chosen by size.

## Resolved question

The user supplied an ortho sheet of the hunter and asked to use it, so the
mesh is the hunter in both references. The page copy still describes a chef’s
knife; it is deliberately left untouched (the user said the page stays as it
is). If the copy should follow the model, that is a separate change.
