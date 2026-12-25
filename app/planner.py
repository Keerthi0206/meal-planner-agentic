"""Everything the app knows how to do with recipes, weeks and groceries.

The web pages and the ADK agent both go through this file, so a price or a
diet rule behaves the same whichever one asked. `user` is always the account id,
and every plan is looked up through plan_id, so nobody can reach another plan.
"""
import json
import random
import re
import sqlite3
from collections import Counter
from datetime import date

from build_db import DB_PATH

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MEALS = ["breakfast", "lunch", "dinner"]
MAX_SERVINGS = 20

# Each diet is the set of ingredient tags it leaves out.
DIETS = {
    "vegetarian": {"meat", "fish", "shellfish"},
    "vegan": {"meat", "fish", "shellfish", "dairy", "egg", "honey"},
    "pescatarian": {"meat"},
    "gluten_free": {"gluten"},
    "dairy_free": {"dairy"},
    "egg_free": {"egg"},
    "nut_free": {"peanut", "tree_nut"},
    "no_beef": {"beef"},
    "no_pork": {"pork"},
}
# Everyday words that stand for a tag, on top of the tag names themselves.
TAG_WORDS = {"nut": {"peanut", "tree_nut"}, "seafood": {"fish", "shellfish"}, "milk": {"dairy"}, "wheat": {"gluten"}}


class PlannerError(ValueError):
    """A request that can't be done. The message is written for the person."""


def connect(path=None):
    # The server may open and use a connection on different threads, but never on two at once.
    con = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


# ---------- Recipes ----------

def list_recipes(con):
    recipes = rows(con, "SELECT * FROM recipe_summary ORDER BY title")
    tags, meals, items = {}, {}, {}
    for r in con.execute("SELECT recipe_id, tag FROM recipe_tags"):
        tags.setdefault(r["recipe_id"], set()).add(r["tag"])
    for r in con.execute("SELECT recipe_id, meal_type FROM recipe_meal_types"):
        meals.setdefault(r["recipe_id"], set()).add(r["meal_type"])
    for r in con.execute("""SELECT ri.recipe_id, i.name FROM recipe_ingredients ri
                            JOIN ingredients i ON i.id = ri.ingredient_id"""):
        items.setdefault(r["recipe_id"], []).append(r["name"])
    for r in recipes:
        own = tags.get(r["id"], set())
        r["meal_types"] = [m for m in MEALS if m in meals[r["id"]]]
        r["diets"] = [d for d, banned in DIETS.items() if not banned & own]
        r["ingredient_names"] = sorted(items[r["id"]])
    return recipes


def get_recipe(con, recipe_id):
    found = [r for r in list_recipes(con) if r["id"] == recipe_id]
    if not found:
        raise PlannerError("That recipe is not in the app.")
    recipe = found[0]
    steps = con.execute("SELECT steps_json FROM recipes WHERE id = ?", (recipe_id,)).fetchone()[0]
    recipe["steps"] = json.loads(steps) if steps else []
    recipe["ingredients"] = rows(con, """
        SELECT i.id, i.name, i.unit, ri.quantity, i.is_staple FROM recipe_ingredients ri
        JOIN ingredients i ON i.id = ri.ingredient_id WHERE ri.recipe_id = ?
        ORDER BY i.is_staple, ri.rowid""", recipe_id)
    return recipe


def text_matches(text, recipe):
    """True if every word appears in the recipe's name, cuisine or ingredients."""
    have = set(_words(" ".join([recipe["title"], recipe["cuisine"], *recipe["ingredient_names"]])))
    return set(_words(text)) <= have


# ---------- Matching what a person types to grocery items ----------

def _words(text):
    out = []
    for w in re.findall(r"[a-z]+", text.lower().replace("_", " ")):
        if w.endswith("oes"):
            w = w[:-2]
        elif w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.append(w)
    return out


def _contains(name, query):
    n, q = _words(name), _words(query)
    return bool(q) and set(q) <= set(n)


