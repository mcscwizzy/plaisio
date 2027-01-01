(function (root) {
  "use strict";

  // Canonical public research subjects. Keep this order aligned with
  // bhf_web/services/research_subjects.py SUBJECTS.
  const SUBJECTS = Object.freeze([
    ["biblical_narrative", "Biblical Narrative", "Explore narrative observations and recorded literary relationships."],
    ["archaeology_ancient_history", "Archaeology & Ancient History", "Explore material evidence and historical context."],
    ["biblical_geography", "Biblical Geography", "Explore places, routes, and recorded geographical relationships."],
    ["divine_council_cosmic_geography", "Divine Council & Cosmic Geography", "Explore recorded readings of divine assembly and sacred space."],
    ["themes_biblical_connections", "Themes & Biblical Connections", "Explore themes and documented relationships between texts."],
    ["people_events_relationships", "People, Events & Relationships", "Explore people, events, groups, and institutions."],
    ["language_text", "Language & Text", "Explore language observations, translation questions, and textual evidence."],
  ]);

  function canonicalNavigationKey(entry, context = "") {
    if (!entry || typeof entry !== "object") return "";
    if (entry.destination) return `destination:${String(entry.destination).trim()}`;
    if (entry.href) return `href:${String(entry.href).trim()}`;
    const resource = entry.id || entry.companionResource || "";
    if (!resource) return "";
    const mode = entry.mode || entry.companionMode || "";
    const category = entry.categoryId || "";
    const subject = entry.researchSubject || "";
    const state = entry.researchState && typeof entry.researchState === "object"
      ? entry.researchState
      : null;
    const collection = state?.collection || "";
    const scope = state?.scope || "";
    const preview = state?.preview === true ? "preview" : "";
    const modeLabel = state?.mode || "";
    return [
      resource,
      mode,
      context || "default",
      category,
      subject,
      collection,
      scope,
      modeLabel,
      preview,
    ].join("|");
  }

  function uniqueNavigationEntries(entries, options = {}) {
    const seen = new Set();
    const context = options.context || "";
    return (Array.isArray(entries) ? entries : []).filter((entry) => {
      const key = canonicalNavigationKey(entry, context);
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  const api = Object.freeze({
    SUBJECTS,
    canonicalNavigationKey,
    uniqueNavigationEntries,
  });
  root.BHFResearchNavigation = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
