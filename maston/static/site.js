// The searches of the site that is plain files. site.py writes what this reads.
"use strict";
const root = new URL("..", document.currentScript.src);
const asked = new URLSearchParams(location.search);
const make = (tag, className, ...children) => {
  const it = document.createElement(tag);
  if (className) it.className = className;
  it.append(...children);
  return it;
};
const link = (text, href, className) => Object.assign(make("a", className, text), { href });
const read = async (path) => {
  const answer = await fetch(new URL(`search/${path}`, root));
  if (!answer.ok) throw new Error(`search/${path}: ${answer.status}`);
  return answer.json();
};
const shardOf = (word, shards) => {
  let at = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(word)) at = Math.imul(at ^ byte, 0x01000193) >>> 0;
  return at % shards;
};

/** The numbers of the items that mention a word at least `least` times, in order. */
const mentions = (text, least) => {
  const found = [];
  let at = 0;
  for (const one of text ? text.split(" ") : []) {
    const [gap, count] = one.split("x");
    at += Number(gap);
    if (Number(count ?? 1) >= least) found.push(at);
  }
  return found;
};

async function search(query, kind, wanted) {
  const words = new Map();
  for (const word of query.match(/[\p{L}\p{N}\p{M}_?'-]+|[^\s\p{L}\p{N}\p{M}_()]+/gu) ?? []) words.set(word, (words.get(word) ?? 0) + 1);
  if (!words.size) return { total: 0, items: [] };
  const about = await read("about.json");
  const name = query.trim();
  const [named, ...lists] = await Promise.all([
    read(`s/${shardOf(name, about.shards)}.json`).then((it) => (Object.hasOwn(it.n, name) ? it.n[name] : [])),
    ...[...words].map(([word, least]) => read(`s/${shardOf(word, about.shards)}.json`).then((it) => mentions(Object.hasOwn(it.s, word) ? it.s[word] : "", least))),
  ]);
  lists.sort((a, b) => a.length - b.length);
  let found = lists[0];
  for (const list of lists.slice(1)) {
    const has = new Set(list);
    found = found.filter((n) => has.has(n));
  }
  if (kind) {
    const ends = Object.entries(about.ends);
    const at = ends.findIndex(([it]) => it === kind);
    const [from, to] = at < 0 ? [0, 0] : [at ? ends[at - 1][1] : 0, ends[at][1]];
    found = found.filter((n) => n >= from && n < to);
  }
  if (wanted) {
    const which = about.packages.indexOf(wanted);
    const inside = [];
    let at = 0, run = 0, end = 0;
    for (const n of found) {
      while (n >= end) [at, end] = [about.runs[run][0], end + about.runs[run++][1]];
      if (at === which) inside.push(n);
    }
    found = inside;
  }
  const first = new Set(named);
  const best = [...found.filter((n) => first.has(n)), ...found.filter((n) => !first.has(n))].slice(0, 40);
  const blocks = new Map(await Promise.all([...new Set(best.map((n) => Math.floor(n / about.block)))].map(async (b) => [b, await read(`i/${b}.json`)])));
  return { total: found.length, items: best.map((n) => [...blocks.get(Math.floor(n / about.block))[n % about.block], about]) };
}

const placeOf = async (item, big) => {
  const [, name, module, at, version, , , , about] = item;
  const here = `p/${about.packages[at]}/${version}/promises/`;
  const isBig = big.has(about.packages[at]);
  return new URL(isBig ? `${here}${encodeURIComponent(module)}/#${encodeURIComponent(name)}` : `${here}#${encodeURIComponent(`${module}.${name}`)}`, root).href;
};

async function theorems(box) {
  const [query, kind, wanted] = ["q", "kind", "package"].map((it) => asked.get(it) ?? "");
  const form = document.querySelector("form.filters");
  form.q.value = query;
  form.kind.value = kind;
  if (wanted) form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "package", value: wanted }));
  if (!query) return;
  document.title = `${query} · Maston`;
  box.replaceChildren(make("p", "quiet", "Searching…"));
  const { total, items } = await search(query, kind, wanted);
  const big = new Set(JSON.parse(box.dataset.big));
  const count = make("p", "quiet", `${total.toLocaleString("en")} match${total === 1 ? "" : "es"}${wanted ? ` in ${wanted}` : ""}${total > items.length ? `, the closest ${items.length} shown` : ""}`);
  const shown = await Promise.all(items.map(async (item) => {
    const [what, name, , at, , statement, clauses, doc, about] = item;
    const owner = about.packages[at];
    const line = make("div", "line", make("span", "title", link(name, await placeOf(item, big))), make("span", "kind", what), make("span", "end small", link(owner, new URL(`p/${owner}/`, root).href)));
    const rows = clauses.map(([word, label, text]) => make("p", "st", make("b", "", label ? `${word} ${label}` : word), ` ${text}`));
    return make("article", "item", line, make("p", "st", statement), ...rows, ...(doc ? [make("p", "quiet small", doc)] : []));
  }));
  box.replaceChildren(count, ...(shown.length ? shown : [make("p", "", "Nothing mentions all of those. Try fewer symbols, or a name as it's written in code, such as length.")]));
}

function packages(list) {
  const form = document.querySelector("form.filters");
  const show = () => {
    const words = form.q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const tag = { library: "Rattle crate", theory: "AnTT library" }[form.kind.value];
    for (const row of list.children) row.hidden = !(words.every((w) => row.textContent.toLowerCase().includes(w)) && (!tag || row.querySelector(".tag")?.textContent === tag));
  };
  form.q.value = asked.get("q") ?? "";
  form.kind.value = asked.get("kind") ?? "";
  form.addEventListener("submit", (event) => { event.preventDefault(); show(); });
  form.addEventListener("input", show);
  show();
}

/** Gives the links of a big package's page their addresses, which it lists once each. */
function targets(list) {
  let last = "";
  const addresses = JSON.parse(list.textContent).map(([module, name]) => {
    if (module !== 0) last = module;
    return `${last && `../${encodeURIComponent(last)}/`}#${encodeURIComponent(name)}`;
  });
  for (const it of document.querySelectorAll("a[data-to]")) it.href = addresses[it.dataset.to];
}

const listOfTargets = document.getElementById("targets");
if (listOfTargets) targets(listOfTargets);
const found = document.getElementById("found");
if (found) theorems(found).catch((error) => found.replaceChildren(make("p", "v-failed", `The search didn't work: ${error.message}`)));
const listed = document.getElementById("packages");
if (listed) packages(listed);