def find_to_avoid(con, words):
    """Everything that could match, because leaving out too much is safer than too little."""
    items = rows(con, "SELECT id, name FROM ingredients")
    tags = rows(con, "SELECT ingredient_id, tag FROM ingredient_tags")
    ids, unknown = set(), []
    for word in words:
        key = " ".join(_words(word))
        wanted = TAG_WORDS.get(key, {key.replace(" ", "_")})
        hits = {i["id"] for i in items if _contains(i["name"], word)}
        if key == "pepper":  # means the vegetable; black pepper is in nearly every recipe
            hits = {"bell_pepper"}
        hits |= {t["ingredient_id"] for t in tags if t["tag"] in wanted}
        ids |= hits
        if not hits:
            unknown.append(word)
    return ids, unknown


def _name_hits(items, word):
    """Items a word most likely means: "rice" is White rice, never Rice vinegar. Several hits mean it is unclear."""
    exact = [i for i in items if i["id"] == word or _words(i["id"]) == _words(word)
             or sorted(_words(i["name"])) == sorted(_words(word))]
    if exact:
        return exact
    hits = [i for i in items if _contains(i["name"], word)]
    return [i for i in hits if not {"broth", "bouillon"} & set(_words(i["name"]))] or hits


def find_at_home(con, words, on_list=None):
    """Only confident matches, because a wrong one leaves something off the list.

    With on_list (the ids on a week's grocery list) only those items can match. A word is still compared
    with every item first, so "rice" never crosses off Rice vinegar when White rice is not on the list.
    """
    items = rows(con, "SELECT id, name, aisle, is_staple FROM ingredients")
    listed = {i["id"] for i in items} if on_list is None else on_list
    ids, unclear = [], []
    for word in words:
        said = set(_words(word))
        if said and said <= {"basic", "staple", "salt", "oil", "spice", "and", "the"} and (len(said) > 1 or said & {"basic", "staple", "spice"}):
            ids += [i["id"] for i in items if i["id"] in listed and i["is_staple"] and (said != {"spice"} or i["aisle"] == "Spices")]
            continue
        hits = [i for i in _name_hits(items, word) if i["id"] in listed]
        if len(hits) == 1:
            ids.append(hits[0]["id"])
        elif hits:
            unclear.append(f"“{word}” could be {', '.join(i['name'] for i in hits[:5])}, so it is still on the list.")
        elif on_list is None:
            unclear.append(f"“{word}” is not one of the app's grocery items.")
        else:
            unclear.append(f"“{word}” is not on this week's grocery list.")
    return list(dict.fromkeys(ids)), unclear


def recipes_using(con, have, meal=None, diets=(), max_minutes=None):
    """Recipes that use what the person has, best match first, with what they would still need to buy."""
    items = rows(con, "SELECT id, name, is_staple, pack_price FROM ingredients")
    by_id = {i["id"]: i for i in items}
    groups = {word: {i["id"] for i in _name_hits(items, word)} for word in have}
    owned = set().union(*groups.values()) if groups else set()
    uses = {}
    for r in con.execute("SELECT recipe_id, ingredient_id FROM recipe_ingredients"):
        uses.setdefault(r["recipe_id"], set()).add(r["ingredient_id"])
    found = []
    for r in list_recipes(con):
        used = [word for word, ids in groups.items() if ids & uses[r["id"]]]
        if not used or (meal and meal not in r["meal_types"]) or not set(diets) <= set(r["diets"]) \
                or (max_minutes is not None and r["total_minutes"] > max_minutes):
            continue
        missing = [by_id[i] for i in uses[r["id"]] - owned if not by_id[i]["is_staple"]]
        found.append({"id": r["id"], "title": r["title"], "meal_types": r["meal_types"], "total_minutes": r["total_minutes"],
                      "uses": used, "still_to_buy": sorted(i["name"] for i in missing),
                      "cost_to_buy": round(sum(i["pack_price"] for i in missing), 2)})
    found.sort(key=lambda r: (-len(r["uses"]), r["cost_to_buy"]))
    return found, [word for word, ids in groups.items() if not ids]


# ---------- The week ----------

def check_week(week):
    try:
        d = date.fromisoformat(week)
    except ValueError:
        raise PlannerError("The week must be a date like 2026-12-28.") from None
    if d.weekday() != 0:
        raise PlannerError("A week must start on a Monday.")
    return d.isoformat()


