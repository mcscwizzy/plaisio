const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const navigation = require("../../bhf_web/static/research-navigation.js");
const template = fs.readFileSync(path.resolve(__dirname, "../../bhf_web/templates/index.html"), "utf8");
const companionStyles = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/styles/companion.css"),
  "utf8",
);

class FakeNode {
  constructor(tagName) {
    this.tagName = String(tagName || "div").toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.className = "";
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this._text = "";
    this.parentNode = null;
    const classes = new Set();
    this.classList = {
      add: (...values) => values.filter(Boolean).forEach((value) => classes.add(value)),
      remove: (...values) => values.filter(Boolean).forEach((value) => classes.delete(value)),
      toggle: (value, force) => {
        if (force === undefined ? !classes.has(value) : force) classes.add(value);
        else classes.delete(value);
      },
      contains: (value) => classes.has(value),
    };
  }
  get textContent() {
    return this._text + this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join("");
  }
  set textContent(value) {
    this._text = String(value ?? "");
    this.children = [];
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  removeAttribute(name) {
    delete this.attributes[name];
  }
  addEventListener(name, callback) {
    (this.listeners[name] ||= []).push(callback);
  }
  append(...nodes) {
    for (const node of nodes) {
      if (typeof node === "string") this.children.push(node);
      else if (node) {
        if (node.parentNode) node.parentNode.children = node.parentNode.children.filter((child) => child !== node);
        node.parentNode = this;
        this.children.push(node);
      }
    }
  }
  replaceChildren(...nodes) {
    for (const child of this.children) {
      if (child && typeof child === "object") child.parentNode = null;
    }
    this._text = "";
    this.children = [];
    this.append(...nodes);
  }
  contains(node) {
    if (node === this) return true;
    return this.children.some((child) => child && typeof child === "object" && child.contains(node));
  }
  matchesAttribute(name, expected) {
    let value = this.attributes?.[name];
    if (value === undefined && name.startsWith("data-")) {
      const key = name.slice(5).replace(/-([a-z])/g, (_all, letter) => letter.toUpperCase());
      value = this.dataset?.[key];
    }
    return value !== undefined && (expected === undefined || String(value) === expected);
  }
  querySelector(selector) {
    const match = /^\[([^\]=]+)(?:="([^"]*)")?\]$/.exec(selector);
    if (!match) return null;
    const [, name, expected] = match;
    const visit = (node) => {
      for (const child of node.children) {
        if (!child || typeof child !== "object") continue;
        if (child.matchesAttribute(name, expected)) return child;
        const nested = visit(child);
        if (nested) return nested;
      }
      return null;
    };
    return visit(this);
  }
  querySelectorAll(selector) {
    const match = /^\[([^\]=]+)(?:="([^"]*)")?\]$/.exec(selector);
    if (!match) return [];
    const [, name, expected] = match;
    const found = [];
    const visit = (node) => {
      for (const child of node.children) {
        if (!child || typeof child !== "object") continue;
        if (child.matchesAttribute(name, expected)) found.push(child);
        visit(child);
      }
    };
    visit(this);
    return found;
  }
  click() {
    (this.listeners.click || []).forEach((callback) => callback({currentTarget: this, target: this, preventDefault() {}}));
  }
}

function installDocument() {
  const document = {
    createElement(tagName) { return new FakeNode(tagName); },
    createTextNode(text) { return {textContent: String(text), children: [], contains() { return false; }}; },
  };
  global.document = document;
  return document;
}

function nodesWithin(node) {
  return [node, ...((node?.children || []).flatMap((child) => (
    child && typeof child === "object" ? nodesWithin(child) : []
  )))];
}

function recursiveText(value) {
  if (!value) return "";
  const own = typeof value.textContent === "string" ? value.textContent : "";
  const children = (value.children || []).map(recursiveText).join(" ");
  return `${own} ${children}`.trim();
}

test("canonical research subjects are unique, ordered, and match the backend subject list", () => {
  assert.deepEqual(navigation.SUBJECTS.map(([id]) => id), [
    "biblical_narrative",
    "archaeology_ancient_history",
    "biblical_geography",
    "divine_council_cosmic_geography",
    "themes_biblical_connections",
    "people_events_relationships",
    "language_text",
  ]);
  assert.equal(new Set(navigation.SUBJECTS.map(([id]) => id)).size, navigation.SUBJECTS.length);
  assert.equal(new Set(navigation.SUBJECTS.map(([, label]) => label)).size, navigation.SUBJECTS.length);
  for (const subject of navigation.SUBJECTS) {
    assert.equal(subject.length, 3);
    assert.ok(subject.every((value) => typeof value === "string" && value.trim()));
  }
});

