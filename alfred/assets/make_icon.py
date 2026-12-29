"""Draws the workflow's icons (512x512, Pillow needed):
  workflow/icon.png  a terminal window with a prompt and a chat bubble (the workflow's own icon)
  workflow/new.png   the same window with a green plus: rows that start a chat
  workflow/find.png  the same window with a blue magnifier: rows for chats you already have
The window has its own dark background, so all three read on light and dark Alfred themes."""
import os
from PIL import Image, ImageDraw, ImageFilter

S = 4 * 512  # draw large, scale down for smooth edges
u = S / 512
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow")


def box(x0, y0, x1, y1):
    return [x0 * u, y0 * u, x1 * u, y1 * u]


def window(bubble=True):
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # shadow
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(box(40, 58, 472, 470), radius=88 * u, fill=(0, 0, 0, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14 * u)))
    # window
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box(36, 44, 476, 460), radius=86 * u, fill=255)
    body = Image.new("RGBA", (S, S), (28, 31, 40, 255))
    ImageDraw.Draw(body).rectangle(box(0, 0, 512, 140), fill=(44, 48, 60, 255))
    img.paste(body, (0, 0), mask)
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        d.ellipse(box(84 + i * 46, 78, 110 + i * 46, 104), fill=c + (255,))
    # tabs on the left (a sidebar of chats)
    for i, a in enumerate([255, 150, 150]):
        d.rounded_rectangle(box(70, 172 + i * 58, 166, 206 + i * 58), radius=12 * u, fill=(120, 132, 160, a // 2 if i else 200))
    # prompt chevron and cursor
    d.line([(200 * u, 190 * u), (246 * u, 226 * u), (200 * u, 262 * u)], fill=(120, 220, 160, 255), width=int(26 * u), joint="curve")
    d.rounded_rectangle(box(270, 240, 350, 264), radius=10 * u, fill=(120, 220, 160, 255))
    if bubble:
        d.rounded_rectangle(box(236, 300, 452, 420), radius=40 * u, fill=(108, 140, 255, 255))
        d.polygon([(280 * u, 412 * u), (262 * u, 452 * u), (320 * u, 416 * u)], fill=(108, 140, 255, 255))
        for i in range(3):
            d.ellipse(box(286 + i * 50, 346, 314 + i * 50, 374), fill=(255, 255, 255, 255))
    return img


def badge(img, kind):
    """A big round badge at the bottom right, different in colour and shape so it reads at 32 px."""
    d = ImageDraw.Draw(img)
    cx, cy, r = 358, 352, 128
    d.ellipse(box(cx - r - 14, cy - r - 14, cx + r + 14, cy + r + 14), fill=(255, 255, 255, 255))  # ring
    if kind == "new":
        d.ellipse(box(cx - r, cy - r, cx + r, cy + r), fill=(48, 186, 84, 255))
        w, a = 30, 66
        d.rounded_rectangle(box(cx - a, cy - w / 2, cx + a, cy + w / 2), radius=w / 2 * u, fill=(255, 255, 255, 255))
        d.rounded_rectangle(box(cx - w / 2, cy - a, cx + w / 2, cy + a), radius=w / 2 * u, fill=(255, 255, 255, 255))
    else:
        d.ellipse(box(cx - r, cy - r, cx + r, cy + r), fill=(10, 122, 255, 255))
        lx, ly, lr, w = cx - 18, cy - 18, 46, 26
        d.ellipse(box(lx - lr, ly - lr, lx + lr, ly + lr), outline=(255, 255, 255, 255), width=int(w * u))
        d.line([((lx + 34) * u, (ly + 34) * u), ((lx + 80) * u, (ly + 80) * u)], fill=(255, 255, 255, 255), width=int(w * u))
        d.ellipse(box(lx + 80 - w / 2, ly + 80 - w / 2, lx + 80 + w / 2, ly + 80 + w / 2), fill=(255, 255, 255, 255))
    return img


def save(img, name):
    path = os.path.join(OUT, name)
    img.resize((512, 512), Image.LANCZOS).save(path)
    print(path)


if __name__ == "__main__":
    save(window(), "icon.png")
    save(badge(window(bubble=False), "new"), "new.png")
    save(badge(window(bubble=False), "find"), "find.png")
