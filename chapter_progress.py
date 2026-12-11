from flask import abort, g, render_template


def register_progress(app, db, people):
    @app.get("/progress")
    def progress():
        if g.person != "casey":
            abort(403)
        return render_template("progress.html", page="progress", people=people)
