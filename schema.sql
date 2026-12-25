-- Local SQLite database for the recipe and grocery planner.
PRAGMA foreign_keys = ON;

-- ---------- Catalog: rebuilt from data/ by build_db.py ----------
CREATE TABLE ingredients (
  id               TEXT PRIMARY KEY,
  name             TEXT NOT NULL UNIQUE,
  aisle            TEXT NOT NULL,
  unit             TEXT NOT NULL,                       -- unit that recipes use
  units_per_pack   REAL NOT NULL CHECK (units_per_pack > 0),
  pack_label       TEXT NOT NULL,                       -- what you buy in the store
  pack_price       REAL NOT NULL CHECK (pack_price > 0),
  price_source     TEXT NOT NULL CHECK (price_source IN ('bls', 'estimate')),
  kcal_per_unit    REAL NOT NULL,
  protein_per_unit REAL NOT NULL,
  is_staple        INTEGER NOT NULL CHECK (is_staple IN (0, 1))
);
-- Allergen and diet tags, such as dairy, gluten, meat.
CREATE TABLE ingredient_tags (
  ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
  tag           TEXT NOT NULL,
  PRIMARY KEY (ingredient_id, tag)
);
CREATE TABLE recipes (
  id            TEXT PRIMARY KEY,
  title         TEXT NOT NULL,
  cuisine       TEXT NOT NULL,
  base_servings INTEGER NOT NULL CHECK (base_servings > 0),
  total_minutes INTEGER NOT NULL CHECK (total_minutes > 0),
  steps_json    TEXT NOT NULL, -- JSON list of steps
  source_url    TEXT,          -- web page of an imported recipe
  source_author TEXT,
  source_kcal   REAL,          -- per serving, as published; NULL = work it out
  source_protein REAL
);
CREATE TABLE recipe_meal_types (
  recipe_id TEXT NOT NULL REFERENCES recipes(id),
  meal_type TEXT NOT NULL CHECK (meal_type IN ('breakfast', 'lunch', 'dinner')),
  PRIMARY KEY (recipe_id, meal_type)
);
CREATE TABLE recipe_ingredients (
  recipe_id     TEXT NOT NULL REFERENCES recipes(id),
  ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
  quantity      REAL NOT NULL CHECK (quantity > 0),     -- for base_servings
  PRIMARY KEY (recipe_id, ingredient_id)
);

-- ---------- What the person does in the app ----------
CREATE TABLE users (
  id            INTEGER PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,                   -- always lower case
  password_hash TEXT NOT NULL,                          -- never the password itself
  people        INTEGER NOT NULL DEFAULT 2 CHECK (people BETWEEN 1 AND 20)
);
-- One row per browser that is logged in.
CREATE TABLE sessions (
  token_hash TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL                           -- seconds since 1970
);
CREATE TABLE meal_plans (
  id         INTEGER PRIMARY KEY,
  user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE, -- NULL = made before accounts existed
  week_start TEXT NOT NULL,                             -- Monday, YYYY-MM-DD
  budget     REAL CHECK (budget IS NULL OR budget > 0),
  UNIQUE (user_id, week_start)
);
CREATE TABLE meal_plan_entries (
  id        INTEGER PRIMARY KEY,
  plan_id   INTEGER NOT NULL REFERENCES meal_plans(id) ON DELETE CASCADE,
  day       INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6), -- 0 = Monday
  meal_type TEXT NOT NULL CHECK (meal_type IN ('breakfast', 'lunch', 'dinner')),
  recipe_id TEXT NOT NULL REFERENCES recipes(id),
  servings  INTEGER NOT NULL CHECK (servings > 0),
  UNIQUE (plan_id, day, meal_type)
);
-- Things usually at home. They start unticked on every grocery list.
CREATE TABLE pantry (
  ingredient_id TEXT PRIMARY KEY REFERENCES ingredients(id)
);
-- A tick or untick on one week's list. It wins over the pantry.
CREATE TABLE grocery_choices (
  plan_id       INTEGER NOT NULL REFERENCES meal_plans(id) ON DELETE CASCADE,
  ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
  buy           INTEGER NOT NULL CHECK (buy IN (0, 1)),
  PRIMARY KEY (plan_id, ingredient_id)
);

-- ---------- Views ----------
-- Cost here is the share of each pack used, for comparing recipes.
CREATE VIEW recipe_summary AS
SELECT r.id, r.title, r.cuisine, r.base_servings, r.total_minutes,
  ROUND(SUM(ri.quantity / i.units_per_pack * i.pack_price) / r.base_servings, 2) AS cost_per_serving,
  COALESCE(r.source_kcal, ROUND(SUM(ri.quantity * i.kcal_per_unit) / r.base_servings)) AS kcal_per_serving,
  COALESCE(r.source_protein, ROUND(SUM(ri.quantity * i.protein_per_unit) / r.base_servings)) AS protein_per_serving,
  r.source_url
FROM recipes r
JOIN recipe_ingredients ri ON ri.recipe_id = r.id
JOIN ingredients i ON i.id = ri.ingredient_id
GROUP BY r.id;

CREATE VIEW recipe_tags AS
SELECT DISTINCT ri.recipe_id, t.tag
FROM recipe_ingredients ri JOIN ingredient_tags t USING (ingredient_id);

-- Always worked out from the current plan, so it can't go out of date.
-- Cost here is whole packs, because that is what you pay at the store.
CREATE VIEW grocery_list AS
WITH need AS (
  SELECT e.plan_id, ri.ingredient_id,
         SUM(ri.quantity * e.servings / r.base_servings) AS quantity
  FROM meal_plan_entries e
  JOIN recipes r ON r.id = e.recipe_id
  JOIN recipe_ingredients ri ON ri.recipe_id = r.id
  GROUP BY e.plan_id, ri.ingredient_id
), packed AS (
  -- Rounds up to whole packs. The small allowance absorbs float noise.
  SELECT need.*, i.name, i.aisle, i.unit, i.pack_label, i.pack_price, i.is_staple,
         CAST(quantity / i.units_per_pack + 0.999999 AS INTEGER) AS packs
  FROM need JOIN ingredients i ON i.id = need.ingredient_id
)
SELECT p.plan_id, p.ingredient_id, p.name, p.aisle, ROUND(p.quantity, 2) AS quantity, p.unit,
       p.packs, p.pack_label, ROUND(p.packs * p.pack_price, 2) AS cost, p.is_staple,
       COALESCE(c.buy, CASE WHEN pa.ingredient_id IS NULL THEN 1 ELSE 0 END) AS buy
FROM packed p
LEFT JOIN pantry pa ON pa.ingredient_id = p.ingredient_id
LEFT JOIN grocery_choices c ON c.plan_id = p.plan_id AND c.ingredient_id = p.ingredient_id;
