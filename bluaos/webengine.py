"""The web engine's own flags, which QtWebEngine reads from QTWEBENGINE_CHROMIUM_FLAGS as it starts: set before the
application exists, by the shell (bluaos/__main__.py) and by the tests (tests/qt_support.py) alike.

Sound plays in the shell's own process, not in an audio process of the engine's: that process stayed after the page
that played had gone (Siam's ASUS: closing the Browser left 70 MiB of it, seen in Processes), and closing an app ends
all of it.
"""

import os

FEATURES_OFF = ("AudioServiceOutOfProcess",)


def with_features_off(flags: str, features: tuple[str, ...] = FEATURES_OFF) -> str:
    """`flags` with `features` turned off: added to a --disable-features already there (a second one would take the
    first's place), else as one of its own."""
    parts = flags.split()
    for i, part in enumerate(parts):
        if part.startswith("--disable-features="):
            have = [f for f in part.split("=", 1)[1].split(",") if f]
            parts[i] = "--disable-features=" + ",".join(have + [f for f in features if f not in have])
            return " ".join(parts)
    return " ".join(parts + ["--disable-features=" + ",".join(features)])


def prepare(environ=os.environ) -> None:
    environ["QTWEBENGINE_CHROMIUM_FLAGS"] = with_features_off(environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""))


def present_as_chrome(profile) -> None:
    """Every page Blu AOS's Browser opens sees current Chrome, as the engine underneath is (Chromium): its user agent
    without Qt's own "QtWebEngine/…" word, and Chrome among its brands. 6 Nov, the ASUS: WhatsApp Web refused the Browser
    ("WhatsApp works with Google Chrome 100+") though the engine is Chromium 134; Google's sign-in looks for the same."""
    profile.setHttpUserAgent(" ".join(part for part in profile.httpUserAgent().split()
                                      if not part.startswith("QtWebEngine/")))
    try:
        hints = profile.clientHints()
        versions = dict(hints.fullVersionList() or {})
        chromium = versions.get("Chromium") or hints.fullVersion()
        if chromium and "Google Chrome" not in versions:
            versions["Google Chrome"] = chromium
            hints.setFullVersionList(versions)
    except (AttributeError, RuntimeError, TypeError):
        pass                                          # an engine without client hints: the user agent is enough
