"""Personal color preferences for the Chapter Hub demo."""

import re

from flask import abort, flash, g, redirect, render_template, request, url_for


SURFACES = {
    "navy": (
        "dark",
        "#101725",
        "#1b283a",
        "#172336",
        "#e8eef7",
        "#aebbd0",
        "#35455c",
        "#203047",
        "#293a52",
        "#111d2c",
        "#586b83",
    ),
    "carbon": (
        "dark",
        "#15151a",
        "#22232a",
        "#191a20",
        "#f1eff7",
        "#c1bacb",
        "#41414e",
        "#292931",
        "#363541",
        "#19191f",
        "#6b6477",
    ),
    "forest": (
        "dark",
        "#0d1e1c",
        "#162c28",
        "#112421",
        "#edf7f1",
        "#aec6bb",
        "#36544d",
        "#1d382f",
        "#29453c",
        "#132622",
        "#57796c",
    ),
    "alpine": (
        "light",
        "#f3f7fc",
        "#ffffff",
        "#e7eff9",
        "#142a43",
        "#465a74",
        "#c1cfe0",
        "#eaf1fa",
        "#deeafa",
        "#ffffff",
        "#8196b0",
    ),
    "linen": (
        "light",
        "#f8f2e6",
        "#fffaf0",
        "#f2e7d3",
        "#352b20",
        "#655744",
        "#d8c8aa",
        "#f6ead7",
        "#ede0c9",
        "#fffaf1",
        "#9a876a",
    ),
}
SURFACE_TOKENS = (
    "color-scheme",
    "--ts-canvas",
    "--ts-surface",
    "--rail-surface",
    "--ts-ink",
    "--ts-muted-ink",
    "--ts-border",
    "--surface2",
    "--selected",
    "--input-surface",
    "--control-border",
)
PRESETS = {
    "chapter": ("Chapter gold", "navy", "#fdb144", "#bed7f7"),
    "vaporwave": ("Teal & tangerine", "forest", "#75e0d4", "#ffae68"),
    "orchid": ("Midnight orchid", "carbon", "#c7a2f8", "#b0c8ff"),
    "ember": ("Graphite ember", "carbon", "#ff8e79", "#ffcf8a"),
    "ocean": ("Deep ocean", "navy", "#83c9ff", "#80e5db"),
    "grove": ("Citrus grove", "forest", "#c3dd79", "#86dad7"),
    "daylight": ("Alpine blue", "alpine", "#235a98", "#126961"),
    "linen": ("Linen & rust", "linen", "#933c24", "#685799"),
}
DEFAULT = "chapter"
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")


def theme_values(preset, primary=None, secondary=None):
    _, surface, default_primary, default_secondary = PRESETS[preset]
    return {
        **dict(zip(SURFACE_TOKENS, SURFACES[surface], strict=True)),
        "--ts-accent": primary or default_primary,
        "--theme-secondary": secondary or default_secondary,
    }


def luminance(color):
    channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return sum(
        weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), linear)
    )


def theme_context(values):
    dark = values["color-scheme"] == "dark"
    # Move decorative/link accents toward the inks used for this surface. Keep
    # the selected RGB value intact on the primary fill and palette preview.
    neutral = "#ffffff" if dark else "#000000"
    primary = values["--ts-accent"]
    secondary = values["--theme-secondary"]
    on_primary = "#000000" if luminance(primary) > 0.179 else "#ffffff"
    return {
        **values,
        "--ts-on-accent": on_primary,
        "--theme-focus": f"color-mix(in srgb, {primary} 30%, {neutral})",
        "--lightblue": f"color-mix(in srgb, {secondary} 32%, {neutral})",
    }


def register_settings(app, db):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS personal_theme (
                person TEXT PRIMARY KEY, preset TEXT NOT NULL, primary_color TEXT, secondary_color TEXT
            );
        """)

    def preference():
        row = (
            db()
            .execute("SELECT * FROM personal_theme WHERE person=?", (g.person,))
            .fetchone()
        )
        return (
            (DEFAULT, None, None)
            if not row
            else (row["preset"], row["primary_color"], row["secondary_color"])
        )

    @app.context_processor
    def personal_theme():
        preset, primary, secondary = preference()
        if preset == DEFAULT and not (primary or secondary):
            return {"personal_styles": ""}
        values = theme_context(theme_values(preset, primary, secondary))
        return {
            "personal_styles": ";".join(
                f"{key}:{value}" for key, value in values.items()
            )
        }

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        if request.method == "POST":
            with db() as con:
                if request.form.get("action") == "reset":
                    con.execute(
                        "DELETE FROM personal_theme WHERE person=?", (g.person,)
                    )
                    flash("Chapter gold restored.")
                else:
                    preset = request.form.get("preset", "")
                    primary = request.form.get("primary", "")
                    secondary = request.form.get("secondary", "")
                    if preset not in PRESETS or not all(
                        HEX_COLOR.fullmatch(color) for color in (primary, secondary)
                    ):
                        abort(400)
                    _, _, default_primary, default_secondary = PRESETS[preset]
                    con.execute(
                        """INSERT INTO personal_theme VALUES(?,?,?,?)
                        ON CONFLICT(person) DO UPDATE SET preset=excluded.preset,
                        primary_color=excluded.primary_color, secondary_color=excluded.secondary_color""",
                        (
                            g.person,
                            preset,
                            None
                            if primary.lower() == default_primary
                            else primary.lower(),
                            None
                            if secondary.lower() == default_secondary
                            else secondary.lower(),
                        ),
                    )
                    flash("Appearance saved.")
            return redirect(url_for("settings"))
        preset, primary, secondary = preference()
        return render_template(
            "settings.html",
            page="settings",
            preset=preset,
            presets=PRESETS,
            values=theme_values(preset, primary, secondary),
            palette={name: theme_values(name) for name in PRESETS},
        )
