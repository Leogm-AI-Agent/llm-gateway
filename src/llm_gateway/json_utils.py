import json
import logging

logger = logging.getLogger(__name__)


def extract_json(text: str) -> dict | None:
    """Best-effort JSON object extraction from an LLM text response.

    Handles ```json ... ``` fences and surrounding prose by locating the
    outermost {...} block.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        parts = cleaned.split("```")
        if len(parts) >= 2:
            cleaned = parts[1]
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
    cleaned = cleaned.strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}") + 1
    if start == -1 or end == 0:
        return None
    try:
        return json.loads(cleaned[start:end])
    except json.JSONDecodeError as exc:
        logger.error("extract_json: JSON decode error: %s", exc)
        return None
