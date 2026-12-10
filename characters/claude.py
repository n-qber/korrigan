"""Claude: the original terracotta block with four stubby legs."""
from characters import kit

NAME = "Claude"
HEIGHT = 10.0  # body height in units (music notes and z's float from the top of it)
ACCENT = kit.rgb("#D97757")  # colour of the music notes

BODY = kit.rgb("#D97757")
LIGHT = kit.rgb("#EB9C80")
SHADE = kit.rgb("#B45A3C")
OUTLINE = kit.rgb("#3A1E14")


def draw(cr, p):
    bw, bh = 14.0 * p["sx"], HEIGHT * p["sy"]
    x0, y0 = -bw / 2, -bh
    leg = p["leg"]

    legs = []
    for i, lx in enumerate((-5.6, -2.6, 1.0, 4.0)):
        lift = p["liftA"] if i % 2 == 0 else p["liftB"]
        legs.append((lx * p["sx"], -0.2, 1.6, max(0.4, leg - lift) + 0.2))

    def arm(side, r):
        ay = y0 + bh * 0.42 - r * 6.0
        ax = (x0 - 2.2 - r * 0.4) if side < 0 else (x0 + bw + 0.2 + r * 0.4)
        return (ax, ay, 2.0, 3.0)

    arms = [arm(-1, p["armL"]), arm(1, p["armR"])]
    body = [(x0, y0, bw, bh)]

    kit.outline(cr, legs + arms + body, OUTLINE)
    kit.rects(cr, legs, SHADE)
    kit.rects(cr, arms + body, BODY)
    kit.rects(cr, [(x0, y0, bw, 1.0), (x0, y0, 1.0, bh)], LIGHT)
    kit.rects(cr, [(x0, -1.3, bw, 1.3), (x0 + bw - 1.0, y0, 1.0, bh)], SHADE)

    if p["flip"] > 0.15:  # the face is on the front only (p["flip"] < 0 = seen from behind)
        cx = p["lookX"]
        ey = y0 + bh * 0.28
        bottom = kit.eyes(cr, p, (cx - 3.8, cx + 2.3), ey)
        kit.mouth(cr, p, cx, bottom + 1.0)
