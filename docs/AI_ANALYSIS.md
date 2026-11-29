# AI match analysis: install, configure and run

A language model writes a plain-words explanation of a match, using only stored facts and the
probabilities already published on the site. **It never makes or changes a probability.** An
admin reads each text before anyone else can see it.

This page is the walkthrough. Settings, endpoints, checks and security are listed in full in
[`ai-service/README.md`](../ai-service/README.md).

**Where it stands:** tested with stand-in models only. No real model has been used yet, so read
the first real texts with particular care. It is not part of the server files in `deploy/`.

## How the parts fit

```
Browser ──► website backend (Express, :5000) ──► AI service (FastAPI, 127.0.0.1:8100) ──► model provider
            decides who may see what             writes, checks and stores texts
              │                                    │
              ▼                                    ▼
            MariaDB: users, purchases,           PostgreSQL: matches, results, predictions,
            published predictions, news          ai_analyses, ai_analysis_logs
                                                   ▲
                                                 ML service (Python) writes the probabilities
```

- The browser never talks to the AI service. The backend calls it with a shared token.
- The AI service does not know about users. Purchases and free trials are checked by the backend,
  with the same rule as for the prediction itself.
- News is in MariaDB, so the backend sends recent published articles with each request.
- If the AI service is off or not set up, the rest of the site works as before.

One analysis, step by step:

1. An admin asks for it. The backend sends the published probabilities and recent news.
2. The service reads the match's facts from PostgreSQL, using only what was known before kick-off.
3. LangChain asks the model to fill a fixed structure. Code checks the answer, and a failed
   answer gets one more try (a LangGraph workflow).
4. The text is stored with its inputs. Unchanged inputs reuse it instead of paying again.
5. The admin reads and approves it. Only then do entitled viewers see it.

## Before you start

| Needed | Check |
|---|---|
| Node.js 24 (what CI uses) | `node --version` |
| Python 3.11 or later | `python --version` |
| Docker Desktop, running | `docker ps` |
| MariaDB or MySQL for the website (XAMPP works) | the site already runs |
| The website set up | [`backend/PREDICTX/README.md`](../backend/PREDICTX/README.md), sections 2 to 7 |
| A project-root `.env` | copied from `.env.example` |

Commands are for PowerShell, run from the project's root folder unless a step says otherwise.

## Install

### 1. Packages and the data database

```powershell
npm install
```

Installs the JavaScript packages of the data side, including the database migration tool.

```powershell
docker compose up -d postgres
```

Starts PostgreSQL 17 in Docker on port 5433. (`npm run db:up` also starts a MySQL container,
which you do not need if the site uses XAMPP.) It holds the match data and the AI tables.

### 2. Tables

If the database already holds data, back it up first (this also needs the website's database
running):

```powershell
npm run backup
```

```powershell
npm run db:migrate
```

Applies any migrations not yet applied, including `ai_analyses` (the texts) and
`ai_analysis_logs` (tokens and failures). Existing rows are not changed.

### 3. Matches that can be analysed

Only matches that came from the ML service can have an analysis. If the site already shows ML
predictions, skip this step. Otherwise follow "ML predictions" in the backend README; in short,
with the ML service set up and trained:

```powershell
npm run ml:predict
```

then in the site, **Admin > Predictions > Sync ML model**, and publish a prediction.

### 4. The AI service's Python packages

```powershell
npm run ai:setup
```

Creates `ai-service/.venv`, a private Python environment, and installs the versions pinned in
`ai-service/requirements.txt` into it. It downloads from PyPI. Run it again after that file
changes.

```powershell
npm run ai:test
```

Confirms the install. The tests need no key and cost nothing. Database tests are skipped unless
`npm test` has created `tusky_test`.

## Configure

All of these go in the **project-root `.env`**, which git ignores. Never commit it or put a key
in the frontend.

### 5. The shared token

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Put the result on a line `AI_SERVICE_TOKEN=`. It is how the service knows a request comes from
your backend. Under 32 characters, or missing, means every request is refused.

Set it in the root `.env` only. The backend reads it from there too, but a different value in
`backend/PREDICTX/.env` would take priority and the two would not match.

### 6. A dry run first (free)

```
AI_PROVIDER=fake
```

`fake` calls no model. It lets you check the whole path before spending anything.

### 7. The database address

Nothing to add if the root `.env` has the usual `DATABASE_URL=postgres://...`: the service uses
it. `ML_DATABASE_URL` overrides it.

## Run

### 8. Start the AI service

```powershell
npm run ai:start
```

It keeps running in that window and listens only on `127.0.0.1:8100`. Stop it with Ctrl+C.

### 9. Restart the backend

The backend reads the token when it starts. In another window:

```powershell
cd backend/PREDICTX
npm run dev
```

If you change `AI_SERVICE_PORT`, also set `AI_SERVICE_URL` in `backend/PREDICTX/.env`.

### 10. Check the connection

In a third window, at the project root, this reads your token from `.env` without showing it:

```powershell
$token = ((Get-Content .env | Where-Object { $_ -like 'AI_SERVICE_TOKEN=*' }) -split '=', 2)[1].Trim()
Invoke-RestMethod http://127.0.0.1:8100/ai/health -Headers @{ 'X-Internal-Token' = $token } | ConvertTo-Json
```

Expect `status` `ok`, the model `configured`, and the database `reachable`.

### 11. Try it in the site

Sign in as admin, open **Predictions**, press the robot button on an upcoming ML match, then
**Write analysis**. A dry run says that no model was called and offers nothing to approve.

