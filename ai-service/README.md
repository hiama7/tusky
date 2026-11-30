# TUSKY AI service

Explains the ML service's predictions using LangChain. **It never calculates or changes a
probability.** It is internal: only the website's backend should be able to reach it.

To install, configure and run it step by step, with troubleshooting, see
[`docs/AI_ANALYSIS.md`](../docs/AI_ANALYSIS.md). This page is the reference.

## Status

The ten planned phases are done: it gathers facts from the ML database, searches news the website sends it,
writes match, team, player and news analyses, stores them, and the website shows an approved
match analysis to people entitled to that prediction. It has only been tested with stand-in
models, never a real one. It is not yet part of the deployment files in `deploy/`.

## Setup

1. Python 3.11 or later.
2. `npm run ai:setup` creates `ai-service/.venv` and installs `requirements.txt`.
3. Add the settings below to the project's root `.env`. Never commit that file.
4. `npm run ai:test` (needs no key and makes no network calls).
5. `npm run db:migrate` creates the `ai_analyses` and `ai_analysis_logs` tables.
6. `npm run ai:start` serves on `http://127.0.0.1:8100`. The website's backend reads the same
   `AI_SERVICE_TOKEN` from this `.env` (restart it after setting it).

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
| `AI_LLM_TIMEOUT_SECONDS`, `AI_LLM_MAX_RETRIES`, `AI_MAX_OUTPUT_TOKENS` | Defaults 60, 2, 3000. |
| `AI_DAILY_LIMIT` | Generations a day, default 100; 0 stops them. Counted from midnight UTC. |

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
| `POST /ai/analyze/match/{id}?force=` | `X-Internal-Token` | writes and stores a match analysis, or returns the stored one |
| `POST /ai/analyze/team/{id}?format=&force=` | `X-Internal-Token` | the same for a team |
| `POST /ai/analyze/player/{id}` | `X-Internal-Token` | the same for a player (cricket only has figures) |
| `POST /ai/analyze/news` | `X-Internal-Token` | the same for an article, with linked matches |
| `GET /ai/analyses/{kind}/{id}` | `X-Internal-Token` | the newest and the approved stored analysis |
| `POST /ai/analyses/{analysis}/approve` | `X-Internal-Token` | approve one that passed the checks |
| `POST /ai/analyses/{kind}/{id}/withdraw` | `X-Internal-Token` | stop showing the approved one |
| `GET /ai/usage?days=` | `X-Internal-Token` | requests and tokens by outcome, recent failures |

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
- Facts are read in read-only sessions. Only the two `ai_` tables are written. In production, use
  the limited login in `sql/roles.sql`.

## News search

The articles live in the website's database, so the caller sends them with each request
(at most 300) and the articles are not stored here. Send only published ones.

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

## Analyses

Facts are turned into a plain sheet, the model fills a fixed structure, the result is checked,
and a failed check gets one more attempt with the reasons (a LangGraph workflow).

| `status` | Meaning |
|---|---|
| `ok` | passed the checks |
| `rejected` | failed twice: no text is returned, `problems` says why |
| `insufficient_data` | too little stored; no model was called |
| `dry_run` | `AI_PROVIDER=fake`: stand-in text, no cost |

- Probabilities are copied into `model_output`, and `probability_statement` is written by code.
  The model is told not to write them, and text containing them is rejected.
- Also rejected: other numbers or percentages not in the facts, promises or confidence ratings,
  players or news names that are not there, claims about things no source records, and calling
  another side the favourite.
- **The checks are not proof.** A false statement made only in words can pass, and so can a wrong
  use of a number that appears somewhere else in the facts. Read real output before selling it.
- Every generation may cost money. While the inputs are unchanged (`input_hash`) the stored text is
  returned instead, unless `force` is set. Tokens and failures are logged.
- A provider failure is a 502, an unconfigured model or unreachable database a 503, and the daily
  limit a 429.

## On the website

- Only matches imported from the ML service (`ml:<id>`) can have one.
- An admin writes it (Admin > Predictions > the robot button), reads it and approves it. Nothing
  is written or shown by itself.
- A buyer, free-trial or subscription viewer of that match then sees it. Everyone else gets nothing,
  not even whether one exists.
- It is hidden again if the published probabilities change; write and approve a new one.
- Team, player and news analyses have service routes but no screens yet.

## Which probabilities, and why

`POST /ai/analyze/match/{id}` takes the website's published numbers, in percent, with `team_a`
the home side:

```json
{"published": {"team_a": 56.08, "draw": 21.76, "team_b": 22.16, "source": "model"}, "articles": []}
```

| `probability_basis` | When | Explanation and factors |
|---|---|---|
| `model` | nothing was sent, or the numbers are the stored model's (within 0.1) | yes |
| `published` | an admin's numbers (`source: manual`), or ones the stored run does not match | none |

**Factors** (`model_factors`) come from the ML service (`ml-service/tusky_ml/explain.py`). The
football model is a Poisson regression, so the ratio of the two sides' expected goals splits
exactly into five input groups. The writer is given each group's direction and strength in
words, never the numbers.

- They describe what moved the model's **expected goals**, not what will cause the result.
- Only the football GLM has them. If a different model kind is promoted, or for cricket and
  basketball, there are none, and the explanation only says which facts agree or disagree.
- They are stored with a prediction when the ML service next predicts that match; older rows
  have none.
- Whether the writer keeps to them cannot be fully checked mechanically.

## Security

| Risk | What is done |
|---|---|
| Calls from outside | listens on `127.0.0.1`; everything under `/ai` needs the token, checked before the body is read; no interactive docs |
| Huge requests | refused over 10 MB |
| SQL injection | values are only ever passed as parameters |
| Instructions hidden in news | fenced and labelled untrusted; cannot close the fence; cannot put a percentage into a match text |
| Instructions hidden in names | names are put on one line, stripped of tags and hidden characters, and cut short |
| Harmful model output | links, addresses, markup and hidden characters are rejected, besides the checks above; the website escapes text anyway |
| Paid content | decided by the website's purchase check; locked viewers learn nothing |
| Spending | admin only, daily limit, stored text reused, every request logged |
| Keys | read from `.env` or the environment, never returned, logged or sent to the browser |

What remains:

- **Prompt injection cannot be ruled out.** Planted news could still slant the wording in ways no
  check recognises, and a number it reports (not a percentage) is accepted. The admin's reading
  before approval is the last defence.
- The token travels unencrypted. Keep the two services on one machine or a private network.
- The daily limit is checked per request; several different matches written at the same moment
  could pass it by a few.
- Python packages have not been checked against a vulnerability database.

## Tests

`npm run ai:test` uses stand-in models only: no key, no network, no cost.

- Database tests use `tusky_test` (run `npm test` once to create it) and are skipped without it.
  With `REQUIRE_TEST_DB=1`, as in CI, a skipped test counts as a failure.
- Replies from the provider (cut off, refused, badly formed, errors, timeouts) are tested with the
  real OpenAI client against a local stand-in.
- `contract/` holds the request the website sends and the result it reads. Both test suites check
  against it; after a deliberate change run `UPDATE_CONTRACT=1 npm run ai:test`, then the backend's.

Not covered: a real model, the website's screens (there are no frontend tests), and the two
services running together, which has only been checked by hand.

## Privacy

LangSmith tracing is off unless you set `LANGSMITH_TRACING=true`, which would send prompts to
LangSmith. Before real use, check that each data provider's terms allow its data to be
processed by your model provider.
