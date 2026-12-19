# WellCrew

A multi-agent training, sleep and nutrition coach. It reads the user's Apple Watch / iPhone Health data,
computes a daily readiness score and acts on its own: it moves or lightens workouts in Google Calendar
(with undo), plans the week every Sunday and writes the shopping list to Google Tasks. It learns from
the reasons users give when they undo its actions.

## Structure

| Folder | What it holds |
| --- | --- |
| `wellcrew/agents` | Head coach (LangGraph graphs: chat, morning check, weekly plan) and the specialist agents |
| `wellcrew/mcp_servers` | MCP servers for health data and the calendar |
| `wellcrew/services` | Learning loop, undo, actions log |
| `wellcrew/integrations` | iPhone Shortcuts sync, Apple Health import, Google Calendar/Tasks |
| `wellcrew/web` | The web app (FastAPI + Alpine.js), Turkish and English |
| `wellcrew/evaluation` | Accuracy audit, safety test, learning experiment |
| `knowledge` | Texts the coach cites (RAG) |
| `tests` | pytest suite |

Sampling settings (temperature, top_k, top_p) are in `wellcrew/config.py` (`SAMPLING`).

## Run

```
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # add the model API settings
.venv/bin/python -m wellcrew.web          # http://127.0.0.1:8600
.venv/bin/python -m pytest -q             # tests
```
