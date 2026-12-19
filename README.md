# Reddit Multi-Project SEO Automation

> An AI-powered pipeline that finds Reddit discussions where a brand can genuinely help, filters them by search intent with an LLM, drafts useful replies, and posts only the ones a person has approved. Google Sheets is the control panel.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Selenium](https://img.shields.io/badge/Selenium-4.21-43B02A?logo=selenium&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-0.2%2B-1C3C3C)
![Groq](https://img.shields.io/badge/Groq-LLM-F55036)
![Google Sheets](https://img.shields.io/badge/Google%20Sheets-API-34A853?logo=googlesheets&logoColor=white)
![Tests](https://img.shields.io/badge/tests-62%20passing-brightgreen)

---

## Table of contents

- [Why this project](#why-this-project)
- [How it works](#how-it-works)
- [Features](#features)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Usage](#usage)
- [Google Sheets layout](#google-sheets-layout)
- [Testing](#testing)
- [Design decisions](#design-decisions)
- [Responsible use](#responsible-use)

---

## Why this project

Reddit threads rank well on Google and are where people ask for honest recommendations. Joining those conversations with useful answers builds brand visibility, but finding the right threads by hand is slow. Keyword search returns many posts that *mention* a topic without actually *needing* help with it.

This project automates finding and judging threads, and keeps a person in charge of what gets posted:

- **Machines do** the searching, the intent-based relevance filtering and the first drafts.
- **People do** the reviewing and approving, in a Google Sheet.

---

## How it works

```mermaid
flowchart LR
    A[Keywords<br/>Project tab] -->|1. Fetch data| B[Reddit search<br/>past month]
    B --> C[Research tab<br/>title · subreddit · body · URL]
    C -->|2. Filter & answer| D{LLM relevance<br/>HIGH / MEDIUM / LOW}
    D -->|relevant| E[Draft reply<br/>with brand context]
    D -->|LOW| F[Marked not relevant<br/>+ reasoning]
    E --> G{Human review<br/>Approved = Yes?}
    G -->|3. Post| H[Reddit comment<br/>paced, round-robin]
    H -->|Comment permalink| C
```

| Step | What happens |
| :--- | :--- |
| **1. Fetch data** | Selenium (Edge) searches Reddit for each pending keyword, limited to the past month. It collects the post title, subreddit, URL and full text into the project's Research tab and skips posts already saved. |
| **2. Filter & answer** | One LLM call per post decides whether it really matches the searcher's intent. Relevant posts get a short, brand-aware draft reply. Irrelevant posts are marked `not relevant`, and the model's reasoning goes into `Notes`. |
| **3. Post answers** | Posts only replies marked `Approved = Yes`. It rotates between projects, types at a human pace, waits a random time between comments, and saves each comment's permalink. |

Option **0** runs steps 1 and 2 for every project. Each day it takes `ceil(total keywords / 25)` keywords, so the full list is covered in a 25-day cycle, and fetches 6–10 posts per keyword. When every keyword in a tab is done, the tab resets for the next cycle.

---

## Features

### Intent-based relevance filtering
The prompt (`prompts/filter_and_answer.txt`) tells the model to judge each post by **search intent, the user's actual need and how useful the post is**, not by how many keywords overlap. A post about a broader topic, a different audience or a different problem is rated **LOW**, however similar its wording. The company context is only a secondary factor.

### LLM fallback chain with token budgeting
- Models are tried in order: **`gpt-oss-120b` → `qwen3.8-27b` → `gpt-oss-20b`** on Groq, then a **local Ollama** model.
- Before each request, a budget for its input and output tokens is reserved with a **10% safety margin**. The tool then records the usage Groq actually reports.
- Usage per minute and per day (tokens and requests) is tracked in rolling windows and saved to `logs/groq_usage.json`, so the limits still apply after a restart.
- Groq's reset headers and model cooldowns are respected. Truncated responses or ones that fail validation fall through to the next model.

### Validated, structured output
Every response is parsed into a **Pydantic** model (`RedditFilterAnswerResponse`) and checked by `AnswerValidator` before anything is written to the sheet. If a response isn't valid JSON, it is repaired with LangChain's `OutputFixingParser`.

### Reliable comment posting
- A custom **JavaScript locator** (`composer_locator.js`) searches through Reddit's **shadow DOM** with a time limit to find the real comment box. It never mistakes a paragraph or a cached class name for the editor.
- Typing speed, typo rate and gaps between posts are all configurable. The app also scrolls the feed between posts, like a person reading.
- Approved replies are posted **round-robin across projects**, with a cap on posts per run.

### Sheets reliability
Each post is fully processed and saved before the next one starts. Failed writes are retried with the same result, and the run stops if writes keep failing. Cleaning the sheet deletes only `not relevant` rows, in one batch, and only in Research tabs.

---

## Tech stack

| Area | Tools |
| :--- | :--- |
| Language | Python 3.11+ |
| Browser automation | Selenium 4 (Edge for search, Chrome for posting), webdriver-manager |
| LLMs | Groq (GPT-OSS 120B / 20B, Qwen), Ollama (local), optional Gemini |
| LLM tooling | LangChain, Pydantic v2 |
| Data store / UI | Google Sheets via `gspread` and a service account |
| Config | `python-dotenv` |
| Tests | `unittest`, fully offline with mocks |

---

## Project structure

```
.
├── main.py                       # Interactive CLI menu and pipeline orchestration
├── config.py                     # Loads .env; sheet columns, statuses, pacing defaults
├── core/
│   ├── reddit_scraper.py         # Edge session, Reddit search, post-content extraction
│   └── sheets_manager.py         # Project discovery, Research tabs, batch updates, cleanup
├── llm/
│   ├── groq_fallback.py          # Multi-model Groq chain with token/request budgeting
│   ├── factory.py, base.py       # Provider interface + factory
│   ├── ollama.py                 # Local Ollama provider
│   └── gemini.py                 # Optional Gemini provider
├── modules/
│   ├── answer_generator/         # Step 2: relevance filter + draft reply, row by row
│   └── answer_poster/
│       ├── reddit_poster.py      # Step 3: session, human-paced typing, posting
│       └── composer_locator.js   # Shadow-DOM-aware comment box finder
├── validators/answer_validator.py
├── prompts/filter_and_answer.txt # The filtering + answering prompt
├── tests/                        # 62 offline unit tests
├── docs/USER_GUIDE.md            # Step-by-step guide for marketing teams
├── install.bat / run.bat         # One-click Windows setup and launch
├── requirements.txt
└── .env.example                  # Every setting, with placeholder values
```

---

## Getting started

### Prerequisites
- Python **3.11+**
- Microsoft Edge, used for searching, and Google Chrome, used for posting. Matching drivers are downloaded automatically by `webdriver-manager`.
- A Google Cloud **service account** with the Sheets API enabled, and your spreadsheet shared with its email address
- A [Groq API key](https://console.groq.com/keys), [Ollama](https://ollama.com/) running locally, or both
- A Reddit account

### Installation

**Windows (one click):**
```bat
install.bat
```

**Manual (any OS):**
```bash
git clone https://github.com/CoderShivamGusain/Reddit-Automation.git
cd Reddit-Automation
python -m venv venv
# Windows: venv\Scripts\activate   |   macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

### Credentials
1. `cp .env.example .env` and fill in your values.
2. Put your Google service-account key at `credentials/service_account.json`.
3. Share your spreadsheet with the service account's email address as an **Editor**.
4. If you use Ollama, pull a model first, for example `ollama pull qwen2.5:0.5b`.

> `.env`, `credentials/`, cookies, logs (including the Groq usage file) and `temp/` are all in `.gitignore`.

---

## Configuration

See [`.env.example`](.env.example) for every setting. The main ones:

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `SPREADSHEET_ID` | The Google Sheet that drives everything | — |
| `GROQ_API_KEY` | Turns on the Groq fallback chain | — |
| `GROQ_ENABLED` | Set to `false` to use only the local provider | on when a key is set |
| `GROQ_TPM` / `GROQ_TPD` | Token budget per minute / per day | `8000` / `200000` |
| `GROQ_RPM` / `GROQ_RPD` | Request budget per minute / per day | `30` / `1000` |
| `OLLAMA_MODEL` | Local model, also the final fallback | `qwen2.5:0.5b` |
| `MAX_POSTS_PER_RUN` | Most comments posted in one run | `12` |
| `INTER_POST_MIN/MAX_COOLDOWN_SEC` | Random gap between comments | `1200` / `2400` |
| `TYPE_MIN_DELAY` / `TYPE_MAX_DELAY` | Delay between typed characters (seconds) | `0.27` / `0.40` |
| `HEADLESS` | Run the search browser without a window | `true` |

The default limits match Groq's published free plan. Change them to fit your account.

---

## Usage

```bat
run.bat
```
or `python main.py`:

```
  0. Automate (1 and 2)
  1. Fetch Data (Option 1)
  2. Filter & Answers (Option 2)
  3. Post Answers (Option 3)
  5. Clear Irrelevant Rows (Clean Sheet)
  6. Exit
```

**A typical day:**
1. Run **0** to fetch and filter posts and draft replies for every project.
2. Review the `<Project> Research` tabs, edit drafts if needed, and set `Approved = Yes`.
3. Run **3** to post the approved replies.
4. Optionally run **5** to remove `not relevant` rows.

On the first run of Option 3, a browser opens the Reddit login page. Log in manually, then press **Enter** in the terminal. The session is saved for later runs.

---

## Google Sheets layout

**Project tab** (`<Project Name>`): `ID · Keyword · Status · Last Run · Notes` (Status: `Pending` → `Running` → `Completed` / `Error`)

**Config tab**: brand name and details, used as context for drafting replies.

**Research tab** (`<Project Name> Research`): created automatically

`Query ID · Keyword · Sub reddit · Post Title · Post Content · Answer · Approved · Reddit URL · Is Posted · Answer URL · Search Timestamp · Last Updated · Status · Notes`

Status moves through `fetched` → `filtered` / `not relevant` → `Posted` (or `Post Error`).

---

## Testing

```bash
python -m unittest discover -s tests
```

```
Ran 62 tests ... OK
```

The tests run fully offline with no network, accounts or sheets. They cover the Groq fallback order, token and request budgeting, rolling windows, cooldowns, a damaged usage file, truncated responses, validation fall-through, and the safe batch cleanup of Research tabs.

---

## Design decisions

- **Filter by intent, not keywords.** Matching keywords alone brings back many false positives on Reddit, so the LLM judges what the poster actually needs before writing anything.
- **Filter and draft in one call.** Relevance and the draft reply come from the same call, which halves LLM usage and keeps the reasoning consistent.
- **Usage is saved between runs.** Daily limits are tracked across restarts, so stopping and restarting the tool can't go over the quota.
- **One row at a time.** A crash or rate limit can lose at most one post's work, and the sheet always shows the true progress.

---

## Responsible use

This tool is built to add **genuinely helpful replies** that a person has approved, not to spam communities.

- Every comment needs a person to approve it in the sheet.
- Posts that don't match what the poster needs are filtered out before any reply is drafted.
- Login is manual. The app never stores or types your Reddit password.
- You are responsible for following [Reddit's User Agreement](https://www.redditinc.com/policies/user-agreement), its rules on spam and self-promotion, and each subreddit's own rules. Disclose your affiliation where a community requires it, and keep volumes low.

---

**Author:** [Shivam Gusain](https://github.com/CoderShivamGusain)
