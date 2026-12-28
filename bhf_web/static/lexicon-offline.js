/* Offline lexical query engine (LX6).
 *
 * Pure deterministic engine over the optional compressed lexicon pack. It
 * mirrors the server lexical API for offline search, entry detail, concordance,
 * verse tokens, options, and Word Study. It never reads or sends translation
 * text: alignment stays with BHFLexiconAlignment in the browser.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFLexiconOffline = Object.freeze(api);
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const PACK_FORMAT_VERSION = 1;
  const PACK_ID = "lexicon";
  const LANGUAGE_LABELS = { hebrew: "Hebrew", aramaic: "Aramaic", greek: "Greek" };
  const SUPPORTED_LANGUAGES = ["hebrew", "aramaic", "greek"];
  const LANGUAGE_FILTERS = ["all", "hebrew", "aramaic", "greek"];
  const BOOK_ALIASES = {
    psalm: "Psalms",
    "song of solomon": "Song of Songs",
    canticles: "Song of Songs",
    "revelation of john": "Revelation",
  };
  const STRONGS_INPUT = /^\s*([HG])?\s*0*([0-9]{1,5})[A-Za-z]?\s*$/i;
  const STRONGS_IN_QUERY = /\b[HG]\s*0*\d{1,5}[A-Za-z]?\b/i;
  const MAX_QUERY_LENGTH = 120;
  const MAX_PAGE_SIZE = 50;
  const MAX_PAGE = 10000;
  const MAX_WORD_FORMS = 50;
  const MAX_VERSE_TOKENS = 200;
  const MAX_CHAPTER = 200;
  const MAX_VERSE = 200;
  const MAX_DEFINITION_CHARS = 1200;
  const MAX_SHORT_DEFINITION_CHARS = 400;
  const MAX_SENSES_PER_SOURCE = 80;
  const MAX_RELATIONS = 60;
  const MAX_CONTEXTUAL_SENSES = 20;
  const MAX_SAMPLE_CITATIONS = 3;

  const DEPTH_SOURCE_LABELS = {
    "Open Scriptures BDB/LexicalIndex": "BDB (Brown-Driver-Briggs)",
    "STEPBible TBESG": "TBESG (STEPBible Brief Greek lexicon)",
    "STEPBible TEHMC/TEGMC": "STEPBible morphology expansions",
  };
  const ROOT_GUARDRAIL =
    "Root and related-word links come from source word-group indexing. A historical root or related word does not determine a word's meaning in context; lexical meaning is established from attested usage and context.";
  const CONTEXTUAL_NOTE =
    "Contextual senses are shown only when an accepted scholarly source explicitly cites this verse for a numbered sense. No citation does not mean the word has no meaning here.";
  const CONTEXTUAL_UNCERTAINTY_NOTE =
    "More than one source sense cites this reference. The sources do not settle a single contextual sense here; compare the attested options rather than treating one as certain.";
  const SEMANTIC_DOMAIN_NOTE =
    "No license-cleared semantic-domain dataset is imported in LX5. Semantic domains are not inferred from Strong's glosses or from English translations; entries show source definitions and numbered senses only.";
  const STRONGS_ONLY_NOTE =
    "Only a Strong's gloss is available for this entry in the imported dataset. The gloss gives a general lexical range, not the meaning of every occurrence; no expanded source senses, root links, or contextual citations are available.";
  const WORD_STUDY_GUARDRAILS = [
    "Strong's is an index identifier, not the meaning of every occurrence.",
    "Do not assume every gloss in the lexical range applies in this passage.",
    "Do not derive the contextual meaning from roots or etymology alone.",
    "English words do not map one-to-one with Greek or Hebrew words.",
    "Context is constrained by grammar, syntax, sentence, paragraph, author, genre, and historical setting.",
  ];
  const MAX_WORKSTUDY_WORDS = 350;

  const HEBREW_MARKS = /[\u0591-\u05bd\u05bf-\u05c7]/g;
  const GREEK_COMBINING = /[\u0300-\u036f]/g;
  const GREEK_OPTIONAL_ENDING = /\([^)]*\)/g;
  const GREEK_PUNCTUATION = /[^0-9\u0370-\u03ff\u1f00-\u1fff\s]+/g;
  const HEBREW_PUNCTUATION = /[^0-9\u0590-\u05ff\s]+/g;
  const SPACE = /\s+/g;

  const HEBREW_TRANSLITERATION_RULES = [
    ["ch", ["ch", "h", "kh"]],
    ["kh", ["kh", "ch", "h"]],
    ["ts", ["ts", "z", "s"]],
    ["h", ["h", "ch"]],
    ["s", ["s", "c"]],
    ["c", ["c", "s"]],
    ["q", ["q", "k"]],
    ["k", ["k", "q"]],
    ["w", ["w", "v"]],
    ["v", ["v", "w"]],
  ];

  class LexiconOfflineError extends Error {
    constructor(message, code, status) {
      super(message);
      this.name = "LexiconOfflineError";
      this.code = code || "offline_error";
      this.status = status || 400;
    }
  }

  function normalizeLanguage(value) {
    const normalized = String(value || "").trim().toLowerCase();
    if (!SUPPORTED_LANGUAGES.includes(normalized)) {
      throw new LexiconOfflineError(
        "Language must be one of: hebrew, aramaic, greek.",
        "invalid_language",
        400,
      );
    }
    return normalized;
  }

  function normalizeLanguageFilter(value) {
    const normalized = String(value || "all").trim().toLowerCase() || "all";
    if (!LANGUAGE_FILTERS.includes(normalized)) {
      throw new LexiconOfflineError(
        "Language filter must be one of: all, hebrew, aramaic, greek.",
        "invalid_language",
        400,
      );
    }
    return normalized;
  }

  function normalizeScriptForm(value, language) {
    const normalizedLanguage = normalizeLanguage(language);
    let text = String(value || "").trim().toLowerCase().normalize("NFD");
    if (normalizedLanguage === "hebrew" || normalizedLanguage === "aramaic") {
      text = text.replace(HEBREW_MARKS, "");
      text = text.replace(HEBREW_PUNCTUATION, " ");
    } else {
      text = text.replace(GREEK_OPTIONAL_ENDING, "");
      text = text.replace(GREEK_COMBINING, "");
      text = text.replace(/\u03c2/g, "\u03c3");
      text = text.replace(GREEK_PUNCTUATION, " ");
    }
    return text.normalize("NFC").replace(SPACE, " ").trim();
  }

  function normalizeLemmaIdentity(value, language) {
    const normalizedLanguage = normalizeLanguage(language);
    let text = String(value || "").trim().toLowerCase().normalize("NFC");
    if (normalizedLanguage === "hebrew" || normalizedLanguage === "aramaic") {
      text = text.replace(HEBREW_PUNCTUATION, " ");
    } else {
      text = text.replace(GREEK_OPTIONAL_ENDING, "");
      text = text.replace(/\u03c2/g, "\u03c3");
      text = text.replace(GREEK_PUNCTUATION, " ");
    }
    return text.normalize("NFC").replace(SPACE, " ").trim();
  }

  function normalizeTransliteration(value) {
    let text = String(value || "").trim().toLowerCase().normalize("NFD");
    text = text.replace(GREEK_COMBINING, "");
    text = text.replace(/[\u02be\u02bf]/g, "");
    text = text.replace(/[^0-9a-z\s]+/g, " ");
    return text.replace(SPACE, " ").trim();
  }

  function transliterationAliases(value, language) {
    const normalized = normalizeTransliteration(value);
    if (!normalized) return [];
    const normalizedLanguage = String(language || "").trim().toLowerCase();
    if (normalizedLanguage && !["hebrew", "aramaic"].includes(normalizedLanguage)) {
      return [normalized];
    }
    const variants = new Set([normalized]);
    for (const [oldPart, replacements] of HEBREW_TRANSLITERATION_RULES) {
      if (!normalized.includes(oldPart)) continue;
      for (const candidate of Array.from(variants)) {
        for (const replacement of replacements) {
          const variant = candidate.split(oldPart).join(replacement);
          if (variant) variants.add(variant);
        }
      }
      if (variants.size >= 96) break;
    }
    return Array.from(variants).sort().slice(0, 96);
  }

  function normalizeStrongsNumber(value) {
    const raw = String(value || "").trim().toUpperCase();
    if (!raw) return null;
    const match = raw.match(/^([HG])?\s*0*([0-9]+)[A-Z]?$/);
    if (!match) {
      const compact = raw.replace(/[^A-Z0-9]+/g, "");
      return compact || null;
    }
    if (match[1]) return `${match[1]}${parseInt(match[2], 10)}`;
    return String(parseInt(match[2], 10));
  }

  function clip(value, limit) {
    const text = String(value || "").trim();
    if (text.length <= limit) return text;
    return `${text.slice(0, Math.max(0, limit - 1)).replace(/\s+$/, "")}\u2026`;
  }

  function uniqueStrings(values) {
    const output = [];
    const seen = new Set();
    for (const value of values) {
      const text = String(value || "").trim();
      if (!text) continue;
      const key = text.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      output.push(text);
    }
    return output;
  }

  function splitGlosses(value) {
    return uniqueStrings(String(value || "").replace(/,/g, ";").split(";"));
  }

  function firstValue(mapping, keys) {
    for (const key of keys) {
      const value = mapping[key];
      if (value !== undefined && value !== null && value !== "") return value;
    }
    return null;
  }

  function toIntOrNull(value) {
    if (value === undefined || value === null || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? Math.trunc(number) : null;
  }

  function strongsSortNumber(value) {
    const match = String(value || "").trim().toUpperCase().match(/^[HG]([0-9]+)$/);
    return match ? parseInt(match[1], 10) : 999999;
  }

  function createEngine(payload) {
    if (!payload || typeof payload !== "object") {
      throw new Error("Offline lexical pack is empty.");
    }
    if (Number(payload.format_version || 0) !== PACK_FORMAT_VERSION) {
      throw new Error("This offline lexical pack format is not supported.");
    }
    if (payload.pack_id !== PACK_ID) {
      throw new Error("This is not an offline lexical pack.");
    }
    const strings = Array.isArray(payload.strings) ? payload.strings : [];
    const tables = payload.tables || {};
    const books = Array.isArray(payload.books) ? payload.books : [];
    const languages = Array.isArray(payload.languages) ? payload.languages : SUPPORTED_LANGUAGES;
    const bookIndex = new Map(books.map((book, index) => [book.toLowerCase(), index]));
    const bookRank = new Map(books.map((book, index) => [index, index]));
    const languageIndex = new Map(languages.map((language, index) => [language, index]));
    const sourceMetaByName = new Map(
      (Array.isArray(payload.sources) ? payload.sources : []).map((source) => [
        String(source.source || ""),
        source,
      ]),
    );
    const oldTestamentBooks = new Set(books.slice(0, 39));
    const newTestamentBooks = new Set(books.slice(39));

    const s = (index) => (index === undefined || index === null ? "" : strings[Number(index)] || "");
    const nullable = (index) => {
      const value = s(index);
      return value === "" ? null : value;
    };

    function normalizeBook(value) {
      const key = String(value || "")
        .replace(/\u2013/g, " ")
        .trim()
        .toLowerCase()
        .split(/\s+/)
        .filter(Boolean)
        .join(" ");
      if (bookIndex.has(key)) return books[bookIndex.get(key)];
      if (BOOK_ALIASES[key]) return BOOK_ALIASES[key];
      throw new LexiconOfflineError(`Unknown Bible book: ${value}.`, "invalid_book", 400);
    }

    function sourceMetadata(name) {
      return sourceMetaByName.get(String(name || "")) || {};
    }

    // ------------------------------------------------------------------
    // Resolve entries once (14,197 rows)
    // ------------------------------------------------------------------
    const entryTable = tables.entries || {};
    const entriesByPk = new Map();
    const entryRows = [];
    const entryCount = Array.isArray(entryTable.id) ? entryTable.id.length : 0;
    for (let i = 0; i < entryCount; i += 1) {
      const language = languages[Number(entryTable.lang[i])] || "";
      const source = s(entryTable.source[i]);
      const metadata = sourceMetadata(source);
      const row = {
        id: Number(entryTable.id[i]),
        language,
        strongs_number: nullable(entryTable.strongs[i]),
        lemma: s(entryTable.lemma[i]),
        transliteration: nullable(entryTable.translit[i]),
        pronunciation: nullable(entryTable.pronunciation[i]),
        definition: nullable(entryTable.definition[i]),
        short_definition: nullable(entryTable.short_definition[i]),
        root: nullable(entryTable.root[i]),
        part_of_speech: nullable(entryTable.pos[i]),
        morphology: nullable(entryTable.morphology[i]),
        semantic_domain: nullable(entryTable.semantic_domain[i]),
        usage_notes: nullable(entryTable.usage_notes[i]),
        source,
        license: nullable(entryTable.license[i]),
        attribution: metadata.attribution || null,
        normalized_lemma: s(entryTable.normalized_lemma[i]),
        normalized_transliteration: s(entryTable.normalized_transliteration[i]),
        normalized_lemma_exact: s(entryTable.normalized_lemma_exact[i]),
        _order: i,
      };
      entryRows.push(row);
      entriesByPk.set(row.id, row);
    }

    const entriesByStrongsLanguage = new Map();
    const entriesByStrongsAny = new Map();
    const entriesByNormalizedLemma = new Map();
    const entriesByNormalizedExact = new Map();
    const entriesByNormalizedTransliteration = new Map();
    for (const entry of entryRows) {
      if (entry.strongs_number) {
        const languageKey = `${entry.language}|${entry.strongs_number}`;
        if (!entriesByStrongsLanguage.has(languageKey)) entriesByStrongsLanguage.set(languageKey, []);
        entriesByStrongsLanguage.get(languageKey).push(entry);
        if (!entriesByStrongsAny.has(entry.strongs_number)) entriesByStrongsAny.set(entry.strongs_number, []);
        entriesByStrongsAny.get(entry.strongs_number).push(entry);
      }
      const lemmaKey = `${entry.language}|${entry.normalized_lemma}`;
      if (!entriesByNormalizedLemma.has(lemmaKey)) entriesByNormalizedLemma.set(lemmaKey, []);
      entriesByNormalizedLemma.get(lemmaKey).push(entry);
      const exactKey = `${entry.language}|${entry.normalized_lemma_exact}`;
      if (!entriesByNormalizedExact.has(exactKey)) entriesByNormalizedExact.set(exactKey, []);
      entriesByNormalizedExact.get(exactKey).push(entry);
      const translitKey = `${entry.language}|${entry.normalized_transliteration}`;
      if (!entriesByNormalizedTransliteration.has(translitKey)) {
        entriesByNormalizedTransliteration.set(translitKey, []);
      }
      entriesByNormalizedTransliteration.get(translitKey).push(entry);
    }
    for (const list of entriesByStrongsAny.values()) {
      list.sort((a, b) => {
        const aRank = a.language === "aramaic" ? 0 : 1;
        const bRank = b.language === "aramaic" ? 0 : 1;
        return aRank - bRank
          || String(a.source).localeCompare(String(b.source))
          || a.id - b.id;
      });
    }

    function entrySortKey(row) {
      const languageRank = { hebrew: 0, aramaic: 1, greek: 2 }[row.language];
      return [
        languageRank === undefined ? 9 : languageRank,
        strongsSortNumber(row.strongs_number),
        String(row.strongs_number || ""),
        String(row.source || ""),
        row.id,
      ];
    }
    function compareEntryRows(a, b) {
      const ka = entrySortKey(a);
      const kb = entrySortKey(b);
      for (let i = 0; i < ka.length; i += 1) {
        if (ka[i] < kb[i]) return -1;
        if (ka[i] > kb[i]) return 1;
      }
      return 0;
    }
    function dedupeAndSortEntries(rows) {
      const unique = new Map();
      for (const row of rows || []) {
        if (row && !unique.has(row.id)) unique.set(row.id, row);
      }
      return Array.from(unique.values()).sort(compareEntryRows);
    }
    function entriesByLangAndStrongs(language, strongs) {
      return entriesByStrongsLanguage.get(`${language}|${strongs}`) || [];
    }
    function fetchEntryRowsLanguageStrongs(language, strongs) {
      return entriesByLangAndStrongs(language, strongs).slice().sort((a, b) => a._order - b._order);
    }
    function entriesByLemma(language, lemma) {
      try {
        const normalized = normalizeScriptForm(lemma, language);
        const rows = entriesByNormalizedLemma.get(`${language}|${normalized}`) || [];
        return rows.slice().sort((a, b) => String(a.source).localeCompare(String(b.source)) || a.id - b.id);
      } catch (_error) {
        return [];
      }
    }
    function entriesByLemmaExact(language, lemma) {
      try {
        const normalized = normalizeLemmaIdentity(lemma, language);
        const rows = entriesByNormalizedExact.get(`${language}|${normalized}`) || [];
        return rows.slice().sort((a, b) => String(a.source).localeCompare(String(b.source)) || a.id - b.id);
      } catch (_error) {
        return [];
      }
    }

    // ------------------------------------------------------------------
    // Token access helpers
    // ------------------------------------------------------------------
    const tokenTable = tables.tokens || {};
    const tokenCount = Array.isArray(tokenTable.book) ? tokenTable.book.length : 0;
    const translitOverrides = tables.token_transliteration_overrides || {};
    const morphologyTable = tables.morphology || {};
    const morphologyDecodedTable = tables.morphology_decoded || {};
    const renderingsTable = tables.renderings || {};

    function tokenTransliteration(index) {
      const key = String(index);
      if (Object.prototype.hasOwnProperty.call(translitOverrides, key)) {
        const value = String(translitOverrides[key] || "");
        return value || null;
      }
      const entryId = Number(tokenTable.entry[index] || 0);
      const entry = entriesByPk.get(entryId);
      return entry && entry.transliteration ? entry.transliteration : null;
    }

    function tokenEntry(index) {
      const entryId = Number(tokenTable.entry[index] || 0);
      return entryId ? entriesByPk.get(entryId) || null : null;
    }

    function tokenRecord(index) {
      const language = languages[Number(tokenTable.lang[index])] || "";
      const book = books[Number(tokenTable.book[index])] || "";
      const chapter = Number(tokenTable.chapter[index]);
      const verse = Number(tokenTable.verse[index]);
      const entry = tokenEntry(index);
      const strongs = nullable(tokenTable.strongs[index]);
      const morphologyCode = nullable(tokenTable.morph[index]);
      const status = nullable(tokenTable.resolution_status[index]);
      const reason = nullable(tokenTable.resolution_reason[index]);
      return {
        index,
        book,
        chapter,
        verse,
        reference: `${book} ${chapter}:${verse}`,
        word_position: Number(tokenTable.position[index]),
        position: Number(tokenTable.position[index]),
        language,
        surface_form: s(tokenTable.surface[index]),
        lemma: s(tokenTable.lemma[index]),
        transliteration: tokenTransliteration(index),
        strongs_number: strongs,
        morphology_code: morphologyCode,
        morphology: morphologyDecoded(language, morphologyCode),
        resolution_status: status,
        resolution_reason: reason,
        source: nullable(tokenTable.source[index]),
        lexicon_entry_id: entry ? entry.id : null,
        dictionary_lemma: entry ? entry.lemma : null,
        entry,
      };
    }

    function morphologyPayload(language, code) {
      const normalizedLanguage = String(language || "").trim().toLowerCase();
      const rawCode = String(code || "").trim();
      const key = `${normalizedLanguage}:${rawCode}`;
      const found = morphologyTable[key];
      if (found && typeof found === "object") return found;
      return {
        language: normalizedLanguage,
        code: rawCode,
        plain_language: "",
        summary: "",
        scholarly_terms: {},
        details: [],
        source_explanation: null,
        example: null,
        source: null,
        license: null,
        license_url: null,
        attribution: null,
        source_revision: null,
        source_url: null,
      };
    }

    function morphologyDecoded(language, code) {
      const key = `${String(language || "").trim().toLowerCase()}:${String(code || "").trim()}`;
      return morphologyDecodedTable[key] && typeof morphologyDecodedTable[key] === "object"
        ? morphologyDecodedTable[key]
        : {};
    }

    function renderingsForToken(strongs) {
      const key = String(strongs || "").trim().toUpperCase();
      if (!key) {
        return { renderings: [], unrepresented_in_english: false, source: null, source_language: null };
      }
      const record = renderingsTable[key];
      if (!record || typeof record !== "object") {
        return { renderings: [], unrepresented_in_english: false, source: null, source_language: null };
      }
      return {
        renderings: Array.isArray(record.renderings) ? record.renderings : [],
        unrepresented_in_english: Boolean(record.unrepresented_in_english),
        source: record.source || null,
        source_language: record.source_language || null,
      };
    }

    // Occurrence counts per dictionary entry identity.
    let occurrenceCounts = null;
    function ensureOccurrenceCounts() {
      if (occurrenceCounts) return occurrenceCounts;
      const counts = new Map();
      for (let i = 0; i < tokenCount; i += 1) {
        const entryId = Number(tokenTable.entry[i] || 0);
        const language = languages[Number(tokenTable.lang[i])] || "";
        const strongs = nullable(tokenTable.strongs[i]);
        const matched = new Set();
        if (entryId && entriesByPk.has(entryId)) matched.add(entryId);
        if (strongs) {
          for (const entry of entriesByLangAndStrongs(language, strongs)) matched.add(entry.id);
        }
        for (const id of matched) counts.set(id, (counts.get(id) || 0) + 1);
      }
      occurrenceCounts = counts;
      return counts;
    }
    function countEntryOccurrences(entry) {
      return ensureOccurrenceCounts().get(entry.id) || 0;
    }

    // ------------------------------------------------------------------
    // Expanded depth and citations
    // ------------------------------------------------------------------
    const expandedTable = tables.expanded_entries || {};
    const sensesTable = tables.senses || {};
    const citationsTable = tables.citations || {};
    const relationsTable = tables.relations || {};
    const classificationsTable = tables.classifications || {};

    const expandedRows = [];
    const expandedByKey = new Map();
    for (let i = 0; i < (expandedTable.id || []).length; i += 1) {
      const row = {
        index: i,
        id: s(expandedTable.id[i]),
        language: languages[Number(expandedTable.lang[i])] || "",
        strongs_number: s(expandedTable.strongs[i]),
        source: s(expandedTable.source[i]),
        source_entry_id: s(expandedTable.source_entry_id[i]),
        source_label: s(expandedTable.source_label[i]),
        lemma: s(expandedTable.lemma[i]),
        transliteration: s(expandedTable.translit[i]),
        part_of_speech: s(expandedTable.pos[i]),
        definition: s(expandedTable.definition[i]),
        short_gloss: s(expandedTable.short_gloss[i]),
        license: s(expandedTable.license[i]),
        attribution: s(expandedTable.attribution[i]),
        source_revision: s(expandedTable.source_revision[i]),
      };
      expandedRows.push(row);
      const key = `${row.language}|${row.strongs_number}`;
      if (!expandedByKey.has(key)) expandedByKey.set(key, []);
      expandedByKey.get(key).push(row);
    }

    const senses = [];
    const sensesByExpanded = new Map();
    for (let i = 0; i < (sensesTable.id || []).length; i += 1) {
      const row = {
        index: i,
        id: s(sensesTable.id[i]),
        expanded_index: Number(sensesTable.expanded[i]),
        sense_number: s(sensesTable.sense_number[i]),
        label: s(sensesTable.label[i]),
        definition: s(sensesTable.definition[i]),
        source_locator: s(sensesTable.source_locator[i]),
        sort_order: Number(sensesTable.sort_order[i] || 0),
        license: s(sensesTable.license[i]),
        attribution: s(sensesTable.attribution[i]),
        source: s(sensesTable.source[i]),
      };
      senses.push(row);
      if (!sensesByExpanded.has(row.expanded_index)) sensesByExpanded.set(row.expanded_index, []);
      sensesByExpanded.get(row.expanded_index).push(row);
    }
    for (const list of sensesByExpanded.values()) {
      list.sort((a, b) => a.sort_order - b.sort_order || String(a.id).localeCompare(String(b.id)));
    }

    const citationRows = [];
    const citationsBySense = new Map();
    for (let i = 0; i < (citationsTable.sense || []).length; i += 1) {
      const row = {
        index: i,
        sense_index: Number(citationsTable.sense[i]),
        language: languages[Number(citationsTable.language[i])] || "",
        strongs_number: s(citationsTable.strongs[i]),
        book: books[Number(citationsTable.book[i])] || "",
        chapter: Number(citationsTable.chapter[i]),
        verse: Number(citationsTable.verse[i]),
        source_reference: s(citationsTable.source_reference[i]),
        source: s(citationsTable.source[i]),
      };
      citationRows.push(row);
      if (!citationsBySense.has(row.sense_index)) citationsBySense.set(row.sense_index, []);
      citationsBySense.get(row.sense_index).push(row);
    }
    for (const list of citationsBySense.values()) {
      list.sort((a, b) => String(a.book).localeCompare(String(b.book))
        || a.chapter - b.chapter || a.verse - b.verse || a.index - b.index);
    }

    let citationsByReference = null;
    function ensureCitationsByReference() {
      if (citationsByReference) return citationsByReference;
      const map = new Map();
      for (const citation of citationRows) {
        const key = `${citation.language}|${citation.strongs_number}|${citation.book}|${citation.chapter}|${citation.verse}`;
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(citation);
      }
      citationsByReference = map;
      return map;
    }

    function contextualSensePayload(language, strongs, book, chapter, verse, options = {}) {
      const limit = Number.isFinite(Number(options.limit)) ? Number(options.limit) : MAX_CONTEXTUAL_SENSES;
      const definitionLimit = Number.isFinite(Number(options.definition_limit))
        ? Number(options.definition_limit)
        : MAX_DEFINITION_LIMIT_DEFAULT();
      const normalizedLanguage = String(language || "").trim().toLowerCase();
      const normalizedStrongs = String(strongs || "").trim().toUpperCase();
      let canonicalBook = null;
      try {
        if (book !== null && book !== undefined && String(book).trim()) canonicalBook = normalizeBook(book);
      } catch (_error) {
        canonicalBook = null;
      }
      const reference = canonicalBook && Number(chapter) > 0 && Number(verse) > 0
        ? {
            book: canonicalBook,
            chapter: Number(chapter),
            verse: Number(verse),
            reference: `${canonicalBook} ${Number(chapter)}:${Number(verse)}`,
          }
        : null;
      const base = {
        status: "no_reference",
        reference,
        language: normalizedLanguage || null,
        strongs_number: normalizedStrongs || null,
        items: [],
        total: 0,
        truncated: false,
        limit,
        uncertain: false,
        uncertainty_note: null,
        note: CONTEXTUAL_NOTE,
      };
      if (!reference) return base;
      if (!normalizedLanguage || !normalizedStrongs) {
        base.status = "no_lexical_identity";
        base.note =
          "This token has no resolved lexical identity, so no source-cited contextual sense can be looked up.";
        return base;
      }
      const key = `${normalizedLanguage}|${normalizedStrongs}|${reference.book}|${reference.chapter}|${reference.verse}`;
      const matches = (ensureCitationsByReference().get(key) || []).slice();
      const sourcePriority = (name) => {
        if (name === "Open Scriptures BDB/LexicalIndex") return 0;
        if (name === "STEPBible TBESG") return 1;
        return 2;
      };
      matches.sort((a, b) => {
        const senseA = senses[a.sense_index] || {};
        const senseB = senses[b.sense_index] || {};
        const expandedA = expandedRows[senseA.expanded_index] || {};
        const expandedB = expandedRows[senseB.expanded_index] || {};
        return sourcePriority(expandedA.source) - sourcePriority(expandedB.source)
          || String(expandedA.id).localeCompare(String(expandedB.id))
          || (senseA.sort_order || 0) - (senseB.sort_order || 0)
          || String(senseA.id).localeCompare(String(senseB.id))
          || a.index - b.index;
      });
      const total = matches.length;
      const truncated = total > limit;
      const items = [];
      for (const citation of matches.slice(0, limit)) {
        const sense = senses[citation.sense_index] || {};
        const expanded = expandedRows[sense.expanded_index] || {};
        const metadata = sourceMetadata(expanded.source || citation.source);
        const source = expanded.source || citation.source;
        items.push({
          citation_id: `offline-${citation.index}`,
          sense_id: sense.id || null,
          expanded_entry_id: expanded.id || null,
          source,
          source_label: expanded.source_label || DEPTH_SOURCE_LABELS[source] || source,
          source_entry_id: expanded.source_entry_id || null,
          lemma: expanded.lemma || null,
          short_gloss: expanded.short_gloss || null,
          sense_number: sense.sense_number || null,
          label: sense.label || null,
          definition: clip(sense.definition, definitionLimit),
          source_locator: sense.source_locator || null,
          source_reference: citation.source_reference || null,
          license: sense.license || expanded.license || citation.license || null,
          license_url: metadata.license_url || null,
          attribution: sense.attribution || expanded.attribution || null,
          source_url: metadata.source_url || null,
          source_revision: expanded.source_revision || metadata.revision || null,
        });
      }
      base.items = items;
      base.total = total;
      base.truncated = truncated;
      if (!items.length) {
        base.status = "not_attested";
        return base;
      }
      base.status = total > 1 ? "multiple_attested" : "attested";
      base.uncertain = total > 1;
      if (total > 1) base.uncertainty_note = CONTEXTUAL_UNCERTAINTY_NOTE;
      return base;
    }

    function MAX_DEFINITION_LIMIT_DEFAULT() {
      return 4000;
    }

    function expandedSources(language, strongs) {
      const key = `${String(language || "").trim().toLowerCase()}|${String(strongs || "").trim().toUpperCase()}`;
      const rows = (expandedByKey.get(key) || []).slice();
      rows.sort((a, b) => {
        const rank = (name) => (name === "Open Scriptures BDB/LexicalIndex" ? 0 : name === "STEPBible TBESG" ? 1 : 2);
        return rank(a.source) - rank(b.source) || String(a.id).localeCompare(String(b.id));
      });
      const result = [];
      for (const row of rows) {
        const metadata = sourceMetadata(row.source);
        const allSenses = sensesByExpanded.get(row.index) || [];
        const truncated = allSenses.length > MAX_SENSES_PER_SOURCE;
        const sensePayloads = allSenses.slice(0, MAX_SENSES_PER_SOURCE).map((sense) => {
          const citations = (citationsBySense.get(sense.index) || []).slice(0, MAX_SAMPLE_CITATIONS).map((citation) => ({
            reference: `${citation.book} ${citation.chapter}:${citation.verse}`,
            book: citation.book,
            chapter: citation.chapter,
            verse: citation.verse,
            source_reference: citation.source_reference,
          }));
          return {
            id: sense.id,
            sense_number: sense.sense_number || null,
            label: sense.label || null,
            definition: clip(sense.definition, 4000),
            source_locator: sense.source_locator || null,
            sample_citations: citations,
            license: sense.license || row.license || null,
            attribution: sense.attribution || row.attribution || null,
          };
        });
        result.push({
          id: row.id,
          source: row.source,
          source_label: row.source_label || DEPTH_SOURCE_LABELS[row.source] || row.source,
          source_entry_id: row.source_entry_id || null,
          lemma: row.lemma,
          transliteration: row.transliteration || null,
          part_of_speech: row.part_of_speech || null,
          definition: clip(row.definition, 4000),
          short_gloss: row.short_gloss || null,
          senses: sensePayloads,
          senses_total: allSenses.length,
          senses_truncated: truncated,
          senses_limit: MAX_SENSES_PER_SOURCE,
          provenance: {
            source: row.source,
            license: row.license || null,
            license_url: metadata.license_url || null,
            attribution: row.attribution || null,
            revision: row.source_revision || metadata.revision || null,
            source_url: metadata.source_url || null,
            redistribution_status: metadata.redistribution_status || null,
            source_entry_id: row.source_entry_id || null,
          },
        });
      }
      return result;
    }

    function relationRowsFor(language, strongs) {
      const rows = [];
      for (let i = 0; i < (relationsTable.id || []).length; i += 1) {
        if (
          (languages[Number(relationsTable.lang[i])] || "") === language
          && s(relationsTable.strongs[i]) === strongs
        ) {
          rows.push(i);
        }
      }
      rows.sort((a, b) => {
        const typeA = s(relationsTable.relation_type[a]);
        const typeB = s(relationsTable.relation_type[b]);
        const typeRankA = typeA === "root" ? 0 : 1;
        const typeRankB = typeB === "root" ? 0 : 1;
        return typeRankA - typeRankB
          || String(s(relationsTable.related_source_entry_id[a]) || "").localeCompare(
            String(s(relationsTable.related_source_entry_id[b]) || ""),
          )
          || String(s(relationsTable.related_lemma[a]) || "").localeCompare(
            String(s(relationsTable.related_lemma[b]) || ""),
          )
          || String(s(relationsTable.id[a]) || "").localeCompare(String(s(relationsTable.id[b]) || ""));
      });
      return rows;
    }

    function relationsPayload(language, strongs) {
      if (!strongs) return { items: [], total: 0, truncated: false, limit: MAX_RELATIONS };
      const indexes = relationRowsFor(language, strongs);
      const truncated = indexes.length > MAX_RELATIONS;
      const items = indexes.slice(0, MAX_RELATIONS).map((i) => {
        const source = s(relationsTable.source[i]);
        const metadata = sourceMetadata(source);
        const relatedLanguage = languages[Number(relationsTable.related_lang[i])] || "";
        return {
          id: s(relationsTable.id[i]),
          relation_type: s(relationsTable.relation_type[i]) || null,
          related_language: relatedLanguage || null,
          related_strongs_number: nullable(relationsTable.related_strongs[i]),
          related_lemma: nullable(relationsTable.related_lemma[i]),
          related_source_entry_id: nullable(relationsTable.related_source_entry_id[i]),
          source_entry_id: nullable(relationsTable.source_entry_id[i]),
          source,
          license: nullable(relationsTable.license[i]),
          license_url: metadata.license_url || null,
          attribution: nullable(relationsTable.attribution[i]),
          revision: metadata.revision || null,
          source_url: metadata.source_url || null,
          note: nullable(relationsTable.note[i]),
        };
      });
      return { items, total: indexes.length, truncated, limit: MAX_RELATIONS };
    }

    function entryDepthPayload(language, strongs, book, chapter, verse) {
      const normalizedLanguage = String(language || "").trim().toLowerCase();
      const normalizedStrongs = String(strongs || "").trim().toUpperCase();
      const expanded = normalizedStrongs ? expandedSources(normalizedLanguage, normalizedStrongs) : [];
      const relations = normalizedStrongs
        ? relationsPayload(normalizedLanguage, normalizedStrongs)
        : { items: [], total: 0, truncated: false, limit: MAX_RELATIONS };
      const contextual = contextualSensePayload(
        normalizedLanguage,
        normalizedStrongs || null,
        book,
        chapter,
        verse,
        { limit: MAX_CONTEXTUAL_SENSES, definition_limit: 4000 },
      );
      const hasExpanded = expanded.length > 0;
      const groups = { root: [], related_lemma: [], other: [] };
      for (const item of relations.items) {
        if (item.relation_type === "root") groups.root.push(item);
        else if (item.relation_type === "related_lemma") groups.related_lemma.push(item);
        else groups.other.push(item);
      }
      return {
        status: hasExpanded ? "expanded" : "strongs_gloss_only",
        display_status: hasExpanded ? "Expanded scholarly lexical data" : "Strong's gloss only",
        notice: hasExpanded
          ? "Definitions and numbered senses come from the cited scholarly sources. They show the source's lexical range, not automatically the meaning of every occurrence."
          : STRONGS_ONLY_NOTE,
        expanded_entries: expanded,
        sources: expanded.map((item) => ({
          source: item.source,
          source_label: item.source_label,
          provenance: item.provenance,
        })),
        semantic_ranges: {
          status: hasExpanded ? "source_senses" : "not_available",
          by_source: expanded.map((item) => ({
            source: item.source,
            source_label: item.source_label,
            sense_count: item.senses_total,
          })),
          note: hasExpanded
            ? "Source-numbered senses and definitions are the semantic ranges supplied by the accepted sources. No unified semantic-range taxonomy is imported or inferred."
            : "No source-supplied semantic ranges are available; only a Strong's gloss is shown.",
        },
        semantic_domains: {
          status: "not_available",
          items: [],
          total: 0,
          note: SEMANTIC_DOMAIN_NOTE,
        },
        relations: {
          ...relations,
          groups,
          note: ROOT_GUARDRAIL,
        },
        contextual_sense: contextual,
        guardrails: [
          "A dictionary definition or semantic range is not the automatically determined meaning of every occurrence.",
          "Contextual senses require a verse citation attached to a specific source sense; no contextual meaning is inferred from English translations or alignment candidates.",
          ROOT_GUARDRAIL,
          "Interpretive observations belong to reviewed CKL research, not to lexical data.",
        ],
      };
    }

    function expandedDepthAvailable(language, strongs) {
      const normalizedStrongs = String(strongs || "").trim().toUpperCase();
      if (!normalizedStrongs) return false;
      const key = `${String(language || "").trim().toLowerCase()}|${normalizedStrongs}`;
      return (expandedByKey.get(key) || []).length > 0;
    }

    // ------------------------------------------------------------------
    // Entry public payload and detail
    // ------------------------------------------------------------------
    function publicEntry(entry, options = {}) {
      const language = entry.language;
      const metadata = sourceMetadata(entry.source);
      const payload = {
        id: entry.id,
        language,
        language_label: LANGUAGE_LABELS[language] || language.charAt(0).toUpperCase() + language.slice(1),
        strongs_number: entry.strongs_number || null,
        lemma: entry.lemma,
        transliteration: entry.transliteration || null,
        part_of_speech: entry.part_of_speech || null,
        short_definition: entry.short_definition || null,
        occurrence_count: options.occurrence_count === undefined
          ? countEntryOccurrences(entry)
          : Number(options.occurrence_count),
        matched_on: options.matched_on || "entry",
        source: entry.source,
        license: entry.license,
        attribution: metadata.attribution || entry.attribution || null,
        license_url: metadata.license_url || null,
        revision: metadata.revision || null,
        entry_endpoint: `/api/lexicon/entries/${entry.id}`,
      };
      if (options.include_definition) {
        payload.definition = entry.definition || null;
        payload.usage_notes = entry.usage_notes || null;
        payload.root = entry.root || null;
        payload.semantic_domain = entry.semantic_domain || null;
        payload.pronunciation = entry.pronunciation || null;
        payload.morphology = entry.morphology || null;
      }
      if (Array.isArray(options.matched_forms) && options.matched_forms.length) {
        payload.matched_forms = options.matched_forms.slice();
      }
      return payload;
    }

    function attestedForms(entry) {
      const rowsBySurface = new Map();
      const language = entry.language;
      const strongs = entry.strongs_number;
      const entryId = entry.id;
      for (let i = 0; i < tokenCount; i += 1) {
        if ((languages[Number(tokenTable.lang[i])] || "") !== language) continue;
        if (Number(tokenTable.entry[i] || 0) !== entryId && (!strongs || nullable(tokenTable.strongs[i]) !== strongs)) {
          continue;
        }
        if (nullable(tokenTable.resolution_status[i]) === "source_gap") continue;
        const surface = s(tokenTable.surface[i]);
        if (!surface) continue;
        const translit = tokenTransliteration(i) || "";
        const morph = nullable(tokenTable.morph[i]) || "";
        const current = rowsBySurface.get(surface);
        if (!current) {
          rowsBySurface.set(surface, { transliteration: translit, morphology_code: morph });
        } else {
          if (translit && (!current.transliteration || translit < current.transliteration)) {
            current.transliteration = translit;
          }
          if (morph && (!current.morphology_code || morph < current.morphology_code)) {
            current.morphology_code = morph;
          }
        }
      }
      const surfaces = Array.from(rowsBySurface.keys()).sort();
      const items = surfaces.slice(0, MAX_WORD_FORMS).map((surface) => {
        const record = rowsBySurface.get(surface);
        return {
          surface_form: surface,
          transliteration: record.transliteration || null,
          morphology_code: record.morphology_code || null,
        };
      });
      return { items, total: surfaces.length, truncated: surfaces.length > MAX_WORD_FORMS, limit: MAX_WORD_FORMS };
    }

    function alternativeEntries(entry, column, excludeColumn) {
      const value = String(entry[column] || "").trim();
      if (!value) return [];
      const candidates = entryRows.filter(
        (row) => row.language === entry.language && row[column] === value && row.id !== entry.id,
      );
      return dedupeAndSortEntries(candidates).map((row) => ({
        id: row.id,
        language: row.language,
        language_label: LANGUAGE_LABELS[row.language] || row.language,
        strongs_number: row.strongs_number || null,
        lemma: row.lemma,
        transliteration: row.transliteration || null,
        part_of_speech: row.part_of_speech || null,
        short_definition: row.short_definition || null,
        relationship: excludeColumn === "normalized_lemma" && row.normalized_lemma === entry.normalized_lemma
          ? "homograph"
          : "same_lemma_different_pointing",
        entry_endpoint: `/api/lexicon/entries/${row.id}`,
      }));
    }

    function mappingClassifications(entry) {
      const language = entry.language;
      const strongs = entry.strongs_number || "";
      const rows = [];
      for (let i = 0; i < (classificationsTable.language || []).length; i += 1) {
        if (
          (languages[Number(classificationsTable.language[i])] || "") === language
          && s(classificationsTable.strongs[i]) === strongs
        ) {
          rows.push({
            source_lemma: s(classificationsTable.source_lemma[i]),
            strongs_number: s(classificationsTable.strongs[i]),
            dictionary_lemma: s(classificationsTable.entry_lemma[i]),
            source_witness_lemma: s(classificationsTable.macula_lemma[i]),
            classification: s(classificationsTable.classification[i]),
            compatibility: s(classificationsTable.compatibility[i]),
            token_count: Number(classificationsTable.token_count[i] || 0),
          });
        }
      }
      rows.sort((a, b) => String(a.compatibility).localeCompare(String(b.compatibility))
        || String(a.source_lemma).localeCompare(String(b.source_lemma))
        || String(a.dictionary_lemma).localeCompare(String(b.dictionary_lemma)));
      return rows.slice(0, 50);
    }

    function entryDetail(options = {}) {
      let entryId = options.entry_id !== undefined && options.entry_id !== null && options.entry_id !== ""
        ? toIntOrNull(options.entry_id)
        : null;
      let referenceBook = null;
      let referenceChapter = null;
      let referenceVerse = null;
      if (
        (options.book !== undefined && options.book !== null && String(options.book).trim())
        || (options.chapter !== undefined && options.chapter !== null && String(options.chapter).trim())
        || (options.verse !== undefined && options.verse !== null && String(options.verse).trim())
      ) {
        if (!String(options.book || "").trim() || options.chapter === undefined || options.verse === undefined
          || options.chapter === null || options.verse === null || options.chapter === "" || options.verse === "") {
          throw new LexiconOfflineError(
            "Book, chapter, and verse are required together for a contextual sense lookup.",
            "invalid_reference",
            400,
          );
        }
        referenceBook = normalizeBook(String(options.book));
        referenceChapter = toIntOrNull(options.chapter);
        referenceVerse = toIntOrNull(options.verse);
        if (
          referenceChapter === null || referenceVerse === null
          || referenceChapter < 1 || referenceChapter > MAX_CHAPTER
          || referenceVerse < 1 || referenceVerse > MAX_VERSE
        ) {
          throw new LexiconOfflineError(
            "Chapter and verse are outside the supported reference range.",
            "invalid_reference",
            400,
          );
        }
      }
      let entry = null;
      if (options.entry_id !== undefined && options.entry_id !== null && options.entry_id !== "") {
        const parsed = toIntOrNull(options.entry_id);
        if (parsed === null) {
          throw new LexiconOfflineError("Entry ID must be an integer.", "invalid_entry_id", 400);
        }
        entry = entriesByPk.get(parsed) || null;
        if (!entry) {
          throw new LexiconOfflineError("Lexical entry was not found.", "entry_not_found", 404);
        }
      } else {
        const language = normalizeLanguage(options.language);
        if (!options.strongs || !String(options.strongs).trim()) {
          throw new LexiconOfflineError("A Strong's number is required.", "missing_strongs", 400);
        }
        const strongsNumber = normalizeEntryStrongs(options.strongs, language);
        const rows = fetchEntryRowsLanguageStrongs(language, strongsNumber);
        if (!rows.length) {
          throw new LexiconOfflineError(
            `No lexical entry was found for ${language} ${strongsNumber}.`,
            "entry_not_found",
            404,
          );
        }
        entry = dedupeAndSortEntries(rows)[0];
      }
      const entryLanguage = entry.language;
      const occurrenceTotal = countEntryOccurrences(entry);
      const forms = attestedForms(entry);
      const homographs = alternativeEntries(entry, "normalized_lemma", "normalized_lemma");
      const exactAlternatives = alternativeEntries(entry, "normalized_lemma_exact", "normalized_lemma");
      const classifications = mappingClassifications(entry);
      const metadata = sourceMetadata(entry.source);
      const missingFields = [];
      for (const field of ["part_of_speech", "root", "morphology", "semantic_domain", "pronunciation", "usage_notes"]) {
        if (!String(entry[field] || "").trim()) missingFields.push(field);
      }
      if (!String(entry.definition || "").trim() && !String(entry.short_definition || "").trim()) {
        missingFields.push("definition");
      }
      const depthPayload = entryDepthPayload(
        entryLanguage,
        entry.strongs_number,
        referenceBook,
        referenceChapter,
        referenceVerse,
      );
      const entryMorphologyExplanation = String(entry.morphology || "").trim()
        ? morphologyPayload(entryLanguage, entry.morphology)
        : null;
      return {
        entry: publicEntry(entry, {
          matched_on: "entry",
          include_definition: true,
          occurrence_count: occurrenceTotal,
        }),
        primary_identity: {
          entry_id: entry.id,
          language: entryLanguage,
          language_label: LANGUAGE_LABELS[entryLanguage] || entryLanguage.charAt(0).toUpperCase() + entryLanguage.slice(1),
          strongs_number: entry.strongs_number,
          lemma: entry.lemma,
          transliteration: entry.transliteration || null,
          dictionary_lemma: entry.lemma,
        },
        definitions: {
          short_definition: entry.short_definition || null,
          definition: entry.definition || null,
          usage_notes: entry.usage_notes || null,
          source_provided: Boolean(
            String(entry.short_definition || "").trim() || String(entry.definition || "").trim(),
          ),
        },
        grammatical_information: {
          part_of_speech: entry.part_of_speech || null,
          entry_morphology: entry.morphology || null,
          entry_morphology_explanation: entryMorphologyExplanation,
          note:
            "Grammar shown here is the source entry-level data. Token-specific morphology is shown with each occurrence and word form.",
        },
        expanded_depth: depthPayload,
        attested_word_forms: forms,
        concordance: {
          total: occurrenceTotal,
          language: entryLanguage,
          strongs_number: entry.strongs_number,
          endpoint: `/api/lexicon/concordance?language=${entryLanguage}&strongs=${entry.strongs_number}`,
        },
        alternative_entries: {
          homographs,
          same_lemma_different_pointing: exactAlternatives,
          note:
            "Alternative entries share a normalized or exact lemma but keep a different lexical identity. They are never shown as the primary entry.",
        },
        source_gaps: {
          missing_entry_fields: missingFields,
          note: missingFields.length
            ? "Fields listed here are not provided by the source data for this entry."
            : "All core source fields available for this entry are present.",
        },
        source_dictionary_lemma: {
          dictionary_lemma: entry.lemma,
          source_lemmas: Array.from(new Set(classifications.map((row) => row.source_lemma).filter(Boolean))).sort(),
          note:
            "The dictionary lemma is the lexicon headword. Token source lemmas come from the original-language text source and can differ.",
        },
        mapping_classifications: classifications,
        provenance: {
          source: entry.source,
          license: entry.license,
          license_url: metadata.license_url || null,
          attribution: metadata.attribution || entry.attribution || null,
          revision: metadata.revision || null,
          source_url: metadata.source_url || null,
          redistribution_status: metadata.redistribution_status || null,
        },
        ckl_word_studies: [],
        catechisms: undefined,
        cautions: [
          "Source definitions give a lexical range, not the meaning of every occurrence.",
          "Curated CKL research is separate from dictionary data and is linked only when an explicit reviewed relationship exists.",
        ],
      };
    }

    // ------------------------------------------------------------------
    // Search
    // ------------------------------------------------------------------
    function normalizeEntryStrongs(value, language) {
      const raw = String(value || "").trim().toUpperCase();
      const match = raw.match(STRONGS_INPUT);
      if (!match) {
        throw new LexiconOfflineError(
          "Strong's identifier must look like H2617 or G3056.",
          "invalid_strongs",
          400,
        );
      }
      const prefix = match[1] ? match[1].toUpperCase() : "";
      const expected = language === "greek" ? "G" : "H";
      if (prefix && prefix !== expected) {
        throw new LexiconOfflineError(
          `Strong's identifier ${prefix}${parseInt(match[2], 10)} does not match the ${language} identity.`,
          "language_mismatch",
          400,
        );
      }
      return `${expected}${parseInt(match[2], 10)}`;
    }

    function validatePagination(page, pageSize) {
      const currentPage = Number(page);
      const currentSize = Number(pageSize);
      if (!Number.isInteger(currentPage) || !Number.isInteger(currentSize)) {
        throw new LexiconOfflineError("Page and page_size must be integers.", "invalid_pagination", 400);
      }
      if (currentPage < 1 || currentPage > MAX_PAGE) {
        throw new LexiconOfflineError(
          `Page must be between 1 and ${MAX_PAGE}.`,
          "invalid_pagination",
          400,
        );
      }
      if (currentSize < 1 || currentSize > MAX_PAGE_SIZE) {
        throw new LexiconOfflineError(
          `page_size must be between 1 and ${MAX_PAGE_SIZE}.`,
          "invalid_pagination",
          400,
        );
      }
      return [currentPage, currentSize];
    }

    function matchRank(matchedOn) {
      return { lemma: 0, lemma_exact: 0, transliteration: 1, word_form: 2 }[matchedOn] ?? 3;
    }

    function pagedResult(rows, options) {
      const total = rows.length;
      const totalPages = total ? Math.max(1, Math.ceil(total / options.page_size)) : 0;
      const start = (options.page - 1) * options.page_size;
      const selected = rows.slice(start, start + options.page_size);
      const results = selected.map((entry) => {
        const result = publicEntry(entry, {
          matched_on: options.matched_on,
          matched_forms: (options.matched_forms && options.matched_forms.get(entry.id)) || [],
          include_definition: true,
        });
        result.expanded_depth_available = expandedDepthAvailable(entry.language, entry.strongs_number);
        return result;
      });
      return {
        query: options.query,
        language: options.language,
        matched_on: options.matched_on,
        normalized_strongs: options.normalized_strongs ?? null,
        page: options.page,
        page_size: options.page_size,
        total,
        total_pages: totalPages,
        has_previous: options.page > 1 && total > 0,
        has_next: options.page < totalPages,
        results,
      };
    }

    function search(query, options = {}) {
      const language = normalizeLanguageFilter(options.language);
      const [page, pageSize] = validatePagination(
        options.page === undefined ? 1 : options.page,
        options.page_size === undefined ? 20 : options.page_size,
      );
      const text = String(query || "").trim();
      if (!text) {
        throw new LexiconOfflineError(
          "Enter a Strong's number, lemma, transliteration, or attested word form.",
          "empty_query",
          400,
        );
      }
      if (text.length > MAX_QUERY_LENGTH) {
        throw new LexiconOfflineError(
          `Search text must be ${MAX_QUERY_LENGTH} characters or fewer.`,
          "query_too_long",
          400,
        );
      }
      const strongsMatch = text.match(STRONGS_INPUT);
      if (strongsMatch) {
        let prefix = strongsMatch[1] ? strongsMatch[1].toUpperCase() : "";
        if (!prefix) {
          if (language === "all") {
            throw new LexiconOfflineError(
              "A numeric-only Strong's query is ambiguous without a language filter. Add H or G, or choose Hebrew, Aramaic, or Greek.",
              "ambiguous_strongs_prefix",
              400,
            );
          }
          prefix = language === "greek" ? "G" : "H";
        }
        const expectedPrefix = language === "greek" ? "G" : "H";
        if (language !== "all" && prefix !== expectedPrefix) {
          throw new LexiconOfflineError(
            `Strong's identifier ${prefix}${parseInt(strongsMatch[2], 10)} does not match the ${language} language filter.`,
            "language_mismatch",
            400,
          );
        }
        const strongsNumber = `${prefix}${parseInt(strongsMatch[2], 10)}`;
        const languagesToSearch = language === "all"
          ? (prefix === "G" ? ["greek"] : ["hebrew", "aramaic"])
          : [language];
        let rows = [];
        for (const currentLanguage of languagesToSearch) {
          rows = rows.concat(fetchEntryRowsLanguageStrongs(currentLanguage, strongsNumber));
        }
        rows = dedupeAndSortEntries(rows);
        return pagedResult(rows, {
          query: text,
          language,
          matched_on: "strongs",
          matched_forms: new Map(),
          normalized_strongs: strongsNumber,
          page,
          page_size: pageSize,
        });
      }

      const languagesToSearch = language === "all" ? SUPPORTED_LANGUAGES.slice() : [language];
      const matches = new Map();
      for (const currentLanguage of languagesToSearch) {
        let searchLemma = "";
        let exactIdentity = "";
        try {
          searchLemma = normalizeScriptForm(text, currentLanguage);
        } catch (_error) {
          searchLemma = "";
        }
        try {
          exactIdentity = normalizeLemmaIdentity(text, currentLanguage);
        } catch (_error) {
          exactIdentity = "";
        }
        const aliases = transliterationAliases(text, currentLanguage).filter(Boolean);
        if (!searchLemma && !exactIdentity && !aliases.length) continue;
        const aliasSet = new Set(aliases);
        for (const entry of entryRows) {
          if (entry.language !== currentLanguage) continue;
          let matchedOn = null;
          if (searchLemma && (entry.normalized_lemma === searchLemma || entry.normalized_lemma_exact === searchLemma)) {
            matchedOn = entry.normalized_lemma === searchLemma ? "lemma" : "lemma_exact";
          } else if (exactIdentity && exactIdentity !== searchLemma && entry.normalized_lemma_exact === exactIdentity) {
            matchedOn = "lemma_exact";
          } else if (aliases.length && aliasSet.has(entry.normalized_transliteration)) {
            matchedOn = "transliteration";
          }
          if (!matchedOn) continue;
          const previous = matches.get(entry.id);
          if (!previous || matchRank(matchedOn) < matchRank(previous.matchedOn)) {
            matches.set(entry.id, { entry, matchedOn });
          }
        }
      }
      if (matches.size) {
        const rows = dedupeAndSortEntries(Array.from(matches.values()).map((item) => item.entry));
        const primary = new Set(Array.from(matches.values()).map((item) => item.matchedOn));
        const matchedOn = primary.has("lemma") || primary.has("lemma_exact") ? "lemma" : "transliteration";
        return pagedResult(rows, {
          query: text,
          language,
          matched_on: matchedOn,
          matched_forms: new Map(),
          page,
          page_size: pageSize,
        });
      }

      // Word-form search over attested resolved tokens (mirrors word_forms table).
      const matchedForms = new Map();
      const entryIds = [];
      for (const currentLanguage of languagesToSearch) {
        let normalizedForm = "";
        try {
          normalizedForm = normalizeScriptForm(text, currentLanguage);
        } catch (_error) {
          normalizedForm = "";
        }
        const aliases = new Set(transliterationAliases(text, currentLanguage).filter(Boolean));
        if (!normalizedForm && !aliases.size) continue;
        const surfaceNormalizedCache = new Map();
        for (let i = 0; i < tokenCount; i += 1) {
          if ((languages[Number(tokenTable.lang[i])] || "") !== currentLanguage) continue;
          const entryId = Number(tokenTable.entry[i] || 0);
          if (!entryId) continue;
          if (nullable(tokenTable.resolution_status[i]) !== "resolved") continue;
          const surfaceIndex = Number(tokenTable.surface[i]);
          let tokenNormalized = surfaceNormalizedCache.get(surfaceIndex);
          if (tokenNormalized === undefined) {
            try {
              tokenNormalized = normalizeScriptForm(s(tokenTable.surface[i]), currentLanguage);
            } catch (_error) {
              tokenNormalized = "";
            }
            surfaceNormalizedCache.set(surfaceIndex, tokenNormalized);
          }
          let matchesForm = normalizedForm && tokenNormalized === normalizedForm;
          if (!matchesForm && aliases.size) {
            const translit = tokenTransliteration(i);
            if (translit) matchesForm = aliases.has(normalizeTransliteration(translit));
          }
          if (!matchesForm) continue;
          if (!matchedForms.has(entryId)) {
            matchedForms.set(entryId, []);
            entryIds.push(entryId);
          }
          const surface = s(tokenTable.surface[i]);
          const list = matchedForms.get(entryId);
          if (list.length < 5 && !list.includes(surface)) list.push(surface);
        }
      }
      if (!entryIds.length) {
        return pagedResult([], {
          query: text,
          language,
          matched_on: "none",
          matched_forms: matchedForms,
          page,
          page_size: pageSize,
        });
      }
      entryIds.sort((a, b) => a - b);
      const rows = dedupeAndSortEntries(
        entryIds.slice(0, 200).map((id) => entriesByPk.get(id)).filter(Boolean),
      );
      return pagedResult(rows, {
        query: text,
        language,
        matched_on: "word_form",
        matched_forms: matchedForms,
        page,
        page_size: pageSize,
      });
    }

    // ------------------------------------------------------------------
    // Versification helpers
    // ------------------------------------------------------------------
    const verseMap = tables.verse_map || {};
    const coverageGapsRows = (Array.isArray(payload.coverage_gaps) ? payload.coverage_gaps : []).map((row) => ({
      book: String(row.book || ""),
      chapter: Number(row.chapter),
      verse: Number(row.verse),
      language: String(row.language || ""),
      source: String(row.source || ""),
      present_in: String(row.present_in || ""),
      absent_from: String(row.absent_from || ""),
      token_count: Number(row.token_count || 0),
      reason: String(row.reason || ""),
    }));

    function verseMapRecord(i) {
      return {
        book: books[Number(verseMap.book[i])] || "",
        token_chapter: Number(verseMap.token_chapter[i]),
        token_verse: Number(verseMap.token_verse[i]),
        token_part: s(verseMap.token_part[i]) || null,
        english_chapter: Number(verseMap.english_chapter[i]),
        english_verse: Number(verseMap.english_verse[i]),
        english_part: s(verseMap.english_part[i]) || null,
        mapping_type: s(verseMap.mapping_type[i]),
        relationship: s(verseMap.relationship[i]),
        mapping_origin: s(verseMap.mapping_origin[i]),
        source: s(verseMap.source[i]),
        source_word_id: null,
        reason: s(verseMap.reason[i]),
      };
    }

    function resolveEnglishVerse(book, chapter, verse) {
      const rows = [];
      for (let i = 0; i < (verseMap.book || []).length; i += 1) {
        if (
          (books[Number(verseMap.book[i])] || "") === book
          && Number(verseMap.english_chapter[i]) === Number(chapter)
          && Number(verseMap.english_verse[i]) === Number(verse)
        ) {
          rows.push(verseMapRecord(i));
        }
      }
      const originRank = (origin) => ({
        verified_map: 0,
        edition_versification: 1,
        derived_identity: 2,
        explicit_no_equivalent: 3,
        token_only: 4,
      }[String(origin || "").trim()] ?? 5);
      const relationshipRank = (rel) => ({
        full: 0,
        identity: 0,
        split: 1,
        merged: 2,
        partial: 3,
        ambiguous: 4,
        no_equivalent: 5,
      }[String(rel || "").trim()] ?? 6);
      rows.sort((a, b) => originRank(a.mapping_origin) - originRank(b.mapping_origin)
        || relationshipRank(a.relationship) - relationshipRank(b.relationship)
        || a.token_chapter - b.token_chapter
        || a.token_verse - b.token_verse
        || String(a.token_part || "").localeCompare(String(b.token_part || ""))
        || String(a.english_part || "").localeCompare(String(b.english_part || ""))
        || String(a.source || "").localeCompare(String(b.source || "")));
      return rows;
    }

    function resolveTokenVerse(book, chapter, verse) {
      const rows = [];
      for (let i = 0; i < (verseMap.book || []).length; i += 1) {
        if (
          (books[Number(verseMap.book[i])] || "") === book
          && Number(verseMap.token_chapter[i]) === Number(chapter)
          && Number(verseMap.token_verse[i]) === Number(verse)
        ) {
          rows.push(verseMapRecord(i));
        }
      }
      rows.sort((a, b) => a.english_chapter - b.english_chapter
        || a.english_verse - b.english_verse
        || String(a.english_part || "").localeCompare(String(b.english_part || ""))
        || String(a.source || "").localeCompare(String(b.source || "")));
      return rows;
    }

    function lookupCoverageGaps(book, chapter, verse) {
      return coverageGapsRows
        .filter((row) => row.book === book && row.chapter === Number(chapter) && row.verse === Number(verse))
        .sort((a, b) => a.book.localeCompare(b.book)
          || a.chapter - b.chapter
          || a.verse - b.verse
          || a.language.localeCompare(b.language)
          || a.source.localeCompare(b.source));
    }

    function tokenNavigation(book, chapter, verse) {
      const rows = resolveTokenVerse(book, chapter, verse);
      const gaps = lookupCoverageGaps(book, chapter, verse);
      const tokenReference = `${book} ${chapter}:${verse}`;
      const base = {
        token_reference: tokenReference,
        token_book: book,
        token_chapter: Number(chapter),
        token_verse: Number(verse),
      };
      if (gaps.length) {
        return {
          ...base,
          status: "edition_gap",
          can_navigate: false,
          english_references: [],
          primary_english_reference: null,
          notice:
            `${tokenReference} has a source edition coverage gap: `
            + gaps.slice(0, 3).map((gap) => gap.reason || "edition gap").join("; ")
            + ". Open the original-language token manually; no English verse is equivalent.",
        };
      }
      if (!rows.length) {
        return {
          ...base,
          status: "unmapped",
          can_navigate: false,
          english_references: [],
          primary_english_reference: null,
          notice:
            `No verified English versification mapping exists for ${tokenReference}. Open the original-language token manually.`,
        };
      }
      const relationships = new Set(rows.map((row) => String(row.relationship || "").trim()));
      const mappingTypes = new Set(rows.map((row) => String(row.mapping_type || "").trim()));
      const englishRefs = [];
      const seen = new Set();
      for (const row of rows) {
        if (row.english_chapter === null || row.english_verse === null) continue;
        const part = String(row.english_part || "");
        const key = `${row.english_chapter}|${row.english_verse}|${part}`;
        if (seen.has(key)) continue;
        seen.add(key);
        englishRefs.push({
          reference: `${book} ${row.english_chapter}:${row.english_verse}`,
          book,
          chapter: row.english_chapter,
          verse: row.english_verse,
          part: part || null,
          relationship: row.relationship || null,
          mapping_origin: row.mapping_origin || null,
          reason: row.reason || null,
        });
      }
      if (relationships.has("token_only")) {
        return {
          ...base,
          status: "token_only",
          can_navigate: false,
          english_references: englishRefs,
          primary_english_reference: null,
          notice:
            `${tokenReference} is a token-only reference with no matching English verse. Use the original-language reference.`,
        };
      }
      if (relationships.has("no_equivalent") || mappingTypes.has("none") || !englishRefs.length) {
        const reasons = Array.from(new Set(rows.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
        return {
          ...base,
          status: "no_equivalent",
          can_navigate: false,
          english_references: englishRefs,
          primary_english_reference: null,
          notice:
            `${tokenReference} has no equivalent English verse`
            + (reasons.length ? `: ${reasons.join("; ")}.` : ".")
            + " Open the original-language token manually.",
        };
      }
      if (relationships.has("ambiguous") || relationships.has("unverified")) {
        const reasons = Array.from(new Set(rows.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
        return {
          ...base,
          status: "ambiguous",
          can_navigate: false,
          english_references: englishRefs,
          primary_english_reference: null,
          notice:
            `${tokenReference} has an explicit ambiguous versification mapping`
            + (reasons.length ? `: ${reasons.join("; ")}.` : ".")
            + " Choose an English reference or the original-language token manually.",
        };
      }
      const hasPartialParts = rows.some((row) => String(row.token_part || "").trim() || String(row.english_part || "").trim());
      if (englishRefs.length > 1) {
        return {
          ...base,
          status: "split",
          can_navigate: false,
          english_references: englishRefs,
          primary_english_reference: null,
          notice:
            `${tokenReference} maps to more than one English verse (split or partial mapping). Choose a specific English reference or the original-language token manually.`,
        };
      }
      if (hasPartialParts || relationships.has("partial")) {
        return {
          ...base,
          status: "partial",
          can_navigate: false,
          english_references: englishRefs,
          primary_english_reference: null,
          notice:
            `${tokenReference} has a partial English versification mapping to ${englishRefs[0].reference}. Open the original-language token manually.`,
        };
      }
      const primary = englishRefs[0];
      if (relationships.has("merged")) {
        return {
          ...base,
          status: "merged",
          can_navigate: true,
          english_references: englishRefs,
          primary_english_reference: primary,
          notice: `${tokenReference} is merged into ${primary.reference} in English versification.`,
        };
      }
      return {
        ...base,
        status: "mapped",
        can_navigate: true,
        english_references: englishRefs,
        primary_english_reference: primary,
        notice: null,
      };
    }

    function countVerseWords(book, chapter, verse) {
      let count = 0;
      for (let i = 0; i < tokenCount; i += 1) {
        if (
          (books[Number(tokenTable.book[i])] || "") === book
          && Number(tokenTable.chapter[i]) === Number(chapter)
          && Number(tokenTable.verse[i]) === Number(verse)
        ) {
          count += 1;
        }
      }
      return count;
    }

    function occurrencePayload(token) {
      const entry = token.entry;
      return {
        book: token.book,
        chapter: token.chapter,
        verse: token.verse,
        reference: token.reference,
        word_position: token.word_position,
        language: token.language,
        surface_form: token.surface_form,
        lemma: token.lemma,
        source_lemma: null,
        dictionary_lemma: entry ? entry.lemma : null,
        strongs_number: token.strongs_number,
        transliteration: token.transliteration,
        morphology_code: token.morphology_code,
        morphology: token.morphology,
        resolution_status: token.resolution_status,
        resolution_reason: token.resolution_reason,
        lemma_compatibility: null,
        source: token.source,
        source_word_id: null,
      };
    }

    function concordance(options = {}) {
      const language = normalizeLanguage(options.language);
      const [page, pageSize] = validatePagination(
        options.page === undefined ? 1 : options.page,
        options.page_size === undefined ? 25 : options.page_size,
      );
      const testament = String(options.testament || "all").trim().toLowerCase();
      if (!["all", "old", "new"].includes(testament)) {
        throw new LexiconOfflineError("Testament filter must be all, old, or new.", "invalid_testament", 400);
      }
      if (!options.strongs || !String(options.strongs).trim()) {
        throw new LexiconOfflineError("A Strong's number is required.", "missing_strongs", 400);
      }
      const strongsNumber = normalizeEntryStrongs(options.strongs, language);
      const entries = fetchEntryRowsLanguageStrongs(language, strongsNumber);
      if (!entries.length) {
        throw new LexiconOfflineError(
          `No lexical entry was found for ${language} ${strongsNumber}.`,
          "entry_not_found",
          404,
        );
      }
      const entry = dedupeAndSortEntries(entries)[0];
      let normalizedBook = null;
      if (options.book !== undefined && options.book !== null && String(options.book).trim()) {
        normalizedBook = normalizeBook(String(options.book));
        if (testament !== "all") {
          const allowed = testament === "old" ? oldTestamentBooks : newTestamentBooks;
          if (!allowed.has(normalizedBook)) {
            throw new LexiconOfflineError(
              `${normalizedBook} is not in the selected testament.`,
              "book_testament_mismatch",
              400,
            );
          }
        }
      }
      let bookFilter = null;
      if (!normalizedBook && testament !== "all") {
        bookFilter = testament === "old" ? oldTestamentBooks : newTestamentBooks;
      }
      const matches = [];
      for (let i = 0; i < tokenCount; i += 1) {
        const tokenLang = languages[Number(tokenTable.lang[i])] || "";
        const tokenStrongs = nullable(tokenTable.strongs[i]);
        const tokenEntryId = Number(tokenTable.entry[i] || 0);
        if (tokenEntryId !== entry.id && !(tokenLang === language && tokenStrongs === strongsNumber)) continue;
        const book = books[Number(tokenTable.book[i])] || "";
        if (normalizedBook && book !== normalizedBook) continue;
        if (bookFilter && !bookFilter.has(book)) continue;
        matches.push(i);
      }
      const bookName = (i) => books[Number(tokenTable.book[i])] || "";
      const bookOrder = new Map(books.map((book, index) => [book, index]));
      matches.sort((a, b) => (bookOrder.get(bookName(a)) ?? 999) - (bookOrder.get(bookName(b)) ?? 999)
        || Number(tokenTable.chapter[a]) - Number(tokenTable.chapter[b])
        || Number(tokenTable.verse[a]) - Number(tokenTable.verse[b])
        || Number(tokenTable.position[a]) - Number(tokenTable.position[b])
        || String(languages[Number(tokenTable.lang[a])] || "").localeCompare(
          String(languages[Number(tokenTable.lang[b])] || ""),
        )
        || a - b);
      const total = matches.length;
      const totalPages = total ? Math.max(1, Math.ceil(total / pageSize)) : 0;
      const start = (page - 1) * pageSize;
      const navigationCache = new Map();
      const morphologyCache = new Map();
      const occurrences = matches.slice(start, start + pageSize).map((i) => {
        const token = tokenRecord(i);
        const navKey = `${token.book}|${token.chapter}|${token.verse}`;
        let navigation = navigationCache.get(navKey);
        if (!navigation) {
          navigation = tokenNavigation(token.book, token.chapter, token.verse);
          navigationCache.set(navKey, navigation);
        }
        const morphKey = `${token.language}|${token.morphology_code || ""}`;
        let explanation = morphologyCache.get(morphKey);
        if (!explanation) {
          explanation = morphologyPayload(token.language, token.morphology_code);
          morphologyCache.set(morphKey, explanation);
        }
        return {
          ...occurrencePayload(token),
          navigation,
          morphology_explanation: explanation,
        };
      });
      return {
        language,
        language_label: LANGUAGE_LABELS[language] || language,
        strongs_number: strongsNumber,
        entry_id: entry.id,
        lemma: entry.lemma,
        transliteration: entry.transliteration || null,
        testament,
        book: normalizedBook,
        page,
        page_size: pageSize,
        total,
        total_pages: totalPages,
        has_previous: page > 1 && total > 0,
        has_next: page < totalPages,
        occurrences,
      };
    }

    // ------------------------------------------------------------------
    // Verse tokens (original-language alignment input)
    // ------------------------------------------------------------------
    function verseTokens(book, chapter, verse, options = {}) {
      const canonicalBook = normalizeBook(book);
      const chapterNumber = toIntOrNull(chapter);
      const verseNumber = toIntOrNull(verse);
      if (chapterNumber === null || verseNumber === null) {
        throw new LexiconOfflineError("Chapter and verse must be integers.", "invalid_reference", 400);
      }
      if (chapterNumber < 1 || chapterNumber > MAX_CHAPTER || verseNumber < 1 || verseNumber > MAX_VERSE) {
        throw new LexiconOfflineError(
          "Chapter and verse are outside the supported reference range.",
          "invalid_reference",
          400,
        );
      }
      const requestedLimit = toIntOrNull(options.token_limit);
      const limit = Math.max(1, Math.min(requestedLimit || MAX_VERSE_TOKENS, MAX_VERSE_TOKENS));
      const requestedReference = `${canonicalBook} ${chapterNumber}:${verseNumber}`;
      const rows = resolveEnglishVerse(canonicalBook, chapterNumber, verseNumber);
      const mappings = [];
      const tokenReferences = [];
      const seenTokenRefs = new Set();
      const relationships = new Set();
      const mappingTypes = new Set();
      const reasons = [];
      for (const row of rows) {
        const relationship = String(row.relationship || "").trim();
        const mappingType = String(row.mapping_type || "").trim();
        const reason = String(row.reason || "").trim();
        if (relationship) relationships.add(relationship);
        if (mappingType) mappingTypes.add(mappingType);
        if (row.token_chapter === null || row.token_verse === null) continue;
        const tokenChapter = Number(row.token_chapter);
        const tokenVerse = Number(row.token_verse);
        const tokenReference = `${canonicalBook} ${tokenChapter}:${tokenVerse}`;
        mappings.push({
          token_reference: tokenReference,
          token_book: canonicalBook,
          token_chapter: tokenChapter,
          token_verse: tokenVerse,
          token_part: row.token_part || null,
          english_reference: requestedReference,
          english_part: row.english_part || null,
          relationship: relationship || null,
          mapping_type: mappingType || null,
          mapping_origin: row.mapping_origin || null,
          source: row.source || null,
          reason: reason || null,
        });
        if (!["no_equivalent", "token_only", "ambiguous", "unverified"].includes(relationship)
          && !seenTokenRefs.has(`${tokenChapter}:${tokenVerse}`)) {
          seenTokenRefs.add(`${tokenChapter}:${tokenVerse}`);
          tokenReferences.push([tokenChapter, tokenVerse]);
        }
        if (reason) reasons.push(reason);
      }
      let status = "mapped";
      const notices = [];
      if (!rows.length) {
        status = "unmapped";
        notices.push(
          `No verified original-language versification mapping exists for ${requestedReference}.`,
        );
      } else if (relationships.has("no_equivalent") || mappingTypes.has("none")) {
        const editionGap = reasons.some((reason) => reason.startsWith("edition_gap"));
        status = editionGap ? "edition_gap" : "no_equivalent";
        tokenReferences.length = 0;
        const reasonText = reasons.length ? `: ${Array.from(new Set(reasons)).sort().join("; ")}.` : ".";
        notices.push(
          `${requestedReference} has no equivalent original-language verse${reasonText} No tokens were supplied; alignment is unavailable for this reference.`,
        );
      } else if (relationships.has("ambiguous") || relationships.has("unverified")) {
        status = "ambiguous";
        tokenReferences.length = 0;
        notices.push(
          `${requestedReference} has an explicit ambiguous versification mapping. Choose an original-language reference manually; tokens are not guessed.`,
        );
      } else if (!tokenReferences.length) {
        status = "unmapped";
        notices.push(`No original-language token verse is available for ${requestedReference}.`);
      } else {
        const referencesText = tokenReferences
          .map(([tokenChapter, tokenVerse]) => `${canonicalBook} ${tokenChapter}:${tokenVerse}`)
          .join(", ");
        const hasPartial = rows.some((row) => String(row.token_part || "").trim()
          || String(row.english_part || "").trim()
          || String(row.relationship || "") === "partial");
        if (tokenReferences.length > 1) {
          status = relationships.has("merged") ? "merged" : "split";
          notices.push(
            `${requestedReference} maps to more than one original-language verse (${referencesText}). Tokens from each mapped verse are listed with their own reference; this is an edition versification difference.`,
          );
        } else if (relationships.has("merged")) {
          status = "merged";
          notices.push(
            `${requestedReference} is merged into ${referencesText} in the original-language versification.`,
          );
        } else if (hasPartial) {
          status = "partial";
          notices.push(
            `${requestedReference} has a partial versification mapping to ${referencesText}.`,
          );
        }
      }
      let canAlign = ["mapped", "merged", "split", "partial"].includes(status) && tokenReferences.length > 0;
      const coverageGaps = [];
      if (tokenReferences.length) {
        for (const [tokenChapter, tokenVerse] of tokenReferences) {
          coverageGaps.push(...lookupCoverageGaps(canonicalBook, tokenChapter, tokenVerse));
        }
        if (coverageGaps.length && !["no_equivalent", "edition_gap"].includes(status)) {
          status = "edition_gap";
          const first = tokenReferences[0];
          canAlign = countVerseWords(canonicalBook, first[0], first[1]) > 0;
          notices.push(
            `${requestedReference} has a source edition coverage gap: `
            + Array.from(new Set(coverageGaps.map((gap) => gap.reason || "edition gap"))).sort().join("; ")
            + ". Any returned tokens are not a complete verse.",
          );
        }
      }
      const tokenPayloads = [];
      let truncated = false;
      if (tokenReferences.length && (status !== "edition_gap" || canAlign)) {
        const refSet = new Set(tokenReferences.map(([ch, v]) => `${ch}:${v}`));
        const tokenIndexes = [];
        for (let i = 0; i < tokenCount; i += 1) {
          if ((books[Number(tokenTable.book[i])] || "") !== canonicalBook) continue;
          const ch = Number(tokenTable.chapter[i]);
          const v = Number(tokenTable.verse[i]);
          if (refSet.has(`${ch}:${v}`)) tokenIndexes.push(i);
        }
        // Server loops token_references in order and within each token verse
        // orders by word_position, language, source_word_id. Token storage is
        // already grouped by book/chapter/verse/position; sort explicitly.
        tokenIndexes.sort((a, b) => Number(tokenTable.chapter[a]) - Number(tokenTable.chapter[b])
          || Number(tokenTable.verse[a]) - Number(tokenTable.verse[b])
          || Number(tokenTable.position[a]) - Number(tokenTable.position[b])
          || String(languages[Number(tokenTable.lang[a])] || "").localeCompare(
            String(languages[Number(tokenTable.lang[b])] || ""),
          )
          || a - b);
        for (const i of tokenIndexes) {
          if (tokenPayloads.length >= limit) {
            truncated = true;
            break;
          }
          const token = tokenRecord(i);
          let entry = token.entry;
          if (!entry && token.strongs_number) {
            const candidates = entriesByLangAndStrongs(token.language, token.strongs_number);
            entry = candidates.length
              ? candidates.slice().sort((a, b) => a.id - b.id)[0]
              : (entriesByStrongsAny.get(token.strongs_number) || []).slice().sort((a, b) => a.id - b.id)[0] || null;
          }
          const renderingRecord = renderingsForToken(token.strongs_number);
          const morphologyExplanation = morphologyPayload(token.language, token.morphology_code);
          const contextualSense = contextualSensePayload(
            token.language,
            token.strongs_number,
            canonicalBook,
            token.chapter,
            token.verse,
            { limit: 4, definition_limit: MAX_DEFINITION_CHARS },
          );
          const depthAvailable = expandedDepthAvailable(token.language, token.strongs_number);
          const sourceName = token.source || (entry && entry.source) || "";
          const sourceMeta = sourceMetadata(sourceName);
          const entryPayload = entry
            ? {
                id: entry.id,
                language: entry.language,
                strongs_number: entry.strongs_number || null,
                lemma: entry.lemma,
                transliteration: entry.transliteration || null,
                part_of_speech: entry.part_of_speech || null,
                short_definition: entry.short_definition || null,
                source: entry.source,
                license: entry.license,
                attribution: sourceMetadata(entry.source).attribution || entry.attribution || null,
                entry_endpoint: `/api/lexicon/entries/${entry.id}`,
              }
            : null;
          tokenPayloads.push({
            position: token.word_position,
            token_reference: token.reference,
            token_book: canonicalBook,
            token_chapter: token.chapter,
            token_verse: token.verse,
            language: token.language,
            language_label: LANGUAGE_LABELS[token.language]
              || (token.language ? token.language.charAt(0).toUpperCase() + token.language.slice(1) : ""),
            orientation: token.language === "hebrew" || token.language === "aramaic" ? "rtl" : "ltr",
            surface_form: token.surface_form,
            lemma: token.lemma,
            transliteration: token.transliteration || null,
            strongs_number: token.strongs_number || null,
            morphology_code: token.morphology_code || null,
            morphology: token.morphology,
            morphology_explanation: morphologyExplanation,
            contextual_sense: contextualSense,
            expanded_depth_available: depthAvailable,
            resolution_status: token.resolution_status || null,
            resolution_reason: token.resolution_reason || null,
            source: sourceName || null,
            strongs_source: null,
            lemma_compatibility: null,
            part_of_speech: (entry && entry.part_of_speech) || null,
            short_definition: clip(
              (entry && (entry.short_definition || entry.definition)) || "",
              MAX_SHORT_DEFINITION_CHARS,
            ) || null,
            definition: clip((entry && entry.definition) || "", MAX_DEFINITION_CHARS) || null,
            renderings: renderingRecord.renderings,
            renderings_source: renderingRecord.source,
            unrepresented_in_english: renderingRecord.unrepresented_in_english,
            lexical_entry: entryPayload,
            source_license: sourceMeta.license || (entry && entry.license) || null,
            source_attribution: sourceMeta.attribution || (entry && entry.attribution) || null,
          });
        }
      }
      const tokenReferenceLabels = tokenReferences.map(([ch, v]) => ({
        reference: `${canonicalBook} ${ch}:${v}`,
        book: canonicalBook,
        chapter: ch,
        verse: v,
      }));
      const sources = [];
      const seenSources = new Set();
      const addSource = (name, extras) => {
        const key = String(name || "").trim();
        if (!key || seenSources.has(key)) return;
        seenSources.add(key);
        const meta = sourceMetadata(key);
        const entry = {
          source: key,
          license: meta.license || null,
          license_url: meta.license_url || null,
          revision: meta.revision || null,
          attribution: meta.attribution || null,
        };
        if (extras) {
          for (const [k, v] of Object.entries(extras)) {
            if (v && !entry[k]) entry[k] = v;
          }
        }
        sources.push(entry);
      };
      for (const token of tokenPayloads) {
        addSource(token.source);
        if (token.lexical_entry) addSource(token.lexical_entry.source);
        addSource(token.renderings_source);
        addSource(token.morphology_explanation && token.morphology_explanation.source
          ? token.morphology_explanation.source
          : null);
        for (const item of (token.contextual_sense && token.contextual_sense.items) || []) {
          addSource(item.source, {
            license: item.license,
            license_url: item.license_url,
            revision: item.source_revision,
            attribution: item.attribution,
          });
        }
      }
      return {
        reference: requestedReference,
        requested_reference: requestedReference,
        book: canonicalBook,
        chapter: chapterNumber,
        verse: verseNumber,
        token_reference: tokenReferenceLabels.length === 1 ? tokenReferenceLabels[0].reference : null,
        token_references: tokenReferenceLabels,
        versification: {
          status,
          can_align: canAlign,
          notice: notices.length ? notices.join(" ") : null,
          mappings,
          coverage_gaps: coverageGaps,
        },
        tokens: tokenPayloads,
        token_count: tokenPayloads.length,
        bounded: { max_tokens: limit, truncated },
        alignment: {
          mode: "translation_independent_client_side",
          verified_edition_mappings: [],
          imported_translation_versification_assumption:
            "Imported translations (manual XML or GitHub XML) have no verified versification mapping. The client assumes their book order and verse numbers map directly to the source token references and shows this assumption explicitly. It is not a verified edition mapping.",
          note:
            "Original-language token metadata only. English matching runs in the browser against the selected translation text. Candidate suggestions come from verified source renderings, glosses, and morphology; they are not verified per-translation token mappings.",
          contextual_sense_note:
            "Contextual senses are included only when an accepted scholarly source cites the token reference for a numbered sense. They are never inferred from English wording or alignment candidates.",
          morphology_note:
            "Plain-language morphology is derived from the deterministic morphology decoder; source code expansions are shown when available.",
        },
        sources,
      };
    }

    // ------------------------------------------------------------------
    // Word Study
    // ------------------------------------------------------------------
    function lexEntryObject(entry) {
      const metadata = sourceMetadata(entry.source);
      return {
        language: entry.language,
        lemma: entry.lemma,
        transliteration: entry.transliteration || null,
        strongs_number: entry.strongs_number || null,
        glosses: splitGlosses(entry.short_definition || entry.definition || ""),
        definition: entry.definition || null,
        part_of_speech: entry.part_of_speech || null,
        source: entry.source || "",
        source_entry_id: String(entry.id),
        license: entry.license || null,
        attribution: metadata.attribution || entry.attribution || null,
        senses: [],
      };
    }
    function dedupeLexEntries(entries) {
      const output = [];
      const seen = new Set();
      for (const entry of entries) {
        const key = `${entry.source}\u0000${entry.lemma}\u0000${entry.strongs_number || ""}`;
        if (seen.has(key)) continue;
        seen.add(key);
        output.push(entry);
      }
      return output;
    }
    function entriesForOccurrence(occurrence) {
      if (occurrence.strongs_number) {
        const any = entriesByStrongsAny.get(occurrence.strongs_number) || [];
        if (any.length) return dedupeLexEntries(any.map(lexEntryObject));
      }
      const byLemma = entriesByLemma(occurrence.language, occurrence.lemma);
      if (byLemma.length) return dedupeLexEntries(byLemma.map(lexEntryObject));
      const exact = entriesByLemmaExact(occurrence.language, occurrence.lemma);
      if (exact.length) return dedupeLexEntries(exact.map(lexEntryObject));
      return [];
    }
    function firstEntryAttr(entries, attr) {
      for (const entry of entries) {
        if (entry && entry[attr]) return String(entry[attr]);
      }
      return null;
    }
    function firstGloss(entries) {
      for (const entry of entries) {
        for (const gloss of entry.glosses || []) {
          const text = String(gloss || "").trim();
          if (text) return text;
        }
        const definitionText = String(entry.definition || "").trim();
        if (definitionText) return definitionText;
      }
      return null;
    }
    function wordStudyOccurrenceFromToken(token, extra = {}) {
      const entry = token.entry;
      return {
        book: token.book,
        chapter: token.chapter,
        verse: token.verse,
        position: token.word_position,
        language: token.language,
        surface_form: token.surface_form,
        lemma: token.lemma,
        strongs_number: token.strongs_number || null,
        morphology: token.morphology,
        morphology_explanation: morphologyPayload(token.language, token.morphology_code),
        contextual_sense: {},
        transliteration: token.transliteration || null,
        morphology_code: token.morphology_code || null,
        source: token.source || null,
        source_word_id: null,
        gloss: null,
        short_definition: null,
        strongs_source: null,
        resolution_status: token.resolution_status || null,
        resolution_reason: token.resolution_reason || null,
        source_lemma: null,
        dictionary_lemma: entry ? entry.lemma : null,
        lemma_compatibility: null,
        ...extra,
      };
    }
    function verseWordsFor(book, chapter, verse) {
      const words = [];
      for (let i = 0; i < tokenCount; i += 1) {
        if (
          (books[Number(tokenTable.book[i])] || "") === book
          && Number(tokenTable.chapter[i]) === Number(chapter)
          && Number(tokenTable.verse[i]) === Number(verse)
        ) {
          words.push(wordStudyOccurrenceFromToken(tokenRecord(i)));
        }
      }
      words.sort((a, b) => a.position - b.position
        || String(a.language).localeCompare(String(b.language))
        || Number(a._index || 0) - Number(b._index || 0));
      return words;
    }
    function resolveOccurrenceForWordStudy(book, chapter, verse, passage, query) {
      const originalLanguage = ["1", "true", "yes", "on"].includes(
        String(passage.original_language || "").trim().toLowerCase(),
      );
      let tokenBook = book;
      let tokenChapter = chapter;
      let tokenVerse = verse;
      let message = null;
      if (!originalLanguage) {
        const rows = resolveEnglishVerse(book, chapter, verse);
        if (!rows.length) {
          const gaps = lookupCoverageGaps(book, chapter, verse);
          if (gaps.length) {
            return {
              unavailable:
                `No verified equivalent original-language token mapping exists for ${book} ${chapter}:${verse}.`
                + coverageGapSuffix(gaps),
            };
          }
          if (countVerseWords(book, chapter, verse) > 0) {
            return {
              unavailable:
                `No verified English-to-token versification mapping exists for ${book} ${chapter}:${verse}. `
                + "Token rows are present for this reference number, but direct reference matching is not used when versification mappings are populated.",
            };
          }
          return {
            unavailable:
              noVerseTokensMessage(book, chapter, verse)
              + " No verified versification mapping exists for this English reference.",
          };
        }
        const originRank = (origin) => ({
          verified_map: 0,
          edition_versification: 1,
          derived_identity: 2,
          explicit_no_equivalent: 3,
          token_only: 4,
        }[String(origin || "").trim()] ?? 5);
        const bestRank = Math.min(...rows.map((row) => originRank(row.mapping_origin)));
        const active = rows.filter((row) => originRank(row.mapping_origin) === bestRank);
        const relations = new Set(active.map((row) => String(row.relationship || "").trim()).filter(Boolean));
        const mappingTypes = new Set(active.map((row) => String(row.mapping_type || "").trim()).filter(Boolean));
        if (relations.has("token_only")) {
          const details = Array.from(new Set(active.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
          return {
            unavailable:
              `Token-only versification record for ${book} ${chapter}:${verse}: `
              + (details.join("; ") || "Token verse is absent from the English reference inventory.")
              + ".",
          };
        }
        const hasTokenCoords = active.some((row) => String(row.token_chapter || "").trim() && String(row.token_verse || "").trim());
        if (!hasTokenCoords && (relations.has("no_equivalent") || mappingTypes.has("none") || bestRank >= 3)) {
          const details = Array.from(new Set(active.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
          return {
            unavailable:
              `No verified equivalent original-language token mapping exists for ${book} ${chapter}:${verse}: `
              + (details.join("; ") || "No equivalent source token exists.")
              + "."
              + coverageGapSuffix(lookupCoverageGaps(book, chapter, verse)),
          };
        }
        if (relations.has("no_equivalent") || mappingTypes.has("none") || bestRank >= 3) {
          const details = Array.from(new Set(active.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
          return {
            unavailable:
              `Explicit no-equivalent versification mapping for ${book} ${chapter}:${verse}: `
              + (details.join("; ") || "No equivalent source token exists.")
              + "."
              + coverageGapSuffix(lookupCoverageGaps(book, chapter, verse)),
          };
        }
        if (relations.has("ambiguous") || relations.has("unverified")) {
          const details = Array.from(new Set(active.map((row) => String(row.reason || "").trim()).filter(Boolean))).sort();
          return {
            unavailable:
              `Explicit ambiguous/unverified versification mapping for ${book} ${chapter}:${verse}: `
              + (details.join("; ") || "Explicit ambiguous mapping.")
              + ".",
          };
        }
        const targets = [];
        for (const row of active) {
          if (row.token_chapter === null || row.token_verse === null) continue;
          const target = [tokenBook, Number(row.token_chapter), Number(row.token_verse)];
          if (!targets.some((t) => t[0] === target[0] && t[1] === target[1] && t[2] === target[2])) targets.push(target);
        }
        const availableTargets = targets.filter((target) => countVerseWords(target[0], target[1], target[2]) > 0);
        if (!availableTargets.length) {
          return {
            unavailable:
              `Versification mapping for ${book} ${chapter}:${verse} points to `
              + (targets.length ? targets.map((t) => `${t[0]} ${t[1]}:${t[2]}`).join(", ") : "none")
              + ", but no original-language token rows exist for the mapped token verse(s).",
          };
        }
        const hasPartialParts = active.some((row) => String(row.token_part || "").trim() || String(row.english_part || "").trim());
        if (availableTargets.length > 1 || hasPartialParts) {
          const candidateWords = [];
          const seen = new Set();
          for (const target of availableTargets) {
            for (const word of verseWordsFor(...target)) {
              const key = `${word.book}|${word.chapter}|${word.verse}|${word.position}|${word.language}`;
              if (seen.has(key)) continue;
              seen.add(key);
              candidateWords.push(word);
            }
          }
          message =
            `Versification mapping for ${book} ${chapter}:${verse} resolves to more than one original-language token verse. Choose a specific token.`;
          return { candidates: candidateWords, message };
        }
        tokenBook = availableTargets[0][0];
        tokenChapter = availableTargets[0][1];
        tokenVerse = availableTargets[0][2];
      }
      const position = toIntOrNull(
        firstValue(passage, ["word_position", "position", "token_position", "selected_word_position"]),
      );
      if (position !== null) {
        const words = verseWordsFor(tokenBook, tokenChapter, tokenVerse);
        const match = words.find((word) => word.position === position);
        if (match) return { occurrence: match };
        if (words.length) {
          return {
            unavailable:
              `No deterministic original-language token exists at position ${position} for ${tokenBook} ${tokenChapter}:${tokenVerse}.`,
          };
        }
        return { unavailable: noVerseTokensMessage(tokenBook, tokenChapter, tokenVerse) };
      }
      const strongsNumber = strongsFromContext(passage, query);
      if (strongsNumber) {
        const candidates = entriesByStrongsAny.get(strongsNumber) || [];
        const occurrence = occurrenceForEntries(tokenBook, tokenChapter, tokenVerse, candidates);
        if (occurrence) return { occurrence };
      }
      const language = String(firstValue(passage, ["language", "source_language"]) || "").trim().toLowerCase();
      const lemma = String(firstValue(passage, ["lemma", "selected_lemma"]) || "").trim();
      if (language && lemma) {
        const candidates = entriesByLemma(language, lemma);
        const occurrence = occurrenceForEntries(tokenBook, tokenChapter, tokenVerse, candidates);
        if (occurrence) return { occurrence };
      }
      const words = verseWordsFor(tokenBook, tokenChapter, tokenVerse);
      if (!words.length) {
        return { unavailable: noVerseTokensMessage(tokenBook, tokenChapter, tokenVerse) };
      }
      const selected = String(
        firstValue(passage, ["surface_form", "selected_surface_form", "selected_text"]) || query || "",
      ).trim();
      if (selected && !originalLanguage) {
        const exact = exactTokenMatches(words, selected);
        if (exact.length === 1) return { occurrence: exact[0] };
        if (exact.length > 1) return { candidates: exact, message: null };
      }
      if (words.length === 1) return { occurrence: words[0] };
      return { candidates: words, message: null };
    }

    function occurrenceForEntries(book, chapter, verse, entries) {
      if (!entries || !entries.length) return null;
      const words = verseWordsFor(book, chapter, verse);
      const strongsSet = new Set(entries.map((entry) => entry.strongs_number).filter(Boolean));
      const lemmaSet = new Set(entries.map((entry) => `${entry.language}|${entry.normalized_lemma}`));
      for (const word of words) {
        if (word.strongs_number && strongsSet.has(word.strongs_number)) return word;
        try {
          const key = `${word.language}|${normalizeScriptForm(word.lemma, word.language)}`;
          if (lemmaSet.has(key)) return word;
        } catch (_error) {
          /* ignore normalization errors for unusual token languages */
        }
      }
      const entry = entries[0];
      return {
        book,
        chapter,
        verse,
        position: 0,
        language: entry.language,
        surface_form: entry.lemma,
        lemma: entry.lemma,
        strongs_number: entry.strongs_number || null,
        morphology: {},
        morphology_explanation: morphologyPayload(entry.language, null),
        contextual_sense: {},
        transliteration: entry.transliteration || null,
        morphology_code: null,
        source: entry.source || null,
        source_word_id: null,
        gloss: null,
        short_definition: null,
        strongs_source: null,
        resolution_status: null,
        resolution_reason: null,
        source_lemma: null,
        dictionary_lemma: entry.lemma,
        lemma_compatibility: null,
      };
    }

    function exactTokenMatches(words, selected) {
      const selectedTranslit = normalizeTransliteration(selected);
      const matches = [];
      for (const word of words) {
        let normalizedSelected = "";
        try {
          normalizedSelected = normalizeScriptForm(selected, word.language);
        } catch (_error) {
          normalizedSelected = "";
        }
        const candidates = new Set();
        try {
          candidates.add(normalizeScriptForm(word.surface_form, word.language));
          candidates.add(normalizeScriptForm(word.lemma, word.language));
          if (word.dictionary_lemma) candidates.add(normalizeScriptForm(word.dictionary_lemma, word.language));
        } catch (_error) {
          /* ignore */
        }
        if (word.transliteration) candidates.add(normalizeTransliteration(word.transliteration));
        if (selectedTranslit && candidates.has(selectedTranslit)) {
          matches.push(word);
          continue;
        }
        if (normalizedSelected && candidates.has(normalizedSelected)) matches.push(word);
      }
      return matches;
    }

    function strongsFromContext(passage, query) {
      const explicit = firstValue(passage, ["strongs_number", "strongs", "selected_strongs"]);
      if (explicit) return normalizeStrongsNumber(String(explicit));
      const haystack = `${query || ""} ${passage.selected_text || ""}`;
      const match = haystack.match(STRONGS_IN_QUERY);
      return match ? normalizeStrongsNumber(match[0]) : null;
    }

    function noVerseTokensMessage(book, chapter, verse) {
      return `No deterministic original-language verse-token rows were found for ${book} ${chapter}:${verse}. Check BHF_LEXICAL_DATABASE_PATH and rebuild or refresh the lexical SQLite database with verse-token imports.`;
    }
    function coverageGapSuffix(gaps) {
      if (!gaps || !gaps.length) return "";
      const parts = gaps.slice(0, 4).map((gap) => {
        const source = gap.source || "source";
        const absent = gap.absent_from || "pinned source";
        const present = gap.present_in || "other witness";
        const count = Number(gap.token_count || 0);
        const reason = String(gap.reason || "").trim();
        let detail = `${source} absent from ${absent}, present in ${present} (${count} tokens)`;
        if (reason) detail += `: ${reason}`;
        return detail;
      });
      return ` Coverage difference: ${parts.join("; ")}.`;
    }

    function plainMorphology(morphology) {
      const keys = [
        "part_of_speech", "stem", "conjugation", "tense", "voice", "mood",
        "person", "gender", "number", "case", "state",
      ];
      return keys.filter((key) => morphology && morphology[key]).map((key) => String(morphology[key])).join(", ");
    }

    function promptContext(options) {
      const { reference, occurrence, lexicalRange, sources } = options;
      const lines = [
        "LEXICAL CONTEXT",
        `Reference: ${reference}`,
        `Word: ${occurrence.surface_form}`,
        `Lemma: ${occurrence.lemma}`,
      ];
      if (occurrence.transliteration) lines.push(`Transliteration: ${occurrence.transliteration}`);
      if (occurrence.strongs_number) lines.push(`Strong's: ${occurrence.strongs_number}`);
      const morphology = plainMorphology(occurrence.morphology);
      if (morphology) lines.push(`Morphology: ${morphology}`);
      if (lexicalRange.length) {
        lines.push("Lexical Range:");
        lines.push(...lexicalRange.slice(0, 6));
      }
      lines.push("Guardrails:");
      lines.push(...WORD_STUDY_GUARDRAILS.slice(0, 5));
      if (sources.length) {
        lines.push("Sources:");
        lines.push(...sources.slice(0, 5).map((source) => String(source.name || source.source || "")));
      }
      const joined = lines.filter(Boolean).join("\n");
      const words = joined.split(/\s+/);
      if (words.length <= MAX_WORKSTUDY_WORDS) return joined;
      return `${words.slice(0, MAX_WORKSTUDY_WORDS).join(" ").replace(/\s+$/, "")} ...`;
    }

    function sourceDict(name, extras = {}) {
      const metadata = sourceMetadata(name);
      const entry = { ...metadata, name };
      for (const key of ["license", "license_url", "attribution", "revision", "source_url"]) {
        if (extras[key] && !entry[key]) entry[key] = extras[key];
      }
      if (extras.revision || extras.source_revision) {
        if (!entry.revision) entry.revision = extras.revision || extras.source_revision;
      }
      return entry;
    }
    function dedupeSourceDicts(sources) {
      const output = [];
      const seen = new Set();
      for (const source of sources) {
        const name = String(source.name || source.source || "");
        if (!name || seen.has(name)) continue;
        seen.add(name);
        output.push(source);
      }
      return output;
    }

    function unavailableResult(reference, message, translationId, translationText) {
      return {
        reference,
        status: "unavailable",
        translation_id: translationId || null,
        translation_text: translationText || null,
        language: null,
        surface_form: null,
        lemma: null,
        strongs_number: null,
        transliteration: null,
        morphology: {},
        morphology_code: null,
        morphology_explanation: {},
        expanded_depth: {},
        contextual_sense: {},
        source_lemma: null,
        dictionary_lemma: null,
        lemma_compatibility: null,
        lexical_range: [],
        lexical_entries: [],
        homograph_entries: [],
        representative_occurrences: [],
        sources: [],
        contextual_information: [],
        ambiguities: [],
        message,
        guardrails: WORD_STUDY_GUARDRAILS.slice(),
        prompt_context: "",
        confidence: 0,
      };
    }

    function ambiguousResult(reference, occurrences, options = {}) {
      const enriched = occurrences.map((occurrence) => {
        if (occurrence.resolution_status === "source_gap") return occurrence;
        const entries = entriesForOccurrence(occurrence);
        const gloss = firstGloss(entries);
        const strongs = occurrence.strongs_number || firstEntryAttr(entries, "strongs_number");
        const transliteration = occurrence.transliteration || firstEntryAttr(entries, "transliteration");
        if (!gloss && !strongs && !transliteration) return occurrence;
        const shortDefinition = firstEntryAttr(entries, "definition");
        return {
          ...occurrence,
          gloss,
          short_definition: shortDefinition,
          strongs_number: strongs || null,
          transliteration: transliteration || null,
          morphology_explanation: morphologyPayload(occurrence.language, occurrence.morphology_code),
          contextual_sense: contextualSensePayload(
            occurrence.language,
            strongs,
            occurrence.book,
            occurrence.chapter,
            occurrence.verse,
            { limit: 4, definition_limit: MAX_DEFINITION_CHARS },
          ),
        };
      });
      return {
        reference,
        status: "ambiguous",
        translation_id: options.translationId || null,
        translation_text: options.translationText || null,
        ambiguities: enriched,
        message:
          options.message
          || "Multiple possible original-language words found. Please select a specific original-language token.",
        guardrails: WORD_STUDY_GUARDRAILS.slice(),
        confidence: 0.35,
      };
    }

    function buildWordStudy(passage = {}, query = "") {
      const originalLanguage = ["1", "true", "yes", "on"].includes(
        String(passage.original_language || "").trim().toLowerCase(),
      );
      const useTokenReference = originalLanguage && Boolean(passage.token_book);
      let rawBook = useTokenReference
        ? String(passage.token_book || "").trim()
        : String(passage.book || "").trim();
      const chapter = toIntOrNull(
        useTokenReference
          ? (passage.token_chapter !== undefined ? passage.token_chapter : passage.chapter)
          : passage.chapter,
      );
      const verse = toIntOrNull(
        useTokenReference
          ? (firstValue(passage, ["token_verse", "verse_start", "start_verse", "verse"]))
          : firstValue(passage, ["start_verse", "verse_start", "verse"]),
      );
      const reference = String(passage.reference || "").trim()
        || (rawBook && chapter !== null && verse !== null
          ? `${rawBook} ${chapter}:${verse}`
          : "selected passage");
      let book = "";
      try {
        book = rawBook ? normalizeBook(rawBook) : "";
      } catch (_error) {
        book = rawBook;
      }
      const translationId = String(
        firstValue(passage, ["translation_id", "translation", "source_translation", "reader_translation"]) || "",
      ).trim();
      let translationText = String(
        firstValue(passage, ["selected_text", "reader_selected_text", "text"]) || "",
      ).trim();
      if (["1", "true", "yes", "on"].includes(String(passage.original_language || "").trim().toLowerCase())) {
        translationText = "";
      }
      if (!book || chapter === null || verse === null) {
        return unavailableResult(
          reference,
          "A book, chapter, and verse are required for word study.",
          translationId || null,
          translationText || null,
        );
      }
      const resolution = resolveOccurrenceForWordStudy(book, chapter, verse, passage, query);
      if (resolution.unavailable) {
        return unavailableResult(
          reference,
          resolution.unavailable,
          translationId || null,
          translationText || null,
        );
      }
      if (resolution.candidates) {
        return ambiguousResult(reference, resolution.candidates, {
          translationId: translationId || null,
          translationText: translationText || null,
          message: resolution.message,
        });
      }
      const occurrence = resolution.occurrence;
      const entries = entriesForOccurrence(occurrence);
      if (occurrence.resolution_status === "source_gap") {
        const reason = occurrence.resolution_reason || "source_gap";
        const identifier = occurrence.strongs_number || occurrence.lemma || occurrence.surface_form;
        return unavailableResult(
          reference,
          "Original-language token was found, but no lexicon entry resolved for "
            + `${identifier} at ${occurrence.book} ${occurrence.chapter}:${occurrence.verse}: explicit source_gap (${reason}); `
            + `no verified lexical mapping is asserted for ${occurrence.surface_form}.`,
          translationId || null,
          translationText || null,
        );
      }
      if (!entries.length) {
        const identifier = occurrence.strongs_number || occurrence.lemma || occurrence.surface_form;
        let statusDetail = "";
        if (occurrence.resolution_status) {
          const reason = occurrence.resolution_reason ? ` (${occurrence.resolution_reason})` : "";
          statusDetail = ` Token status: ${occurrence.resolution_status}${reason}.`;
        }
        return unavailableResult(
          reference,
          "Original-language token was found, but no lexicon entry resolved for "
            + `${identifier} at ${occurrence.book} ${occurrence.chapter}:${occurrence.verse}.${statusDetail}`,
          translationId || null,
          translationText || null,
        );
      }
      const lexicalRange = uniqueStrings(entries.flatMap((entry) => entry.glosses || []));
      const homographs = dedupeLexEntries(
        occurrence.lemma
          ? entriesByLemma(occurrence.language, occurrence.lemma)
            .map(lexEntryObject)
            .filter((entry) => !entries.some(
              (primary) => primary.source === entry.source
                && primary.lemma === entry.lemma
                && (primary.strongs_number || null) === (entry.strongs_number || null),
            ))
          : [],
      );
      let sources = [];
      for (const entry of entries) {
        sources.push(sourceDict(entry.source, {
          license: entry.license,
          attribution: entry.attribution,
        }));
      }
      if (occurrence.source) sources.push(sourceDict(occurrence.source));
      sources = dedupeSourceDicts(sources);
      const strongsTarget = occurrence.strongs_number || firstEntryAttr(entries, "strongs_number");
      let depthLanguage = occurrence.language;
      if (entries.length && !entries.some((entry) => entry.language === occurrence.language)) {
        depthLanguage = entries[0].language || depthLanguage;
      }
      const morphologyExplanation = morphologyPayload(occurrence.language, occurrence.morphology_code);
      const expandedDepth = entryDepthPayload(
        depthLanguage,
        strongsTarget,
        occurrence.book,
        occurrence.chapter,
        occurrence.verse,
      );
      const contextual = expandedDepth.contextual_sense || {};
      // Merge depth/morphology/contextual sources.
      const extras = [];
      if (morphologyExplanation.source) {
        extras.push(sourceDict(morphologyExplanation.source, morphologyExplanation));
      }
      for (const item of expandedDepth.sources || []) {
        const provenance = item.provenance || {};
        extras.push(sourceDict(item.source, provenance));
      }
      for (const item of contextual.items || []) {
        extras.push(sourceDict(item.source, item));
      }
      sources = dedupeSourceDicts([...sources, ...extras]);
      const representative = [];
      if (occurrence.strongs_number) {
        const matched = [];
        for (let i = 0; i < tokenCount; i += 1) {
          if (
            (languages[Number(tokenTable.lang[i])] || "") === occurrence.language
            && nullable(tokenTable.strongs[i]) === occurrence.strongs_number
          ) {
            matched.push(i);
          }
        }
        matched.sort((a, b) => String(books[Number(tokenTable.book[a])] || "").localeCompare(
          String(books[Number(tokenTable.book[b])] || ""),
        )
          || Number(tokenTable.chapter[a]) - Number(tokenTable.chapter[b])
          || Number(tokenTable.verse[a]) - Number(tokenTable.verse[b])
          || Number(tokenTable.position[a]) - Number(tokenTable.position[b]));
        for (const i of matched.slice(0, 5)) {
          const token = tokenRecord(i);
          representative.push(wordStudyOccurrenceFromToken(token));
        }
      }
      if (!representative.length) {
        let normalizedLemma = "";
        try {
          normalizedLemma = normalizeScriptForm(occurrence.lemma, occurrence.language);
        } catch (_error) {
          normalizedLemma = "";
        }
        const matched = [];
        for (let i = 0; i < tokenCount; i += 1) {
          if ((languages[Number(tokenTable.lang[i])] || "") !== occurrence.language) continue;
          let tokenNorm = "";
          try {
            tokenNorm = normalizeScriptForm(s( tokenTable.lemma[i]), occurrence.language);
          } catch (_error) {
            tokenNorm = "";
          }
          if (tokenNorm && tokenNorm === normalizedLemma) matched.push(i);
        }
        matched.sort((a, b) => String(books[Number(tokenTable.book[a])] || "").localeCompare(
          String(books[Number(tokenTable.book[b])] || ""),
        )
          || Number(tokenTable.chapter[a]) - Number(tokenTable.chapter[b])
          || Number(tokenTable.verse[a]) - Number(tokenTable.verse[b])
          || Number(tokenTable.position[a]) - Number(tokenTable.position[b]));
        for (const i of matched.slice(0, 5)) representative.push(wordStudyOccurrenceFromToken(tokenRecord(i)));
      }
      const prompt = promptContext({
        reference,
        occurrence,
        lexicalRange,
        sources,
      });
      const contextualInformation = [
        `Resolved by deterministic lexical token at ${occurrence.book} ${occurrence.chapter}:${occurrence.verse}`
          + (occurrence.position ? `, position ${occurrence.position}.` : "."),
        "Meaning in this passage should be explained from the retrieved lexical and morphological data plus the immediate context.",
      ];
      const contextualStatus = String(contextual.status || "");
      if (contextualStatus === "attested" || contextualStatus === "multiple_attested") {
        contextualInformation.push(
          `Accepted source citations attach ${(contextual.items || []).length} sense option(s) to ${occurrence.book} ${occurrence.chapter}:${occurrence.verse}; see contextual_sense.`,
        );
      } else if (contextualStatus === "not_attested") {
        contextualInformation.push(
          "No imported scholarly source cites this reference for a specific sense; no contextual sense is asserted.",
        );
      }
      return {
        reference,
        status: "complete",
        translation_id: translationId || null,
        translation_text: translationText || null,
        language: occurrence.language,
        surface_form: occurrence.surface_form,
        lemma: occurrence.lemma,
        strongs_number: strongsTarget || null,
        transliteration: occurrence.transliteration || firstEntryAttr(entries, "transliteration"),
        morphology: occurrence.morphology || {},
        morphology_code: occurrence.morphology_code,
        morphology_explanation: morphologyExplanation,
        expanded_depth: expandedDepth,
        contextual_sense: contextual,
        source_lemma: occurrence.source_lemma || occurrence.lemma,
        dictionary_lemma: occurrence.dictionary_lemma,
        lemma_compatibility: occurrence.lemma_compatibility,
        lexical_range: lexicalRange,
        lexical_entries: entries,
        homograph_entries: homographs,
        representative_occurrences: representative,
        sources,
        contextual_information: contextualInformation,
        ambiguities: [],
        message: null,
        guardrails: WORD_STUDY_GUARDRAILS.slice(),
        prompt_context: prompt,
        confidence: 0.94,
      };
    }

    function wordStudyAction(passage = {}, query = "") {
      const study = buildWordStudy(passage, query);
      const status = study.status === "complete"
        ? "complete"
        : study.status === "ambiguous"
          ? "partial"
          : "unavailable";
      const reference = study.reference || "selected passage";
      return {
        action: "word_study",
        status,
        source: "deterministic",
        title: "Word Study",
        sections: [],
        references: [reference].filter(Boolean),
        confidence: study.confidence || 0,
        missing_fields: study.status === "complete" ? [] : [`word_study_${study.status}`],
        agent_fallback_allowed: false,
        metadata: {
          word_study: study,
          word_study_prompt_context: study.prompt_context || "",
          offline: true,
        },
        presentation: null,
        evidence_packet: null,
        fact_packet: {
          metadata: {
            word_study_prompt_context: study.prompt_context || "",
          },
        },
      };
    }

    function options() {
      return {
        languages: LANGUAGE_FILTERS.map((value) => ({
          value,
          label: value === "all"
            ? "All languages"
            : LANGUAGE_LABELS[value] || value.charAt(0).toUpperCase() + value.slice(1),
        })),
        books: books.slice(),
      };
    }

    return {
      packVersion: payload.pack_version || null,
      datasetLogicalSha256: payload.dataset_logical_sha256 || null,
      counts: payload.counts || {},
      search,
      entryDetail,
      concordance,
      verseTokens,
      options,
      buildWordStudy,
      wordStudyAction,
      getEntryById: (id) => entriesByPk.get(Number(id)) || null,
      sourceMetadata,
    };
  }

  return {
    PACK_FORMAT_VERSION,
    PACK_ID,
    LexiconOfflineError,
    normalizeScriptForm,
    normalizeLemmaIdentity,
    normalizeTransliteration,
    transliterationAliases,
    normalizeStrongsNumber,
    normalizeBookAliases: Object.freeze({ ...BOOK_ALIASES }),
    createEngine,
  };
});
