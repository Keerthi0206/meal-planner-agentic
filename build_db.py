"""Build planner.db from schema.sql and data/. Needs only Python.

    python build_db.py            create the database with the 43 starter recipes, or refresh it
    python build_db.py --all      also include the 108 imported recipes
    python build_db.py --reset    start over, which also deletes saved plans and pantry

A refresh keeps saved meal plans, pantry items and grocery choices.
"""
import argparse
import csv
import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).parent
DB_PATH = Path(os.getenv("PLANNER_DB") or ROOT / "planner.db")  # Docker keeps it in a volume
CATALOG = ["recipe_ingredients", "recipe_meal_types", "recipes", "ingredient_tags", "ingredients"]


def pack_price(row):
    """Return (price, source). bls_calc is 'price per unit * units in the pack'."""
    if row["bls_calc"]:
        unit_price, units = row["bls_calc"].split("*")
        return round(float(unit_price) * float(units), 2), "bls"
    return float(row["pack_price"]), "estimate"


def load_catalog(con, include_imported):
    with open(ROOT / "data" / "ingredients.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            price, source = pack_price(row)
            con.execute(
                "INSERT INTO ingredients VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (row["id"], row["name"], row["aisle"], row["unit"], float(row["units_per_pack"]),
                 row["pack_label"], price, source, float(row["kcal_per_unit"]),
                 float(row["protein_per_unit"]), int(row["is_staple"])),
            )
            for tag in filter(None, row["tags"].split(";")):
                con.execute("INSERT INTO ingredient_tags VALUES (?,?)", (row["id"], tag))
    recipes = []
    for name in ["recipes.json"] + (["recipes_imported.json"] if include_imported else []):
        recipes += json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
    for r in recipes:
        steps = json.dumps(r["steps"], ensure_ascii=False)
        con.execute(
            "INSERT INTO recipes VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["id"], r["title"], r["cuisine"], r["base_servings"], r["total_minutes"], steps,
             r.get("source_url"), r.get("author"), r.get("kcal"), r.get("protein")),
        )
        con.executemany("INSERT INTO recipe_meal_types VALUES (?,?)",
                        [(r["id"], m) for m in r["meal_types"]])
        con.executemany("INSERT INTO recipe_ingredients VALUES (?,?,?)",
                        [(r["id"], i, q) for i, q in r["ingredients"].items()])


def build(db_path=DB_PATH, reset=False, include_imported=False):
    db_path = Path(db_path)
    if reset:
        db_path.unlink(missing_ok=True)
    is_new = not db_path.exists()
    con = sqlite3.connect(db_path)
    try:
        if is_new:
            con.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        con.execute("PRAGMA foreign_keys = ON")
        with con:  # one transaction, so a bad data file leaves the old catalog in place
            con.execute("BEGIN")
            con.execute("PRAGMA defer_foreign_keys = ON")
            for table in CATALOG:
                con.execute(f"DELETE FROM {table}")
            load_catalog(con, include_imported)
        return con.execute("SELECT (SELECT COUNT(*) FROM recipes), (SELECT COUNT(*) FROM ingredients)").fetchone()
    finally:
        con.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the local recipe database.")
    parser.add_argument("--reset", action="store_true", help="also delete saved plans and pantry")
    parser.add_argument("--all", action="store_true", help="include the imported recipes")
    args = parser.parse_args()
    try:
        recipes, ingredients = build(reset=args.reset, include_imported=args.all)
    except sqlite3.IntegrityError as error:
        raise SystemExit(f"Nothing was changed: {error}. A saved plan may use a recipe or item that is "
                         "no longer in the data. If it uses an imported recipe, add --all.")
    print(f"{DB_PATH.name}: {recipes} recipes, {ingredients} ingredients")
