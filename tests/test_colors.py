"""Member colours: the owner's exact shades are kept, text is readable on each, a parent's tab is readable."""
import re

from board import colors

HEX = re.compile(r"^#[0-9a-f]{6}$")
YELLOW = {"new": "#E2C71D", "yes": "#EED669", "done": "#F1DB7D", "no": "#AA9B65"}


def test_contrast_black_on_white_is_21():
    assert round(colors.contrast("#ffffff", "#000000"), 2) == 21


def test_text_on_picks_ink_on_light_and_white_on_dark():
    assert colors.text_on("#e2c71d") == colors.INK
    assert colors.text_on("#260bdf") == colors.WHITE


def test_chosen_shades_are_kept_exactly():
    s = colors.member_shades("#e2c71d", YELLOW)
    assert {k: s[k] for k in YELLOW} == {k: v.lower() for k, v in YELLOW.items()}
    assert s["dot"] == "#e2c71d"
    for key in YELLOW:
        assert s[f"{key}_text"] in (colors.INK, colors.WHITE)


def test_text_on_each_shade_is_the_more_readable_one():
    s = colors.member_shades("#260bdf", {"new": "#260bdf", "yes": "#7763F8", "done": "#9169EE", "no": "#7259A7"})
    for key in ("new", "yes", "done", "no"):
        other = colors.WHITE if s[f"{key}_text"] == colors.INK else colors.INK
        assert colors.contrast(s[f"{key}_text"], s[key]) >= colors.contrast(other, s[key])


def test_invalid_or_missing_shades_are_derived():
    s = colors.member_shades("#bc1383", {"yes": "red"})
    for key in ("new", "yes", "done", "no"):
        assert HEX.match(s[key])
    assert s["yes"] != "red"


def test_member_without_a_colour_still_gets_four_shades():
    s = colors.member_shades("", {})
    for key in ("new", "yes", "done", "no", "dot"):
        assert HEX.match(s[key])


def test_parent_outline_keeps_the_exact_colour_and_the_tab_is_readable():
    for parent in ("#688b23", "#6a34cb"):
        r = colors.ring(parent)
        assert r["ring"] == parent
        assert colors.contrast(r["ring_text"], r["ring_tab"]) >= 4.5


def test_tab_is_unchanged_when_already_readable():
    assert colors.ring("#6a34cb")["ring_tab"] == "#6a34cb"
