import { dish, itemPicture, panel } from "./dish.js?v=11";

const MEALS = ["breakfast", "lunch", "dinner"];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const DIETS = {
  vegetarian: "Vegetarian", vegan: "Vegan", pescatarian: "Pescatarian", gluten_free: "Gluten free", dairy_free: "Dairy free",
  egg_free: "Egg free", nut_free: "Nut free", no_beef: "No beef", no_pork: "No pork",
};
const COUNTED = new Set(["medium", "each"]); // units that read better left out: "2 onions", not "2 medium"
const PLURALS = new Set(["cup", "can", "clove", "slice", "stalk", "block", "cube"]);

const $ = (s, root = document) => root.querySelector(s);
const cap = (s) => s[0].toUpperCase() + s.slice(1);
const money = (n) => "$" + n.toFixed(2);
const state = { week: null, recipes: [], plan: null, people: 2, proposal: null, skipped: new Set(), again: null };

/* ---------- Small helpers ---------- */

// Builds an element. Text is always added as text, never as HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k in node && k !== "list") node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

async function api(path, method = "GET", body) {
  let res;
  try {
    res = await fetch("/api" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) });
  } catch {
    throw new Error("The app is not running. Start it again, then reload this page.");
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && state.plan) location.reload(); // logged out somewhere else, so back to the login page
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That value can't be used. Check it and try again.");
  return data;
}

let toastTimer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").hidePopover();
  $("#toast").showPopover(); // a popover, so it also shows on top of an open dialog
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").hidePopover(), 3500);
}
// Runs an action and shows any problem to the person.
const run = (fn) => async (...args) => { try { return await fn(...args); } catch (e) { toast(e.message); } };

function toISO(d) { return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-"); }
function dayDate(day) { const [y, m, d] = state.week.split("-").map(Number); return new Date(y, m - 1, d + day); }
function mondayOf(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7)); }
const shortDate = (d) => d.toLocaleDateString("en-US", { month: "short", day: "numeric" });

function amount(n) {
  const marks = [[0, ""], [0.125, "⅛"], [0.25, "¼"], [1 / 3, "⅓"], [0.5, "½"], [2 / 3, "⅔"], [0.75, "¾"], [1, ""]];
  let whole = Math.floor(n);
  const [value, mark] = marks.reduce((a, b) => (Math.abs(b[0] - (n - whole)) < Math.abs(a[0] - (n - whole)) ? b : a));
  if (value === 1) whole += 1;
  if (!whole && !mark) return "a pinch of";
  return (whole || "") + mark;
}
function measure(n, unit) {
  const a = amount(n);
  if (COUNTED.has(unit)) return a;
  const [first, ...rest] = unit.split(" ");
  const word = n > 1.01 && PLURALS.has(first) ? first + "s" : first;
  return a === "a pinch of" ? "a pinch" : [a, word, ...rest].join(" ");
}

// A recipe's picture on its own colour.
function plate(id, className = "plate") {
  const recipe = state.recipes.find((r) => r.id === id);
  const box = el("div", { className });
  box.style.background = panel(recipe);
  box.append(dish(recipe));
  return box;
}

/* ---------- Week bar and board ---------- */

async function loadWeek() {
  const week = state.week;
  const plan = await api(`/weeks/${week}`);
  if (week === state.week) showPlan(plan); // the person may have moved on to another week
}

function showPlan(plan) {
  state.plan = plan;
  const { budget, grocery_total: total, meals } = plan;
  $("#week-label").textContent = `${shortDate(dayDate(0))} – ${shortDate(dayDate(6))}`;
  $("#people").value = state.people;
  if (document.activeElement !== $("#budget")) $("#budget").value = budget ?? "";
  const spend = $("#spend");
  const over = budget != null && total > budget;
  spend.classList.toggle("over", over);
  spend.textContent = !meals.length ? "No meals planned yet"
    : budget == null ? `Groceries ${money(total)}`
    : over ? `Groceries ${money(total)}, ${money(total - budget)} over budget`
    : `Groceries ${money(total)}, ${money(budget - total)} left`;
  const meter = $("#meter");
  meter.hidden = budget == null || !meals.length;
  meter.classList.toggle("over", over);
  meter.firstElementChild.style.width = `${budget ? Math.min(100, (total / budget) * 100) : 0}%`;
  drawBoard();
}

