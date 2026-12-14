import hashlib
import json
import re
from datetime import date, datetime

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

# Steam rating labels mapped to a numeric scale (1 = worst, 9 = best).
RATING_SCORE = {
    "Overwhelmingly Negative": 1, "Very Negative": 2, "Negative": 3, "Mostly Negative": 4, "Mixed": 5,
    "Mostly Positive": 6, "Positive": 7, "Very Positive": 8, "Overwhelmingly Positive": 9,
}
# Labels Steam adds at the start of a review text. They are not part of the opinion.
LABELS = re.compile(r"^(?:\s*(?:Early Access Review|Product received for free|Product refunded))+", re.I)
MIN_TEXT = 3


# ---------- Dates ----------

def parse_day(text, today=None):
    """Convert 'Posted: 12 December', 'December 12', '3 March, 2025' or '26 Mar 2013' to a date.
    When the year is missing, use the current year, or the previous one if the date would be in the future."""
    today = today or date.today()
    text = re.sub(r"^\s*Posted:?\s*", "", text or "")
    words = re.sub(r"[,.]", " ", text).split()
    year = None
    if words and re.fullmatch(r"\d{4}", words[-1]):
        year = int(words.pop())
    if len(words) < 2:
        return None
    for year_try in ([year] if year else [today.year, today.year - 1]):
        for pattern in ("%d %B %Y", "%B %d %Y", "%d %b %Y", "%b %d %Y"):
            try:
                day = datetime.strptime(f"{words[0]} {words[1]} {year_try}", pattern).date()
            except ValueError:
                continue
            if year or day <= today:
                return day
    return None


# ---------- Models ----------

