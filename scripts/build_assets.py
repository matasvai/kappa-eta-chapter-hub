"""Copy the chapter artwork, fonts, and fictional academic demo into a Pages site."""
import argparse
from pathlib import Path
from shutil import copy2

ROOT = Path(__file__).resolve().parents[1]

# The academic app shares its browser modules at the site root. Its separate
# standalone shell lives under demo/, leaving index.html for the chapter Hub.
ACADEMIC_ROOT = (
    "ato-logo.png", "category-data.mjs", "category-ui.mjs", "celebrations.js",
    "checkpoint-calendar.js", "checkpoint-data.mjs", "checkpoint-ui.mjs",
    "credit-data.mjs", "credit-load-data.mjs", "credit-load-ui.mjs", "credit-ui.mjs",
    "faq-data.mjs", "faq-ui.mjs", "file-preview-ui.mjs", "hub-events.mjs",
    "hub-navigation.js", "hub-scholarship.mjs", "hub-ui.mjs", "hub.css",
    "leaderboard-data.mjs", "leaderboard-ui.mjs", "loading-cross.js", "loading-ui.js",
    "member-calendar.mjs", "picture-ui.mjs", "point-adjustment-data.mjs",
    "point-adjustment-ui.mjs", "portal-components.css", "profile-data.mjs",
    "profile-ui.mjs", "style.css", "syllabus-data.mjs", "syllabus-files.mjs",
    "syllabus-ui.mjs", "theme.css", "theme.js",
)
ACADEMIC_DEMO = (
    "app.js", "demo-canvas.mjs", "demo-domain.mjs", "demo-service.mjs",
    "hub-theme.css", "index.html", "style.css",
)
CHAPTER_STATIC = (
    "campus.webp", "chapter-icon-192.png", "chapter-icon-512.png",
    "fonts/dm-sans.ttf", "fonts/OFL.txt", "hub.css", "icons-LICENSE.txt",
    "icons.svg", "manifest.webmanifest", "progress.js", "appearance.js", "community.css",
)


def copy_assets(destination):
    for origin, target, names in (
        (ROOT / "scholarship", destination, ACADEMIC_ROOT),
        (ROOT / "scholarship/demo", destination / "demo", ACADEMIC_DEMO),
        (ROOT / "static", destination / "static", CHAPTER_STATIC),
    ):
        for name in names:
            output = target / name
            output.parent.mkdir(parents=True, exist_ok=True)
            copy2(origin / name, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    copy_assets(parser.parse_args().output)
