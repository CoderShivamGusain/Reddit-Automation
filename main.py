"""
Reddit Multi-Project Automation System — Main Orchestrator CLI.

Menu options:
    0. Automate (1 and 2)
    1. Fetch Data           - search Reddit and save posts to the Research tab
    2. Filter & Answers     - LLM relevance filtering + draft replies
    3. Post Answers         - post approved replies at a human pace
    5. Clear Irrelevant Rows
    6. Exit
"""

import os
import time
import sys
import argparse
import logging
import random
from datetime import datetime

import config
from core.sheets_manager import SheetsManager
from core.reddit_scraper import RedditScraper
from modules.answer_generator.answer_generator import AnswerGenerator
from modules.answer_poster.reddit_poster import RedditPoster


def setup_logging():
    """Configures structured execution logging to both file and console."""
    os.makedirs("logs", exist_ok=True)
    log_format = '%(asctime)s [%(levelname)s] (%(name)s): %(message)s'
    
    # Configure root logger
    logging.basicConfig(
        level=logging.INFO,
        format=log_format,
        handlers=[
            logging.FileHandler("logs/execution.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout)
        ]
    )
    
    # Quieten third party libraries logs
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("selenium").setLevel(logging.WARNING)
    logging.getLogger("gspread").setLevel(logging.WARNING)
    logging.getLogger("google").setLevel(logging.WARNING)


def parse_tab_selection(selection_str: str, projects: list) -> list:
    """Parses selections like '1,2', '1-2', 'all' into a list of project names."""
    selection_str = selection_str.strip().lower()
    if selection_str == 'all':
        return projects
    
    selected_indices = []
    parts = selection_str.split(',')
    for part in parts:
        part = part.strip()
        if '-' in part:
            try:
                start, end = part.split('-')
                selected_indices.extend(range(int(start), int(end) + 1))
            except ValueError:
                pass
        else:
            try:
                selected_indices.append(int(part))
            except ValueError:
                pass
                
    selected_projects = []
    for idx in selected_indices:
        if 1 <= idx <= len(projects):
            selected_projects.append(projects[idx - 1])
            
    # Deduplicate selections preserving order
    seen = set()
    result = []
    for p in selected_projects:
        if p not in seen:
            seen.add(p)
            result.append(p)
            
    return result


def run_fetch_data(selected_projects: list, num_keywords: int = None, posts_per_keyword: int = 5):
    """
    Coordinates post fetching (Option 1) across selected project tabs
    using interleaved round-robin keyword retrieval.
    """
    sheets = SheetsManager()
    
    print("\nInitializing Reddit Scraper and fetching pending tasks...")
    
    # 1. Fetch pending keywords for selected projects
    pending_by_project = {}
    for project in selected_projects:
        pending_list = sheets.get_pending_keywords(project)
        if num_keywords is not None:
            pending_list = pending_list[:num_keywords]
        pending_by_project[project] = pending_list
        print(f"  Project '{project}': {len(pending_list)} pending keywords.")

    # 2. Interleave tasks in a round-robin order
    interleaved_tasks = []
    max_pending = max(len(rows) for rows in pending_by_project.values()) if pending_by_project else 0
    
    for i in range(max_pending):
        for project in selected_projects:
            if i < len(pending_by_project[project]):
                interleaved_tasks.append({
                    "project": project,
                    "keyword_row": pending_by_project[project][i]
                })
                
    if not interleaved_tasks:
        print("No pending keywords found to process.")
        return

    print(f"Total keyword tasks to execute in this run: {len(interleaved_tasks)}")
    
    # Initialize Edge Scraper
    scraper = RedditScraper(headless=config.HEADLESS)
    overall_summary = {p: {"processed": 0, "succeeded": 0, "failed": 0, "posts_fetched": 0} for p in selected_projects}
    
    try:
        scraper.start()
        scraper.warmup_session()
        
        for idx, task in enumerate(interleaved_tasks, start=1):
            project = task["project"]
            keyword_row = task["keyword_row"]
            keyword = keyword_row["keyword"]
            row_index = keyword_row["row_index"]
            query_id = keyword_row["id"]
            
            print(f"\n=== Task {idx}/{len(interleaved_tasks)} | Project: {project} ===")
            print(f"  -> Scraping keyword: {keyword}")
            
            # Mark original row as running
            sheets.update_input_row(project, row_index, config.STATUS_RUNNING, "Scraping posts on Reddit...")
            overall_summary[project]["processed"] += 1
            
            # Keyword-to-keyword thinking delay (8s to 18s) for keywords after the first one
            if idx > 1:
                thinking_delay = random.uniform(8.0, 18.0)
                print(f"     Mimicking thinking delay: Sleeping for {thinking_delay:.1f}s...")
                time.sleep(thinking_delay)
                
            try:
                # Retrieve existing post URLs in Research tab to avoid duplicate fetching
                existing_urls = sheets.get_existing_research_urls(project)
                
                # Search keyword on Reddit
                posts = scraper.search_keyword(keyword, limit=posts_per_keyword)
                print(f"     Found {len(posts)} post(s). Scraped from list, now fetching body contents...")
                
                scraped_rows = []
                for j, post in enumerate(posts, start=1):
                    post_url = post.get("url", "").strip()
                    if post_url in existing_urls:
                        print(f"     Skip: Post URL already exists in Research sheet: {post_url}")
                        continue
                        
                    print(f"     ({j}/{len(posts)}) Scraping: {post['title'][:60]}...")
                    scraper.fetch_post_content(post)
                    
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
                    scraped_rows.append({
                        "Query ID": query_id,
                        "Keyword": keyword,
                        "Sub reddit": post.get("subreddit", ""),
                        "Post Title": post.get("title", ""),
                        "Post Content": post.get("content", ""),
                        "Answer": "",
                        "Approved": "No",
                        "Reddit URL": post_url,
                        "Is Posted": "No",
                        "Answer URL": "",
                        "Search Timestamp": timestamp,
                        "Last Updated": timestamp,
                        "Status": config.STATUS_FETCHED,
                        "Notes": ""
                    })
                    # Add to local run set so we don't scrape duplicates in the same batch
                    existing_urls.add(post_url)
                    
                    # Random polite delay between loading different posts
                    scraper.random_delay(2.0, 5.0)
                    
                if scraped_rows:
                    sheets.append_research_rows(project, scraped_rows)
                    
                # Update original sheet status to fetched
                sheets.update_input_row(
                    project, 
                    row_index, 
                    config.STATUS_FETCHED, 
                    f"Fetched {len(posts)} posts from Reddit."
                )
                print(f"     Done: Successfully fetched {len(posts)} posts (Original row index: {row_index})")
                overall_summary[project]["succeeded"] += 1
                overall_summary[project]["posts_fetched"] += len(posts)
                
            except Exception as e:
                # Update status of original row to Error
                sheets.update_input_row(
                    project, 
                    row_index, 
                    config.STATUS_ERROR, 
                    f"Error: {str(e)[:200]}"
                )
                print(f"     ERROR processing keyword '{keyword}': {e}")
                overall_summary[project]["failed"] += 1
                
    finally:
        scraper.close()
        
    # Render final execution summary
    print("\n==========================================")
    print("      REDDIT FETCHING SUMMARY             ")
    print("==========================================")
    for project, summary in overall_summary.items():
        print(f"Project Tab: {project}")
        print(f"  - Keywords Attempted: {summary['processed']}")
        print(f"  - Succeeded: {summary['succeeded']}")
        print(f"  - Failed: {summary['failed']}")
        print(f"  - Posts Scraped & Saved: {summary['posts_fetched']}")
    print("==========================================")


def handle_fetch_data():
    """Interactively handles Option 1: Fetch Data from Reddit."""
    print("\n--- Option 1: Fetch Data (Reddit Keyword Scraper) ---")
    sheets = SheetsManager()
    projects = sheets.discover_projects()
    if not projects:
        print("No active project tabs discovered in the sheet.")
        return
        
    print("\nAvailable Tabs:")
    for idx, p in enumerate(projects, start=1):
        print(f"[{idx}] {p}")
        
    sel = input("\nSelect tabs (comma-separated numbers, e.g., '1,2' or 'all'): ")
    selected_projects = parse_tab_selection(sel, projects)
    
    if not selected_projects:
        print("Invalid selection. Returning to main menu.")
        return
        
    print(f"Selected tabs: {selected_projects}")
    
    try:
        num_keywords_str = input("Enter number of keywords to process per tab (leave empty for all pending): ").strip()
        num_keywords = int(num_keywords_str) if num_keywords_str else None
    except ValueError:
        print("Invalid number. Processing all pending keywords.")
        num_keywords = None
        
    try:
        posts_per_keyword_str = input("Enter number of posts to fetch per keyword [default 5]: ").strip()
        posts_per_keyword = int(posts_per_keyword_str) if posts_per_keyword_str else 5
    except ValueError:
        print("Invalid number. Defaulting to 5 posts per keyword.")
        posts_per_keyword = 5
        
    confirm = input(f"Confirm execution on {selected_projects}? (y/n): ").strip().lower()
    if confirm != 'y':
        print("Execution cancelled.")
        return
        
    run_fetch_data(selected_projects, num_keywords, posts_per_keyword)


def handle_filter_and_answers():
    """Interactively handles Option 2: Filter & Answers (Reddit Post Filter & Conversational AI)."""
    print("\n--- Option 2: Filter & Answers ---")
    sheets = SheetsManager()
    projects = sheets.discover_projects()
    if not projects:
        print("No active project tabs discovered in the sheet.")
        return
        
    print("\nAvailable Tabs:")
    for idx, p in enumerate(projects, start=1):
        print(f"[{idx}] {p}")
        
    sel = input("\nSelect tabs (comma-separated numbers, e.g., '1,2' or 'all'): ")
    selected_projects = parse_tab_selection(sel, projects)
    
    if not selected_projects:
        print("Invalid selection. Returning to main menu.")
        return
        
    print(f"Selected tabs: {selected_projects}")
    try:
        limit_str = input("Enter maximum posts to process per tab (leave empty for no limit): ").strip()
        limit = int(limit_str) if limit_str else None
    except ValueError:
        print("Invalid limit. Processing without limit.")
        limit = None
        
    confirm = input(f"Confirm execution on {selected_projects}? (y/n): ").strip().lower()
    if confirm != 'y':
        print("Execution cancelled.")
        return
        
    print("\nStarting Filter & Answer Generator...")
    generator = AnswerGenerator(sheets, allow_secondary_groq=True)
    overall_summary = {}
    
    for project in selected_projects:
        print(f"\nProcessing tab: {project} Research")
        
        def progress_callback(idx, total, status):
            print(f"  [{idx}/{total}] Posts -> {status}")
            
        summary = generator.process_project_tab(
            project, 
            max_questions=limit, 
            progress_callback=progress_callback
        )
        overall_summary[project] = summary
        
    # Print execution summary
    print("\n==========================================")
    print("      FILTER & ANSWER SUMMARY             ")
    print("==========================================")
    for project, summary in overall_summary.items():
        print(f"Sheet: {project} Research")
        print(f"  - Posts Attempted: {summary['processed']}")
        print(f"  - Succeeded (Filtered & Answered): {summary['succeeded']}")
        print(f"  - Not Relevant (Filtered Out): {summary['not_relevant']}")
        print(f"  - Failed (Errors): {summary['failed']}")
    print("==========================================")


def run_post_answers(selected_projects: list, limit: int = 12):
    """
    Automates posting approved answers to Reddit posts (Option 3).
    Executes in a round-robin order across selected worksheets.
    Enforces max 12 posts per run, 20-40 mins inter-post cooldown, and 2-4 mins feed browsing.
    """
    # Enforce maximum cap of 12 posts per run
    max_cap = getattr(config, "MAX_POSTS_PER_RUN", 12)
    limit = min(limit, max_cap)
    
    sheets = SheetsManager()
    
    # 1. Fetch approved rows for all selected projects
    project_queues = {}
    total_approved = 0
    for project in selected_projects:
        approved_rows = sheets.get_approved_research_rows_for_reddit(project)
        if approved_rows:
            project_queues[project] = approved_rows
            total_approved += len(approved_rows)
            print(f"  Project '{project} Research': {len(approved_rows)} approved answers ready for posting.")
        else:
            print(f"  Project '{project} Research': 0 approved answers.")
            
    if total_approved == 0:
        print("\nNo approved answers (Approved = 'Yes', Is Posted = 'No') found in any selected tab.")
        return
        
    print(f"\nFound {total_approved} total approved answer(s) across selected projects.")
    
    # 2. Build round-robin sequence (capped at limit, max 12)
    round_robin_sequence = []
    queues_active = {p: list(q) for p, q in project_queues.items()}
    
    while any(queues_active.values()) and len(round_robin_sequence) < limit:
        for project in list(queues_active.keys()):
            if len(round_robin_sequence) >= limit:
                break
            queue = queues_active[project]
            if not queue:
                del queues_active[project]
                continue
            row_data = queue.pop(0)
            round_robin_sequence.append((project, row_data))
            
    if not round_robin_sequence:
        print("No posting sequence could be constructed.")
        return
        
    print(f"Execution plan: Will post {len(round_robin_sequence)} answer(s) in round-robin order (Max per run: {max_cap}).")
    
    # 3. Instantiate Chrome WebDriver session
    poster = None
    posted_count = 0
    failed_count = 0
    
    try:
        poster = RedditPoster()
        target_link_maps = {}
        
        for idx, (project, row) in enumerate(round_robin_sequence, start=1):
            post_url = row.get("reddit_url")
            answer_text = str(row.get("answer", "")).strip()
            row_idx = row.get("row_index")
            kw = str(row.get("keyword", "")).strip().lower()
            
            # Ensure target page link from original tab is appended if missing
            if not any(phrase in answer_text.lower() for phrase in ["visit their website", "visit there website", "visit our website"]):
                if project not in target_link_maps:
                    target_link_maps[project] = sheets.get_target_link_map(project)
                target_url = target_link_maps[project].get(kw, "")
                if target_url:
                    answer_text = f"{answer_text}\n\nFor more information, visit their website - {target_url}"
            
            print(f"\n[{idx}/{len(round_robin_sequence)}] Posting for tab '{project}' (Row {row_idx}):")
            print(f"  Post URL: {post_url}")
            print(f"  Answer: {answer_text[:80]}...")
            
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            
            try:
                # Execute posting flow
                comment_url = poster.post_comment(post_url, answer_text)
                
                # Write back success to Google sheet
                sheets.update_research_rows_batch(project, [{
                    "row_index": row_idx,
                    "updates": {
                        "Is Posted": "Yes",
                        "Status": "Posted",
                        "Answer URL": comment_url,
                        "Notes": "Posted successfully via automation.",
                        "Last Updated": timestamp
                    }
                }])
                print(f"  [+] Success! Posted link: {comment_url}")
                posted_count += 1
            except Exception as post_err:
                print(f"  [!] Failed: {post_err}")
                failed_count += 1
                try:
                    sheets.update_research_rows_batch(project, [{
                        "row_index": row_idx,
                        "updates": {
                            "Status": "Post Error",
                            "Notes": f"Posting failed: {str(post_err)[:150]}",
                            "Last Updated": timestamp
                        }
                    }])
                except Exception as sheet_err:
                    print(f"    [!] Failed to update sheet notes: {sheet_err}")
            
            # Inter-post cooldown & human feed browsing simulation (with active heartbeat reloads)
            if idx < len(round_robin_sequence):
                cooldown_min_sec = getattr(config, "INTER_POST_MIN_COOLDOWN_SEC", 1200)  # 20 mins
                cooldown_max_sec = getattr(config, "INTER_POST_MAX_COOLDOWN_SEC", 2400)  # 40 mins
                total_cooldown = random.uniform(cooldown_min_sec, cooldown_max_sec)
                
                print(f"\n----------------------------------------------------")
                print(f"[Inter-Post Cooldown] Item {idx}/{len(round_robin_sequence)} completed.")
                print(f"  Total planned cooldown: {total_cooldown / 60:.1f} minutes")
                
                # Active heartbeat cooldown: browse feed & scroll every 3-6 minutes to keep Chrome alive
                cooldown_start = time.time()
                heartbeat_count = 0
                
                while True:
                    elapsed = time.time() - cooldown_start
                    remaining = total_cooldown - elapsed
                    if remaining <= 0:
                        break
                    
                    # Random heartbeat interval: 3 to 6 minutes
                    heartbeat_interval = random.uniform(180, 360)  # 3-6 minutes
                    sleep_duration = min(heartbeat_interval, remaining)
                    
                    heartbeat_count += 1
                    mins_left = remaining / 60
                    print(f"  [Heartbeat #{heartbeat_count}] Sleeping {sleep_duration / 60:.1f} min, then browsing feed... ({mins_left:.1f} min remaining)")
                    
                    # Sleep in small 30-second chunks for responsive logging
                    chunk_start = time.time()
                    while time.time() - chunk_start < sleep_duration:
                        chunk_left = sleep_duration - (time.time() - chunk_start)
                        if chunk_left <= 0:
                            break
                        time.sleep(min(chunk_left, 30.0))
                    
                    # Check if we've completed the full cooldown
                    elapsed = time.time() - cooldown_start
                    remaining = total_cooldown - elapsed
                    if remaining <= 5:  # Less than 5 seconds left, no need for another heartbeat
                        break
                    
                    # Active heartbeat: browse Reddit feed for 30-90 seconds to keep Chrome alive
                    try:
                        heartbeat_browse = random.uniform(30, 90)
                        print(f"  [Heartbeat #{heartbeat_count}] Browsing Reddit feed for {heartbeat_browse:.0f}s to keep Chrome active...")
                        poster.browse_reddit_feed(duration_seconds=heartbeat_browse)
                        print(f"  [Heartbeat #{heartbeat_count}] Feed browsing complete. Chrome is active.")
                    except Exception as hb_err:
                        print(f"  [Heartbeat #{heartbeat_count}] Feed browse warning: {hb_err}")
                
                print(f"  Cooldown complete ({(time.time() - cooldown_start) / 60:.1f} min elapsed).")
                print("----------------------------------------------------\n")
                
    finally:
        if poster:
            poster.close()
            
    print(f"\n==========================================")
    print(f"      POST ANSWERS COMPLETE")
    print(f"==========================================")
    print(f"  Total Attempted: {len(round_robin_sequence)}")
    print(f"  Posted Successfully: {posted_count}")
    print(f"  Failed: {failed_count}")
    print(f"==========================================")


def handle_post_answers():
    """Interactively handles Option 3: Post Answers."""
    print("\n--- Option 3: Post Answers ---")
    sheets = SheetsManager()
    projects = sheets.discover_projects()
    if not projects:
        print("No active project tabs discovered in the sheet.")
        return
        
    print("\nAvailable Tabs")
    print("----------------------------------------------------")
    for idx, p in enumerate(projects, start=1):
        print(f"{idx}. {p}")
    print("----------------------------------------------------")
    
    sel = input("\nSelect tabs (comma-separated numbers, e.g., '1,2' or 'all'): ")
    selected_projects = parse_tab_selection(sel, projects)
    
    if not selected_projects:
        print("Invalid selection. Returning to main menu.")
        return
        
    max_limit = getattr(config, "MAX_POSTS_PER_RUN", 12)
    limit_str = input(f"Maximum Answers to Post [Default: {max_limit}, Max: {max_limit}]: ").strip()
    try:
        limit = int(limit_str) if limit_str else max_limit
    except ValueError:
        limit = max_limit
        
    limit = min(limit, max_limit)
    
    print("\nConfirmation:")
    print("Projects:")
    for p in selected_projects:
        print(f" - {p}")
    print(f"Maximum Answers: {limit}")
    
    confirm = input("Continue? (Y/N): ").strip().lower()
    if confirm != 'y':
        print("Execution cancelled.")
        return
        
    run_post_answers(selected_projects, limit=limit)


def reset_keywords_status_to_pending(sheets: SheetsManager, project_name: str):
    """
    Resets all processed keywords in the project sheet back to 'Pending'.
    This is triggered when all keywords in a tab are completed (0 'Pending' keywords remaining).
    """
    print(f"All keywords in '{project_name}' completed. Resetting status to 'Pending' for the next monthly cycle...")
    ws = sheets.spreadsheet.worksheet(project_name)
    records = ws.get_all_records()
    headers = ws.row_values(1)
    if "Status" not in headers:
        print("Status column not found. Skipping reset.")
        return
        
    status_col_idx = headers.index("Status") + 1
    col_letter = sheets.col_num_to_letter(status_col_idx)
    
    body = []
    for i, record in enumerate(records, start=2):
        current_status = str(record.get("Status", "")).strip().lower()
        if current_status in ["fetched", "completed", "error", "running"]:
            body.append({
                "range": f"{col_letter}{i}",
                "values": [["Pending"]]
            })
            
    if body:
        ws.batch_update(body)
        print(f"Successfully reset {len(body)} keyword(s) back to 'Pending'.")
    else:
        print("No processed keywords found to reset.")


def handle_automate_1_and_2():
    """Option 0: Automatically executes Fetch Data (1) and Filter & Answers (2) in sequence."""
    print("\n--- Option 0: Automate (1 and 2) ---")
    sheets = SheetsManager()
    projects = sheets.discover_projects()
    if not projects:
        print("No active project tabs discovered in the sheet.")
        return

    # Select all tabs automatically
    selected_projects = list(projects)
    print(f"Selected tabs (Automatic): {selected_projects}")

    # Sourcing parameters
    print("\nCalculating keyword batch sizes and limits...")
    for project in selected_projects:
        # Check if there are 0 pending keywords
        pending_list = sheets.get_pending_keywords(project)
        if len(pending_list) == 0:
            reset_keywords_status_to_pending(sheets, project)
            pending_list = sheets.get_pending_keywords(project)
            
        total_keywords = sheets.get_total_keywords_count(project)
        # Daily limit is 1/25th of total keywords (rounded up)
        num_keywords = max(1, int(1 + (total_keywords - 1) // 25)) if total_keywords > 0 else 1
        
        # Pick 6-10 random posts per keyword
        posts_per_keyword = random.randint(15, 20)
        
        print(f"  Project '{project}':")
        print(f"    - Total keywords: {total_keywords}")
        print(f"    - Processing batch: {num_keywords} keywords")
        print(f"    - Sourcing limit: {posts_per_keyword} posts per keyword")
        
        # Run Fetch Data (Option 1) for this project with limits
        run_fetch_data([project], num_keywords=num_keywords, posts_per_keyword=posts_per_keyword)

    # Cascading Option 2: Filter & Answers (No limit, processes all fetched posts)
    print("\nRunning Filter & Answer Generator on all fetched posts...")
    generator = AnswerGenerator(sheets)
    overall_summary = {}
    
    for project in selected_projects:
        print(f"\nProcessing tab: {project} Research")
        def progress_callback(idx, total, status):
            print(f"  [{idx}/{total}] Posts -> {status}")
            
        summary = generator.process_project_tab(
            project, 
            max_questions=None, # Automatically process all fetched posts
            progress_callback=progress_callback
        )
        overall_summary[project] = summary
        
    print("\n==========================================")
    print("      AUTOMATED CYCLE COMPLETE")
    print("==========================================")
    for project, summary in overall_summary.items():
        print(f"Sheet: {project} Research")
        print(f"  - Posts Attempted: {summary['processed']}")
        print(f"  - Succeeded (Filtered & Answered): {summary['succeeded']}")
        print(f"  - Not Relevant (Filtered Out): {summary['not_relevant']}")
        print(f"  - Failed (Errors): {summary['failed']}")
    print("==========================================")


def handle_clean_research_tabs():
    """Option 5: remove irrelevant rows from explicitly selected Research tabs."""
    print("\n--- Option 5: Clear Irrelevant Rows (Clean Sheet) ---")
    sheets = SheetsManager()
    tabs = sheets.discover_research_tabs()
    if not tabs:
        print("No Research tabs found. Returning to main menu.")
        return
    for index, tab in enumerate(tabs, start=1):
        print(f"  {index}. {tab}")
    selected = parse_tab_selection(input("Select Research tabs (e.g. 1,2 or all): "), tabs)
    if not selected:
        print("Invalid selection. Returning to main menu.")
        return
    print("\nSelected tabs: " + ", ".join(selected))
    print("This deletes entire rows whose Status is 'not relevant' (also 'not relevent').")
    print("Keep these tabs unchanged and other automation runs stopped while cleaning.")
    if input("Delete these irrelevant rows? (Y/N): ").strip().lower() != "y":
        print("Cleaning cancelled.")
        return
    total = 0
    failures = 0
    for tab in selected:
        try:
            count = sheets.clear_irrelevant_rows(tab)
            total += count
            print(f"  {tab}: {count} irrelevant row(s) removed.")
        except Exception as exc:
            failures += 1
            print(f"  {tab}: cleaning could not be confirmed: {exc}")
            print("  Inspect this tab before rerunning; no automatic deletion retry was made.")
    print(f"\nCleaning finished: {total} row(s) confirmed removed; {failures} tab(s) with errors.")


def show_menu():
    """Renders the CLI main menu options."""
    print("\n" + "=" * 50)
    print("      Reddit Multi Project Automation System      ")
    print("=" * 50)
    print("  0. Automate (1 and 2)")
    print("  1. Fetch Data (Option 1)")
    print("  2. Filter & Answers (Option 2)")
    print("  3. Post Answers (Option 3)")
    print("  5. Clear Irrelevant Rows (Clean Sheet)")
    print("  6. Exit")
    print("=" * 50)


def main():
    setup_logging()
    
    while True:
        show_menu()
        choice = input("Enter choice (0, 1, 2, 3, 5, 6): ").strip()
        
        if choice == "0":
            try:
                handle_automate_1_and_2()
            except Exception as e:
                print(f"Error in Option 0: {e}")
        elif choice == "1":
            try:
                handle_fetch_data()
            except Exception as e:
                print(f"Error in Option 1: {e}")
        elif choice == "2":
            try:
                handle_filter_and_answers()
            except Exception as e:
                print(f"Error in Option 2: {e}")
        elif choice == "3":
            try:
                handle_post_answers()
            except Exception as e:
                print(f"Error in Option 3: {e}")
        elif choice == "5":
            try:
                handle_clean_research_tabs()
            except Exception as e:
                print(f"Error in Option 5: {e}")
        elif choice == "6":
            print("\nExiting. Thank you!")
            break
        else:
            print("\nInvalid choice. Please select 0, 1, 2, 3, 5 or 6.")


if __name__ == "__main__":
    main()