def plan_id(con, user, week, create=False):
    week = check_week(week)
    if create:
        con.execute("INSERT OR IGNORE INTO meal_plans (user_id, week_start) VALUES (?,?)", (user, week))
    row = con.execute("SELECT id FROM meal_plans WHERE user_id = ? AND week_start = ?", (user, week)).fetchone()
    return row["id"] if row else None


# Only a mark made on that week's list counts. Every item starts as something to buy.
AT_HOME = """EXISTS (SELECT 1 FROM grocery_choices c
              WHERE c.plan_id = g.plan_id AND c.ingredient_id = g.ingredient_id AND c.buy = 0)"""


def get_week(con, user, week):
    pid = plan_id(con, user, week)
    meals = rows(con, """
        SELECT e.day, e.meal_type, e.recipe_id, e.servings, s.title, s.cuisine, s.total_minutes,
               s.cost_per_serving, s.kcal_per_serving, s.protein_per_serving
        FROM meal_plan_entries e JOIN recipe_summary s ON s.id = e.recipe_id
        WHERE e.plan_id = ? ORDER BY e.day""", pid)
    budget = con.execute("SELECT budget FROM meal_plans WHERE id = ?", (pid,)).fetchone()
    total = con.execute(f"SELECT COALESCE(SUM(cost), 0) FROM grocery_list g WHERE plan_id = ? AND NOT {AT_HOME}", (pid,)).fetchone()[0]
    return {"week": check_week(week), "meals": meals, "budget": budget[0] if budget else None, "grocery_total": round(total, 2)}


def check_meal(con, day, meal_type, recipe_id, servings):
    if not (isinstance(day, int) and 0 <= day <= 6) or meal_type not in MEALS:
        raise PlannerError("Pick a day of the week and breakfast, lunch or dinner.")
    if not 1 <= servings <= MAX_SERVINGS:
        raise PlannerError(f"Servings must be between 1 and {MAX_SERVINGS}.")
    if not con.execute("SELECT 1 FROM recipes WHERE id = ?", (recipe_id,)).fetchone():
        raise PlannerError(f"There is no recipe called {recipe_id}.")


def set_meal(con, user, week, day, meal_type, recipe_id, servings):
    check_meal(con, day, meal_type, recipe_id, servings)
    pid = plan_id(con, user, week, create=True)
    con.execute("""INSERT INTO meal_plan_entries (plan_id, day, meal_type, recipe_id, servings) VALUES (?,?,?,?,?)
                   ON CONFLICT (plan_id, day, meal_type) DO UPDATE SET recipe_id = excluded.recipe_id, servings = excluded.servings""",
                (pid, day, meal_type, recipe_id, servings))
    _forget_unused_marks(con, pid)


def remove_meal(con, user, week, day, meal_type):
    pid = plan_id(con, user, week)
    con.execute("DELETE FROM meal_plan_entries WHERE plan_id = ? AND day = ? AND meal_type = ?", (pid, day, meal_type))
    _forget_unused_marks(con, pid)


def set_budget(con, user, week, budget):
    if budget is not None and budget <= 0:
        raise PlannerError("The budget must be more than zero.")
    con.execute("UPDATE meal_plans SET budget = ? WHERE id = ?", (budget, plan_id(con, user, week, create=True)))


# ---------- Groceries ----------

def get_groceries(con, user, week):
    items = rows(con, f"""
        SELECT g.ingredient_id, g.name, g.aisle, g.quantity, g.unit, g.packs, g.pack_label, g.cost, g.is_staple,
               {AT_HOME} AS at_home
        FROM grocery_list g WHERE g.plan_id = ? ORDER BY g.aisle, g.name""", plan_id(con, user, week))
    used = {}
    for r in con.execute("""SELECT DISTINCT ri.ingredient_id, r.title FROM meal_plan_entries e
                            JOIN recipes r ON r.id = e.recipe_id JOIN recipe_ingredients ri ON ri.recipe_id = r.id
                            WHERE e.plan_id = ? ORDER BY r.title""", (plan_id(con, user, week),)):
        used.setdefault(r["ingredient_id"], []).append(r["title"])
    for i in items:
        i["used_in"] = used[i["ingredient_id"]]
    return {"items": items, "total": round(sum(i["cost"] for i in items if not i["at_home"]), 2)}


