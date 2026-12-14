# GameStudio — Steam Games Data Engineering & Analytics

A Python data engineering and analytics project that collects Steam game and player-review data, validates and stores it in MongoDB, and analyzes player feedback to identify market opportunities and recurring problems across game genres.

## 1. Project Overview

The objective of this project is to build a data pipeline that helps a hypothetical game studio understand the Steam market.

The pipeline collects information about games and their player reviews, processes and validates the data, stores it in MongoDB, and performs analysis to answer questions such as:

- Which game genres attract the largest audiences?
- Which genres receive the most negative player feedback?
- What problems do players frequently report?
- What opportunities could a new game studio explore?

The project covers five genres:

- Action
- Adventure
- RPG
- Simulation
- Strategy

## 2. Architecture

The project follows a collection, processing, storage, and analysis workflow.

```text
              Steam
                |
                v
       Selenium Web Scraping
                |
                v
       BeautifulSoup Parsing
                |
                v
        Data Cleaning & Validation
                |
                v
             MongoDB
                |
                v
        Data Analysis & NLP
                |
                v
       CSV Reports and Charts
```

### Pipeline components

| Component | Responsibility |
|---|---|
| `main.py` | Orchestrates the complete scraping and data collection pipeline |
| `games.py` | Collects game information from Steam |
| `scraper.py` | Handles review scraping and browser automation |
| `database.py` | Manages MongoDB connections and database operations |
| `load_mongo.py` | Imports existing JSON and JSONL datasets into MongoDB |
| `analysis.py` | Performs exploratory analysis, sentiment analysis, and visualization |

## 3. Technologies

- **Python 3.12** — Main programming language
- **uv** — Python dependency and environment management
- **Selenium** — Browser automation
- **BeautifulSoup** — HTML parsing
- **Pydantic** — Data validation
- **MongoDB** — NoSQL data storage
- **Pandas / NumPy** — Data processing and analysis
- **VADER Sentiment** — Sentiment analysis
- **Matplotlib / Seaborn** — Data visualization
- **Docker / Docker Compose** — Containerization and service orchestration
- **Pytest** — Testing

## 4. Data Collection

The collection pipeline retrieves Steam games across five genres and collects player reviews for selected games.

The pipeline supports configurable parameters, including:

- Number of Steam pages collected per genre
- Number of games selected for deeper review collection
- Maximum number of reviews collected per game
- Minimum English-review requirements

The scraper uses Selenium with Chrome to access Steam pages and BeautifulSoup to parse the resulting HTML.

Collected data is cleaned and validated before being stored.

### Data validation

Pydantic is used to validate structured game data and help prevent invalid records from entering the database.

The pipeline also filters reviews based on language, text quality, and minimum content requirements.

## 5. MongoDB Storage

The project uses MongoDB to store the collected data in separate collections.

The main database contains:

| Collection | Records |
|---|---:|
| `games` | 240 |
| `game_stats` | 480 |
| `reviews` | 5,733 |
| `deep_games` | 40 |

These figures represent the dataset collected and imported during the project.

MongoDB is used to separate game metadata, statistics, player reviews, and deeper game-level analysis records.

## 6. Analysis and Findings

The analysis explores differences between genres using game statistics and player reviews.

Some findings from the collected dataset:

- **Action** games have the highest median review count, at 72,663.5.
- Action games also have the highest negative-review share, at 36.23%.
- Strategy follows with a negative-review share of 33.86%.
- Simulation has the lowest median review count, at 23,670.
- Bugs and crashes are recurring complaints in simulation games.
- Cheating is a notable complaint in action games.

### Sentiment analysis

VADER is used to estimate review sentiment.

In the evaluated dataset, VADER identified approximately 42% of the negative reviews. Agreement was approximately 79% among reviews that could be classified.

This highlights an important limitation: general-purpose sentiment analysis does not always capture the context and meaning of player feedback.

### Visualizations

Generated charts and analysis outputs are available in the `output/` directory.

They include genre-level comparisons, review analysis, and complaint-topic results.

## 7. Project Structure

```text
gamestudio/
│
├── main.py
├── games.py
├── scraper.py
├── database.py
├── load_mongo.py
├── analysis.py
│
├── pyproject.toml
├── uv.lock
├── requirements.txt
│
├── Dockerfile
├── .dockerignore
├── compose.yaml
├── compose.delivery.yaml
│
├── tests/
│
├── output/
│   ├── charts and visualizations
│   ├── games.json
│   ├── games_clean.json
│   ├── reviews.jsonl
│   ├── deep_games.json
│   ├── summary_by_genre.csv
│   └── complaint_topics.csv
│
└── README.md
```

## 8. Running the Project

### Requirements

- Docker Desktop
- Docker Compose

### Run with Docker Compose

Start MongoDB and Selenium Chrome:

```powershell
docker compose -f compose.delivery.yaml up -d mongo chrome
```

Run the complete scraping pipeline:

```powershell
docker compose -f compose.delivery.yaml run --rm scraper
```

The scraper connects to MongoDB through the Docker network and runs inside the prebuilt `gamestudio:1.0` image.

### Build the Docker image

```powershell
docker build -t gamestudio:1.0 .
```

### Import an existing dataset

For local execution with the required MongoDB service running:

```powershell
uv run python load_mongo.py
```

### Run analysis

```powershell
uv run python analysis.py
```

## 9. Configuration

The scraping pipeline supports environment-based configuration.

| Variable | Purpose |
|---|---|
| `MONGO_URI` | MongoDB connection string |
| `DB_NAME` | MongoDB database name |
| `SELENIUM_URL` | Selenium browser endpoint |
| `HEADLESS` | Enables or disables headless browser mode |
| `GENRES` | Genres to collect |
| `PAGES_PER_GENRE` | Number of Steam pages per genre |
| `DEEP_PER_GENRE` | Number of games selected for deeper review collection per genre |
| `REVIEWS_PER_GAME` | Maximum reviews requested per game |
| `MIN_ENGLISH_REVIEWS` | Minimum English-review target |
| `OUTPUT_DIR` | Directory used for generated output files |

## 10. Docker Deployment

The project includes a Docker image built with the official Astral `uv` image.

The delivery Compose configuration orchestrates three services:

- **MongoDB** — Persistent database storage
- **Selenium Chrome** — Browser automation service
- **GameStudio scraper** — Executes the Python pipeline

The MongoDB data is stored in a Docker named volume. The output directory is mounted to the host so generated files remain accessible after the container exits.

## 11. Limitations and Future Improvements

Potential improvements include:

- More robust Steam scraping and retry handling
- Better multilingual review classification
- More advanced topic modeling
- Improved sentiment analysis using transformer-based models
- Incremental data collection and scheduling
- Automated data-quality monitoring
- Additional tests for scraping, validation, and database operations

## 12. Project Goal

This project demonstrates an end-to-end data engineering workflow, from web scraping and data validation to database storage, natural language processing, and analytical reporting.

It combines data collection, backend engineering, containerization, and analytics to transform raw player feedback into information that can support product and market decisions.
