"""Bake the supplied orthographic references into display meshes and textures.

Run: python3 tools/build_team_knives.py [--check]
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/facas/models"
# Source coordinates are calibrated to the upper, lettered view of each reference.
# id, name, file, blade range, tip, handle outline, badge box, vertical crop
TEAMS = [
    ("cruzeiro", "Cruzeiro", "Cruzeiro.jpeg", (826, 1918), (1918, 405),
     [(125, 355, 355), (145, 345, 465), (210, 360, 545), (350, 349, 512), (520, 344, 510), (680, 353, 485), (755, 365, 465), (826, 370, 460)], (950, 383, 1138, 574), (335, 682)),
    ("corinthians", "Corinthians", "corinthians.jpeg", (855, 1918), (1918, 360),
     [(125, 352, 352), (145, 345, 452), (245, 335, 553), (350, 328, 511), (520, 323, 485), (680, 325, 465), (780, 337, 438), (855, 332, 433)], (1006, 336, 1172, 540), (313, 676)),
    ("palmeiras", "Palmeiras", "palmeiras.jpeg", (117, 1270), (117, 350),
     [(1260, 327, 414), (1340, 318, 420), (1450, 298, 457), (1550, 294, 466), (1680, 297, 473), (1775, 300, 480), (1850, 302, 519), (1890, 304, 506), (1920, 310, 430), (1930, 330, 355)], (942, 341, 1118, 517), (288, 628)),
    ("sao-paulo", "São Paulo", "Sao_Paulo.jpeg", (842, 1900), (1900, 400),
     [(141, 308, 308), (148, 295, 375), (175, 294, 480), (220, 298, 508), (300, 303, 480), (460, 308, 459), (600, 320, 456), (730, 337, 432), (770, 343, 425), (842, 347, 433)], (1007, 362, 1178, 536), (289, 651)),
    ("botafogo", "Botafogo", "botafogo.jpeg", (115, 1265), (115, 381),
     [(1260, 353, 445), (1338, 350, 448), (1460, 335, 477), (1580, 330, 493), (1710, 335, 510), (1800, 341, 535), (1850, 345, 552), (1900, 348, 476), (1932, 355, 403)], (951, 368, 1108, 535), (325, 662)),
    ("flamengo", "Flamengo", "flamengo.jpeg", (127, 1258), (127, 394),
     [(1255, 346, 446), (1335, 343, 449), (1430, 338, 493), (1500, 336, 505), (1610, 335, 491), (1690, 337, 509), (1770, 341, 545), (1810, 345, 561), (1865, 350, 522), (1910, 363, 440), (1923, 390, 417)], (608, 384, 739, 511), (329, 614)),
    ("vitoria", "Vitória", "vitória.jpeg", (112, 1225), (112, 523),
     [(1220, 482, 583), (1300, 480, 586), (1420, 459, 621), (1540, 446, 624), (1660, 443, 617), (1775, 445, 636), (1840, 442, 652), (1880, 442, 631), (1920, 439, 530), (1932, 441, 470)], (872, 497, 1050, 699), (435, 797)),
]


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, name, filename, (start, end), tip, handle, badge, (top, bottom) in TEAMS:
        source = Image.open(ROOT / "assets/facas" / filename).convert("RGB")
        # Opening removes the reference grid and measurement lines before tracing steel.
        mask = source.point(lambda v: 255 if v > 100 else 0).convert("L")
        mask = mask.point(lambda v: 255 if v > 240 else 0)
        mask = mask.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
        pixels = mask.load()
        blade = []
        xs = sorted(set([start, end, *range(start + 8, end, 8)]))
        for x in xs:
            ys = [y for y in range(top, bottom) if pixels[x, y]]
            if not ys:
                continue
            hi, lo = min(ys) + 1, max(ys) - 1
            if lo <= hi:
                continue
            width = 17 * min(1, abs(x - tip[0]) / 170)
            blade.append([x, hi, x, lo, round(width, 2)])
        point = [tip[0], tip[1], tip[0], tip[1], 0]
        blade.insert(0, point) if tip[0] == start else blade.append(point)
        grip = [[x, hi, x, lo, round(min(80, (lo - hi) * .36), 2)] for x, hi, lo in handle]
        # Close the pommel, retaining full thickness where the grip meets the blade.
        grip[0 if tip[0] == end else -1][4] = 0
        crop = (100, top - 4, 1940, bottom + 4)
        texture = source.crop(crop)
        texture.save(OUT / f"{key}.webp", quality=92)
        source.crop(badge).resize((96, 112), Image.Resampling.LANCZOS).save(OUT / f"{key}-badge.webp", quality=90)
        model = dict(name=name, blade=blade, handle=grip, tip=tip,
                     originY=(top + bottom) / 2, uvBox=[crop[0], crop[1], texture.width, texture.height])
        (OUT / f"{key}.json").write_text(json.dumps(model, separators=(",", ":")) + "\n")
    check()


def check():
    for key, *_ in TEAMS:
        model = json.loads((OUT / f"{key}.json").read_text())
        assert len(model["blade"]) > 80, f"Incomplete blade: {key}"
        for part in ("blade", "handle"):
            sections = model[part]
            assert all(s[1] <= s[3] and s[4] >= 0 for s in sections), key
            assert all(a[0] <= b[0] for a, b in zip(sections, sections[1:])), key
            assert all(model["uvBox"][1] <= s[1] <= s[3] <= model["uvBox"][1] + model["uvBox"][3] for s in sections), key
        with Image.open(OUT / f"{key}.webp") as im:
            assert list(im.size) == model["uvBox"][2:], key
        with Image.open(OUT / f"{key}-badge.webp") as im:
            assert im.size == (96, 112), key
    print(f"Validated {len(TEAMS)} knife profiles, textures and badges.")


if __name__ == "__main__":
    check() if "--check" in sys.argv else build()
