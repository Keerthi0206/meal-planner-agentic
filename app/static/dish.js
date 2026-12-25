// Draws a top-down picture of a dish from its real ingredients, so any recipe gets its own picture.
// Everything here is built from the fixed tables below. No recipe text is ever put into the drawing.

const PANELS = ["#e8a693", "#ecd08c", "#9cc3a5", "#acc9dc", "#e6b9c6", "#c0b2dc"];

// [matches the grocery name, shape, main colour, second colour, how many to draw]
const FOODS = [
  [/whole chicken|chicken legs/, "drum", "#c9782e", "#f3e3cc", 2],
  [/salmon/, "fillet", "#ff9272", "#ffc3ad", 1],
  [/white fish/, "fillet", "#f1e2c4", "#d9b77c", 1],
  [/shrimp/, "shrimp", "#ff8d6b", "#ffc4ae", 6],
  [/pork chop|steak|chuck roast|^ham|boneless ham/, "fillet", "#a9573a", "#cf8360", 1],
  [/chicken (breast|thigh)/, "chunk", "#dc9a4e", "#f2c587", 6],
  [/stewing beef|pork shoulder/, "chunk", "#8a4630", "#b26a4b", 6],
  [/^ground (beef|pork|turkey|lamb)/, "crumble", "#8a4a30", "#b06b48", 12],
  [/sausage|chorizo/, "round", "#b8402a", "#e2785a", 6],
  [/bacon/, "bacon", "#b83a2c", "#f3b49c", 3],
  [/tuna/, "chunk", "#d9a98c", "#efd0ba", 4],
  [/^eggs$/, "egg", "#ffffff", "#ffb800", 2],
  [/tofu|paneer|feta/, "cube", "#fffaf0", "#e3d3b4", 6],
  [/broccoli/, "floret", "#2f8f3e", "#a8cf6a", 5],
  [/cauliflower/, "floret", "#fff3d6", "#d8c794", 5],
  [/mushroom/, "mushroom", "#b98d67", "#ead6c0", 5],
  [/chickpeas|white beans/, "bean", "#e9b860", "#f7d792", 9],
  [/black bean/, "bean", "#3b2740", "#6c5272", 9],
  [/kidney bean/, "bean", "#8e2331", "#bf5461", 9],
  [/sweet potato|butternut|carrot/, "round", "#ff8a1f", "#ffb35c", 5],
  [/avocado/, "avocado", "#a9cf5b", "#6b3f22", 3],
  [/strawberr/, "berry", "#ec2f45", "#ffd36b", 6],
  [/banana/, "round", "#ffe89a", "#e2b94a", 5],
  [/^apple/, "wedge", "#ffe9b0", "#d9342b", 5],
  [/zucchini|cucumber/, "round", "#cfe8a0", "#3f8f45", 5],
  [/^(tomato|diced tomatoes)$/, "round", "#ee3f2d", "#ff9076", 4],
  [/bell pepper/, "strip", "#e8372c", "#ff8d6b", 5],
  [/green bean|celery|leek/, "strip", "#4ea446", "#94cf6e", 6],
  [/^(potato|turnip)$/, "chunk", "#f5cf72", "#ffe6a8", 5],
  [/eggplant/, "round", "#efe2c0", "#5b2a63", 4],
  [/^frozen peas/, "pea", "#5fb53f", "#a5dd7c", 10],
  [/corn$/, "pea", "#ffc928", "#ffe48a", 10],
  [/spinach|romaine|cabbage|basil|mint/, "leaf", "#3c9c46", "#8bd06f", 5],
  [/^onion$|shallot/, "ring", "#c77fb4", "#c77fb4", 3],
  [/^(olives|capers)$/, "ring", "#4a4a2c", "#4a4a2c", 5],
  [/^(lemon|orange)$/, "wedge", "#ffe25a", "#f5b400", 2],
  [/^lime$/, "wedge", "#cbe86a", "#5fa92f", 2],
  [/cheddar|mozzarella|parmesan|swiss/, "crumb", "#ffd95e", "#fff0b0", 12],
  [/cilantro|parsley|dill|green onion/, "crumb", "#2f8f3e", "#7cc75a", 12],
  [/sesame seeds|peanuts|almond|walnut/, "crumb", "#e7c48c", "#c9995a", 10],
  [/chili|cayenne|jalapeno/, "crumb", "#d42a1e", "#f0604f", 7],
];
const SIZES = { fillet: 34, drum: 24, egg: 19, bacon: 20, avocado: 16, floret: 14, mushroom: 13, chunk: 12, shrimp: 12, cube: 11, round: 12, wedge: 13, strip: 13, leaf: 13, berry: 10, ball: 12, ring: 10, bean: 7, pea: 5, crumble: 6, crumb: 3 };

