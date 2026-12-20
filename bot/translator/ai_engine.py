import json
import deepl
import re
from pathlib import Path
from typing import Optional
import httpx
from groq import Groq
from loguru import logger
from .. import config

_XAI_URL = "https://api.x.ai/v1/chat/completions"


class ModelRateLimit(Exception):
    """The scoring model refused the call because the account is over its limit."""

_RUBRIC_PATH = Path(__file__).resolve().parent / "instructions" / "scoring_rubric.txt"
_CORE_GUIDE_PATH = Path(__file__).resolve().parent / "instructions" / "strings_fmtpe_core.md"
_CALIBRATION_PATH = (
    Path(__file__).resolve().parent / "instructions" / "llm_proofreader_calibration.md"
)
_CALIBRATION_GUIDE_PATH = Path(__file__).resolve().parent / "guidelines.json"


def _instruction_excerpt(path: Path, max_chars: int) -> str:
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return ""
    return text[:max_chars]


def _calibration_rules_from_json() -> str:
    """Structured bullets from guidelines.json → llm_calibration."""
    try:
        payload = json.loads(_CALIBRATION_GUIDE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    raw = payload.get("llm_calibration") if isinstance(payload, dict) else None
    if not isinstance(raw, list) or not raw:
        return ""
    lines: list[str] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        rule = str(entry.get("rule") or "").strip()
        if not rule:
            continue
        example = str(entry.get("example") or "").strip()
        lines.append(f"{rule} Example: {example}" if example else rule)
    return "\n".join(lines)[:2500]
_ISSUE_TYPES = {
    "Addition",
    "Mistranslation",
    "Ambiguous source content",
    "MT hallucination",
    "Do not translate",
    "Omission",
    "Retained factual error",
    "Untranslated",
    "Markup tag",
    "Truncation/text expansion",
    "Character encoding",
    "Duplication",
    "Grammar",
    "Inconsistency",
    "Punctuation",
    "Spelling",
    "Unintelligible",
    "Whitespace",
    "Currency format",
    "Date format",
    "Measurement format",
    "Number format",
    "Telephone format",
    "Time format",
    "Address format",
    "Organization style",
    "Unidiomatic style",
    "Inconsistent use of terminology",
    "Inconsistent with termbase",
    "Legal requirements",
    "Offensive",
}
_SEVERITIES = {"None", "Minor", "Major", "Critical"}

class AIEngine:
    def __init__(self):
        # 1. Initialize DeepL (Primary Translator)
        if config.DEEPL_API_KEY:
            self.deepl_client = deepl.Translator(config.DEEPL_API_KEY)
            logger.info("✅ DeepL Client initialized")
        else:
            self.deepl_client = None
            logger.warning("⚠️ DeepL API Key not found.")

        # 2. xAI Grok scores and repairs. Groq remains only if no xAI key is set.
        self.xai_key = config.XAI_API_KEY.strip()
        self.xai_model = config.XAI_MODEL.strip() or "grok-4.3"
        if self.xai_key:
            logger.info(f"✅ Scoring model: xAI {self.xai_model}. Groq is not used.")
        else:
            logger.warning("⚠️ XAI_API_KEY not found. Scoring will use Groq if that key exists.")

        if config.GROQ_API_KEY:
            self.groq_client = Groq(api_key=config.GROQ_API_KEY)
            if not self.xai_key:
                logger.info("✅ Groq Client initialized")
        else:
            self.groq_client = None
            if not self.xai_key:
                logger.warning("⚠️ No scoring model key found.")

    def _clean_ai_response(self, text: str) -> str:
        """Strip reasoning noise but NEVER touch markdown/HTML the model kept."""
        if not text:
            return ""
        
        # Remove thinking tags
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL | re.IGNORECASE)
        
        # Remove markdown code fences if the model wrapped the answer in them
        text = re.sub(r"^\s*```\w*\s*|\s*```\s*$", "", text)
        
        if "Final Answer:" in text:
            text = text.split("Final Answer:")[-1]
            
        text = text.strip()
        
        # If the model wrapped the answer in quotes, unwrap once.
        if len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
            text = text[1:-1].strip()
            
        return text

    def _complete(self, prompt: str, max_tokens: int) -> str:
        """Send one chat prompt to xAI Grok, or to Groq when no xAI key is set."""
        if self.xai_key:
            return self._complete_xai(prompt, max_tokens)
        if not self.groq_client:
            return ""
        try:
            response = self.groq_client.chat.completions.create(
                model="openai/gpt-oss-20b",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            if "429" in str(exc) or "rate_limit" in str(exc):
                raise ModelRateLimit(str(exc)) from exc
            raise
        return response.choices[0].message.content or ""

    def _complete_xai(self, prompt: str, max_tokens: int) -> str:
        """Call the xAI chat completions API. A 429 stops the scoring pass."""
        try:
            response = httpx.post(
                _XAI_URL,
                headers={"Authorization": f"Bearer {self.xai_key}"},
                json={
                    "model": self.xai_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                    "max_tokens": max_tokens,
                    "reasoning_effort": "none",
                },
                timeout=90,
            )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"xAI request failed: {exc}") from exc
        if response.status_code == 429:
            raise ModelRateLimit(response.text[:300])
        if response.status_code >= 400:
            raise RuntimeError(f"xAI {response.status_code}: {response.text[:300]}")
        payload = response.json()
        return ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""

    async def translate_segment(self, source_text: str, context: str = "") -> str:
        """Primary translation using DeepL."""
        if not source_text.strip():
            return ""

        if self.deepl_client:
            try:
                result = self.deepl_client.translate_text(
                    source_text, 
                    source_lang="JA", 
                    target_lang="ZH"
                )
                if isinstance(result, list):
                    return "\n".join(item.text for item in result)
                return result.text
            except Exception as e:
                logger.warning(f"⚠️ DeepL failed: {e}.")
                return source_text
        
        logger.error("❌ DeepL not available for translation!")
        return source_text

    async def fix_qa_error(self, source_text: str, current_target: str, error_message: str, guidelines: Optional[list[str]] = None, max_retries: int = 2) -> str:
        """
        Uses Groq + KAG Guidelines to fix QA errors.
        Now includes retry logic, strict formatting rules, and deterministic temperature.
        """
        if not self.xai_key and not self.groq_client:
            logger.warning("⚠️ No model available for QA fixing.")
            return current_target

        guidelines_text = "\n".join([f"- {rule}" for rule in guidelines]) if guidelines else "No specific guidelines provided."
        
        # Improved prompt with strict formatting preservation
        prompt = f"""You are an expert QA reviewer for Japanese -> Simplified Chinese (MTPE).

TASK: Review the translation and either provide a correction or confirm it's correct.

Japanese Source: {source_text}
Current Chinese Translation: {current_target}
QA Error Flagged: {error_message}

Applicable Guidelines:
{guidelines_text}

DECISION RULES (apply in this order):
1. If the Japanese term named in the QA error does NOT actually appear in the source, the flag is a false positive. Reply with exactly: IGNORE
2. If the term IS in the source but the current Chinese already conveys the same meaning acceptably, reply with exactly: IGNORE
3. Otherwise reply with ONLY the corrected Chinese translation.

FORMATTING RULES (NON-NEGOTIABLE):
- Keep every markdown marker exactly: ** ## ### #### ##### [text](url)
- Keep every HTML tag exactly: <br> <b> <i> etc.
- Keep every URL, node ID, product code, number, and non-Chinese punctuation identical.
- Keep line breaks and spacing identical.
- Change ONLY the Chinese words that are wrong. Never restructure or remove markup.
- Do NOT output thinking, <think> tags, explanations, or quotes.

Examples:
- If correct: IGNORE
- If needs fix: **优惠券内容**：在确认订单时输入优惠码，符合条件的顾客可享受1,150日元的订单折扣。

Your response:"""

        for attempt in range(max_retries):
            try:
                raw_text = self._complete(prompt, 512)
                cleaned = self._clean_ai_response(raw_text or "")
                
                if cleaned:  # Got a valid response
                    return cleaned
                
                logger.warning(f"⚠️ AI returned empty response (attempt {attempt + 1}/{max_retries})")
                
            except ModelRateLimit:
                raise
            except Exception as e:
                logger.error(f"❌ QA Fix failed (attempt {attempt + 1}/{max_retries}): {e}")
        
        # If all retries failed, return current target
        logger.error("❌ All AI retries failed. Returning current target unchanged.")
        return current_target

    def score_segment(
        self,
        source_text: str,
        target_text: str,
        context_note: str = "",
    ) -> dict:
        """Ask Groq to score a segment and, when needed, repair the target.

        Returns ``{"errors": [...], "corrected_target": "..."}``. An empty
        ``errors`` list means leave the portal target alone. DeepL is not used.
        """
        empty = {"errors": [], "corrected_target": ""}
        if not self.xai_key and not self.groq_client:
            logger.warning("No model is available for scoring.")
            return empty
        if not source_text.strip() and not target_text.strip():
            return empty

        rubric = _RUBRIC_PATH.read_text(encoding="utf-8") if _RUBRIC_PATH.exists() else ""
        guide = _instruction_excerpt(_CORE_GUIDE_PATH, 6000)
        calibration = _instruction_excerpt(_CALIBRATION_PATH, 4000)
        calibration_json = _calibration_rules_from_json()
        note = context_note.strip() or "No context note."
        calibration_block = calibration
        if calibration_json:
            calibration_block = (
                f"{calibration}\n\nStructured calibration rules:\n{calibration_json}"
                if calibration
                else f"Structured calibration rules:\n{calibration_json}"
            )
        prompt = (
            f"{rubric}\n\n"
            f"Extra Strings FMTPE rules (excerpt):\n{guide}\n\n"
            f"LLM proofreader calibration (general scoring training):\n{calibration_block}\n\n"
            f"Context note:\n{note[:1500]}\n\n"
            f"Japanese source:\n{source_text}\n\n"
            f"Current Chinese target:\n{target_text}\n"
        )
        try:
            raw = self._complete(prompt, 900)
        except ModelRateLimit:
            raise
        except Exception as exc:
            logger.error(f"Scoring request failed: {exc}")
            raise

        return parse_score_response(self._clean_ai_response(raw))


