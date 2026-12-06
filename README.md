# Issue Pilot

Issue Pilot is a support-ticket app. A person files an issue. A background worker asks Codex to suggest a category, priority, and short summary. Staff accept, edit, or reject that suggestion. Every decision is kept in an audit log. Similar tickets are flagged with local embeddings, and staff decide whether they are really duplicates.

Codex is the model. This project does not use Claude or an Anthropic API key. Codex uses the ChatGPT login on the machine (`codex login`). If Codex is missing, slow, or not logged in, keyword rules still produce a suggestion so triage is not blocked.

## What you need

- Python 3.13
- The [Codex CLI](https://github.com/openai/codex) installed and logged in (`codex` on your `PATH`)
- PostgreSQL with the `vector` extension (pgvector). Plain SQLite cannot store the embedding column.
- Redis, for the Celery queue

Postgres is expected on port **5433**. Port 5432 is often already taken by a local Postgres install. Redis is expected on port **6379**.

Start both with Docker if you do not already have them:

```bash
docker run -d --name issue-pilot-db \
  -e POSTGRES_DB=issue_pilot_main \
  -e POSTGRES_USER=issue_pilot \
  -e POSTGRES_PASSWORD=issue_pilot \
  -p 5433:5432 \
  pgvector/pgvector:pg16

docker run -d --name issue-pilot-redis \
  -p 6379:6379 \
  redis:7
```

## Run the app

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
```

`.env` is gitignored. It holds the database settings and optional Codex settings. Do not commit it.

Open two terminals, with the virtualenv active in both.

```bash
# terminal 1 — the site
python manage.py runserver
```

```bash
# terminal 2 — background triage and embeddings
celery -A issue_pilot worker -l info
```

Then open http://127.0.0.1:8000/login/ and sign in with the superuser you created.

The first time a ticket is embedded, `sentence-transformers` downloads `all-MiniLM-L6-v2` (about 90 MB). That model runs on the CPU.

### Pages

| URL | Who | What |
| --- | --- | --- |
| `/login/` | anyone | Sign in |
| `/issues/report/` | logged-in user | File a ticket. Returns immediately. Triage and the embedding run in the worker. |
| `/issues/list/` | anyone | All tickets |
| `/issues/<id>/` | anyone can read; staff can act | Suggestion, Accept / Edit / Reject, status form, audit trail, duplicate hint |
| `/admin/` | staff | Django admin. Audit rows can be read and cannot be edited or deleted. |

A staff user is one with **Staff status** checked. `createsuperuser` makes a staff user. A normal account can file tickets and, through the API, see only the tickets they filed.

### Optional Codex settings

In `.env`:

| Variable | Meaning |
| --- | --- |
| `CODEX_MODEL` | Model passed to `codex exec`. Leave empty to use the model from your Codex config. |
| `CODEX_TIMEOUT` | Seconds to wait for one Codex turn. Default 120. After that, keyword rules run. |
| `CODEX_BIN` | Full path to `codex` when it is not on `PATH`. |

Suggestions produced by Codex are labeled `codex-cli` (or whatever `CODEX_MODEL` is set to). Keyword fallbacks are labeled `keyword-rules`.

## Look at the tables

Connect to the app database. The password is the one in `.env` (`issue_pilot` if you used the Docker command above).

```bash
PGPASSWORD=issue_pilot psql -h localhost -p 5433 -U issue_pilot -d issue_pilot_main
```

If `psql` is not installed on the Mac, open a shell inside the database container instead. The name is whatever `docker ps` shows.

```bash
docker exec -it issue-pilot-db psql -U issue_pilot -d issue_pilot_main
```

List the tables, then read the three app tables. The embedding column is a long vector, so these queries leave it out.

```sql
\dt

SELECT id, issue_title, status, priority, category, reporter_name, reporter_email
FROM issues_issue
ORDER BY id;

SELECT id, issue_id, suggested_category, suggested_priority, suggested_summary,
       status, possible_duplicate_id, confidence, model_name
FROM issues_suggestion
ORDER BY id;

SELECT id, issue_id, suggestion_id, actor_id, action, before, after, created_at
FROM issues_auditlog
ORDER BY id;
```

`embedding IS NOT NULL` tells you which tickets already have a vector:

```sql
SELECT id, issue_title, (embedding IS NOT NULL) AS has_embedding
FROM issues_issue
ORDER BY id;
```

`\q` leaves `psql`.

## Tests

Postgres must be running. Django creates a throwaway database named `test_issue_pilot_main`.

```bash
python manage.py test
```

## Project details

### Triage

`issues/services/triage.py` builds one prompt from the title and description and asks Codex for JSON only:

```json
{"category": "Auth|Billing|Performance|UI|OTHER", "priority": "L|M|H|U", "summary": "<=200 chars", "confidence": 0.0}
```

Pydantic rejects anything else, including an unknown priority such as `"super-high"`. On a bad reply the prompt is sent once more with the validation error attached. A second failure saves nothing, and the ticket stays for a person. A timeout, a missing CLI, or a Codex error uses the keyword rules instead of failing the request.

The report view does not call Codex itself. After the row is committed it queues two Celery tasks:

- `triage_issue` — suggestion plus an `ai_suggested` audit row
- `embed_issue` — vector, then a duplicate check

The task takes an issue id, not the object. If a pending suggestion already exists, triage does nothing, so a retry does not create a second suggestion. If Codex keeps failing, the task retries up to 3 times and then saves the keyword suggestion.

### Staff review

`issues/services/review.py` is the only place a decision is applied. The page and the API both call it.

- **Accept** copies the suggested category and priority onto the issue, sets the status to Triaged, and marks the suggestion accepted.
- **Edit** uses the staff values instead, then does the same.
- **Reject** leaves the issue unchanged and marks the suggestion rejected.

Summary and response stay on the suggestion. The issue has no columns for them. A suggestion that is already decided cannot be reviewed again.

Each decision writes one `AuditLog` row: who, what action, and the issue fields before and after. Rows cannot be updated or deleted. Manual status, priority, and category saves from the issue page or `PATCH` write a `status_changed` row.

### Duplicates

`issues/services/duplicates.py` embeds the title and description with `all-MiniLM-L6-v2` (384 numbers) and asks pgvector for the nearest other issue by cosine distance. Similarity is `1 - distance`.

The cutoff is **0.60**. Twenty hand-labeled pairs were scored. Paraphrases landed between 0.65 and 0.91. Unrelated pairs landed between 0.07 and 0.26. A cutoff of 0.85 missed real paraphrases such as “can't sign in” and “login fails” (0.75). 0.60 sits in the gap. The issue page shows `Looks like #12 (75% similar)`. Staff still accept or reject. Nothing is closed on its own.

An HNSW index on `embedding` (`vector_cosine_ops`, `m=16`, `ef_construction=64`) supports that search as the table grows.

### API

Every route except the token login requires `Authorization: Token <token>`. There is no token on a request, the response is **401**. Review and issue edits require a staff user. Anyone else gets **403**. A non-staff user only sees issues they filed (`reported_by`).

```bash
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username":"YOUR_USER","password":"YOUR_PASSWORD"}'
```

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/auth/token/` | Exchange username and password for a token |
| GET | `/api/issues/` | List. Filter with `status`, `priority`, `category`. Search title and description with `search`. Pages of 10. |
| POST | `/api/issues/` | Create a ticket and queue triage plus embedding |
| GET | `/api/issues/{id}/` | One ticket |
| PATCH | `/api/issues/{id}/` | Staff only. Change status, priority, or category. Writes an audit row. |
| GET | `/api/issues/{id}/suggestions/` | Suggestions, including `possible_duplicate` and `duplicate_similarity` |
| GET | `/api/issues/{id}/audit/` | Audit trail |
| POST | `/api/suggestions/{id}/accept/` | Staff only |
| POST | `/api/suggestions/{id}/edit/` | Staff only. Body may include `category`, `priority`, `summary`, `response`. |
| POST | `/api/suggestions/{id}/reject/` | Staff only |

Anonymous calls are limited to 20 per minute. Authenticated calls are limited to 100 per minute.

### Layout

```
issue_pilot/          settings, urls, Celery app
issues/models.py      Issue, Suggestion, AuditLog
issues/services/      triage (Codex), review, duplicates
issues/tasks.py       triage_issue, embed_issue
issues/api.py         REST view sets
issues/templates/     report, list, detail
```
