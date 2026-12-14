#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot's first sourdough.

Pure-stdlib procedural illustration. Renders at 2x supersampling with
scanline span fills, downsamples to 1024x1024, writes a PNG with a
hand-rolled encoder (zlib + struct). No third-party libraries.
"""
import math
import os
import random
import struct
import zlib

S = 2                 # supersampling factor
DW = 1024             # design width/height
W = DW * S            # render width/height


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def shade(c, f):
    return tuple(max(0, min(255, int(round(v * f)))) for v in c)


_tables = {}


def blend_tables(color, alpha):
    key = (color, alpha)
    tab = _tables.get(key)
    if tab is None:
        a = alpha / 255.0
        tab = tuple(
            bytes(int(round(d * (1 - a) + color[ch] * a)) for d in range(256))
            for ch in range(3)
        )
        _tables[key] = tab
    return tab


class Img:
    def __init__(self):
        self.buf = bytearray(W * W * 3)

    # ---- low level spans (render-pixel coordinates) ----
    def span(self, y, x0, x1, color, alpha=255):
        if y < 0 or y >= W:
            return
        x0 = max(0, int(x0))
        x1 = min(W - 1, int(x1))
        if x1 < x0:
            return
        off = (y * W + x0) * 3
        n = (x1 - x0 + 1) * 3
        if alpha >= 255:
            self.buf[off:off + n] = bytes(color) * (x1 - x0 + 1)
        elif alpha > 0:
            seg = bytes(self.buf[off:off + n])
            tr, tg, tb = blend_tables(color, alpha)
            out = bytearray(n)
            out[0::3] = seg[0::3].translate(tr)
            out[1::3] = seg[1::3].translate(tg)
            out[2::3] = seg[2::3].translate(tb)
            self.buf[off:off + n] = out

    def _fill_spans(self, spans, color=None, alpha=255, grad=None, clip=None):
        if grad is not None:
            ys = sorted(spans)
            ytop, ybot = ys[0], ys[-1]
            span_h = max(1, ybot - ytop)
        for y, (x0, x1) in spans.items():
            if clip is not None:
                c = clip.get(y)
                if c is None:
                    continue
                x0 = max(x0, c[0])
                x1 = min(x1, c[1])
                if x1 < x0:
                    continue
            col = color
            if grad is not None:
                col = lerp(grad[0], grad[1], (y - ytop) / span_h)
            self.span(y, x0, x1, col, alpha)

    # ---- span generators (design coordinates in, render spans out) ----
    def ellipse_spans(self, cx, cy, rx, ry):
        spans = {}
        y0 = int((cy - ry) * S)
        y1 = int((cy + ry) * S)
        for y in range(y0, y1 + 1):
            dy = ((y + 0.5) / S - cy) / ry
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            spans[y] = (int((cx - dx) * S), int((cx + dx) * S))
        return spans

    def poly_spans(self, pts):
        spans = {}
        ys = [p[1] for p in pts]
        y0 = int(min(ys) * S)
        y1 = int(max(ys) * S)
        n = len(pts)
        for y in range(y0, y1 + 1):
            yy = (y + 0.5) / S
            xs = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= yy < y_b) or (y_b <= yy < y_a):
                    xs.append(x_a + (yy - y_a) * (x_b - x_a) / (y_b - y_a))
            if len(xs) >= 2:
                spans[y] = (int(min(xs) * S), int(max(xs) * S))
        return spans

    def rrect_spans(self, x, y, w, h, r):
        spans = {}
        y0 = int(y * S)
        y1 = int((y + h) * S)
        for yy in range(y0, y1 + 1):
            py = (yy + 0.5) / S
            if py < y + r:
                dy = (y + r - py) / r
                inset = r - r * math.sqrt(max(0.0, 1 - dy * dy))
            elif py > y + h - r:
                dy = (py - (y + h - r)) / r
                inset = r - r * math.sqrt(max(0.0, 1 - dy * dy))
            else:
                inset = 0
            spans[yy] = (int((x + inset) * S), int((x + w - inset) * S))
        return spans

    # ---- shape drawing ----
    def ellipse(self, cx, cy, rx, ry, color=None, alpha=255, grad=None, clip=None):
        self._fill_spans(self.ellipse_spans(cx, cy, rx, ry), color, alpha, grad, clip)

    def circle(self, cx, cy, r, color=None, alpha=255, grad=None, clip=None):
        self.ellipse(cx, cy, r, r, color, alpha, grad, clip)

    def poly(self, pts, color=None, alpha=255, grad=None, clip=None):
        self._fill_spans(self.poly_spans(pts), color, alpha, grad, clip)

    def rrect(self, x, y, w, h, r, color=None, alpha=255, grad=None, clip=None):
        self._fill_spans(self.rrect_spans(x, y, w, h, r), color, alpha, grad, clip)

    def rect(self, x, y, w, h, color=None, alpha=255, grad=None):
        self.rrect(x, y, w, h, 0.1, color, alpha, grad)

    def capsule(self, p1, p2, r1, r2, color, alpha=255):
        dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        steps = max(2, int(dist / 3))
        for i in range(steps + 1):
            t = i / steps
            self.circle(p1[0] + (p2[0] - p1[0]) * t,
                        p1[1] + (p2[1] - p1[1]) * t,
                        r1 + (r2 - r1) * t, color, alpha)

    def stroke(self, pts, r, color, alpha=255, taper=False):
        # polyline through pts with round joints; optional taper at both ends
        total = 0.0
        segs = []
        for i in range(len(pts) - 1):
            d = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            segs.append(d)
            total += d
        done = 0.0
        for i, d in enumerate(segs):
            steps = max(1, int(d / 2.5))
            for j in range(steps + 1):
                t = j / steps
                frac = (done + d * t) / total if total else 0
                rr = r
                if taper:
                    rr = r * (0.25 + 0.75 * math.sin(math.pi * min(1.0, max(0.0, frac))) ** 0.6)
                self.circle(pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t,
                            pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t,
                            max(0.8, rr), color, alpha)
            done += d

    def outlined_ellipse(self, cx, cy, rx, ry, outline, ow=5, **kw):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        self.ellipse(cx, cy, rx, ry, **kw)


def bez(p0, p1, p2, p3, n=40):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((
            u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
        ))
    return pts


def arc_pts(cx, cy, rx, ry, a0, a1, n=36):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n),
             cy + ry * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def expand(pts, cx, cy, d):
    out = []
    for x, y in pts:
        vx, vy = x - cx, y - cy
        m = math.hypot(vx, vy) or 1
        out.append((x + vx / m * d, y + vy / m * d))
    return out


def rot(pts, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]


# palette
INK = (74, 44, 34)          # warm brown outline
WALL_TOP = (253, 231, 199)
WALL_BOT = (246, 205, 160)
CREAM = (255, 248, 232)
TEAL = (64, 166, 154)
TEAL_D = (38, 118, 110)
TEAL_L = (140, 216, 200)
TERRA = (214, 96, 66)
TERRA_D = (172, 68, 46)
GOLD = (250, 196, 92)
WOOD = (176, 118, 72)
WOOD_D = (138, 86, 50)
WOOD_L = (205, 152, 98)


def draw_background(im, rng):
    # wall gradient
    for y in range(W):
        t = y / W
        im.span(y, 0, W - 1, lerp(WALL_TOP, WALL_BOT, t ** 1.2))
    # warm glow behind the hero (alpha layers blend over the wall gradient)
    for i in range(22, 0, -1):
        t = i / 22
        im.ellipse(505, 470, 110 + 420 * t, 100 + 420 * t,
                   (255, 246, 218), alpha=13)
    # tile backsplash band
    im.rect(0, 688, 1024, 196, (196, 219, 198))
    im.rect(0, 688, 1024, 8, (170, 198, 174))
    for gx in range(0, 1025, 86):
        im.rect(gx, 688, 3, 196, (255, 255, 255), alpha=70)
    for gy in (736, 784, 832):
        im.rect(0, gy, 1024, 3, (255, 255, 255), alpha=70)
    im.rect(0, 688, 1024, 196, (120, 90, 60), alpha=18)

    # arched window, upper left
    wx, wy, ww, wh = 58, 84, 218, 308
    im.rrect(wx - 10, wy - 10, ww + 20, wh + 20, 108, WOOD_D)
    im.rrect(wx, wy, ww, wh, 100, grad=((255, 226, 160), (255, 183, 128)))
    clip = im.rrect_spans(wx, wy, ww, wh, 100)
    im.circle(wx + 150, wy + 92, 44, (255, 246, 200), clip=clip)
    im.circle(wx + 150, wy + 92, 62, (255, 240, 190), alpha=90, clip=clip)
    im.ellipse(wx + 40, wy + 300, 150, 70, (232, 150, 96), clip=clip)
    im.ellipse(wx + 190, wy + 315, 140, 62, (214, 128, 84), clip=clip)
    # window cross bars
    for y in range(int(wy * S), int((wy + wh) * S)):
        c = clip.get(y)
        if c:
            im.span(y, int((wx + ww / 2 - 5) * S), int((wx + ww / 2 + 5) * S), WOOD_D)
    im.rect(wx, wy + 150, ww, 10, WOOD_D)
    # curtains
    for side in (0, 1):
        cx0 = wx - 6 if side == 0 else wx + ww - 44
        pts = [(cx0, wy - 16), (cx0 + 52, wy - 16), (cx0 + 40, wy + 150),
               (cx0 + 50, wy + 250), (cx0 + 6, wy + 250), (cx0 + 14, wy + 140)]
        im.poly(pts, grad=(TERRA, TERRA_D))
        im.poly([(cx0 + 16, wy - 10), (cx0 + 26, wy - 10), (cx0 + 24, wy + 240),
                 (cx0 + 14, wy + 240)], (255, 255, 255), alpha=45)
    im.capsule((wx - 26, wy - 24), (wx + ww + 26, wy - 24), 7, 7, WOOD_D)
    im.circle(wx - 30, wy - 24, 11, WOOD)
    im.circle(wx + ww + 30, wy - 24, 11, WOOD)

    # shelf with jars, upper right
    im.rrect(792, 196, 196, 16, 6, WOOD_D)
    im.rrect(792, 196, 196, 7, 3, WOOD_L)
    jars = [(822, 128, 52, 68, (240, 200, 120)), (888, 108, 58, 88, (250, 240, 220)),
            (952, 138, 44, 58, (214, 120, 90))]
    for jx, jy, jw, jh, jc in jars:
        im.rrect(jx - jw / 2, jy, jw, jh, 12, grad=(shade(jc, 1.06), shade(jc, 0.82)))
        im.rrect(jx - jw / 2 - 3, jy - 12, jw + 6, 16, 6, WOOD)
        im.rrect(jx - jw / 2 + 7, jy + 10, 9, jh - 24, 4, (255, 255, 255), alpha=70)
    # hanging utensils right
    im.capsule((806, 268), (972, 268), 5, 5, WOOD_D)
    # ladle
    im.capsule((838, 268), (838, 348), 5, 5, (150, 150, 158))
    im.ellipse(838, 368, 24, 20, grad=((196, 198, 206), (140, 142, 152)))
    im.ellipse(838, 362, 16, 12, (110, 112, 122))
    # spatula
    im.capsule((900, 268), (900, 330), 5, 5, WOOD)
    im.rrect(878, 330, 44, 58, 10, grad=(TERRA, TERRA_D))
    # whisk
    im.capsule((956, 268), (956, 312), 6, 6, WOOD_D)
    for k in (-16, -8, 0, 8, 16):
        im.stroke(bez((956, 312), (956 + k * 1.7, 352), (956 + k * 1.7, 384), (956, 398), 24),
                  2.6, (150, 150, 158))

    # bunting swags in the top corners
    flag_cols = [TERRA, GOLD, TEAL, (240, 150, 150), (150, 190, 230)]
    for (x0, x1, sag) in ((-10, 330, 74), (700, 1034, 74)):
        pts = bez((x0, 6), (x0 + (x1 - x0) * 0.3, sag), (x0 + (x1 - x0) * 0.7, sag), (x1, 6), 60)
        im.stroke(pts, 3, INK, alpha=170)
        for i in range(7):
            t = 0.08 + i * 0.14
            idx = int(t * 60)
            fx, fy = pts[idx]
            col = flag_cols[i % len(flag_cols)]
            im.poly([(fx - 24, fy + 2), (fx + 24, fy + 2), (fx, fy + 52)],
                    grad=(shade(col, 1.08), shade(col, 0.85)))

    # framed picture of a loaf, left wall
    im.rrect(92, 478, 128, 104, 8, WOOD_D)
    im.rrect(102, 488, 108, 84, 5, grad=((255, 244, 220), (250, 226, 192)))
    im.ellipse(156, 534, 36, 22, grad=((240, 178, 102), (202, 124, 60)))
    im.stroke(bez((132, 526), (146, 516), (166, 516), (180, 526), 20), 4,
              (252, 230, 186), taper=True)
    im.stroke([(116, 560), (196, 560)], 3, WOOD, alpha=160)
    # round wall clock, right wall
    im.circle(884, 536, 56, INK)
    im.circle(884, 536, 51, grad=((255, 250, 238), (244, 230, 206)))
    for i in range(12):
        a = i * math.pi / 6
        im.circle(884 + 42 * math.cos(a), 536 + 42 * math.sin(a), 3.2, WOOD_D)
    im.capsule((884, 536), (884, 506), 5, 4, INK)
    im.capsule((884, 536), (908, 548), 5, 4, TERRA_D)
    im.circle(884, 536, 7, TERRA)

    # counter: surface + front
    im.rect(0, 884, 1024, 58, grad=(WOOD_L, WOOD))
    im.rect(0, 884, 1024, 7, (232, 186, 132))
    for gx in range(60, 1024, 150):
        im.rect(gx, 892, 3, 48, WOOD_D, alpha=90)
    im.rect(0, 942, 1024, 82, grad=(WOOD, WOOD_D))
    for dx in (90, 390, 690):
        im.rrect(dx, 956, 250, 56, 10, (0, 0, 0), alpha=26)
        im.rrect(dx + 8, 962, 234, 44, 8, (255, 255, 255), alpha=20)
        im.circle(dx + 125, 984, 8, (90, 58, 36))
    # soft shadow pool under robot
    for i in range(10, 0, -1):
        im.ellipse(505, 912, 90 + 17 * i, 14 + 3.2 * i, (96, 58, 34), alpha=16)


def draw_props(im, rng):
    # flour sack, left on counter
    sack = [(96, 884), (88, 800), (104, 752), (128, 726), (196, 726),
            (220, 752), (234, 800), (228, 884)]
    im.poly(expand(sack, 162, 805, 5), INK)
    im.poly(sack, grad=((250, 238, 214), (226, 202, 164)))
    im.rrect(114, 712, 96, 32, 14, grad=((255, 250, 238), (232, 214, 182)))
    im.ellipse(162, 714, 44, 15, (255, 255, 255))
    im.ellipse(162, 706, 26, 11, (255, 255, 255))
    # sack fold + stitched patch
    im.stroke(bez((104, 770), (130, 800), (128, 840), (112, 880), 24), 3,
              (196, 168, 128), alpha=160)
    im.stroke(bez((222, 770), (198, 800), (200, 840), (214, 880), 24), 3,
              (196, 168, 128), alpha=160)
    im.rrect(196, 826, 30, 30, 5, (240, 205, 170), alpha=200)
    # wheat emblem
    im.stroke([(162, 856), (162, 786)], 4, (196, 140, 70))
    for i in range(4):
        yy = 842 - i * 16
        im.ellipse(148, yy, 13, 7, (222, 168, 88))
        im.ellipse(176, yy, 13, 7, (222, 168, 88))
    im.ellipse(162, 776, 9, 15, (232, 182, 98))
    # spilled flour pile + trail
    im.ellipse(272, 896, 62, 15, (255, 252, 244))
    im.ellipse(258, 888, 38, 13, (255, 255, 255))
    for _ in range(46):
        x = rng.gauss(280, 66)
        y = rng.gauss(900, 9)
        im.circle(x, y, rng.uniform(1.2, 3.4), (255, 255, 255), alpha=rng.randint(120, 235))

    # rolling pin, right
    im.capsule((712, 892), (862, 876), 20, 20, INK)
    im.capsule((712, 892), (862, 876), 16, 16, (226, 182, 130))
    im.capsule((718, 885), (854, 870), 6, 6, (255, 255, 255), alpha=80)
    im.capsule((678, 896), (716, 892), 9, 11, TERRA_D)
    im.capsule((858, 876), (890, 872), 11, 9, TERRA_D)
    # little bowl of eggs far right
    im.ellipse(958, 816, 52, 17, INK)
    im.poly([(906, 816), (1010, 816), (986, 868), (930, 868)], grad=(TEAL, TEAL_D))
    for ex, ey in ((936, 806), (962, 798), (986, 808)):
        im.ellipse(ex, ey, 15, 19, grad=((255, 244, 224), (238, 214, 182)))
    # scattered flour + crumbs on counter
    for _ in range(70):
        x = rng.uniform(40, 990)
        y = rng.uniform(892, 930)
        im.circle(x, y, rng.uniform(1, 3), (255, 255, 255), alpha=rng.randint(60, 170))


def draw_arms(im):
    # raised arms, behind body/head; hands drawn later over the board
    for shoulder, elbow, hand in (((382, 736), (292, 586), (272, 420)),
                                  ((628, 736), (722, 600), (742, 462))):
        im.capsule(shoulder, elbow, 34, 29, INK)
        im.capsule(elbow, hand, 29, 24, INK)
        im.capsule(shoulder, elbow, 28, 23, TEAL)
        im.capsule(elbow, hand, 23, 18, TEAL)
        # segment rings
        for t in (0.35, 0.65):
            x = elbow[0] + (hand[0] - elbow[0]) * t
            y = elbow[1] + (hand[1] - elbow[1]) * t
            im.circle(x, y, 20 - 3 * t, TEAL_D)
            im.circle(x, y, 17.5 - 3 * t, TEAL)
        im.circle(elbow[0], elbow[1], 27, INK)
        im.circle(elbow[0], elbow[1], 22, TERRA)
        im.circle(elbow[0] - 6, elbow[1] - 6, 8, (255, 255, 255), alpha=90)
        # highlight stripe
        im.capsule((elbow[0] - 8, elbow[1] - 6), (hand[0] - 7, hand[1] + 8),
                   6, 4, (255, 255, 255), alpha=70)


def draw_robot(im, rng):
    cx = 505
    # feet / legs
    for fx in (428, 582):
        im.rrect(fx - 20, 852, 40, 44, 14, TEAL_D)
        im.ellipse(fx, 902, 52, 20, INK)
        im.ellipse(fx, 898, 48, 18, grad=(TERRA, TERRA_D))
        im.ellipse(fx - 14, 890, 20, 7, (255, 255, 255), alpha=80)
    # body
    body_spans = im.ellipse_spans(cx, 792, 148, 128)
    im.ellipse(cx, 792, 154, 134, INK)
    im.ellipse(cx, 792, 148, 128, grad=(TEAL_L, TEAL_D))
    im.ellipse(cx - 58, 724, 66, 44, (255, 255, 255), alpha=66, clip=body_spans)
    im.ellipse(cx + 96, 812, 58, 88, (20, 80, 78), alpha=70, clip=body_spans)
    # apron
    apron = [(cx - 96, 706), (cx + 96, 706), (cx + 118, 876),
             (cx + 60, 902), (cx - 60, 902), (cx - 118, 876)]
    im.poly(expand(apron, cx, 800, 5), INK)
    apron_spans = im.poly_spans(apron)
    im.poly(apron, grad=((255, 251, 240), (240, 224, 196)))
    # gingham hem + neck strap
    im.poly([(cx - 112, 852), (cx + 112, 852), (cx + 118, 876), (cx + 60, 902),
             (cx - 60, 902), (cx - 118, 876)], TERRA, alpha=235)
    for gx in range(cx - 110, cx + 112, 22):
        im.rect(gx, 850, 10, 54, (255, 255, 255), alpha=55)
    im.rrect(cx - 96, 700, 192, 18, 9, TERRA)
    # pocket with heart
    im.rrect(cx - 52, 792, 104, 74, 14, INK)
    im.rrect(cx - 47, 797, 94, 64, 11, grad=((255, 246, 228), (238, 218, 188)))
    heart = []
    for i in range(41):
        t = i / 40 * 2 * math.pi
        hx = 16 * math.sin(t) ** 3
        hy = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        heart.append((cx + hx * 1.55, 830 - hy * 1.55))
    im.poly(heart, TERRA)
    im.ellipse(cx - 11, 818, 7, 5, (255, 255, 255), alpha=130)
    # flour handprint + dusting on apron
    im.ellipse(cx + 66, 752, 20, 24, (255, 255, 255), alpha=150, clip=apron_spans)
    for dx, dy in ((-16, -26), (-5, -31), (7, -30), (17, -22)):
        im.ellipse(cx + 66 + dx, 752 + dy, 6, 11, (255, 255, 255), alpha=150, clip=apron_spans)
    for _ in range(90):
        x = rng.gauss(cx, 78)
        y = rng.gauss(790, 72)
        im.circle(x, y, rng.uniform(1.2, 4.2), (255, 255, 255),
                  alpha=rng.randint(70, 200), clip=apron_spans)

    # neck
    im.rrect(cx - 34, 672, 68, 44, 12, TEAL_D)
    for i in range(3):
        im.rect(cx - 34, 682 + i * 12, 68, 5, (24, 92, 88))

    # ears / side knobs
    for ex in (cx - 176, cx + 176):
        im.circle(ex, 602, 40, INK)
        im.circle(ex, 602, 35, grad=(TERRA, TERRA_D))
        im.circle(ex, 602, 19, (255, 214, 170))
        im.circle(ex, 602, 9, TERRA_D)
        im.circle(ex - 12, 586, 9, (255, 255, 255), alpha=90)

    # head
    head_spans = im.ellipse_spans(cx, 572, 168, 146)
    im.ellipse(cx, 572, 174, 152, INK)
    im.ellipse(cx, 572, 168, 146, grad=((196, 240, 226), (96, 196, 180)))
    im.ellipse(cx - 78, 486, 84, 48, (255, 255, 255), alpha=80, clip=head_spans)
    im.ellipse(cx + 118, 606, 62, 96, (30, 110, 104), alpha=66, clip=head_spans)
    im.ellipse(cx, 700, 120, 34, (30, 110, 104), alpha=50, clip=head_spans)

    # chef hat, tilted far to one side so it peeks out from under the board:
    # a cluster of puffy lobes over a tilted band
    puffs = [(cx - 178, 470, 40), (cx - 140, 438, 48), (cx - 92, 430, 44),
             (cx - 52, 452, 36), (cx - 116, 468, 42)]
    for px, py, pr in puffs:
        im.circle(px, py, pr + 5, INK)
    for px, py, pr in puffs:
        im.circle(px, py, pr, grad=((255, 255, 252), (233, 227, 215)))
    for px, py, pr in puffs:
        im.ellipse(px - pr * 0.3, py - pr * 0.42, pr * 0.42, pr * 0.26,
                   (255, 255, 255), alpha=150)
    band = rot([(cx - 196, 484), (cx - 66, 484), (cx - 66, 518), (cx - 196, 518)],
               cx - 131, 501, -13)
    im.poly(expand(band, cx - 131, 501, 4), INK)
    im.poly(band, grad=((255, 255, 255), (224, 216, 200)))
    for _ in range(30):
        x = rng.gauss(cx - 124, 44)
        y = rng.gauss(452, 24)
        im.circle(x, y, rng.uniform(1.2, 3.4), (255, 255, 255), alpha=rng.randint(120, 230))

    # face visor
    visor_spans = im.ellipse_spans(cx, 586, 122, 100)
    im.ellipse(cx, 586, 128, 106, INK)
    im.ellipse(cx, 586, 122, 100, grad=((52, 84, 92), (24, 44, 56)))
    im.ellipse(cx - 52, 520, 62, 30, (255, 255, 255), alpha=52, clip=visor_spans)
    im.ellipse(cx + 70, 640, 52, 44, (0, 0, 0), alpha=60, clip=visor_spans)

    # cheeks (glowing blush on visor)
    im.ellipse(cx - 84, 626, 24, 15, (255, 140, 130), alpha=150, clip=visor_spans)
    im.ellipse(cx + 84, 626, 24, 15, (255, 140, 130), alpha=150, clip=visor_spans)

    # left eye: big, glowing, looking up at the loaf
    ex, ey = cx - 52, 574
    im.ellipse(ex, ey, 34, 42, (255, 190, 90), alpha=110, clip=visor_spans)
    im.ellipse(ex, ey, 27, 35, grad=((255, 232, 170), (255, 176, 84)))
    im.ellipse(ex + 3, ey - 9, 13, 17, (92, 52, 30))
    im.circle(ex - 4, ey - 16, 7, (255, 255, 255))
    im.circle(ex + 8, ey + 2, 3.6, (255, 255, 255), alpha=220)
    # right eye: squinting with pride (happy arc) + raised brow
    im.stroke(arc_pts(cx + 54, 592, 30, 26, math.pi * 1.08, math.pi * 1.92), 11, (255, 190, 90), alpha=110)
    im.stroke(arc_pts(cx + 54, 592, 30, 26, math.pi * 1.08, math.pi * 1.92), 7.5, (255, 214, 130))
    im.stroke(arc_pts(cx - 52, 540, 34, 20, math.pi * 1.15, math.pi * 1.8), 6, (255, 214, 130), alpha=200)
    im.stroke(arc_pts(cx + 54, 538, 32, 18, math.pi * 1.2, math.pi * 1.85), 6, (255, 214, 130), alpha=200)

    # proud open smile
    mouth = arc_pts(cx, 622, 30, 26, math.pi * 0.08, math.pi * 0.92) + [(cx, 622)]
    im.poly(mouth, (122, 44, 40))
    im.ellipse(cx, 640, 17, 9, (244, 128, 138), clip=im.poly_spans(mouth))
    im.stroke(arc_pts(cx, 622, 30, 26, math.pi * 0.08, math.pi * 0.92), 5, (255, 214, 130))

    # flour dusting on head: patches + speckles (lost fight with the flour bag)
    for (fx, fy, fr) in ((cx - 128, 512, 30), (cx + 132, 540, 24), (cx + 96, 452, 26),
                         (cx - 40, 440, 20), (cx + 150, 640, 20)):
        im.ellipse(fx, fy, fr, fr * 0.72, (255, 255, 255), alpha=120, clip=head_spans)
    for _ in range(150):
        a = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        x = cx + 162 * rr * math.cos(a)
        y = 572 + 140 * rr * math.sin(a)
        # keep the visor mostly readable: sparser inside it
        inside = ((x - cx) / 122) ** 2 + ((y - 586) / 100) ** 2 < 1
        if inside and rng.random() < 0.78:
            continue
        im.circle(x, y, rng.uniform(1.2, 4.6), (255, 255, 255),
                  alpha=rng.randint(90, 235), clip=head_spans)
    # flour nose-print smudge on visor edge
    im.ellipse(cx + 108, 564, 11, 15, (255, 255, 255), alpha=95, clip=visor_spans)


def loaf_points(cx, cy):
    pts = []
    for i in range(140):
        t = i / 140 * 2 * math.pi
        ct, st = math.cos(t), math.sin(t)
        rx = 292 * (1 + 0.045 * st)
        ry = 168 * (1 - 0.17 * ct)          # left side taller, right side slumps
        x = cx + rx * ct
        y = cy + ry * st
        if ct > 0 and st > 0:               # sagging droop, lower right
            y += 86 * (ct ** 2) * st
            x += 20 * ct * st
        if ct > 0 and st < 0:               # flattened, deflated top right
            y += 42 * ct * (-st)
        if ct < 0 and st < 0:               # proud high dome, top left
            y -= 16 * (-ct) * (-st)
        if st > 0.55:                       # soft belly sagging over the board
            y += 13 * (st - 0.55) / 0.45 * (1 - ct * ct)
        pts.append((x, y))
    return rot(pts, cx, cy, 5)              # whole loaf leaning/sliding right


def draw_loaf(im, rng):
    cx, cy = 505, 238
    # board first (tilted, loaf sliding toward low right end)
    board = [(cx - 332, 404), (cx + 332, 404), (cx + 332, 444), (cx - 332, 444)]
    board = rot(board, cx, 424, 5)
    handle = rot([(cx + 320, 410), (cx + 392, 410), (cx + 392, 438), (cx + 320, 438)],
                 cx, 424, 5)
    im.poly(expand(handle, cx + 356, 424, 5), INK)
    im.poly(handle, grad=(WOOD_L, WOOD))
    im.circle(*rot([(cx + 372, 424)], cx, 424, 5)[0], 8, WOOD_D)
    im.poly(expand(board, cx, 424, 6), INK)
    board_spans = im.poly_spans(board)
    im.poly(board, grad=((222, 172, 116), (186, 132, 80)))
    for k in (-120, -40, 40, 120):
        line = rot([(cx - 320, 424 + k * 0.12), (cx + 320, 424 + k * 0.12)], cx, 424, 5)
        im.stroke(line, 2.2, WOOD_D, alpha=80)
    # flour dust on board
    for _ in range(60):
        x = rng.uniform(cx - 300, cx + 300)
        y = 424 + (x - cx) * math.tan(math.radians(5)) + rng.uniform(-14, 14)
        im.circle(x, y, rng.uniform(1.2, 3.6), (255, 255, 255), alpha=rng.randint(90, 210),
                  clip=board_spans)

    # loaf body
    pts = loaf_points(cx, cy)
    im.poly(expand(pts, cx, cy, 7), INK)
    loaf_spans = im.poly_spans(pts)
    im.poly(pts, grad=((244, 178, 96), (196, 116, 54)))
    # crust shading: dark base, warm mid, pale dome light
    im.ellipse(cx + 30, cy + 150, 300, 90, (150, 82, 38), alpha=120, clip=loaf_spans)
    im.ellipse(cx + 190, cy + 96, 150, 110, (158, 88, 40), alpha=110, clip=loaf_spans)
    im.ellipse(cx - 96, cy - 88, 190, 92, (255, 214, 140), alpha=130, clip=loaf_spans)
    im.ellipse(cx - 150, cy - 118, 104, 52, (255, 238, 196), alpha=140, clip=loaf_spans)
    # ear / crust ridge along the high side
    ridge = bez((cx - 252, cy + 30), (cx - 210, cy - 118), (cx - 60, cy - 168),
                (cx + 90, cy - 128), 48)
    im.stroke(ridge, 13, (172, 98, 46), alpha=170)
    im.stroke([(x, y - 7) for x, y in ridge], 6, (255, 222, 156), alpha=170)

    # scoring slashes: pale opened cuts with dark lip
    slashes = [
        ((cx - 214, cy - 18), (cx - 160, cy - 78), (cx - 84, cy - 108), (cx - 26, cy - 96)),
        ((cx - 118, cy + 48), (cx - 58, cy - 12), (cx + 22, cy - 44), (cx + 82, cy - 34)),
        ((cx + 6, cy + 102), (cx + 70, cy + 44), (cx + 150, cy + 16), (cx + 208, cy + 30)),
    ]
    for s in slashes:
        path = bez(*s, 44)
        im.stroke([(x, y + 6) for x, y in path], 13, (146, 80, 36), alpha=200, taper=True)
        im.stroke(path, 11, (252, 230, 186), taper=True)
        im.stroke([(x, y - 3) for x, y in path], 5, (255, 246, 220), taper=True)
    # crackle lines
    for (x0, y0, x1, y1) in ((cx - 230, cy + 66, cx - 168, cy + 92),
                             (cx + 130, cy - 84, cx + 196, cy - 60),
                             (cx - 60, cy + 118, cx + 6, cy + 132)):
        im.stroke(bez((x0, y0), ((x0 + x1) / 2, y0 - 14), ((x0 + x1) / 2, y1 + 10), (x1, y1), 24),
                  3, (150, 84, 40), alpha=150)
    # flour dusting on crust
    for (fx, fy, fr) in ((cx - 170, cy - 120, 46), (cx + 60, cy - 110, 38),
                         (cx + 210, cy - 20, 34), (cx - 40, cy + 60, 30)):
        im.ellipse(fx, fy, fr, fr * 0.6, (255, 252, 244), alpha=105, clip=loaf_spans)
    for _ in range(120):
        a = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        x = cx + 280 * rr * math.cos(a)
        y = cy + 160 * rr * math.sin(a)
        im.circle(x, y, rng.uniform(1.2, 4), (255, 252, 244),
                  alpha=rng.randint(60, 180), clip=loaf_spans)
    # fold crease where the sagging end bends over the board edge
    im.stroke(bez((cx + 196, cy + 58), (cx + 232, cy + 96), (cx + 238, cy + 132),
                  (cx + 220, cy + 158), 32), 4, (146, 80, 36), alpha=140, taper=True)
    # a crumb escaping the sagging side + falling crumbs
    im.circle(cx + 306, cy + 148, 15, INK)
    im.circle(cx + 306, cy + 148, 11, (232, 164, 92))
    for (fx, fy, fr) in ((cx + 330, cy + 196, 8), (cx + 300, cy + 238, 6), (cx + 344, cy + 258, 5)):
        im.circle(fx, fy, fr, (226, 156, 84))
        im.circle(fx - fr * 0.3, fy - fr * 0.3, fr * 0.4, (255, 226, 170))

    # steam curls
    for (sx, sy, flip) in ((cx - 150, 92, 1), (cx + 10, 66, -1), (cx + 160, 96, 1)):
        path = bez((sx, sy + 66), (sx + 34 * flip, sy + 34), (sx - 34 * flip, sy + 6),
                   (sx + 8 * flip, sy - 34), 44)
        im.stroke(path, 7, (255, 255, 255), alpha=80, taper=True)
        im.stroke(path, 3.5, (255, 255, 255), alpha=110, taper=True)


def draw_hands_and_air(im, rng):
    # mitten hands gripping the board underside/edges
    for hx, hy, flip in ((272, 414, -1), (742, 456, 1)):
        im.circle(hx, hy, 34, INK)
        im.circle(hx, hy, 29, grad=(TEAL_L, TEAL_D))
        for k in (-1, 0, 1):  # fingers curled over the board edge
            fx = hx + k * 17
            im.capsule((fx, hy - 6), (fx + flip * 3, hy - 34), 10, 9, INK)
            im.capsule((fx, hy - 6), (fx + flip * 3, hy - 34), 7.5, 6.5, TEAL)
        im.circle(hx - 9, hy - 10, 9, (255, 255, 255), alpha=90)
        for _ in range(16):  # flour on hands
            im.circle(hx + rng.gauss(0, 16), hy + rng.gauss(0, 16),
                      rng.uniform(1.2, 3.4), (255, 255, 255), alpha=rng.randint(110, 230))
    # flour cloud puffs around head/shoulders
    for (px, py, pr) in ((318, 520, 44), (700, 500, 40), (352, 668, 36), (668, 664, 34),
                         (286, 612, 30), (728, 606, 28)):
        for i in range(6, 0, -1):
            im.circle(px, py, pr * i / 6, (255, 253, 246), alpha=13)
    # drifting flour motes in the light
    for _ in range(130):
        x = rng.gauss(505, 300)
        y = rng.gauss(470, 260)
        if 0 < x < 1024 and 0 < y < 900:
            im.circle(x, y, rng.uniform(1, 3.2), (255, 255, 255), alpha=rng.randint(50, 165))
    # pride sparkles + tiny hearts around the loaf
    for (sx, sy, sr) in ((168, 196, 26), (856, 168, 22), (812, 330, 17), (196, 330, 16),
                         (640, 84, 15), (372, 70, 14)):
        star = []
        for i in range(8):
            a = i * math.pi / 4 - math.pi / 2
            r = sr if i % 2 == 0 else sr * 0.34
            star.append((sx + r * math.cos(a), sy + r * math.sin(a)))
        im.poly(star, GOLD)
        im.circle(sx, sy, sr * 0.2, (255, 246, 214))
    for (hx, hy, hs) in ((238, 118, 1.0), (782, 252, 0.8)):
        heart = []
        for i in range(41):
            t = i / 40 * 2 * math.pi
            px = 16 * math.sin(t) ** 3
            py = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
            heart.append((hx + px * hs, hy - py * hs))
        im.poly(heart, (240, 120, 128))
        im.ellipse(hx - 6 * hs, hy - 6 * hs, 4.5 * hs, 3.2 * hs, (255, 255, 255), alpha=150)


def vignette(im):
    # corner shading with big soft circles centred outside the frame
    for (cx, cy) in ((-160, -160), (1184, -160), (-160, 1184), (1184, 1184)):
        for i in range(8, 0, -1):
            im.circle(cx, cy, 60 + 46 * i, (96, 52, 30), alpha=13)


def downsample(buf):
    """2x2 box downsample of the render buffer to 1024x1024 RGB bytes."""
    mask = int.from_bytes(b"\x7f" * DW, "big")

    def avg_bytes(a, b):
        ai = int.from_bytes(a, "big")
        bi = int.from_bytes(b, "big")
        return ((ai & bi) + (((ai ^ bi) >> 1) & mask)).to_bytes(DW, "big")

    out = bytearray(DW * DW * 3)
    stride = W * 3
    full_mask = int.from_bytes(b"\x7f" * (DW * 3), "big")
    for y in range(DW):
        rows = []
        for src_y in (2 * y, 2 * y + 1):
            row = bytes(buf[src_y * stride:(src_y + 1) * stride])
            horiz = bytearray(DW * 3)
            for ch in range(3):
                horiz[ch::3] = avg_bytes(row[ch::6], row[ch + 3::6])
            rows.append(bytes(horiz))
        # vertical average, bytewise over the whole row
        a = int.from_bytes(rows[0], "big")
        b = int.from_bytes(rows[1], "big")
        avg = (a & b) + (((a ^ b) >> 1) & full_mask)
        out[y * DW * 3:(y + 1) * DW * 3] = avg.to_bytes(DW * 3, "big")
    return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = DW * 3
    for y in range(DW):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", DW, DW, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main():
    rng = random.Random(20261214)
    im = Img()
    draw_background(im, rng)
    draw_props(im, rng)
    draw_arms(im)
    draw_robot(im, rng)
    draw_loaf(im, rng)
    draw_hands_and_air(im, rng)
    vignette(im)
    rgb = downsample(im.buf)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), rgb)


if __name__ == "__main__":
    main()
