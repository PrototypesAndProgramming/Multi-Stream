"""Generates assets/icon.png and assets/icon.ico (run once; output is committed)."""
from pathlib import Path
from PIL import Image, ImageDraw

S = 1024
out = Path(__file__).resolve().parent.parent / "assets"
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    r = int(109 + (56 - 109) * t); g = int(94 + (189 - 94) * t * 0.35); b = int(248 + (210 - 248) * t)
    gd.line([(0, y), (S, y)], fill=(r, g, b, 255))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
src = (300, 512)
targets = [(760, 290), (760, 512), (760, 734)]
for tx, ty in targets:
    d.line([src, (tx, ty)], fill=(255, 255, 255, 235), width=46)
for tx, ty in targets:
    d.ellipse([tx - 70, ty - 70, tx + 70, ty + 70], fill=(255, 255, 255, 255))
d.ellipse([src[0] - 120, src[1] - 120, src[0] + 120, src[1] + 120], fill=(255, 255, 255, 255))
tri = [(src[0] - 40, src[1] - 62), (src[0] - 40, src[1] + 62), (src[0] + 64, src[1])]
d.polygon(tri, fill=(109, 94, 248, 255))
img.save(out / "icon.png")
img.resize((256, 256), Image.LANCZOS).save(out / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ok")