def parse_score_response(text: str) -> dict:
    """Turn a model reply into errors plus an optional corrected target."""
    payload = _load_score_json(text)
    if not isinstance(payload, dict):
        return {"errors": [], "corrected_target": ""}

    raw_errors = payload.get("errors")
    errors: list[dict] = []
    if isinstance(raw_errors, list):
        for item in raw_errors:
            if not isinstance(item, dict) or len(errors) >= 2:
                continue
            issue_type = str(item.get("issue_type") or "").strip()
            severity = str(item.get("severity") or "").strip()
            note = " ".join(str(item.get("note") or "").split())
            if issue_type not in _ISSUE_TYPES:
                continue
            if severity not in _SEVERITIES:
                severity = "Minor"
            if not note:
                note = issue_type
            errors.append({
                "issue_type": issue_type,
                "severity": severity,
                "note": note[:400],
            })

    corrected = str(payload.get("corrected_target") or "").strip()
    if not errors:
        corrected = ""
    return {"errors": errors, "corrected_target": corrected}


def _load_score_json(text: str) -> dict:
    """Read the JSON object from a model reply."""
    body = (text or "").strip()
    if not body:
        return {}
    try:
        loaded = json.loads(body)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", body, flags=re.DOTALL)
        if not match:
            return {}
        try:
            loaded = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
    return loaded if isinstance(loaded, dict) else {}


# Global instance
ai_engine = AIEngine()