def check_ingredient(con, ingredient_id):
    if not con.execute("SELECT 1 FROM ingredients WHERE id = ?", (ingredient_id,)).fetchone():
        raise PlannerError("That grocery item is not in the app.")


def set_at_home(con, user, week, ingredient_ids, at_home):
    """Mark items as already at home for this week, or take the mark off again."""
    pid = plan_id(con, user, week, create=True)
    for item in ingredient_ids:
        check_ingredient(con, item)
        con.execute("DELETE FROM grocery_choices WHERE plan_id = ? AND ingredient_id = ?", (pid, item))
        if at_home:
            con.execute("INSERT INTO grocery_choices VALUES (?,?,0)", (pid, item))


def _forget_unused_marks(con, pid):
    """Drop marks for items that left the list, so an item always comes back unmarked."""
    con.execute("""DELETE FROM grocery_choices WHERE plan_id = ?1 AND ingredient_id NOT IN (
                     SELECT ri.ingredient_id FROM meal_plan_entries e JOIN recipe_ingredients ri ON ri.recipe_id = e.recipe_id
                     WHERE e.plan_id = ?1)""", (pid,))


# ---------- Undo ----------

def snapshot(con, user, week):
    """Everything a person can change in one week."""
    plan = get_week(con, user, week)
    return {"meals": sorted(({k: m[k] for k in ("day", "meal_type", "recipe_id", "servings")} for m in plan["meals"]),
                            key=lambda m: (m["day"], m["meal_type"])),
            "at_home": sorted(i["ingredient_id"] for i in get_groceries(con, user, week)["items"] if i["at_home"]),
            "budget": plan["budget"]}


def restore(con, user, week, before, after):
    """Put a week back to `before`, but only if nothing else changed since it became `after`."""
    if snapshot(con, user, week) != after:
        raise PlannerError("This week has changed since then, so it can't be undone in one step.")
    con.execute("DELETE FROM meal_plan_entries WHERE plan_id = ?", (plan_id(con, user, week, create=True),))
    for m in before["meals"]:
        set_meal(con, user, week, m["day"], m["meal_type"], m["recipe_id"], m["servings"])
    con.execute("DELETE FROM grocery_choices WHERE plan_id = ?", (plan_id(con, user, week),))
    set_at_home(con, user, week, before["at_home"], True)
    set_budget(con, user, week, before["budget"])


# ---------- Suggestions ----------

class _Prices:
    """Works out a week's shopping total quickly, by the same rule as the grocery_list view."""

    def __init__(self, con, user, week, at_home):
        self.packs = {r["id"]: (r["units_per_pack"], r["pack_price"]) for r in con.execute("SELECT * FROM ingredients")}
        self.uses = {}
        for r in con.execute("""SELECT ri.*, r.base_servings FROM recipe_ingredients ri JOIN recipes r ON r.id = ri.recipe_id"""):
            self.uses.setdefault(r["recipe_id"], []).append((r["ingredient_id"], r["quantity"] / r["base_servings"]))
        self.skip = set(at_home) | {r[0] for r in con.execute(
            "SELECT ingredient_id FROM grocery_choices WHERE plan_id = ? AND buy = 0", (plan_id(con, user, week),))}

    def total(self, meals):
        need = Counter()
        for recipe_id, servings in meals:
            for item, per_serving in self.uses[recipe_id]:
                need[item] += per_serving * servings
        cost = 0
        for item, quantity in need.items():
            if item not in self.skip:
                size, price = self.packs[item]
                cost += int(quantity / size + 0.999999) * price
        return cost


