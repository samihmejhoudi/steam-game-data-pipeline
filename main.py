import json
import logging
import os
import time
from pathlib import Path

from database import (check_games, clean_reviews, open_database, save_deep, save_games, save_json,
                      save_reviews)
from games import collect_games
from scraper import collect_reviews, make_driver

# ----- Settings (environment variables override the defaults; in Docker, compose.yaml sets them) -----
GENRES = os.getenv("GENRES", "action,adventure,rpg,simulation,strategy").lower().split(",")
PAGES_PER_GENRE = int(os.getenv("PAGES_PER_GENRE", "4"))            # 4 pages x 12 games = 48 games per genre
DEEP_PER_GENRE = int(os.getenv("DEEP_PER_GENRE", "8"))              # games whose reviews are collected, per genre
REVIEWS_PER_GAME = int(os.getenv("REVIEWS_PER_GAME", "150"))        # most recent English reviews per game
MIN_ENGLISH_REVIEWS = int(os.getenv("MIN_ENGLISH_REVIEWS", "500"))  # games below this are not visited
MAX_TRIES_PER_GENRE = int(os.getenv("MAX_TRIES_PER_GENRE", "16"))   # upper bound of games tried per genre
REFRESH_GAMES = os.getenv("REFRESH_GAMES", "false") == "true"       # true = read the game lists again
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27018")     # in Docker: mongodb://mongo:27017
DB_NAME = os.getenv("DB_NAME", "gamestudio")
TRIES = 3                                                            # attempts per game (slow page, browser crash)
PAUSE = 3                                                            # seconds between two games

OUTPUT = Path(os.getenv("OUTPUT_DIR", str(Path(__file__).parent / "output")))
OUTPUT.mkdir(parents=True, exist_ok=True)
GAMES_FILE = OUTPUT / "games.json"
DEEP_FILE = OUTPUT / "deep_games.json"
REVIEWS_FILE = OUTPUT / "reviews.jsonl"

# ----- Logging: time and level on each line, to the screen and to pipeline.log in the output folder -----
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                    handlers=[logging.StreamHandler(), logging.FileHandler(OUTPUT / "pipeline.log", encoding="utf-8")])
log = logging.getLogger("steam")


def load_json(path, default):
    """Read a JSON file, or return the default if it does not exist yet."""
    if path.exists():
        with open(path, encoding="utf-8") as file:
            return json.load(file)
    return default


def append_jsonl(path, models):
    """Append reviews at the end of a file, one JSON object per line."""
    with open(path, "a", encoding="utf-8") as file:
        for model in models:
            file.write(json.dumps(model.model_dump(mode="json"), ensure_ascii=False) + "\n")


def connect_mongo():
    """Return the database, or None if MongoDB is not available (the files in the output folder are still written)."""
    try:
        db = open_database(MONGO_URI, DB_NAME)
        log.info("MongoDB: connected (%s, database %s)", MONGO_URI, DB_NAME)
        return db
    except Exception as error:
        log.warning("MongoDB: not available (%s). Only the output files will be written.", type(error).__name__)
        return None


def to_mongo(db, label, function, *args):
    """Save to MongoDB when it is available. A MongoDB error is logged and never stops the run."""
    if db is None:
        return
    try:
        function(db, *args)
    except Exception as error:
        log.warning("MongoDB: saving %s failed (%s)", label, type(error).__name__)


def scrape_game(holder, game):
    """collect_reviews with up to TRIES attempts. Returns (name, raw reviews, status)."""
    for attempt in range(1, TRIES + 1):
        try:
            return collect_reviews(holder["driver"], game.app_id, REVIEWS_PER_GAME)
        except PermissionError as error:
            log.warning("game %s: %s", game.app_id, error)
            return game.name, [], "skipped: robots.txt"
        except Exception as error:
            log.warning("game %s: attempt %d failed (%s)", game.app_id, attempt, type(error).__name__)
            try:
                holder["driver"].save_screenshot(str(OUTPUT / "failure.png"))     # what the browser saw
            except Exception:
                pass
            try:
                holder["driver"].quit()
            except Exception:
                pass
            time.sleep(5 * attempt)                                                # growing wait: 5 s, 10 s, ...
            holder["driver"] = make_driver()                                       # restart the browser
    return game.name, [], "failed after tries"


def summarize():
    """Count the saved reviews per genre (reads the file, so the numbers are correct after a resume)."""
    counts = {}
    if REVIEWS_FILE.exists():
        with open(REVIEWS_FILE, encoding="utf-8") as file:
            for line in file:
                review = json.loads(line)
                row = counts.setdefault(review["genre"], {"reviews": 0, "negative": 0})
                row["reviews"] += 1
                row["negative"] += 0 if review["recommended"] else 1
    return counts


