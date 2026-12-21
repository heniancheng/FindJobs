from flask import Flask, render_template

from .. import storage


def create_app(database):
    storage.initialize(database)
    app = Flask(__name__)

    @app.get("/")
    def index():
        jobs, runs = storage.read_board(database)
        return render_template("index.html", jobs=jobs, runs=runs)

    return app
