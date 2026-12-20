"""Load ATMS MTPE guidelines and retrieve rules for QA correction."""

from __future__ import annotations

import json
from pathlib import Path

_DEFAULT_PATH = Path(__file__).resolve().parent / "guidelines.json"

# Portal error labels mapped to top-level keys in guidelines.json.
_SECTION_BY_ERROR = {
    "terminology": "terminology",
    "grammar": "grammar_rules",
    "style": "style_rules",
}


def _section_for(error_type: str) -> str | None:
    """Map a portal error label onto a guidelines.json section."""
    text = error_type.strip().lower()
    if not text:
        return None
    if "term" in text or "glossar" in text or "inconsist" in text:
        return "terminology"
    if "grammar" in text or "syntax" in text:
        return "grammar_rules"
    if any(token in text for token in ("style", "punct", "spell", "format")):
        return "style_rules"
    return _SECTION_BY_ERROR.get(text)


class GuidelinesManager:
    """In-memory guidelines lookup for Japanese-to-Chinese QA prompts."""

    def __init__(self, path: Path | str | None = None) -> None:
        """Load guidelines from disk.

        Args:
            path: JSON file to load. Defaults to ``guidelines.json`` beside
                this module. A missing file leaves lookups empty.
        """
        self._path = Path(path) if path is not None else _DEFAULT_PATH
        self._data: dict = {
            "terminology": [],
            "grammar_rules": [],
            "style_rules": [],
            "llm_calibration": [],
        }
        self._load()

    def _load(self) -> None:
        """Read the JSON file into memory."""
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        if isinstance(loaded, dict):
            self._data = loaded

    def get_terminology_match(self, ja_text: str) -> str | None:
        """Return the Chinese term when a glossary Japanese term is in ``ja_text``.

        The longest matching ``ja_term`` wins. Returns ``None`` if none match.
        """
        best: tuple[int, str] | None = None
        for entry in self._entries("terminology"):
            ja_term = str(entry.get("ja_term") or "")
            zh_term = entry.get("zh_term")
            if ja_term and isinstance(zh_term, str) and ja_term in ja_text:
                if best is None or len(ja_term) > best[0]:
                    best = (len(ja_term), zh_term)
        return None if best is None else best[1]

    def get_relevant_rules(self, error_type: str) -> list[str]:
        """Return prompt lines for ``Terminology``, ``Grammar``, or ``Style``.

        Matching ignores case and accepts labels such as ``Terminology error``.
        Unknown categories return an empty list.
        """
        section = _section_for(error_type)
        if section is None:
            return []
        return [line for entry in self._entries(section) if (line := _format_entry(section, entry))]

    def get_calibration_rules(self) -> list[str]:
        """Rules from the LLM proofreader calibration course (all scoring jobs)."""
        return [
            line
            for entry in self._entries("llm_calibration")
            if (line := _format_entry("style_rules", entry))
        ]

    def get_qa_prompt_rules(self, error_type: str) -> list[str]:
        """Error-specific rules plus global LLM calibration bullets."""
        seen: set[str] = set()
        lines: list[str] = []
        for line in self.get_calibration_rules() + self.get_relevant_rules(error_type):
            if line and line not in seen:
                seen.add(line)
                lines.append(line)
        return lines

    def _entries(self, section: str) -> list[dict]:
        """Return dict entries for a JSON section, skipping malformed items."""
        raw = self._data.get(section) or []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict)]


def _format_entry(section: str, entry: dict) -> str:
    """Format one glossary or rule object as a single prompt sentence."""
    if section == "terminology":
        ja_term, zh_term = entry.get("ja_term"), entry.get("zh_term")
        if not ja_term or not zh_term:
            return ""
        verb = "Must translate" if entry.get("mandatory") else "Prefer translating"
        context = entry.get("context")
        detail = f" ({context})" if context else ""
        return f'{verb} "{ja_term}" as "{zh_term}"{detail}.'

    rule = str(entry.get("rule") or "").strip()
    if not rule:
        return ""
    example = str(entry.get("example") or "").strip()
    return f"{rule} Example: {example}" if example else rule


if __name__ == "__main__":
    manager = GuidelinesManager()
    print(manager.get_terminology_match("お問い合わせ"))
    print(manager.get_relevant_rules("Style"))
