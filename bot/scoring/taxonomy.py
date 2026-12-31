"""Issue types, severities and citable style-guide sections."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

GUIDES = Path(__file__).parent / "guides"

# Labels as shown in the ATMS Scoring menu.
ISSUE_TYPES = (
    "Addition", "Mistranslation", "Ambiguous source content", "MT hallucination",
    "Do not translate", "Omission", "Retained factual error", "Untranslated",
    "Markup tag", "Truncation/text expansion",
    "Character encoding", "Duplication", "Grammar", "Inconsistency", "Punctuation",
    "Spelling", "Transliteration", "Unintelligible", "Whitespace",
    "Address format", "Currency format", "Date format", "Measurement format",
    "National language standard", "Number format", "Telephone format", "Time format",
    "Organization style", "Unidiomatic style",
    "Inconsistent use of terminology", "Inconsistent with termbase",
    "Legal requirements", "Offensive",
)
LMTPE_EXCLUDED = {
    "Inconsistency", "Unidiomatic style", "Inconsistent use of terminology", "Offensive",
}
SEVERITIES = ("Minor", "Major", "Critical")


def _key(text: str) -> str:
    return re.sub(r"[^a-z]", "", str(text or "").lower())


_BY_KEY = {_key(t): t for t in ISSUE_TYPES}
_BY_KEY[_key("Inconsistent with term base")] = "Inconsistent with termbase"


def canonical_type(text: str) -> str | None:
    return _BY_KEY.get(_key(text))


def canonical_severity(text: str) -> str | None:
    value = str(text or "").strip().capitalize()
    return value if value in SEVERITIES else None


def allowed_types(profile: str) -> tuple[str, ...]:
    if profile.upper() == "LMTPE":
        return tuple(t for t in ISSUE_TYPES if t not in LMTPE_EXCLUDED)
    return ISSUE_TYPES


def detect_profile(references: list[str]) -> str:
    blob = " ".join(references).lower()
    if re.search(r"lmtpe|light mtpe|asin loc", blob):
        return "LMTPE"
    return "FMTPE"


@lru_cache(maxsize=1)
def guide_text() -> str:
    names = ("llm_validation.md", "strings_core.md", "zh_cn_appendix.md")
    return "\n\n".join((GUIDES / n).read_text(encoding="utf-8").strip() for n in names)


@lru_cache(maxsize=1)
def citations() -> dict[str, str]:
    """Rule id -> the citation written into the Why field."""
    table: dict[str, str] = {}
    for prefix, name, label in (
        ("ZH", "zh_cn_appendix.md", "zh-CN Appendix"),
        ("CORE", "strings_core.md", "Strings Core Style Guide"),
        ("LV", "llm_validation.md", "LLM Output Validation"),
    ):
        for line in (GUIDES / name).read_text(encoding="utf-8").splitlines():
            m = re.match(r"## (\d+(?:\.\d+)?) (.+)", line)
            if m and not (prefix == "ZH" and m.group(1) == "10"):
                table[f"{prefix}-{m.group(1)}"] = f"{label} {m.group(1)} {m.group(2)}"
    return table
