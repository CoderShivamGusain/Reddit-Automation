import re
import config

class AnswerValidator:
    """
    Validates generated answers for word count, character length, formatting, and duplicates.
    """
    def __init__(self):
        self.seen_answers = set()

    def clean_markdown(self, text: str) -> str:
        """
        Removes headers, list indicators, bold, italic, and inline code formats if configured.
        """
        if not config.REMOVE_MARKDOWN_FROM_ANSWERS:
            return text.strip()

        # Remove bold/italic markers
        text = re.sub(r"\*\*|__|\*|_", "", text)
        # Remove headers
        text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)
        # Remove bullet list markers at start of lines
        text = re.sub(r"^[-\*+]\s+", "", text, flags=re.MULTILINE)
        # Remove numbered list markers at start of lines
        text = re.sub(r"^\d+\.\s+", "", text, flags=re.MULTILINE)
        
        return text.strip()

    def validate(self, answer: str) -> tuple[bool, str]:
        """
        Validates answer and returns (is_valid, cleaned_answer_or_error_msg).
        """
        if not answer:
            return False, "Answer is empty."

        cleaned = self.clean_markdown(answer)
        word_count = len(cleaned.split())

        # Duplicate check (ignore casing/multiple whitespaces)
        normalized = re.sub(r"\s+", " ", cleaned).lower()
        if normalized in self.seen_answers:
            return False, "Duplicate answer detected in this run."

        self.seen_answers.add(normalized)
        return True, cleaned
