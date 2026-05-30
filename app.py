import sqlite3
from pathlib import Path
from flask import Flask, flash, g, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "pub_golf.db"
SECRET_KEY = "local-dev-secret-key"

app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY


@app.template_filter("golf_score")
def golf_score(value):
    score = int(value or 0)
    if score > 0:
        return f"+{score}"
    return str(score)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def get_event():
    db = get_db()
    return db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()


def get_current_player():
    player_id = session.get("player_id")
    if not player_id:
        return None
    db = get_db()
    return db.execute(
        """
        SELECT p.*, t.team_number, t.team_name
        FROM players p
        JOIN teams t ON t.id = p.team_id
        WHERE p.id = ?
        """,
        (player_id,),
    ).fetchone()


def compute_player_roster(event_id):
    db = get_db()
    return db.execute(
        """
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name, p.preload_name) AS player_name,
            t.team_number,
            t.team_name
        FROM players p
        JOIN teams t ON t.id = p.team_id
        WHERE p.event_id = ? AND p.joined = 1
        ORDER BY t.team_number ASC, player_name ASC
        """,
        (event_id,),
    ).fetchall()


def compute_team_leaderboard(event_id):
    db = get_db()
    return db.execute(
        """
        SELECT
            t.id AS team_id,
            t.team_number,
            t.team_name,
            COALESCE(joined.joined_players, 0) AS joined_players,
            COALESCE(scores.total_score, 0) AS total_score,
            COALESCE(scores.holes_completed, 0) AS holes_completed
        FROM teams t
        LEFT JOIN (
            SELECT team_id, COUNT(*) AS joined_players
            FROM players
            WHERE event_id = ? AND joined = 1
            GROUP BY team_id
        ) AS joined ON joined.team_id = t.id
        LEFT JOIN (
            SELECT team_id, SUM(final_score) AS total_score, COUNT(*) AS holes_completed
            FROM score_entries
            WHERE event_id = ?
            GROUP BY team_id
        ) AS scores ON scores.team_id = t.id
        WHERE t.event_id = ?
        ORDER BY total_score ASC, holes_completed DESC, t.team_number ASC
        """,
        (event_id, event_id, event_id),
    ).fetchall()


def get_team_assignments(event_id):
    db = get_db()
    return db.execute(
        """
        SELECT
            t.team_number,
            t.team_name,
            t.capacity_total,
            COALESCE(p.display_name, p.preload_name) AS player_name,
            p.drinking_capacity
        FROM teams t
        LEFT JOIN players p ON p.team_id = t.id
        WHERE t.event_id = ?
        ORDER BY t.team_number ASC, p.drinking_capacity DESC, player_name ASC
        """,
        (event_id,),
    ).fetchall()


@app.route("/")
def index():
    event = get_event()
    player = get_current_player()
    if player:
        return redirect(url_for("dashboard"))
    db = get_db()
    teams = db.execute(
        "SELECT team_number, team_name, capacity_total FROM teams WHERE event_id = ? ORDER BY team_number ASC",
        (event["id"],),
    ).fetchall() if event else []
    return render_template("index.html", event=event, teams=teams)


@app.route("/join", methods=["GET", "POST"])
def join():
    event = get_event()
    if not event:
        flash("No event found. Run seed.py first.", "error")
        return redirect(url_for("index"))

    if get_current_player():
        flash("Leave your current session before joining again.", "error")
        return redirect(url_for("dashboard"))

    db = get_db()
    if request.method == "POST":
        display_name = request.form.get("display_name", "").strip()
        team_number_raw = request.form.get("team_number", "").strip()

        if not display_name or not team_number_raw.isdigit():
            flash("Enter a valid name and team number.", "error")
            return redirect(url_for("join"))

        team_number = int(team_number_raw)
        team = db.execute(
            "SELECT * FROM teams WHERE event_id = ? AND team_number = ?",
            (event["id"], team_number),
        ).fetchone()

        if not team:
            flash("That team number does not exist.", "error")
            return redirect(url_for("join"))

        player = db.execute(
            """
            SELECT * FROM players
            WHERE event_id = ? AND team_id = ? AND LOWER(preload_name) = LOWER(?)
            LIMIT 1
            """,
            (event["id"], team["id"], display_name),
        ).fetchone()

        if player:
            if player["joined"] == 1:
                session["player_id"] = player["id"]
                flash("Welcome back.", "success")
                return redirect(url_for("dashboard"))
            db.execute(
                "UPDATE players SET display_name = ?, joined = 1 WHERE id = ?",
                (display_name, player["id"]),
            )
            db.commit()
            session["player_id"] = player["id"]
            flash(f"Joined Team {team_number}.", "success")
            return redirect(url_for("dashboard"))

        flash("That name is not assigned to this team.", "error")
        return redirect(url_for("join"))

    teams = db.execute(
        "SELECT team_number, team_name FROM teams WHERE event_id = ? ORDER BY team_number ASC",
        (event["id"],),
    ).fetchall()
    return render_template("join.html", event=event, teams=teams)