def price_proposal(con, user, week, meals, at_home=(), budget=None, notes=()):
    """Describe a set of meals that is not saved yet, with the week's shopping total if it were added."""
    at_home = list(dict.fromkeys(at_home))
    for item in at_home:
        check_ingredient(con, item)
    slots = {}
    for m in meals:
        check_meal(con, m["day"], m["meal_type"], m["recipe_id"], m["servings"])
        slots[m["day"], m["meal_type"]] = (m["recipe_id"], m["servings"])
    week_slots = {(m["day"], m["meal_type"]): (m["recipe_id"], m["servings"]) for m in get_week(con, user, week)["meals"]}
    summary = {r["id"]: r for r in con.execute("SELECT * FROM recipe_summary")}
    out = []
    for (day, meal), (rid, servings) in sorted(slots.items(), key=lambda s: (s[0][0], MEALS.index(s[0][1]))):
        s = summary[rid]
        out.append({"day": day, "day_name": DAYS[day], "meal_type": meal, "recipe_id": rid, "title": s["title"],
                    "servings": servings, "total_minutes": s["total_minutes"], "cuisine": s["cuisine"],
                    "cost_per_serving": s["cost_per_serving"], "replaces": (day, meal) in week_slots})
    total = round(_Prices(con, user, week, at_home).total((week_slots | slots).values()), 2)
    names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM ingredients")}
    return {"meals": out, "at_home": [{"id": i, "name": names[i]} for i in at_home], "budget": budget,
            "grocery_total": total, "within_budget": budget is None or total <= budget, "notes": list(notes)}


