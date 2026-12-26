# Tomato Live
Run:
    docker compose up -d
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:app --reload --env-file .env
API docs: http://localhost:8000/docs
