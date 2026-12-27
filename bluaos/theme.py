"""The look of Blu AOS: the design package's (~/bluaos-design/Blu_AOS_Implementation, design/tokens.json): a
deep navy canvas, panels a step lighter edged in a blue hairline, and one electric-blue accent.

Native widgets read these constants directly. Web screens get the same values as
CSS custom properties (var(--blu-accent) and friends), so the two layers can't drift.
"""

BACKGROUND = "#030A12"   # the canvas
SIDEBAR = "#04101E"      # the rail on the left
PANEL = "#071625"
SURFACE = "#0A1C30"      # one step up from a panel: a window's title bar, a hovered row, a pressed button
INPUT = "#071C30"        # a field's well
HAIRLINE = "#16344D"     # the edge of a panel, a row's rule
LINE_STRONG = "#22618E"  # an edge that is pressed, chosen, or under the pointer
GRID = "#103047"         # the HUD's fine grid
TEXT = "#F0F7FF"
TEXT_2 = "#A1B8CE"       # secondary text, and an icon at rest
TEXT_3 = "#6A859C"       # labels, captions, placeholders
FONT = "Inter"        # bundled (bluaos/data/fonts), so the type is the same on every machine: see bluaos/fonts.py
MONO = "IBM Plex Mono"   # numbers that are read as numbers: the technical figures
DEFAULT_ACCENT = "#139BFF"
ACCENT = DEFAULT_ACCENT  # Blu's colour, and the frame's. The user may change it: see set_accent().
ACCENT_SOFT = "#65C5FF"  # the accent where it is lit: a glow, a highlight

SUCCESS = "#37D5AA"
WARNING = "#F5BA5B"
DANGER = "#FB6980"  # a failure: the one colour that says something went wrong
LISTENING = "#FFA53D"  # the microphone is on: the top bar's one warm light (a phone marks a microphone in use so)
INDIGO = "#997DFF"

# The drawn icons (bluaos/data/icons) each have a colour of their own; a control that is switched on is
# lit in its icon's colour (bluaos.icons.tone), never in Blu's. Power's is the one the shell also needs
# by name: the three things power can do are drawn in it.
POWER = "#FF6378"
BATTERY = "#7CD6A0"       # a battery with charge in it (the set's green); a low one is in the failure colour
POWER_LIGHT = "#FF96A5"
SHADOW = "#000000"

# The clock is its own object, a vintage LED display, with its own palette.
CLOCK_BACKGROUND = "#000000"
CLOCK_LED = "#FF8A1F"   # warm orange: lit dots
CLOCK_TEXT = "#EDE6D8"  # off-white: the date line and the calendar

# The boot animation is the brand's own picture (the reference video, blu AOS.mp4): a sky that falls to night,
# a glass card, two soft rings. Its colours are fixed; they do not follow the accent.
BOOT_SKY = (  # top to bottom: (how far down, colour)
    (0.000, "#ACDFEB"), (0.111, "#74B0DA"), (0.222, "#4385CF"), (0.333, "#195CC2"),
    (0.444, "#123C7A"), (0.556, "#0B1F39"), (0.648, "#05090C"), (0.667, "#000000"), (1.000, "#000000"),
)
BOOT_GLASS_LIGHT = "#AFD0F6"   # the card: a pale tint, strongest at its lit corner
BOOT_INK = "#000002"           # "blu"
BOOT_PLATE = "#164C9B"         # the plate behind "AOS"
BOOT_PLATE_TEXT = "#FFFFFF"
BOOT_LABEL = "#9FB3CF"         # "Blu AOS 1" under the card, and the boot screen's quieter lines
BOOT_RING_LIGHT = "#BDD7EE"    # a ring where the light falls on it
BOOT_RING_MID = "#8DB0EA"
BOOT_RING_DEEP = "#4B79EC"     # and where it turns away

# Shutdown is a heads-up display (the design reference's console): a fine grid, a bracketed frame, a lit ring.
HUD_BACKGROUND = "#03070F"
HUD_GRID = "#1D4276"
HUD_LINE = "#2F8BFF"     # the frame, the ticks, the arcs
HUD_GLOW = "#8FD3FF"     # where they are brightest
HUD_TEXT = "#EAF6FF"


STILL = False   # reduced motion: nothing moves that does not have to (Settings > Appearance)


def set_still(still: bool) -> None:
    global STILL
    STILL = bool(still)


def set_accent(colour: str) -> None:
    """Change Blu's colour. Widgets read ACCENT when they paint or restyle, so this alone
    updates anything painted live; the owner of the preference restyles the rest."""
    global ACCENT
    ACCENT = colour


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_with_background(hex_colour: str) -> float:
    """WCAG contrast ratio of a #RRGGBB colour against the shell background."""
    a, b = _luminance(hex_colour), _luminance(BACKGROUND)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def css() -> str:
    """The palette as CSS custom properties on :root."""
    return (
        ":root{"
        f"--blu-background:{BACKGROUND};--blu-panel:{PANEL};--blu-surface:{SURFACE};--blu-hairline:{HAIRLINE};"
        f"--blu-text:{TEXT};--blu-accent:{ACCENT};--blu-danger:{DANGER};"
        f"--blu-sidebar:{SIDEBAR};--blu-input:{INPUT};--blu-line-strong:{LINE_STRONG};--blu-grid:{GRID};"
        f"--blu-text-2:{TEXT_2};--blu-text-3:{TEXT_3};--blu-accent-soft:{ACCENT_SOFT};"
        f"--blu-success:{SUCCESS};--blu-warning:{WARNING};--blu-indigo:{INDIGO};"
        "}"
        + ("*,*::before,*::after{animation:none!important;transition:none!important}" if STILL else "")
    )
