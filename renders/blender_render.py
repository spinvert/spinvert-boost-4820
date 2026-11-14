"""Photorealistic PCB render with Blender/Cycles from a KiCad GLB export.

Run via render.sh, or directly:
    blender -b -P renders/blender_render.py -- --glb renders/board.glb --out-dir renders

Everything after "--" is parsed by this script (see --help).
"""

import argparse
import colorsys
import fnmatch
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

VIEWS = {
    # name: (flip board, camera elevation [deg], camera azimuth [deg], orthographic)
    "iso": (False, 35, -55, False),
    "iso-back": (False, 35, 125, False),
    "iso-bottom": (True, 35, -55, False),
    "top": (False, 90, 0, True),
    "bottom": (True, 90, 0, True),
}

EXPOSURE = 1.0
MAX_PLASTIC_ALBEDO = 0.6  # linear; real plastics rarely reflect more than that
FRAME_FILL = 0.9  # fraction of the image the board spans (along the tighter axis)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="blender -b -P blender_render.py --")
    p.add_argument("--glb", required=True, help="GLB file exported by kicad-cli")
    p.add_argument("--out-dir", default="renders")
    p.add_argument("--views", default="iso,top,bottom",
                   help=f"comma-separated list of: {', '.join(VIEWS)}")
    p.add_argument("--width", type=int, default=2400)
    p.add_argument("--height", type=int, default=1600)
    p.add_argument("--samples", type=int, default=128,
                   help="Cycles samples (denoised, so 64-128 is usually enough)")
    p.add_argument("--zoom", type=float, default=1.0, help=">1 = closer")
    p.add_argument("--exposure", type=float, default=1.0, help="light intensity multiplier")
    p.add_argument("--margin", type=float, default=0.06,
                   help="top/bottom views: space around the board as fraction of its size; "
                        "the image aspect ratio follows the board (longer side = "
                        "max(width, height))")
    p.add_argument("--keep-aspect", action="store_true",
                   help="top/bottom views: use --width/--height as given instead of "
                        "cropping the image to the board")
    p.add_argument("--no-fade", action="store_true",
                   help="transparent background: don't fade out the shadow towards the "
                        "image border")
    p.add_argument("--dof", type=float, default=0,
                   help="enable depth of field with this f-stop (e.g. 16), perspective views only")
    p.add_argument("--background", choices=["transparent", "white", "dark"],
                   default="transparent",
                   help="transparent = PNG with alpha, shadows kept via shadow catcher")
    p.add_argument("--recolor", action="append", default=[], metavar="PATTERN=#RRGGBB",
                   help="override the color of the plastic (non-metal) parts of all 3D models "
                        "whose mesh name matches the glob PATTERN, e.g. 'mkds_5-2-9*=#176B2A'. "
                        "Can be repeated. Use --list-models to see the names.")
    p.add_argument("--list-models", action="store_true",
                   help="print the mesh names of all imported models and exit")
    p.add_argument("--cpu", action="store_true", help="don't try to use the GPU")
    p.add_argument("--save-blend", action="store_true",
                   help="also save a .blend per view for manual tweaking")
    args = p.parse_args(argv)
    args.views = [v.strip() for v in args.views.split(",") if v.strip()]
    for v in args.views:
        if v not in VIEWS:
            p.error(f"unknown view '{v}'")
    return args


def setup_cycles(scene, args):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.cycles.device = "CPU"
    if not args.cpu:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = backend
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == backend]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == backend
                scene.cycles.device = "GPU"
                print(f"Using GPU backend {backend}: {[d.name for d in gpus]}")
                break
    print(f"Cycles device: {scene.cycles.device}")

    scene.render.resolution_x = args.width
    scene.render.resolution_y = args.height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = args.background == "transparent"
    scene.view_settings.view_transform = "AgX"


def import_board(path):
    bpy.ops.import_scene.gltf(filepath=path)
    root = bpy.data.objects.new("PCB", None)
    bpy.context.scene.collection.objects.link(root)
    for o in list(bpy.context.scene.objects):
        if o is not root and o.parent is None:
            o.parent = root
    return root


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def looks_metallic(r, g, b):
    """Guess from an sRGB color whether a component part is metal (pins, cans, leads)."""
    hi, lo = max(r, g, b), min(r, g, b)
    sat = (hi - lo) / hi if hi > 0 else 0
    if hi > 0.4 and sat < 0.3:  # silver, tin, aluminum
        return True
    hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
    return hi > 0.5 and 25 < hue < 50  # gold plating


