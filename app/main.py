"""The local web server: a small JSON API plus the pages in static/."""
import asyncio
import contextlib
import datetime
import importlib
import json
import logging
import os
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import build_db

from . import accounts, cloud, config, planner

ROOT = Path(__file__).parent.parent
STATIC = Path(__file__).parent / "static"
COOKIE = "meal_planner_login"
log = logging.getLogger("uvicorn.error")


@contextlib.asynccontextmanager
async def lifespan(app):
    # The recipes are re-read from data/ on every start. Saved plans are kept.
    imported = (ROOT / "data" / "recipes_imported.json").exists()
    accounts.upgrade_database(planner.DB_PATH)
    recipes, _ = build_db.build(planner.DB_PATH, include_imported=imported)
    log.info("%d recipes loaded", recipes)
    app.state.helpers = {}  # one per model and key, so a changed setting takes effect at once
    yield


app = FastAPI(title="Meal planner", lifespan=lifespan)
# Only this computer may use the app until it is set up for publishing with HTTPS.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


class UpdateTable:
    """After a page load or a change has been answered, brings the DynamoDB table up to date."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            user = scope.get("state", {}).get("user")
            if user and cloud.is_on() and (scope["method"] != "GET" or scope["path"] == "/api/me"):
                cloud.update_table_soon(user)


app.add_middleware(UpdateTable)


@app.exception_handler(planner.PlannerError)
async def planner_error(request: Request, error: planner.PlannerError):
    return JSONResponse({"detail": str(error)}, 400)


async def database():
    con = planner.connect()
    try:
        with con:  # saves on success, undoes everything on an error
            yield con
    finally:
        con.close()


DB = Annotated[planner.sqlite3.Connection, Depends(database, scope="function")]


def current_user(request: Request, con: DB, session: Annotated[Optional[str], Cookie(alias=COOKIE)] = None):
    user = accounts.find_user(con, session)
    if user is None:
        raise HTTPException(401, "Please log in.")
    request.state.user = user
    return user


# Any address that asks for a User only works for someone who is logged in.
User = Annotated[int, Depends(current_user)]
Servings = Annotated[int, Field(ge=1, le=planner.MAX_SERVINGS)]
Money = Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]
MealType = Literal["breakfast", "lunch", "dinner"]


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class ProfileIn(BaseModel):
    people: Servings


class MealIn(BaseModel):
    recipe_id: str
    servings: Servings


class SlotIn(MealIn):
    day: int = Field(ge=0, le=6)
    meal_type: MealType


class BudgetIn(BaseModel):
    budget: Optional[Money] = None


class MarkIn(BaseModel):
    items: list[str] = Field(max_length=500)
    at_home: bool


class ProposalIn(BaseModel):
    meals: list[SlotIn] = Field(max_length=21)
    at_home: list[str] = []
    budget: Optional[Money] = None


class SuggestIn(BaseModel):
    servings: Servings = 2
    budget: Optional[Money] = None
    days: Optional[list[int]] = None
    meal_types: Optional[list[MealType]] = None
    diets: list[str] = []
    avoid: list[str] = []
    cuisines: list[str] = []
    max_minutes: Optional[int] = None
    at_home: list[str] = []
    replace: bool = False


class ChatIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=2000)
    servings: Servings = 2
    today: Optional[datetime.date] = None  # the date where the person is


class WeekState(BaseModel):
    meals: list[SlotIn] = Field(max_length=21)
    at_home: list[str] = Field(max_length=500)
    budget: Optional[Money] = None


class ChangeIn(BaseModel):
    week: str
    before: WeekState
    after: WeekState


class UndoIn(BaseModel):
    changes: list[ChangeIn] = Field(min_length=1, max_length=10)


@app.get("/api/status")
def status():
    model, why_off = config.load()
    return {"chat_ready": model is not None, "why_off": why_off, "copies": cloud.is_on()}


def _log_in(con, response, user):
    token = accounts.start_session(con, user)
    response.set_cookie(COOKIE, token, max_age=accounts.SESSION_SECONDS, httponly=True, samesite="strict")
    return accounts.profile(con, user)


@app.post("/api/signup")
def signup(con: DB, response: Response, body: LoginIn):
    return _log_in(con, response, accounts.create_user(con, body.email, body.password))


@app.post("/api/login")
def login(con: DB, response: Response, body: LoginIn):
    return _log_in(con, response, accounts.check_password(con, body.email, body.password))


@app.post("/api/logout")
def logout(con: DB, response: Response, session: Annotated[Optional[str], Cookie(alias=COOKIE)] = None):
    accounts.end_session(con, session)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")
    return {}


@app.get("/api/me")
def me(con: DB, user: User):
    return accounts.profile(con, user)


@app.put("/api/me")
def update_me(con: DB, user: User, body: ProfileIn):
    accounts.set_people(con, user, body.people)
    return accounts.profile(con, user)


@app.get("/api/recipes")
def recipes(con: DB, user: User):
    return planner.list_recipes(con)


@app.get("/api/recipes/{recipe_id}")
def recipe(con: DB, user: User, recipe_id: str):
    return planner.get_recipe(con, recipe_id)


@app.get("/api/weeks/{week}")
def week(con: DB, user: User, week: str):
    return planner.get_week(con, user, week)


@app.put("/api/weeks/{week}/budget")
def budget(con: DB, user: User, week: str, body: BudgetIn):
    planner.set_budget(con, user, week, body.budget)
    return planner.get_week(con, user, week)


@app.put("/api/weeks/{week}/meals/{day}/{meal_type}")
def put_meal(con: DB, user: User, week: str, day: int, meal_type: str, body: MealIn):
    planner.set_meal(con, user, week, day, meal_type, body.recipe_id, body.servings)
    return planner.get_week(con, user, week)


@app.delete("/api/weeks/{week}/meals/{day}/{meal_type}")
def delete_meal(con: DB, user: User, week: str, day: int, meal_type: str):
    planner.remove_meal(con, user, week, day, meal_type)
    return planner.get_week(con, user, week)


@app.get("/api/weeks/{week}/groceries")
def groceries(con: DB, user: User, week: str):
    return planner.get_groceries(con, user, week)


@app.put("/api/weeks/{week}/groceries")
def mark_groceries(con: DB, user: User, week: str, body: MarkIn):
    planner.set_at_home(con, user, week, body.items, body.at_home)
    return planner.get_groceries(con, user, week)


@app.post("/api/weeks/{week}/suggest")
def suggest(con: DB, user: User, week: str, body: SuggestIn):
    return planner.suggest(con, user, week, **body.model_dump())


@app.post("/api/weeks/{week}/preview")
def preview(con: DB, user: User, week: str, body: ProposalIn):
    return planner.price_proposal(con, user, week, **body.model_dump())


@app.post("/api/weeks/{week}/apply")
def apply(con: DB, user: User, week: str, body: ProposalIn):
    planner.apply_proposal(con, user, week, **body.model_dump())
    return planner.get_week(con, user, week)


@app.get("/api/copies")
def copies(user: User):
    return cloud.list_copies(user)


@app.post("/api/copies")
def save_copy(con: DB, user: User):
    cloud.save_copy(con, user)
    return cloud.list_copies(user)


@app.post("/api/copies/{name}/restore")
def restore_copy(con: DB, user: User, name: str):
    cloud.restore_copy(con, user, name)
    return cloud.list_copies(user)


@app.post("/api/undo")
def undo(con: DB, user: User, body: UndoIn):
    for change in body.changes:
        planner.restore(con, user, change.week, change.before.model_dump(), change.after.model_dump())
    return {}


@app.post("/api/weeks/{week}/chat")
async def chat(request: Request, user: User, week: str, body: ChatIn):
    planner.check_week(week)
    model, why_off = await asyncio.to_thread(config.load)
    if not model:
        return JSONResponse({"detail": why_off}, 503)
    helpers = request.app.state.helpers
    setting = (model, os.getenv("GOOGLE_API_KEY"))

    async def answer():
        yield {"status": "Starting the AI…"}
        # Loaded on first use, on another thread, because ADK takes a few seconds to load.
        agent = await asyncio.to_thread(importlib.import_module, "app.agent")
        if setting not in helpers:
            helpers[setting] = agent.Helper(config.models(model))
        yield {"status": "Asking the AI…"}
        try:
            async for update in helpers[setting].ask(user, body.session_id, body.message, week, body.servings, body.today and body.today.isoformat()):
                yield update
        except Exception:
            log.exception("The recipe helper failed")
            yield {"error": "Something went wrong in the app. Details are in the window where it is running."}

    async def lines():
        async with contextlib.aclosing(answer()) as updates:
            async for update in updates:
                yield json.dumps(update) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