class Game(BaseModel):
    """A game of a genre ranking."""
    app_id: int = Field(gt=0)
    rank: int = Field(ge=1)
    name: str = ""
    genre: str = Field(min_length=1)
    rating: str | None = None
    rating_score: int | None = None
    english_reviews: int | None = Field(default=None, ge=0)
    release_date: date | None = None
    free: bool
    price: float | None = Field(default=None, ge=0)
    discount: int = Field(default=0, ge=0, le=100)
    tags: list[str] = []

    @field_validator("release_date", mode="before")
    @classmethod
    def read_release_date(cls, value):
        return parse_day(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def add_score(self):
        self.rating_score = RATING_SCORE.get((self.rating or "").title())
        return self


class Review(BaseModel):
    """A user review of a game."""
    app_id: int = Field(gt=0)
    genre: str
    recommended: bool
    hours: float | None = Field(default=None, ge=0)
    posted: date | None = None
    helpful: int = Field(default=0, ge=0)
    text: str = Field(min_length=MIN_TEXT)
    early_access: bool = False
    received_free: bool = False
    refunded: bool = False


# ---------- Cleaning ----------

def check_games(raw_games):
    """Raw games -> (valid games, invalid games). Each game is kept once per genre."""
    good, bad, seen = [], [], set()
    for raw in raw_games:
        key = (raw.get("genre"), raw.get("app_id"))
        if key in seen:
            continue
        seen.add(key)
        try:
            good.append(Game(**raw))
        except ValidationError:
            bad.append(raw)
    return good, bad


def mostly_latin(text):
    """True if at least 70 % of the letters are basic latin letters."""
    # TODO: replace with a proper language detector if more precision is needed.
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and sum(char.isascii() for char in letters) / len(letters) >= 0.7


def clean_reviews(raw_reviews, app_id, genre, today=None):
    """Raw reviews of one game -> (valid reviews, number of dropped reviews by reason)."""
    good, dropped, seen = [], {}, set()

    def drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    for raw in raw_reviews:
        text = raw.get("text") or ""
        head = text[:80].lower()
        flags = {"early_access": "early access review" in head,
                 "received_free": "product received for free" in head,
                 "refunded": "product refunded" in head}
        text = LABELS.sub("", text).strip()

        if raw.get("recommended") is None:
            drop("no thumb")
        elif len(text) < MIN_TEXT:
            drop("too short")
        elif not any(char.isalpha() for char in text):
            drop("no letters")
        elif not mostly_latin(text):
            drop("not english")
        elif (text, raw.get("date"), raw.get("hours")) in seen:
            drop("duplicate")
        else:
            seen.add((text, raw.get("date"), raw.get("hours")))
            try:
                good.append(Review(app_id=app_id, genre=genre, recommended=raw["recommended"],
                                   hours=raw.get("hours"), posted=parse_day(raw.get("date"), today),
                                   helpful=raw.get("helpful", 0), text=text, **flags))
            except ValidationError:
                drop("invalid")
    return good, dropped


# ---------- Files ----------

def save_json(path, models):
    """Save a list of Pydantic objects as a readable JSON file."""
    with open(path, "w", encoding="utf-8") as file:
        json.dump([model.model_dump(mode="json") for model in models], file, ensure_ascii=False, indent=2)


# ---------- MongoDB ----------

def open_database(uri, name):
    """Connect to MongoDB and return the database. Raises an error right away if MongoDB is not running."""
    from pymongo import MongoClient
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    return client[name]


def review_id(review):
    """Deterministic id of a review: the same review always gets the same id, so it is never stored twice."""
    key = f"{review.genre}|{review.app_id}|{review.posted}|{review.hours}|{review.text}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def save_games(db, run_id, games):
    """games: one document per game and genre (upsert). game_stats: one document per game, genre and run."""
    from pymongo import UpdateOne
    operations, history = [], []
    for game in games:
        key = f"{game.genre}:{game.app_id}"
        operations.append(UpdateOne(
            {"_id": key},
            {"$set": {**game.model_dump(mode="json"), "last_seen": run_id}, "$setOnInsert": {"first_seen": run_id}},
            upsert=True))
        history.append(UpdateOne(
            {"_id": f"{key}:{run_id}"},
            {"$set": {"genre": game.genre, "app_id": game.app_id, "run_id": run_id, "rank": game.rank,
                      "english_reviews": game.english_reviews, "rating_score": game.rating_score,
                      "price": game.price, "discount": game.discount}},
            upsert=True))
    if operations:
        db.games.bulk_write(operations, ordered=False)
        db.game_stats.bulk_write(history, ordered=False)


def save_reviews(db, reviews):
    """Store reviews with upsert: running again never creates duplicates."""
    from pymongo import UpdateOne
    operations = [UpdateOne({"_id": review_id(review)}, {"$set": review.model_dump(mode="json")}, upsert=True)
                  for review in reviews]
    if operations:
        db.reviews.bulk_write(operations, ordered=False)


def save_deep(db, entry):
    """Store the status of one studied game (upsert)."""
    db.deep_games.update_one({"_id": f"{entry['genre']}:{entry['app_id']}"}, {"$set": entry}, upsert=True)


# ---------- Quick self-check ----------

if __name__ == "__main__":
    # 1. Validate the saved games.
    with open("output/games.json", encoding="utf-8") as file:
        games, bad = check_games(json.load(file))
    print("games: valid", len(games), "| invalid", len(bad))
    print(games[0])

    # 2. Run the cleaning rules on a few sample reviews, one per rule.
    base = {"recommended": True, "hours": 12.0, "date": "Posted: 12 December", "helpful": 0}
    sample = [
        {**base, "text": "A* good game"},
        {**base, "text": ""},
        {**base, "text": "Early Access Review buggy but fun"},
        {**base, "text": "Product received for free its cool"},
        {**base, "text": "こんにちは"},
        {**base, "text": "A* good game"},
        {**base, "recommended": None, "text": "no thumb here"},
        {**base, "date": "Posted: 3 March, 2025", "text": "great"},
    ]
    good, dropped = clean_reviews(sample, 413150, "rpg", today=date(2026, 12, 12))
    print("reviews kept:", len(good), "| dropped:", dropped)
    for review in good:
        print("  ", review.posted, review.early_access, review.received_free, "|", review.text)