function drawBoard() {
  const board = $("#board");
  const wide = matchMedia("(min-width: 1001px)").matches;
  const at = (day, meal) => state.plan.meals.find((m) => m.day === day && m.meal_type === meal);
  const today = toISO(new Date());
  const head = (day) => el("div", { className: "dayname" + (toISO(dayDate(day)) === today ? " today" : "") }, DAYS[day], el("span", { className: "meta" }, shortDate(dayDate(day))));
  const cells = [];
  if (!state.plan.meals.length) {
    cells.push(el("div", { className: "empty-note" }, el("div", { className: "trio" }, starters().map((r) => dish(r))),
      el("div", {}, el("h2", {}, "What are you hungry for this week?"), el("p", {}, "Pick a meal for any slot, or let the app fill the week for you.")),
      el("button", { className: "main", onclick: () => { location.hash = "ideas"; } }, "Get ideas")));
  }
  if (wide) {
    cells.push(el("div"), ...DAYS.map((_, d) => head(d)));
    for (const meal of MEALS) cells.push(el("div", { className: "mealname" }, cap(meal)), ...DAYS.map((_, d) => slot(d, meal, at(d, meal))));
  } else {
    DAYS.forEach((_, d) => cells.push(head(d), ...MEALS.flatMap((meal) => [el("div", { className: "mealname" }, cap(meal)), slot(d, meal, at(d, meal))])));
  }
  board.replaceChildren(...cells);
}

// Three plates for the welcome banner.
const starters = () => ["chicken-tacos", "chana-masala", "avocado-egg-toast"].map((id) => state.recipes.find((r) => r.id === id)).filter(Boolean);

function slot(day, meal, m) {
  const where = `${DAYS[day]} ${meal}`;
  if (!m) return el("div", { className: "slot" }, el("button", { className: "add", "aria-label": `Add ${where}`, onclick: () => pickRecipe(day, meal) }, "+ Add"));
  const url = `/weeks/${state.week}/meals/${day}/${meal}`;
  const serve = (n) => run(async () => showPlan(await api(url, "PUT", { recipe_id: m.recipe_id, servings: n })));
  return el("div", { className: "slot" }, el("article", { className: "meal" }, plate(m.recipe_id),
    el("button", { className: "title", onclick: run(() => openRecipe(m.recipe_id, { day, meal, servings: m.servings })) }, m.title),
    el("p", { className: "meta num" }, `${m.total_minutes} min · ${money(m.cost_per_serving)} each`),
    el("div", { className: "row" },
      el("div", { className: "serves", title: "Servings" },
        el("button", { "aria-label": `Fewer servings, ${where}`, disabled: m.servings <= 1, onclick: serve(m.servings - 1) }, "−"),
        el("output", { "aria-label": "Servings" }, String(m.servings)),
        el("button", { "aria-label": `More servings, ${where}`, disabled: m.servings >= 20, onclick: serve(m.servings + 1) }, "+")),
      el("button", { className: "link", "aria-label": `Remove ${where}`, onclick: run(async () => showPlan(await api(url, "DELETE"))) }, "Remove"))));
}

/* ---------- Recipes ---------- */

function matches(r, f) {
  const hay = (r.title + " " + r.cuisine + " " + r.ingredient_names.join(" ")).toLowerCase();
  return f.text.toLowerCase().split(/\s+/).every((w) => hay.includes(w))
    && (!f.meal || r.meal_types.includes(f.meal)) && (!f.cuisine || r.cuisine === f.cuisine)
    && (!f.diet || r.diets.includes(f.diet)) && (!f.minutes || r.total_minutes <= Number(f.minutes));
}

function recipeCards(list, onpick) {
  if (!list.length) return el("p", { className: "blank" }, "No recipe matches. Try removing a filter.");
  return el("ul", { className: "recipes" }, list.map((r) => el("li", {}, el("button", { className: "recipe", onclick: run(() => onpick(r)) }, plate(r.id),
    el("b", {}, r.title),
    el("span", { className: "meta" }, `${r.cuisine} · ${r.meal_types.join(", ")}${r.diets.includes("vegan") ? " · vegan" : r.diets.includes("vegetarian") ? " · vegetarian" : ""}`),
    el("span", { className: "facts num" }, el("span", {}, `${r.total_minutes} min`), el("span", {}, `${money(r.cost_per_serving)} a serving`), el("span", {}, `${Math.round(r.kcal_per_serving)} cal`))))));
}

function drawRecipes() {
  const list = state.recipes.filter((r) => matches(r, Object.fromEntries(new FormData($("#recipe-filters")))));
  $("#recipe-list").replaceChildren(
    el("p", { className: "count meta" }, `${list.length} recipe${list.length === 1 ? "" : "s"}. Cost counts only the part of each pack a recipe uses.`),
    recipeCards(list, (r) => openRecipe(r.id)));
}

