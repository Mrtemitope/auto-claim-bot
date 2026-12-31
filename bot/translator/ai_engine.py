import deepl
import re
from typing import Optional
import httpx
from groq import Groq
from loguru import logger
from .. import config

_XAI_URL = "https://api.x.ai/v1/chat/completions"


class ModelRateLimit(Exception):
    """The scoring model refused the call because the account is over its limit."""


class AIEngine:
    def __init__(self):
        # 1. Initialize DeepL (Primary Translator)
        if config.DEEPL_API_KEY:
            self.deepl_client = deepl.DeepLClient(config.DEEPL_API_KEY)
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


# Global instance
ai_engine = AIEngine()