def fix_material_colors():
    """Fix up the materials written by KiCad's GLB exporter:

    - Colors are sRGB values, but glTF (and Blender's importer) treats them as linear,
      which makes everything look washed out -> convert to linear.
    - All component materials are exported as Metallic=1, Roughness=1. Rough "metal"
      plastic in saturated colors renders way too bright and gets desaturated to almost
      white by the tone mapper -> turn non-metal-looking parts into plastic and cap
      their albedo at a physically plausible value.
    """
    for mat in bpy.data.materials:
        bsdf = mat.node_tree and mat.node_tree.nodes.get("Principled BSDF")
        if not bsdf or bsdf.inputs["Base Color"].is_linked:
            continue
        r, g, b, a = bsdf.inputs["Base Color"].default_value
        lin = [srgb_to_linear(c) for c in (r, g, b)]

        is_component = (bsdf.inputs["Metallic"].default_value == 1.0
                        and bsdf.inputs["Roughness"].default_value == 1.0)
        if is_component:
            if looks_metallic(r, g, b):
                # brushed rather than polished: polished metal mostly mirrors the
                # (dim) environment and looks dark in a studio setup
                bsdf.inputs["Roughness"].default_value = 0.55
            else:
                bsdf.inputs["Metallic"].default_value = 0.0
                bsdf.inputs["Roughness"].default_value = 0.5
                peak = max(lin)
                if peak > MAX_PLASTIC_ALBEDO:
                    lin = [c * MAX_PLASTIC_ALBEDO / peak for c in lin]

        bsdf.inputs["Base Color"].default_value = (*lin, a)


def parse_hex_color(s):
    s = s.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"invalid color '#{s}', expected #RRGGBB")
    return [srgb_to_linear(int(s[i:i + 2], 16) / 255) for i in (0, 2, 4)]


def recolor_models(rules):
    """Apply --recolor rules. Materials are copied per object so that other models
    sharing the same material are not affected."""
    for rule in rules:
        pattern, _, color = rule.rpartition("=")
        if not pattern:
            sys.exit(f"invalid --recolor '{rule}', expected PATTERN=#RRGGBB")
        rgb = parse_hex_color(color)
        hits = 0
        for o in bpy.context.scene.objects:
            if o.type != "MESH" or not fnmatch.fnmatch(o.data.name, pattern):
                continue
            for slot in o.material_slots:
                bsdf = slot.material and slot.material.node_tree.nodes.get("Principled BSDF")
                if not bsdf or bsdf.inputs["Metallic"].default_value > 0.5:
                    continue  # keep metal parts (pins, screws) as they are
                mat = slot.material.copy()
                slot.link = "OBJECT"  # resets slot.material, so copy before
                slot.material = mat
                bsdf = mat.node_tree.nodes["Principled BSDF"]
                bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
                hits += 1
        print(f"--recolor {rule}: {hits} material(s) changed")
        if not hits:
            print("  WARNING: nothing matched, see --list-models")


def tweak_board_materials():
    """KiCad's GLB materials are a bit flat; make the board layers more realistic."""
    tweaks = {
        # mesh name suffix: {input: value}
        "_soldermask": {"Alpha": 0.93, "Roughness": 0.45},
        "_silkscreen": {"Alpha": 1.0, "Roughness": 0.8},
        "_pad": {"Roughness": 0.25},
        "_copper": {"Roughness": 0.3},
    }
    for o in bpy.context.scene.objects:
        if o.type != "MESH":
            continue
        name = o.data.name.split(".")[0]
        for suffix, values in tweaks.items():
            if not name.endswith(suffix):
                continue
            for slot in o.material_slots:
                bsdf = slot.material and slot.material.node_tree.nodes.get("Principled BSDF")
                if not bsdf:
                    continue
                for key, val in values.items():
                    if key in bsdf.inputs:
                        bsdf.inputs[key].default_value = val


def world_bbox(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def place_board(root, flip):
    """Center board at origin in XY and rest it on z=0 (optionally upside down)."""
    root.location = (0, 0, 0)
    root.rotation_euler = (0, math.pi if flip else 0, 0)
    bpy.context.view_layer.update()
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name != "Floor"]
    lo, hi = world_bbox(meshes)
    root.location = (-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z)
    bpy.context.view_layer.update()
    return world_bbox(meshes)


