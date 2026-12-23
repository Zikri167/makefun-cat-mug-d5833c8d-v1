#!/usr/bin/env python3
"""The Cat Clearly Did Not Knock Over That Mug.

A deterministic, offline, standard-library-only program that procedurally
draws one square scene -- an orange tabby sitting very innocently beside a
freshly spilled mug of coffee -- and writes it as a 1024x1024 PNG.

Everything is drawn from code: a small scanline rasterizer (ellipses,
polygons, rounded rectangles, thick strokes and beziers, alpha blending,
2x supersampling) plus a hand-rolled PNG encoder. No image assets, no
system fonts; even the caption letters are stroked from polylines below.

Environment switches (for rendering variants without editing code):
    CAT_MUG_CAPTION=1|0        caption plate on/off        (default: 1)
    CAT_MUG_GAZE=stare|glance  eyes on viewer / sideways   (default: glance)

Output: /output/entry.png when that directory is writable, otherwise
entry.png in the current working directory.
"""

import math
import os
import struct
import zlib

SIZE = 1024          # final image is SIZE x SIZE
SS = 2               # supersampling factor for anti-aliasing
W = SIZE * SS        # internal canvas edge


# --------------------------------------------------------------------------
# Canvas: an RGB bytearray with scanline span fills and alpha blending.
# All public coordinates are in final-image (1024) space; scaling to the
# supersampled canvas happens inside each primitive.
# --------------------------------------------------------------------------
class Canvas:
    def __init__(self):
        self.buf = bytearray(W * W * 3)
        self.clip = None  # optional (x0, y0, x1, y1) in final-image space

    def _span(self, yi, x0, x1, col, alpha):
        """Blend one horizontal span on internal row yi, x in [x0, x1]."""
        if yi < 0 or yi >= W:
            return
        if self.clip is not None:
            cx0, cy0, cx1, cy1 = (int(v * SS) for v in self.clip)
            if yi < cy0 or yi > cy1:
                return
            x0 = max(x0, cx0)
            x1 = min(x1, cx1)
        if x0 < 0:
            x0 = 0
        if x1 >= W:
            x1 = W - 1
        if x1 < x0:
            return
        base = (yi * W + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.buf[base:base + n * 3] = bytes(col) * n
            return
        a = alpha
        ia = 255 - a
        r, g, b = col
        buf = self.buf
        for i in range(base, base + n * 3, 3):
            buf[i] = (r * a + buf[i] * ia) // 255
            buf[i + 1] = (g * a + buf[i + 1] * ia) // 255
            buf[i + 2] = (b * a + buf[i + 2] * ia) // 255

    def rect(self, x, y, w, h, col, alpha=255):
        x0, x1 = int(x * SS), int((x + w) * SS) - 1
        for yi in range(int(y * SS), int((y + h) * SS)):
            self._span(yi, x0, x1, col, alpha)

    def vgradient(self, x, y, w, h, top, bottom):
        """Vertical gradient rectangle."""
        rows = int(h * SS)
        for i in range(rows):
            t = i / max(1, rows - 1)
            col = tuple(int(top[c] + (bottom[c] - top[c]) * t) for c in range(3))
            yi = int(y * SS) + i
            self._span(yi, int(x * SS), int((x + w) * SS) - 1, col, 255)

    def ellipse(self, cx, cy, rx, ry, col, alpha=255, rot=0.0):
        """Filled ellipse, optionally rotated by rot degrees."""
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        th = math.radians(rot)
        cos_t, sin_t = math.cos(th), math.sin(th)
        # vertical extent of the rotated ellipse
        ext = math.sqrt((rx * sin_t) ** 2 + (ry * cos_t) ** 2)
        a_coef = (cos_t / rx) ** 2 + (sin_t / ry) ** 2
        for yi in range(int(cy - ext), int(cy + ext) + 1):
            dy = yi - cy
            b_coef = 2.0 * dy * sin_t * cos_t * (1.0 / rx ** 2 - 1.0 / ry ** 2)
            c_coef = (dy * sin_t / rx) ** 2 + (dy * cos_t / ry) ** 2 - 1.0
            disc = b_coef * b_coef - 4.0 * a_coef * c_coef
            if disc < 0:
                continue
            root = math.sqrt(disc)
            x0 = cx + (-b_coef - root) / (2.0 * a_coef)
            x1 = cx + (-b_coef + root) / (2.0 * a_coef)
            self._span(yi, int(math.ceil(x0)), int(math.floor(x1)), col, alpha)

    def polygon(self, pts, col, alpha=255):
        """Filled polygon via scanline edge intersections."""
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        for yi in range(int(min(ys)), int(max(ys)) + 1):
            yc = yi + 0.5
            nodes = []
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    nodes.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(yi, int(math.ceil(nodes[i])),
                           int(math.floor(nodes[i + 1])), col, alpha)

    def rounded_rect(self, x, y, w, h, r, col, alpha=255):
        for yi in range(int(y * SS), int((y + h) * SS)):
            yy = yi / SS
            dy = min(yy - y, y + h - yy)
            inset = 0.0
            if dy < r:
                inset = r - math.sqrt(max(0.0, r * r - (r - dy) ** 2))
            self._span(yi, int((x + inset) * SS),
                       int((x + w - inset) * SS) - 1, col, alpha)

    def capsule(self, p1, p2, width, col, alpha=255):
        """Thick line segment with round caps."""
        (x1, y1), (x2, y2) = p1, p2
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        self.polygon([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                      (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], col, alpha)
        self.ellipse(x1, y1, width / 2.0, width / 2.0, col, alpha)
        self.ellipse(x2, y2, width / 2.0, width / 2.0, col, alpha)

    def polyline(self, pts, width, col, alpha=255):
        for i in range(len(pts) - 1):
            self.capsule(pts[i], pts[i + 1], width, col, alpha)

    def bezier(self, p0, p1, p2, p3, width, col, alpha=255, steps=36):
        pts = []
        for i in range(steps + 1):
            t = i / steps
            u = 1.0 - t
            pts.append((
                u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
            ))
        self.polyline(pts, width, col, alpha)

    def arc(self, cx, cy, rx, ry, start_deg, end_deg, width, col,
            alpha=255, steps=40):
        pts = []
        for i in range(steps + 1):
            th = math.radians(start_deg + (end_deg - start_deg) * i / steps)
            pts.append((cx + rx * math.cos(th), cy + ry * math.sin(th)))
        self.polyline(pts, width, col, alpha)


def lerp_col(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


# --------------------------------------------------------------------------
# Stroke font: each glyph is a list of polylines in a 0.62 x 1.0 box.
# Only the letters the caption needs, drawn bold enough to read at a glance.
# --------------------------------------------------------------------------
def _ellipse_pts(cx, cy, rx, ry, start, end, steps=28):
    return [(cx + rx * math.cos(math.radians(start + (end - start) * i / steps)),
             cy + ry * math.sin(math.radians(start + (end - start) * i / steps)))
            for i in range(steps + 1)]


GLYPHS = {
    "I": [[(0.06, 0), (0.56, 0)], [(0.31, 0), (0.31, 1)],
          [(0.06, 1), (0.56, 1)]],
    "D": [[(0.05, 0), (0.05, 1)],
          [(0.05, 0), (0.34, 0), (0.53, 0.16), (0.59, 0.5),
           (0.53, 0.84), (0.34, 1), (0.05, 1)]],
    "N": [[(0.05, 1), (0.05, 0), (0.57, 1), (0.57, 0)]],
    "O": [_ellipse_pts(0.31, 0.5, 0.27, 0.5, -90, 270)],
    "T": [[(0.02, 0), (0.60, 0)], [(0.31, 0), (0.31, 1)]],
    "U": [[(0.05, 0), (0.05, 0.70), (0.15, 0.94), (0.31, 1.0),
           (0.47, 0.94), (0.57, 0.70), (0.57, 0)]],
    "C": [_ellipse_pts(0.34, 0.5, 0.28, 0.5, -52, -308)],
    "H": [[(0.05, 0), (0.05, 1)], [(0.57, 0), (0.57, 1)],
          [(0.05, 0.5), (0.57, 0.5)]],
    " ": [],
}


def draw_text(cv, text, cx, cy, size, col, stroke):
    """Draw centred stroke-font text; size is the cap height in pixels."""
    advance = size * 0.80
    total = advance * len(text) - size * 0.18
    x = cx - total / 2.0
    y = cy - size / 2.0
    for ch in text:
        if ch == ".":
            cv.ellipse(x + size * 0.31, y + size * 0.93,
                       stroke * 0.62, stroke * 0.62, col)
        else:
            for line in GLYPHS[ch]:
                pts = [(x + gx * size, y + gy * size) for gx, gy in line]
                cv.polyline(pts, stroke, col)
        x += advance


# --------------------------------------------------------------------------
# The scene.
# --------------------------------------------------------------------------
def draw_scene(caption_on, gaze):
    cv = Canvas()

    # Palette
    wall_top, wall_bot = (250, 236, 205), (238, 214, 172)
    wood_top, wood_bot = (176, 122, 74), (138, 90, 52)
    orange = (238, 145, 52)
    orange_dark = (205, 106, 32)
    orange_deep = (172, 82, 26)
    cream = (255, 243, 222)
    pink = (244, 160, 160)
    teal = (24, 138, 146)
    teal_dark = (15, 98, 108)
    teal_light = (86, 190, 192)
    coffee = (74, 42, 24)
    coffee_dark = (52, 28, 15)
    ink = (58, 38, 28)

    # --- wall -------------------------------------------------------------
    cv.vgradient(0, 0, SIZE, 660, wall_top, wall_bot)

    # window on the left, morning light coming through
    cv.rounded_rect(52, 62, 308, 392, 18, (255, 250, 238))
    cv.vgradient(72, 82, 268, 352, (196, 226, 238), (250, 232, 186))
    cv.clip = (72, 82, 340, 434)                             # keep view inside
    cv.ellipse(268, 168, 44, 44, (255, 214, 110))            # sun
    cv.ellipse(140, 438, 150, 52, (168, 198, 140))           # distant hills
    cv.ellipse(316, 446, 130, 46, (146, 184, 124))
    cv.clip = None
    cv.rect(196, 82, 14, 352, (255, 250, 238))                # muntins
    cv.rect(72, 248, 268, 14, (255, 250, 238))
    cv.rounded_rect(40, 448, 332, 20, 8, (255, 250, 238))    # sill

    # soft light rays slanting from the window across the room
    cv.polygon([(360, 120), (760, 470), (700, 560), (360, 300)],
               (255, 226, 160), alpha=42)
    cv.polygon([(360, 330), (640, 640), (520, 690), (360, 470)],
               (255, 226, 160), alpha=34)

    # small framed picture, upper middle (kept quiet on purpose)
    cv.rounded_rect(452, 96, 128, 104, 6, (146, 102, 62))
    cv.rect(464, 108, 104, 80, (214, 232, 226))
    cv.ellipse(516, 168, 34, 20, (140, 182, 150))
    cv.ellipse(492, 138, 15, 15, (246, 196, 110))

    # hanging plant, top-right corner
    cv.capsule((928, 0), (928, 74), 4, (120, 96, 66))
    cv.polygon([(888, 74), (968, 74), (952, 132), (904, 132)], (196, 110, 76))
    cv.rect(884, 66, 88, 16, (214, 128, 90))
    for vx, sway in ((896, -26), (928, 6), (958, 30)):
        cv.bezier((vx, 84), (vx + sway, 140), (vx - sway, 196),
                  (vx + sway // 2, 252), 5, (96, 150, 92))
        for t in (0.25, 0.5, 0.75, 1.0):
            lx = vx + sway * math.sin(t * 3.4)
            ly = 84 + 168 * t
            cv.ellipse(lx - 13, ly, 15, 8, (110, 168, 102), rot=-32)
            cv.ellipse(lx + 13, ly + 8, 15, 8, (92, 152, 90), rot=32)

    # --- table ------------------------------------------------------------
    cv.polygon([(0, 646), (SIZE, 606), (SIZE, SIZE), (0, SIZE)], wood_top)
    for i in range(46):  # warm shading toward the front edge
        y = 646 + i * 9
        cv.polygon([(0, y), (SIZE, y - 40), (SIZE, y - 31), (0, y + 9)],
                   lerp_col(wood_top, wood_bot, i / 45.0), alpha=70)
    cv.capsule((0, 646), (SIZE, 606), 7, (214, 164, 106))    # back edge light
    for y, a in ((742, 90), (838, 90), (936, 80)):           # plank seams
        cv.capsule((0, y), (SIZE, y - 40), 4, (110, 70, 40), alpha=a)
    for gx, gy, gw in ((120, 800, 210), (700, 760, 240), (300, 960, 260),
                       (820, 930, 170)):                     # wood grain
        cv.bezier((gx, gy), (gx + gw * 0.35, gy - 9),
                  (gx + gw * 0.65, gy + 7), (gx + gw, gy - 4),
                  3, (120, 78, 44), alpha=70)

    # --- soft shadows -------------------------------------------------------
    cv.ellipse(668, 902, 238, 44, (90, 54, 30), alpha=88)    # under the cat
    cv.ellipse(318, 830, 152, 32, (90, 54, 30), alpha=70)    # under the mug

    # --- the crime scene: spilled coffee -----------------------------------
    # glossy puddle pooling in the foreground, reaching toward the cat.
    # A smooth blob built from a wobbled ellipse so it reads as liquid.
    puddle = []
    for i in range(48):
        th = 2.0 * math.pi * i / 48
        wob = 1.0 + 0.10 * math.sin(3 * th + 0.7) + 0.06 * math.sin(5 * th)
        puddle.append((438 + 212 * wob * math.cos(th),
                       852 + 62 * wob * math.sin(th)))
    cv.polygon(puddle, coffee)
    cv.ellipse(452, 848, 150, 42, coffee_dark, alpha=150)
    # window-light shine streaks on the puddle
    cv.bezier((330, 838), (410, 820), (500, 824), (572, 848),
              7, (255, 238, 205), alpha=72)
    cv.bezier((382, 882), (450, 870), (516, 876), (560, 892),
              5, (255, 238, 205), alpha=52)
    # splashes and droplets flung clear of the puddle
    for dx, dy, dr in ((676, 826, 10), (628, 764, 8), (196, 884, 9),
                       (560, 676, 7), (168, 806, 6), (700, 884, 6),
                       (252, 912, 6)):
        cv.ellipse(dx, dy, dr, dr * 0.72, coffee)
    # scattered coffee beans
    for bx, by, rot in ((300, 908, 24), (560, 912, -18), (180, 852, 40),
                        (648, 902, 12), (150, 908, -30)):
        cv.ellipse(bx, by, 15, 10, (96, 58, 32), rot=rot)
        cv.capsule((bx - 10 * math.cos(math.radians(rot)),
                    by - 10 * math.sin(math.radians(rot))),
                   (bx + 10 * math.cos(math.radians(rot)),
                    by + 10 * math.sin(math.radians(rot))),
                   3, (58, 34, 18))

    # --- the mug, tipped on its side ---------------------------------------
    # handle first (partly behind the body), a fat teal loop up top
    cv.arc(268, 648, 74, 58, 150, 430, 30, teal_dark)
    cv.arc(268, 648, 74, 58, 150, 430, 19, teal)
    # body: a cylinder from its base (left) to its open mouth (right)
    base_c, mouth_c = (216, 756), (392, 694)
    axis = (mouth_c[0] - base_c[0], mouth_c[1] - base_c[1])
    alen = math.hypot(*axis)
    perp = (-axis[1] / alen, axis[0] / alen)
    radius = 82
    b1 = (base_c[0] + perp[0] * radius, base_c[1] + perp[1] * radius)
    b2 = (base_c[0] - perp[0] * radius, base_c[1] - perp[1] * radius)
    m1 = (mouth_c[0] + perp[0] * radius, mouth_c[1] + perp[1] * radius)
    m2 = (mouth_c[0] - perp[0] * radius, mouth_c[1] - perp[1] * radius)
    cv.polygon([b1, m1, m2, b2], teal)
    # shading: darker underside, bright stripe along the top
    cv.polygon([(base_c[0] + perp[0] * 18, base_c[1] + perp[1] * 18),
                (mouth_c[0] + perp[0] * 18, mouth_c[1] + perp[1] * 18),
                m2, b2], teal_dark, alpha=120)
    hl1 = (base_c[0] + perp[0] * 52 + 14, base_c[1] + perp[1] * 52 - 4)
    hl2 = (mouth_c[0] + perp[0] * 52 - 10, mouth_c[1] + perp[1] * 52 + 4)
    cv.capsule(hl1, hl2, 22, teal_light, alpha=170)
    # a cream band painted round the mug, so its roll reads clearly
    band_c = (base_c[0] + axis[0] * 0.34, base_c[1] + axis[1] * 0.34)
    cv.capsule((band_c[0] + perp[0] * (radius - 9),
                band_c[1] + perp[1] * (radius - 9)),
               (band_c[0] - perp[0] * (radius - 9),
                band_c[1] - perp[1] * (radius - 9)),
               17, cream)
    # base disc and open mouth
    axis_ang = math.degrees(math.atan2(axis[1], axis[0]))
    cv.ellipse(base_c[0], base_c[1], 30, radius, teal_dark, rot=axis_ang)
    cv.ellipse(base_c[0], base_c[1], 20, radius - 16, teal, rot=axis_ang)
    cv.ellipse(mouth_c[0], mouth_c[1], 34, radius, cream, rot=axis_ang)
    cv.ellipse(mouth_c[0] + 4, mouth_c[1] - 1, 25, radius - 15,
               coffee_dark, rot=axis_ang)
    cv.ellipse(mouth_c[0] + 10, mouth_c[1] + 26, 12, 30,
               (255, 238, 205), alpha=90, rot=axis_ang)

    # coffee still pouring from the mouth down into the puddle
    cv.bezier((404, 722), (438, 762), (446, 800), (452, 842),
              17, coffee)
    cv.bezier((404, 722), (438, 762), (446, 800), (452, 842),
              7, (122, 76, 42))
    cv.ellipse(454, 848, 34, 12, coffee)
    cv.ellipse(454, 846, 20, 7, (255, 238, 205), alpha=90)

    # thin steam curls still rising off the spill
    for sx, sy in ((430, 668), (500, 700)):
        cv.bezier((sx, sy), (sx - 26, sy - 44), (sx + 28, sy - 78),
                  (sx - 6, sy - 126), 8, (255, 252, 244), alpha=105)
        cv.bezier((sx, sy), (sx - 26, sy - 44), (sx + 28, sy - 78),
                  (sx - 6, sy - 126), 3, (255, 255, 250), alpha=130)

    # (The wet paw prints were tried here; the foreground is too crowded
    # for them to read, so the coffee-stained front paw below carries
    # that part of the evidence instead.)

    # =======================================================================
    # THE CAT. Sitting bolt upright, paws together, innocence itself.
    # =======================================================================
    cat_x = 678

    # haunches and torso
    cv.ellipse(cat_x, 812, 196, 128, orange)                 # wide sitting base
    cv.ellipse(cat_x - 148, 830, 74, 92, orange, rot=18)     # left haunch
    cv.ellipse(cat_x + 148, 830, 74, 92, orange, rot=-18)    # right haunch
    cv.ellipse(cat_x, 646, 158, 196, orange)                 # torso
    cv.ellipse(cat_x, 700, 104, 158, cream)                  # cream chest/belly

    # tabby stripes down the flanks, kept inside the torso silhouette
    for sx, sy, bend in ((cat_x - 124, 552, -13), (cat_x - 140, 636, -14),
                         (cat_x - 134, 718, -12), (cat_x + 124, 552, 13),
                         (cat_x + 140, 636, 14), (cat_x + 134, 718, 12)):
        cv.bezier((sx, sy), (sx + bend, sy + 24), (sx + bend, sy + 48),
                  (sx, sy + 72), 14, orange_deep, alpha=215)
    # stripes on the haunches
    for sx, sy in ((cat_x - 196, 786), (cat_x + 196, 786)):
        cv.bezier((sx, sy), (sx + (18 if sx < cat_x else -18), sy + 30),
                  (sx + (18 if sx < cat_x else -18), sy + 58),
                  (sx, sy + 86), 14, orange_deep, alpha=215)

    # tail sweeping out to the right and curling round the front of the
    # haunch, tip resting beside the paws where everyone can see it
    cv.bezier((820, 770), (940, 806), (956, 896), (862, 928),
              54, orange_dark)
    cv.bezier((820, 770), (940, 806), (956, 896), (862, 928),
              42, orange)
    for tx, ty, tilt in ((902, 818, 14), (934, 872, 4), (906, 914, -16)):
        cv.capsule((tx - tilt, ty - 19), (tx + tilt, ty + 19),
                   13, orange_deep)

    # hind paws peeking out at the base, toes lined
    for px in (cat_x - 158, cat_x + 158):
        cv.ellipse(px, 912, 62, 30, cream)
        for toe in (-24, 0, 24):
            cv.capsule((px + toe, 894), (px + toe, 912), 4,
                       (216, 178, 148))

    # front legs: two neat parallel columns, pressed together like a
    # choirboy's hands. One paw, however, is stained with coffee.
    for lx in (cat_x - 44, cat_x + 44):
        cv.rounded_rect(lx - 34, 668, 68, 226, 32, orange)
        cv.rounded_rect(lx - 34, 668, 26, 226, 13, orange_dark, alpha=90)
        cv.ellipse(lx, 902, 40, 27, cream)                   # paw
        for toe in (-15, 15):
            cv.capsule((lx + toe, 886), (lx + toe, 904), 4, (216, 178, 148))
    cv.ellipse(cat_x - 52, 906, 24, 15, coffee, alpha=150)   # the stained paw
    cv.ellipse(cat_x - 34, 894, 12, 9, coffee, alpha=130)
    # leg stripes: two soft bands per leg, not a ladder
    for lx in (cat_x - 44, cat_x + 44):
        for ly in (742, 806):
            cv.capsule((lx - 27, ly), (lx + 27, ly + 5), 10,
                       orange_deep, alpha=185)

    # --- head, tilted ever so slightly --------------------------------------
    head_cx, head_cy, head_r = cat_x - 6, 392, 168
    # ears (left a touch higher: the tilt)
    for ex, ey, flip in ((head_cx - 118, head_cy - 118, -1),
                         (head_cx + 122, head_cy - 104, 1)):
        cv.polygon([(ex - 58 * flip, ey + 66), (ex + 16 * flip, ey - 92),
                    (ex + 66 * flip, ey + 52)], orange)
        cv.polygon([(ex - 30 * flip, ey + 44), (ex + 14 * flip, ey - 56),
                    (ex + 42 * flip, ey + 36)], pink)
        cv.polygon([(ex - 30 * flip, ey + 44), (ex + 14 * flip, ey - 56),
                    (ex + 4 * flip, ey + 40)], (250, 196, 196))
    cv.ellipse(head_cx, head_cy, head_r, head_r * 0.94, orange)
    cv.ellipse(head_cx - 118, head_cy + 66, 62, 52, orange)  # cheek fluff
    cv.ellipse(head_cx + 118, head_cy + 60, 62, 52, orange)
    # cream muzzle
    cv.ellipse(head_cx, head_cy + 84, 92, 66, cream)
    cv.ellipse(head_cx - 44, head_cy + 70, 48, 40, cream)
    cv.ellipse(head_cx + 44, head_cy + 70, 48, 40, cream)

    # forehead tabby stripes (the classic M)
    for ox, tilt in ((-58, -14), (-20, -5), (20, 5), (58, 14)):
        cv.bezier((head_cx + ox, head_cy - 148),
                  (head_cx + ox + tilt, head_cy - 112),
                  (head_cx + ox + tilt, head_cy - 88),
                  (head_cx + ox + tilt // 2, head_cy - 62),
                  14, orange_deep, alpha=225)
    # cheek stripes
    for sgn in (-1, 1):
        for oy in (6, 44):
            cv.bezier((head_cx + sgn * 158, head_cy + oy),
                      (head_cx + sgn * 126, head_cy + oy + 8),
                      (head_cx + sgn * 112, head_cy + oy + 14),
                      (head_cx + sgn * 96, head_cy + oy + 20),
                      11, orange_deep, alpha=210)

    # raised brows: pure, wounded innocence
    cv.arc(head_cx - 66, head_cy - 52, 44, 30, 195, 345, 10, orange_deep)
    cv.arc(head_cx + 66, head_cy - 58, 44, 30, 195, 345, 10, orange_deep)

    # THE EYES: enormous, shining, locked on the viewer (or sliding away)
    glance_dx = -21 if gaze == "glance" else 0
    for ex, ey in ((head_cx - 66, head_cy - 6), (head_cx + 66, head_cy - 12)):
        cv.ellipse(ex, ey, 47, 56, (255, 255, 255))          # sclera
        cv.ellipse(ex + glance_dx, ey + 2, 33, 43, (94, 158, 84))   # iris
        cv.ellipse(ex + glance_dx, ey + 2, 33, 43, (70, 128, 66), alpha=0)
        cv.ellipse(ex + glance_dx, ey + 3, 17, 30, (26, 22, 20))    # pupil
        cv.ellipse(ex + glance_dx - 11, ey - 18, 11, 14,
                   (255, 255, 255))                          # big highlight
        cv.ellipse(ex + glance_dx + 12, ey + 18, 6, 7,
                   (255, 255, 255), alpha=220)               # small highlight
        cv.arc(ex, ey, 47, 56, 180, 360, 7, ink)             # upper lid line

    # nose and the smallest, flattest mouth
    cv.polygon([(head_cx - 17, head_cy + 58), (head_cx + 17, head_cy + 58),
                (head_cx, head_cy + 78)], (232, 116, 128))
    cv.capsule((head_cx, head_cy + 78), (head_cx, head_cy + 90), 5,
               (196, 110, 104))
    cv.capsule((head_cx - 30, head_cy + 96), (head_cx + 30, head_cy + 96),
               6, ink)                                       # dead flat. Nothing.
    # faint blush, because of course
    cv.ellipse(head_cx - 112, head_cy + 62, 30, 17, pink, alpha=95)
    cv.ellipse(head_cx + 112, head_cy + 56, 30, 17, pink, alpha=95)

    # whiskers, fanned wide and trembling only slightly
    for sgn in (-1, 1):
        for wy, lift in ((52, -20), (72, 0), (92, 22)):
            cv.bezier((head_cx + sgn * 58, head_cy + wy),
                      (head_cx + sgn * 128, head_cy + wy + lift // 2),
                      (head_cx + sgn * 182, head_cy + wy + lift),
                      (head_cx + sgn * 224, head_cy + wy + lift + 8),
                      4, (255, 250, 240), alpha=235)

    # --- caption plate -------------------------------------------------------
    if caption_on:
        cv.rounded_rect(172, 928, 680, 74, 20, (90, 54, 30), alpha=70)
        cv.rounded_rect(166, 920, 680, 74, 20, (255, 250, 238), alpha=246)
        draw_text(cv, "I DID NOT TOUCH IT.", 506, 958, 42, ink, 7.5)

    return cv


# --------------------------------------------------------------------------
# Downsample 2x2 and encode as PNG by hand.
# --------------------------------------------------------------------------
def to_png_bytes(cv):
    raw = bytearray()
    buf = cv.buf
    for y in range(SIZE):
        raw.append(0)  # filter: none
        row0 = (2 * y) * W * 3
        row1 = (2 * y + 1) * W * 3
        for x in range(SIZE):
            i0 = row0 + 6 * x
            i1 = row1 + 6 * x
            raw.append((buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2)
            raw.append((buf[i0 + 1] + buf[i0 + 4]
                        + buf[i1 + 1] + buf[i1 + 4]) >> 2)
            raw.append((buf[i0 + 2] + buf[i0 + 5]
                        + buf[i1 + 2] + buf[i1 + 5]) >> 2)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    caption_on = os.environ.get("CAT_MUG_CAPTION", "1") != "0"
    # The sideways glance is the chosen final look, so it is what a plain
    # run (no environment switches set) produces; "stare" stays available
    # as an explicit variant, and anything unrecognised falls back to the
    # same final look rather than silently changing the picture.
    gaze = os.environ.get("CAT_MUG_GAZE", "glance").lower()
    if gaze not in ("stare", "glance"):
        gaze = "glance"

    png = to_png_bytes(draw_scene(caption_on, gaze))

    out_path = "/output/entry.png"
    try:
        os.makedirs("/output", exist_ok=True)
        with open(out_path, "wb") as fh:
            fh.write(png)
    except OSError:
        out_path = os.path.join(os.getcwd(), "entry.png")
        with open(out_path, "wb") as fh:
            fh.write(png)
    print("wrote %s (%d bytes, caption=%s, gaze=%s)"
          % (out_path, len(png), "on" if caption_on else "off", gaze))


if __name__ == "__main__":
    main()
