import json
import os
import re
import time

from bs4 import BeautifulSoup
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from scraper import allowed, make_driver

GENRES = os.getenv("GENRES", "action,adventure,rpg,simulation,strategy").lower().split(",")
PAGES_PER_GENRE = int(os.getenv("PAGES_PER_GENRE", "4"))      # 4 pages x 12 games = 48 games per genre
PAGE_SIZE = 12
MIN_RATINGS = PAGE_SIZE - 3                                    # wait for at least this many rating lines
LIST_URL = "https://store.steampowered.com/category/{genre}?flavor=contenthub_topsellers&l=english"

RATINGS = ("Overwhelmingly Positive|Very Positive|Mostly Positive|Positive|Mixed|"
           "Mostly Negative|Very Negative|Overwhelmingly Negative|Negative")
RATING = re.compile(rf"({RATINGS})\s*\(\s*([\d\s.,]+?)\s*English Reviews\s*\)", re.I)


def distinct_ids(box):
    """The different app ids linked inside a box."""
    ids = []
    for link in box.select('a[href*="/app/"]'):
        match = re.search(r"/app/(\d+)", link["href"])
        if match and match.group(1) not in ids:
            ids.append(match.group(1))
    return ids


def find_cards(soup):
    """One box per game of the list. Start at its description and climb
    while the parent box still holds only this game (one description, at most one game id)."""
    cards = []
    for desc in soup.select(".StoreSaleWidgetShortDesc"):
        node = desc
        while node.parent is not None:
            parent = node.parent
            if len(parent.select(".StoreSaleWidgetShortDesc")) > 1 or len(distinct_ids(parent)) > 1:
                break
            node = parent
        cards.append(node)
    return cards


def read_games(html, genre, start_rank=1):
    """The games of one genre page: one dict per game."""
    soup = BeautifulSoup(html, "lxml")
    games, seen = [], set()
    for card in find_cards(soup):
        ids = distinct_ids(card)
        if not ids or ids[0] in seen:
            continue                                   # no game, or already read
        seen.add(ids[0])

        text = card.get_text(" ", strip=True)
        rating = RATING.search(text)
        date = re.search(r"Release Date:?\s*(\d{1,2}\s+\w{3,}\s+\d{4})", text, re.I)
        price_box = card.select_one(".StoreSalePriceWidgetContainer")
        price_text = price_box.get_text(" ", strip=True) if price_box else ""
        amounts = re.findall(r"(\d+[.,]\d{2})\s*€", price_text)
        discount = re.search(r"-(\d+)\s*%", price_text)
        free = "free to play" in text.lower()

        name = ""
        for link in card.select('a[href*="/app/"]'):   # first link that has a name at its end
            slug = re.search(r"/app/\d+/([^/?]+)", link["href"])
            if slug:
                name = slug.group(1).replace("_", " ")
                break
        if not name:                                   # fallback: the alt text of a picture
            picture = card.select_one("img[alt]")
            name = picture["alt"].strip() if picture else ""

        games.append({
            "app_id": int(ids[0]),
            "rank": start_rank + len(games),
            "name": name,
            "genre": genre,
            "rating": rating.group(1) if rating else None,
            "english_reviews": int(re.sub(r"\D", "", rating.group(2))) if rating else None,
            "release_date": date.group(1) if date else None,
            "free": free,
            "price": 0.0 if free else (float(amounts[-1].replace(",", ".")) if amounts else None),
            "discount": int(discount.group(1)) if discount else 0,
            "tags": [tag.get_text(strip=True) for tag in card.select(".WidgetTag")],
        })
    return games


def page_url(genre, offset):
    url = LIST_URL.format(genre=genre)
    return url if offset == 0 else f"{url}&offset={offset}"


def count_ratings(driver):
    """How many 'English Reviews' texts are currently visible on the page."""
    return driver.execute_script("return document.body.innerText.split('English Reviews').length - 1")


def collect_games(genres, pages):
    """Open the top-sellers pages of each genre and read their games."""
    driver = make_driver()
    all_games = []
    try:
        for genre in genres:
            seen = set()
            for page in range(pages):
                offset = page * PAGE_SIZE
                url = page_url(genre, offset)
                if not allowed(url):
                    print("skipped (robots.txt):", url)
                    break
                driver.get(url)
                try:
                    WebDriverWait(driver, 20).until(
                        lambda d: len(d.find_elements(By.CSS_SELECTOR, ".StoreSaleWidgetShortDesc")) >= PAGE_SIZE)
                except TimeoutException:
                    print("warning: fewer than", PAGE_SIZE, "descriptions loaded:", url)
                try:
                    WebDriverWait(driver, 20).until(lambda d: count_ratings(d) >= MIN_RATINGS)
                except TimeoutException:
                    print("warning: fewer than", MIN_RATINGS, "rating lines loaded:", url)
                time.sleep(1)
                games = read_games(driver.page_source, genre, start_rank=offset + 1)
                new = [game for game in games if game["app_id"] not in seen]
                seen.update(game["app_id"] for game in new)
                rated = sum(1 for game in new if game["english_reviews"] is not None)
                print(f"{genre} offset={offset}: {len(games)} read, {len(new)} new, {rated} with rating")
                all_games.extend(new)
                if not new:
                    print("no new game: offset does not work for", genre, "- stop this genre")
                    break
                time.sleep(3)                          # pause between two pages
    finally:
        driver.quit()
    return all_games


if __name__ == "__main__":
    games = collect_games(GENRES, PAGES_PER_GENRE)
    os.makedirs("output", exist_ok=True)
    with open("output/games.json", "w", encoding="utf-8") as file:
        json.dump(games, file, ensure_ascii=False, indent=2)
    print("saved", len(games), "games in output/games.json")
    print("games with a review count:", sum(1 for game in games if game["english_reviews"] is not None), "of", len(games))
    print("games without a name:", sum(1 for game in games if not game["name"]))