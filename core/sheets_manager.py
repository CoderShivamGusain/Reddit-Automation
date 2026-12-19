"""
Handles all Google Sheets I/O:
    - Auto-detects project sheets (any sheet WITHOUT the " Research" suffix
      that has a matching "<name> Research" sheet).
    - Reads Pending rows from an Input sheet.
    - Writes results back to the Research sheet.
    - Updates Status / Last Run / Notes on the Input sheet.

Uses a Google Cloud service account (see README.md for setup). The
spreadsheet must be shared with the service account's email address.
"""

from datetime import datetime
import gspread
from google.oauth2.service_account import Credentials

import config

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]


class SheetsManager:
    def __init__(self):
        creds = Credentials.from_service_account_file(
            config.GOOGLE_SERVICE_ACCOUNT_FILE, scopes=SCOPES
        )
        self.client = gspread.authorize(creds)
        self.spreadsheet = self.client.open_by_key(config.SPREADSHEET_ID)

    # ------------------------------------------------------------------
    def discover_projects(self):
        """
        Returns a list of project names, e.g. ["SEO Digital Marketing", ...],
        for every sheet that does not end with the Research suffix.
        """
        all_titles = {ws.title for ws in self.spreadsheet.worksheets()}
        projects = []
        for title in all_titles:
            if title.endswith(config.RESEARCH_SHEET_SUFFIX):
                continue
            if title.lower() == "config" or title.lower() == "output":
                continue
            projects.append(title)
        return sorted(projects)

    # ------------------------------------------------------------------
    def discover_research_tabs(self):
        """List existing Research tabs, including those without an input tab."""
        return sorted(ws.title for ws in self.spreadsheet.worksheets()
                      if ws.title.endswith(config.RESEARCH_SHEET_SUFFIX))

    def clear_irrelevant_rows(self, tab_name: str) -> int:
        """Delete only irrelevant data rows in one existing Research tab.

        Send descending ranges in one atomic batch. Never retry stale indices
        after an uncertain response; a later run reads the sheet again.
        """
        if not tab_name.endswith(config.RESEARCH_SHEET_SUFFIX):
            raise ValueError("Cleaning is restricted to Research tabs.")
        ws = self.spreadsheet.worksheet(tab_name)
        values = ws.get_all_values()
        if not values:
            return 0
        headers = [str(value).strip().lower() for value in values[0]]
        if headers.count("status") != 1:
            raise ValueError("Expected exactly one Status column; no rows deleted.")
        column = headers.index("status")
        indices = [index for index, row in enumerate(values[1:], start=1)
                   if len(row) > column and str(row[column]).strip().lower()
                   in {"not relevant", "not relevent"}]
        if not indices:
            return 0
        ranges = []
        for index in indices:
            if ranges and ranges[-1][1] == index:
                ranges[-1][1] = index + 1
            else:
                ranges.append([index, index + 1])
        self.spreadsheet.batch_update({"requests": [
            {"deleteDimension": {"range": {"sheetId": ws.id,
                "dimension": "ROWS", "startIndex": start, "endIndex": end}}}
            for start, end in reversed(ranges)
        ]})
        return len(indices)

    def col_num_to_letter(self, col_num: int) -> str:
        """Converts a 1-based column number to a column letter (e.g. 1 -> A, 27 -> AA)."""
        string = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            string = chr(65 + remainder) + string
        return string

    # ------------------------------------------------------------------
    def update_row_by_headers(self, project_name: str, row_index: int, updates: dict):
        """
        Updates specific cells in a row based on column header names.
        updates: dict of {header_name: value}
        """
        ws = self.spreadsheet.worksheet(project_name)
        headers = ws.row_values(1)
        
        body = []
        for header, val in updates.items():
            if header in headers:
                col_idx = headers.index(header) + 1
                col_letter = self.col_num_to_letter(col_idx)
                cell_ref = f"{col_letter}{row_index}"
                body.append({
                    'range': cell_ref,
                    'values': [[val]]
                })
        if body:
            ws.batch_update(body)

    # ------------------------------------------------------------------
    def get_pending_rows(self, project_name: str):
        """
        Returns a list of dicts: {row_index (1-based incl. header), id, query, keyword, notes, record}
        for every row in the Input sheet where Status == generated and Search Query is non-empty.
        """
        ws = self.spreadsheet.worksheet(project_name)
        records = ws.get_all_records()  # list of dicts, header-driven
        pending = []
        for i, record in enumerate(records, start=2):  # row 1 = header
            if str(record.get("Status", "")).strip().lower() == config.STATUS_GENERATED.lower():
                query = str(record.get("Search Query", "")).strip()
                keyword = str(record.get("Keywords", record.get("Keyword", ""))).strip()
                if query:
                    pending.append(
                        {
                            "row_index": i,
                            "id": record.get("ID"),
                            "query": query,
                            "keyword": keyword,
                            "notes": record.get("Notes", ""),
                            "record": record
                        }
                    )
        return pending

    # ------------------------------------------------------------------
    def get_pending_keywords(self, project_name: str):
        """
        Returns a list of dicts: {row_index, id, keyword, record}
        for rows in the input sheet where Status == Pending and Keyword (or Keywords) is present.
        """
        ws = self.spreadsheet.worksheet(project_name)
        records = ws.get_all_records()
        pending = []
        for i, record in enumerate(records, start=2):
            status = str(record.get("Status", "")).strip().lower()
            if status == config.STATUS_PENDING.lower():
                keyword = str(record.get("Keywords", record.get("Keyword", ""))).strip()
                if keyword:
                    pending.append({
                        "row_index": i,
                        "id": record.get("ID"),
                        "keyword": keyword,
                        "record": record
                    })
        return pending

    # ------------------------------------------------------------------
    def update_input_row(self, project_name: str, row_index: int, status: str, notes: str = ""):
        """
        Dynamically updates the input row's Status, Last Run, and Notes.
        Finds column letters based on header names.
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        updates = {
            "Status": status,
            "Last Run": now,
            "Notes": notes
        }
        self.update_row_by_headers(project_name, row_index, updates)

    # ------------------------------------------------------------------
    def ensure_research_headers(self, project_name: str):
        research_title = project_name + config.RESEARCH_SHEET_SUFFIX
        try:
            ws = self.spreadsheet.worksheet(research_title)
        except gspread.exceptions.WorksheetNotFound:
            print(f"Creating research worksheet: {research_title}")
            ws = self.spreadsheet.add_worksheet(title=research_title, rows=1000, cols=len(config.RESEARCH_COLUMNS))
        
        first_row = ws.row_values(1)
        if first_row != config.RESEARCH_COLUMNS:
            ws.update(range_name="A1", values=[config.RESEARCH_COLUMNS])
        return ws

    # ------------------------------------------------------------------
    def append_research_rows(self, project_name: str, rows: list):
        """
        rows: list of dicts keyed by config.RESEARCH_COLUMNS names.
        Appends them to the "<project> Research" sheet in column order.
        """
        ws = self.ensure_research_headers(project_name)
        values = [[row.get(col, "") for col in config.RESEARCH_COLUMNS] for row in rows]
        if values:
            ws.append_rows(values, value_input_option="USER_ENTERED")

    # ------------------------------------------------------------------
    def delete_rows_by_indices(self, project_name: str, row_indices: list):
        """
        Deletes multiple rows from a worksheet by their 1-based indices.
        Sorts the indices in descending order to prevent index shifting.
        """
        if not row_indices:
            return
        ws = self.spreadsheet.worksheet(project_name)
        # Sort indices from highest to lowest
        sorted_indices = sorted(row_indices, reverse=True)
        print(f"Deleting {len(sorted_indices)} processed keyword rows from '{project_name}' (Indices: {sorted_indices})...")
        for r in sorted_indices:
            ws.delete_rows(r)

    # ------------------------------------------------------------------
    def get_client_details(self, project_name: str) -> str:
        """Reads the Config sheet and returns Client Details matching the project_name."""
        try:
            ws = self.spreadsheet.worksheet("Config")
            records = ws.get_all_records()
            for r in records:
                client_name = str(r.get("Client Name", "")).strip()
                if client_name.lower() == project_name.strip().lower():
                    return str(r.get("Client Details", "")).strip()
        except Exception as e:
            print(f"Error reading client details from Config sheet: {e}")
        return ""

    # ------------------------------------------------------------------
    def get_pending_research_rows_for_reddit(self, project_name: str):
        """
        Returns a list of dicts for every row in the Research sheet where Status == fetched,
        Answer is empty, and Approved == No (specifically for Reddit columns).
        """
        research_title = project_name + config.RESEARCH_SHEET_SUFFIX
        try:
            ws = self.spreadsheet.worksheet(research_title)
        except gspread.exceptions.WorksheetNotFound:
            return []
            
        records = ws.get_all_records()
        pending = []
        for i, record in enumerate(records, start=2): # row 1 is header
            status = str(record.get("Status", "")).strip().lower()
            answer = str(record.get("Answer", "")).strip()
            approved = str(record.get("Approved", "")).strip().lower()
            
            # Resolve default for Approved if empty is 'no'
            if not approved:
                approved = "no"
                
            if status == config.STATUS_FETCHED.lower() and not answer and approved == "no":
                pending.append({
                    "row_index": i,
                    "query_id": record.get("Query ID"),
                    "keyword": record.get("Keyword"),
                    "subreddit": record.get("Sub reddit"),
                    "post_title": record.get("Post Title"),
                    "post_content": record.get("Post Content"),
                    "record": record
                })
        return pending

    # ------------------------------------------------------------------
    def update_research_rows_batch(self, project_name: str, batch_updates: list):
        """
        Updates multiple rows in the Research sheet in a single batch call.
        batch_updates: list of dicts: {"row_index": int, "updates": dict}
        """
        research_title = project_name + config.RESEARCH_SHEET_SUFFIX
        ws = self.ensure_research_headers(project_name)
        headers = ws.row_values(1)
        
        body = []
        for item in batch_updates:
            row_index = item["row_index"]
            updates = item["updates"]
            for key, value in updates.items():
                if key in headers:
                    col_idx = headers.index(key) + 1
                    col_letter = self.col_num_to_letter(col_idx)
                    body.append({
                        "range": f"{col_letter}{row_index}",
                        "values": [[value]]
                    })
        if body:
            ws.batch_update(body)

    # ------------------------------------------------------------------
    def get_approved_research_rows_for_reddit(self, project_name: str):
        """
        Returns a list of dicts: {row_index, id, keyword, answer, reddit_url, post_title, record}
        for every row in the Research sheet where Answer is not empty, Approved == Yes, and Is Posted == No (for Reddit).
        """
        research_title = project_name + config.RESEARCH_SHEET_SUFFIX
        try:
            ws = self.spreadsheet.worksheet(research_title)
        except gspread.exceptions.WorksheetNotFound:
            return []
            
        records = ws.get_all_records()
        approved = []
        for i, record in enumerate(records, start=2): # row 1 is header
            answer = str(record.get("Answer", "")).strip()
            app_val = str(record.get("Approved", "")).strip().lower()
            posted_val = str(record.get("Is Posted", "")).strip().lower()
            r_url = str(record.get("Reddit URL", "")).strip()
            
            if not posted_val:
                posted_val = "no"
                
            if answer and app_val == "yes" and posted_val == "no" and r_url:
                approved.append({
                    "row_index": i,
                    "id": record.get("Query ID"),
                    "keyword": record.get("Keyword"),
                    "answer": answer,
                    "reddit_url": r_url,
                    "post_title": record.get("Post Title"),
                    "record": record
                })
        return approved

    def get_existing_research_urls(self, project_name: str) -> set:
        """Returns a set of all Reddit URLs already present in the Research sheet."""
        research_title = project_name + config.RESEARCH_SHEET_SUFFIX
        try:
            ws = self.spreadsheet.worksheet(research_title)
            records = ws.get_all_records()
            urls = {str(r.get("Reddit URL", "")).strip() for r in records if r.get("Reddit URL")}
            return urls
        except Exception:
            return set()

    def get_total_keywords_count(self, project_name: str) -> int:
        """Returns the total number of keyword entries in the project input sheet."""
        try:
            ws = self.spreadsheet.worksheet(project_name)
            records = ws.get_all_records()
            return len(records)
        except Exception:
            return 0

    def get_target_link_map(self, project_name: str) -> dict:
        """
        Reads the original project input sheet (e.g. 'Acme Marketing') and returns a dict mapping
        normalized keyword -> Target Page Link URL formatted for clickability.
        """
        try:
            ws = self.spreadsheet.worksheet(project_name)
            records = ws.get_all_records()
            if not records:
                return {}

            # Discover column header for target page link
            headers = list(records[0].keys())
            target_header = None
            for h in headers:
                h_norm = str(h).strip().lower()
                if h_norm in ["target page link", "target link", "target url", "target_page_link", "target_link", "url"]:
                    target_header = h
                    break
            
            if not target_header:
                for h in headers:
                    h_norm = str(h).strip().lower()
                    if "target" in h_norm and ("link" in h_norm or "url" in h_norm or "page" in h_norm):
                        target_header = h
                        break

            if not target_header:
                return {}

            target_map = {}
            for r in records:
                kw = str(r.get("Keywords", r.get("Keyword", ""))).strip().lower()
                url_val = str(r.get(target_header, "")).strip()
                if kw and url_val:
                    # Format URL with https:// if protocol is missing for clickability
                    if not url_val.startswith("http://") and not url_val.startswith("https://"):
                        url_val = "https://" + url_val
                    target_map[kw] = url_val
            return target_map
        except Exception as e:
            print(f"Error reading target links from sheet '{project_name}': {e}")
            return {}
