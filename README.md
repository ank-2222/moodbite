# MoodBite

Mood-based food recommendation app. Tell it how you feel, it picks your food.

---

## Project structure

```
moodbite/
├── backend/
│   ├── main.py          # FastAPI app — /chat, /order, /health
│   ├── gemini.py        # Gemini AI — mood detection + food recommendation
│   ├── claude_bridge.py # Claude CLI subprocess — order placement
│   └── requirements.txt
├── frontend/
│   ├── app.py           # Streamlit UI
│   └── requirements.txt
├── .env                 # API keys + feature flags
├── pyproject.toml       # uv dependencies
└── run.sh               # starts both servers
```

---

## Setup

```bash
# Install dependencies
uv sync

# Set your Gemini API key in .env
GEMINI_API_KEY=your_key
```

---

## Run

Both servers (one command):
```bash
bash run.sh
```

Or separately in two terminals:
```bash
# Terminal 1 — backend (http://localhost:8000)
uv run --directory backend uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2 — frontend (http://localhost:8501)
uv run streamlit run frontend/app.py --server.port 8501
```

---

## URLs

| | |
|---|---|
| App | http://localhost:8501 |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |

---

## Env flags (`.env`)

| Key | Default | Effect |
|---|---|---|
| `GEMINI_API_KEY` | — | Required. Gemini API key |
| `DRY_RUN` | `true` | `true` = simulate order (no payment). `false` = real order via Claude CLI |
| `MAX_ORDER_PRICE` | `500` | Hard ₹ ceiling — order blocked entirely if price exceeds this |
