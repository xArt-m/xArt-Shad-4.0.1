"""Generates the xArt Shad icon set (original design: Shad-style chat bubble + X.Art monogram)."""
import math, os, sys
from PIL import Image, ImageDraw, ImageFilter, ImageChops
import numpy as np

S = 2048  # supersample canvas

def lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def grad(size, c1, c2, c3=None, angle=135):
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    th = math.radians(angle)
    t = (xx * math.cos(th) + yy * math.sin(th))
    t = (t - t.min()) / (t.max() - t.min())
    out = np.zeros((h, w, 3), np.float32)
    for i in range(3):
        if c3:
            out[..., i] = np.where(t < .5, c1[i] + (c2[i]-c1[i])*t*2, c2[i] + (c3[i]-c2[i])*(t-.5)*2)
        else:
            out[..., i] = c1[i] + (c2[i]-c1[i])*t
    return Image.fromarray(out.astype(np.uint8), "RGB")

def background():
    bg = grad((S, S), (6, 9, 20), (14, 22, 48), (20, 14, 46), 135).convert("RGBA")
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse([S*.05, S*.0, S*.75, S*.7], fill=(22, 140, 255, 110))
    d.ellipse([S*.40, S*.45, S*1.05, S*1.05], fill=(134, 107, 255, 120))
    glow = glow.filter(ImageFilter.GaussianBlur(S*.12))
    return Image.alpha_composite(bg, glow)

def bubble_mask():
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    x0, y0, x1, y1 = S*.20, S*.22, S*.80, S*.70
    d.rounded_rectangle([x0, y0, x1, y1], radius=S*.17, fill=255)
    # tail (bottom-left, like a chat bubble)
    d.polygon([(S*.27, S*.62), (S*.46, S*.66), (S*.25, S*.83)], fill=255)
    return m

def x_mask(width=S*.075):
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    a, b = (S*.375, S*.325), (S*.625, S*.575)
    c, e = (S*.625, S*.325), (S*.375, S*.575)
    for p, q in ((a, b), (c, e)):
        d.line([p, q], fill=255, width=int(width))
        for pt in (p, q):
            d.ellipse([pt[0]-width/2, pt[1]-width/2, pt[0]+width/2, pt[1]+width/2], fill=255)
    return m

def foreground():
    fg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bm = bubble_mask()
    # soft shadow
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sh.paste((0, 0, 0, 150), mask=bm.filter(ImageFilter.GaussianBlur(S*.02)))
    sh = ImageChops.offset(sh, 0, int(S*.018))
    fg = Image.alpha_composite(fg, sh)
    body = grad((S, S), (85, 223, 255), (22, 140, 255), (134, 107, 255), 125).convert("RGBA")
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0)); layer.paste(body, mask=bm)
    fg = Image.alpha_composite(fg, layer)
    # glass highlight (top edge)
    hl = Image.new("L", (S, S), 0)
    hd = ImageDraw.Draw(hl)
    hd.rounded_rectangle([S*.215, S*.235, S*.785, S*.47], radius=S*.15, fill=90)
    hl = ImageChops.multiply(hl, bm)
    white = Image.new("RGBA", (S, S), (255, 255, 255, 0)); white.putalpha(hl)
    fg = Image.alpha_composite(fg, white)
    # inner border
    edge = ImageChops.subtract(bm, bm.filter(ImageFilter.MinFilter(21)))
    ew = Image.new("RGBA", (S, S), (255, 255, 255, 0)); ew.putalpha(edge.point(lambda v: int(v*.55)))
    fg = Image.alpha_composite(fg, ew)
    # X monogram: dark cut-out look with white core
    xm = x_mask()
    xs = Image.new("RGBA", (S, S), (6, 14, 40, 0)); xs.putalpha(xm.filter(ImageFilter.GaussianBlur(S*.012)).point(lambda v: int(v*.5)))
    fg = Image.alpha_composite(fg, ImageChops.offset(xs, 0, int(S*.012)))
    xl = Image.new("RGBA", (S, S), (255, 255, 255, 0)); xl.putalpha(xm)
    fg = Image.alpha_composite(fg, xl)
    # "Art" sparkle (top-right)
    sp = Image.new("L", (S, S), 0); sd = ImageDraw.Draw(sp)
    cx, cy, R, r = S*.77, S*.22, S*.085, S*.022
    pts = []
    for i in range(8):
        ang = math.pi/4*i - math.pi/2
        rad = R if i % 2 == 0 else r
        pts.append((cx + rad*math.cos(ang), cy + rad*math.sin(ang)))
    sd.polygon(pts, fill=255)
    spark = grad((S, S), (85, 223, 255), (255, 255, 255), None, 45).convert("RGBA"); spark.putalpha(sp)
    glow = spark.filter(ImageFilter.GaussianBlur(S*.012))
    fg = Image.alpha_composite(fg, glow); fg = Image.alpha_composite(fg, spark)
    return fg

def save(img, path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.resize((size, size), Image.LANCZOS).save(path)

def main(out):
    bg, fg = background(), foreground()
    full = Image.alpha_composite(bg, fg)
    # tighten: scale foreground a bit for the legacy/full icon
    # master + in-app logo
    save(full, f"{out}/icon_master.png", 1024)
    save(full, f"{out}/logo.png", 512)
    # adaptive layers (108dp canvas; content must live in the central 66dp)
    scale = 0.74
    fgs = fg.resize((int(S*scale), int(S*scale)), Image.LANCZOS)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0)); o = (S-fgs.width)//2
    canvas.paste(fgs, (o, o), fgs)
    save(canvas, f"{out}/adaptive_fg.png", 432)
    save(bg, f"{out}/adaptive_bg.png", 432)
    # legacy launchers
    sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxxhdpi": 192, "xxhdpi": 144}
    for d, px in sizes.items():
        sq = Image.alpha_composite(bg, fg).convert("RGBA")
        mask = Image.new("L", (S, S), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, S-1, S-1], radius=S*.22, fill=255)
        ic = Image.new("RGBA", (S, S), (0, 0, 0, 0)); ic.paste(sq, mask=mask)
        save(ic, f"{out}/legacy/mipmap-{d}/ic_launcher.png", px)
        rm = Image.new("L", (S, S), 0); ImageDraw.Draw(rm).ellipse([0, 0, S-1, S-1], fill=255)
        rc = Image.new("RGBA", (S, S), (0, 0, 0, 0)); rc.paste(sq, mask=rm)
        save(rc, f"{out}/legacy/mipmap-{d}/ic_launcher_round.png", px)
    print("icons ok")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "assets/icon")
