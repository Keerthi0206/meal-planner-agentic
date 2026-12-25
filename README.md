# Meal planner

Browse recipes, plan a week of meals, and get a grocery list that adds itself up. It runs on your own computer. It has 151 recipes.

## Start it

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer.
2. Windows: double-click `start.bat`. Mac or Linux: open a terminal in this folder and run `sh start.sh`.
3. The app opens at http://localhost:8000. The first start takes a few minutes because it installs what it needs.

Keep the window open while you use the app. Press Ctrl+C in it to stop.

## Accounts

Each person creates an account with an email and a password, and has their own plans, budget and grocery ticks. No email is sent.

- **First account:** plans you made before accounts existed go to the first account created. A copy of the old database is kept as `planner-before-accounts.db`.
- **Forgot a password?** Close the app and run `.venv/bin/python reset_password.py` in this folder (on Windows, `.venv\Scripts\python reset_password.py`).
- **Who can reach it:** only people using this computer. Putting it online needs a server with HTTPS first.

## Run it with Docker (optional)

With [Docker Desktop](https://www.docker.com/products/docker-desktop/) open, run these in this folder. No Python is needed.

| To | Run |
|---|---|
| Start, or update after a code change | `docker compose up -d --build`, then open http://localhost:8000 |
| Use a new key from `.env` | `docker compose up -d` |
| Stop | `docker compose down` |
| See messages from the app | `docker compose logs -f` |
| Set a forgotten password | `docker compose exec app python reset_password.py` |

Plans are kept in a Docker volume, separate from the `planner.db` that `start.sh` uses. To bring that file into Docker, which **replaces any plans already there**:

```
docker compose down
docker compose run --rm --build -v ./planner.db:/old.db:ro app cp /old.db /data/planner.db
```

`docker compose down -v` deletes the plans in Docker. Only one of `start.sh` and Docker can run at a time.

## Turn on the chat helper (optional)

The app works without AI. With it, the **Ask the helper** button on every page opens a chat that does things for you:

- "Plan chicken and vegetarian meals for 2, 6 days, under $60"
- "I already have rice and eggs" crosses them off the grocery list
- "Swap Tuesday dinner for a curry" or "make Sunday dinner for 6"
- "What can I cook with chicken and spinach?"

It makes the changes itself and shows each one with a tick. **Undo**, or typing "undo that", takes back the latest changes. What you type, your planned meals and your grocery list are sent to the AI you choose.

To turn it on, copy `.env.example` to a new file named `.env`, fill in one option, and reload the page. If it is off, the chat says why.

| Option | What it needs | Where your messages go |
|---|---|---|
| Google Gemini | A key from [Google AI Studio](https://aistudio.google.com/apikey) | To Google, which may use them to improve its products if the key is on the free tier |
| Ollama | [Ollama](https://ollama.com) and a 5 GB download (`ollama pull qwen3:8b`) | They stay on your computer |

With a Gemini key, the app starts with Google's newest Flash model and moves to another free one when it is busy. To start with a different one, add a line like `AGENT_MODEL=gemini-3.5-flash-lite`.

## Good to know

- **Two kinds of cost.** A recipe's cost counts only the part of each pack it uses. The grocery total counts whole packs, because that is what you pay. The budget is compared with the grocery total.
- **Prices** are US averages and estimates, not your store's prices. To correct one, change `pack_price` in `data/ingredients.csv` and restart. Rows with a `bls_calc` value use that instead, so clear it first.
- **Diet filters** are not reliable enough for a serious allergy. Check the labels.
- **Your plans** are saved in `planner.db`. Copy that file to back them up.

## Moving to a newer version

Close the app. Unzip the new version into its own folder, then copy `planner.db` from the old folder into the new one. If you made a `.env` file or changed anything in `data/`, copy that too.

## Adding recipes

Add them to `data/recipes.json` and restart. The 108 recipes in `data/recipes_imported.json` came from Allrecipes, so check the rights before publishing the app. Without that file the app has only its own 43 recipes, but remove those meals from every saved week first.

## For developers

| File | What it does |
|---|---|
| `app/planner.py` | Weeks, groceries, prices and the suggestion search |
| `app/agent.py` | The Google ADK agent and its tools. Prices and diet checks come from `planner.py`, never from the model |
| `app/accounts.py` | Sign-up, login and upgrading older databases |
| `app/main.py` | The web server and its API |
| `app/static/` | The pages, in plain HTML, CSS and JavaScript. `dish.js` draws each recipe's picture from its ingredients. The font is Gabarito (Open Font License) |
| `schema.sql`, `build_db.py`, `data/` | The database. It started from the project's meal planner data and adds accounts |

Run the tests with `.venv/bin/python -m unittest discover tests` (on Windows, `.venv\Scripts\python`).
