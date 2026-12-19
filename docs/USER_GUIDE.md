# Reddit Multi-Project Automation System — Marketing User Guide

## Groq filtering and drafting update

When `GROQ_API_KEY` is set in `.env`, Option 2 (including Option 0's drafting stage) tries
`openai/gpt-oss-120b`, then `qwen/qwen3.8-27b`, then `openai/gpt-oss-20b`, and finally the
existing local Ollama model. The higher-priority models are reconsidered for each row.
Set `GROQ_ENABLED=false` to return to the original provider flow.

The existing prompt template and answer validation rules are unchanged. Groq receives
the populated template plus the existing Pydantic format instructions and JSON schema.
Valid irrelevant results are saved immediately without asking another model.

Each row is fully processed and saved before the next starts. Sheet writes are retried
three times using the same result; persistent write failure stops the run. Cloud failures,
invalid answers, and insufficient budgets fall through to the next model. Local parsing
and repair behavior remains unchanged.

The tool reserves an estimated input/output budget with a 10% margin, records actual
reported usage, and respects model cooldowns. Limits default to 8,000 tokens/minute,
200,000 tokens/day, 30 requests/minute and 1,000 requests/day per model. Daily defaults
come from Groq's published free plan; adjust `.env` for your account if necessary.
`GROQ_MAX_COMPLETION_TOKENS=1024` includes reasoning tokens, not just the visible answer.
Truncated responses fall back to the next model.

Keep `logs/groq_usage.json` across restarts and run only one automation instance at a time.
The local accounting uses conservative rolling 60-second and 24-hour windows; API reset
headers also control availability. Other applications using the same Groq organization
can still cause rate-limit responses, which are handled through fallback. Prompt sizes
are estimated, so exact quota utilization is not guaranteed. A damaged or unwritable
usage file disables cloud requests for that run. No API key is stored in that file.

The older local-only description below describes the final fallback when Groq is enabled.

Welcome to the **Reddit Multi-Project Automation System**! This tool is designed to automate the manual work of keyword research, Reddit post sourcing, semantic relevance filtering, branded answer generation, and comment posting on Reddit.

No technical knowledge or coding is required to run this. Simply follow this guide to start, configure, and monitor your campaigns.

---

## 🚀 How to Run (Quick Start for Marketing Teams)

### 1. Daily Launch
Every day when you want to run the automation:
- Open the project folder.
- Double-click **`run.bat`**.
- This will open a black window (the Command Line Interface or CLI) showing the main menu.

### 2. Initial Setup (First Time Only)
If this is the first time you are running the project on your machine, double-click **`install.bat`** once. It will prepare the Python environment, check your Python installation, and install the required dependencies automatically.

---

## 🛠️ Main Menu Options Explained

When you launch the system using `run.bat`, you will be presented with a menu of 5 choices:

### Option 0: Automate (1 and 2)
- **What it does**: Automatically executes **Option 1: Fetch Data** and **Option 2: Filter & Answers** in sequence across all projects.
- **How it handles inputs**: 
  - **Selected Tabs**: Automatically targets `"all"` active sheets.
  - **Keywords count**: Calculates `math.ceil(total_keywords / 25)` to run a daily portion of your keywords (e.g. 3 keywords out of 60).
  - **Post Count Sourcing**: Automatically fetches between **6 and 10 random posts** per keyword.
  - **Reddit URL Duplicate Prevention**: Automatically checks your existing Research sheets and skips posts that have already been scraped in previous runs.
  - **Monthly Reset Cycle**: If a worksheet has 0 pending keywords (all have been processed and set to `fetched`/`Completed`/`Error`), the program automatically resets their status back to `Pending` so you can start your next monthly cycle from the beginning.
  - **Filtered & Answered**: Instantly executes Option 2 on all newly fetched posts.

### Option 1: Fetch Data
- **What it does**: Automatically launches an Edge browser window to search Reddit for the keywords in your project tab, applies search queries, and scrapes matching post titles, body contents, subreddits, and post URLs.
- **How it updates the sheet**: Appends all fetched posts to your `<Project Name> Research` tab with `Status = fetched`, `Answer` = blank, and `Approved = No`.

### Option 2: Filter & Answers
- **What it does**: Takes the keywords, titles, subreddits, and scraped body contents of your fetched posts 1-by-1, reads your client details from the `Config` tab, and submits them to the local LLM (Ollama). 
  - If the post is semantically related to your services (`HIGH` or `MEDIUM` relevance), the local AI writes a professional, branded response.
  - If the post is irrelevant (`LOW` relevance), the local AI filters it out.
- **How it updates the sheet**: 
  - For relevant posts: Sets `Status = filtered` and writes the generated draft into the `Answer` column.
  - For irrelevant posts: Sets `Status = not relevant`, clears the `Answer` cell, and writes the AI classification reasoning into the `Notes` column.

### Option 3: Post Answers
- **What it does**: Scans the Research tabs for rows where `Answer` is populated, `Status == "filtered"`, and you have set **`Approved = Yes`**. It opens Chrome, handles cookies (logging in manually once if cookies are missing or expired), simulates human scrolling/warmup, and types comments character-by-character at **50-60 WPM** (with typos and backspaces). Finally, it clicks Post, retrieves the comment permalink, and records it.
- **Note**: This option processes posts in a **round-robin order** across all selected worksheet tabs to evenly distribute posts and mimic natural human multi-tasking.
- **How it updates the sheet**: Sets `Is Posted` to `Yes`, `Status` to `Posted`, and records the direct link to your live comment in the `Answer URL` column.

### Option 4: Exit
- Closes the application.

---

## 📊 Google Sheets Mechanism

The system connects to your Google Sheet database. For each project tab, it uses a state machine to track rows.

```
[Option 1: Raw Keywords] 
       ↓ (Status = Pending)
[Option 1 CLI Run] → (Edge searches Reddit, scrapes posts, saves to Research tab)
       ↓ (Status = fetched, Answer = blank, Approved = No)
[Option 2 CLI Run] → (AI filters relevance, writes answer, updates Notes 1-by-1)
       ↓ (User reviews answers, changes Approved to "Yes")
[Option 3 CLI Run] → (Chrome types and posts comments, alternates tabs round-robin)
       ↓ (Status = Posted, Is Posted = Yes, Answer URL filled)
```

### 1. Input Tab Columns (`<Project Name>`)
- **ID**: Row identification number.
- **Keyword**: The base topic/phrase.
- **Status**: Controls what the script processes:
  - `Pending`: Sourced by Option 1 to search Reddit.
  - `Running` / `Completed` / `Error`: Automatic status markers set by the script.

### 2. Research Tab Columns (`<Project Name> Research`)
- **Post Title**: Sourced Reddit post title.
- **Reddit URL**: Web link to the Reddit post.
- **Content**: Sourced post text body content.
- **Answer**: The text box where Option 2 writes the draft answer.
- **Approved**: Must be changed by you from **`No`** to **`Yes`** to authorize Option 3 to post it.
- **Status**: Tracks research state (`fetched`, `filtered`, `not relevant`, `Posted`, `Post Error`).
- **Is Posted**: Set to `Yes` once Option 3 completes successfully.
- **Answer URL**: The direct web link to your live published comment on Reddit.

---

## 🤖 Changing the Local AI Model (Ollama)

The system uses **Ollama** running locally on your computer to process relevance filtering and write answers.

### How to change the active model:
1. Open the file **`config.py`** or your **`.env`** file.
2. Locate the line:
   ```python
   OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:0.5b").strip()
   ```
3. Change `"qwen2.5:0.5b"` to any other model name you have installed in Ollama (for example, `"llama3"`, `"mistral"`, or `"qwen2.5:3b"`).
4. If you want to download/pull a new model first, open your Windows command prompt and type:
   ```cmd
   ollama pull llama3
   ```
5. Save the file and restart `run.bat`. The script will immediately start using the new model.

---

## ⚠️ Important Rules for Non-Technical Users
- **Do not rename sheet tabs**: The script automatically maps tabs based on names (e.g. `Acme Marketing` and `Acme Marketing Research`). Renaming tabs will cause the script to miss your sheets.
- **Do not modify column names**: Column headers (such as `Answer`, `Approved`, `Status`, `Is Posted`, `Answer URL`) are case-sensitive. If spelled incorrectly, the script will fail to locate or update the cells.
- **Quit Ollama when not in use**: Local models consume system memory (RAM/GPU). If you encounter memory issues or slowness on your PC, quit the Ollama app from your Windows tray.
