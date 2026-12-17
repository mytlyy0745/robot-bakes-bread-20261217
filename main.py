#!/usr/bin/env python3
"""A tiny flour-dusted robot proudly holding a hilariously lopsided sourdough.

Pure standard library: a small supersampled scanline rasterizer draws the
scene at 2x and box-downsamples to 1024x1024, then a hand-written zlib PNG
encoder writes /output/entry.png (falling back to ./entry.png).
"""
import math
import os
import random
import struct
import zlib

S = 2                      # supersample factor
W = H = 1024
SW, SH = W * S, H * S


def hx(c):
    c = c.lstrip('#')
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.buf = bytearray(SW * SH * 3)

    def span(self, y, x0, x1, col):
        """Fill a horizontal run on supersampled row y (fast slice assign)."""
        if y < 0 or y >= SH:
            return
        x0 = max(0, x0)
        x1 = min(SW, x1)
        if x1 <= x0:
            return
        i = (y * SW + x0) * 3
        self.buf[i:i + (x1 - x0) * 3] = bytes(col) * (x1 - x0)

    def rect(self, x, y, w, h, col):
        for yy in range(round(y * S), round((y + h) * S)):
            self.span(yy, round(x * S), round((x + w) * S), col)

    def ellipse(self, cx, cy, rx, ry, col, rot=0.0):
        if rx <= 0 or ry <= 0:
            return
        cr, sr = math.cos(rot), math.sin(rot)
        ext = math.sqrt((rx * cr) ** 2 + (ry * sr) ** 2)
        exty = math.sqrt((rx * sr) ** 2 + (ry * cr) ** 2)
        y0, y1 = round((cy - exty) * S), round((cy + exty) * S)
        # quadratic in x for each scanline: ((dx cr + dy sr)/rx)^2 +
        # ((-dx sr + dy cr)/ry)^2 = 1
        A = (cr / rx) ** 2 + (sr / ry) ** 2
        for yy in range(y0, y1 + 1):
            dy = (yy + 0.5) / S - cy
            B = 2 * dy * (cr * sr / rx ** 2 - sr * cr / ry ** 2)
            C = (dy * sr / rx) ** 2 + (dy * cr / ry) ** 2 - 1
            disc = B * B - 4 * A * C
            if disc < 0:
                continue
            sq = math.sqrt(disc)
            xa = cx + (-B - sq) / (2 * A)
            xb = cx + (-B + sq) / (2 * A)
            self.span(yy, round(xa * S), round(xb * S), col)

    def circle(self, cx, cy, r, col):
        self.ellipse(cx, cy, r, r, col)

    def rrect(self, x, y, w, h, r, col):
        self.rect(x + r, y, w - 2 * r, h, col)
        self.rect(x, y + r, w, h - 2 * r, col)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, col)

    def poly(self, pts, col):
        ys = [p[1] for p in pts]
        y0, y1 = round(min(ys) * S), round(max(ys) * S)
        n = len(pts)
        for yy in range(y0, y1 + 1):
            y = (yy + 0.5) / S
            xs = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= y < yy2) or (yy2 <= y < yy1):
                    xs.append(x1 + (y - yy1) * (x2 - x1) / (yy2 - yy1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, round(xs[i] * S), round(xs[i + 1] * S), col)

    def line(self, p1, p2, width, col):
        d = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        steps = max(2, int(d * S / max(1.0, width * 0.4)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(p1[0] + (p2[0] - p1[0]) * t,
                        p1[1] + (p2[1] - p1[1]) * t, width / 2, col)

    def curve(self, pts, width, col):
        """Thick polyline through pts (already sampled)."""
        for a, b in zip(pts, pts[1:]):
            self.line(a, b, width, col)

    def arc(self, cx, cy, r, a0, a1, width, col, ry=None):
        ry = r if ry is None else ry
        steps = max(8, int(abs(a1 - a0) * r * S / max(1.0, width * 0.4)))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.circle(cx + r * math.cos(a), cy + ry * math.sin(a),
                        width / 2, col)

    def bezier(self, p0, p1, p2, p3, width, col):
        pts = []
        for i in range(41):
            t = i / 40
            mt = 1 - t
            pts.append((
                mt**3 * p0[0] + 3 * mt*mt*t * p1[0] + 3 * mt*t*t * p2[0] + t**3 * p3[0],
                mt**3 * p0[1] + 3 * mt*mt*t * p1[1] + 3 * mt*t*t * p2[1] + t**3 * p3[1]))
        self.curve(pts, width, col)

    def star(self, cx, cy, r, col):
        pts = []
        for i in range(8):
            a = -math.pi / 2 + i * math.pi / 4
            rr = r if i % 2 == 0 else r * 0.28
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
        self.poly(pts, col)


def blob_pts(cx, cy, rx, ry, droop=0.0, bulge=0.0, flat=0.0, wobble=0.0,
             phase=0.0):
    """Lopsided loaf outline: right side sags by `droop`, upper-left bulges."""
    pts = []
    for i in range(140):
        a = 2 * math.pi * i / 140
        ca, sa = math.cos(a), math.sin(a)
        r_scale = 1 + wobble * math.sin(3 * a + phase)
        x = cx + rx * ca * r_scale
        y = cy + ry * sa * r_scale
        if ca > 0:                       # right side droops down
            y += droop * ca ** 1.5
        if sa < 0 and ca < 0:            # proud bulge upper-left
            y += bulge * sa * (-ca)
            x += bulge * 0.35 * ca
        if sa > 0:                       # flatten the bottom a little
            y -= flat * sa ** 3
        pts.append((x, y))
    return pts


def draw():
    cv = Canvas()
    rng = random.Random(20261217)

    # ---- palette -------------------------------------------------------
    wall_top, wall_bot = hx('#fbe7c3'), hx('#f6c98f')
    teal, teal_dk, teal_lt = hx('#3fa79c'), hx('#27685f'), hx('#7fd0c2')
    cream, cream_sh = hx('#fff6e6'), hx('#f3ddba')
    coral, coral_dk = hx('#ef6f5c'), hx('#c94a3a')
    navy = hx('#26324a')
    wood, wood_dk, wood_lt = hx('#a96a3c'), hx('#7e4a26'), hx('#c98a52')
    crust_dk, crust, crust_lt = hx('#9c551f'), hx('#c97c30'), hx('#eba94f')
    crumb = hx('#ffe9bd')
    flour = hx('#ffffff')
    outline = hx('#5b3a24')

    # ---- wall: warm vertical gradient + soft vignette glow -------------
    for yy in range(SH):
        t = yy / SH
        cv.span(yy, 0, SW, mix(wall_top, wall_bot, t))
    for r, t in ((600, 0.18), (520, 0.3), (450, 0.42), (385, 0.54), (325, 0.64)):
        cv.ellipse(512, 470, r, r * 0.92, mix(wall_bot, hx('#fff3d6'), t))

    # subtle wall tiles behind the counter
    tile = mix(wall_bot, hx('#e8a96b'), 0.55)
    for gx in range(0, 1025, 128):
        cv.rect(gx, 620, 3, 190, tile)
    cv.rect(0, 716, 1024, 3, tile)

    # ---- window (left) with morning light ------------------------------
    cv.rrect(56, 92, 252, 356, 26, teal_dk)
    cv.rrect(72, 108, 220, 324, 18, hx('#bfe6ef'))
    cv.poly([(72, 432), (72, 372), (140, 338), (220, 366), (292, 340),
             (292, 432)], hx('#8fd0b2'))                  # hills, clipped
    cv.poly([(72, 432), (72, 404), (170, 372), (292, 398), (292, 432)],
            hx('#6fbd97'))
    cv.circle(238, 185, 40, hx('#ffd95e'))                # sun
    cv.circle(238, 185, 54, mix(hx('#bfe6ef'), hx('#ffd95e'), 0.35))
    cv.circle(238, 185, 40, hx('#ffd95e'))
    for cx, cy, r in ((120, 170, 26), (152, 160, 32), (185, 172, 24)):
        cv.circle(cx, cy, r, hx('#ffffff'))
    cv.rect(174, 108, 14, 324, teal_dk)                   # mullions
    cv.rect(72, 258, 220, 14, teal_dk)
    # scalloped curtain valance
    for i in range(6):
        cv.circle(84 + i * 40, 108, 27, coral)
    cv.rect(56, 84, 252, 30, coral)
    for i in range(6):
        cv.circle(84 + i * 40, 122, 7, coral_dk)
    # light shaft slanting in
    shaft = mix(wall_bot, hx('#fff0c8'), 0.55)
    cv.poly([(310, 180), (640, 560), (470, 640), (310, 420)], shaft)

    # ---- shelf with jars (right, kept quiet) ---------------------------
    cv.rrect(716, 486, 258, 20, 8, wood_dk)
    cv.rrect(716, 480, 258, 14, 7, wood)
    jar_cols = [hx('#e8b4a0'), hx('#a8cdb8'), hx('#f2d492')]
    for i, (jx, jw, jh) in enumerate(((728, 54, 80), (796, 46, 62), (856, 56, 90))):
        cv.rrect(jx, 480 - jh, jw, jh, 12, jar_cols[i])
        cv.rrect(jx + 6, 480 - jh + 16, jw - 12, jh - 30, 9,
                 mix(jar_cols[i], flour, 0.45))
        cv.rrect(jx - 3, 472 - jh, jw + 6, 16, 7, wood_dk)
    # little potted herb
    cv.poly([(928, 480), (936, 442), (972, 442), (980, 480)], coral)
    for a in (-0.9, -0.45, 0.0, 0.45, 0.9):
        cv.ellipse(954 + 24 * math.sin(a), 424 - 12 * math.cos(a), 10, 24,
                   hx('#4e9a5f'), rot=a)
    # hanging utensils under the shelf
    cv.line((752, 506), (752, 584), 9, hx('#8a97a5'))
    cv.ellipse(752, 606, 24, 30, hx('#aebac4'))
    cv.ellipse(752, 602, 15, 20, hx('#8a97a5'))
    cv.line((820, 506), (820, 578), 9, wood)
    cv.rrect(800, 578, 40, 56, 10, wood_lt)
    for i in range(3):
        cv.rect(809 + i * 11, 586, 5, 38, wood_dk)
    cv.line((892, 506), (892, 572), 9, hx('#8a97a5'))
    cv.arc(892, 596, 26, math.pi * 0.05, math.pi * 0.95, 8, hx('#aebac4'))
    for i in range(4):
        cv.line((892, 572), (870 + i * 15, 616), 5, hx('#aebac4'))

    # ---- counter --------------------------------------------------------
    cv.rect(0, 812, 1024, 212, wood_dk)
    cv.rect(0, 812, 1024, 26, wood_lt)
    cv.rect(0, 838, 1024, 6, wood)
    for gx in range(90, 1024, 170):
        cv.rect(gx, 850, 4, 174, mix(wood_dk, hx('#5f3719'), 0.6))
    # big round bread board under the robot
    cv.ellipse(512, 918, 330, 62, mix(wood_dk, hx('#000000'), 0.25))
    cv.ellipse(512, 906, 330, 62, hx('#d9a566'))
    cv.ellipse(512, 902, 300, 52, hx('#e5b878'))
    cv.arc(512, 902, 262, 0.15, math.pi - 0.15, 5, hx('#c98f4e'), ry=44)

    # ---- props: mixing bowl (left), flour sack + rolling pin (right) ---
    cv.ellipse(176, 880, 104, 20, mix(wood_dk, hx('#000000'), 0.2))
    cv.poly([(84, 806), (268, 806), (240, 878), (112, 878)], coral)
    cv.ellipse(176, 806, 92, 22, coral_dk)
    cv.ellipse(176, 800, 80, 20, flour)                   # flour mound
    cv.ellipse(176, 786, 46, 20, flour)
    cv.line((226, 806), (292, 716), 15, wood)             # spoon handle
    cv.ellipse(300, 706, 20, 27, wood_lt, rot=0.6)
    cv.ellipse(300, 706, 12, 18, flour, rot=0.6)
    # eggs
    for ex, ey in ((292, 856), (326, 868)):
        cv.ellipse(ex, ey, 20, 26, hx('#fdf3e0'))
        cv.ellipse(ex - 6, ey - 9, 7, 10, flour)

    cv.ellipse(848, 902, 92, 18, mix(wood_dk, hx('#000000'), 0.2))
    cv.poly([(786, 902), (796, 776), (900, 776), (912, 902)], hx('#e8d3ae'))
    cv.poly([(796, 776), (900, 776), (906, 812), (790, 812)], hx('#dcc294'))
    cv.ellipse(848, 776, 52, 16, flour)                   # flour spilling out
    cv.ellipse(848, 764, 34, 15, flour)
    # wheat stalk emblem on the sack (no text)
    cv.line((848, 892), (848, 832), 6, hx('#c98f2e'))
    for i in range(4):
        yy = 886 - i * 15
        cv.ellipse(832, yy, 9, 17, hx('#e0aa3e'), rot=0.7)
        cv.ellipse(864, yy, 9, 17, hx('#e0aa3e'), rot=-0.7)
    cv.ellipse(848, 824, 10, 19, hx('#e0aa3e'))
    # rolling pin, front right
    cv.line((676, 966), (872, 934), 32, hx('#e0b47c'))
    cv.line((644, 972), (680, 965), 16, wood)
    cv.line((868, 935), (904, 928), 16, wood)
    cv.line((688, 955), (860, 924), 8, hx('#f0cd9c'))

    # =====================================================================
    # THE LOAF — oversized, golden, hilariously lopsided (right side sags)
    # =====================================================================
    loaf_c = (498, 238)
    # soft shadow the loaf casts on the wall/robot
    # outline pass, then crust layers (light from upper-left)
    cv.poly(blob_pts(*loaf_c, 318, 178, droop=96, bulge=52, flat=10,
                     wobble=0.012), outline)
    cv.poly(blob_pts(*loaf_c, 310, 171, droop=94, bulge=50, flat=9,
                     wobble=0.012), crust_dk)
    cv.poly(blob_pts(490, 226, 302, 164, droop=90, bulge=50, flat=8,
                     wobble=0.012), crust)
    cv.poly(blob_pts(464, 204, 264, 138, droop=70, bulge=46, flat=14,
                     wobble=0.012), crust_lt)
    # shaded underside crescent so the loaf feels round, not flat
    cv.poly(blob_pts(506, 268, 296, 150, droop=92, bulge=30, flat=6,
                     wobble=0.012), mix(crust, crust_dk, 0.45))
    cv.poly(blob_pts(498, 250, 300, 152, droop=90, bulge=38, flat=8,
                     wobble=0.012), crust)
    cv.poly(blob_pts(470, 216, 258, 128, droop=66, bulge=44, flat=16,
                     wobble=0.012), crust_lt)
    cv.ellipse(356, 150, 146, 60, mix(crust_lt, hx('#ffd98c'), 0.55), rot=-0.18)
    # scoring slashes: pale crumb bursting through, diagonal
    for (sx, sy, ln) in ((366, 214, 150), (534, 176, 176), (680, 216, 142)):
        cv.ellipse(sx, sy + 7, ln / 2, 21, crust_dk, rot=-0.32)
        cv.ellipse(sx, sy, ln / 2, 19, crumb, rot=-0.32)
        cv.ellipse(sx - 6, sy - 4, ln / 2 - 16, 10, flour, rot=-0.32)
        cv.line((sx - ln / 2 + 14, sy + 12), (sx + ln / 2 - 14, sy - 16),
                5, mix(crumb, crust, 0.45))
    # flour dusting across the crust
    for _ in range(150):
        a = rng.uniform(math.pi, 2 * math.pi)
        rr = rng.uniform(0.35, 0.97)
        x = 492 + 300 * rr * math.cos(a)
        y = 238 + 150 * rr * math.sin(a) + (70 * max(0.0, math.cos(a)) ** 1.5)
        cv.ellipse(x, y, rng.uniform(3, 11), rng.uniform(2, 6),
                   mix(crust_lt, flour, rng.uniform(0.45, 0.9)))
    # steam curls + sparkles: fresh from the oven, pure pride
    steam = mix(wall_top, flour, 0.75)
    for sx, ph in ((330, 0.0), (500, 1.4), (668, 2.6)):
        pts = [(sx + 20 * math.sin(ph + t * 2.6), 96 - t * 62)
               for t in (i / 24 for i in range(25))]
        cv.curve(pts, 13, steam)
    for sx, sy, r in ((128, 300, 26), (902, 168, 30), (934, 322, 20),
                      (150, 540, 18)):
        cv.star(sx, sy, r, hx('#f4b942'))
        cv.circle(sx, sy, r * 0.22, hx('#ffe3a1'))

    # =====================================================================
    # THE ROBOT — tiny, earnest, arms stretched up under the loaf
    # =====================================================================
    # arms first (behind head/body), straining upward, slight tremble bend
    for (sh, el, hd) in (((404, 700), (292, 548), (318, 398)),
                         ((620, 700), (742, 574), (706, 452))):
        cv.line(sh, el, 46, teal_dk)
        cv.line(el, hd, 42, teal_dk)
        cv.line(sh, el, 34, teal)
        cv.line(el, hd, 30, teal)
        cv.circle(el[0], el[1], 26, coral)                # elbow joint
        cv.circle(el[0], el[1], 15, coral_dk)
        cv.circle(sh[0], sh[1], 34, teal_dk)              # shoulder ball
        cv.circle(sh[0], sh[1], 24, teal_lt)
        for t in (0.35, 0.65):                            # segment rings
            rx_ = el[0] + (hd[0] - el[0]) * t
            ry_ = el[1] + (hd[1] - el[1]) * t
            cv.circle(rx_, ry_, 19, teal_dk)
            cv.circle(rx_, ry_, 15, teal)

    # legs + big shoes; right foot up on tiptoe with effort
    cv.line((462, 838), (452, 884), 34, teal_dk)
    cv.line((562, 838), (580, 872), 34, teal_dk)
    cv.ellipse(446, 900, 58, 26, coral_dk)
    cv.ellipse(442, 892, 56, 25, coral)
    cv.ellipse(430, 884, 30, 13, mix(coral, flour, 0.35))
    cv.ellipse(596, 884, 56, 25, coral_dk, rot=-0.42)
    cv.ellipse(592, 876, 54, 24, coral, rot=-0.42)
    cv.ellipse(576, 862, 28, 12, mix(coral, flour, 0.35), rot=-0.42)
    cv.line((398, 912), (494, 912), 9, cream)
    cv.line((556, 902), (640, 866), 9, cream)

    # body: round teal barrel, cream apron
    cv.ellipse(512, 766, 138, 122, outline)
    cv.ellipse(512, 762, 131, 116, teal)
    cv.ellipse(456, 706, 70, 54, teal_lt)                 # belly light
    cv.rrect(432, 700, 160, 162, 36, cream_sh)            # apron
    cv.rrect(432, 694, 160, 162, 36, cream)
    cv.line((462, 706), (478, 664), 13, cream)            # apron straps
    cv.line((562, 706), (546, 664), 13, cream)
    cv.rrect(478, 792, 68, 48, 12, cream_sh)               # pocket
    cv.rrect(478, 788, 68, 48, 12, hx('#fbeed2'))
    # coral heart on the apron
    cv.circle(496, 748, 17, coral)
    cv.circle(528, 748, 17, coral)
    cv.poly([(480, 754), (544, 754), (512, 792)], coral)
    cv.circle(502, 742, 6, mix(coral, flour, 0.5))
    # flour handprint slapped on the apron
    cv.ellipse(552, 820, 17, 20, flour)
    for i, a in enumerate((-0.85, -0.42, 0.0, 0.42, 0.85)):
        cv.ellipse(552 + 24 * math.sin(a), 796 - 8 * math.cos(a), 6, 13,
                   flour, rot=a)
    # neckerchief
    cv.poly([(452, 672), (572, 672), (512, 724)], coral)
    cv.poly([(452, 672), (572, 672), (512, 712)], coral_dk)
    cv.circle(512, 680, 15, coral)
    cv.circle(512, 680, 8, coral_dk)

    # head: big cream dome, teal ear-knobs, tilted chef hat
    cv.circle(342, 580, 40, teal_dk)                      # ears
    cv.circle(682, 580, 40, teal_dk)
    cv.circle(342, 580, 27, teal)
    cv.circle(682, 580, 27, teal)
    cv.circle(342, 580, 14, coral)
    cv.circle(682, 580, 14, coral)
    cv.circle(334, 572, 5, flour)
    cv.circle(674, 572, 5, flour)
    cv.ellipse(512, 566, 172, 148, outline)
    cv.ellipse(512, 562, 165, 141, cream)
    cv.ellipse(452, 486, 104, 62, flour)                  # dome light
    cv.ellipse(512, 640, 150, 66, cream_sh)               # chin shade
    cv.ellipse(512, 626, 150, 66, cream)
    cv.arc(512, 562, 148, math.pi * 0.08, math.pi * 0.42, 5, cream_sh, ry=126)
    cv.arc(512, 562, 148, math.pi * 0.58, math.pi * 0.92, 5, cream_sh, ry=126)
    # rivets
    for rx in (392, 632):
        cv.circle(rx, 640, 7, hx('#cbb894'))
    # chef hat, squashed and sliding left under the loaf's weight
    hat = [(398, 452), (452, 420), (512, 436)]
    for hx_, hy, hr in ((368, 436, 44), (420, 412, 52), (474, 428, 42)):
        cv.circle(hx_, hy + 6, hr, cream_sh)
    for hx_, hy, hr in ((368, 436, 44), (420, 412, 52), (474, 428, 42)):
        cv.circle(hx_, hy, hr, flour)
    cv.ellipse(420, 398, 50, 30, flour)
    cv.poly([(340, 462), (500, 434), (506, 472), (348, 502)], cream_sh)
    cv.poly([(340, 456), (500, 428), (504, 460), (346, 490)], flour)
    cv.line((348, 484), (502, 454), 7, hx('#e3cda4'))
    # chest gauge + buttons peeking beside the apron: robot!
    cv.circle(402, 772, 27, teal_dk)
    cv.circle(402, 772, 21, cream)
    cv.arc(402, 772, 14, math.pi * 0.9, math.pi * 2.05, 5, coral)
    cv.line((402, 772), (414, 758), 5, navy)
    cv.circle(402, 772, 4, navy)
    for by, bc in ((742, coral), (776, hx('#ffd95e')), (810, teal_lt)):
        cv.circle(622, by, 11, teal_dk)
        cv.circle(622, by, 8, bc)

    # face: huge eyes gazing UP at the loaf, proud open smile
    for ex in (452, 572):
        cv.ellipse(ex, 566, 42, 54, navy)                 # eye
        cv.ellipse(ex, 556, 42, 50, hx('#33415e'))
        cv.ellipse(ex, 540, 30, 34, navy)                 # pupil up high
        cv.circle(ex - 13, 522, 13, flour)                # sparkle
        cv.circle(ex + 15, 548, 6, flour)
        cv.arc(ex, 560, 46, math.pi * 1.08, math.pi * 1.92, 9, navy, ry=58)
    # raised earnest eyebrows
    cv.arc(452, 500, 44, math.pi * 1.12, math.pi * 1.88, 11, navy, ry=30)
    cv.arc(572, 500, 44, math.pi * 1.12, math.pi * 1.88, 11, navy, ry=30)
    # rosy cheeks + tiny nose
    cv.ellipse(404, 624, 34, 20, mix(coral, cream, 0.35))
    cv.ellipse(620, 624, 34, 20, mix(coral, cream, 0.35))
    cv.ellipse(512, 606, 11, 8, hx('#e8a37c'))
    # proud grin, open with tongue
    cv.arc(512, 614, 52, math.pi * 0.12, math.pi * 0.88, 13, navy, ry=44)
    cv.ellipse(512, 646, 34, 22, navy)
    cv.ellipse(512, 638, 34, 20, cream)
    cv.ellipse(512, 654, 22, 13, hx('#f28b82'))           # tongue
    cv.arc(512, 614, 52, math.pi * 0.12, math.pi * 0.88, 13, navy, ry=44)
    # sweat drops of effort, flying off the left temple into clear wall
    # space (kept away from the shelf utensils so the gag reads instantly),
    # one smaller trailing drop arcing back toward the head
    for dx, dy, dr in ((224, 472, 19), (256, 496, 11)):
        cv.poly([(dx - dr * 0.9, dy - dr * 1.7),
                 (dx - dr * 0.85, dy + dr * 0.35),
                 (dx + dr * 0.85, dy + dr * 0.35)], hx('#7fcbe8'))
        cv.circle(dx, dy + dr * 0.35, dr, hx('#7fcbe8'))
        cv.circle(dx - dr * 0.32, dy + dr * 0.1, max(2.5, dr * 0.28), flour)

    # hands gripping the loaf's underside (drawn over the crust)
    for (hx_, hy, flip) in ((318, 392, -1), (706, 446, 1)):
        cv.circle(hx_, hy, 40, outline)
        cv.circle(hx_, hy - 3, 37, cream)
        for i in range(4):                                # fingers curled up
            fx = hx_ + flip * (i - 1.5) * 19
            cv.ellipse(fx, hy - 34, 11, 24, cream, rot=flip * (i - 1.5) * 0.22)
            cv.ellipse(fx, hy - 34, 11, 24, cream, rot=flip * (i - 1.5) * 0.22)
        cv.ellipse(hx_ - flip * 34, hy - 6, 13, 22, cream, rot=flip * 0.7)
        cv.arc(hx_, hy - 2, 30, math.pi * 0.15, math.pi * 0.85, 6, cream_sh,
               ry=26)

    # ---- flour, flour everywhere ---------------------------------------
    # dusting on head, shoulders, body
    for _ in range(150):
        zone = rng.random()
        if zone < 0.45:
            a = rng.uniform(0, 2 * math.pi)
            rr = math.sqrt(rng.random())
            x, y = 512 + 158 * rr * math.cos(a), 562 + 134 * rr * math.sin(a)
            if 408 < x < 616 and 500 < y < 680:
                continue                                  # keep the face clean-ish
        elif zone < 0.8:
            a = rng.uniform(0, 2 * math.pi)
            rr = math.sqrt(rng.random())
            x, y = 512 + 118 * rr * math.cos(a), 768 + 102 * rr * math.sin(a)
        else:
            x, y = rng.uniform(300, 730), rng.uniform(380, 700)
        cv.ellipse(x, y, rng.uniform(2.5, 9), rng.uniform(2, 6),
                   mix(cream, flour, rng.uniform(0.5, 1.0)))
    # a big flour splat across one cheek and the hat
    cv.ellipse(398, 596, 30, 20, flour, rot=0.4)
    cv.ellipse(430, 404, 40, 20, flour)
    # flour piles and footprints on the board
    for px, py, pr in ((318, 918, 52), (706, 924, 44), (512, 944, 66)):
        cv.ellipse(px, py, pr, pr * 0.24, flour)
        cv.ellipse(px - pr * 0.3, py - 6, pr * 0.45, pr * 0.16, flour)
    for fx, fy, rot in ((392, 946, 0.3), (640, 950, -0.3)):
        cv.ellipse(fx, fy, 26, 12, mix(hx('#e5b878'), flour, 0.65), rot=rot)
    # dust puffs kicked up around the feet + motes in the light
    for px, py, pr in ((356, 892, 24), (668, 896, 21), (398, 906, 17),
                       (630, 880, 15)):
        cv.ellipse(px, py, pr, pr * 0.55, mix(wall_bot, flour, 0.8))
        cv.ellipse(px - pr * 0.4, py - pr * 0.35, pr * 0.6, pr * 0.4,
                   mix(wall_bot, flour, 0.9))
    for _ in range(55):
        x, y = rng.uniform(60, 964), rng.uniform(60, 800)
        cv.circle(x, y, rng.uniform(1.6, 4.2), mix(wall_top, flour, 0.85))

    return cv


def downsample(cv):
    """2x2 box downsample to 1024x1024 RGB bytes."""
    src = cv.buf
    out = bytearray(W * H * 3)
    row = SW * 3
    for y in range(H):
        r0 = (2 * y) * row
        r1 = r0 + row
        o = y * W * 3
        for x in range(W):
            i0 = r0 + x * 6
            i1 = r1 + x * 6
            out[o] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3] + 2) >> 2
            out[o + 1] = (src[i0 + 1] + src[i0 + 4] + src[i1 + 1] + src[i1 + 4] + 2) >> 2
            out[o + 2] = (src[i0 + 2] + src[i0 + 5] + src[i1 + 2] + src[i1 + 5] + 2) >> 2
            o += 3
    return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(raw), 9))
           + chunk(b'IEND', b''))
    with open(path, 'wb') as f:
        f.write(png)
    return len(png)


def main():
    rgb = downsample(draw())
    size = write_png('entry.png', rgb)
    out = 'entry.png'
    if os.path.isdir('/output'):
        try:
            size = write_png('/output/entry.png', rgb)
            out = '/output/entry.png'
        except OSError:
            pass
    print(f'wrote {out}: {W}x{H}, {size} bytes')


if __name__ == '__main__':
    main()
