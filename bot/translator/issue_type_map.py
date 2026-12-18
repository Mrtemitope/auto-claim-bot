"""Map rubric issue types onto the live Scoring menu labels.

The production scorecard uses the same names as the rubric
(Addition, Punctuation, Markup tag, …). The older tutorial labels
(Typography, Design, Style) are not in this menu.
"""

from __future__ import annotations


def ui_issue_label(issue_type: str) -> str:
    """Return the Scoring menu label. Unknown types fall back to Mistranslation."""
    key = str(issue_type or "").strip()
    if not key:
        return "Mistranslation"
    return key