@app.route("/teams")
def teams():
    event = get_event()
    if not event:
        return redirect(url_for("index"))
    assignments = get_team_assignments(event["id"])
    return render_template("teams.html", event=event, assignments=assignments)


@app.route("/rules")
def rules():
    event = get_event()
    return render_template("rules.html", event=event)


@app.route("/dashboard")
def dashboard():
    player = get_current_player()
    if not player:
        return redirect(url_for("join"))

    event = get_event()
    db = get_db()
    holes = db.execute(
        """
        SELECT h.*, se.sips, se.penalty_strokes, se.final_score, se.notes, se.submitted_at
        FROM holes h
        LEFT JOIN score_entries se
            ON se.hole_id = h.id
            AND se.team_id = ?
            AND se.event_id = h.event_id
        WHERE h.event_id = ?
        ORDER BY h.hole_number ASC
        """,
        (player["team_id"], event["id"]),
    ).fetchall()

    players = compute_player_roster(event["id"])
    team_board = compute_team_leaderboard(event["id"])
    return render_template(
        "dashboard.html",
        event=event,
        player=player,
        holes=holes,
        players=players,
        team_board=team_board,
    )


@app.route("/submit_score/<int:hole_id>", methods=["POST"])
def submit_score(hole_id):
    player = get_current_player()
    if not player:
        return redirect(url_for("join"))

    db = get_db()
    hole = db.execute(
        "SELECT * FROM holes WHERE id = ? AND event_id = ?",
        (hole_id, player["event_id"]),
    ).fetchone()
    if not hole:
        flash("Hole not found.", "error")
        return redirect(url_for("dashboard"))

    sips_raw = request.form.get("sips", "").strip()
    penalty_raw = request.form.get("penalty_strokes", "0").strip()
    notes = request.form.get("notes", "").strip()

    try:
        sips = int(sips_raw)
        penalty_strokes = int(penalty_raw or 0)
    except ValueError:
        flash("Scores must be whole numbers.", "error")
        return redirect(url_for("dashboard"))

    if sips < 1 or penalty_strokes < 0:
        flash("Enter a valid score.", "error")
        return redirect(url_for("dashboard"))

    final_score = (sips - hole["par"]) + penalty_strokes

    existing = db.execute(
        "SELECT id FROM score_entries WHERE event_id = ? AND team_id = ? AND hole_id = ?",
        (player["event_id"], player["team_id"], hole_id),
    ).fetchone()

    if existing:
        flash(f"Hole {hole['hole_number']} is already submitted for your team.", "error")
        return redirect(url_for("dashboard"))

    db.execute(
        """
        INSERT INTO score_entries (event_id, team_id, hole_id, sips, penalty_strokes, notes, final_score)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (player["event_id"], player["team_id"], hole_id, sips, penalty_strokes, notes, final_score),
    )
    flash(f"Submitted Hole {hole['hole_number']}.", "success")

    db.commit()
    return redirect(url_for("dashboard"))


@app.route("/leaderboard")
def leaderboard():
    event = get_event()
    if not event:
        return redirect(url_for("index"))
    players = compute_player_roster(event["id"])
    team_board = compute_team_leaderboard(event["id"])
    return render_template("leaderboard.html", event=event, players=players, team_board=team_board)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have left your player session.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    if not DB_PATH.exists():
        raise SystemExit("Database not found. Run `python seed.py` first.")
    app.run(debug=True)