function sheet(title, meta, picture, ...body) {
  const d = $("#dialog");
  const head = el("header", { className: picture ? "hero" : "" }, picture && dish(picture),
    el("div", {}, el("h2", { id: "sheet-title" }, title), el("p", { className: "num" }, meta)), el("button", { className: "close", onclick: () => d.close() }, "Close"));
  if (picture) head.style.background = panel(picture);
  d.replaceChildren(head, el("div", { className: "sheet" }, ...body));
  d.setAttribute("aria-labelledby", "sheet-title");
  if (!d.open) d.showModal();
  d.scrollTop = 0;
}

function pickRecipe(day, meal) {
  const list = el("div");
  const search = el("input", { type: "search", placeholder: "Search by name or ingredient", "aria-label": "Search recipes" });
  const all = el("input", { type: "checkbox" });
  const draw = () => list.replaceChildren(recipeCards(
    state.recipes.filter((r) => matches(r, { text: search.value, meal: all.checked ? "" : meal })),
    async (r) => {
      showPlan(await api(`/weeks/${state.week}/meals/${day}/${meal}`, "PUT", { recipe_id: r.id, servings: state.people }));
      $("#dialog").close();
    }));
  search.oninput = all.onchange = draw;
  draw();
  sheet(`${DAYS[day]} ${meal}`, `Adds ${state.people} serving${state.people === 1 ? "" : "s"}. You can change that on the week.`, null,
    el("div", { className: "filters" }, search, el("label", { className: "check" }, all, "Show every recipe")), list);
}

async function openRecipe(id, planned) {
  const r = await api(`/recipes/${encodeURIComponent(id)}`);
  const items = el("ul");
  const count = el("input", { type: "number", min: 1, max: 20, value: planned?.servings ?? state.people });
  const servings = () => Math.min(20, Math.max(1, Math.round(Number(count.value)) || 1));
  const draw = () => items.replaceChildren(...r.ingredients.map((i) => el("li", {}, `${measure((i.quantity * servings()) / r.base_servings, i.unit)} ${i.name.toLowerCase()}`)));
  count.oninput = draw;
  draw();
  const meal = el("select", {}, MEALS.map((m) => el("option", { value: m }, cap(m))));
  meal.value = planned?.meal ?? r.meal_types.at(-1);
  const inSlot = (d) => state.plan.meals.find((m) => m.day === d && m.meal_type === meal.value);
  const boxes = DAYS.map((d, i) => el("input", { type: "checkbox", value: i, "aria-label": d }));
  const picked = () => boxes.filter((b) => b.checked).map((b) => Number(b.value));
  boxes[planned?.day ?? Math.max(0, DAYS.findIndex((_, d) => !inSlot(d)))].checked = true;
  const all = el("button", { type: "button", className: "link", onclick: () => {
    const on = picked().length < 7;
    for (const b of boxes) b.checked = on;
    label();
  } });
  const effect = el("p", { className: "hint", role: "status" });
  const button = el("button", { className: "main", onclick: run(async () => {
    const days = picked();
    showPlan(await api(`/weeks/${state.week}/apply`, "POST", {
      meals: days.map((d) => ({ day: d, meal_type: meal.value, recipe_id: r.id, servings: servings() })),
    }));
    $("#dialog").close();
    toast(`${r.title}: ${meal.value} on ${days.length === 7 ? "every day" : days.map((d) => DAYS[d].slice(0, 3)).join(", ")}.`);
  }) });
  function label() {
    const days = picked();
    const already = days.filter((d) => inSlot(d)?.recipe_id === r.id);
    const replaced = days.filter((d) => inSlot(d) && !already.includes(d));
    all.textContent = days.length === 7 ? "Clear days" : "All days";
    button.disabled = !days.length;
    button.textContent = !days.length ? "Pick a day" : already.length === days.length ? "Update my week"
      : days.length === 1 ? `Add to ${DAYS[days[0]]}` : `Add to ${days.length} days`;
    effect.textContent = replaced.length ? `Replaces ${replaced.map((d) => `${inSlot(d).title} (${DAYS[d].slice(0, 3)})`).join(", ")}.` : "";
    effect.hidden = !replaced.length;
  }
  meal.onchange = label;
  for (const b of boxes) b.onchange = label;
  label();
  sheet(r.title, `${r.cuisine} · ${r.total_minutes} min · ${money(r.cost_per_serving)}, about ${Math.round(r.kcal_per_serving)} calories and ${Math.round(r.protein_per_serving)} g protein a serving`, r,
    el("div", { className: "addto" }, el("label", {}, "Servings a day", count), el("label", {}, "Meal", meal),
      el("fieldset", {}, el("legend", {}, "Days ", all), el("div", { className: "checks" }, boxes.map((b, i) => el("label", {}, b, el("span", {}, DAYS[i].slice(0, 3)))))),
      button, effect),
    el("div", { className: "cook" }, el("section", {}, el("h3", {}, "Ingredients"), items),
      el("section", {}, el("h3", {}, "Steps"), el("p", { className: "hint" }, `Amounts in the steps are for ${r.base_servings} servings.`), el("ol", {}, r.steps.map((s) => el("li", {}, s))))));
}