def make_floor(size, background):
    bpy.ops.mesh.primitive_plane_add(size=size * 40, location=(0, 0, 0))
    floor = bpy.context.active_object
    floor.name = "Floor"
    mat = bpy.data.materials.new("FloorMat")
    if mat.node_tree is None:  # older Blender versions
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    shade = {"white": 0.9, "dark": 0.03, "transparent": 0.8}[background]
    bsdf.inputs["Base Color"].default_value = (shade, shade, shade, 1)
    bsdf.inputs["Roughness"].default_value = 0.6 if background == "dark" else 0.9
    floor.data.materials.append(mat)
    floor.is_shadow_catcher = background == "transparent"
    return floor


def setup_world(background):
    world = bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    shade = {"white": 0.9, "dark": 0.01, "transparent": 0.6}[background]
    bg.inputs["Color"].default_value = (shade, shade, shade, 1)
    bg.inputs["Strength"].default_value = 0.25


def add_area_light(name, pos, target, size, energy):
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "DISK"
    data.size = size
    data.energy = energy
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = pos
    obj.rotation_euler = (target - pos).to_track_quat("-Z", "Y").to_euler()
    return obj


def setup_lights(size):
    """Classic three-point studio setup, scaled to board size (energy ~ distance^2)."""
    t = Vector((0, 0, 0))
    d = size * 2.5
    k = d * d * EXPOSURE * 60  # tuned so the result is neither dark nor blown out
    add_area_light("Key", Vector((-0.8, -1.0, 1.4)) * d, t, size * 1.5, k * 1.0)
    add_area_light("Fill", Vector((1.2, -0.6, 0.9)) * d, t, size * 2.0, k * 0.35)
    add_area_light("Rim", Vector((0.3, 1.3, 1.0)) * d, t, size * 1.0, k * 0.6)
    # no light straight above: it would be mirrored by the glossy solder mask in top views


def board_points():
    """Bounding box corners of all parts (tight enough for framing, cheap to compute)."""
    return [o.matrix_world @ Vector(c) for o in bpy.context.scene.objects
            if o.type == "MESH" and o.name != "Floor" for c in o.bound_box]


def setup_camera(scene, pts, elevation, azimuth, ortho, zoom, dof, crop_margin=None):
    """Place the camera so the projected board fills FRAME_FILL of the image and is
    centered exactly (using lens shift, so the viewing angle is not altered).

    For orthographic views with crop_margin set, the image aspect ratio is adapted to
    the board instead, leaving crop_margin (fraction of the board size) on all sides.
    """
    cam_data = bpy.data.cameras.new("Camera")
    cam = bpy.data.objects.new("Camera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2
    radius = (hi - lo).length / 2
    aspect = scene.render.resolution_x / scene.render.resolution_y
    fill = FRAME_FILL * zoom

    el, az = math.radians(elevation), math.radians(azimuth)
    direction = Vector((math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), math.sin(el)))
    rot = Quaternion((1, 0, 0, 0)) if ortho else (-direction).to_track_quat("-Z", "Y")
    inv_rot = rot.inverted()
    cam.rotation_euler = rot.to_euler()

    cam_data.clip_start = radius * 0.01
    cam_data.clip_end = radius * 100

    # frame size relative to its longer side (sensor_fit AUTO)
    fw, fh = (1.0, 1.0 / aspect) if aspect >= 1 else (aspect, 1.0)

    if ortho:
        cam_data.type = "ORTHO"
        cam.location = center + Vector((0, 0, radius * 4))
        local = [inv_rot @ (p - cam.location) for p in pts]
        u = [q.x for q in local]
        v = [q.y for q in local]
        bw, bh = max(u) - min(u), max(v) - min(v)
        if crop_margin is not None:
            m = crop_margin * max(bw, bh)
            fw_abs, fh_abs = bw + 2 * m, bh + 2 * m
            long_px = max(scene.render.resolution_x, scene.render.resolution_y)
            if fw_abs >= fh_abs:
                scene.render.resolution_x = long_px
                scene.render.resolution_y = round(long_px * fh_abs / fw_abs)
            else:
                scene.render.resolution_y = long_px
                scene.render.resolution_x = round(long_px * fw_abs / fh_abs)
            scale = max(fw_abs, fh_abs)
        else:
            scale = max(bw / fw, bh / fh) / fill
        cam_data.ortho_scale = scale
    else:
        cam_data.lens = 70
        t = math.tan(cam_data.angle / 2)  # half-angle along the longer side
        dist = radius * 3
        for _ in range(6):  # converges quickly, projected size ~ 1/distance
            loc = center + direction * dist
            local = [inv_rot @ (p - loc) for p in pts]
            u = [q.x / -q.z for q in local]
            v = [q.y / -q.z for q in local]
            need = max((max(u) - min(u)) / (2 * t * fw), (max(v) - min(v)) / (2 * t * fh))
            dist *= need / fill
        cam.location = center + direction * dist
        scale = 2 * t
        if dof:  # depth of field, focused on the board center
            cam_data.dof.use_dof = True
            cam_data.dof.focus_distance = dist
            cam_data.dof.aperture_fstop = dof

    # shift is measured in units of the longer frame side
    cam_data.shift_x = (max(u) + min(u)) / 2 / scale
    cam_data.shift_y = (max(v) + min(v)) / 2 / scale
    return cam


