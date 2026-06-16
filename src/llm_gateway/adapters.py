from typing import Protocol

from openai import AsyncOpenAI


class ChatAdapter(Protocol):
    """Provider-agnostic chat completion interface.

    Returns (text, completion_tokens). completion_tokens is None when the
    provider doesn't report usage.
    """

    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]: ...


class OpenAICompatibleAdapter:
    """Adapter for any OpenAI-compatible chat-completions endpoint.

    Covers NVIDIA NIM, DeepSeek, Qwen/DashScope, Gemini's OpenAI-compatible
    endpoint, local vLLM, etc. — switching between them is purely a matter of
    base_url + api_key + model name.
    """

    def __init__(self, model: str, api_key: str, api_base: str | None, max_tokens: int) -> None:
        self._client = AsyncOpenAI(base_url=api_base, api_key=api_key)
        self._model = model
        self._max_tokens = max_tokens

    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]:
        completion = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=temperature,
            top_p=top_p,
            max_tokens=self._max_tokens,
            stream=False,
        )
        content = completion.choices[0].message.content or ""
        completion_tokens = completion.usage.completion_tokens if completion.usage else None
        return content, completion_tokens


ADAPTERS: dict[str, type[ChatAdapter]] = {
    "openai_compatible": OpenAICompatibleAdapter,
}