/* ---------- Groceries ---------- */

async function loadGroceries() {
  const week = state.week;
  const data = await api(`/weeks/${week}/groceries`);
  if (week === state.week) drawGroceries(data);
}

function drawGroceries({ items, total }) {
  const page = $("#page-groceries");
  if (!items.length) {
    page.replaceChildren(el("div", { className: "blank" }, "Your grocery list fills itself in once you plan some meals.",
      el("button", { className: "main", onclick: () => { location.hash = "week"; } }, "Plan my week")));
    return;
  }
  const mark = (list, atHome) => run(async () => {
    const focus = document.activeElement?.id;
    drawGroceries(await api(`/weeks/${state.week}/groceries`, "PUT", { items: list.map((i) => i.ingredient_id), at_home: atHome }));
    if (focus) document.getElementById(focus)?.focus();
    await loadWeek();
  });
  const row = (i) => el("li", { className: "item" + (i.at_home ? " home" : "") },
    el("label", {},
      el("input", { type: "checkbox", id: `have-${i.ingredient_id}`, checked: !!i.at_home, "aria-label": `I have ${i.name} at home`, onchange: mark([i], !i.at_home) }),
      itemPicture(i), el("span", {}, el("span", { className: "name" }, i.name),
        el("span", { className: "meta" }, `Need ${measure(i.quantity, i.unit)} · buy ${i.packs} × ${i.pack_label}`),
        el("span", { className: "meta" }, `For ${i.used_in.length > 3 ? `${i.used_in.slice(0, 2).join(", ")} and ${i.used_in.length - 2} more` : i.used_in.join(", ")}`))),
    el("span", { className: "price num" }, i.at_home ? "At home" : money(i.cost)));
  const buying = items.filter((i) => !i.at_home);
  const home = items.filter((i) => i.at_home);
  const basics = items.filter((i) => i.is_staple);
  const haveBasics = basics.filter((i) => i.at_home).length;
  const aisles = [...new Set(items.map((i) => i.aisle))];
  page.replaceChildren(
    el("div", { className: "listhead" },
      el("div", {}, el("h2", { className: "num" }, `${buying.length} to buy, ${money(total)}`), el("p", { className: "meta" }, "Tick anything you already have at home. Prices are US averages and estimates.")),
      el("div", { className: "actions" },
        basics.length > 0 && el("label", { className: "check toggle" },
          el("input", { type: "checkbox", id: "have-basics", checked: haveBasics === basics.length, indeterminate: haveBasics > 0 && haveBasics < basics.length,
            onchange: mark(basics, haveBasics < basics.length) }), "I have the salt, oil and spices"),
        home.length > 0 && el("button", { onclick: mark(home, false) }, "Untick all"),
        el("button", { onclick: run(async () => {
          const text = aisles.map((a) => [a, buying.filter((i) => i.aisle === a)]).filter(([, l]) => l.length)
            .map(([a, l]) => `${a}\n${l.map((i) => `- ${i.name}: ${i.packs} × ${i.pack_label}`).join("\n")}`).join("\n\n");
          await navigator.clipboard.writeText(text);
          toast("Grocery list copied.");
        }) }, "Copy list"),
        el("button", { onclick: () => print() }, "Print"))),
    el("div", { className: "aisles" }, aisles.map((a) => el("section", { className: "aisle", "data-aisle": a }, el("h3", {}, a, el("span", {}, `${buying.filter((i) => i.aisle === a).length} to buy`)), el("ul", {}, items.filter((i) => i.aisle === a).map(row))))));
}

/* ---------- Ideas: form and the suggestion card ---------- */

const words = (text) => text.split(/,|\band\b/).map((w) => w.trim()).filter(Boolean);
const slotKey = (m) => `${m.day}-${m.meal_type}`;

