"""Decide whether a Current Jobs row is a scoring job or ordinary MTPE."""

from __future__ import annotations

import re

# The file name on the job card. The rest of the card is word count, dates, and price.
_FILENAME = re.compile(r"([^\s]+\.(?:xlf|xliff|mqxliff|csv|txt|xml))", re.I)
_SCORING_PREFIXES = ("audit", "qa")
_WEIGHTED_WORDCOUNT = re.compile(
    r"Wordcount\s*\(\s*Raw\s*/\s*Weighted\s*\)\s*([\d,]+)\s*/\s*([\d,]+)",
    re.I,
)
_WORDCOUNT_PAIR = re.compile(
    r"Wordcount.{0,40}?([\d,]+)\s*/\s*([\d,]+)",
    re.I | re.S,
)


def job_filename(row_text: str) -> str:
    """Return the file name on a Current Jobs card.

    The card text starts with the file name and then the word count. When the
    file name is missing, the first word is used.
    """
    text = " ".join(str(row_text or "").split())
    if not text:
        return ""
    match = _FILENAME.search(text)
    if match:
        return match.group(1)
    return text.split(" ", 1)[0]


def weighted_words_from_job_card(row_text: str) -> int | None:
    """Return the Weighted half of a Current Jobs ``Wordcount (Raw/Weighted)`` pair."""
    text = " ".join(str(row_text or "").split())
    if not text:
        return None
    match = _WEIGHTED_WORDCOUNT.search(text) or _WORDCOUNT_PAIR.search(text)
    if not match:
        return None
    try:
        return int(match.group(2).replace(",", ""))
    except ValueError:
        return None


def is_scoring_job(row_text: str) -> bool:
    """True for audit/QA filenames or portal cards titled ``QA for jobPart``."""
    text = " ".join(str(row_text or "").split()).casefold()
    if "qa for jobpart" in text or text.startswith("qa for "):
        return True
    name = job_filename(row_text).casefold()
    return any(name.startswith(prefix) for prefix in _SCORING_PREFIXES)
