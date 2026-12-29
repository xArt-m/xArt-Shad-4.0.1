"""xArt Shad 4.1.1 icon: a luminous conic-gradient chat ring (Shad-style bubble) with an 'X' light-blade spark."""
import math, os, struct, sys
from PIL import Image, ImageDraw, ImageFilter, ImageChops
import numpy as np

S = 2048
CX, CY = S * 0.5, S * 0.47

def grid():
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    return xx, yy

def background():
    xx, yy = grid()
    d = np.sqrt((xx - S*0.5)**2 + (yy - S*0.45)**2) / (S*0.75)
    d = np.clip(d, 0, 1)
    c0, c1 = np.array([16, 26, 62], np.float32), np.array([3, 5, 12], np.float32)
    img = c0[None, None, :] * (1 - d[..., None]) + c1[None, None, :] * d[..., None]
    bg = Image.fromarray(img.astype(np.uint8), "RGB").convert("RGBA")
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse([S*.55, S*.60, S*1.1, S*1.15], fill=(134, 107, 255, 120))
    g.ellipse([-S*.1, -S*.1, S*.45, S*.4], fill=(22, 140, 255, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(S*.12))
    return Image.alpha_composite(bg, glow)

def conic(colors):
    xx, yy = grid()
    ang = (np.arctan2(yy - CY, xx - CX) + math.pi) / (2 * math.pi)   # 0..1
    n = len(colors)
    pos = ang * n
    i0 = np.floor(pos).astype(int) % n
    f = (pos - np.floor(pos))[..., None]
    cols = np.array(colors, np.float32)
    out = cols[i0] * (1 - f) + cols[(i0 + 1) % n] * f
    return Image.fromarray(out.astype(np.uint8), "RGB").convert("RGBA")

def ring_mask(R, T):
    xx, yy = grid()
    r = np.sqrt((xx - CX)**2 + (yy - CY)**2)
    m = ((r <= R) & (r >= R - T)).astype(np.uint8) * 255
    img = Image.fromarray(m, "L")
    d = ImageDraw.Draw(img)
    # speech-bubble tail (open V stroke at the bottom-right)
    a1, a2 = math.radians(50), math.radians(80)
    p1 = (CX + (R - T/2) * math.cos(a1), CY + (R - T/2) * math.sin(a1))
    p2 = (CX + (R - T/2) * math.cos(a2), CY + (R - T/2) * math.sin(a2))
    tip = (CX + R * 1.30 * math.cos(math.radians(62)) + R*0.12, CY + R * 1.30 * math.sin(math.radians(62)))
    # clear the ring where the tail opens, then stroke the tail
    gap = Image.new("L", (S, S), 0)
    gd = ImageDraw.Draw(gap)
    gd.polygon([(CX, CY), (CX + R*1.4*math.cos(a1+0.01), CY + R*1.4*math.sin(a1+0.01)), (CX + R*1.4*math.cos(a2-0.01), CY + R*1.4*math.sin(a2-0.01))], fill=255)
    gap = gap.filter(ImageFilter.GaussianBlur(2))
    img = ImageChops.subtract(img, gap.point(lambda v: 255 if v > 128 else 0))
    d = ImageDraw.Draw(img)
    w = int(T)
    d.line([p1, tip, p2], fill=255, width=w, joint="curve")
    for pt in (p1, tip, p2):
        d.ellipse([pt[0]-w/2, pt[1]-w/2, pt[0]+w/2, pt[1]+w/2], fill=255)
    return img.filter(ImageFilter.GaussianBlur(1.2))

def blade(angle_deg, L, W):
    m = Image.new("L", (S, S), 0)
    a = math.radians(angle_deg)
    dx, dy = math.cos(a), math.sin(a)
    px, py = -dy, dx
    pts = [(CX - dx*L, CY - dy*L), (CX + px*W, CY + py*W), (CX + dx*L, CY + dy*L), (CX - px*W, CY - py*W)]
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m

def foreground():
    R, T = S * 0.285, S * 0.062
    fg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ring = ring_mask(R, T)
    # outer glow
    gl = conic([(85, 223, 255), (22, 140, 255), (134, 107, 255), (255, 110, 220), (134, 107, 255), (22, 140, 255)])
    glow_l = Image.new("RGBA", (S, S), (0, 0, 0, 0)); glow_l.paste(gl, mask=ring.filter(ImageFilter.GaussianBlur(S*.03)))
    glow_l.putalpha(glow_l.getchannel("A").point(lambda v: int(v * .75)))
    fg = Image.alpha_composite(fg, glow_l)
    # glass disc
    xx, yy = grid()
    r = np.sqrt((xx - CX)**2 + (yy - CY)**2)
    disc = Image.fromarray(((r <= R - T*0.6) * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(2))
    dl = Image.new("RGBA", (S, S), (18, 40, 96, 0)); dl.putalpha(disc.point(lambda v: int(v * .55)))
    fg = Image.alpha_composite(fg, dl)
    # ring
    rl = Image.new("RGBA", (S, S), (0, 0, 0, 0)); rl.paste(gl, mask=ring)
    fg = Image.alpha_composite(fg, rl)
    # specular arc on ring (top-left)
    spec = Image.new("L", (S, S), 0)
    ImageDraw.Draw(spec).arc([CX-R+T*.35, CY-R+T*.35, CX+R-T*.35, CY+R-T*.35], 195, 260, fill=235, width=int(T*.22))
    spec = spec.filter(ImageFilter.GaussianBlur(3))
    sw = Image.new("RGBA", (S, S), (255, 255, 255, 0)); sw.putalpha(spec)
    fg = Image.alpha_composite(fg, sw)
    # X light-blades
    for ang in (45, 135):
        bm = blade(ang, R * 0.72, T * 0.70)
        g = Image.new("RGBA", (S, S), (85, 223, 255, 0)); g.putalpha(bm.filter(ImageFilter.GaussianBlur(S*.018)).point(lambda v: min(255, int(v * 1.4))))
        fg = Image.alpha_composite(fg, g)
        bl = Image.new("RGBA", (S, S), (255, 255, 255, 0)); bl.putalpha(bm)
        fg = Image.alpha_composite(fg, bl)
    core = Image.new("L", (S, S), 0)
    ImageDraw.Draw(core).ellipse([CX-T*.7, CY-T*.7, CX+T*.7, CY+T*.7], fill=255)
    cg = Image.new("RGBA", (S, S), (255, 255, 255, 0)); cg.putalpha(core.filter(ImageFilter.GaussianBlur(T*.35)))
    fg = Image.alpha_composite(fg, cg)
    # tiny sparkles
    sp = Image.new("L", (S, S), 0); sd = ImageDraw.Draw(sp)
    for (sx, sy, sr) in ((CX + R*1.05, CY - R*0.95, S*.045), (CX - R*1.12, CY + R*0.55, S*.025)):
        pts = []
        for i in range(8):
            ang = math.pi/4*i - math.pi/2
            rad = sr if i % 2 == 0 else sr*0.22
            pts.append((sx + rad*math.cos(ang), sy + rad*math.sin(ang)))
        sd.polygon(pts, fill=255)
    sg = Image.new("RGBA", (S, S), (180, 240, 255, 0)); sg.putalpha(sp)
    fg = Image.alpha_composite(fg, sg.filter(ImageFilter.GaussianBlur(S*.01)))
    fg = Image.alpha_composite(fg, sg)
    return fg

def save(img, path, size):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    img.resize((size, size), Image.LANCZOS).save(path)


def validate_assets(out):
    """Fail loudly if a generator run produced an incomplete icon set."""
    expected = {
        "icon_master.png": 1024, "logo.png": 512,
        "adaptive_fg.png": 432, "adaptive_bg.png": 432,
    }
    for density, px in {"mdpi": 48, "hdpi": 72, "xhdpi": 96,
                        "xxhdpi": 144, "xxxhdpi": 192}.items():
        for name in ("ic_launcher.png", "ic_launcher_round.png"):
            expected["legacy/mipmap-%s/%s" % (density, name)] = px
    for relative, size in expected.items():
        path = os.path.join(out, relative)
        with open(path, "rb") as f:
            header = f.read(33)
        if header[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("not a PNG: " + relative)
        width, height, _bit, color = struct.unpack(">IIBB", header[16:26])
        if (width, height) != (size, size) or color != 6:
            raise RuntimeError("invalid icon dimensions/alpha: " + relative)
    print("icons ok (%d validated PNGs)" % len(expected))


def main(out):
    bg, fg = background(), foreground()
    full = Image.alpha_composite(bg, fg)
    save(full, f"{out}/icon_master.png", 1024)
    save(full, f"{out}/logo.png", 512)
    scale = 0.80
    fgs = fg.resize((int(S*scale), int(S*scale)), Image.LANCZOS)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0)); o = (S-fgs.width)//2
    canvas.paste(fgs, (o, o), fgs)
    save(canvas, f"{out}/adaptive_fg.png", 432)
    save(bg, f"{out}/adaptive_bg.png", 432)
    sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    sq = Image.alpha_composite(bg, fg)
    for d, px in sizes.items():
        mask = Image.new("L", (S, S), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, S-1, S-1], radius=S*.24, fill=255)
        ic = Image.new("RGBA", (S, S), (0, 0, 0, 0)); ic.paste(sq, mask=mask)
        save(ic, f"{out}/legacy/mipmap-{d}/ic_launcher.png", px)
        rm = Image.new("L", (S, S), 0); ImageDraw.Draw(rm).ellipse([0, 0, S-1, S-1], fill=255)
        rc = Image.new("RGBA", (S, S), (0, 0, 0, 0)); rc.paste(sq, mask=rm)
        save(rc, f"{out}/legacy/mipmap-{d}/ic_launcher_round.png", px)
    validate_assets(out)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "assets/icon")