async function suggest() {
  const form = $("#idea-form");
  const f = new FormData(form);
  const button = $("button.main", form);
  const week = state.week;
  if (!f.getAll("meal").length || !f.getAll("day").length) return toast("Pick at least one meal and one day.");
  button.disabled = true;
  try {
    const p = await api(`/weeks/${week}/suggest`, "POST", {
      servings: state.people, budget: Number($("#budget").value) || null, days: f.getAll("day").map(Number), meal_types: f.getAll("meal"),
      diets: f.getAll("diet"), cuisines: f.get("cuisine") ? [f.get("cuisine")] : [], max_minutes: Number(f.get("minutes")) || null,
      avoid: words(f.get("avoid")), replace: !!f.get("replace"),
    });
    if (week === state.week) setProposal(p, suggest);
  } finally { button.disabled = false; }
}

function setProposal(p, again = null) {
  Object.assign(state, { proposal: p, skipped: new Set(), again });
  drawProposal();
  if (p && matchMedia("(max-width: 1000px)").matches) $("#proposal").scrollIntoView({ behavior: "smooth" });
}

const chosen = () => ({
  meals: state.proposal.meals.filter((m) => !state.skipped.has(slotKey(m))).map(({ day, meal_type, recipe_id, servings }) => ({ day, meal_type, recipe_id, servings })),
  at_home: state.proposal.at_home.map((i) => i.id), budget: state.proposal.budget,
});

async function toggleMeal(m, on) {
  state.skipped[on ? "delete" : "add"](slotKey(m));
  const now = state.proposal;
  const priced = await api(`/weeks/${state.week}/preview`, "POST", chosen());
  if (now !== state.proposal) return;
  now.grocery_total = priced.grocery_total;
  now.within_budget = priced.within_budget;
  drawProposal();
  $(`#pick-${slotKey(m)}`)?.focus();
}

function drawProposal() {
  const p = state.proposal;
  const box = $("#proposal");
  if (!p) return box.replaceChildren(el("p", { className: "blank" }, el("span", { className: "trio" }, starters().map((r) => dish(r))), "Suggested meals show up here. Nothing is added to your week until you say so."));
  const notes = p.notes.length > 0 && el("ul", { className: "notes" }, p.notes.map((n) => el("li", {}, n)));
  if (!p.meals.length) return box.replaceChildren(el("div", { className: "offer" }, el("h2", {}, "No meals to suggest"), el("p", { className: "total" }, "Try fewer requirements."), notes));
  const count = p.meals.length - state.skipped.size;
  const row = (m) => {
    const on = !state.skipped.has(slotKey(m));
    return el("tr", { className: on ? "" : "off" },
      el("td", {}, el("input", { type: "checkbox", id: `pick-${slotKey(m)}`, checked: on, "aria-label": `Include ${m.title}`, onchange: run((e) => toggleMeal(m, e.target.checked)) })),
      el("td", {}, plate(m.recipe_id, "plate mini")),
      el("td", {}, el("button", { className: "link", onclick: run(() => openRecipe(m.recipe_id, { day: m.day, meal: m.meal_type, servings: m.servings })) }, m.title),
        el("div", { className: "meta" }, `${cap(m.meal_type)} · ${m.cuisine} · ${m.total_minutes} min · serves ${m.servings}${m.replaces ? " · replaces your planned meal" : ""}`)),
      el("td", { className: "num" }, money(m.cost_per_serving * m.servings)));
  };
  const days = [...new Set(p.meals.map((m) => m.day))];
  const add = el("button", { className: "main", disabled: !count, onclick: run(async () => {
    add.disabled = true;
    try { showPlan(await api(`/weeks/${state.week}/apply`, "POST", chosen())); } catch (e) { add.disabled = false; throw e; }
    setProposal(null);
    location.hash = "week";
    toast(`Added ${count} meal${count === 1 ? "" : "s"} to your week.`);
  }) }, `Add ${count} to my week`);
  box.replaceChildren(el("div", { className: "offer" },
    el("h2", {}, "Suggested meals"),
    el("p", { className: "total num" }, `The week's groceries would cost ${money(p.grocery_total)}. `,
      p.budget != null && el("span", { className: p.within_budget ? "fits" : "over" }, p.within_budget ? `Within your ${money(p.budget)} budget.` : `${money(p.grocery_total - p.budget)} over your ${money(p.budget)} budget.`)),
    notes,
    el("div", { className: "buttons" }, add, state.again && el("button", { onclick: run(state.again) }, "Suggest others")),
    el("table", {}, days.map((d) => el("tbody", {}, el("tr", {}, el("th", { colSpan: 4, scope: "rowgroup" }, DAYS[d])), p.meals.filter((m) => m.day === d).map(row)))),
    el("p", { className: "hint" }, "Each meal shows the cost of the food it uses. The week's total is higher because stores sell whole packs.")));
}

