# llm-gateway

Provider-agnostic LLM gateway: purpose-based routing, fallback chains, and
structured (JSON) output — built on top of any OpenAI-compatible chat
completions endpoint (NVIDIA NIM, Gemini's OpenAI-compatible API, DeepSeek,
local vLLM, etc.).

Everything that varies between providers and deployments — which model
backs which purpose, fallback order, temperature, max tokens — is data in a
YAML config file. Application code only ever asks for a *purpose*
(`"general"`, `"strategist"`, ...) and gets back text or a validated Pydantic
object.

## Quick start

Install as an editable local dependency:

```
pip install -e /path/to/llm-gateway
```

Write a config file (e.g. `gateway_config.yaml`):

```yaml
models:
  nvidia-llama:
    adapter: openai_compatible
    model: "meta/llama-3.3-70b-instruct"
    api_key_env: "LLM_API_KEY"
    api_base_env: "LLM_BASE_URL"
    max_tokens: 6000
  gemini-flash:
    adapter: openai_compatible
    model: "gemini-3.5-flash"
    api_key_env: "GEMINI_API_KEY"
    api_base_env: "GEMINI_BASE_URL"
    max_tokens: 16000

routing:
  general:
    primary: nvidia-llama
    fallbacks: []
    temperature: 0.5
    top_p: 1.0
  strategist:
    primary: gemini-flash
    fallbacks: [nvidia-llama]
    temperature: 0.4
    top_p: 1.0

default_purpose: general
structured_max_retries: 2
fallback_cooldown_seconds: 30
retry_attempts: 3
retry_wait_min_seconds: 0.5
retry_wait_max_seconds: 4.0
```

`api_key_env` / `api_base_env` are *names* of environment variables read at
call time — set `LLM_API_KEY`, `LLM_BASE_URL`, `GEMINI_API_KEY`, etc. in your
process environment (or `.env` via whatever settings library your app uses).

Configure once at startup, then get a gateway per purpose:

```python
import llm_gateway

llm_gateway.configure("gateway_config.yaml")

gateway = llm_gateway.get_gateway("general")

text = await gateway.complete("You are a helpful assistant.", "What is 2+2?")
```

### Structured output

```python
from pydantic import BaseModel

class Answer(BaseModel):
    value: int
    explanation: str

result = await gateway.complete_structured(
    "Answer with JSON: {value: int, explanation: str}",
    "What is 2+2?",
    schema=Answer,
)
result.value  # 4
```

`complete_structured` extracts the first JSON object from the model's
response and validates it against `schema`, retrying (re-calling the model)
on extraction or validation failure up to `structured_max_retries` times
(override per-call with `max_retries=`).

### Usage metadata

If a caller needs to know which model actually answered (e.g. to persist
provider/usage info), use `complete_with_usage`:

```python
result = await gateway.complete_with_usage(system_prompt, user_prompt)
result.text               # the response text
result.model_key          # which entry in `models` answered (after fallback)
result.completion_tokens  # None if the provider doesn't report usage
```

### Output language

All three `complete*` methods accept `output_language`. `"auto"` (default)
leaves the response language unconstrained; any other value (e.g. `"zh"`,
`"en"`) appends `"Respond in {output_language}."` to the user prompt.

## How to add a new model

Add an entry to `models` in the YAML config — no code changes:

```yaml
models:
  my-new-model:
    adapter: openai_compatible
    model: "provider/model-name"
    api_key_env: "MY_PROVIDER_API_KEY"
    api_base_env: "MY_PROVIDER_BASE_URL"
    max_tokens: 8192
```

## How to configure a fallback chain

Each purpose in `routing` has a `primary` model key and an ordered list of
`fallbacks`. On a call failure, the Router tries each candidate in order
(`primary`, then `fallbacks`), skipping any model still in cooldown from a
recent failure:

```yaml
routing:
  strategist:
    primary: gemini-flash
    fallbacks: [nvidia-llama, deepseek-backup]
    temperature: 0.4
    top_p: 1.0
```

A model that fails is put on cooldown for `fallback_cooldown_seconds` and
skipped by subsequent calls until the cooldown expires. Each candidate is
itself retried up to `retry_attempts` times (exponential backoff between
`retry_wait_min_seconds` and `retry_wait_max_seconds`) before the Router
moves on to the next candidate. `GatewayCallError` is raised only if every
candidate (after retries) fails.

## How to add a new purpose

Add an entry to `routing` with its own `primary`/`fallbacks`/`temperature`/
`top_p`, then call `llm_gateway.get_gateway("my_purpose")`. If a purpose is
requested that isn't in `routing`, the gateway falls back to the route for
`default_purpose`.

## How to support a non-OpenAI-compatible provider

Implement the `ChatAdapter` protocol (`adapters.py`):

```python
class ChatAdapter(Protocol):
    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]: ...
```

Register it in `ADAPTERS` under a new key, then reference that key as
`adapter:` in a `ModelSpec`:

```python
from llm_gateway.adapters import ADAPTERS

ADAPTERS["my_provider"] = MyProviderAdapter
```

```yaml
models:
  my-model:
    adapter: my_provider
    model: "..."
    api_key_env: "MY_PROVIDER_API_KEY"
```

## Error handling

- `GatewayConfigError` — a model/purpose referenced by config is missing,
  or required environment variables (`api_key_env`/`api_base_env`) aren't
  set. Indicates a configuration problem, not a transient failure; not
  retried by the Router.
- `GatewayCallError` — every candidate model for a purpose failed (after
  retries and fallback). The exception message lists the last error from
  each candidate. Indicates the request could not be completed by any
  configured provider.

Both are subclasses of `GatewayError`.

## Development

```
cd llm-gateway
pip install -e .
pip install pytest pytest-asyncio
pytest tests -v
```