def suggest(con, user, week, servings=2, budget=None, days=None, meal_types=None, diets=None, avoid=None, cuisines=None,
            max_minutes=None, max_kcal=None, min_protein=None, at_home=None, replace=False, seed=None, include=None):
    """Fill the week's free slots with varied recipes that meet every requirement and, if possible, the budget."""
    days = sorted(set(range(7) if days is None else days))
    meal_types = [m for m in MEALS if m in (meal_types or MEALS)]
    if not days or not set(days) <= set(range(7)) or not meal_types:
        raise PlannerError("Pick at least one day and one meal.")
    if not 1 <= servings <= MAX_SERVINGS:
        raise PlannerError(f"Servings must be between 1 and {MAX_SERVINGS}.")
    if budget is not None and budget <= 0:
        raise PlannerError("The budget must be more than zero.")
    unknown_diets = set(diets or []) - set(DIETS)
    if unknown_diets:
        raise PlannerError(f"The app can't filter for {', '.join(sorted(unknown_diets))}. It knows: {', '.join(DIETS)}.")

    notes = []
    avoid_ids, unknown = find_to_avoid(con, avoid or [])
    for word in unknown:
        notes.append(f"No grocery item matches “{word}”, so nothing was left out for it.")
    home_ids, unclear = find_at_home(con, at_home or [])
    notes += unclear

    uses = {}
    for r in con.execute("SELECT recipe_id, ingredient_id FROM recipe_ingredients"):
        uses.setdefault(r["recipe_id"], set()).add(r["ingredient_id"])
    wanted_cuisines = {c.strip().lower() for c in cuisines or []}
    allowed = [r for r in list_recipes(con)
               if set(diets or []) <= set(r["diets"])
               and not uses[r["id"]] & avoid_ids
               and (max_minutes is None or r["total_minutes"] <= max_minutes)
               and (max_kcal is None or r["kcal_per_serving"] <= max_kcal)
               and (min_protein is None or r["protein_per_serving"] >= min_protein)]
    cuisine = {r["id"]: r["cuisine"] for r in allowed}
    missing = wanted_cuisines - {r["cuisine"].lower() for r in list_recipes(con)}
    if missing:
        notes.append(f"There are no {', '.join(sorted(c.title() for c in missing))} recipes in the app yet.")

    existing = {(m["day"], m["meal_type"]): (m["recipe_id"], m["servings"]) for m in get_week(con, user, week)["meals"]}
    choices, off_cuisine = {}, set()
    for meal in meal_types:
        fits = [r["id"] for r in allowed if meal in r["meal_types"]]
        if wanted_cuisines:
            matching = [r for r in fits if cuisine[r].lower() in wanted_cuisines]
            if len(matching) < min(3, len(days)) and len(matching) < len(fits):
                notes.append(f"Only {len(matching)} {meal} recipe{'' if len(matching) == 1 else 's'} matched the cuisine, so other cuisines fill in.")
                off_cuisine |= set(fits) - set(matching)
            else:
                fits = matching
        if fits:
            choices[meal] = fits
        else:
            notes.append(f"No {meal} recipe meets all of these requirements, so {meal} is left empty.")

    fixed = {} if replace else existing
    open_slots = [(d, m) for d in days for m in meal_types if m in choices and (d, m) not in fixed]
    if not open_slots:
        if choices:
            notes.append("Those meals are already planned. Choose to replace them if you want new ideas.")
        return price_proposal(con, user, week, [], home_ids, budget, notes)

    # Foods the person asked for go into about a quarter of the new meals.
    items, share, wanted_foods = rows(con, "SELECT id, name FROM ingredients"), max(1, round(len(open_slots) / 4)), []
    for word in include or []:
        ids = {i["id"] for i in _name_hits(items, word)}
        having = {rid for fits in choices.values() for rid in fits if uses[rid] & ids}
        if having:
            wanted_foods.append(having)
        else:
            notes.append(f"No recipe with “{word}” meets the other requirements.")

    kept = {slot: v for slot, v in existing.items() if slot not in open_slots}
    prices = _Prices(con, user, week, home_ids)
    rng = random.Random(seed)

    def score(pick):
        """Lower is better. Going over budget matters most, then repeats, then small preferences."""
        week_meals = kept | {slot: (rid, servings) for slot, rid in pick.items()}
        cost = prices.total(week_meals.values())
        counts = Counter(rid for rid, _ in week_meals.values())
        points = 4 * sum((n - 1) ** 2 for n in counts.values()) + 0.02 * cost
        points += 3 * sum(rid in off_cuisine for rid in pick.values())
        for d in range(7):
            today = [week_meals[d, m][0] for m in MEALS if (d, m) in week_meals]
            points += 10 * (len(today) - len(set(today)))
        for having in wanted_foods:
            points += 12 * max(0, share - sum(rid in having for rid in pick.values()))
        if budget is not None and cost > budget:
            points += 50 + 10 * (cost - budget)
        return points

    def improve(pick, groups):
        """Swap the recipe of one group of slots at a time, for as long as that helps."""
        current, improved = score(pick), True
        while improved:
            improved = False
            for group in rng.sample(groups, len(groups)):
                options = [(score(pick | dict.fromkeys(group, rid)), rng.random(), rid) for rid in choices[group[0][1]]]
                points, _, rid = min(options)
                if points < current - 1e-9:
                    pick, current, improved = pick | dict.fromkeys(group, rid), points, True
        return current, pick

    # Cooking the same few recipes again is what makes a tight budget possible, because whole packs get used up.
    # So besides a different recipe for every slot, also start from 4, 3, 2 and 1 recipes per meal.
    best_score, best = None, None
    for variety in [7, 7, 7] + ([4, 3, 3, 2, 1] if budget is not None else []):
        groups = {}
        for meal in choices:
            for i, slot in enumerate(s for s in open_slots if s[1] == meal):
                groups.setdefault((meal, i % variety), []).append(slot)
        groups = list(groups.values())
        pick = {slot: rid for g in groups for rid in [rng.choice(choices[g[0][1]])] for slot in g}
        points, pick = improve(pick, groups)
        points, pick = improve(pick, [[slot] for slot in open_slots])
        if best is None or points < best_score:
            best_score, best = points, pick

    meals = [{"day": d, "meal_type": m, "recipe_id": rid, "servings": servings} for (d, m), rid in best.items()]
    result = price_proposal(con, user, week, meals, home_ids, budget, notes)
    if not result["within_budget"]:
        result["notes"].append(f"The cheapest plan the app found costs ${result['grocery_total']:.2f}, which is over the budget. "
                               "Fewer meals or fewer servings, or marking what is already at home, will bring it down.")
    return result


def apply_proposal(con, user, week, meals, at_home=(), budget=None):
    for m in meals:
        set_meal(con, user, week, m["day"], m["meal_type"], m["recipe_id"], m["servings"])
    set_at_home(con, user, week, at_home, True)
    _forget_unused_marks(con, plan_id(con, user, week, create=True))
    if budget is not None:
        set_budget(con, user, week, budget)
