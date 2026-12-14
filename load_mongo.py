import json
import os
import time
from datetime import date
from pathlib import Path

from database import Game, Review, open_database, save_deep, save_games, save_reviews

OUTPUT = Path(__file__).parent / "output"
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27018")
DB_NAME = os.getenv("DB_NAME", "gamestudio")
BATCH = 500

db = open_database(MONGO_URI, DB_NAME)
print("connected to", MONGO_URI, "| database", DB_NAME)

games = []
with open(OUTPUT / "games_clean.json", encoding="utf-8") as file:
    for row in json.load(file):
        if row.get("release_date"):
            row["release_date"] = date.fromisoformat(row["release_date"])
        games.append(Game(**row))
save_games(db, time.strftime("%Y-%m-%d %H:%M"), games)
print("games loaded:", len(games))

batch, total = [], 0
with open(OUTPUT / "reviews.jsonl", encoding="utf-8") as file:
    for line in file:
        batch.append(Review(**json.loads(line)))
        if len(batch) == BATCH:
            save_reviews(db, batch)
            total += len(batch)
            batch = []
if batch:
    save_reviews(db, batch)
    total += len(batch)
print("reviews loaded:", total)

with open(OUTPUT / "deep_games.json", encoding="utf-8") as file:
    deep = json.load(file)
for entry in deep:
    save_deep(db, entry)
print("studied games loaded:", len(deep))

print("in MongoDB:", {"games": db.games.count_documents({}), "game_stats": db.game_stats.count_documents({}),
                      "reviews": db.reviews.count_documents({}), "deep_games": db.deep_games.count_documents({})})
# exit code 1 = at least one genre is below target