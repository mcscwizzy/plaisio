/* Deterministic Lexicon workspace: search, entry detail, and concordance. */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFLexiconWorkspace = Object.freeze(api);
  }
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => api.init(), {once: true});
    } else {
      api.init();
    }
  }
})(typeof window !== "undefined" ? window : globalThis, function (global) {
  "use strict";

  const OLD_TESTAMENT_BOOKS = [
    "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua",
    "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings",
    "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job",
    "Psalms", "Proverbs", "Ecclesiastes", "Song of Songs", "Isaiah",
    "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel",
    "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah",
    "Haggai", "Zechariah", "Malachi",
  ];
  const NEW_TESTAMENT_BOOKS = [
    "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians",
    "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians",
    "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus",
    "Philemon", "Hebrews", "James", "1 Peter", "2 Peter", "1 John",
    "2 John", "3 John", "Jude", "Revelation",
  ];
  const LANGUAGE_LABELS = {hebrew: "Hebrew", aramaic: "Aramaic", greek: "Greek"};
  const MATCHED_ON_LABELS = {
    strongs: "Strong's number",
    lemma: "lemma",
    lemma_exact: "lemma",
    transliteration: "transliteration",
    word_form: "attested word form",
    entry: "entry",
    none: "no match",
  };
  const FIELD_LABELS = {
    part_of_speech: "Part of speech",
    root: "Root",
    morphology: "Entry-level morphology",
    semantic_domain: "Semantic domain",
    pronunciation: "Pronunciation",
    usage_notes: "Usage notes",
    definition: "Source definition",
  };
  // Verified labels from the pinned Open Scriptures HebrewLexicon
  // PartsOfSpeech.xml (revision 21c9add13bc727d3a951361778e97e3ff7afd1ce).
  // Unknown codes stay as supplied by the source.
  const PART_OF_SPEECH_LABELS = Object.freeze({
    "a": "Adjective",
    "a-f": "Adjective Feminine",
    "a-gent": "Gentilic Adjective",
    "a-m": "Adjective Masculine",
    "adv": "Adverb",
    "arbor": "Arbor",
    "comm": "Common",
    "conj": "Conjunction",
    "cstr": "Construct",
    "d": "Demonstrative Pronoun",
    "da": "Definite Article",
    "deae": "Deity",
    "dei": "Deity",
    "denom": "Denominative",
    "div": "Divine",
    "dp": "Demonstrative Particle",
    "du": "Dual",
    "enclitic part": "Enclitic Particle",
    "epith": "Epithet",
    "fl": "Flumen",
    "flum": "Flumen",
    "font": "Fountain",
    "indef": "Indefinite",
    "inj": "Interjection",
    "i": "Interrogative Pronoun",
    "mens": "Month",
    "mont": "Mountain",
    "np": "Negative Particle",
    "n": "Noun",
    "n-f": "Noun Feminine",
    "n-m": "Noun Masculine",
    "n-m-loc": "Noun Masculine Location",
    "n-pr": "Proper Name",
    "n-pr-f": "Proper Name Feminine",
    "n-pr-loc": "Proper Name Location",
    "n-pr-m": "Proper Name Masculine",
    "p": "Personal Pronoun",
    "pr": "Proper",
    "prep": "Preposition",
    "pron": "Pronoun",
    "prt": "Particle",
    "pt": "Participle",
    "putei": "Well",
    "r": "Relative Pronoun",
    "rpt": "Relative Particle",
    "rup": "Cliff",
    "sg": "Singular",
    "terr": "Territory",
    "trib": "Tribe",
    "urb": "City",
    "v": "Verb",
    "x": "Indefinite Pronoun",
  });
  const MORPHOLOGY_KEYS = [
    "part_of_speech", "stem", "conjugation", "tense", "voice", "mood",
    "person", "gender", "number", "case", "state", "noun_type", "language_marker",
  ];
  const SEARCH_PAGE_SIZE = 20;
  const CONCORDANCE_PAGE_SIZE = 25;

  const state = {
    lastQuery: "",
    lastLanguage: "all",
    lastSearchPage: 1,
    lastSearchResult: null,
    lastEntry: null,
    lastEntryRecord: null,
    lastConcordanceQuery: null,
    lastConcordanceResult: null,
    searchSequence: 0,
    entrySequence: 0,
    concordanceSequence: 0,
    searchAbort: null,
    entryAbort: null,
    concordanceAbort: null,
    bound: false,
  };

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function languageLabel(language) {
    const normalized = String(language || "").toLowerCase();
    return LANGUAGE_LABELS[normalized] || (normalized ? normalized.charAt(0).toUpperCase() + normalized.slice(1) : "");
  }

  function languageAttributes(language) {
    const normalized = String(language || "").toLowerCase();
    if (normalized === "hebrew" || normalized === "aramaic") {
      return ' lang="he" dir="rtl"';
    }
    if (normalized === "greek") {
      return ' lang="el" dir="ltr"';
    }
    return "";
  }

  function originalText(value, language, className = "original-language-text") {
    return `<span class="${className}"${languageAttributes(language)}>${escapeHtml(value || "")}</span>`;
  }

  function partOfSpeechLabel(value) {
    const raw = String(value == null ? "" : value).trim();
    if (!raw) return "";
    const whole = PART_OF_SPEECH_LABELS[raw.toLowerCase()];
    if (whole) return whole;
    return raw
      .split(/\s+/u)
      .filter(Boolean)
      .map((token) => PART_OF_SPEECH_LABELS[token.toLowerCase()] || token)
      .join(", ");
  }

  function morphologyText(morphology, code) {
    const data = morphology && typeof morphology === "object" ? morphology : {};
    const parts = MORPHOLOGY_KEYS
      .map((key) => data[key])
      .filter((value) => value !== null && value !== undefined && String(value).trim())
      .map((value) => String(value).replaceAll("_", " "));
    const suffixes = Array.isArray(data.suffixes) ? data.suffixes : [];
    const suffixParts = suffixes
      .map((suffix) => {
        if (!suffix || typeof suffix !== "object") return "";
        const bits = [
          suffix.person, suffix.gender, suffix.number, suffix.part_of_speech,
          suffix.conjugation, suffix.particle_type, suffix.suffix_type,
        ]
          .filter(Boolean)
          .map((value) => String(value).replaceAll("_", " "));
        return bits.length ? `suffix: ${bits.join(" ")}` : "";
      })
      .filter(Boolean);
    const combined = parts.concat(suffixParts);
    if (combined.length) {
      return combined.join(", ");
    }
    return String(code || "").trim();
  }

  function resolutionStatusLabel(status, reason) {
    const normalized = String(status || "").toLowerCase();
    if (normalized === "resolved") return "Verified lexical identity";
    if (normalized === "prefix_or_particle") return "Prefix or particle (no Strong's entry)";
    if (normalized === "source_gap") {
      return `Source gap — unresolved${reason ? ` (${String(reason).replaceAll("_", " ")})` : ""}`;
    }
    if (!normalized) return "Unresolved";
    return String(status).replaceAll("_", " ");
  }

  function navigationStatusLabel(navigation) {
    const nav = navigation && typeof navigation === "object" ? navigation : {};
    const primary = nav.primary_english_reference;
    switch (String(nav.status || "")) {
      case "mapped":
        return primary ? `Maps to ${primary.reference}` : "Maps to an English reference";
      case "merged":
        return primary ? `Merged into ${primary.reference}` : "Merged English mapping";
      case "split":
        return "Split mapping — choose manually";
      case "partial":
        return "Partial mapping — choose manually";
      case "ambiguous":
        return "Ambiguous mapping — choose manually";
      case "no_equivalent":
        return "No English equivalent";
      case "token_only":
        return "Token-only reference";
      case "edition_gap":
        return "Edition coverage gap";
      case "unmapped":
        return "No verified mapping";
      default:
        return "Mapping unknown";
    }
  }

  function isRejectedClassification(row) {
    const classification = String(row?.classification || "");
    return /incompatible|unclassified/.test(classification);
  }

  function booksForTestament(testament) {
    const normalized = String(testament || "all").toLowerCase();
    if (normalized === "old") return OLD_TESTAMENT_BOOKS.slice();
    if (normalized === "new") return NEW_TESTAMENT_BOOKS.slice();
    return OLD_TESTAMENT_BOOKS.concat(NEW_TESTAMENT_BOOKS);
  }

  function resolveUrl(url) {
    if (global?.BHFApi && typeof global.BHFApi.resolveUrl === "function") {
      return global.BHFApi.resolveUrl(url);
    }
    if (global?.BHFBackendRouting && typeof global.BHFBackendRouting.resolveUrl === "function") {
      return global.BHFBackendRouting.resolveUrl(url, global.BHFRuntimeConfig || {});
    }
    return url;
  }

  function isOffline() {
    return typeof navigator !== "undefined" && navigator.onLine === false;
  }

  async function fetchJson(url, signal) {
    const offlineMode = isOffline();
    const offlinePack = global?.BHFLexiconOfflinePack;
    const canUseOfflinePack = Boolean(
      offlinePack && typeof offlinePack.handleRequest === "function"
    );
    if (offlineMode && canUseOfflinePack) {
      const offlineResult = await offlinePack.handleRequest(url, {
        method: "GET",
        headers: {Accept: "application/json"},
        signal,
      });
      if (offlineResult !== undefined) return offlineResult;
    }
    try {
      const response = await fetch(resolveUrl(url), {
        method: "GET",
        headers: {Accept: "application/json"},
        signal,
      });
      let data = null;
      try {
        data = await response.json();
      } catch (_error) {
        const error = new Error("The lexical service returned an invalid response.");
        error.status = response.status;
        throw error;
      }
      if (!response.ok) {
        const error = new Error(data?.error || "The lexical request failed.");
        error.status = response.status;
        error.code = data?.code || "";
        throw error;
      }
      return data;
    } catch (error) {
      if (error?.name !== "AbortError" && canUseOfflinePack) {
        const offlineResult = await offlinePack.handleRequest(url, {
          method: "GET",
          headers: {Accept: "application/json"},
          signal,
        });
        if (offlineResult !== undefined) return offlineResult;
      }
      throw error;
    }
  }

  function panelRoot() {
    if (typeof document === "undefined") return null;
    return document.querySelector("[data-lexicon-workspace-root]");
  }

  function elements() {
    const panel = typeof document === "undefined" ? null : document.querySelector("[data-lexicon-panel]");
    if (!panel) return null;
    return {
      panel,
      form: panel.querySelector("[data-lexicon-search-form]"),
      input: panel.querySelector("[data-lexicon-search-input]"),
      language: panel.querySelector("[data-lexicon-language-filter]"),
      clear: panel.querySelector("[data-lexicon-search-clear]"),
      status: panel.querySelector("[data-lexicon-status]"),
      error: panel.querySelector("[data-lexicon-error]"),
      resultsRegion: panel.querySelector("[data-lexicon-results-region]"),
      results: panel.querySelector("[data-lexicon-results]"),
      resultsSummary: panel.querySelector("[data-lexicon-results-summary]"),
      resultsPagination: panel.querySelector("[data-lexicon-results-pagination]"),
      resultsPrev: panel.querySelector("[data-lexicon-results-prev]"),
      resultsNext: panel.querySelector("[data-lexicon-results-next]"),
      resultsPageStatus: panel.querySelector("[data-lexicon-results-page-status]"),
      resultsHeading: panel.querySelector("[data-lexicon-results-heading]"),
      entryRegion: panel.querySelector("[data-lexicon-entry-region]"),
      entryHeading: panel.querySelector("[data-lexicon-entry-heading]"),
      entryDetail: panel.querySelector("[data-lexicon-entry-detail]"),
      backToResults: panel.querySelector("[data-lexicon-back-to-results]"),
      concordanceRegion: panel.querySelector("[data-lexicon-concordance-region]"),
      concordanceHeading: panel.querySelector("[data-lexicon-concordance-heading]"),
      concordanceSummary: panel.querySelector("[data-lexicon-concordance-summary]"),
      concordanceTestament: panel.querySelector("[data-lexicon-concordance-testament]"),
      concordanceBook: panel.querySelector("[data-lexicon-concordance-book]"),
      concordanceList: panel.querySelector("[data-lexicon-concordance-list]"),
      concordancePagination: panel.querySelector("[data-lexicon-concordance-pagination]"),
      concordancePrev: panel.querySelector("[data-lexicon-concordance-prev]"),
      concordanceNext: panel.querySelector("[data-lexicon-concordance-next]"),
      concordancePageStatus: panel.querySelector("[data-lexicon-concordance-page-status]"),
      notice: panel.querySelector("[data-lexicon-navigation-notice]"),
      backToEntry: panel.querySelector("[data-lexicon-back-to-entry]"),
    };
  }

  function setStatus(ui, message, stateName = "") {
    if (!ui?.status) return;
    ui.status.textContent = message || "";
    ui.status.dataset.state = stateName;
  }

  function showError(ui, message) {
    if (!ui?.error) return;
    ui.error.hidden = !message;
    ui.error.textContent = message || "";
    ui.error.setAttribute("role", "alert");
  }

  function setBusy(ui, busy) {
    if (!ui?.panel) return;
    ui.panel.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function hideRegions(ui, keep = null) {
    if (!ui) return;
    if (keep !== "results" && ui.resultsRegion) ui.resultsRegion.hidden = true;
    if (keep !== "entry" && ui.entryRegion) ui.entryRegion.hidden = true;
    if (keep !== "concordance" && ui.concordanceRegion) ui.concordanceRegion.hidden = true;
  }

  function focusElement(element) {
    if (!element || typeof element.focus !== "function") return;
    try {
      element.focus({preventScroll: true});
    } catch (_error) {
      element.focus();
    }
  }

  function scrollPanelTo(element) {
    if (element && typeof element.scrollIntoView === "function") {
      try {
        element.scrollIntoView({block: "start", behavior: "auto"});
      } catch (_error) {
        /* ignore scroll support differences */
      }
    }
  }

  function showWorkspace() {
    if (typeof document === "undefined") return false;
    const root = panelRoot();
    if (root) root.hidden = false;
    const output = document.querySelector("[data-lexicon-study-output]");
    if (output) output.hidden = true;
    return Boolean(root);
  }

  function focusSearch() {
    showWorkspace();
    const ui = elements();
    if (ui?.input) {
      focusElement(ui.input);
    }
    return true;
  }

  function init() {
    if (state.bound) return;
    const ui = elements();
    if (!ui || !ui.panel) return;
    state.bound = true;
    populateBookOptions(ui, "all", "");
    ui.form?.addEventListener("submit", (event) => {
      event.preventDefault();
      void submitSearch();
    });
    ui.clear?.addEventListener("click", () => {
      clearSearch();
    });
    ui.resultsPrev?.addEventListener("click", () => {
      if (state.lastSearchResult?.has_previous) {
        void loadSearchPage(state.lastSearchPage - 1);
      }
    });
    ui.resultsNext?.addEventListener("click", () => {
      if (state.lastSearchResult?.has_next) {
        void loadSearchPage(state.lastSearchPage + 1);
      }
    });
    ui.concordancePrev?.addEventListener("click", () => {
      if (state.lastConcordanceResult?.has_previous) {
        void loadConcordancePage(state.lastConcordanceResult.page - 1, {focusHeading: true});
      }
    });
    ui.concordanceNext?.addEventListener("click", () => {
      if (state.lastConcordanceResult?.has_next) {
        void loadConcordancePage(state.lastConcordanceResult.page + 1, {focusHeading: true});
      }
    });
    ui.backToResults?.addEventListener("click", () => {
      if (!ui.resultsRegion) return;
      hideRegions(ui, "results");
      ui.resultsRegion.hidden = false;
      focusElement(ui.resultsHeading);
    });
    ui.backToEntry?.addEventListener("click", () => {
      if (!state.lastEntry) {
        if (ui.resultsRegion && state.lastSearchResult) {
          hideRegions(ui, "results");
          ui.resultsRegion.hidden = false;
          focusElement(ui.resultsHeading);
        }
        return;
      }
      hideRegions(ui, "entry");
      if (ui.entryRegion) ui.entryRegion.hidden = false;
      focusElement(ui.entryHeading);
    });
    ui.concordanceTestament?.addEventListener("change", () => {
      if (!state.lastConcordanceQuery) return;
      const testament = ui.concordanceTestament.value || "all";
      const currentBook = ui.concordanceBook?.value || "";
      const allowed = booksForTestament(testament);
      const nextBook = currentBook && allowed.includes(currentBook) ? currentBook : "";
      populateBookOptions(ui, testament, nextBook);
      void openConcordance({
        ...state.lastConcordanceQuery,
        testament,
        book: nextBook,
        page: 1,
      }, {focusHeading: false});
    });
    ui.concordanceBook?.addEventListener("change", () => {
      if (!state.lastConcordanceQuery) return;
      void openConcordance({
        ...state.lastConcordanceQuery,
        testament: ui.concordanceTestament?.value || "all",
        book: ui.concordanceBook.value || "",
        page: 1,
      }, {focusHeading: false});
    });
    ui.panel.addEventListener("click", handlePanelClick);
  }

  function populateBookOptions(ui, testament, selectedBook) {
    const select = ui?.concordanceBook;
    if (!select) return;
    const books = booksForTestament(testament);
    select.replaceChildren();
    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "All books";
    select.appendChild(allOption);
    books.forEach((book) => {
      const option = document.createElement("option");
      option.value = book;
      option.textContent = book;
      select.appendChild(option);
    });
    select.value = selectedBook && books.includes(selectedBook) ? selectedBook : "";
  }

  function handlePanelClick(event) {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const openEntryButton = target.closest("[data-lexicon-open-entry]");
    if (openEntryButton) {
      event.preventDefault();
      void openEntry({
        entryId: openEntryButton.dataset.lexiconEntryId || "",
        language: openEntryButton.dataset.lexiconLanguage || "",
        strongs: openEntryButton.dataset.lexiconStrongs || "",
        book: openEntryButton.dataset.lexiconBook || "",
        chapter: openEntryButton.dataset.lexiconChapter || "",
        verse: openEntryButton.dataset.lexiconVerse || "",
      }, {focusHeading: true});
      return;
    }
    const openConcordanceButton = target.closest("[data-lexicon-open-concordance]");
    if (openConcordanceButton) {
      event.preventDefault();
      void openConcordance({
        language: openConcordanceButton.dataset.lexiconLanguage || "",
        strongs: openConcordanceButton.dataset.lexiconStrongs || "",
        page: 1,
        testament: "all",
        book: "",
      }, {focusHeading: true});
      return;
    }
    const occurrenceButton = target.closest("[data-lexicon-occurrence-index]");
    if (occurrenceButton) {
      event.preventDefault();
      const index = Number(occurrenceButton.dataset.lexiconOccurrenceIndex);
      const occurrence = state.lastConcordanceResult?.occurrences?.[index];
      if (occurrence) {
        handleOccurrenceClick(occurrence);
      }
    }
  }

  function clearSearch() {
    const ui = elements();
    if (!ui) return;
    if (state.searchAbort) {
      state.searchAbort.abort();
      state.searchAbort = null;
    }
    state.searchSequence += 1;
    state.lastQuery = "";
    state.lastLanguage = "all";
    state.lastSearchResult = null;
    state.lastEntry = null;
    state.lastEntryRecord = null;
    state.lastConcordanceQuery = null;
    state.lastConcordanceResult = null;
    if (ui.input) ui.input.value = "";
    if (ui.language) ui.language.value = "all";
    hideRegions(ui);
    if (ui.results) ui.results.innerHTML = "";
    if (ui.entryDetail) ui.entryDetail.innerHTML = "";
    if (ui.concordanceList) ui.concordanceList.innerHTML = "";
    if (ui.notice) ui.notice.hidden = true;
    showError(ui, "");
    setStatus(ui, "");
    setBusy(ui, false);
    focusElement(ui.input);
  }

  async function submitSearch() {
    const ui = elements();
    if (!ui) return;
    const query = String(ui.input?.value || "").trim();
    const language = String(ui.language?.value || "all").toLowerCase();
    if (!query) {
      showError(ui, "Enter a Strong's number, lemma, transliteration, or attested word form.");
      setStatus(ui, "");
      focusElement(ui.input);
      return;
    }
    state.lastQuery = query;
    state.lastLanguage = language;
    await loadSearchPage(1, {focusHeading: true});
  }

  async function loadSearchPage(page, options = {}) {
    const ui = elements();
    if (!ui || !state.lastQuery) return;
    const sequence = ++state.searchSequence;
    if (state.searchAbort) state.searchAbort.abort();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    state.searchAbort = controller;
    showError(ui, "");
    hideRegions(ui);
    if (ui.resultsRegion) ui.resultsRegion.hidden = false;
    if (ui.results) {
      ui.results.innerHTML = `<p class="empty lexicon-loading">Searching the lexicon...</p>`;
    }
    if (ui.resultsSummary) ui.resultsSummary.textContent = "";
    if (ui.resultsPagination) ui.resultsPagination.hidden = true;
    setStatus(ui, "Searching the lexicon...", "loading");
    setBusy(ui, true);
    try {
      const params = new URLSearchParams({
        q: state.lastQuery,
        language: state.lastLanguage || "all",
        page: String(page || 1),
        page_size: String(SEARCH_PAGE_SIZE),
      });
      const data = await fetchJson(`/api/lexicon/search?${params.toString()}`, controller?.signal);
      if (sequence !== state.searchSequence) return;
      state.lastSearchPage = Number(data.page || page || 1);
      state.lastSearchResult = data;
      renderSearchResult(ui, data, {focusHeading: options.focusHeading === true});
    } catch (error) {
      if (error?.name === "AbortError" || sequence !== state.searchSequence) return;
      if (ui.results) ui.results.innerHTML = "";
      const message = lexicalErrorMessage(error, "Could not search the lexicon.");
      showError(ui, message);
      setStatus(ui, isOffline() ? "Offline — lexical resources are unavailable." : "Lexicon search unavailable.");
      setBusy(ui, false);
    } finally {
      if (state.searchAbort === controller) state.searchAbort = null;
      if (sequence === state.searchSequence) {
        setBusy(ui, false);
      }
    }
  }

  function lexicalErrorMessage(error, fallback) {
    const message = String(error?.message || fallback);
    if (error?.code === "offline_pack_not_installed" || error?.code === "corrupted_pack") {
      return message;
    }
    if (error?.code === "lexical_unavailable" || error?.status === 503) {
      return "Lexical data is unavailable right now. The lexical database has not been built or packaged.";
    }
    if (isOffline() || /failed to fetch|networkerror|load failed/i.test(message)) {
      return "Lexical resources are not available offline. Install the optional offline lexicon in Settings > Install & offline data, or connect to the internet and try again.";
    }
    return message || fallback;
  }

  function renderSearchResult(ui, data, options = {}) {
    const results = Array.isArray(data.results) ? data.results : [];
    const query = String(data.query || "");
    const total = Number(data.total || 0);
    if (ui.resultsSummary) {
      const matchLabel = MATCHED_ON_LABELS[data.matched_on] || "lexical data";
      ui.resultsSummary.textContent = total
        ? `${total} ${total === 1 ? "entry" : "entries"} for “${query}”, matched by ${matchLabel}.`
        : `No entries found for “${query}”.`;
    }
    if (!results.length) {
      if (ui.results) {
        ui.results.innerHTML = `
          <p class="empty lexicon-empty" role="status">
            No lexical entries matched “${escapeHtml(query)}”. Try a Strong's number such as H2617 or G3056,
            a Hebrew, Aramaic, or Greek lemma, a transliteration such as hesed or logos, or an attested word form.
          </p>
        `;
      }
      if (ui.resultsPagination) ui.resultsPagination.hidden = true;
      setStatus(ui, "No results found.");
      setBusy(ui, false);
      if (options.focusHeading) focusElement(ui.resultsHeading);
      return;
    }
    if (ui.results) {
      ui.results.innerHTML = results.map((entry) => renderSearchEntryCard(entry)).join("");
    }
    const totalPages = Math.max(1, Number(data.total_pages || 1));
    const page = Number(data.page || 1);
    if (ui.resultsPagination) {
      ui.resultsPagination.hidden = totalPages <= 1;
    }
    if (ui.resultsPrev) ui.resultsPrev.disabled = !data.has_previous;
    if (ui.resultsNext) ui.resultsNext.disabled = !data.has_next;
    if (ui.resultsPageStatus) {
      ui.resultsPageStatus.textContent = `Page ${page} of ${totalPages}`;
    }
    setStatus(ui, `Showing ${results.length} of ${total} ${total === 1 ? "entry" : "entries"}.`);
    setBusy(ui, false);
    if (options.focusHeading) {
      focusElement(ui.resultsHeading);
    }
  }

  function renderSearchEntryCard(entry) {
    const language = entry.language || "";
    const strongs = entry.strongs_number || "";
    const definition = entry.short_definition || entry.definition || "";
    const posLabel = partOfSpeechLabel(entry.part_of_speech);
    const parts = [];
    if (posLabel) parts.push(posLabel);
    if (entry.occurrence_count !== undefined && entry.occurrence_count !== null) {
      parts.push(`${entry.occurrence_count} ${Number(entry.occurrence_count) === 1 ? "occurrence" : "occurrences"}`);
    }
    const matchedForms = Array.isArray(entry.matched_forms) ? entry.matched_forms : [];
    const sourceLabel = [entry.source, entry.license].filter(Boolean).join(" · ");
    const entryId = entry.id !== undefined && entry.id !== null ? String(entry.id) : "";
    const depthBadge = entry.expanded_depth_available === false
      ? `<span class="lexicon-chip lexicon-chip-warning" data-depth-status="strongs_gloss_only">Strong's gloss only</span>`
      : entry.expanded_depth_available === true
        ? `<span class="lexicon-chip lexicon-chip-depth" data-depth-status="expanded">Expanded senses</span>`
        : "";
    return `
      <article class="lexicon-result-card" data-lexicon-result data-lexicon-entry-id="${escapeHtml(entryId)}" data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}">
        <div class="lexicon-result-main">
          <p class="lexicon-result-kicker">${escapeHtml(languageLabel(language))}${strongs ? ` · ${escapeHtml(strongs)}` : ""}</p>
          <h4 class="lexicon-result-lemma">
            ${originalText(entry.lemma || "", language, "lexicon-lemma-text")}
            ${entry.transliteration ? `<span class="lexicon-transliteration">${escapeHtml(entry.transliteration)}</span>` : ""}
          </h4>
          <p class="lexicon-result-definition">${definition ? escapeHtml(definition) : "No source definition is available for this entry."}</p>
          ${depthBadge ? `<p class="lexicon-result-depth">${depthBadge}</p>` : ""}
          ${matchedForms.length ? `<p class="lexicon-matched-forms">Matched forms: ${matchedForms.map((form) => originalText(form, language, "lexicon-inline-word")).join(", ")}</p>` : ""}
          ${parts.length ? `<dl class="lexicon-result-meta">${entry.part_of_speech ? `<div><dt>Part of speech</dt><dd${posLabel ? ` title="Source code: ${escapeHtml(entry.part_of_speech)}"` : ""}>${escapeHtml(posLabel || entry.part_of_speech)}</dd></div>` : ""}${entry.occurrence_count !== undefined && entry.occurrence_count !== null ? `<div><dt>Occurrences</dt><dd>${Number(entry.occurrence_count)}</dd></div>` : ""}</dl>` : ""}
          ${sourceLabel ? `<p class="lexicon-result-source">Source: ${escapeHtml(sourceLabel)}${entry.attribution ? ` · ${escapeHtml(entry.attribution)}` : ""}</p>` : ""}
        </div>
        <div class="lexicon-result-actions">
          <button type="button" data-lexicon-open-entry data-lexicon-entry-id="${escapeHtml(entryId)}" data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="lexicon-open-entry">Open entry</button>
          ${strongs ? `<button type="button" class="secondary" data-lexicon-open-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="lexicon-open-concordance">Concordance</button>` : ""}
        </div>
      </article>
    `;
  }

  async function openEntry({entryId, language, strongs, book, chapter, verse} = {}, options = {}) {
    const ui = elements();
    if (!ui) return;
    const sequence = ++state.entrySequence;
    if (state.entryAbort) state.entryAbort.abort();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    state.entryAbort = controller;
    showError(ui, "");
    hideRegions(ui, "entry");
    if (ui.entryRegion) ui.entryRegion.hidden = false;
    if (ui.entryDetail) ui.entryDetail.innerHTML = `<p class="empty lexicon-loading">Loading dictionary entry...</p>`;
    setStatus(ui, "Loading dictionary entry...", "loading");
    setBusy(ui, true);
    try {
      let url;
      const referenceParams = new URLSearchParams();
      if (book && chapter && verse) {
        referenceParams.set("book", book);
        referenceParams.set("chapter", String(chapter));
        referenceParams.set("verse", String(verse));
      }
      if (entryId) {
        const suffix = referenceParams.toString();
        url = `/api/lexicon/entries/${encodeURIComponent(entryId)}${suffix ? `?${suffix}` : ""}`;
      } else {
        const params = new URLSearchParams({language: language || "", strongs: strongs || ""});
        referenceParams.forEach((value, key) => params.set(key, value));
        url = `/api/lexicon/entry?${params.toString()}`;
      }
      const data = await fetchJson(url, controller?.signal);
      if (sequence !== state.entrySequence) return;
      state.lastEntry = data;
      state.lastEntryRecord = data.entry || {};
      renderEntryDetail(ui, data);
      if (options.focusHeading) {
        scrollPanelTo(ui.entryRegion);
        focusElement(ui.entryHeading);
      }
    } catch (error) {
      if (error?.name === "AbortError" || sequence !== state.entrySequence) return;
      if (ui.entryDetail) ui.entryDetail.innerHTML = "";
      showError(ui, lexicalErrorMessage(error, "Could not load the dictionary entry."));
      setStatus(ui, isOffline() ? "Offline — lexical resources are unavailable." : "Dictionary entry unavailable.");
      setBusy(ui, false);
    } finally {
      if (state.entryAbort === controller) state.entryAbort = null;
      if (sequence === state.entrySequence) setBusy(ui, false);
    }
  }

  function renderContextualSenseSection(contextual) {
    if (!contextual || typeof contextual !== "object" || contextual.status === "no_reference") {
      return "";
    }
    const reference = contextual.reference && contextual.reference.reference
      ? contextual.reference.reference
      : "this reference";
    const items = Array.isArray(contextual.items) ? contextual.items : [];
    const status = String(contextual.status || "");
    const heading = `Contextual sense for ${reference}`;
    let body = "";
    if (items.length) {
      const kicker = status === "multiple_attested"
        ? "Multiple source-cited senses are possible here"
        : "Source-attested contextual sense";
      body += `<p class="lexicon-contextual-kicker" data-contextual-kicker="${escapeHtml(status)}">${escapeHtml(kicker)}</p>`;
      if (contextual.uncertainty_note) {
        body += `<p class="lexicon-contextual-warning" role="note" data-contextual-uncertainty>${escapeHtml(contextual.uncertainty_note)}</p>`;
      }
      body += `<ul class="lexicon-contextual-list">${items.map((item) => `
        <li class="lexicon-contextual-item" data-contextual-sense-source="${escapeHtml(item.source || "")}" data-contextual-sense-id="${escapeHtml(item.sense_id || "")}">
          <div class="lexicon-contextual-head">
            <span class="lexicon-chip">${escapeHtml(item.source_label || item.source || "Scholarly source")}</span>
            ${item.sense_number ? `<span class="lexicon-sense-number">Sense ${escapeHtml(item.sense_number)}</span>` : ""}
            ${item.label ? `<span class="lexicon-sense-label">${escapeHtml(item.label)}</span>` : ""}
          </div>
          <p class="lexicon-contextual-definition">${escapeHtml(item.definition || "")}</p>
          <p class="lexicon-contextual-citation">Source citation for ${escapeHtml(reference)}${item.source_reference ? ` (${escapeHtml(item.source_reference)})` : ""}.</p>
        </li>`).join("")}</ul>`;
      if (contextual.truncated) {
        body += `<p class="lexicon-note">Showing ${items.length} of ${Number(contextual.total || items.length)} source-cited sense options.</p>`;
      }
    } else {
      body += `<p class="lexicon-contextual-empty" role="status">No accepted scholarly source in the imported dataset cites ${escapeHtml(reference)} for a specific sense of this entry. No contextual sense is asserted; this does not mean the word has no meaning here.</p>`;
    }
    return `
      <section class="lexicon-entry-section lexicon-contextual-section" data-lexicon-contextual-sense data-contextual-status="${escapeHtml(status)}" aria-labelledby="lexicon-entry-contextual-heading">
        <h5 id="lexicon-entry-contextual-heading">${escapeHtml(heading)}</h5>
        ${body}
        ${contextual.note ? `<p class="lexicon-note">${escapeHtml(contextual.note)}</p>` : ""}
      </section>
    `;
  }

  function renderExpandedDepth(depth, language) {
    if (!depth || typeof depth !== "object") return "";
    const entries = Array.isArray(depth.expanded_entries) ? depth.expanded_entries : [];
    const semanticDomains = depth.semantic_domains || {};
    const domainItems = Array.isArray(semanticDomains.items) ? semanticDomains.items : [];
    const relations = depth.relations || {};
    const relationItems = Array.isArray(relations.items) ? relations.items : [];
    const relationGroups = relations.groups || {};
    const rootItems = Array.isArray(relationGroups.root) ? relationGroups.root : [];
    const relatedItems = Array.isArray(relationGroups.related_lemma) ? relationGroups.related_lemma : [];
    const otherItems = Array.isArray(relationGroups.other) ? relationGroups.other : [];
    const depthSources = Array.isArray(depth.sources) ? depth.sources : [];
    const guardrails = Array.isArray(depth.guardrails) ? depth.guardrails : [];
    if (depth.status === "strongs_gloss_only" || !entries.length) {
      return `
        <section class="lexicon-entry-section lexicon-depth-section" data-lexicon-expanded-depth data-depth-status="strongs_gloss_only">
          <h5>Expanded lexical data</h5>
          <p class="lexicon-gap-note lexicon-strongs-only" data-depth-status="strongs_gloss_only"><strong>Strong's gloss only.</strong> ${escapeHtml(depth.notice || "No expanded source senses are available for this entry.")}</p>
        </section>
      `;
    }
    const totalSenses = entries.reduce((sum, entry) => sum + Number(entry.senses_total || 0), 0);
    const sourceBlocks = entries.map((sourceEntry) => {
      const senses = Array.isArray(sourceEntry.senses) ? sourceEntry.senses : [];
      const provenance = sourceEntry.provenance || {};
      const lemmaLine = [
        sourceEntry.lemma ? originalText(sourceEntry.lemma, language, "lexicon-inline-word") : "",
        sourceEntry.transliteration ? escapeHtml(sourceEntry.transliteration) : "",
        sourceEntry.part_of_speech
          ? escapeHtml(partOfSpeechLabel(sourceEntry.part_of_speech) || sourceEntry.part_of_speech)
          : "",
      ].filter(Boolean).join(" · ");
      const senseList = senses.length
        ? `<ol class="lexicon-sense-list">${senses.map((sense) => {
            const citations = Array.isArray(sense.sample_citations) ? sense.sample_citations : [];
            return `
              <li class="lexicon-sense-item" data-sense-id="${escapeHtml(sense.id || "")}">
                ${sense.sense_number ? `<span class="lexicon-sense-number">${escapeHtml(sense.sense_number)}</span>` : ""}
                ${sense.label ? `<span class="lexicon-sense-label">${escapeHtml(sense.label)}</span>` : ""}
                <span class="lexicon-sense-definition">${escapeHtml(sense.definition || "")}</span>
                ${citations.length ? `<span class="lexicon-sense-citations">Source citations: ${citations.map((citation) => escapeHtml(citation.reference || "")).join(", ")}${citations.length >= 3 ? "…" : ""}</span>` : ""}
              </li>
            `;
          }).join("")}</ol>`
        : `<p class="lexicon-gap-note">No numbered senses are recorded for this source entry.</p>`;
      return `
        <article class="lexicon-depth-source" data-depth-source="${escapeHtml(sourceEntry.source || "")}" data-expanded-entry-id="${escapeHtml(sourceEntry.id || "")}">
          <header class="lexicon-depth-source-header">
            <h6>${escapeHtml(sourceEntry.source_label || sourceEntry.source || "Scholarly source")}${sourceEntry.short_gloss ? ` <span class="lexicon-depth-gloss">${escapeHtml(sourceEntry.short_gloss)}</span>` : ""}</h6>
            ${lemmaLine ? `<p class="lexicon-depth-source-meta">${lemmaLine}</p>` : ""}
            ${provenance.source_entry_id ? `<p class="lexicon-source-id">Source identifier: ${escapeHtml(provenance.source_entry_id)}</p>` : ""}
          </header>
          ${sourceEntry.definition ? (senses.length
            ? `<details class="lexicon-entry-definition-disclosure"><summary>Full source entry definition</summary><p class="lexicon-depth-definition">${escapeHtml(sourceEntry.definition)}</p></details>`
            : `<p class="lexicon-depth-definition">${escapeHtml(sourceEntry.definition)}</p>`) : ""}
          ${senseList}
          ${sourceEntry.senses_truncated ? `<p class="lexicon-note">Showing ${senses.length} of ${Number(sourceEntry.senses_total || senses.length)} senses from this source.</p>` : ""}
        </article>
      `;
    }).join("");
    const domainList = domainItems.length
      ? `<ul class="lexicon-domain-list">${domainItems.map((item) => `<li><strong>${escapeHtml(item.domain_code || "")}</strong> ${escapeHtml(item.domain_label || "")} <span class="lexicon-chip">${escapeHtml(item.source || "")}</span></li>`).join("")}</ul>`
      : "";
    const relationRow = (item) => {
      const relatedLanguage = item.related_language || language;
      const relatedLabel = item.related_lemma
        ? originalText(item.related_lemma, relatedLanguage, "lexicon-inline-word")
        : "";
      const relatedStrongs = item.related_strongs_number || "";
      const openButton = relatedStrongs
        ? `<button type="button" class="secondary lexicon-inline-action" data-lexicon-open-entry data-lexicon-language="${escapeHtml(relatedLanguage)}" data-lexicon-strongs="${escapeHtml(relatedStrongs)}">Open ${escapeHtml(relatedStrongs)}</button>`
        : "";
      return `<li data-relation-type="${escapeHtml(item.relation_type || "")}">
        ${relatedLabel || escapeHtml(item.related_source_entry_id || "")}
        ${relatedStrongs ? `<span class="lexicon-chip">${escapeHtml(relatedStrongs)}</span>` : ""}
        ${item.related_source_entry_id ? `<span class="lexicon-source-id">Source index: ${escapeHtml(item.related_source_entry_id)}</span>` : ""}
        <span class="lexicon-chip">${escapeHtml(item.source || "")}</span>
        ${openButton}
      </li>`;
    };
    const relationGroupsHtml = [
      rootItems.length ? `<h6>Root links</h6><ul class="lexicon-relation-list">${rootItems.map(relationRow).join("")}</ul>` : "",
      relatedItems.length ? `<h6>Related lemmas</h6><ul class="lexicon-relation-list">${relatedItems.map(relationRow).join("")}</ul>` : "",
      otherItems.length ? `<h6>Other lexical relationships</h6><ul class="lexicon-relation-list">${otherItems.map(relationRow).join("")}</ul>` : "",
    ].filter(Boolean).join("");
    const sourceProvenance = depthSources.length
      ? `<section class="lexicon-entry-section lexicon-depth-provenance" data-depth-section="depth-provenance">
          <details class="lexicon-depth-disclosure">
            <summary>Expanded source attribution and licenses</summary>
            <dl class="lexicon-detail-grid">
              ${depthSources.map((item) => {
                const provenance = item.provenance || {};
                return `<div><dt>${escapeHtml(item.source_label || item.source || "Source")}</dt><dd>${escapeHtml(provenance.attribution || "Attribution not recorded.")} · ${escapeHtml(provenance.license || "")}${provenance.license_url ? ` · <a href="${escapeHtml(provenance.license_url)}" target="_blank" rel="noopener noreferrer">License terms</a>` : ""} · Pinned revision ${escapeHtml(provenance.revision || "not recorded")}</dd></div>`;
              }).join("")}
            </dl>
          </details>
        </section>`
      : "";
    return `
      <section class="lexicon-entry-section lexicon-depth-section" data-lexicon-expanded-depth data-depth-status="${escapeHtml(depth.status || "")}">
        <h5>Expanded lexical data</h5>
        <p class="lexicon-depth-notice">${escapeHtml(depth.notice || "")}</p>
        <details class="lexicon-depth-disclosure" data-depth-section="expanded-senses">
          <summary>Expanded senses and definitions <span class="lexicon-summary-count">${totalSenses} sense${totalSenses === 1 ? "" : "s"} · ${entries.length} source entr${entries.length === 1 ? "y" : "ies"}</span></summary>
          ${sourceBlocks}
        </details>
        <details class="lexicon-depth-disclosure" data-depth-section="semantic-domains">
          <summary>Semantic domains <span class="lexicon-summary-count">${domainItems.length ? `${domainItems.length} recorded` : "not imported"}</span></summary>
          <p class="lexicon-note">${escapeHtml(semanticDomains.note || "")}</p>
          ${domainList}
        </details>
        <details class="lexicon-depth-disclosure" data-depth-section="relations">
          <summary>Root and related-word relationships <span class="lexicon-summary-count">${Number(relations.total || relationItems.length)} recorded</span></summary>
          <p class="lexicon-note" data-root-guardrail>${escapeHtml(relations.note || "")}</p>
          ${relationGroupsHtml || `<p class="lexicon-gap-note">No source-recorded root or related-lemma links are available for this entry.</p>`}
          ${relations.truncated ? `<p class="lexicon-note">Showing ${relationItems.length} of ${Number(relations.total || relationItems.length)} relationships.</p>` : ""}
        </details>
        ${sourceProvenance}
        ${guardrails.length ? `<ul class="lexicon-depth-guardrails">${guardrails.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : ""}
      </section>
    `;
  }

  function renderEntryDetail(ui, data) {
    const entry = data.entry || {};
    const identity = data.primary_identity || {};
    const definitions = data.definitions || {};
    const grammar = data.grammatical_information || {};
    const gaps = data.source_gaps || {};
    const forms = data.attested_word_forms || {};
    const concordance = data.concordance || {};
    const alternatives = data.alternative_entries || {};
    const homographs = Array.isArray(alternatives.homographs) ? alternatives.homographs : [];
    const sameLemma = Array.isArray(alternatives.same_lemma_different_pointing)
      ? alternatives.same_lemma_different_pointing
      : [];
    const provenance = data.provenance || {};
    const lemmaDistinction = data.source_dictionary_lemma || {};
    const classifications = Array.isArray(data.mapping_classifications) ? data.mapping_classifications : [];
    const cklLinks = Array.isArray(data.ckl_word_studies) ? data.ckl_word_studies : [];
    const cautions = Array.isArray(data.cautions) ? data.cautions : [];
    const depth = data.expanded_depth || {};
    const contextualSense = depth.contextual_sense || {};
    const language = entry.language || identity.language || "";
    const strongs = entry.strongs_number || identity.strongs_number || "";
    const entryId = entry.id !== undefined && entry.id !== null ? String(entry.id) : "";
    const contextualSection = renderContextualSenseSection(contextualSense);
    const expandedDepthSection = renderExpandedDepth(depth, language);
    const formItems = Array.isArray(forms.items) ? forms.items : [];
    const sourceLemmaList = Array.isArray(lemmaDistinction.source_lemmas) ? lemmaDistinction.source_lemmas : [];
    const missingFields = Array.isArray(gaps.missing_entry_fields) ? gaps.missing_entry_fields : [];
    const posLabel = partOfSpeechLabel(entry.part_of_speech);
    const definitionText = definitions.short_definition || definitions.definition || "";
    const fullDefinition = definitions.definition && definitions.definition !== definitions.short_definition
      ? definitions.definition
      : "";
    if (ui.entryHeading) {
      ui.entryHeading.textContent = `${languageLabel(language)} ${strongs || entry.lemma || "entry"}`;
    }
    if (ui.backToResults) {
      ui.backToResults.hidden = !state.lastSearchResult;
    }
    if (ui.entryDetail) {
      ui.entryDetail.innerHTML = `
        <article class="lexicon-entry-card" data-lexicon-entry-detail data-testid="lexicon-entry-detail">
          <header class="lexicon-entry-header">
            <p class="lexicon-result-kicker">${escapeHtml(identity.language_label || languageLabel(language))} lexical identity</p>
            <h4 id="lexicon-entry-name" class="lexicon-entry-lemma">${originalText(identity.lemma || entry.lemma || "", language, "lexicon-lemma-text")}</h4>
            <p class="lexicon-entry-subline">
              ${identity.transliteration ? `<span class="lexicon-transliteration">${escapeHtml(identity.transliteration)}</span>` : ""}
              ${strongs ? `<span class="lexicon-chip">${escapeHtml(strongs)}</span>` : ""}
              <span class="lexicon-chip">${escapeHtml(languageLabel(language))}</span>
              ${entry.part_of_speech ? `<span class="lexicon-chip"${posLabel ? ` title="Source code: ${escapeHtml(entry.part_of_speech)}"` : ""}>${escapeHtml(posLabel || entry.part_of_speech)}</span>` : ""}
            </p>
          </header>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-definitions-heading">
            <h5 id="lexicon-entry-definitions-heading">Source definition</h5>
            ${definitionText ? `<p class="lexicon-definition-text">${escapeHtml(definitionText)}</p>` : `<p class="lexicon-gap-note">No source definition is available for this entry.</p>`}
            ${fullDefinition ? `<p class="lexicon-definition-full"><span>Full source definition:</span> ${escapeHtml(fullDefinition)}</p>` : ""}
            ${definitions.usage_notes ? `<p class="lexicon-definition-full"><span>Usage notes:</span> ${escapeHtml(definitions.usage_notes)}</p>` : ""}
          </section>

          ${contextualSection}

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-grammar-heading">
            <h5 id="lexicon-entry-grammar-heading">Grammatical information</h5>
            <dl class="lexicon-detail-grid">
              <div><dt>Part of speech</dt><dd>${entry.part_of_speech ? `<span${posLabel ? ` title="Source code: ${escapeHtml(entry.part_of_speech)}"` : ""}>${escapeHtml(posLabel || entry.part_of_speech)}</span>` : `<span class="lexicon-gap-note">Not provided by the source.</span>`}</dd></div>
              <div><dt>Entry morphology</dt><dd>${grammar.entry_morphology ? escapeHtml(grammar.entry_morphology) : `<span class="lexicon-gap-note">No entry-level morphology is recorded.</span>`}</dd></div>
              <div><dt>Root</dt><dd>${entry.root ? escapeHtml(entry.root) : `<span class="lexicon-gap-note">Not provided by the source.</span>`}</dd></div>
              <div><dt>Semantic domain</dt><dd>${entry.semantic_domain ? escapeHtml(entry.semantic_domain) : `<span class="lexicon-gap-note">Not provided by the source.</span>`}</dd></div>
              <div><dt>Pronunciation</dt><dd>${entry.pronunciation ? escapeHtml(entry.pronunciation) : `<span class="lexicon-gap-note">Not provided by the source.</span>`}</dd></div>
            </dl>
            <p class="lexicon-note">${escapeHtml(grammar.note || "Token-specific grammar is shown with each occurrence and word form.")}</p>
            ${grammar.entry_morphology_explanation && grammar.entry_morphology_explanation.plain_language ? `<p class="lexicon-plain-morphology" data-entry-morphology-plain>${escapeHtml(grammar.entry_morphology_explanation.plain_language)}</p>` : ""}
          </section>

          ${expandedDepthSection}

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-concordance-heading">
            <h5 id="lexicon-entry-concordance-heading">Concordance</h5>
            <p>${Number(concordance.total || 0)} ${Number(concordance.total || 0) === 1 ? "occurrence" : "occurrences"} in the original-language token corpus.</p>
            <div class="lexicon-entry-actions">
              ${strongs ? `<button type="button" data-lexicon-open-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="lexicon-entry-concordance-button">Browse concordance (${Number(concordance.total || 0)})</button>` : ""}
            </div>
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-forms-heading">
            <h5 id="lexicon-entry-forms-heading">Attested word forms</h5>
            ${formItems.length
              ? `<ul class="lexicon-form-list">${formItems.map((form) => `
                  <li>
                    ${originalText(form.surface_form || "", language, "lexicon-form-text")}
                    ${form.transliteration ? `<span class="lexicon-transliteration">${escapeHtml(form.transliteration)}</span>` : ""}
                    ${form.morphology_code ? `<span class="lexicon-morph-code">${escapeHtml(form.morphology_code)}</span>` : ""}
                  </li>`).join("")}</ul>
                ${forms.truncated ? `<p class="lexicon-note">Showing ${formItems.length} of ${Number(forms.total || formItems.length)} attested forms.</p>` : ""}`
              : `<p class="lexicon-gap-note">No attested word forms are recorded for this entry.</p>`}
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-lemma-distinction-heading">
            <h5 id="lexicon-entry-lemma-distinction-heading">Source and dictionary lemma distinctions</h5>
            <dl class="lexicon-detail-grid">
              <div><dt>Dictionary lemma</dt><dd>${originalText(lemmaDistinction.dictionary_lemma || entry.lemma || "", language, "lexicon-inline-word")}</dd></div>
              <div><dt>Source lemmas</dt><dd>${sourceLemmaList.length ? sourceLemmaList.map((lemma) => originalText(lemma, language, "lexicon-inline-word")).join(", ") : `<span class="lexicon-gap-note">No differing source lemmas are recorded.</span>`}</dd></div>
            </dl>
            <p class="lexicon-note">${escapeHtml(lemmaDistinction.note || "")}</p>
            ${classifications.length ? `
              <ul class="lexicon-classification-list">
                ${classifications.map((row) => `
                  <li class="${isRejectedClassification(row) ? "is-rejected" : "is-accepted"}">
                    <strong>${isRejectedClassification(row) ? "Rejected mapping" : "Accepted mapping compatibility"}</strong>
                    <span>${escapeHtml(row.classification || "")} · ${escapeHtml(row.compatibility || "")} · ${Number(row.token_count || 0)} tokens</span>
                    <span>Source lemma ${escapeHtml(row.source_lemma || "")} · dictionary lemma ${escapeHtml(row.dictionary_lemma || "")}${row.source_witness_lemma ? ` · witness lemma ${escapeHtml(row.source_witness_lemma)}` : ""}</span>
                  </li>`).join("")}
              </ul>` : ""}
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-alternatives-heading">
            <h5 id="lexicon-entry-alternatives-heading">Alternative lexical entries and homographs</h5>
            <p class="lexicon-note">${escapeHtml(alternatives.note || "")}</p>
            <h6>Homographs</h6>
            ${homographs.length ? `<ul class="lexicon-alternative-list">${homographs.map((row) => renderAlternativeEntry(row)).join("")}</ul>` : `<p class="lexicon-gap-note">No homograph alternatives are recorded.</p>`}
            <h6>Same lemma with different pointing or script</h6>
            ${sameLemma.length ? `<ul class="lexicon-alternative-list">${sameLemma.map((row) => renderAlternativeEntry(row)).join("")}</ul>` : `<p class="lexicon-gap-note">No other exact-lemma entries are recorded.</p>`}
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-gaps-heading">
            <h5 id="lexicon-entry-gaps-heading">Source gaps</h5>
            ${missingFields.length
              ? `<ul class="lexicon-gap-list">${missingFields.map((field) => `<li>${escapeHtml(FIELD_LABELS[field] || field)} is not provided by the source data.</li>`).join("")}</ul>`
              : `<p class="lexicon-note">All core source fields available for this entry are present.</p>`}
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-provenance-heading">
            <h5 id="lexicon-entry-provenance-heading">Provenance and attribution</h5>
            <dl class="lexicon-detail-grid">
              <div><dt>Source</dt><dd>${escapeHtml(provenance.source || entry.source || "")}</dd></div>
              <div><dt>License</dt><dd>${escapeHtml(provenance.license || entry.license || "")}${provenance.license_url ? ` · <a href="${escapeHtml(provenance.license_url)}" target="_blank" rel="noopener noreferrer">License terms</a>` : ""}</dd></div>
              <div><dt>Attribution</dt><dd>${escapeHtml(provenance.attribution || entry.attribution || "Attribution not recorded.")}</dd></div>
              <div><dt>Pinned revision</dt><dd>${escapeHtml(provenance.revision || "Not recorded")}</dd></div>
              <div><dt>Redistribution</dt><dd>${escapeHtml(provenance.redistribution_status || "Not recorded")}</dd></div>
            </dl>
          </section>

          <section class="lexicon-entry-section" aria-labelledby="lexicon-entry-ckl-heading">
            <h5 id="lexicon-entry-ckl-heading">Curated CKL research</h5>
            ${cklLinks.length
              ? `<ul class="lexicon-ckl-list">${cklLinks.map((link) => `<li><a href="/?canonical=${encodeURIComponent(link.object_id || "")}">${escapeHtml(link.title || link.object_id || "Curated word study")}</a> <span class="lexicon-chip">${escapeHtml(link.review_status || "review status not recorded")}</span>${link.matched_identifier_type ? ` <span class="lexicon-source-id">Explicit ${escapeHtml(String(link.matched_identifier_type).replaceAll("_", " "))} reference: ${escapeHtml(link.matched_value || link.matched_strongs_number || "")}</span>` : ""}</li>`).join("")}</ul>`
              : `<p class="lexicon-gap-note">No curated CKL word-study links are recorded for this entry. Dictionary data stays separate from curated research.</p>`}
          </section>

          ${cautions.length ? `<aside class="lexicon-cautions" role="note"><strong>Reading note:</strong> ${cautions.map((item) => escapeHtml(item)).join(" ")}</aside>` : ""}
        </article>
      `;
    }
    setStatus(ui, `Loaded ${languageLabel(language)} entry ${strongs || entry.lemma || ""}.`);
    setBusy(ui, false);
  }

  function renderAlternativeEntry(row) {
    const language = row.language || "";
    return `
      <li class="lexicon-alternative-item">
        <div>
          <strong>${originalText(row.lemma || "", language, "lexicon-form-text")}</strong>
          <span class="lexicon-chip">${escapeHtml(row.strongs_number || "")}</span>
          <span class="lexicon-transliteration">${escapeHtml(row.transliteration || "")}</span>
          <span class="lexicon-result-definition">${escapeHtml(row.short_definition || "No source definition available.")}</span>
        </div>
        <div class="lexicon-result-actions">
          <button type="button" class="secondary" data-lexicon-open-entry data-lexicon-entry-id="${escapeHtml(row.id ?? "")}" data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(row.strongs_number || "")}">Open entry</button>
          ${row.strongs_number ? `<button type="button" class="secondary" data-lexicon-open-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(row.strongs_number)}">Concordance</button>` : ""}
        </div>
      </li>
    `;
  }

  async function openConcordance(params = {}, options = {}) {
    const ui = elements();
    if (!ui) return;
    const language = String(params.language || "").toLowerCase();
    const strongs = String(params.strongs || "").trim();
    if (!language || !strongs) {
      showError(ui, "A language and Strong's number are required for a concordance.");
      return;
    }
    const query = {
      language,
      strongs,
      testament: String(params.testament || "all").toLowerCase(),
      book: String(params.book || ""),
    };
    state.lastConcordanceQuery = query;
    showError(ui, "");
    hideRegions(ui, "concordance");
    if (ui.concordanceRegion) ui.concordanceRegion.hidden = false;
    if (ui.concordanceTestament) ui.concordanceTestament.value = query.testament;
    populateBookOptions(ui, query.testament, query.book);
    if (ui.notice) {
      ui.notice.hidden = true;
      ui.notice.replaceChildren();
    }
    await loadConcordancePage(Number(params.page || 1), {
      focusHeading: options.focusHeading === true,
      initial: true,
    });
  }

  async function loadConcordancePage(page, options = {}) {
    const ui = elements();
    const query = state.lastConcordanceQuery;
    if (!ui || !query) return;
    const sequence = ++state.concordanceSequence;
    if (state.concordanceAbort) state.concordanceAbort.abort();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    state.concordanceAbort = controller;
    showError(ui, "");
    if (ui.concordanceList) {
      ui.concordanceList.innerHTML = `<li class="empty lexicon-loading">Loading concordance...</li>`;
    }
    if (ui.concordancePagination) ui.concordancePagination.hidden = true;
    setStatus(ui, "Loading concordance...", "loading");
    setBusy(ui, true);
    try {
      const params = new URLSearchParams({
        language: query.language,
        strongs: query.strongs,
        page: String(page || 1),
        page_size: String(CONCORDANCE_PAGE_SIZE),
        testament: query.testament || "all",
      });
      if (query.book) params.set("book", query.book);
      const data = await fetchJson(`/api/lexicon/concordance?${params.toString()}`, controller?.signal);
      if (sequence !== state.concordanceSequence) return;
      state.lastConcordanceResult = data;
      renderConcordance(ui, data, options);
    } catch (error) {
      if (error?.name === "AbortError" || sequence !== state.concordanceSequence) return;
      if (ui.concordanceList) ui.concordanceList.innerHTML = "";
      showError(ui, lexicalErrorMessage(error, "Could not load the concordance."));
      setStatus(ui, isOffline() ? "Offline — lexical resources are unavailable." : "Concordance unavailable.");
      setBusy(ui, false);
    } finally {
      if (state.concordanceAbort === controller) state.concordanceAbort = null;
      if (sequence === state.concordanceSequence) setBusy(ui, false);
    }
  }

  function renderConcordance(ui, data, options = {}) {
    const occurrences = Array.isArray(data.occurrences) ? data.occurrences : [];
    const total = Number(data.total || 0);
    const page = Number(data.page || 1);
    const totalPages = Math.max(1, Number(data.total_pages || 1));
    const language = data.language || "";
    if (ui.concordanceHeading) {
      ui.concordanceHeading.textContent = `Concordance · ${data.strongs_number || ""}`;
    }
    if (ui.concordanceSummary) {
      ui.concordanceSummary.textContent = [
        `${languageLabel(language)} ${data.strongs_number || ""}`,
        data.lemma ? data.lemma : "",
        data.transliteration ? `(${data.transliteration})` : "",
        `${total} ${total === 1 ? "occurrence" : "occurrences"}`,
      ].filter(Boolean).join(" · ");
    }
    if (!occurrences.length) {
      if (ui.concordanceList) {
        ui.concordanceList.innerHTML = `<li class="empty lexicon-empty" role="status">No occurrences match these concordance filters.</li>`;
      }
      if (ui.concordancePagination) ui.concordancePagination.hidden = true;
      setStatus(ui, "No concordance occurrences found.");
      setBusy(ui, false);
      if (options.focusHeading) focusElement(ui.concordanceHeading);
      return;
    }
    if (ui.concordanceList) {
      ui.concordanceList.innerHTML = occurrences.map((occurrence, index) => renderOccurrence(occurrence, index)).join("");
    }
    if (ui.concordancePagination) ui.concordancePagination.hidden = totalPages <= 1;
    if (ui.concordancePrev) ui.concordancePrev.disabled = !data.has_previous;
    if (ui.concordanceNext) ui.concordanceNext.disabled = !data.has_next;
    if (ui.concordancePageStatus) {
      ui.concordancePageStatus.textContent = `Page ${page} of ${totalPages}`;
    }
    setStatus(ui, `Showing ${occurrences.length} of ${total} ${total === 1 ? "occurrence" : "occurrences"}.`);
    setBusy(ui, false);
    if (options.focusHeading) {
      if (options.initial) scrollPanelTo(ui.concordanceRegion);
      focusElement(ui.concordanceHeading);
    }
  }

  function renderOccurrence(occurrence, index) {
    const language = occurrence.language || "";
    const navigation = occurrence.navigation || {};
    const morphology = morphologyText(occurrence.morphology, occurrence.morphology_code);
    const statusLabel = resolutionStatusLabel(occurrence.resolution_status, occurrence.resolution_reason);
    const navLabel = navigationStatusLabel(navigation);
    const plainMorphology = occurrence.morphology_explanation && occurrence.morphology_explanation.plain_language
      ? occurrence.morphology_explanation.plain_language
      : "";
    return `
      <li class="lexicon-occurrence" data-lexicon-occurrence data-lexicon-occurrence-index="${index}" data-navigation-status="${escapeHtml(navigation.status || "")}">
        <button type="button" class="lexicon-occurrence-button" data-lexicon-occurrence-index="${index}" data-testid="lexicon-occurrence">
          <span class="lexicon-occurrence-header">
            <strong>${escapeHtml(occurrence.reference || "")} · word ${Number(occurrence.word_position || 0)}</strong>
            ${originalText(occurrence.surface_form || "", language, "lexicon-occurrence-form")}
          </span>
          <span class="lexicon-occurrence-meta">
            ${originalText(occurrence.lemma || "", language, "lexicon-inline-word")}
            ${occurrence.transliteration ? `<span class="lexicon-transliteration">${escapeHtml(occurrence.transliteration)}</span>` : ""}
            ${occurrence.strongs_number ? `<span class="lexicon-chip">${escapeHtml(occurrence.strongs_number)}</span>` : ""}
            ${morphology ? `<span class="lexicon-morph-code">${escapeHtml(morphology)}</span>` : ""}
          </span>
          ${plainMorphology ? `<span class="lexicon-occurrence-plain-morphology">${escapeHtml(plainMorphology)}</span>` : ""}
          <span class="lexicon-occurrence-badges">
            <span class="lexicon-status-chip lexicon-status-chip--${escapeHtml(occurrence.resolution_status || "unresolved")}">${escapeHtml(statusLabel)}</span>
            <span class="lexicon-status-chip lexicon-status-chip--nav-${escapeHtml(navigation.status || "unknown")}">${escapeHtml(navLabel)}</span>
          </span>
        </button>
      </li>
    `;
  }

  function handleOccurrenceClick(occurrence) {
    const ui = elements();
    const navigation = occurrence.navigation || {};
    if (navigation.can_navigate && navigation.primary_english_reference) {
      if (ui?.notice) {
        ui.notice.hidden = true;
        ui.notice.replaceChildren();
      }
      if (global?.BHFStudyActions && typeof global.BHFStudyActions.openTokenWordStudy === "function") {
        void global.BHFStudyActions.openTokenWordStudy(occurrence, {
          navigateTo: navigation.primary_english_reference,
        });
      } else if (global?.BHFReader && typeof global.BHFReader.navigateToPassage === "function") {
        const page = navigation.primary_english_reference;
        void global.BHFReader.navigateToPassage(page.book, page.chapter, page.verse, page.verse);
      }
      setStatus(ui, `Opening ${occurrence.reference} in Word Study.`);
      return;
    }
    showNavigationNotice(occurrence);
  }

  function showNavigationNotice(occurrence) {
    const ui = elements();
    const notice = ui?.notice;
    if (!notice) return;
    const navigation = occurrence.navigation || {};
    notice.replaceChildren();
    notice.hidden = false;
    const message = document.createElement("p");
    message.className = "lexicon-navigation-message";
    message.textContent = navigation.notice
      || `This original-language token (${occurrence.reference}, word ${occurrence.word_position}) does not have a verified one-to-one English verse mapping. Choose a reference or open the original-language token manually.`;
    notice.appendChild(message);
    const actions = document.createElement("div");
    actions.className = "lexicon-navigation-actions";
    const references = (Array.isArray(navigation.english_references) ? navigation.english_references : [])
      .filter((reference) => Number(reference?.chapter) > 0 && Number(reference?.verse) > 0);
    references.forEach((reference) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = `Go to ${reference.reference}${reference.part ? ` (${reference.part})` : ""}`;
      button.addEventListener("click", () => {
        if (global?.BHFReader && typeof global.BHFReader.navigateToPassage === "function") {
          void global.BHFReader.navigateToPassage(
            reference.book || occurrence.book,
            reference.chapter,
            reference.verse,
            reference.verse,
          );
          message.textContent = `Moved the reader to ${reference.reference}. This mapping is ${navigationStatusLabel(navigation)}; choose the original-language token to continue.`;
        }
      });
      actions.appendChild(button);
    });
    const tokenButton = document.createElement("button");
    tokenButton.type = "button";
    tokenButton.textContent = "Open original-language token in Word Study";
    tokenButton.addEventListener("click", () => {
      if (global?.BHFStudyActions && typeof global.BHFStudyActions.openTokenWordStudy === "function") {
        void global.BHFStudyActions.openTokenWordStudy(occurrence, {});
      }
    });
    actions.appendChild(tokenButton);
    const pickerButton = document.createElement("button");
    pickerButton.type = "button";
    pickerButton.className = "secondary";
    pickerButton.textContent = "Choose a token from this original-language verse";
    pickerButton.addEventListener("click", () => {
      if (global?.BHFStudyActions && typeof global.BHFStudyActions.openTokenWordStudy === "function") {
        void global.BHFStudyActions.openTokenWordStudy(occurrence, {pickerOnly: true});
      }
    });
    actions.appendChild(pickerButton);
    notice.appendChild(actions);
    setStatus(ui, "This occurrence needs manual original-language selection.");
    focusElement(notice);
  }

  return {
    init,
    showWorkspace,
    focusSearch,
    clearSearch,
    submitSearch,
    loadSearchPage,
    openEntry,
    openConcordance,
    handleOccurrenceClick,
    renderOccurrence,
    renderSearchEntryCard,
    renderEntryDetail,
    renderContextualSenseSection,
    renderExpandedDepth,
    booksForTestament,
    languageAttributes,
    languageLabel,
    partOfSpeechLabel,
    morphologyText,
    resolutionStatusLabel,
    navigationStatusLabel,
    isRejectedClassification,
    _state: state,
  };
});
