"""Who made Blu AOS: Settings › About's credits, the image's own records (os-release, the installer image's publisher),
and NOTICE.md.

Blu AOS and Blu are OceanBlu Technologies & Ventures Ltd.'s. Copyright and authorship are said wherever Blu AOS
says what it is.
"""

OWNER = "OceanBlu Technologies & Ventures Ltd."
YEAR = 2026
COPYRIGHT = f"© {YEAR} {OWNER} All rights reserved."
# The authors, in the owner's order; the role is a key of credits.role.* (en and bn), or "" for an author.
AUTHORS = (("Hasibul Alam Siam", "lead"), ("Sikhon", "visionary"), ("Rafid Sharker", ""), ("Shahriar", ""),
           ("All Mokite Khandaker Nayeem", ""))


# Parts that are not OceanBlu's, named with their makers and licences (Chrome for now).
THIRD_PARTY = (
    ("Worker framework", "Nous Research", "MIT", "/usr/lib/blu/worker/LICENSE"),     # underneath Blu's worker
    ("Google Chrome", "Google LLC", "Google Chrome Terms of Service", "/opt/google/chrome"),
)


def snapshot() -> dict:
    return {"owner": OWNER, "copyright": COPYRIGHT, "authors": [{"name": n, "role": r} for n, r in AUTHORS],
            "third_party": [{"name": n, "by": b, "licence": l, "where": w} for n, b, l, w in THIRD_PARTY]}
