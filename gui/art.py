"""Small scalable icons and the empty downloads tray for the desktop UI."""
from functools import lru_cache

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFilter

BG = ("#F5F6F8", "#101216")
PAPER = ("#FFFFFF", "#1A1D23")
SOFT = ("#F2F4F7", "#272B32")
LINE = ("#E3E6EB", "#323740")
EDGE = ("#D9DDE4", "#454B56")
INK = ("#181B22", "#F4F5F7")
DETAIL = ("#454C59", "#D1D5DD")
MUTED = ("#646D7C", "#A6AFBE")
RED = ("#D91F37", "#FF6375")
ACCENT = "#E3243B"
BLUSH = ("#FFEEF1", "#44252D")
GREEN = ("#137952", "#54D5A6")
WHITE = ("#FFFFFF", "#FFFFFF")


def _glyph(name, color):
    # Icons share a 24-unit grid. Render at 4x to keep diagonal lines smooth at high DPI.
    img = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(img)

    def coords(points):
        return tuple(int(p * 4) for p in points)

    def line(*points):
        draw.line(coords(points), fill=color, width=8, joint="curve")
        for x, y in zip(points[::2], points[1::2]):
            draw.ellipse(coords((x - .85, y - .85, x + .85, y + .85)), fill=color)

    def box(bounds, radius=2):
        draw.rounded_rectangle(coords(bounds), radius * 4, outline=color, width=8)

    def circle(x, y, r, fill=False):
        draw.ellipse(coords((x-r, y-r, x+r, y+r)), fill=color if fill else None, outline=color, width=8)

    if name == "brand":
        draw.rounded_rectangle(coords((0, 3, 23.8, 21)), 21, fill=ACCENT)
        draw.polygon(coords((9.5, 7.4, 17, 12, 9.5, 16.6)), fill="white")
    elif name == "download":
        line(12, 3, 12, 15)
        line(7, 10, 12, 15, 17, 10)
        line(3, 15, 3, 19, 5, 21, 19, 21, 21, 19, 21, 15)
    elif name == "link":
        box((1, 7.5, 14, 16.5), 4.5)
        box((10, 7.5, 23, 16.5), 4.5)
        draw.rectangle(coords((8, 9, 16, 15)), fill=(0, 0, 0, 0))
        line(8, 12, 16, 12)
        img = img.rotate(45, Image.Resampling.BICUBIC)
    elif name == "paste":
        box((4, 4, 20, 22), 3)
        draw.rounded_rectangle(coords((8, 1, 16, 7)), 8, fill=color)
        line(8, 12, 16, 12)
        line(8, 16, 13, 16)
    elif name == "audio":
        line(9, 18, 9, 6, 20, 3, 20, 15)
        circle(6, 18, 3.6, True)
        circle(17, 15, 3.6, True)
    elif name == "video":
        box((2, 5, 16, 19), 3)
        line(16, 10, 22, 6, 22, 18, 16, 14)
    elif name == "folder":
        line(2, 7, 2, 5, 4, 3.5, 9, 3.5, 12, 7, 20, 7, 22, 9, 22, 18, 20, 20, 4, 20, 2, 18, 2, 7)
        line(2, 10, 22, 10)
    elif name == "plus":
        line(5, 12, 19, 12)
        line(12, 5, 12, 19)
    elif name == "close":
        line(6, 6, 18, 18)
        line(6, 18, 18, 6)
    elif name == "settings":
        for y, x in [(5, 8), (12, 16), (19, 10)]:
            line(3, y, x-3, y)
            line(x+3, y, 21, y)
            circle(x, y, 3)
    elif name == "preview":
        line(2, 12, 5, 8, 8, 6, 12, 5, 16, 6, 19, 8, 22, 12, 19, 16, 16, 18, 12, 19, 8, 18, 5, 16, 2, 12)
        circle(12, 12, 3.5)
    elif name == "moon":
        draw.arc(coords((2, 2, 22, 22)), 12, 260, fill=color, width=8)
        draw.arc(coords((8, -2, 26, 16)), 59, 210, fill=color, width=8)
    elif name == "sun":
        circle(12, 12, 5)
        for x, y in [(0, 1), (1, 0), (.7, .7), (.7, -.7)]:
            for k in (-1, 1):
                line(12+8*x*k, 12+8*y*k, 12+11*x*k, 12+11*y*k)
    elif name == "history":
        draw.arc(coords((2, 2, 22, 22)), 140, 560, fill=color, width=8)
        line(2, 4, 2, 10, 8, 10)
        line(12, 7, 12, 12, 15, 14)
    elif name in ("queue", "log"):
        for y in (6, 12, 18):
            line(8, y, 21, y)
            circle(3, y, 1.3, True)
    elif name == "activity":
        line(2, 12, 7, 12, 10, 4, 14, 20, 17, 12, 22, 12)
    elif name == "parallel":
        for y in (7, 17):
            line(3, y, 21, y)
            line(17, y-4, 21, y, 17, y+4)
    elif name == "gauge":
        draw.arc(coords((1, 4, 23, 26)), 160, 380, fill=color, width=8)
        line(12, 15, 17, 10)
        circle(12, 15, 2, True)
    return img


