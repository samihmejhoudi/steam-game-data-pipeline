import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

OUTPUT = Path(__file__).parent / "output"
CHARTS = OUTPUT / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)
GENRES = ["action", "adventure", "rpg", "simulation", "strategy"]
sns.set_theme(style="whitegrid")
plt.rcParams["axes.grid.axis"] = "y"

# Words VADER scores as negative that are neutral in game reviews.
NEUTRAL_WORDS = [
    "kill", "kills", "killed", "killing", "war", "wars", "battle", "battles", "fight", "fights", "fighting",
    "shoot", "shooting", "shot", "death", "dead", "die", "dies", "dying", "dark", "scary", "horror", "brutal",
    "violent", "violence", "attack", "attacks", "enemy", "enemies", "weapon", "weapons", "gun", "guns", "bomb",
    "blood", "bloody", "gore", "hell", "crazy", "insane", "sick", "mad", "crime", "steal", "stealing", "evil",
    "demon", "demons", "monster", "monsters", "danger", "dangerous", "hard", "difficult", "challenge",
    "challenging", "tough", "punishing", "survival", "survive", "zombie", "zombies", "devil", "hunt", "hunting",
    "murder", "slay", "slaughter", "terrifying", "creepy", "fear",
]
# Gaming vocabulary missing from VADER (value between -4 and 4).
GAMING_WORDS = {
    "bug": -1.5, "bugs": -1.5, "buggy": -2.0, "glitch": -1.5, "glitches": -1.5, "glitchy": -2.0,
    "crash": -2.0, "crashes": -2.0, "crashing": -2.0, "lag": -1.5, "laggy": -2.0, "stutter": -1.5,
    "stuttering": -1.5, "unplayable": -3.0, "cheater": -2.5, "cheaters": -2.5, "cheating": -2.5,
    "hacker": -2.0, "hackers": -2.0, "pay2win": -2.5, "p2w": -2.5, "microtransaction": -2.0,
    "microtransactions": -2.0, "grindy": -1.5, "grind": -1.0, "repetitive": -1.5, "overpriced": -2.0,
    "refund": -1.0, "refunded": -1.5, "abandoned": -1.5, "addictive": 1.8, "masterpiece": 3.0, "goty": 2.5,
    "banger": 2.5, "peak": 2.0, "immersive": 2.0, "polished": 2.0, "worth": 1.5, "recommend": 2.0,
}
# Complaint topics: keyword families searched in the not-recommended reviews.
TOPICS = {
    "Bugs and crashes": r"\b(?:bug|bugs|buggy|glitch\w*|crash\w*|broken|freez\w*|unplayable)\b",
    "Performance": r"\b(?:lag|laggy|fps|stutter\w*|optimi[sz]\w*|performance|framerate|frame rate)\b",
    "Servers and connection": r"\b(?:servers?|disconnect\w*|connection|matchmaking|queues?|login)\b",
    "Cheaters": r"\b(?:cheat\w*|hack\w*|aimbot\w*|wallhack\w*|smurf\w*)\b",
    "Price and monetization": r"\b(?:pay to win|pay-to-win|p2w|pay2win|microtransaction\w*|monetiz\w*|overpriced|"
                              r"expensive|cash grab|greedy|paywall|dlc|refund\w*)\b",
    "Repetitive or grindy": r"\b(?:grind\w*|repetitive|boring|tedious|shallow)\b",
    "Content and updates": r"\b(?:content|updates?|endgame|end game|dead game|abandoned)\b",
    "Controls and interface": r"\b(?:controls?|ui|interface|camera|controller|keybind\w*|menus?)\b",
    "Balance and difficulty": r"\b(?:balance\w*|unbalanced|nerf\w*|overpowered|too hard|too easy|unfair)\b",
    "Toxic players": r"\b(?:toxic\w*|trolls?|griefers?|teammates)\b",
}


def save(fig, name):
    fig.tight_layout()
    fig.savefig(CHARTS / name, dpi=150)
    plt.close(fig)


def zscore(series):
    return (series - series.mean()) / series.std()


# ---------- Load ----------
games = pd.DataFrame(json.load(open(OUTPUT / "games_clean.json", encoding="utf-8")))
games["release_date"] = pd.to_datetime(games["release_date"], errors="coerce")
games["age_years"] = (pd.Timestamp.today().normalize() - games["release_date"]).dt.days / 365.25
reviews = pd.read_json(OUTPUT / "reviews.jsonl", lines=True)
reviews = reviews.drop_duplicates(subset=["genre", "app_id", "posted", "hours", "text"]).reset_index(drop=True)
reviews["negative"] = ~reviews["recommended"]
deep = pd.DataFrame(json.load(open(OUTPUT / "deep_games.json", encoding="utf-8")))