const SHAPES = {
  fillet: (a, b) => `<path d="M-36-12Q-10-26 24-18Q42-10 34 8Q8 24-26 16Q-42 6-36-12Z" fill="${a}"/><path d="M-22-10Q-14 2-20 12M-4-15Q4 0-2 15M14-15Q22 0 16 12" stroke="${b}" stroke-width="4" fill="none" stroke-linecap="round"/>`,
  drum: (a, b) => `<path d="M10-5L30-9M10 4L31 1" stroke="${b}" stroke-width="7" stroke-linecap="round"/><path d="M-26-2Q-24-20-4-18Q14-14 16-2Q14 12-4 17Q-24 18-26-2Z" fill="${a}"/><path d="M-17-5Q-13-12-4-11" stroke="#fff" stroke-opacity=".5" stroke-width="4" fill="none" stroke-linecap="round"/>`,
  egg: (a, b) => `<path d="M-19-3Q-15-19 2-17Q20-17 19 0Q20 15 3 17Q-9 21-16 12Q-22 7-19-3Z" fill="${a}"/><circle r="8.5" fill="${b}"/><circle cx="-3" cy="-3" r="2" fill="#fff" opacity=".8"/>`,
  bacon: (a, b) => `<path d="M-24 0Q-16-9-8 0T8 0T24 0" stroke="${a}" stroke-width="11" fill="none"/><path d="M-24 0Q-16-9-8 0T8 0T24 0" stroke="${b}" stroke-width="3.5" fill="none"/>`,
  avocado: (a, b) => `<path d="M0-17Q12-6 13 5Q11 16 0 16Q-11 16-13 5Q-12-6 0-17Z" fill="#3f7d35"/><path d="M0-12Q9-4 9 5Q8 12 0 12Q-8 12-9 5Q-9-4 0-12Z" fill="${a}"/><circle cy="4" r="5" fill="${b}"/>`,
  floret: (a, b) => `<path d="M0 0V13" stroke="${b}" stroke-width="7" stroke-linecap="round"/><g fill="${a}"><circle cx="-7" cy="-1" r="7.5"/><circle cx="7" cy="-1" r="7.5"/><circle cy="-7" r="8.5"/></g><circle cx="-2" cy="-9" r="2.5" fill="#fff" opacity=".35"/>`,
  mushroom: (a, b) => `<rect x="-4" y="-1" width="8" height="12" rx="3.5" fill="${b}"/><path d="M-13 1Q-12-13 0-13Q12-13 13 1Q0 6-13 1Z" fill="${a}"/>`,
  chunk: (a, b) => `<path d="M-12-5L-3-11L10-7L12 5L2 11L-10 8Z" fill="${a}" stroke="${a}" stroke-width="4" stroke-linejoin="round"/><path d="M-6-4L4-6" stroke="${b}" stroke-width="4.5" stroke-linecap="round"/>`,
  shrimp: (a, b) => `<path d="M8-9A10 10 0 1 0 9 8" stroke="${a}" stroke-width="8" fill="none" stroke-linecap="round"/><path d="M-6-9L-2-4M-13 0L-7 0M-6 9L-2 5" stroke="${b}" stroke-width="2.5"/><path d="M9 8L16 5M9 8L15 13" stroke="${a}" stroke-width="4" stroke-linecap="round"/>`,
  cube: (a, b) => `<rect x="-10" y="-9" width="20" height="20" rx="4" fill="${b}"/><rect x="-10" y="-11" width="20" height="18" rx="4" fill="${a}"/>`,
  round: (a, b) => `<circle r="12" fill="${b}"/><circle r="9" fill="${a}"/><path d="M-4 0h.1M4-3h.1M2 5h.1" stroke="${b}" stroke-width="3" stroke-linecap="round"/>`,
  wedge: (a, b) => `<path d="M-15-5A15 15 0 0 0 15-5Z" fill="${b}"/><path d="M-11-4A11 11 0 0 0 11-4Z" fill="${a}"/><path d="M0-4V6M-6-4L-3 4M6-4L3 4" stroke="${b}" stroke-width="1.5"/>`,
  strip: (a, b) => `<path d="M-16 3Q0-7 16 3" stroke="${a}" stroke-width="7" fill="none" stroke-linecap="round"/><path d="M-10-1Q0-5 7-1" stroke="${b}" stroke-width="2" fill="none" stroke-linecap="round"/>`,
  leaf: (a, b) => `<path d="M-15 0Q-4-13 15 0Q-4 13-15 0Z" fill="${a}"/><path d="M-11 0H9" stroke="${b}" stroke-width="2" stroke-linecap="round"/>`,
  berry: (a, b) => `<path d="M0 12Q-13 2-9-7Q0-12 9-7Q13 2 0 12Z" fill="${a}"/><path d="M-4-2h.1M4-2h.1M0 4h.1" stroke="${b}" stroke-width="2.5" stroke-linecap="round"/><path d="M-6-9L0-6L6-9" stroke="#3c9c46" stroke-width="4" fill="none" stroke-linecap="round"/>`,
  ball: (a, b) => `<circle r="12" fill="${a}"/><path d="M-6-5Q-2-9 3-7" stroke="${b}" stroke-width="3.5" fill="none" stroke-linecap="round"/>`,
  ring: (a) => `<circle r="8" fill="none" stroke="${a}" stroke-width="4"/>`,
  bean: (a, b) => `<ellipse rx="8.5" ry="6" fill="${a}"/><path d="M-4-2Q0-4 4-2" stroke="${b}" stroke-width="2" fill="none" stroke-linecap="round"/>`,
  pea: (a, b) => `<circle r="5" fill="${a}"/><circle cx="-1.5" cy="-1.5" r="1.6" fill="${b}"/>`,
  crumble: (a, b) => `<circle r="6" fill="${a}"/><circle cx="5" cy="3" r="4" fill="${b}"/>`,
  crumb: (a, b) => `<rect x="-4" y="-1.5" width="8" height="3.4" rx="1.6" fill="${a}"/><circle cx="3" cy="4" r="1.5" fill="${b}"/>`,
};
const piece = (food, x, y, turn, scale = 1) => `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${turn | 0}) scale(${scale})">${SHAPES[food[1]](food[2], food[3])}</g>`;

