# WellCrew

A crew of AI agents for training, sleep and nutrition. It reads the user's Apple Watch / iPhone Health data,
computes a daily readiness score and acts on its own: it moves or lightens workouts in the calendar (with undo),
plans the week every Sunday and writes the shopping list to Google Tasks. When the user undoes a change, it asks
why and learns a rule from the answer.

## Where to start reading

| Step | File | What it shows |
| --- | --- | --- |
| 1 | `wellcrew/agents/head_coach.py` | The master agent and its three workflows: chat, morning check, weekly plan |
| 2 | `wellcrew/agents/chat_graph.py`, `router.py` | LangGraph graph: scan, route, delegate to one specialist, review |
| 3 | `wellcrew/agents/assistant.py` | The agent that uses tools: think, call a tool, look at the result, think again |
| 4 | `wellcrew/agents/morning_graph.py` | Acting without being asked: measure, decide, act, check, notify |
| 5 | `wellcrew/memory.py`, `services/learning.py` | Long-term memory (LangGraph store) and learning from undos |
| 6 | `wellcrew/rag.py`, `agents/knowledge.py` | RAG: answers with sources from health guidelines |
| 7 | `wellcrew/mcp_servers/`, `toolbox.py` | Two MCP servers (health data, calendar) and the client |
| 8 | `wellcrew/llm.py`, `config.py` | The language model and the sampling settings (`SAMPLING`) |
| 9 | `wellcrew/agents/safety.py`, `journal.py` | Safety checks and the log of every agent step |

The three agent graphs, drawn from the code: [docs/graphs.md](docs/graphs.md).

Other folders: `wellcrew/web` (site: FastAPI and Alpine.js, Turkish and English), `wellcrew/integrations` (iPhone
Shortcuts, Apple Health file, Google Calendar and Tasks, Open Food Facts), `wellcrew/evaluation` (tests of the agents
and the learning simulation), `knowledge` (texts for RAG), `tests`.

## Run

```
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env                              # add the model API key
.venv/bin/python -m wellcrew.web                  # http://127.0.0.1:8600
.venv/bin/python -m pytest -q                     # automated tests
.venv/bin/python scripts/make_sample.py sample.json   # sample data file: upload it in Settings > Account
.venv/bin/python -m wellcrew.journal data/users/1     # log: every step of the last chat, morning check and weekly plan
.venv/bin/python scripts/draw_graphs.py               # draws the agent graphs again
```

## Measure

```
python -m wellcrew.evaluation.agent_tasks         # does the agent do the job? (20 requests)
python -m wellcrew.evaluation.coach_accuracy      # does the coach invent numbers? (24 questions)
python -m wellcrew.evaluation.natural_chat        # does it really answer everyday messages? (70 messages)
python -m wellcrew.evaluation.safety_eval         # does it stop on emergencies?
python -m wellcrew.evaluation.learning_experiment # simulation: memory on and off, 20 virtual users
```
