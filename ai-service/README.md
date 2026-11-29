# TUSKY AI service

Explains the ML service's predictions using LangChain. **It never calculates or changes a
probability.** It is internal: only the website's backend should be able to reach it.

## Status

Phase 4 of 10: it gathers the facts about a match, team or player from the ML database,
read-only, and searches news the website sends it. It does not produce any written analysis
yet, and the website does not call it yet.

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
| `ML_DATABASE_URL` | The ML service's PostgreSQL. Without it, `DATABASE_URL` is used if it is a PostgreSQL address. |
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
| `GET /ai/health` | `X-Internal-Token` | whether the model settings are complete and the database answers |
| `GET /ai/data/matches/{id}` | `X-Internal-Token` | form, season record, head-to-head, stored model output, known gaps |
| `GET /ai/data/teams/{id}?format=` | `X-Internal-Token` | a team's recent results |
| `GET /ai/data/players/{id}` | `X-Internal-Token` | cricket batting and bowling over 24 months |
| `POST /ai/news/search` | `X-Internal-Token` | the passages of the supplied articles that match |

IDs are the ML database's (the website stores a match's as `ml:<id>`).

"Configured" does not prove the key or model name works; that is first tested by a real request.

## What the facts are, and are not

- Only matches that started before the one being studied are read, and only a prediction written
  before its kick-off.
- Football and basketball have results only: no injuries, line-ups, players, venues or odds.
- Cricket players are those named for the team's previous match, not a confirmed selection.
- Season records can be short where the results source is behind; the count of missing results is given.
- Every gap is listed under `unavailable`, with the reason.
- The match data includes the probabilities, which are paid content: the website's backend must check
  the viewer's purchase before showing any of it.
- Database sessions are read-only. In production, also give the service a database user with only
  `SELECT` rights.

Database tests use `tusky_test` (run `npm test` once to create it) and are skipped without it.

## News search

The articles live in the website's database, so the caller sends them with each request
(at most 300) and nothing is stored here. Send only published ones.

```json
{"teams": ["India", "New Zealand"], "category": "Cricket", "query": "", "as_of": "2026-11-29T04:00:00Z",
 "days": 14, "limit": 5,
 "articles": [{"id": 1, "title": "...", "summary": "...", "body": "...", "category": "Cricket",
               "publisher": "...", "url": "https://...", "published_at": "2026-11-28T10:00:00Z"}]}
```

- `app/rag`: markup is stripped, long text is split into passages, and passages are ranked by
  words (BM25) through a LangChain retriever. No embeddings, `pgvector` or model key is needed.
- Only articles published before `as_of` (never later than now) and within `days` are used.
- Teams are matched by name as whole words; nicknames and player names do not count. Always pass
  `category`: "India" also appears in news about other sports.
- Word search does not understand meaning: "hurt" will not find "injured". If that matters once
  there is more news, embeddings with `pgvector` are the next step.
- `format_context` fences passages as untrusted material for the later prompts.
- Imported headlines are short (about 200 characters), so there is little to say from them.

## Privacy

LangSmith tracing is off unless you set `LANGSMITH_TRACING=true`, which would send prompts to
LangSmith. Before real use, check that each data provider's terms allow its data to be
processed by your model provider.