## Switch to a real model

**This spends money from here on.** Set a spending limit in your provider's account first.

### 12. Model and key

In the root `.env`:

```
AI_PROVIDER=openai
AI_MODEL=
OPENAI_API_KEY=
AI_DAILY_LIMIT=10
```

- `AI_MODEL`: take a current model name and its price from your provider's own list. It must
  support structured output. There is no default on purpose.
- `OPENAI_API_KEY`: create it in your provider's account. Paste it only into `.env`.
- `AI_DAILY_LIMIT`: a low value while trying it out. The default is 100.

Only OpenAI's package is installed. `google_genai`, `groq` and `anthropic` each need their own
package installed into `ai-service/.venv` and their own key (see the service README).

Restart the AI service. The health check cannot tell whether the key or model name works; the
first real request does.

### 13. Write, read, approve

1. Robot button, then **Update** (or **Write analysis**).
2. Read all of it against what you know. The automatic checks do not catch every wrong
   statement, particularly claims made only in words.
3. **Approve for buyers**, or leave it hidden.
4. Check it as a viewer who bought that match: the match page shows it. A viewer without access
   must see nothing of it.

**Withdraw** hides it again at any time. It also hides itself if the published probabilities
change; write and approve a new one.

Before selling these texts, confirm that your data and news providers' terms allow their data to
be processed by your model provider. The free GNews plan is for non-commercial use only.

## Optional: a limited database login

By default the service signs in with the same database account as everything else. On a server,
give it one that can read the match data and write only its two tables. Run once, with a long
password of letters and digits in place of the placeholder:

```powershell
Get-Content ai-service/sql/roles.sql | docker exec -i tusky-postgres psql -U tusky -d tusky -v ON_ERROR_STOP=1 -v "password='REPLACE_ME'"
```

Then set `ML_DATABASE_URL=postgres://tusky_ai:REPLACE_ME@localhost:5433/tusky` and restart the
service. PowerShell keeps typed commands in its history file, so remove that line from it
afterwards. The script has been tried on the test database inside a transaction that was rolled
back; the service has not been run for any length of time under this login.

## Day to day

| Task | How |
|---|---|
| Usage and recent failures | the command below (no screen shows it yet) |
| Stop all spending | `AI_DAILY_LIMIT=0`, then restart the AI service; or stop the service |
| Change model | edit `AI_MODEL`, restart; stored texts stay until written again |
| Change the instructions to the model | edit `ai-service/app/analysis/prompts.py` and raise `PROMPT_VERSION` |
| After pulling new code | `npm run db:migrate`, `npm run ai:setup`, restart both services |
| Backups | `npm run backup` includes PostgreSQL, so the texts and logs too |

With `$token` set as in step 10:

```powershell
Invoke-RestMethod "http://127.0.0.1:8100/ai/usage?days=30" -Headers @{ 'X-Internal-Token' = $token } | ConvertTo-Json -Depth 4
```

The scheduled daily run does not write analyses and does not start the AI service.

## When something goes wrong

| What you see | Cause and fix |
|---|---|
| "AI analysis is not set up" | no `AI_SERVICE_TOKEN` of 32+ characters where the backend can read it; set it and restart the backend |
| "The AI service cannot be reached" | it is not running (`npm run ai:start`), or `AI_SERVICE_URL` points elsewhere |
| "The AI service refused the token" | the two have different values; keep it in the root `.env` only and restart both |
| "The model is not configured: ..." | `AI_MODEL` or the provider's key is missing, or its package is not installed |
| "the model request failed (...)" | the name in brackets is the error type: check key, model name, quota and connection |
| "the reply was cut off ..." | raise `AI_MAX_OUTPUT_TOKENS` (default 3000) |
| "Today's limit of N generations is reached" | wait for midnight UTC or raise `AI_DAILY_LIMIT`; dry runs count towards it too |
| "The text failed the automatic checks" | the listed reasons say why; **Write again anyway** pays for another try |
| "Too little is stored about this match" | not enough past results; no model was called |
| "This match did not come from the ML service" | only synced ML matches can be analysed |
| "This match has already started" | texts are written only before kick-off |
| "Add or sync a prediction for this match first" | the match has no prediction yet |
| Approved, but viewers see nothing | probabilities changed, the viewer has no access, or the service is off |

## Where the code is

| Folder | What is in it |
|---|---|
| `ai-service/app/api` | the routes |
| `ai-service/app/services`, `app/database` | reading facts; storing texts |
| `ai-service/app/rag` | choosing news passages |
| `ai-service/app/analysis` | fact sheets, prompts, checks, the write-and-check workflow |
| `ai-service/app/ai` | choosing and calling the model |
| `ml-service/tusky_ml/explain.py` | what moved the football model's expected goals |
| `packages/db/src/schema/ai.ts` | the two tables |
| `backend/PREDICTX/src/services/analysisService.js` | access rules and approval |
| `frontend/PREDICTX/src/components/match`, `components/admin` | what viewers and admins see |

## Not done

- No trial with a real model.
- Not in `deploy/`: putting it on a server needs an image, a service on the private network,
  `AI_SERVICE_URL` and the token for the API, and the limited database login.
- No screens for team, player or news analyses (the service has the routes).
- No tests of the website's screens, and none that runs both services together.
- Python packages not checked against a vulnerability database.
- News search matches words, not meaning (`pgvector` is not used).
- Prompt injection through news text cannot be ruled out, which is why approval is by hand.