test("unique navigation entries remove overlapping destinations while preserving distinct records and order", () => {
  const entries = [
    {id: "browse_research", mode: "explore", label: "Research Library"},
    {id: "browse_research", researchSubject: "biblical_narrative", label: "Biblical Narrative"},
    {id: "browse_research", researchSubject: "biblical_narrative", label: "Biblical Narrative alias"},
    {id: "archaeology", mode: "explore", label: "Browse the Archaeology collection"},
    {id: "archaeology", mode: "explore", label: "Duplicate Archaeology collection"},
    {href: "/research/naked-bible", label: "Naked Bible Podcast episode catalogue"},
    {href: "/research/naked-bible", label: "Naked Bible Podcast episode catalogue alias"},
    {destination: "collection:podcast", label: "Podcast research"},
    {destination: "collection:podcast", label: "Podcast research alias"},
    {id: "browse_research", researchSubject: "themes_biblical_connections", label: "Themes & Biblical Connections"},
    {id: "browse_research", researchSubject: "language_text", label: "Language & Text"},
  ];
  const unique = navigation.uniqueNavigationEntries(entries, {context: "explore"});
  assert.deepEqual(unique.map((entry) => entry.label), [
    "Research Library",
    "Biblical Narrative",
    "Browse the Archaeology collection",
    "Naked Bible Podcast episode catalogue",
    "Podcast research",
    "Themes & Biblical Connections",
    "Language & Text",
  ]);
  const destinations = unique.map((entry) => navigation.canonicalNavigationKey(entry, "explore"));
  assert.equal(new Set(destinations).size, unique.length);
  const keys = entries.map((entry) => navigation.canonicalNavigationKey(entry, "explore"));
  assert.equal(keys.length - keys.filter((key, index) => keys.indexOf(key) === index).length, 4);
});

test("Explore catalogue template has one canonical destination per subject, collection, and tool", () => {
  const overview = template.slice(
    template.indexOf("data-companion-overview"),
    template.indexOf("data-companion-resource-host"),
  );
  assert.equal([...overview.matchAll(/data-testid="companion-narrative-explorer"/g)].length, 1);
  const subjects = /<nav\b[^>]*aria-label="Dig Deeper subjects"[^>]*>([\s\S]*?)<\/nav>/.exec(overview)?.[1] || "";
  const categoryIds = [...subjects.matchAll(/data-companion-category="([^"]+)"/g)].map((match) => match[1]);
  const labels = [...subjects.matchAll(/>([^<>]+)<\/button>/g)].map((match) => match[1].trim());
  assert.deepEqual(categoryIds, [
    "biblical_narrative",
    "archaeology_ancient_history",
    "biblical_geography",
    "divine_council_cosmic_geography",
    "themes_biblical_connections",
    "people_events_relationships",
  ]);
  assert.equal(new Set(categoryIds).size, categoryIds.length);
  assert.equal(new Set(labels).size, labels.length);

  const catalogue = /<section\b[^>]*data-companion-explore-catalogue[^>]*>([\s\S]*?)<\/section>/.exec(overview)?.[1] || "";
  assert.ok(catalogue, "expected the Explore catalogue section");
  assert.doesNotMatch(catalogue, /href="\/research\/naked-bible\/editorial-preview"/);
  const staticLinks = [...catalogue.matchAll(/href="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(new Set(staticLinks).size, staticLinks.length);

  assert.match(companionStyles, /\.companion-dig-deeper-subjects\[hidden\]\s*\{[^}]*display:\s*none/);
  assert.match(
    companionStyles,
    /\[data-study-companion\]\.is-explore-mode[^\{]*\.companion-dig-deeper-subjects[\s\S]*?display:\s*none/,
  );
});

test("Research Library header has unique collection and tool destinations and no duplicate footer links", async () => {
  const document = installDocument();
  const pending = [];
  global.fetch = (url) => new Promise((resolve) => {
    pending.push({url: String(url), resolve});
  });
  const library = require("../../bhf_web/static/unified-research-library.js");
  const host = document.createElement("div");
  const session = library.create({
    host,
    state: {scope: "all"},
    editorialPreviewEnabled: true,
    trailsAvailable: true,
    onOpenCollection() {},
    onOpenExternal() {},
  });
  const root = host.children[0];
  assert.ok(root, "expected the library shell");
  assert.equal(nodesWithin(root).some((node) => node.className === "unified-research-footer-links"), false);
  const nav = nodesWithin(root).find((node) => node.className === "unified-research-collections");
  assert.ok(nav, "expected the Research Library collections navigation");
  const buttons = nav.children.filter((node) => node.tagName === "BUTTON");
  const labels = buttons.map((node) => node.textContent);
  assert.deepEqual(labels, [
    "All research",
    "Community Review",
    "Archaeology collection",
    "Biblical Geography",
    "Tyndale Study Notes",
    "Naked Bible episode catalogue",
    "Research Trails · local preview",
    "General Research · local preview",
    "Hermeneutical Principles · local preview",
  ]);
  assert.equal(new Set(labels).size, labels.length);

  const subjectSelect = nodesWithin(root)
    .find((node) => node.tagName === "SELECT" && node.name === "subject");
  assert.ok(subjectSelect, "expected the Subject filter");
  const subjectOptions = subjectSelect.children.filter((node) => node.tagName === "OPTION");
  assert.deepEqual(subjectOptions.map((option) => option.value), [
    "",
    "biblical_narrative",
    "archaeology_ancient_history",
    "biblical_geography",
    "divine_council_cosmic_geography",
    "themes_biblical_connections",
    "people_events_relationships",
    "language_text",
  ]);
  assert.equal(new Set(subjectOptions.map((option) => option.value)).size, subjectOptions.length);
  assert.equal(new Set(subjectOptions.map((option) => option.textContent)).size, subjectOptions.length);

  for (const request of pending) {
    request.resolve({ok: true, status: 200, async json() { return {results: [], facets: {subjects: [], sources: [], evidence_classifications: []}, pagination: {}}; }});
  }
  await new Promise((resolve) => setImmediate(resolve));
  session.dispose();
});
