import logging
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from llm_gateway.config import GatewaySettings
from llm_gateway.exceptions import GatewayCallError
from llm_gateway.json_utils import extract_json
from llm_gateway.notifications import AlertSink
from llm_gateway.quota_tracker import QuotaTracker
from llm_gateway.rate_limiter import RateLimiter
from llm_gateway.router import Router

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompletionResult:
    """Text response plus provider metadata, for callers that persist usage info."""

    text: str
    model_key: str
    completion_tokens: int | None


class Gateway:
    """Purpose-bound entry point: complete() / complete_with_usage() / complete_structured()."""

    def __init__(
        self,
        settings: GatewaySettings,
        purpose: str,
        rate_limiter: RateLimiter,
        quota_tracker: QuotaTracker,
        alert_sink: AlertSink,
    ) -> None:
        self._settings = settings
        self._router = Router(settings, rate_limiter, quota_tracker, alert_sink)
        self.purpose = purpose
        route = settings.routing.get(purpose) or settings.routing[settings.default_purpose]
        self.primary_model_key = route.primary

    def _build_messages(
        self, system_prompt: str, user_prompt: str, output_language: str | None
    ) -> list[dict[str, str]]:
        effective_user_prompt = user_prompt
        if output_language and output_language != "auto":
            effective_user_prompt = f"{user_prompt}\n\nRespond in {output_language}."
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": effective_user_prompt},
        ]

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        output_language: str | None = None,
    ) -> str:
        """Returns the model's text response.

        Raises GatewayCallError if every candidate model for this purpose fails.
        """
        messages = self._build_messages(system_prompt, user_prompt, output_language)
        text, _model_key, _tokens = await self._router.complete(self.purpose, messages)
        return text

    async def complete_with_usage(
        self,
        system_prompt: str,
        user_prompt: str,
        output_language: str | None = None,
    ) -> CompletionResult:
        """Like complete(), but also returns which model answered and token count."""
        messages = self._build_messages(system_prompt, user_prompt, output_language)
        text, model_key, tokens = await self._router.complete(self.purpose, messages)
        return CompletionResult(text=text, model_key=model_key, completion_tokens=tokens)

    async def complete_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[BaseModel],
        *,
        max_retries: int | None = None,
        output_language: str | None = None,
    ) -> BaseModel:
        """Calls complete(), extracts JSON, validates against schema, retrying on failure.

        Raises GatewayCallError if all attempts are exhausted without a valid result.
        """
        messages = self._build_messages(system_prompt, user_prompt, output_language)
        attempts = (
            max_retries if max_retries is not None else self._settings.structured_max_retries
        ) + 1
        last_error = "no attempts made"

        for attempt in range(1, attempts + 1):
            raw, _model_key, _tokens = await self._router.complete(self.purpose, messages)

            parsed = extract_json(raw)
            if parsed is None:
                last_error = "failed to extract JSON from model response"
                logger.warning(
                    "complete_structured: attempt %d/%d: %s", attempt, attempts, last_error
                )
                continue

            try:
                return schema.model_validate(parsed)
            except ValidationError as exc:
                last_error = f"pydantic validation failed: {exc}"
                logger.warning(
                    "complete_structured: attempt %d/%d: %s", attempt, attempts, last_error
                )

        raise GatewayCallError(
            f"purpose={self.purpose!r}: all {attempts} structured-output attempt(s) "
            f"failed. Last error: {last_error}"
        )
