import unittest
from unittest.mock import Mock, patch

from core.sheets_manager import SheetsManager
import main


class CleanResearchTests(unittest.TestCase):
    def setUp(self):
        self.manager = SheetsManager.__new__(SheetsManager)
        self.manager.spreadsheet = Mock()
        self.ws = self.manager.spreadsheet.worksheet.return_value
        self.ws.id = 42

    def test_deletes_only_matching_rows_in_descending_merged_ranges(self):
        self.ws.get_all_values.return_value = [
            ["Answer", "Status"], ["keep", "filtered"],
            ["remove", " Not Relevant "], ["remove", "not relevent"],
            ["keep", "Posted"], [], ["remove", "NOT RELEVANT"],
            ["keep", "not relevant pending review"], ["keep", "fetched"]]
        self.assertEqual(self.manager.clear_irrelevant_rows("Demo Research"), 3)
        self.manager.spreadsheet.batch_update.assert_called_once_with({"requests": [
            {"deleteDimension": {"range": {"sheetId": 42, "dimension": "ROWS", "startIndex": 6, "endIndex": 7}}},
            {"deleteDimension": {"range": {"sheetId": 42, "dimension": "ROWS", "startIndex": 2, "endIndex": 4}}}]})

    def test_empty_or_no_matching_rows_do_not_write(self):
        for values in [[], [["Status"]], [["Status"], ["filtered"], [""], ["Posted"]]]:
            self.ws.get_all_values.return_value = values
            self.assertEqual(self.manager.clear_irrelevant_rows("Demo Research"), 0)
        self.manager.spreadsheet.batch_update.assert_not_called()

    def test_missing_or_duplicate_status_refuses_deletion(self):
        for headers in [["Answer"], ["Status", " status "]]:
            self.ws.get_all_values.return_value = [headers, ["not relevant"]]
            with self.assertRaises(ValueError):
                self.manager.clear_irrelevant_rows("Demo Research")
        self.manager.spreadsheet.batch_update.assert_not_called()

    def test_input_tab_cannot_be_deleted(self):
        with self.assertRaises(ValueError):
            self.manager.clear_irrelevant_rows("Demo")
        self.manager.spreadsheet.worksheet.assert_not_called()

    def test_failed_request_is_not_retried_with_stale_indices(self):
        self.ws.get_all_values.return_value = [["Status"], ["not relevant"]]
        self.manager.spreadsheet.batch_update.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.manager.clear_irrelevant_rows("Demo Research")
        self.manager.spreadsheet.batch_update.assert_called_once()

    def test_discovers_only_existing_research_tabs(self):
        self.manager.spreadsheet.worksheets.return_value = [Mock(title=t) for t in
            ["Input", "Z Research", "Config", "A Research"]]
        self.assertEqual(self.manager.discover_research_tabs(), ["A Research", "Z Research"])

    @patch("builtins.print")
    @patch("main.SheetsManager")
    def test_only_selected_tabs_are_cleaned_and_cancel_does_nothing(self, factory, output):
        sheets = factory.return_value
        sheets.discover_research_tabs.return_value = ["A Research", "B Research"]
        sheets.clear_irrelevant_rows.return_value = 2
        with patch("builtins.input", side_effect=["2,2", "y"]):
            main.handle_clean_research_tabs()
        sheets.clear_irrelevant_rows.assert_called_once_with("B Research")
        sheets.clear_irrelevant_rows.reset_mock()
        with patch("builtins.input", side_effect=["all", "n"]):
            main.handle_clean_research_tabs()
        sheets.clear_irrelevant_rows.assert_not_called()

    @patch("builtins.print")
    @patch("main.setup_logging")
    @patch("main.handle_clean_research_tabs")
    def test_menu_five_cleans_six_exits(self, clean, logging, output):
        with patch("builtins.input", side_effect=["5", "6"]):
            main.main()
        clean.assert_called_once()


if __name__ == "__main__":
    unittest.main()
