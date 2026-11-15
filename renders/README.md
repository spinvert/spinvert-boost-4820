# 3D renderings

The script [render.sh](render.sh) creates renderings of the assembled PCB in this folder. It requires KiCad 10 (`kicad-cli`) and, for the photorealistic variant, Blender.

```sh
renders/render.sh                  # both variants (default)
renders/render.sh kicad            # fast renders with KiCad's built-in raytracer
renders/render.sh blender          # photorealistic renders with Blender/Cycles
renders/render.sh blender-models   # list 3D model names (for RECOLOR)
```

The script can be called from any directory. The render outputs are not tracked by git (see [.gitignore](.gitignore)).

## Blender variant

The board is exported as GLB (`board.glb`, only re-exported if the PCB has changed) and rendered with studio lighting via [blender_render.py](blender_render.py). The script also fixes the materials exported by KiCad (sRGB colors, all components exported as metal) and frames the camera on the board automatically.

Settings can be changed with environment variables:

| Variable          | Default            | Description                                                             |
| ----------------- | ------------------ | ----------------------------------------------------------------------- |
| `WIDTH`, `HEIGHT` | `2400`, `1600`     | Image size in pixels                                                    |
| `VIEWS`           | `iso,top,bottom`   | Blender views: `iso`, `iso-back`, `iso-bottom`, `top`, `bottom`         |
| `SAMPLES`         | `128`              | Cycles samples (denoised, 32-64 is enough for previews)                 |
| `BACKGROUND`      | `transparent`      | `transparent` (PNG with shadow), `white` or `dark`                      |
| `RECOLOR`         | `mkds_5-*=#176B2A` | Override colors of plastic parts: `PATTERN=#RRGGBB`, space-separated    |
| `BLENDER_ARGS`    |                    | Extra arguments, e.g. `--zoom 1.2 --exposure 0.9 --dof 16 --save-blend` |
| `OUT`             | this folder        | Output directory                                                        |

The `top` and `bottom` views are cropped to the board with a small margin (`--margin 0.06`, use `--keep-aspect` to use the given image size instead). With a transparent background, the shadow is faded out towards the image border so it doesn't end in a hard edge (`--no-fade` to disable).

Run `blender -b -P renders/blender_render.py -- --help` for all options of the Blender script.

Example for a quick preview:

```sh
WIDTH=1200 HEIGHT=800 SAMPLES=32 VIEWS=iso renders/render.sh blender
```

Rendering with Cycles is slow on a CPU (several minutes per view at full resolution). A supported GPU (NVIDIA, AMD RX 5000+ or Intel Arc) is used automatically if available.

## Images for the web

The full-resolution renders are quite large. A scaled-down WebP version with transparency (approx. 100 kB) can be created with ImageMagick:

```sh
magick renders/blender-top.png -filter Lanczos -resize 800x -quality 88 \
  -define webp:alpha-quality=100 -define webp:method=6 images/spinvert-boost-4820-top.webp
```
