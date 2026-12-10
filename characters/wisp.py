"""Wisp: a little ghost. No legs: it floats at leg height, and its hem ripples instead."""
from characters import kit

NAME = "Wisp"
HEIGHT = 12.0
ACCENT = kit.rgb("#9B87F5")

BODY = kit.rgb("#ECE8FA")
LIGHT = kit.rgb("#FFFFFF")
SHADE = kit.rgb("#B9AEDB")
OUTLINE = kit.rgb("#2B2340")
BLUSH = kit.rgb("#F2A7C3")


def draw(cr, p):
    bw, bh = 12.0 * p["sx"], HEIGHT * p["sy"]
    x0, y0 = -bw / 2, -bh

    # a rounded head made of pixel rows, then the sheet
    body = [(x0 + 2, y0, bw - 4, 1.0), (x0 + 1, y0 + 1, bw - 2, 1.0), (x0, y0 + 2, bw, bh - 2)]

    # the hem: four tails that ripple with the dance's "steps"
    tw = bw / 4
    hem = []
    for i in range(4):
        lift = p["liftA"] if i % 2 == 0 else p["liftB"]
        hem.append((x0 + i * tw + 0.25, -0.1, tw - 0.5, max(0.5, 1.8 - lift)))

    def arm(side, r):
        ay = y0 + bh * 0.5 - r * 4.5
        ax = (x0 - 1.6 - r * 0.3) if side < 0 else (x0 + bw - 0.4 + r * 0.3)
        return (ax, ay, 2.0, 2.2)

    arms = [arm(-1, p["armL"]), arm(1, p["armR"])]

    kit.outline(cr, body + hem + arms, OUTLINE)
    kit.rects(cr, arms + hem, SHADE)
    kit.rects(cr, body, BODY)
    kit.rects(cr, [(x0 + 1, y0 + 1, 2.0, 1.0), (x0, y0 + 2, 1.0, bh * 0.5)], LIGHT)
    kit.rects(cr, [(x0 + bw - 1.0, y0 + 2, 1.0, bh - 2)], SHADE)

    if p["flip"] > 0.15:
        cx = p["lookX"]
        ey = y0 + bh * 0.32
        bottom = kit.eyes(cr, p, (cx - 3.2, cx + 1.7), ey, height=2.6, color=OUTLINE)
        if p["happy"] > 0.5 or p["eye"] < 0.15:  # rosy cheeks when happy or asleep
            kit.rects(cr, [(cx - 4.6, bottom + 0.3, 1.6, 0.8), (cx + 3.1, bottom + 0.3, 1.6, 0.8)],
                      BLUSH)
        kit.mouth(cr, p, cx + 0.2, bottom + 0.8, OUTLINE)
