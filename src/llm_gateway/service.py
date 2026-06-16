import logging
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from llm_gateway.config import GatewaySettings
from llm_gateway.exceptions import GatewayCallError
from llm_gateway.json_utils import extract_json
from llm_gateway.router import Router

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompletionResult:
    """Text response plus provider metadata, for callers that persist usage info."""

    text: str
    model_key: str
    completion_tokens: int | None


class Gateway:
    """Purpose-bound entry point: complete() / complete_structured()."""

    def __init__(self, settings: GatewaySettings, purpose: str) -> None:
        self._settings = settings
        self._router = Router(settings)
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

    async def _call(self, messages: list[dict[str, str]]) -> str:
        text, _model_key, _completion_tokens = await self._router.complete(self.purpose, messages)
        return text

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
        return await self._call(messages)

    async def complete_with_usage(
        self,
        system_prompt: str,
        user_prompt: str,
        output_language: str | None = None,
    ) -> CompletionResult:
        """Like complete(), but also returns which model answered and how many
        completion tokens it used (for callers that persist provider/usage info).

        Raises GatewayCallError if every candidate model for this purpose fails.
        """
        messages = self._build_messages(system_prompt, user_prompt, output_language)
        text, model_key, completion_tokens = await self._router.complete(self.purpose, messages)
        return CompletionResult(text=text, model_key=model_key, completion_tokens=completion_tokens)

    async def complete_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[BaseModel],
        *,
        max_retries: int | None = None,
        output_language: str | None = None,
    ) -> BaseModel:
        """Calls complete(), extracts JSON, and validates against `schema`,
        retrying on extraction/validation failure.

        Raises GatewayCallError if every attempt is exhausted without a valid
        `schema` instance, or if the underlying model call fails.
        """
        messages = self._build_messages(system_prompt, user_prompt, output_language)
        attempts = (
            max_retries if max_retries is not None else self._settings.structured_max_retries
        ) + 1
        last_error = "no attempts made"

        for attempt in range(1, attempts + 1):
            raw = await self._call(messages)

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
                continue

        raise GatewayCallError(
            f"purpose={self.purpose!r}: all {attempts} structured-output attempt(s) "
            f"failed. Last error: {last_error}"
        )