rated = games.dropna(subset=["english_reviews"])
scored = games.dropna(subset=["rating_score"])
paid = games[(~games["free"]) & games["price"].notna()]
print(f"games: {len(games)} | with a review count: {len(rated)} | reviews: {len(reviews)} | "
      f"unique games studied: {reviews['app_id'].nunique()}")

# ---------- Sentiment ----------
plain = SentimentIntensityAnalyzer()
fixed = SentimentIntensityAnalyzer()
for word in NEUTRAL_WORDS:
    fixed.lexicon[word] = 0.0
fixed.lexicon.update(GAMING_WORDS)
reviews["compound_plain"] = reviews["text"].map(lambda text: plain.polarity_scores(text)["compound"])
reviews["compound"] = reviews["text"].map(lambda text: fixed.polarity_scores(text)["compound"])


def agreement(scores):
    """Agreement with the thumb on reviews that are not neutral, share of reviews decided, negatives found."""
    decided = scores.abs() >= 0.05
    predicted = scores[decided] > 0
    accuracy = (predicted == reviews.loc[decided, "recommended"]).mean() * 100
    negatives_found = (scores[reviews["negative"]] <= -0.05).mean() * 100
    return accuracy, decided.mean() * 100, negatives_found


print("\n== Sentiment tool against the real thumbs ==")
for label, column in [("VADER plain", "compound_plain"), ("VADER + gaming words", "compound")]:
    accuracy, coverage, found = agreement(reviews[column])
    print(f"{label}: agrees with the thumb on {accuracy:.0f}% of the {coverage:.0f}% of reviews it can decide | "
          f"finds {found:.0f}% of the not-recommended reviews")
print(f"Baseline 'everything is positive': {reviews['recommended'].mean() * 100:.0f}% correct")

# ---------- Complaint topics ----------
negatives = reviews[reviews["negative"]]
topic_table = pd.DataFrame({
    genre: {topic: negatives[negatives["genre"] == genre]["text"].str.contains(pattern, case=False, regex=True).mean() * 100
            for topic, pattern in TOPICS.items()}
    for genre in GENRES
})

# ---------- Summary by genre ----------
by_genre = pd.DataFrame(index=GENRES)
by_genre["games_listed"] = games.groupby("genre").size()
by_genre["games_with_count"] = rated.groupby("genre").size()
by_genre["median_reviews"] = rated.groupby("genre")["english_reviews"].median()
by_genre["median_rating_1to9"] = scored.groupby("genre")["rating_score"].median()
by_genre["free_pct"] = games.groupby("genre")["free"].mean() * 100
by_genre["median_price_paid"] = paid.groupby("genre")["price"].median()
by_genre["median_age_years"] = games.groupby("genre")["age_years"].median()
by_genre["games_studied"] = deep[deep["status"].str.startswith("ok")].groupby("genre").size()
by_genre["reviews_n"] = reviews.groupby("genre").size()
by_genre["negative_n"] = reviews.groupby("genre")["negative"].sum()
by_genre["negative_pct"] = reviews.groupby("genre")["negative"].mean() * 100
by_genre["sentiment_mean"] = reviews.groupby("genre")["compound"].mean()
by_genre["opportunity"] = zscore(np.log10(by_genre["median_reviews"])) + zscore(by_genre["negative_pct"])
by_genre.round(2).to_csv(OUTPUT / "summary_by_genre.csv")
topic_table.round(1).to_csv(OUTPUT / "complaint_topics.csv")

# ---------- Charts ----------
fig, ax = plt.subplots(figsize=(8, 5))
sns.boxplot(data=rated, x="genre", y="english_reviews", order=GENRES, ax=ax, color="#9ecae1")
sns.stripplot(data=rated, x="genre", y="english_reviews", order=GENRES, ax=ax, color="#08519c", size=3, alpha=0.6)
ax.set_yscale("log")
ax.set_title("Demand: English reviews per game, by genre (log scale)")
ax.set_xlabel("")
ax.set_ylabel("English reviews")
save(fig, "01_demand_reviews_per_game.png")

fig, ax = plt.subplots(figsize=(8, 5))
sns.boxplot(data=scored, x="genre", y="rating_score", order=GENRES, ax=ax, color="#a1d99b")
ax.set_ylim(0.5, 9.5)
ax.set_title("Satisfaction: Steam rating by genre (1 = Overwhelmingly Negative, 9 = Overwhelmingly Positive)", fontsize=10)
ax.set_xlabel("")
ax.set_ylabel("Rating score")
save(fig, "02_rating_by_genre.png")