/* ---------- The chat helper ---------- */

const CHAT = "meal-planner-chat"; // the conversation is kept in this browser tab, so a reload does not lose it
let talk = { id: null, log: [] };
let asking = null; // lets the Stop button end the message that is running

const keepTalk = () => sessionStorage.setItem(CHAT, JSON.stringify({ ...talk, log: talk.log.slice(-40) }));

function newChat() {
  asking?.abort();
  asking = null;
  $("#chat-form button").textContent = "Send";
  talk = { id: crypto.randomUUID(), email: talk.email, log: [] };
  keepTalk();
  drawTalk();
}

function drawTalk() {
  $("#chat-log").replaceChildren();
  say({ who: "helper", text: "Hi! I can plan your meals, change your week and look after your grocery list. Tell me what you need." }, false);
  for (const m of talk.log) say(m, false);
  offer(talk.log.length ? [] : state.plan?.meals.length
    ? ["What do I still need to buy?", "I have the salt, oil and spices", "What can I cook with chicken and spinach?"]
    : ["Plan my week", "Quick dinners under 30 minutes", "What can I cook with chicken and spinach?"]);
}

// Recipe names in an answer become links that open the recipe.
function withRecipes(text) {
  const titles = state.recipes.map((r) => r.title).sort((a, b) => b.length - a.length);
  const pattern = new RegExp(`(${titles.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return text.split(pattern).map((part, i) => {
    const recipe = i % 2 && state.recipes.find((r) => r.title.toLowerCase() === part.toLowerCase());
    return recipe ? el("a", { href: "#recipes", onclick: (e) => { e.preventDefault(); run(openRecipe)(recipe.id); } }, part) : part;
  });
}

const doneRow = (text) => el("li", {}, text);

function say({ who, text, did = [] }, keep = true) {
  const node = el("div", { className: `msg ${who}` },
    did.length > 0 && el("ul", { className: "did" }, did.map(doneRow)),
    text && el("p", {}, who === "helper" ? withRecipes(text) : text));
  $("#chat-log").append(node);
  if (keep) { talk.log.push({ who, text, did }); keepTalk(); }
  $("#chat-log").scrollTop = $("#chat-log").scrollHeight;
  return node;
}

function offer(replies) {
  $("#chat-replies").replaceChildren(...replies.map((text) => el("button", { type: "button", onclick: () => send(text) }, text)));
  $("#chat-log").scrollTop = $("#chat-log").scrollHeight;
}

function undoButton(changes) {
  const button = el("button", { className: "undo", onclick: run(async () => {
    button.disabled = true;
    try { await api("/undo", "POST", { changes }); } catch (e) { button.remove(); throw e; }
    button.replaceWith(el("p", { className: "hint" }, "Undone."));
    await refresh();
  }) }, "Undo");
  return button;
}

async function refresh() {
  await loadWeek();
  if (!$("#page-groceries").hidden) await loadGroceries();
}

// Sends one message and calls onupdate with each step until the answer is in.
async function chat(week, message, signal, onupdate) {
  const res = await fetch(`/api/weeks/${week}/chat`, {
    method: "POST", signal, headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: talk.id, message, servings: state.people, today: toISO(new Date()) }),
  });
  if (res.status === 401) location.reload();
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? "The app could not send that. Try again.");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let text = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error("The answer was cut off. Check that the app is still running, then ask again.");
    text += value;
    const lines = text.split("\n");
    text = lines.pop();
    for (const line of lines) {
      const update = JSON.parse(line);
      if (update.error) throw new Error(update.error);
      if (update.reply) return update;
      onupdate(update);
    }
  }
}

async function send(message) {
  if (asking || !message) return;
  const mine = asking = new AbortController();
  const form = $("#chat-form");
  const button = $("button", form);
  const week = state.week;
  button.textContent = "Stop";
  offer([]);
  say({ who: "you", text: message });
  const status = el("p", { className: "hint num" });
  const list = el("ul", { className: "did" });
  const wait = el("div", { className: "msg helper wait" }, list, el("span", { className: "dots", "aria-hidden": "true" }, el("i"), el("i"), el("i")), status);
  $("#chat-log").append(wait);
  const did = [];
  const started = Date.now();
  let doing = "Asking the AI…";
  const tick = () => {
    const seconds = Math.round((Date.now() - started) / 1000);
    status.textContent = `${doing}${seconds > 2 ? ` ${seconds} s` : ""}${seconds > 25 ? ". Slower than usual, but still working." : ""}`;
    $("#chat-log").scrollTop = $("#chat-log").scrollHeight;
  };
  tick();
  const timer = setInterval(tick, 1000);
  try {
    const answer = await chat(week, message, mine.signal, (update) => {
      if (update.did) { did.push(update.did); list.append(doneRow(update.did)); }
      if (update.status) doing = update.status;
      tick();
    });
    wait.remove();
    if (state.week === week) state.week = answer.week;
    state.people = answer.people;
    if (answer.changes.length) for (const b of document.querySelectorAll("#chat-log .undo")) b.remove(); // only the latest changes can be undone
    const node = say({ who: "helper", text: answer.reply, did });
    if (answer.changes.length) node.append(undoButton(answer.changes));
    offer(answer.replies);
  } catch (e) {
    wait.remove();
    if (asking !== mine) return; // a new chat was started
    if (e.name === "AbortError") say({ who: "helper", text: did.length ? "Stopped. The changes above stay in place." : "Stopped.", did });
    else {
      say({ who: "bad", text: e instanceof TypeError ? "The app is not running. Start it again, then reload this page." : e.message, did });
      form.message.value ||= message;
    }
  } finally {
    clearInterval(timer);
    if (asking === mine) { asking = null; button.textContent = "Send"; }
    await run(refresh)();
  }
}

function showChat(open) {
  $("#chat").hidden = !open;
  $("#chat-open").hidden = open;
  document.body.classList.toggle("chatting", open);
  $("#chat-open").setAttribute("aria-expanded", open);
  if (!open) return $("#chat-open").focus();
  $("#chat-log").scrollTop = $("#chat-log").scrollHeight;
  if (!$("#chat-form").hidden) $("#chat-form").message.focus(); else $("#chat-close").focus();
}

function setUpChat(status, email) {
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(CHAT)); } catch { /* start a new one */ }
  talk = saved?.id && saved.email === email ? saved : { id: crypto.randomUUID(), email, log: [] };
  drawTalk();
  $("#chat-form").hidden = $("#chat-replies").hidden = $("#chat-new").hidden = !status.chat_ready;
  if (!status.chat_ready) $("#chat-log").replaceChildren(el("div", { className: "msg helper" }, el("p", {}, `The AI is off. ${status.why_off} After fixing it, reload this page.`)));
}

/* ---------- Copies in S3 ---------- */

function drawCopies(names) {
  // 2026-12-25T01-20-00-123456.json is a time in UTC
  const when = (name) => new Date(name.slice(0, 10) + "T" + name.slice(11, 19).replaceAll("-", ":") + "Z")
    .toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });
  const act = (path, message) => run(async () => {
    drawCopies(await api(path, "POST"));
    await refresh();
    toast(message);
  });
  sheet("Copies of my plans", "Saved as files in S3, on LocalStack.", null,
    el("p", {}, "A copy holds your meals, budgets and grocery ticks for every week. LocalStack's free plan forgets its files when it restarts."),
    el("button", { className: "main", onclick: act("/copies", "Copy saved.") }, "Save a copy now"),
    names.length ? el("ul", { className: "copies" }, names.map((name) => el("li", {}, when(name),
      el("button", { onclick: act(`/copies/${encodeURIComponent(name)}/restore`, "Your plans are back to that copy. What you had before is saved as the newest copy.") }, "Go back to this"))))
      : el("p", { className: "hint" }, "No copies yet."));
}

/* ---------- Moving around ---------- */

function showPage() {
  const page = ["week", "recipes", "groceries", "ideas"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "week";
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== `page-${page}`;
  for (const a of document.querySelectorAll(".top a")) a.hash === `#${page}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  if (page === "groceries") run(loadGroceries)();
}

const moveWeek = (days) => run(async () => {
  state.week = toISO(dayDate(days));
  setProposal(null);
  await loadWeek();
  if (!$("#page-groceries").hidden) await loadGroceries();
});

function fillChoices() {
  const cuisines = [...new Set(state.recipes.map((r) => r.cuisine))].sort();
  for (const s of document.querySelectorAll("select[name=cuisine]")) s.replaceChildren(el("option", { value: "" }, "Any cuisine"), ...cuisines.map((c) => el("option", { value: c }, c)));
  $("select[name=diet]").replaceChildren(el("option", { value: "" }, "Any diet"), ...Object.entries(DIETS).map(([v, t]) => el("option", { value: v }, t)));
  const chips = (box, name, list, checked) => $(box).replaceChildren(...list.map(([value, text]) => el("label", {}, el("input", { type: "checkbox", name, value, checked }), el("span", {}, text))));
  chips("#idea-meals", "meal", MEALS.map((m) => [m, cap(m)]), true);
  chips("#idea-days", "day", DAYS.map((d, i) => [i, d.slice(0, 3)]), true);
  chips("#idea-diets", "diet", Object.entries(DIETS), false);
}

/* ---------- Logging in ---------- */

// Recipes load only after logging in, so the login page has three plates of its own.
const LOGIN_PLATES = [
  { id: "login-1", title: "Avocado toast with egg", ingredient_names: ["Avocado", "Eggs", "Lemon", "Red pepper flakes"] },
  { id: "login-2", title: "Chana masala with rice", ingredient_names: ["Chickpeas", "White rice", "Tomato", "Cilantro", "Onion"] },
  { id: "login-3", title: "Garlic broccoli pasta", ingredient_names: ["Pasta", "Broccoli florets", "Grated Parmesan", "Lemon"] },
];

function showLogin() {
  const form = $("#login-form");
  let creating = false;
  const draw = () => {
    $("#login-title").textContent = $("#login-go").textContent = creating ? "Create account" : "Log in";
    $("#login-hint").textContent = creating ? "At least 8 characters. Your plans are saved to this account." : "";
    $("#login-hint").hidden = !creating;
    $("#login-ask").textContent = creating ? "Already have an account?" : "New here?";
    $("#login-switch").textContent = creating ? "Log in" : "Create an account";
    form.password.autocomplete = creating ? "new-password" : "current-password";
    form.password.minLength = creating ? 8 : 0;
    $("#login-problem").textContent = "";
  };
  $("#login-switch").onclick = () => { creating = !creating; draw(); form.email.focus(); };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const button = $("#login-go");
    button.disabled = true;
    $("#login-problem").textContent = "";
    try {
      const me = await api(creating ? "/signup" : "/login", "POST", { email: form.email.value, password: form.password.value });
      form.reset();
      await openApp(me);
    } catch (error) {
      $("#login-problem").textContent = error.message;
    } finally { button.disabled = false; }
  };
  $("#login-plates").replaceChildren(...LOGIN_PLATES.map((r) => dish(r)));
  draw();
  $("#login").hidden = false;
  form.email.focus();
}

