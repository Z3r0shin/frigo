"""A member's colour and the shades the board derives from it.

The member's own colour is the strongest shade (Accepté) and the dot; Nouveau is lighter, Fait a pastel, Refusé and
Échu washed out. Text on each shade is dark ink or white, whichever reads better (WCAG ratio at least 4.5).
"""
import colorsys
import re

INK = "#1f1b16"
WHITE = "#ffffff"
PAPER = "#fbf7f0"
HEX = re.compile(r"^#[0-9a-fA-F]{6}\Z")


def _rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _hex(rgb):
    return "#" + "".join(f"{round(max(0, min(1, v)) * 255):02x}" for v in rgb)


def _luminance(hex_color):
    def channel(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = map(channel, _rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _shade(hex_color, saturation, lightness):
    h, _, s = colorsys.rgb_to_hls(*_rgb(hex_color))
    return _hex(colorsys.hls_to_rgb(h, lightness, max(s, saturation) if saturation > 0.5 else saturation))


def text_on(background):
    """Ink or white, whichever contrasts more with the background."""
    return INK if contrast(INK, background) >= contrast(WHITE, background) else WHITE


def member_shades(member_color, chosen):
    """The member's chosen shades where given, derived ones for the rest; text colour picked for readability."""
    member_color = member_color if isinstance(member_color, str) and HEX.match(member_color) else ""
    chosen = chosen if isinstance(chosen, dict) else {}
    derived = shades(member_color)
    out = dict(derived)
    for key in ("new", "yes", "done", "no"):
        value = chosen.get(key)
        if isinstance(value, str) and HEX.match(value):
            out[key] = value.lower()
    out["dot"] = (member_color or out["new"]).lower()
    for key in ("new", "yes", "done", "no"):
        out[f"{key}_text"] = text_on(out[key])
        out[f"{key}_text_alt"] = PAPER if out[f"{key}_text"] == INK else INK
    return out


def shades(hex_color):
    """The four note shades, the dot, and the text colour for the strongest shade."""
    hex_color = hex_color if isinstance(hex_color, str) and HEX.match(hex_color) else "#4a7bd0"
    yes = hex_color.lower()
    return {
        "new": _shade(yes, 0.85, 0.74),
        "yes": yes,
        "done": _shade(yes, 0.80, 0.87),
        "no": _shade(yes, 0.30, 0.92),
        "dot": yes,
        "yes_text": text_on(yes),
        "yes_text_alt": PAPER if text_on(yes) == INK else INK,
    }


def ring(hex_color):
    """A parent's outline colour, and the name tab on it: the same colour with letters cut out of it.

    When neither light nor dark letters reach 4.5 on the exact colour, the tab alone is darkened until light
    letters do; the outline keeps the exact colour.
    """
    hex_color = (hex_color if isinstance(hex_color, str) and HEX.match(hex_color) else "#4a5568").lower()
    tab = hex_color
    h, lightness, s = colorsys.rgb_to_hls(*_rgb(hex_color))
    while max(contrast(PAPER, tab), contrast(INK, tab)) < 4.5 and lightness > 0.05:
        lightness -= 0.01
        tab = _hex(colorsys.hls_to_rgb(h, lightness, s))
    letters = PAPER if contrast(PAPER, tab) >= contrast(INK, tab) else INK
    return {"ring": hex_color, "ring_tab": tab, "ring_text": letters}
