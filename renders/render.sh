#!/usr/bin/env bash
#
# Render the assembled PCB.
#
#   renders/render.sh [kicad|blender|blender-models|all]
#
#   kicad    fast renders with KiCad's built-in raytracer (~25 s per view)
#   blender  photorealistic renders with Blender/Cycles from a GLB export
#   all      both (default)
#
# Environment overrides:
#   WIDTH, HEIGHT    image size (default 2400x1600)
#   VIEWS            Blender views, comma-separated (default iso,top,bottom)
#                    available: iso, iso-back, iso-bottom, top, bottom
#   SAMPLES          Cycles samples (default 128, denoised)
#   BACKGROUND       transparent | white | dark (default transparent)
#   RECOLOR          space-separated PATTERN=#RRGGBB rules to recolor plastic parts of
#                    3D models (Blender only). Default makes the big terminal block
#                    (mkds_5-*) match the dark green of the small connector.
#                    List model names: renders/render.sh blender-models
#   BLENDER_ARGS     extra args for blender_render.py, e.g.
#                    "--save-blend --zoom 1.2 --exposure 0.8 --dof 16"
#   OUT              output directory (default: this folder)

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PCB="$ROOT/kicad/spinvert-boost-4820.kicad_pcb"
OUT="${OUT:-$HERE}"
MODE="${1:-all}"

WIDTH="${WIDTH:-2400}"
HEIGHT="${HEIGHT:-1600}"
VIEWS="${VIEWS:-iso,top,bottom}"
SAMPLES="${SAMPLES:-128}"
BACKGROUND="${BACKGROUND:-transparent}"
RECOLOR="${RECOLOR-mkds_5-*=#176B2A}"

mkdir -p "$OUT"

kicad_render() {
    local name="$1"; shift
    echo "==> KiCad render: $name"
    kicad-cli pcb render -o "$OUT/kicad-$name.png" \
        -w "$WIDTH" -h "$HEIGHT" --quality high --background transparent \
        "$@" "$PCB" | grep -v '^Rendering:' || true
}

render_kicad() {
    kicad_render top    --side top    --zoom 0.95
    kicad_render bottom --side bottom --zoom 0.95
    kicad_render iso    --floor --perspective --rotate '-45,0,45' --zoom 0.7
}

export_glb() {
    if [[ ! -f "$glb" || "$PCB" -nt "$glb" ]]; then
        echo "==> Exporting GLB"
        kicad-cli pcb export glb -f -o "$glb" --subst-models \
            --include-tracks --include-pads --include-zones \
            --include-silkscreen --include-soldermask \
            "$PCB"
    else
        echo "==> GLB up to date, skipping export"
    fi
}

render_blender() {
    export_glb
    local recolor_args=() rule
    for rule in $RECOLOR; do
        recolor_args+=(--recolor "$rule")
    done

    echo "==> Blender render: $VIEWS"
    # shellcheck disable=SC2086
    blender -b --factory-startup -P "$HERE/blender_render.py" -- \
        --glb "$glb" --out-dir "$OUT" --views "$VIEWS" \
        --width "$WIDTH" --height "$HEIGHT" --samples "$SAMPLES" \
        --background "$BACKGROUND" "${recolor_args[@]}" ${BLENDER_ARGS:-}
}

list_models() {
    export_glb
    blender -b --factory-startup -P "$HERE/blender_render.py" -- \
        --glb "$glb" --list-models 2>&1 | sed -n '/^Models:/,$p' | grep -v '^Blender quit'
}

glb="$OUT/board.glb"

case "$MODE" in
    kicad)          render_kicad ;;
    blender)        render_blender ;;
    blender-models) list_models ;;
    all)            render_kicad; render_blender ;;
    *)              sed -n '3,/^$/p' "$0"; exit 1 ;;
esac

echo "Done. Renders in $OUT"
