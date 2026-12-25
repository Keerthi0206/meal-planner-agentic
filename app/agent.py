"""The recipe helper, built with Google ADK.

The model chooses which tool to call. The tools make the changes through planner.py, so prices,
diets and budgets never come from the model, and the ticks the person sees list what really changed.
"""
import asyncio
import contextlib
import datetime
import json
import logging
import os
import re
import threading
import uuid
from typing import Optional

from google.adk.agents import Agent
from google.adk.agents.run_config import RunConfig
from google.adk.events import Event
from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import ToolContext
from google.genai import types

from . import accounts, planner
from .planner import DAYS, DIETS, MEALS, PlannerError

APP = "meal_planner"
log = logging.getLogger("uvicorn.error")
MAX_MODEL_CALLS = 12  # per message, so a confused model can't loop forever

INSTRUCTION = f"""You are the kitchen helper inside a meal planner app. You chat with one person and do things in the app for them.

Do it, don't explain how to do it:
- Plan meals: plan_meals. It picks recipes that fit and adds them to the week.
- Add, swap or remove single meals: change_meals. Get recipe ids from search_recipes first.
- Change servings of planned meals: change_servings. Clear days or meals: clear_meals.
- "I have rice and eggs" or "take milk off the list": update_groceries with have. "Put milk back": need.
- "What can I cook with chicken and spinach?": cook_with.
- Budget: set_budget. How many people eat: set_people. Another week: go_to_week, before the other changes.
- "Undo that": undo_last_changes. It covers meals, groceries and the budget.
- Questions about recipes, the week or the list: search_recipes, get_recipe, get_week, get_groceries.
Several things in one message: do all of them.

How to talk:
- Be warm and brief, one to three sentences. The app shows a tick for each change you made, so do not list the changes again.
- After a change, say what matters: the new grocery total, whether it fits the budget, or a useful next step.
- If they ask you to plan but give no details at all, ask ONE short question first. If they gave any detail, go ahead and
  use the people and budget from the app status for the rest.
- When you ask something, or there is a natural next step, call offer_replies with 2 to 4 short replies they could tap.
- The person can undo your last changes with a button, so do not ask for permission. Two exceptions, where you ask first:
  replacing or clearing meals they did not mention, and guessing which item they mean when a tool says it is unclear.

Rules:
- Only mention recipes, prices, totals and items that a tool or the app status gave you. Never claim a change that no tool confirmed.
- Carry earlier requirements forward. If they said vegetarian before, keep it unless they change it.
- Diets you can filter: {", ".join(DIETS)}. Put any other food they can't or won't eat in avoid.
  For "only chicken and vegetarian", put the others in avoid: beef, pork, turkey, lamb, seafood.
  Also put chicken in include. Use include for any food they want to see in the week.
- In the current week, plan from today on, unless they name other days.
- Groceries are either at home or not. If they have less than the needed amount, say how much is needed and leave it on the list.
- If a tool returns notes, pass on what affects them.
- If they mention an allergy, remind them once to check the package labels.
- If they ask for something the app can't do, say so in one sentence and offer the closest thing it can do.
- Messages end with an app status in brackets. It is for you, so do not repeat or mention it.
- Write plain text without Markdown."""


class Run:
    """What happens while one message is answered: where it applies, what was changed, and how to undo it."""

    def __init__(self, user, week, servings, last=()):
        self.user, self.week, self.servings = user, week, servings
        self.lock = threading.Lock()  # a model may call several tools at once
        self.did, self.before, self.replies = [], {}, []
        self.last = last  # the changes made for an earlier message, which can still be undone

    def changing(self, con):
        if self.week not in self.before:
            self.before[self.week] = planner.snapshot(con, self.user, self.week)

    def changes(self):
        with contextlib.closing(planner.connect()) as con:
            out = [{"week": w, "before": b, "after": planner.snapshot(con, self.user, w)} for w, b in self.before.items()]
        return [c for c in out if c["before"] != c["after"]]


RUNS = {}  # run id -> Run. The ADK session only carries the id


