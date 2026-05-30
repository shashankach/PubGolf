import csv
import math
import os
import random
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "pub_golf.db"
CSV_PATH = BASE_DIR / "data" / "players_input.csv"

EVENT_NAME = "Pub Golf Test Night"
TARGET_TEAM_SIZE = 2
HOLE_COUNT = 9

# DEMO_HOLES = [
#     (1, "The Red Lion", 3, "Pint of beer (4-6% ABV)", 0, 0),
#     (2, "The Fox & Crown", 2, "Double shot", 0, 1),
#     (3, "The King's Arms", 3, "Pint of cider", 1, 0),
#     (4, "The White Hart", 4, "Strong pint (6-8% ABV)", 0, 0),
#     (5, "The Bell", 5, "Par five challenge: pint + double shot", 0, 1),
#     (6, "The Stag", 2, "Bottle of beer", 1, 0),
#     (7, "The Plough", 3, "Pint of lager", 0, 0),
#     (8, "The Rose", 2, "Single shot & mixer", 0, 0),
#     (9, "The Swan", 4, "Strong cider / ale", 0, 0),
# ]

DEMO_HOLES = [
    (1, "Down the Hatch", 3, "Pint of draft lager (cheap-draft house special)", 0, 0),
    (2, "The Four Faced Liar", 3, "Pint of Guinness", 0, 0),
    (3, "Johnny's Bar", 2, "Shot of well tequila (cash only)", 0, 1),
    (4, "Dear Strangers", 3, "Signature cocktail (the 'Angie')", 0, 0),
    (5, "Serpentine", 3, "Signature cocktail (the 'Serpentini' dirty martini)", 0, 0),
    (6, "Wilfie & Nell", 5, "Par five challenge: pint of Guinness + shot of Jameson", 0, 1),
    (7, "The Spaniard", 3, "Whiskey cocktail (Penicillin) or neat dram", 0, 0),
    (8, "WXOU Bar", 4, "Pint — strong ale (cash only)", 0, 0),
    (9, "Le Dive", 2, "Glass of natural wine or the Le Dive Martini", 0, 0),
]



def load_players(csv_path: Path):
    players = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = row["name"].strip()
            capacity = int(row["drinking_capacity"])
            players.append({"name": name, "capacity": capacity})
    return players


def choose_team_count(player_count: int, target_team_size: int) -> int:
    return max(2, math.ceil(player_count / target_team_size))


def build_team_slots(player_count: int, team_count: int):
    base = player_count // team_count
    extra = player_count % team_count
    return [base + (1 if i < extra else 0) for i in range(team_count)]


def assign_balanced_teams(players, team_count):
    shuffled = players[:]
    random.shuffle(shuffled)
    shuffled.sort(key=lambda p: p["capacity"], reverse=True)

    team_slots = build_team_slots(len(players), team_count)
    target_capacity = sum(p["capacity"] for p in players) / team_count
    target_size = len(players) / team_count
    alpha = 3

    teams = [
        {
            "team_number": i + 1,
            "members": [],
            "total_capacity": 0,
            "size": 0,
            "max_size": team_slots[i],
        }
        for i in range(team_count)
    ]

    for player in shuffled:
        best_team = None
        best_score = float("inf")
        for team in teams:
            if team["size"] >= team["max_size"]:
                continue
            projected_total = team["total_capacity"] + player["capacity"]
            projected_size = team["size"] + 1
            score = ((projected_total - target_capacity) ** 2) + alpha * ((projected_size - target_size) ** 2)
            if score < best_score:
                best_score = score
                best_team = team
        best_team["members"].append(player)
        best_team["total_capacity"] += player["capacity"]
        best_team["size"] += 1

    improved = True
    while improved:
        improved = False
        current_range = max(t["total_capacity"] for t in teams) - min(t["total_capacity"] for t in teams)
        for i in range(len(teams)):
            for j in range(i + 1, len(teams)):
                t1, t2 = teams[i], teams[j]
                for p1 in t1["members"]:
                    for p2 in t2["members"]:
                        new_t1 = t1["total_capacity"] - p1["capacity"] + p2["capacity"]
                        new_t2 = t2["total_capacity"] - p2["capacity"] + p1["capacity"]
                        other_totals = [teams[k]["total_capacity"] for k in range(len(teams)) if k not in (i, j)]
                        new_range = max([new_t1, new_t2] + other_totals) - min([new_t1, new_t2] + other_totals)
                        if new_range < current_range:
                            t1["members"].remove(p1)
                            t2["members"].remove(p2)
                            t1["members"].append(p2)
                            t2["members"].append(p1)
                            t1["total_capacity"] = new_t1
                            t2["total_capacity"] = new_t2
                            improved = True
                            current_range = new_range
                            break
                    if improved:
                        break
                if improved:
                    break
            if improved:
                break

    return teams