fig, axes = plt.subplots(1, 2, figsize=(10, 4.5))
free_share = by_genre["free_pct"]
axes[0].bar(free_share.index, free_share.values, color="#fdae6b")
axes[0].set_title("Free-to-play games (%)")
price = by_genre["median_price_paid"]
axes[1].bar(price.index, price.values, color="#fdd0a2")
axes[1].set_title("Median price of paid games (€)")
for ax in axes:
    ax.tick_params(axis="x", rotation=30)
save(fig, "03_price_and_free_to_play.png")

fig, ax = plt.subplots(figsize=(8, 5))
sns.boxplot(data=games, x="genre", y="age_years", order=GENRES, ax=ax, color="#bcbddc")
ax.set_title("Age of the games, by genre (years since release)")
ax.set_xlabel("")
ax.set_ylabel("Years")
save(fig, "04_age_of_games.png")

fig, ax = plt.subplots(figsize=(8, 6))
ax.scatter(by_genre["median_reviews"], by_genre["negative_pct"], s=400, color="#e6550d", alpha=0.7)
for genre, row in by_genre.iterrows():
    ax.annotate(genre, (row["median_reviews"], row["negative_pct"]), xytext=(0, 20),
                textcoords="offset points", ha="center", fontsize=11)
ax.axvline(by_genre["median_reviews"].median(), color="grey", linestyle="--")
ax.axhline(by_genre["negative_pct"].median(), color="grey", linestyle="--")
ax.set_xscale("log")
ax.set_xlim(20000, 95000)
ax.set_ylim(20, 41)
ax.set_xticks([25000, 35000, 50000, 70000])
ax.set_xticklabels(["25k", "35k", "50k", "70k"])
ax.minorticks_off()
ax.text(0.98, 0.98, "high demand, unhappy players", transform=ax.transAxes, ha="right", va="top", color="grey", fontsize=9)
ax.text(0.02, 0.98, "small market, unhappy players", transform=ax.transAxes, ha="left", va="top", color="grey", fontsize=9)
ax.text(0.98, 0.02, "high demand, happy players", transform=ax.transAxes, ha="right", va="bottom", color="grey", fontsize=9)
ax.text(0.02, 0.02, "small market, happy players", transform=ax.transAxes, ha="left", va="bottom", color="grey", fontsize=9)
ax.set_xlabel("Demand: median English reviews per game (log scale)")
ax.set_ylabel("Unhappy players: % of not-recommended reviews")
ax.set_title("Opportunity map by genre")
save(fig, "05_opportunity_map.png")

fig, ax = plt.subplots(figsize=(8, 5))
bars = ax.bar(by_genre.index, by_genre["negative_pct"], color="#fc9272")
for bar, count in zip(bars, by_genre["reviews_n"]):
    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.5, f"n={count}", ha="center")
ax.set_title("Share of not-recommended reviews, by genre")
ax.set_ylabel("%")
save(fig, "06_negative_share.png")

fig, ax = plt.subplots(figsize=(7, 5))
reviews["label"] = reviews["recommended"].map({True: "Recommended", False: "Not recommended"})
sns.boxplot(data=reviews, x="label", y="compound", order=["Not recommended", "Recommended"], ax=ax, color="#c7e9c0")
ax.set_title("Sentiment score (VADER + gaming words) against the real thumb")
ax.set_xlabel("")
ax.set_ylabel("Sentiment score (-1 to +1)")
save(fig, "07_sentiment_check.png")

fig, ax = plt.subplots(figsize=(9, 6))
sns.heatmap(topic_table, annot=True, fmt=".0f", cmap="Reds", ax=ax, cbar_kws={"label": "% of not-recommended reviews"})
ax.set_title("What not-recommended reviews complain about (a review can mention several topics)")
ax.set_ylabel("")
save(fig, "08_complaint_topics.png")

# ---------- Printed summary ----------
print("\n== Summary by genre ==")
print(by_genre.round(2).to_string())
print("\n== Complaint topics (% of not-recommended reviews that mention the topic) ==")
print(topic_table.round(0).astype(int).to_string())
best = by_genre["opportunity"].idxmax()
top_topics = topic_table[best].sort_values(ascending=False).head(3)
print(f"\nIn this sample, {best} combines the highest demand and unhappiness score "
      f"(opportunity index {by_genre.loc[best, 'opportunity']:.2f}).")
print("Most mentioned complaints in its not-recommended reviews: "
      + ", ".join(f"{topic} ({value:.0f}%)" for topic, value in top_topics.items()))
print("\nCharts saved in output/charts/")