"""Build the knife's texture maps from the two reference images.

Run:  python3 tools/make_textures.py          # writes assets/tex/*.png
      python3 tools/make_textures.py --check  # validates the outputs
"""
import math
import os
import sys

from PIL import Image, ImageChops, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHOTO = os.path.join(ROOT, "knife-model.jpg")
ORTHO = os.path.join(ROOT, "Gemini_Generated_Image_j8auaj8auaj8auaj.jpeg")
OUT = os.path.join(ROOT, "assets", "tex")

STEEL_BOX = (360, 450, 650, 550)     # flat blade face, no logo, no edge
WOOD_BOX = (1250, 360, 1450, 480)    # burl, clear of the pin
SPACER_BOX = (1503, 350, 1563, 480)  # honeycomb band, inside its liners
BONE_BOX = (1600, 340, 1760, 470)    # pommel, clear of the dark bark

SIZES = {
    "steel_rough": (1024, 1024),
    "steel_normal": (512, 512),
    "wood_albedo": (1024, 1024),
    "wood_normal": (512, 512),
    "bone_albedo": (512, 512),
    "spacer_albedo": (256, 256),
}


def crop(path, box, size):
    return Image.open(path).convert("RGB").crop(box).resize(size, Image.LANCZOS)


def height(im):
    g = im.convert("L")
    return ImageChops.subtract(
        g, g.filter(ImageFilter.GaussianBlur(2.5)), scale=1.0, offset=128
    )


def normal_map(im, strength):
    """Tangent-space normal from a signed high-pass, +Y up (Blender/glTF)."""
    hp = height(im)
    w, h = hp.size
    src = hp.load()
    out = Image.new("RGB", (w, h))
    dst = out.load()
    for y in range(h):
        y0, y1 = max(y - 1, 0), min(y + 1, h - 1)
        for x in range(w):
            x0, x1 = max(x - 1, 0), min(x + 1, w - 1)
            dx = (src[x1, y] - src[x0, y]) / 255.0 * strength
            dy = (src[x, y1] - src[x, y0]) / 255.0 * strength
            inv = 1.0 / math.sqrt(dx * dx + dy * dy + 1.0)
            dst[x, y] = (
                int(((-dx * inv) * 0.5 + 0.5) * 255),
                int(((-dy * inv) * 0.5 + 0.5) * 255),
                int((inv * 0.5 + 0.5) * 255),
            )
    return out


def build():
    os.makedirs(OUT, exist_ok=True)
    steel = crop(ORTHO, STEEL_BOX, (1024, 1024))
    rough = steel.convert("L")
    rough = rough.point(lambda v: int(71 + v / 255 * 69))  # 0.28..0.55
    maps = {
        "steel_rough": rough.convert("RGB"),
        "steel_normal": normal_map(crop(ORTHO, STEEL_BOX, (512, 512)), 1.4),
        "wood_albedo": crop(ORTHO, WOOD_BOX, (1024, 1024)),
        "wood_normal": normal_map(crop(ORTHO, WOOD_BOX, (512, 512)), 1.1),
        "bone_albedo": crop(ORTHO, BONE_BOX, (512, 512)),
        "spacer_albedo": crop(ORTHO, SPACER_BOX, (256, 256)),
    }
    for name, im in maps.items():
        path = os.path.join(OUT, name + ".png")
        im.save(path)
        print(path)


def check():
    ok = True
    for name, size in SIZES.items():
        path = os.path.join(OUT, name + ".png")
        try:
            im = Image.open(path).convert("RGB")
        except OSError as e:
            print(f"missing: {name} ({e})")
            ok = False
            continue
        mean = sum(im.convert("L").getdata()) / (im.width * im.height)
        low = 8 if name == "spacer_albedo" else 30
        if im.size != size or not (low <= mean <= 235):
            print(f"bad: {name} size={im.size} mean={mean:.1f}")
            ok = False
    print("check ok" if ok else "check failed")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(check())
    build()