def run():
    run_id = time.strftime("%Y-%m-%d %H:%M")
    log.info("run %s: genres=%s | %d games read per genre | %d studied per genre | %d reviews each",
             run_id, GENRES, PAGES_PER_GENRE * 12, DEEP_PER_GENRE, REVIEWS_PER_GAME)
    db = connect_mongo()

    # ----- Part A: the games of each genre (wide) -----
    if GAMES_FILE.exists() and not REFRESH_GAMES:
        raw_games = load_json(GAMES_FILE, [])
        log.info("games: reusing %s (%d games)", GAMES_FILE.name, len(raw_games))
    else:
        raw_games = collect_games(GENRES, PAGES_PER_GENRE)
        with open(GAMES_FILE, "w", encoding="utf-8") as file:
            json.dump(raw_games, file, ensure_ascii=False, indent=2)
        log.info("games: collected %d games", len(raw_games))
    games, bad = check_games(raw_games)
    save_json(OUTPUT / "games_clean.json", games)
    to_mongo(db, "games", save_games, run_id, games)
    log.info("games: %d valid, %d invalid", len(games), len(bad))

    # ----- Part B: the reviews of the top games of each genre (deep) -----
    deep = load_json(DEEP_FILE, [])                       # games already processed (used to resume)
    done = {(entry["genre"], entry["app_id"]) for entry in deep}
    holder = {"driver": make_driver()}                    # one browser for the whole run (restarted after a crash)
    cache = {}                                            # a game listed in two genres is scraped once
    dropped_total = {}
    try:
        for genre in GENRES:
            candidates = sorted((game for game in games if game.genre == genre), key=lambda game: game.rank)
            mine = [entry for entry in deep if entry["genre"] == genre]
            ok = sum(1 for entry in mine if entry["status"].startswith("ok"))
            tried = len(mine)
            log.info("genre %s: %d candidates | already: %d ok of %d tried", genre, len(candidates), ok, tried)
            for game in candidates:
                if ok >= DEEP_PER_GENRE or tried >= MAX_TRIES_PER_GENRE:
                    break
                if (genre, game.app_id) in done:
                    continue
                if game.english_reviews is None or game.english_reviews < MIN_ENGLISH_REVIEWS:
                    continue                              # too few reviews: the game is not visited

                if game.app_id in cache:
                    name, raw_reviews, status = cache[game.app_id]
                else:
                    name, raw_reviews, status = scrape_game(holder, game)
                    cache[game.app_id] = (name, raw_reviews, status)
                    time.sleep(PAUSE)                     # pause between two games

                good, dropped = clean_reviews(raw_reviews, game.app_id, genre)
                append_jsonl(REVIEWS_FILE, good)              # saved in the file at once ...
                to_mongo(db, "reviews", save_reviews, good)   # ... and in MongoDB
                for reason, count in dropped.items():
                    dropped_total[reason] = dropped_total.get(reason, 0) + count
                entry = {"genre": genre, "app_id": game.app_id, "rank": game.rank,
                         "name": name or game.name, "status": status,
                         "reviews_scraped": len(raw_reviews), "reviews_kept": len(good), "dropped": dropped}
                deep.append(entry)
                with open(DEEP_FILE, "w", encoding="utf-8") as file:
                    json.dump(deep, file, ensure_ascii=False, indent=2)
                to_mongo(db, "deep game", save_deep, entry)
                tried += 1
                if status.startswith("ok"):
                    ok += 1
                log.info("%s #%d %s: %s | %d reviews kept of %d",
                         genre, game.rank, name or game.name, status, len(good), len(raw_reviews))
    finally:
        try:
            holder["driver"].quit()                       # always close the browser
        except Exception:
            pass

    # ----- Report -----
    counts = summarize()
    failed = 0
    for genre in GENRES:
        ok = sum(1 for entry in deep if entry["genre"] == genre and entry["status"].startswith("ok"))
        row = counts.get(genre, {"reviews": 0, "negative": 0})
        log.info("genre %s: %d/%d games studied | %d reviews | %d not recommended",
                 genre, ok, DEEP_PER_GENRE, row["reviews"], row["negative"])
        if ok < DEEP_PER_GENRE:
            failed += 1
    skips = {}
    for entry in deep:
        if not entry["status"].startswith("ok"):
            skips[entry["status"]] = skips.get(entry["status"], 0) + 1
    warnings = sum(1 for entry in deep if entry["status"] == "ok after content warning")
    log.info("skipped games, by reason: %s | content warnings opened: %d", skips or "none", warnings)
    log.info("reviews dropped by the cleaning rules (this run): %s", dropped_total or "none")
    if db is not None:
        try:
            log.info("MongoDB totals: %d games, %d reviews, %d studied games",
                     db.games.count_documents({}), db.reviews.count_documents({}), db.deep_games.count_documents({}))
        except Exception as error:
            log.warning("MongoDB: could not count documents (%s)", type(error).__name__)
    log.info("done: %d genre(s) below target", failed)
    return failed


# TODO: schedule a daily run to build a time series (game_stats keeps one entry per game and run).
if __name__ == "__main__":
    raise SystemExit(1 if run() else 0)                   # exit code 1 = at least one genre is below target