def icon(name, size=18, colors=DETAIL):
    return ctk.CTkImage(_glyph(name, colors[0]), _glyph(name, colors[1]), size=(size, size))


@lru_cache(maxsize=2)
def _tray(dark):
    """Layered media sheets behind a download tray, in each theme's palette."""
    scale = 4
    img = Image.new("RGBA", (208 * scale, 128 * scale))
    draw = ImageDraw.Draw(img)

    def pts(*values):
        return tuple(int(n * scale) for n in values)

    def rect(bounds, radius, fill, edge=None):
        draw.rounded_rectangle(pts(*bounds), radius * scale, fill, edge, scale)

    def tile(x, y, w, h, angle, kind):
        layer = Image.new("RGBA", img.size)
        pen = ImageDraw.Draw(layer)
        pen.rounded_rectangle(pts(x, y, x+w, y+h), 9*scale,
                              "#F13A50" if kind == "play" else PAPER[dark],
                              "#D72139" if kind == "play" else EDGE[dark], scale)
        if kind == "play":
            pen.polygon(pts(x+24, y+10, x+24, y+32, x+42, y+21), fill="white")
        elif kind == "audio":
            layer.alpha_composite(_glyph("audio", "#FC687B"), pts(x+9, y+5))
        else:
            for dy, length in [(9, 23), (16, 17), (23, 21)]:
                pen.rounded_rectangle(pts(x+9, y+dy, x+9+length, y+dy+3), 6, MUTED[dark])
        img.alpha_composite(layer.rotate(angle, Image.Resampling.BICUBIC, center=pts(x+w/2, y+h/2)))

    draw.ellipse(pts(42, 107, 166, 119), fill=(21, 29, 54, 38))
    img = img.filter(ImageFilter.GaussianBlur(4 * scale))
    draw = ImageDraw.Draw(img)
    for x, y, r in [(27, 66, 2), (169, 38, 2), (183, 90, 1.5), (57, 21, 1.6)]:
        draw.ellipse(pts(x-r, y-r, x+r, y+r), fill="#FCA3AB")
    for x, y, s in [(38, 37, 5), (153, 19, 4), (177, 62, 6), (31, 92, 4)]:
        draw.polygon(pts(x-s, y, x-1, y-1, x, y-s, x+1, y-1, x+s, y, x+1, y+1, x, y+s, x-1, y+1), fill="#F77A88")
    rect((53, 54, 155, 103), 10, ("#D9DFE8", "#303743")[dark], EDGE[dark])
    tile(47, 42, 43, 46, 18, "audio")
    tile(121, 40, 43, 46, -17, "text")
    tile(73, 13, 62, 43, -6, "play")
    rect((63, 62, 145, 94), 6, ("#E9EDF3", "#444C59")[dark], EDGE[dark])
    rect((48, 73, 160, 112), 10, ("#F5F7FB", "#3A414F")[dark], EDGE[dark])
    rect((50, 74, 158, 108), 8, ("#FFFFFF", "#424A58")[dark])
    draw.line(pts(104, 81, 104, 100), fill=RED[dark], width=3*scale)
    draw.line(pts(96, 93, 104, 101, 112, 93), fill=RED[dark], width=3*scale, joint="curve")
    return img


def tray_image():
    return ctk.CTkImage(_tray(0), _tray(1), size=(208, 128))
