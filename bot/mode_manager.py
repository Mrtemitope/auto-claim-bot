import json
from pathlib import Path
from turtle import mode
from loguru import logger
from . import config

MODE_FILE = Path(config.LOG_DIR) / "bot_mode.json"

def set_mode(mode: str) -> None:
    """Set bot mode: 'claiming' or 'processing'"""
    if mode not in ["claiming", "processing"]:
        raise ValueError("Mode must be 'claiming' or 'processing'")
    try:
        MODE_FILE.write_text(json.dumps({f"mode": mode}), encoding="utf-8")
        logger.info(f"Bot mpode switched to: {mode.upper()}")
    except Exception as e:
        logger.error(f"Failed to set mode: {e}")

def get_mode() -> str:
    """Get current bot mode. Default is 'claiming'."""
    try:
        if MODE_FILE.exists():
            data = json.loads(MODE_FILE.read_text(encoding="utf-8"))
            return data.get("mode", "claiming")
        return "claiming"
    except Exception:
        logger.error("Failed to get mode, defaulting to 'claiming'")
        return "claiming"