def fade_shadow(path, scene, cam, pts):
    """Fade out the alpha (i.e. the shadow on the transparent floor) smoothly between
    the board outline and the image border, so the shadow never gets cut off hard.
    Pixels inside the board's bounding rectangle are not touched."""
    import numpy as np
    from bpy_extras.object_utils import world_to_camera_view

    img = bpy.data.images.load(path)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)  # rows bottom-up, same as camera view coordinates

    ndc = [world_to_camera_view(scene, cam, p) for p in pts]
    x0 = min(c.x for c in ndc) * w
    x1 = max(c.x for c in ndc) * w
    y0 = min(c.y for c in ndc) * h
    y1 = max(c.y for c in ndc) * h
    mx = max(min(x0, w - x1), 1.0)  # available fade distance horizontally
    my = max(min(y0, h - y1), 1.0)  # and vertically

    xs = np.arange(w, dtype=np.float32) + 0.5
    ys = np.arange(h, dtype=np.float32) + 0.5
    dx = np.maximum(np.maximum(x0 - xs, xs - x1), 0) / mx
    dy = np.maximum(np.maximum(y0 - ys, ys - y1), 0) / my
    t = np.clip(np.sqrt(dx[None, :] ** 2 + dy[:, None] ** 2), 0, 1)
    px[:, :, 3] *= 1 - t * t * (3 - 2 * t)  # smoothstep falloff to 0 at the border

    img.pixels.foreach_set(px.ravel())
    img.save()
    bpy.data.images.remove(img)


def main():
    global EXPOSURE
    args = parse_args()
    EXPOSURE = args.exposure
    os.makedirs(args.out_dir, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    setup_cycles(scene, args)
    setup_world(args.background)
    root = import_board(os.path.abspath(args.glb))
    if args.list_models:
        names = sorted({o.data.name.split(".")[0] for o in scene.objects if o.type == "MESH"})
        print("Models:\n  " + "\n  ".join(names))
        return
    fix_material_colors()
    tweak_board_materials()
    recolor_models(args.recolor)

    lo, hi = place_board(root, False)
    size = max((hi - lo).x, (hi - lo).y)
    make_floor(size, args.background)
    setup_lights(size)

    for view in args.views:
        flip, elevation, azimuth, ortho = VIEWS[view]
        place_board(root, flip)
        if scene.camera:
            bpy.data.objects.remove(scene.camera, do_unlink=True)
        scene.render.resolution_x = args.width
        scene.render.resolution_y = args.height
        pts = board_points()
        crop = None if args.keep_aspect else args.margin
        cam = setup_camera(scene, pts, elevation, azimuth, ortho, args.zoom, args.dof, crop)

        out = os.path.abspath(os.path.join(args.out_dir, f"blender-{view}.png"))
        scene.render.filepath = out
        print(f"Rendering view '{view}' ({scene.render.resolution_x}x"
              f"{scene.render.resolution_y}) -> {out}")
        bpy.ops.render.render(write_still=True)
        if args.background == "transparent" and not args.no_fade:
            fade_shadow(out, scene, cam, pts)
        if args.save_blend:
            bpy.ops.wm.save_as_mainfile(filepath=out[:-4] + ".blend")


if __name__ == "__main__":
    main()