function hash(text) {
  let h = 2166136261;
  for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return h >>> 0;
}
function dice(seed) { // the same recipe always gets the same picture
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function sauceColour(title, has) {
  if (/oat/.test(title)) return "#ecd3a2";
  if (/yogurt/.test(title)) return "#fffdf8";
  if (/palak|saag|spinach|green/.test(title)) return "#5f9a3c";
  if (/dal\b|lentil|korma/.test(title) || (has(/turmeric|curry powder/) && !has(/tomato/))) return "#f2b134";
  if (has(/coconut milk/)) return "#f7b765";
  if (/potato soup|chowder|cream/.test(title)) return "#f8e3b0";
  if (has(/tomato|chili powder|paprika/)) return "#d9502b";
  if (has(/soy sauce|beef|broth/)) return "#9a5a2c";
  return "#e2a052";
}

function strands(rnd, colour) {
  let out = "";
  for (let i = 0; i < 15; i++) {
    const r = 12 + rnd() * 42, turn = rnd() * 360, x = 100 + (rnd() - 0.5) * 22, y = 100 + (rnd() - 0.5) * 22;
    out += `<ellipse cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" rx="${r.toFixed(1)}" ry="${(r * 0.62).toFixed(1)}" transform="rotate(${turn | 0} 100 100)" fill="none" stroke="${i % 3 ? colour : "#fff0bf"}" stroke-width="5"/>`;
  }
  return out;
}

export function dish(recipe) {
  const title = recipe.title.toLowerCase();
  const names = recipe.ingredient_names.map((n) => n.toLowerCase());
  const has = (re) => names.some((n) => re.test(n));
  const rnd = dice(hash(recipe.id));
  // Foods named in the title are the ones to notice, so they come first.
  let foods = FOODS.filter(([re]) => has(re));
  const inTitle = (f) => names.some((n) => f[0].test(n) && n.split(" ").some((w) => w.length > 3 && title.includes(w.replace(/(oe)?s$/, ""))));
  foods.sort((a, b) => inTitle(b) - inTitle(a));
  // Eggs that only hold a batter together can't be seen, so they are drawn only when the title is about eggs.
  if (!/egg|omelet|tortilla|huevo|hash|benedict|shakshuka|quiche|fried rice/.test(title)) foods = foods.filter((f) => f[1] !== "egg");
  if (/meatball|kofta|kofte|falafel|kibbe/.test(title)) foods = [["", "ball", "#8a4a30", "#b87552", 6], ...foods.filter((f) => f[1] !== "crumble")];
  foods = foods.slice(0, 5);

  const flat = /pizza/.test(title) ? "pizza" : /pancake|cr[eê]pe|latke|blini|r[oö]sti/.test(title) ? "pancake" : /toast|sandwich|blt|burger/.test(title) ? "toast"
    : /taco|burrito|wrap|quesadilla|fajita|enchilada|gyro/.test(title) ? "tortilla" : "";
  const noodles = !flat && (/noodle|pasta|spaghetti|lo mein|pad thai|carbonara/.test(title) || has(/^pasta$|noodles/));
  const rice = !flat && !noodles && has(/rice$|couscous|quinoa/);
  const wet = !flat && !noodles && /soup|stew|curry|dal\b|chili|masala|paneer|rajma|oat|yogurt|bowl|goulash|gumbo|adobo|korma|chowder|tagine/.test(title);

  let art = "", area = { x: 100, y: 100, r: 50 };
  if (wet) art += `<circle cx="100" cy="100" r="68" fill="${sauceColour(title, has)}"/><path d="M52 82Q64 54 96 48" stroke="#fff" stroke-opacity=".35" stroke-width="6" fill="none" stroke-linecap="round"/>`;
  if (rice) {
    const grain = has(/quinoa|couscous/) ? "#f3d48d" : /fried rice/.test(title) ? "#f6d58a" : "#ffffff";
    const all = /fried rice|risotto|pilaf|creamy|couscous|jambalaya|paella/.test(title) && !wet;
    art += all ? `<circle cx="100" cy="100" r="60" fill="${grain}"/>` : `<path d="M99 36Q42 38 37 100Q42 162 99 164Q80 134 90 100Q78 66 99 36Z" fill="${grain}"/>`;
    for (let i = 0; i < 16; i++) {
      const x = all ? 60 + rnd() * 80 : 46 + rnd() * 32, y = 68 + rnd() * 64;
      art += `<path d="M${x | 0} ${y | 0}l5 ${(rnd() * 6 - 3).toFixed(1)}" stroke="#d9c7a3" stroke-width="2.6" stroke-linecap="round"/>`;
    }
    if (!all) area = { x: 122, y: 100, r: 36 };
  }
  if (noodles) art += strands(rnd, has(/tomato/) ? "#f08a4b" : "#f6cf6b");
  if (flat === "pizza") { art += `<circle cx="100" cy="100" r="63" fill="#e0a24d"/><circle cx="100" cy="100" r="54" fill="#e2432b"/>`; area.r = 40; foods.unshift(["", "egg", "#fff6dd", "#fff6dd", 5]); }
  if (flat === "pancake") { for (const [x, y] of [[92, 108], [104, 100], [100, 92]]) art += `<circle cx="${x}" cy="${y}" r="47" fill="#b8702a"/><circle cx="${x}" cy="${y - 2}" r="43" fill="#f0b45a"/>`; art += `<rect x="90" y="80" width="20" height="18" rx="4" fill="#ffe680"/>`; area = { x: 100, y: 100, r: 38 }; }
  if (flat === "toast") { art += [[-1, 74], [1, 126]].map(([s, x]) => `<g transform="rotate(${s * 9} ${x} 100)"><rect x="${x - 27}" y="62" width="54" height="76" rx="13" fill="#b8742f"/><rect x="${x - 21}" y="68" width="42" height="64" rx="9" fill="#f6d79c"/></g>`).join(""); area = { x: 100, y: 100, r: 42 }; }
  if (flat === "tortilla") { art += [-34, 0, 34].map((dy) => `<g transform="rotate(-14 100 ${100 + dy})"><path d="M52 ${108 + dy}Q100 ${54 + dy} 148 ${108 + dy}Z" fill="#c98f3c"/><path d="M56 ${112 + dy}Q100 ${66 + dy} 144 ${112 + dy}Z" fill="#f7d688"/></g>`).join(""); area = { x: 100, y: 98, r: 46 }; }
  const dry = !art;
  if (dry) art = `<circle cx="100" cy="100" r="60" fill="#f7eee0"/>`;

  // Spread the pieces evenly, big ones first and garnish on top.
  const list = foods.flatMap((f) => Array(Math.max(1, Math.round(f[4] * (area.r < 40 ? 0.6 : 0.85)))).fill(f));
  const order = list.map((f) => [f, rnd()]).sort((a, b) => a[1] - b[1]).map((p, i) => {
    const away = area.r * Math.sqrt((i + 0.4) / list.length), angle = i * 2.4 + rnd() * 0.5;
    return { food: p[0], x: area.x + away * Math.cos(angle), y: area.y + away * Math.sin(angle), turn: rnd() * 360 };
  });
  order.sort((a, b) => SIZES[b.food[1]] - SIZES[a.food[1]]);
  art += order.map((p) => p.food[1] === "fillet"
    ? piece(p.food, area.x, area.y, -20, area.r < 40 ? 0.95 : 1.25) : piece(p.food, p.x, p.y, p.turn, dry ? 1.3 : 1.05)).join("");

  const rim = wet ? ["#341a3b", "#4d2b56"] : ["#ffffff", "#ece6f0"];
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 200 200");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "dish");
  svg.innerHTML = `<ellipse cx="104" cy="110" rx="90" ry="88" fill="#341a3b" opacity=".2"/><circle cx="100" cy="100" r="90" fill="${rim[0]}"/><circle cx="100" cy="100" r="76" fill="${rim[1]}"/>${art}`;
  return svg;
}

export const panel = (recipe) => PANELS[hash(recipe.id + "p") % PANELS.length];

// A small picture of one grocery item. Items without their own drawing get the kind of pack they come in.
const PACKS = {
  "Spices": "#c8502e", "Oils and condiments": "#d99a1c", "Canned and dry goods": "#d8432f", "Grains and bread": "#e0a24d",
  "Baking": "#8c6bd1", "Dairy and eggs": "#7cc4ee", "Produce": "#3c9c46", "Meat and seafood": "#c4553f", "Frozen": "#5aaee0",
};
export function itemPicture(item) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "-22 -22 44 44");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "pic");
  const c = PACKS[item.aisle] ?? "#8c6bd1";
  const pack = /Spices|Oils/.test(item.aisle) ? `<rect x="-8" y="-18" width="16" height="8" rx="2" fill="#341a3b"/><rect x="-11" y="-11" width="22" height="29" rx="5" fill="${c}"/><rect x="-11" y="-3" width="22" height="11" fill="#fff" opacity=".85"/>`
    : item.aisle.startsWith("Canned") ? `<rect x="-12" y="-15" width="24" height="31" rx="4" fill="#b9b3c0"/><rect x="-12" y="-9" width="24" height="19" fill="${c}"/><circle r="5" cy="0.5" fill="#fff" opacity=".85"/>`
    : `<path d="M-12-14L-8-18H8L12-14V15Q12 18 9 18H-9Q-12 18-12 15Z" fill="${c}"/><rect x="-7" y="-6" width="14" height="13" rx="3" fill="#fff" opacity=".85"/>`;
  const food = /Spices|Canned|Oils/.test(item.aisle) ? null : FOODS.find(([re]) => re.test(item.name.toLowerCase()));
  svg.innerHTML = !food ? pack : food[1] === "crumb" ? `${piece(food, -7, -5, 20, 1.5)}${piece(food, 7, -1, 70, 1.5)}${piece(food, -2, 9, 130, 1.5)}`
    : /bean|pea|crumble/.test(food[1]) ? `${piece(food, -7, -5, 0, 1.2)}${piece(food, 7, -2, 40, 1.2)}${piece(food, -1, 8, -30, 1.2)}`
    : piece(food, 0, 0, food[1] === "fillet" ? -20 : 0, food[1] === "fillet" ? 0.5 : food[1] === "drum" ? 0.62 : food[1] === "bacon" ? 0.75 : 1.2);
  return svg;
}
