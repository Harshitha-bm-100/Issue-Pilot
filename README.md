# Issue-Pilot

People report issues, and staff triage them. Suggestions for category, priority, and a reply can be generated from the issue text.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
docker compose up -d
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Postgres (with pgvector) and Redis run in Docker. Database credentials come from `.env`, which is not committed. Copy `.env.example` if you do not have a `.env` yet.

Open http://127.0.0.1:8000/login/. After login you go to http://127.0.0.1:8000/issues/list/.

New issues start as Medium priority and category Other. Staff accounts can change status, priority, and category. Other logged-in users can read the list and the issue, but a save from them is rejected.
