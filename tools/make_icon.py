# -*- coding: utf-8 -*-
"""生成应用图标 assets/icon.ico 与 assets/icon.png（需要 Pillow）。"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets")
os.makedirs(OUT, exist_ok=True)

S = 1024
TOP = (255, 228, 148)
BOTTOM = (229, 158, 40)


def lerp(a, b, t):
    return int(round(a + (b - a) * t))


img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
# 竖向金色渐变
grad = Image.new("RGBA", (S, S))
gp = grad.load()
for y in range(S):
    t = y / (S - 1)
    c = (lerp(TOP[0], BOTTOM[0], t), lerp(TOP[1], BOTTOM[1], t), lerp(TOP[2], BOTTOM[2], t), 255)
    for x in range(S):
        gp[x, y] = c

pad = int(S * 0.035)
radius = int(S * 0.24)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([pad, pad, S - pad, S - pad], radius=radius, fill=255)
img.paste(grad, (0, 0), mask)

d = ImageDraw.Draw(img)
# 顶部柔和反光
hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(hl).rounded_rectangle([pad + int(S * 0.03), pad + int(S * 0.025), S - pad - int(S * 0.03), int(S * 0.46)],
                                    radius=int(S * 0.21), fill=(255, 255, 255, 34))
hl_mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(hl_mask).rounded_rectangle([pad, pad, S - pad, S - pad], radius=radius, fill=255)
img.paste(Image.alpha_composite(img, hl), (0, 0), hl_mask)

d = ImageDraw.Draw(img)
# 琴键
ix = int(S * 0.17)
iy = int(S * 0.245)
iw = int(S * 0.66)
ih = int(S * 0.51)
n = 5
gap = int(S * 0.022)
kw = iw / n
for i in range(n):
    x0 = ix + i * kw + gap / 2.0
    x1 = ix + (i + 1) * kw - gap / 2.0
    d.rounded_rectangle([x0, iy, x1, iy + ih], radius=int(S * 0.052), fill=(255, 249, 236, 255))
# 黑键
for frac in (1, 2, 4):
    cx = ix + frac * kw
    bw = kw * 0.52
    d.rounded_rectangle([cx - bw / 2.0, iy - int(S * 0.012), cx + bw / 2.0, iy + ih * 0.56],
                        radius=int(S * 0.038), fill=(27, 19, 6, 255))

# 高光描边
d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=radius, outline=(255, 245, 214, 235), width=int(S * 0.012))

icon_path = os.path.join(OUT, "icon.ico")
img.save(icon_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
img.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "icon.png"))
print("saved", icon_path, os.path.getsize(icon_path), "bytes")
