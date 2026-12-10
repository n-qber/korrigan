"""Small drawing helpers for characters: colours, pixel rectangles, eyes and mouths.

Everything is in "units": korrigan scales the canvas so that 1 unit is a chunky pixel.
"""

DEFAULT_OUTLINE = (0x3A / 255, 0x1E / 255, 0x14 / 255)
DEFAULT_EYE = (0x1C / 255, 0x12 / 255, 0x0E / 255)


def rgb(hex_color):
    """'#D97757' -> (0.85, 0.47, 0.34), the colour tuple cairo wants."""
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rects(cr, boxes, color, grow=0.0):
    """Fill rectangles (x, y, w, h) in one colour. `grow` pads every side (handy for outlines)."""
    cr.set_source_rgb(*color)
    for x, y, w, h in boxes:
        cr.rectangle(x - grow, y - grow, w + 2 * grow, h + 2 * grow)
    cr.fill()


def outline(cr, boxes, color=DEFAULT_OUTLINE, width=0.45):
    """Draw a dark outline behind a set of rectangles. Call it before filling them."""
    rects(cr, boxes, color, width)


def eyes(cr, p, xs, y, height=2.8, width=1.5, color=DEFAULT_EYE):
    """Two pixel eyes at x positions `xs`, top at `y`, following the pose:
    open, blinking/sleepy (p["eye"] between 0 and 1), closed (sleeping) or happy ^ ^."""
    eh = height * p["sy"]
    if p["happy"] > 0.5 and p["eye"] > 0.5:
        for ex in xs:  # ^ ^
            rects(cr, [(ex - 0.4, y + 1.0, 0.9, 0.9), (ex + 0.4, y + 0.2, 0.9, 0.9),
                       (ex + 1.2, y + 1.0, 0.9, 0.9)], color)
    elif p["eye"] > 0.15:
        h = eh * p["eye"]
        rects(cr, [(ex, y + (eh - h) / 2, width, h) for ex in xs], color)
    else:  # closed
        rects(cr, [(ex - 0.4, y + eh * 0.55, width + 0.8, 0.6) for ex in xs], color)
    return y + eh  # bottom of the eyes, to place a mouth under them


def mouth(cr, p, cx, y, color=DEFAULT_EYE):
    """A little 'oh' mouth that opens with p["mouth"] (0 = hidden)."""
    if p["mouth"] > 0.1:
        rects(cr, [(cx - 1.0, y, 2.0, 0.4 + 1.1 * p["mouth"])], color)
