#!/usr/bin/env python3
"""Generate Home Screen icons and the web app manifest from the source art.

Default source: /workspace/pokemon-raffle-watch-notes/icon-source.jpg
(or pass a path). Re-run after replacing the source, then commit docs/icons/
and docs/manifest.webmanifest.
"""
import io, os, struct, sys
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
ICON_DIR = os.path.join(DOCS, "icons")
# Dark purple sampled from the source art's starfield edges.
THEME = "#150927"
THEME_RGB = (21, 9, 39)
DEFAULT_SRC = [
    "/workspace/pokemon-raffle-watch-notes/icon-source.jpg",
    os.path.join(ROOT, "tools", "icon-source.jpg"),
]


def square(im):
    im = im.convert("RGBA")
    if im.size[0] != im.size[1]:
        side = min(im.size)
        left = (im.size[0] - side) // 2
        top = (im.size[1] - side) // 2
        im = im.crop((left, top, left + side, top + side))
    return im


def resize(im, size, pad=0.0):
    """Resize to size×size. pad is the fraction of each side left as theme-color
    margin (maskable icons use ~0.1 so the art stays in the 80% safe zone)."""
    canvas = Image.new("RGBA", (size, size), THEME_RGB + (255,))
    inner = max(1, int(round(size * (1 - 2 * pad))))
    art = square(im).resize((inner, inner), Image.Resampling.LANCZOS)
    off = (size - inner) // 2
    canvas.paste(art, (off, off), art)
    return canvas.convert("RGB")  # opaque — iOS Home Screen icons shouldn't be transparent


def write_ico(path, images):
    """Write a multi-size ICO with embedded PNG payloads (works without relying on Pillow's SAVE registry)."""
    pngs = []
    for im in images:
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        pngs.append(buf.getvalue())
    n = len(pngs)
    offset = 6 + 16 * n
    out = bytearray(struct.pack("<HHH", 0, 1, n))
    for im, data in zip(images, pngs):
        w, h = im.size
        out += struct.pack("<BBBBHHII", w if w < 256 else 0, h if h < 256 else 0, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for data in pngs:
        out += data
    open(path, "wb").write(out)


def write_manifest():
    # Relative paths so this works on GitHub Pages at /pokemon-raffle-watch/.
    text = """{
  "name": "Pokémon Raffle Watch",
  "short_name": "Raffle Watch",
  "description": "Hourly sealed-product and raffle watcher for current Pokémon TCG sets.",
  "start_url": "./",
  "scope": "./",
  "display": "standalone",
  "orientation": "any",
  "theme_color": "%s",
  "background_color": "%s",
  "icons": [
    {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
    {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
    {"src": "icons/icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
  ]
}
""" % (THEME, THEME)
    open(os.path.join(DOCS, "manifest.webmanifest"), "w").write(text)


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else next((p for p in DEFAULT_SRC if os.path.exists(p)), None)
    if not src:
        sys.exit("No source image found. Pass a path or place icon-source.jpg in the notes folder.")
    os.makedirs(ICON_DIR, exist_ok=True)
    im = Image.open(src)
    print("source:", src, im.size, im.mode)
    jobs = {
        "apple-touch-icon.png": (180, 0),
        "favicon-16x16.png": (16, 0),
        "favicon-32x32.png": (32, 0),
        "icon-192.png": (192, 0),
        "icon-512.png": (512, 0),
        "icon-512-maskable.png": (512, 0.10),
    }
    made = {}
    for name, (size, pad) in jobs.items():
        out = resize(im, size, pad)
        path = os.path.join(ICON_DIR, name)
        out.save(path, format="PNG", optimize=True)
        made[name] = out
        print(f"  {name} {out.size} {os.path.getsize(path)} bytes")
    ico = os.path.join(ICON_DIR, "favicon.ico")
    write_ico(ico, [made["favicon-16x16.png"], made["favicon-32x32.png"]])
    print(f"  favicon.ico {os.path.getsize(ico)} bytes")
    write_manifest()
    print("  manifest.webmanifest theme", THEME)


if __name__ == "__main__":
    main()