async def _with_run(tool_context, work):
    """Run a tool on its own thread, all or nothing. A request that can't be done goes back to the model as text."""
    run = RUNS[tool_context.state["run"]]

    def go():
        with run.lock, contextlib.closing(planner.connect()) as con:
            done = len(run.did)
            try:
                with con:
                    return work(con, run)
            except PlannerError as error:
                del run.did[done:]
                return {"error": str(error)}
            except Exception:
                log.exception("A tool of the chat helper failed")
                del run.did[done:]
                return {"error": "That did not work and nothing was changed. Try it another way."}
    return await asyncio.to_thread(go)


def _totals(con, run):
    week = planner.get_week(con, run.user, run.week)
    return {"grocery_total": week["grocery_total"], "budget": week["budget"],
            "over_budget_by": round(max(0, week["grocery_total"] - week["budget"]), 2) if week["budget"] else 0}


def _count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _names(names, most=5):
    names = list(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _meal_types(meals):
    out = [m.strip().lower().rstrip("s") for m in meals or []]
    out = [{"lunche": "lunch"}.get(m, m) for m in out]
    if set(out) - set(MEALS):
        raise PlannerError("Meals can only be breakfast, lunch or dinner.")
    return out or None


def _diets(diets):
    return [re.sub(r"[\s-]+", "_", d.strip().lower()) for d in diets or []]


def _day_numbers(days):
    out = []
    for d in days or []:
        key = d.strip().lower()
        if key in ("weekday", "weekdays"):
            out += range(5)
        elif key in ("weekend", "weekends"):
            out += [5, 6]
        elif key.replace(" ", "") in ("everyday", "all", "alldays", "daily"):
            out += range(7)
        else:
            found = [i for i, name in enumerate(DAYS) if len(key) >= 3 and name.lower().startswith(key[:3])]
            if not found:
                raise PlannerError(f"{d} is not a day of the week.")
            out += found
    return out or None


# ---------- Tools that change something ----------

async def plan_meals(
    tool_context: ToolContext,
    servings: int = 0,
    budget: Optional[float] = None,
    days: Optional[list[str]] = None,
    meals: Optional[list[str]] = None,
    diets: Optional[list[str]] = None,
    avoid: Optional[list[str]] = None,
    include: Optional[list[str]] = None,
    cuisines: Optional[list[str]] = None,
    max_minutes: Optional[int] = None,
    max_calories: Optional[int] = None,
    min_protein: Optional[int] = None,
    already_at_home: Optional[list[str]] = None,
    replace_planned_meals: bool = False,
) -> dict:
    """Picks varied meals that meet every requirement and adds them to the free places in the week.

    Args:
      servings: Servings of each meal, usually the number of people. 0 uses the app's setting.
      budget: Most to spend on the whole week's shopping, in US dollars. Leave out to use the week's saved budget.
      days: Day names such as "Monday". Leave out for all seven days.
      meals: Any of "breakfast", "lunch", "dinner". Leave out for all three.
      diets: Diet filters, such as "vegetarian" or "gluten_free".
      avoid: Foods to leave out, such as "mushrooms" or "peanuts".
      include: Foods they want in some of the meals, such as "chicken".
      cuisines: Preferred cuisines, such as "Indian".
      max_minutes: Longest total cooking time of a meal.
      max_calories: Most calories per serving.
      min_protein: Least grams of protein per serving.
      already_at_home: Groceries they already have, such as "rice". Use "basics" for salt, oil and spices.
      replace_planned_meals: True only if they want to replace meals that are already planned.
    """
    def work(con, run):
        limit = budget or planner.get_week(con, run.user, run.week)["budget"]
        found = planner.suggest(con, run.user, run.week, servings or run.servings, limit, _day_numbers(days), _meal_types(meals),
                                _diets(diets), avoid, cuisines, max_minutes, max_calories, min_protein, already_at_home,
                                replace_planned_meals, include=include)
        if found["meals"]:
            run.changing(con)
            home = [i["id"] for i in found["at_home"]]
            planner.apply_proposal(con, run.user, run.week, found["meals"], home, budget)
            run.did.append(f"Added {_count(len(found['meals']), 'meal')} to your week")
            kept = {i["ingredient_id"] for i in planner.get_groceries(con, run.user, run.week)["items"] if i["at_home"]}
            marked = [i["name"] for i in found["at_home"] if i["id"] in kept]
            if marked:
                run.did.append(f"Marked as at home: {_names(marked)}")
        return {"added": [f"{m['day_name']} {m['meal_type']}: {m['title']} ({m['recipe_id']}), {m['servings']} servings"
                          for m in found["meals"]], "notes": found["notes"], **_totals(con, run)}
    return await _with_run(tool_context, work)


async def change_meals(tool_context: ToolContext, changes: list[str], servings: int = 0) -> dict:
    """Adds, swaps or removes single meals in the week.

    Args:
      changes: One line per meal: day, meal and recipe id, such as "Tuesday dinner chicken-curry".
        The day can also be "weekdays", "weekend" or "everyday".
        Use "none" as the recipe id to remove a meal, such as "Friday lunch none".
      servings: Servings for the meals added. 0 keeps the servings of the meal it replaces, or uses the app's setting.
    """
    def work(con, run):
        run.changing(con)
        planned = {(m["day"], m["meal_type"]): m for m in planner.get_week(con, run.user, run.week)["meals"]}
        for line in changes:
            parts = line.replace(":", " ").split()
            if len(parts) != 3:
                raise PlannerError(f"Could not read “{line}”. Write it like: Tuesday dinner chicken-curry")
            days, (meal,), recipe = _day_numbers([parts[0]]), _meal_types([parts[1]]), parts[2].lower()
            if recipe == "none" and not any((day, meal) in planned for day in days):
                raise PlannerError(f"No {meal} is planned for {parts[0]}.")
            for day in days:
                old, where = planned.get((day, meal)), f"{DAYS[day]} {meal}"
                if recipe != "none":
                    planner.set_meal(con, run.user, run.week, day, meal, recipe, servings or (old["servings"] if old else run.servings))
                    run.did.append(f"{where}: {planner.get_recipe(con, recipe)['title']}")
                elif old:
                    planner.remove_meal(con, run.user, run.week, day, meal)
                    run.did.append(f"Removed {old['title']} from {where}")
        return {"done": True, **_totals(con, run)}
    return await _with_run(tool_context, work)


def _planned(con, run, days, meals):
    days, meals = _day_numbers(days) or range(7), _meal_types(meals) or MEALS
    found = [m for m in planner.get_week(con, run.user, run.week)["meals"] if m["day"] in days and m["meal_type"] in meals]
    if not found:
        raise PlannerError("No meals are planned there.")
    return found


async def change_servings(
    tool_context: ToolContext, servings: int, days: Optional[list[str]] = None, meals: Optional[list[str]] = None,
) -> dict:
    """Changes how many servings planned meals have.

    Args:
      servings: The new number of servings.
      days: Day names. Leave out for every day.
      meals: Any of "breakfast", "lunch", "dinner". Leave out for all three.
    """
    def work(con, run):
        found = [m for m in _planned(con, run, days, meals) if m["servings"] != servings]
        if not found:
            raise PlannerError(f"Those meals already have {_count(servings, 'serving')}.")
        run.changing(con)
        for m in found:
            planner.set_meal(con, run.user, run.week, m["day"], m["meal_type"], m["recipe_id"], servings)
        run.did.append(f"Changed {_count(len(found), 'meal')} to {_count(servings, 'serving')}")
        return {"done": True, **_totals(con, run)}
    return await _with_run(tool_context, work)


async def clear_meals(tool_context: ToolContext, days: Optional[list[str]] = None, meals: Optional[list[str]] = None) -> dict:
    """Removes planned meals. With no days and no meals it clears the whole week.

    Args:
      days: Day names. Leave out for every day.
      meals: Any of "breakfast", "lunch", "dinner". Leave out for all three.
    """
    def work(con, run):
        found = _planned(con, run, days, meals)
        run.changing(con)
        for m in found:
            planner.remove_meal(con, run.user, run.week, m["day"], m["meal_type"])
        run.did.append(f"Removed {_count(len(found), 'meal')}")
        return {"done": True, **_totals(con, run)}
    return await _with_run(tool_context, work)


async def update_groceries(tool_context: ToolContext, have: Optional[list[str]] = None, need: Optional[list[str]] = None) -> dict:
    """Crosses items off this week's grocery list because they are at home, or puts them back on it.

    Args:
      have: Items they already have, such as "rice". Use "basics" for salt, oil and spices.
      need: Items to put back on the list.
    """
    def work(con, run):
        listed = planner.get_groceries(con, run.user, run.week)["items"]
        by_id = {i["ingredient_id"]: i for i in listed}
        result = {"unclear": []}
        for words, at_home, label in ((have, True, "Crossed off"), (need, False, "Back on the list")):
            ids, unclear = planner.find_at_home(con, words or [], set(by_id))
            result["unclear"] += unclear
            ids = [i for i in ids if bool(by_id[i]["at_home"]) != at_home]
            if ids:
                run.changing(con)
                planner.set_at_home(con, run.user, run.week, ids, at_home)
                run.did.append(f"{label}: {_names(by_id[i]['name'] for i in ids)}")
                result["crossed_off" if at_home else "put_back"] = [
                    f"{by_id[i]['name']} (the week needs {by_id[i]['quantity']} {by_id[i]['unit']})" for i in ids]
        return {**result, **_totals(con, run)}
    return await _with_run(tool_context, work)


async def set_budget(tool_context: ToolContext, budget: float) -> dict:
    """Sets the grocery budget of the week.

    Args:
      budget: US dollars. 0 removes the budget.
    """
    def work(con, run):
        run.changing(con)
        planner.set_budget(con, run.user, run.week, budget or None)
        run.did.append(f"Budget set to ${budget:g}" if budget else "Budget removed")
        return {"done": True, **_totals(con, run)}
    return await _with_run(tool_context, work)


async def set_people(tool_context: ToolContext, people: int) -> dict:
    """Sets how many people usually eat. New meals use it. Meals already planned keep their servings.

    Args:
      people: From 1 to 20.
    """
    def work(con, run):
        if not 1 <= people <= planner.MAX_SERVINGS:
            raise PlannerError(f"The number of people must be between 1 and {planner.MAX_SERVINGS}.")
        accounts.set_people(con, run.user, people)
        run.servings = people
        run.did.append(f"People eating set to {people}")
        return {"done": True}
    return await _with_run(tool_context, work)


async def go_to_week(tool_context: ToolContext, date: str) -> dict:
    """Shows another week in the app. Changes made after this apply to that week.

    Args:
      date: Any day in that week, as YYYY-MM-DD.
    """
    def work(con, run):
        try:
            day = datetime.date.fromisoformat(date)
        except ValueError:
            raise PlannerError("Write the date like 2026-12-28.") from None
        monday = day - datetime.timedelta(days=day.weekday())
        run.week = monday.isoformat()
        run.did.append(f"Went to the week of {monday:%B} {monday.day}")
        return _week_for_model(con, run)
    return await _with_run(tool_context, work)


async def undo_last_changes(tool_context: ToolContext) -> dict:
    """Takes back the changes made for the person's previous request."""
    def work(con, run):
        if run.did or not run.last:
            raise PlannerError("There is nothing to undo.")
        for change in run.last:
            run.week = change["week"]
            run.changing(con)
            planner.restore(con, run.user, **change)
        run.did.append("Took back the last changes")
        return _week_for_model(con, run)
    return await _with_run(tool_context, work)


# ---------- Tools that look something up ----------

def _week_for_model(con, run):
    week = planner.get_week(con, run.user, run.week)
    return {"week_starts": week["week"], **_totals(con, run),
            "meals": [f"{DAYS[m['day']]} {m['meal_type']}: {m['title']} ({m['recipe_id']}), {m['servings']} servings" for m in week["meals"]]}


async def get_week(tool_context: ToolContext) -> dict:
    """Gets the meals planned for the week, its budget and its grocery total."""
    return await _with_run(tool_context, _week_for_model)


async def get_groceries(tool_context: ToolContext) -> dict:
    """Gets the week's grocery list with amounts, packs, prices and which meals need each item."""
    def work(con, run):
        items = planner.get_groceries(con, run.user, run.week)["items"]
        return {**_totals(con, run), "already_at_home": [i["name"] for i in items if i["at_home"]], "to_buy": [
            f"{i['name']}: need {i['quantity']} {i['unit']}, buy {i['packs']} x {i['pack_label']}, ${i['cost']:.2f}, for {_names(i['used_in'], 3)}"
            for i in items if not i["at_home"]]}
    return await _with_run(tool_context, work)


async def cook_with(
    tool_context: ToolContext, ingredients: list[str], meal: str = "", diets: Optional[list[str]] = None, max_minutes: Optional[int] = None,
) -> dict:
    """Finds recipes that use food the person already has, and what they would still need to buy.

    Args:
      ingredients: What they have, such as ["chicken", "spinach", "rice"].
      meal: "breakfast", "lunch" or "dinner". Leave empty for any.
      diets: Diet filters, such as "vegetarian".
      max_minutes: Longest total cooking time.
    """
    def work(con, run):
        found, unknown = planner.recipes_using(con, ingredients, (_meal_types([meal]) or [None])[0] if meal else None, _diets(diets), max_minutes)
        return {"recipes": found[:8], "no_grocery_item_called": unknown,
                "note": "Salt, oil and spices are assumed to be at home and are not listed."}
    return await _with_run(tool_context, work)


async def search_recipes(
    tool_context: ToolContext, text: str = "", meal: str = "", cuisine: str = "", diets: Optional[list[str]] = None,
    max_minutes: Optional[int] = None,
) -> dict:
    """Finds recipes in the app. Every filter is optional.

    Args:
      text: Words to look for in the recipe name or its ingredients, such as "chicken".
      meal: "breakfast", "lunch" or "dinner".
      cuisine: Such as "Mexican".
      diets: Diet filters, such as "vegetarian".
      max_minutes: Longest total cooking time.
    """
    def work(con, run):
        wanted = set(_diets(diets))
        if wanted - set(DIETS):
            raise PlannerError(f"The app can only filter for: {', '.join(DIETS)}.")
        found = [r for r in planner.list_recipes(con)
                 if planner.text_matches(text, r)
                 and (not meal or meal.lower() in r["meal_types"])
                 and (not cuisine or cuisine.lower() == r["cuisine"].lower())
                 and wanted <= set(r["diets"])
                 and (max_minutes is None or r["total_minutes"] <= max_minutes)]
        keep = ("id", "title", "cuisine", "meal_types", "total_minutes", "cost_per_serving", "kcal_per_serving",
                "protein_per_serving")
        return {"count": len(found), "recipes": [{k: r[k] for k in keep} for r in found[:25]]}
    return await _with_run(tool_context, work)


async def get_recipe(tool_context: ToolContext, recipe_id: str) -> dict:
    """Gets one recipe's ingredients and cooking steps.

    Args:
      recipe_id: An id from search_recipes, such as "chicken-curry".
    """
    return await _with_run(tool_context, lambda con, run: planner.get_recipe(con, recipe_id))


async def offer_replies(tool_context: ToolContext, replies: list[str]) -> dict:
    """Shows buttons with replies the person can tap instead of typing.

    Args:
      replies: 2 to 4 short replies, written as the person would say them, such as "Make it vegetarian".
    """
    def work(con, run):
        run.replies = [r.strip()[:60] for r in replies if r.strip()][:4]
        return {"shown": True}
    return await _with_run(tool_context, work)


TOOLS = [plan_meals, change_meals, change_servings, clear_meals, update_groceries, set_budget, set_people, go_to_week,
         undo_last_changes, get_week, get_groceries, cook_with, search_recipes, get_recipe, offer_replies]


# ---------- Running the agent ----------

# What the person sees while each tool works.
DOING = {
    "plan_meals": "Choosing meals that fit…", "change_meals": "Updating your week…", "change_servings": "Updating your week…",
    "undo_last_changes": "Taking that back…",
    "clear_meals": "Updating your week…", "update_groceries": "Updating your grocery list…", "go_to_week": "Opening that week…",
    "get_week": "Checking your week…", "get_groceries": "Reading your grocery list…", "cook_with": "Looking for recipes that use that…",
    "search_recipes": "Searching the recipes…", "get_recipe": "Reading the recipe…",
}
WAIT_SECONDS = {"gemini": 40, "ollama": 240}  # longest wait for one step. A model on a home computer can be slow
KEEP_MESSAGES = 12


def _load_model(name):
    if name.startswith("ollama_chat/"):
        os.environ.setdefault("OLLAMA_API_BASE", "http://localhost:11434")
        from google.adk.models.lite_llm import LiteLlm
        return LiteLlm(model=name)
    # Trying another model works better than asking a busy one again, so no retries here.
    return Gemini(model=name, retry_options=types.HttpRetryOptions(attempts=1))


class Helper:
    """Answers chat messages. If one model is busy, the same message goes to the next one.

    Each message starts a fresh ADK session that is given the conversation as plain text. That way
    any model can carry on from any other, and a half-finished answer never confuses the next one.
    """

    def __init__(self, models):
        self.models = list(models)  # names, or model objects in tests. The one that worked last comes first
        self.sessions = InMemorySessionService()
        self.runners = {}
        self.chats = {}
        self.last_changes = {}

    def _runner(self, model):
        key = str(getattr(model, "model", model))
        if key not in self.runners:
            agent = Agent(name="recipe_helper", model=_load_model(model) if isinstance(model, str) else model,
                          instruction=INSTRUCTION, description="Plans meals and looks after the grocery list.",
                          tools=TOOLS)
            self.runners[key] = Runner(app_name=APP, agent=agent, session_service=self.sessions)
        return self.runners[key]

    async def ask(self, user, chat_id, message, week, servings, today=None):
        """Yield {"status"} and {"did"} while working, then one final {"reply", ...} or {"error"}."""
        if len(self.chats) > 500:
            self.chats.clear()
            self.last_changes.clear()
        history = self.chats.setdefault((user, chat_id), [])
        run_id, run = uuid.uuid4().hex, Run(user, week, servings, self.last_changes.get((user, chat_id), ()))
        RUNS[run_id] = run
        problem, reply, shown = None, None, 0
        try:
            for model in list(self.models):
                if problem:
                    yield {"status": "That AI model is busy. Trying another one…"}
                answer = {}
                try:
                    async for update in self._try(model, run_id, run, history, message, today, answer):
                        for text in run.did[shown:]:
                            yield {"did": text}
                        shown = len(run.did)
                        yield update
                    reply = answer.get("reply")
                    problem = None
                except Exception as error:
                    problem = error
                    log.warning("AI model %s failed: %s", getattr(model, "model", model), _short(error))
                    if not run.did and _worth_another_model(error):
                        continue  # nothing was changed yet, so another model can safely start over
                if not problem:
                    self.models.remove(model)
                    self.models.insert(0, model)
                break
            for text in run.did[shown:]:
                yield {"did": text}
            if problem and not run.did:
                yield {"error": explain_error(problem)}
                return
            if problem:
                reply = "I made these changes, but the AI stopped before finishing its answer. Check that nothing is missing."
            reply = reply or ("Done." if run.did else "I didn't get an answer. Please try asking again.")
            done = f"{reply}\n(Done in the app: {'; '.join(run.did)})" if run.did else reply
            history += [("user", message), ("model", done)]
            del history[:-KEEP_MESSAGES]
            changes = await asyncio.to_thread(run.changes)
            if changes:
                self.last_changes[user, chat_id] = changes
            yield {"reply": reply, "replies": run.replies, "week": run.week, "people": run.servings, "changes": changes}
        finally:
            del RUNS[run_id]

    async def _try(self, model, run_id, run, history, message, today, answer):
        runner = self._runner(model)
        user = str(run.user)
        session = await self.sessions.create_session(app_name=APP, user_id=user, state={"run": run_id})
        slow = str(getattr(model, "model", model)).startswith("ollama")
        try:
            for role, text in history:
                await self.sessions.append_event(session, Event(
                    author="user" if role == "user" else "recipe_helper", invocation_id="earlier",
                    content=types.Content(role=role, parts=[types.Part(text=text)])))
            status = await asyncio.to_thread(_app_status, run, today)
            events = runner.run_async(
                user_id=user, session_id=session.id, run_config=RunConfig(max_llm_calls=MAX_MODEL_CALLS),
                new_message=types.Content(role="user", parts=[types.Part(text=f"{message}\n\n[App status: {status}]")]))
            async with contextlib.aclosing(events):
                while True:
                    try:
                        async with asyncio.timeout(WAIT_SECONDS["ollama" if slow else "gemini"]):
                            event = await anext(events)
                    except StopAsyncIteration:
                        return
                    if event.error_code:
                        raise RuntimeError(f"{event.error_code}: {event.error_message}")
                    for call in event.get_function_calls():
                        yield {"status": DOING.get(call.name, "Working on it…")}
                    if event.get_function_responses():
                        yield {"status": "Thinking…"}
                    if event.content and event.author != "user":
                        # Some models write the answer in the same step as their last tool call.
                        text = "".join(p.text for p in event.content.parts or [] if p.text and not p.thought).strip()
                        answer["reply"] = text or answer.get("reply")
        finally:
            await self.sessions.delete_session(app_name=APP, user_id=user, session_id=session.id)


def _app_status(run, today):
    """What the person sees right now, so most requests need no lookup first."""
    with contextlib.closing(planner.connect()) as con:
        week = _week_for_model(con, run)
        items = planner.get_groceries(con, run.user, run.week)["items"]
    now = datetime.date.fromisoformat(today) if today else datetime.date.today()
    return json.dumps({"today": f"{now:%A} {now.isoformat()}", "people": run.servings, **week,
                       "groceries_to_buy": [i["name"] for i in items if not i["at_home"]],
                       "groceries_at_home": [i["name"] for i in items if i["at_home"]]}, ensure_ascii=False)


def _short(error):
    return f"{type(error).__name__} {error}"[:300]


def _kind(error):
    text = f"{type(error).__name__} {error}".lower()
    tests = [
        ("key", ("api key", "api_key", "permission_denied", "unauthenticated")),
        ("limit", ("resource_exhausted", "429", "ratelimit")),
        ("no ollama model", ("ollama_chatexception - {\"error\":\"model", "try pulling it")),
        ("busy", ("503", "overloaded", "unavailable", "500 internal", "timeout", "deadline")),
        ("offline", ("connect", "name or service", "nodename")),
        ("missing", ("404", "not_found")),
        ("steps", ("llmcallslimit",)),
    ]
    return next((kind for kind, words in tests if any(w in text for w in words)), "other")


def _worth_another_model(error):
    return _kind(error) in ("limit", "busy", "missing", "other")


def explain_error(error):
    """Turn a model failure into something the person can act on."""
    form = "The form on the Get ideas page still works."
    return {
        "key": "Google did not accept the API key. Check GOOGLE_API_KEY in the .env file, then ask again.",
        "limit": f"Your key has reached Google's free limit for now. Wait a minute and try again. If it keeps happening, the daily limit is used up. {form}",
        "no ollama model": "Ollama does not have that model yet. Run “ollama pull” with the model name from the .env file.",
        "busy": f"The AI is too busy to answer right now. Try again in a few minutes. {form}",
        "offline": f"The app could not reach the AI. If you use Ollama, check that it is running. Otherwise check your internet. {form}",
        "missing": f"That AI model is not available. Remove the AGENT_MODEL line from the .env file and ask again. {form}",
        "steps": "That took too many steps. Try asking for a little less at once.",
    }.get(_kind(error), f"The AI had a problem answering. Details are in the window where the app is running. {form}")