async function openApp(me) {
  state.people = me.people;
  $("#who").textContent = me.email;
  const [recipes, status] = await Promise.all([api("/recipes"), api("/status")]);
  state.recipes = recipes;
  fillChoices();
  drawRecipes();
  drawProposal();
  await loadWeek();
  setUpChat(status, me.email);
  $("#copies").hidden = !status.copies;
  $("#login").hidden = true;
  document.body.classList.remove("out");
  showPage();
}

run(async () => {
  state.week = toISO(mondayOf(new Date()));
  $("#prev-week").onclick = moveWeek(-7);
  $("#next-week").onclick = moveWeek(7);
  $("#people").onchange = run(async (e) => {
    const people = Math.min(20, Math.max(1, Math.round(Number(e.target.value)) || 2));
    e.target.value = state.people = people;
    await api("/me", "PUT", { people });
  });
  $("#copies").onclick = run(async () => drawCopies(await api("/copies")));
  $("#logout").onclick = run(async () => { await api("/logout", "POST"); sessionStorage.removeItem(CHAT); location.replace("/"); });
  $("#budget").onchange = run(async (e) => showPlan(await api(`/weeks/${state.week}/budget`, "PUT", { budget: Number(e.target.value) || null })));
  $("#recipe-filters").oninput = drawRecipes;
  $("#recipe-filters").onsubmit = (e) => e.preventDefault();
  $("#idea-form").onsubmit = (e) => { e.preventDefault(); run(suggest)(); };
  $("#chat-open").onclick = () => showChat(true);
  $("#chat-close").onclick = () => showChat(false);
  $("#chat-new").onclick = () => { newChat(); $("#chat-form").message.focus(); };
  $("#chat").onkeydown = (e) => { if (e.key === "Escape") showChat(false); };
  $("#chat-form").onsubmit = (e) => {
    e.preventDefault();
    if (asking) return asking.abort();
    const box = e.target.message;
    const text = box.value.trim();
    box.value = "";
    send(text);
  };
  $("#chat-form").message.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!asking) e.target.form.requestSubmit(); } };
  $("#dialog").onclick = (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); };
  addEventListener("hashchange", () => state.plan && showPage());
  matchMedia("(min-width: 1001px)").addEventListener("change", () => state.plan && drawBoard());
  const me = await fetch("/api/me").then((r) => (r.ok ? r.json() : null), () => null);
  if (me) await openApp(me); else showLogin();
})();
