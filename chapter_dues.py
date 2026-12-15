"""Entry point for saved chapter dues links."""

from flask import render_template


def register_dues(app, people):
    app.config["ATO_PORTAL_URL"] = "https://portal.ato.org/"

    @app.get("/budget")
    def budget():
        return render_template("budget.html", page="budget", people=people)

    @app.get("/dues")
    def dues():
        return render_template("dues.html", page="dues", people=people)