def reset_db(conn):
    cur = conn.cursor()
    cur.executescript(
        """
        DROP TABLE IF EXISTS score_entries;
        DROP TABLE IF EXISTS holes;
        DROP TABLE IF EXISTS players;
        DROP TABLE IF EXISTS teams;
        DROP TABLE IF EXISTS events;

        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE teams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            team_number INTEGER NOT NULL,
            team_name TEXT,
            capacity_total INTEGER DEFAULT 0,
            UNIQUE(event_id, team_number),
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE TABLE players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            preload_name TEXT,
            display_name TEXT,
            drinking_capacity INTEGER NOT NULL,
            joined INTEGER DEFAULT 0,
            UNIQUE(event_id, team_id, preload_name),
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(team_id) REFERENCES teams(id)
        );

        CREATE TABLE holes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            hole_number INTEGER NOT NULL,
            bar_name TEXT NOT NULL,
            par INTEGER NOT NULL,
            drink_rule TEXT NOT NULL,
            water_hazard INTEGER DEFAULT 0,
            bunker_hazard INTEGER DEFAULT 0,
            UNIQUE(event_id, hole_number),
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE TABLE score_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            hole_id INTEGER NOT NULL,
            sips INTEGER NOT NULL,
            penalty_strokes INTEGER DEFAULT 0,
            notes TEXT,
            final_score INTEGER NOT NULL,
            submitted_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(event_id, team_id, hole_id),
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(team_id) REFERENCES teams(id),
            FOREIGN KEY(hole_id) REFERENCES holes(id)
        );
        """
    )
    conn.commit()


def main():
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"Missing input CSV at {CSV_PATH}")

    players = load_players(CSV_PATH)
    team_count = choose_team_count(len(players), TARGET_TEAM_SIZE)
    teams = assign_balanced_teams(players, team_count)

    if DB_PATH.exists():
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    reset_db(conn)
    cur = conn.cursor()

    cur.execute("INSERT INTO events (name, status) VALUES (?, ?)", (EVENT_NAME, "live"))
    event_id = cur.lastrowid

    for team in teams:
        cur.execute(
            "INSERT INTO teams (event_id, team_number, team_name, capacity_total) VALUES (?, ?, ?, ?)",
            (event_id, team["team_number"], f"Team {team['team_number']}", team["total_capacity"]),
        )
        team_id = cur.lastrowid
        for member in sorted(team["members"], key=lambda x: x["name"]):
            cur.execute(
                """
                INSERT INTO players (event_id, team_id, preload_name, display_name, drinking_capacity, joined)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (event_id, team_id, member["name"], None, member["capacity"]),
            )

    for hole_number, bar_name, par, drink_rule, water_hazard, bunker_hazard in DEMO_HOLES[:HOLE_COUNT]:
        cur.execute(
            """
            INSERT INTO holes (event_id, hole_number, bar_name, par, drink_rule, water_hazard, bunker_hazard)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (event_id, hole_number, bar_name, par, drink_rule, water_hazard, bunker_hazard),
        )

    conn.commit()

    print(f"Created database: {DB_PATH}")
    print(f"Event: {EVENT_NAME}")
    print(f"Teams generated: {team_count}")
    print("\nAssignments:")
    for team in teams:
        members = ", ".join(f"{m['name']}({m['capacity']})" for m in sorted(team["members"], key=lambda x: x["name"]))
        print(f"  Team {team['team_number']} | total capacity={team['total_capacity']} | {members}")

    conn.close()


if __name__ == "__main__":
    main()
