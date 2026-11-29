# TUSKY AI service

Explains the ML service's predictions using LangChain. **It never calculates or changes a
probability.** It is internal: only the website's backend should be able to reach it.

## Status

Phase 2 of 10: settings, model choice, authentication and health checks. It does not read
the database or produce any analysis yet.

## Setup

1. Python 3.11 or later.
2. `npm run ai:setup` creates `ai-service/.venv` and installs `requirements.txt`.
3. Add the settings below to the project's root `.env`. Never commit that file.
4. `npm run ai:test` (needs no key and makes no network calls).
5. `npm run ai:start` serves on `http://127.0.0.1:8100`.

## Settings

| Name | Meaning |
|---|---|
| `AI_SERVICE_TOKEN` | Shared secret with the backend, at least 32 characters. Without it every `/ai` request is refused. |
| `AI_PROVIDER` | `openai` (default), `google_genai`, `groq`, `anthropic`, or `fake` for dry runs. |
| `AI_MODEL` | The model's name. There is no default: check your provider's current list and prices. |
| `OPENAI_API_KEY` | Or `GOOGLE_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY`, matching the provider. |
| `AI_SERVICE_PORT` | Default 8100. |
| `AI_SERVICE_HOST` | Default `127.0.0.1`. Change only inside a private network. |
| `AI_LLM_TIMEOUT_SECONDS`, `AI_LLM_MAX_RETRIES`, `AI_MAX_OUTPUT_TOKENS` | Defaults 60, 2, 1500. |

Only the OpenAI integration is installed. For another provider, also install
`langchain-google-genai`, `langchain-groq` or `langchain-anthropic` in the same environment.

To make a token:

```
python -c "import secrets; print(secrets.token_hex(32))"
```

## Endpoints

| Route | Auth | Returns |
|---|---|---|
| `GET /health` | none | `{"status": "ok"}` |
| `GET /ai/health` | `X-Internal-Token` | whether the model settings are complete |

"Configured" does not prove the key or model name works; that is first tested by a real request.

## Privacy

LangSmith tracing is off unless you set `LANGSMITH_TRACING=true`, which would send prompts to
LangSmith. Before real use, check that each data provider's terms allow its data to be
processed by your model provider.
