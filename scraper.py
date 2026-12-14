import os
import re
import time
import urllib.request
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

REVIEWS_URL = "https://steamcommunity.com/app/{app_id}/reviews/?browsefilter=mostrecent&filterLanguage=english"
CARD = ".apphub_UserReviewCardContent"
USER_AGENT = "Mozilla/5.0 (compatible; ESILV-Lab-Student/1.0; educational use)"
_rules_cache = {}       # robots.txt rules, one entry per site, downloaded only once

# Steam's own button on a content warning (English or French), found by its text
GATE_BUTTON = (
    "//*[self::a or self::button or self::span]"
    "[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'view community hub')"
    " or contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'voir le hub')]"
)


# ---------- robots.txt ----------

def fetch_robots(site):
    """Download the robots.txt of a site, with our honest name tag."""
    request = urllib.request.Request(site + "/robots.txt", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read().decode("utf-8", errors="replace")


def rules_for_everyone(robots_text):
    """The Disallow paths of the group 'User-agent: *' (simple version, enough for Steam)."""
    disallow, in_group = [], False
    for line in robots_text.splitlines():
        line = line.split("#")[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            in_group = value == "*"
        elif key == "disallow" and in_group and value:
            disallow.append(value)
    return disallow


def rule_matches(rule, path):
    """Does a Disallow rule (with * wildcards) match this path?"""
    pattern = re.escape(rule).replace(r"\*", ".*")      # * means "anything"
    if pattern.endswith(r"\$"):                          # $ means "end of the address"
        pattern = pattern[:-2] + "$"
    return re.match(pattern, path) is not None


def allowed(url):
    """True if robots.txt lets a robot open this address."""
    parts = urlparse(url)
    site = f"{parts.scheme}://{parts.netloc}"
    if site not in _rules_cache:
        _rules_cache[site] = rules_for_everyone(fetch_robots(site))
    path = parts.path + ("?" + parts.query if parts.query else "")
    return not any(rule_matches(rule, path) for rule in _rules_cache[site])


# ---------- the browser ----------

def make_driver():
    """Chrome on this computer, or the Chrome of another container when SELENIUM_URL is set (Docker)."""
    options = webdriver.ChromeOptions()
    if os.getenv("HEADLESS", "false") == "true":
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1400,1000")
    options.add_argument("--lang=en-US")
    options.add_argument("--disable-backgrounding-occluded-windows")   # keep working when another window covers Chrome
    options.add_argument("--disable-renderer-backgrounding")
    options.add_argument("--disable-background-timer-throttling")
    options.add_argument(f"--user-agent={USER_AGENT}")
    selenium_url = os.getenv("SELENIUM_URL")
    if selenium_url:
        return webdriver.Remote(command_executor=selenium_url, options=options)
    return webdriver.Chrome(options=options)


def count_cards(driver):
    return len(driver.find_elements(By.CSS_SELECTOR, CARD))


def wait_for_cards(driver, seconds=10):
    """True if review boxes appear within a few seconds."""
    try:
        WebDriverWait(driver, seconds).until(lambda d: count_cards(d) > 0)
        return True
    except TimeoutException:
        return False


def scroll(driver, max_reviews):
    """Scroll down until we have max_reviews, or nothing new comes 3 times in a row."""
    misses = 0
    while count_cards(driver) < max_reviews and misses < 3:
        before = count_cards(driver)
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight)")
        try:
            WebDriverWait(driver, 10).until(lambda d: count_cards(d) > before)
            misses = 0
        except TimeoutException:
            misses += 1
        time.sleep(1)


# ---------- reading the reviews ----------

def number(text):
    """'1,859.2 hrs on record' -> 1859.2"""
    found = re.search(r"[\d,]*\.?\d+", text or "")
    return float(found.group().replace(",", "")) if found else None


def read_reviews(html):
    """Read every review box of the page. One dict per review."""
    reviews = []
    for card in BeautifulSoup(html, "lxml").select(CARD):
        title = card.select_one(".vote_header .title")
        hours = card.select_one(".vote_header .hours")
        date = card.select_one(".date_posted")
        body = card.select_one(".apphub_CardTextContent")
        helpful = card.select_one(".found_helpful")

        date_text = date.get_text(strip=True) if date else ""
        if date:
            date.extract()          # remove the date, so it is not part of the review text

        helpful_text = helpful.get_text(" ", strip=True) if helpful else ""
        found = re.search(r"([\d,]+) (?:person|people) found this review helpful", helpful_text)

        reviews.append({
            "recommended": title.get_text(strip=True) == "Recommended" if title else None,
            "hours": number(hours.get_text()) if hours else None,
            "date": date_text,
            "helpful": int(found.group(1).replace(",", "")) if found else 0,
            "text": body.get_text(" ", strip=True) if body else "",
        })
    return reviews


# ---------- one game: reviews, content warning ----------

def game_name(driver):
    """The name of the game, from the header of its reviews page (or the page title)."""
    header = driver.find_elements(By.CSS_SELECTOR, ".apphub_AppName")
    if header:
        return header[0].text.strip()
    parts = [part.strip() for part in driver.title.split("::")]
    parts = [part for part in parts if part and part.lower() not in ("steam community", "reviews")]
    return parts[0] if parts else ""


def is_gated(driver):
    """True if Steam shows its content warning instead of the reviews."""
    body = driver.find_element(By.TAG_NAME, "body").text.upper()
    return "CONTAINS CONTENT YOU HAVE ASKED NOT TO SEE" in body


def open_community_hub(driver):
    """Click Steam's own 'View Community Hub' button on a content warning (no birth date, no login).
    Returns True if the button was found and clicked."""
    buttons = [button for button in driver.find_elements(By.XPATH, GATE_BUTTON) if button.is_displayed()]
    if not buttons:
        return False
    driver.execute_script("arguments[0].click();", buttons[0])
    time.sleep(2)
    return True


def clickable_texts(driver):
    """For diagnosis: the texts of the links and buttons on the page."""
    texts = {element.text.strip() for element in driver.find_elements(By.CSS_SELECTOR, "a, button")}
    return sorted(text for text in texts if text)


def collect_reviews(driver, app_id, max_reviews):
    """The most recent English reviews of one game, with an existing browser.
    Returns (name, reviews, status): 'ok', 'ok after content warning', or 'skipped: <reason>'."""
    url = REVIEWS_URL.format(app_id=app_id)
    if not allowed(url):
        raise PermissionError(f"robots.txt does not allow {url}")     # no request is sent
    driver.get(url)
    status = "ok"
    if not wait_for_cards(driver):
        if not is_gated(driver):
            return game_name(driver), [], "skipped: no english review"
        if not open_community_hub(driver):
            return game_name(driver), [], "skipped: content warning, no button found"
        if not wait_for_cards(driver, 6):
            driver.get(url)                      # Steam has stored our choice: open the reviews address again
            if not wait_for_cards(driver):
                return game_name(driver), [], "skipped: content warning still blocks"
        status = "ok after content warning"
    scroll(driver, max_reviews)
    return game_name(driver), read_reviews(driver.page_source)[:max_reviews], status


if __name__ == "__main__":
    driver = make_driver()
    try:
        for app_id in (413150, 1091500):
            start = time.time()
            name, reviews, status = collect_reviews(driver, app_id, 30)
            print(app_id, name, "|", len(reviews), "reviews |", status, "|", round(time.time() - start), "s")
            if status.startswith("skipped: content warning"):
                print("   links and buttons on the page:", clickable_texts(driver))
    finally:
        driver.quit()