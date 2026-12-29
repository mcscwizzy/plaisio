// This file stays intentionally monolithic for now.
// It is the central client-side controller for reader, notes, highlights,
// map fallback, and search interactions, and the shared request helpers and
// status helpers have already been split into separate scripts.
const APP_SECTION_STORAGE_KEY = "bhf-app-section";
const LEGACY_MOBILE_SECTION_STORAGE_KEY = "bhf-mobile-section";
const BHF_RUNTIME = window.BHFRuntimeConfig || {};
const TABLET_BREAKPOINT = Number(BHF_RUNTIME.breakpoints?.tablet || 900);
const APP_DOCK_BOTTOM_HIDE_THRESHOLD_PX = 24;
const THEME_STORAGE_KEY = "bhf-theme";
const READER_MODE_STORAGE_KEY = "bhf-reader-mode";
const READER_SPEECH_RATE_STORAGE_KEY = "bhf-reader-speech-rate";
const READER_SPEECH_VOICE_STORAGE_KEY = "bhf-reader-speech-voice";
const READER_SPEECH_AUTO_NEXT_STORAGE_KEY = "bhf-reader-speech-auto-next";
const READER_SPEECH_RATES = new Set([0.75, 0.9, 1, 1.25, 1.5]);
const READER_SPEECH_DEFAULT_RATE = 0.9;
const READER_SPEECH_DEFAULT_AUTO_NEXT = true;
const READER_SPEECH_HIDE_SCROLL_DELTA_PX = 24;
const READER_SPEECH_SHOW_SCROLL_DELTA_PX = 8;
const BHF_TRANSLATION_STORAGE_KEY = "bhf-reader-translation";
const BHF_TRANSLATION_DOWNLOAD_METADATA_KEY =
  "bhf-translation-download-metadata";
const READER_TABS_STORAGE_KEY = "bhf-reader-tabs";
const READER_TABS_METADATA_ID = "reader-tabs";
const READER_TAB_LIMIT = 8;
const BHF_CANONICAL_BOOK_NAMES = [
  "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua",
  "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings",
  "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job",
  "Psalms", "Proverbs", "Ecclesiastes", "Song of Songs", "Isaiah",
  "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel",
  "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah",
  "Haggai", "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John",
  "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians",
  "Ephesians", "Philippians", "Colossians", "1 Thessalonians",
  "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon",
  "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John",
  "Jude", "Revelation",
];
const READER_LOCATION_STORAGE_KEY = "bhf-reader-location";
const READER_LOCATION_METADATA_ID = "reader-location";
const RECENT_PASSAGES_STORAGE_KEY = "bhf-recent-passages";
const RECENT_PASSAGES_METADATA_ID = "recent-passages";
const RECENT_PASSAGES_LIMIT = 6;
const BHF_DETERMINISTIC_STUDY_ACTIONS = new Set([
  "full_context",
  "historical_context",
  "cultural_context",
  "original_audience",
  "covenant_context",
  "literary_context",
  "cross_references",
  "related_ot_themes",
  "word_study",
  "people",
  "places",
  "themes",
  "archaeology",
]);
const BHF_AUTO_ORGANIZED_CONTEXT_ACTIONS = new Set([
  "full_context",
  "historical_context",
  "cultural_context",
  "original_audience",
  "covenant_context",
  "literary_context",
]);

const BHF_STUDY_ACTION_ALIASES = {
  ancient_context: "cultural_context",
  ancient_cultural_context: "cultural_context",
  related_ot_themes: "themes",
};

let currentChapter = null;
let currentSelection = null;
let readerTabs = [];
let activeReaderTabId = null;
let readerTabSequence = 0;
let readerLoadToken = 0;
let readerNavigationToken = 0;
let readerNavigationPending = false;
let readerSpeechState = "idle";
let readerSpeechSession = 0;
let readerSpeechVerseIndex = null;
let readerSpeechUtterance = null;
let readerSpeechContinuationToken = 0;
let readerSpeechVoicePreference;
let readerSpeechStatusMessage = "";
let readerSpeechStartTimer = null;
let readerSpeechControlsScrollAnchorY = 0;
let readerSpeechControlsScrollFrame = null;
let noteContext = null;
let currentNotes = [];
let currentHighlights = [];
const savedStudiesCache = new Map();
const savedStudiesRequests = new Map();
let activeLiveAnswerPanel = null;
let latestDeterministicStudyResult = null;
let appSection = null;
let lastAskWorkspaceTab = "ask";
let lastNotesWorkspaceTab = "notes";
let lastExploreWorkspaceTab = "maps";
let minimizedWorkspaceTab = null;
let readerControlsTrigger = null;
let translationCatalogState = null;
let appDockScrollFrame = null;
let readerLocationSaveTimer = null;
let recentPassages = [];
let pendingReaderLocation = null;
let pendingReaderTabsPersistence = null;
let wordStudyNavigationStack = [];
let lastArchaeologyStudyAction = null;
let readerMobileScrollController = null;
let readerMobileChromeInitialized = false;
let readerMobileChromePointerActive = false;
let readerMobileChromePointerReleaseTimer = null;
let readerMobileKeyboardModality = true;
let readerSearchPanelReturnFocus = null;
let readerLibraryPanelReturnFocus = null;
let readerAppearanceDialogReturnFocus = null;
let translationSelectorReturnFocus = null;
let readerAppearanceApplySequence = 0;
const BHF_HTTP = window.BHFApi || {};
const readerGestureTracker = window.BHFReaderGesture?.createGestureTracker
  ? window.BHFReaderGesture.createGestureTracker()
  : null;

document.addEventListener("DOMContentLoaded", function () {
  initializeTheme();
  initializeReaderMode();
  initializeWorkspaceExpansion();
  initializeWorkspaceMinimize();
  initializeWorkspaceTabs();
  initializeAppNavigation();
  initializeReaderControlsSheet();
  initializeReaderMobileChrome();
  initializeReaderAppearance();
  initializeReader();
  initializeWorkspaceBridge();
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    flushReaderLocationPersistence();
  }
});

window.addEventListener("pagehide", flushReaderLocationPersistence);

function createReaderTabId() {
  readerTabSequence += 1;
  return `reader-tab-${Date.now()}-${readerTabSequence}`;
}

function activeReaderTab() {
  return readerTabs.find((tab) => tab.id === activeReaderTabId) || null;
}

function activeReaderPane() {
  const reader = document.querySelector("#chapter-reader");
  if (!reader) {
    return null;
  }
  return Array.from(reader.querySelectorAll("[data-reader-pane]")).find(
    (pane) => pane.dataset.readerPane === activeReaderTabId,
  ) || null;
}

function readerPaneForElement(element) {
  const pane = element?.closest?.("[data-reader-pane]");
  if (!pane) {
    return null;
  }
  return readerTabs.find((tab) => tab.id === pane.dataset.readerPane) || null;
}

function activateReaderPaneForElement(element) {
  const tab = readerPaneForElement(element);
  if (!tab || tab.id === activeReaderTabId) {
    return tab;
  }
  stopReaderSpeech();
  saveCurrentReaderTabState();
  readerNavigationToken += 1;
  activeReaderTabId = tab.id;
  currentChapter = tab.data || null;
  currentSelection = tab.selection ? {...tab.selection} : null;
  syncReaderControlsToActiveTab();
  if (currentSelection) {
    applySelectionContext(currentSelection);
  } else {
    clearReaderSelection();
  }
  syncAskFields();
  updateChapterNavigationState();
  if (currentChapter) {
    void Promise.all([
      loadNotes(currentChapter.book, currentChapter.chapter),
      loadHighlights(currentChapter.book, currentChapter.chapter),
      loadSavedStudies(currentChapter.book, currentChapter.chapter),
    ]);
  }
  return tab;
}

function normalizeReaderTab(value, index = 0) {
  const tab = value?.payload || value || {};
  const book = String(tab.book || "").trim();
  const chapter = Number(tab.chapter || 0);
  if (!book || !Number.isInteger(chapter) || chapter < 1) {
    return null;
  }
  const selection = tab.selection && typeof tab.selection === "object"
    ? {
        ...tab.selection,
        selectedVerses: Array.isArray(tab.selection.selectedVerses)
          ? tab.selection.selectedVerses.map(Number).filter((verse) => Number.isInteger(verse) && verse > 0)
          : [],
      }
    : null;
  return {
    id: String(tab.id || `reader-tab-${index + 1}`),
    book,
    chapter,
    translation: String(tab.translation || readerDefaultTranslationId()).trim().toLowerCase() || readerDefaultTranslationId(),
    verse: Number.isInteger(Number(tab.verse)) && Number(tab.verse) > 0 ? Number(tab.verse) : null,
    verseOffset: normalizeReaderVerseOffset(tab.verseOffset),
    selection,
    data: null,
    updatedAt: String(tab.updatedAt || ""),
  };
}

function normalizeReaderVerseOffset(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return null;
  }
  return Math.min(0.9, Math.max(0.1, numeric));
}

function normalizeReaderTabsPayload(value) {
  const payload = value?.payload || value || {};
  if (!Array.isArray(payload.tabs)) {
    return null;
  }
  const tabs = payload.tabs
    .slice(0, READER_TAB_LIMIT)
    .map((tab, index) => normalizeReaderTab(tab, index))
    .filter(Boolean);
  if (tabs.length === 0) {
    return null;
  }
  const requestedActive = String(payload.activeTabId || "");
  const activeTabId = tabs.some((tab) => tab.id === requestedActive)
    ? requestedActive
    : tabs[0].id;
  return {
    tabs,
    activeTabId,
    updatedAt: String(payload.updatedAt || value?.updatedAt || ""),
  };
}

function readerTabsPayload() {
  return {
    version: 1,
    activeTabId: activeReaderTabId,
    updatedAt: new Date().toISOString(),
    tabs: readerTabs.map((tab) => ({
      id: tab.id,
      book: tab.book,
      chapter: Number(tab.chapter),
      translation: tab.translation,
      verse: tab.verse || null,
      verseOffset: tab.verseOffset ?? null,
      selection: tab.selection || null,
      updatedAt: tab.updatedAt || "",
    })),
  };
}

function persistReaderTabs() {
  if (readerTabs.length === 0) {
    return;
  }
  const payload = readerTabsPayload();
  try {
    window.localStorage.setItem(READER_TABS_STORAGE_KEY, JSON.stringify(payload));
  } catch (_error) {
    // IndexedDB remains available when localStorage is blocked.
  }
  pendingReaderTabsPersistence = payload;
}

function readerTabLabel(tab) {
  const abbreviation = String(
    tab.data?.translation?.id || tab.translation || readerDefaultTranslationId(),
  ).toUpperCase();
  return `${tab.book} ${tab.chapter} · ${abbreviation}`;
}

function renderReaderTabs() {
  const list = document.querySelector("[data-reader-tab-list]");
  const newTabButton = document.querySelector("[data-reader-new-tab]");
  if (!list) {
    return;
  }
  list.replaceChildren();
  readerTabs.forEach((tab) => {
    const wrapper = document.createElement("div");
    wrapper.className = "reader-tab-item";
    wrapper.dataset.readerTab = tab.id;
    wrapper.setAttribute("role", "presentation");

    const button = document.createElement("button");
    button.type = "button";
    button.className = "reader-tab";
    button.dataset.readerTabSelect = tab.id;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(tab.id === activeReaderTabId));
    button.tabIndex = tab.id === activeReaderTabId ? 0 : -1;
    button.textContent = readerTabLabel(tab);
  button.title = `Read ${tab.book} ${tab.chapter} in ${String(tab.translation || readerDefaultTranslationId()).toUpperCase()}`;

    const close = document.createElement("button");
    close.type = "button";
    close.className = "reader-tab-close";
    close.dataset.readerTabClose = tab.id;
    close.setAttribute("aria-label", `Close ${readerTabLabel(tab)}`);
    close.title = `Close ${readerTabLabel(tab)}`;
    close.textContent = "×";
    close.disabled = readerTabs.length === 1;

    wrapper.appendChild(button);
    wrapper.appendChild(close);
    list.appendChild(wrapper);
  });
  if (newTabButton) {
    newTabButton.disabled = readerTabs.length >= READER_TAB_LIMIT;
    newTabButton.title = readerTabs.length >= READER_TAB_LIMIT
      ? `You can have up to ${READER_TAB_LIMIT} reading tabs.`
      : "Open a new reading tab";
  }
}

function saveCurrentReaderTabState() {
  // Navigation updates the target tab before the new chapter arrives. Do not
  // overwrite that pending target with the previously loaded chapter.
  if (readerNavigationPending) {
    return;
  }
  const tab = activeReaderTab();
  if (!tab || !currentChapter) {
    return;
  }
  tab.book = currentChapter.book;
  tab.chapter = Number(currentChapter.chapter);
  tab.translation = String(currentChapter.translation?.id || selectedTranslationId() || readerDefaultTranslationId()).toLowerCase();
  tab.selection = currentSelection ? {...currentSelection} : null;
  const readingPosition = typeof currentReaderReadingPosition === "function"
    ? currentReaderReadingPosition()
    : null;
  if (readingPosition?.verse) {
    tab.verse = readingPosition.verse;
    tab.verseOffset = readingPosition.offset;
  } else {
    tab.verse = getVisibleReaderVerse() || tab.verse || null;
  }
  tab.updatedAt = new Date().toISOString();
  persistReaderTabs();
}

function syncReaderControlsToActiveTab() {
  const tab = activeReaderTab();
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  const translationSelect = document.querySelector("[data-reader-translation]");
  if (!tab || !bookSelect || !chapterSelect) {
    renderReaderTabs();
    return;
  }
  const book = resolveReaderBookValue(tab.book, bookSelect);
  if (book) {
    if (bookSelect.value !== book) {
      bookSelect.value = book;
      populateChapterOptions(bookSelect, chapterSelect);
    }
  }
  chapterSelect.value = resolveReaderChapterValue(tab.chapter, chapterSelect, "1");
  if (translationSelect) {
    syncTranslationSelectOptions();
    translationSelect.value = tab.translation;
  }
  renderReaderTabs();
}

async function selectReaderTab(tabId, options = {}) {
  const tab = readerTabs.find((candidate) => candidate.id === tabId);
  if (!tab) {
    return false;
  }
  if (!options.preserveNavigation) {
    readerNavigationToken += 1;
  }
  if (activeReaderTabId !== tab.id) {
    stopReaderSpeech();
    saveCurrentReaderTabState();
    activeReaderTabId = tab.id;
  }
  syncReaderControlsToActiveTab();
  persistReaderTabs();
  await loadReaderChapter(tab.book, tab.chapter, {
    tabId: tab.id,
    translation: tab.translation,
    persistLocation: false,
    useCache: options.useCache !== false,
    preserveNavigation: true,
  });
  if (
    currentChapter
    && String(currentChapter.book).toLowerCase() === String(tab.book).toLowerCase()
    && Number(currentChapter.chapter) === Number(tab.chapter)
  ) {
    recordRecentPassage(currentChapter.book, currentChapter.chapter);
  }
  return true;
}

async function openNewReaderTab(options = {}) {
  if (readerTabs.length >= READER_TAB_LIMIT) {
    return false;
  }
  saveCurrentReaderTabState();
  stopReaderSpeech();
  const current = activeReaderTab();
  const tab = normalizeReaderTab({
    id: createReaderTabId(),
    book: current?.book || "John",
    chapter: current?.chapter || 1,
    translation: current?.translation || selectedTranslationId(),
    verse: current?.verse || null,
  });
  if (!tab) {
    return false;
  }
  // The new tab starts at the same passage, so reuse the already-loaded
  // chapter while keeping selection state independent. This also prevents a
  // transient active pane with no verses while the async tab switch settles.
  tab.data = current?.data || currentChapter || null;
  readerTabs.push(tab);
  activeReaderTabId = tab.id;
  renderReaderTabs();
  await selectReaderTab(tab.id, {
    preserveNavigation: options.preserveNavigation === true,
  });
  return true;
}

async function closeReaderTab(tabId) {
  if (readerTabs.length <= 1) {
    return false;
  }
  const index = readerTabs.findIndex((tab) => tab.id === tabId);
  if (index < 0) {
    return false;
  }
  saveCurrentReaderTabState();
  const wasActive = activeReaderTabId === tabId;
  if (wasActive) {
    stopReaderSpeech();
  }
  readerTabs.splice(index, 1);
  if (wasActive) {
    const nextTab = readerTabs[Math.min(index, readerTabs.length - 1)];
    activeReaderTabId = nextTab.id;
    await selectReaderTab(nextTab.id);
  } else {
    renderReaderTabs();
    renderChapter(null);
  }
  persistReaderTabs();
  return true;
}

function handleReaderTabInteraction(event) {
  const close = event.target.closest("[data-reader-tab-close]");
  if (close) {
    event.preventDefault();
    event.stopPropagation();
    void closeReaderTab(close.dataset.readerTabClose);
    return;
  }
  const tab = event.target.closest("[data-reader-tab-select]");
  if (tab) {
    event.preventDefault();
    void selectReaderTab(tab.dataset.readerTabSelect);
  }
}

function handleReaderTabKeydown(event) {
  const tabs = Array.from(document.querySelectorAll("[data-reader-tab-select]"));
  const index = tabs.indexOf(event.currentTarget);
  if (index < 0) {
    return;
  }
  let nextIndex = null;
  if (event.key === "ArrowRight") {
    nextIndex = (index + 1) % tabs.length;
  } else if (event.key === "ArrowLeft") {
    nextIndex = (index - 1 + tabs.length) % tabs.length;
  } else if (event.key === "Home") {
    nextIndex = 0;
  } else if (event.key === "End") {
    nextIndex = tabs.length - 1;
  }
  if (nextIndex === null || !tabs[nextIndex]) {
    return;
  }
  event.preventDefault();
  const nextTab = tabs[nextIndex];
  void selectReaderTab(nextTab.dataset.readerTabSelect).then(() => nextTab.focus());
}

function normalizeReaderLocation(value) {
  const location = value?.payload || value;
  const book = String(location?.book || "").trim();
  const chapter = Number(location?.chapter || 0);
  const verse = Number(location?.verse || 0);
  if (!book || !Number.isInteger(chapter) || chapter < 1) {
    return null;
  }
  return {
    book,
    chapter,
    verse: Number.isInteger(verse) && verse > 0 ? verse : null,
    translation: String(location?.translation || "").trim().toLowerCase(),
    updatedAt: String(location?.updatedAt || value?.updatedAt || ""),
  };
}

function readLocalReaderLocation() {
  try {
    return normalizeReaderLocation(
      JSON.parse(localStorage.getItem(READER_LOCATION_STORAGE_KEY) || "null"),
    );
  } catch (_error) {
    return null;
  }
}

async function loadSavedReaderLocation() {
  const candidates = [];
  const localLocation = readLocalReaderLocation();
  if (localLocation) {
    candidates.push(localLocation);
  }
  const offlineDb = window.BHFOfflineDB;
  if (offlineDb && typeof offlineDb.get === "function") {
    try {
      const record = await offlineDb.get("metadata", READER_LOCATION_METADATA_ID);
      const storedLocation = normalizeReaderLocation(record);
      if (storedLocation) {
        candidates.push(storedLocation);
      }
    } catch (_error) {
      // localStorage remains available if IndexedDB is unavailable or corrupt.
    }
  }
  candidates.sort((left, right) => {
    const leftTime = Date.parse(left.updatedAt) || 0;
    const rightTime = Date.parse(right.updatedAt) || 0;
    return rightTime - leftTime;
  });
  return candidates[0] || null;
}

function readLocalReaderTabs() {
  try {
    return normalizeReaderTabsPayload(
      JSON.parse(localStorage.getItem(READER_TABS_STORAGE_KEY) || "null"),
    );
  } catch (_error) {
    return null;
  }
}

async function loadSavedReaderTabs() {
  const candidates = [];
  const localTabs = readLocalReaderTabs();
  if (localTabs) {
    candidates.push(localTabs);
  }
  const offlineDb = window.BHFOfflineDB;
  if (offlineDb && typeof offlineDb.get === "function") {
    try {
      const record = await offlineDb.get("metadata", READER_TABS_METADATA_ID);
      const storedTabs = normalizeReaderTabsPayload(record);
      if (storedTabs) {
        candidates.push(storedTabs);
      }
    } catch (_error) {
      // localStorage remains available if IndexedDB is unavailable or corrupt.
    }
  }
  candidates.sort((left, right) => {
    const leftTime = Date.parse(left.updatedAt) || 0;
    const rightTime = Date.parse(right.updatedAt) || 0;
    return rightTime - leftTime;
  });
  if (candidates[0]) {
    return candidates[0];
  }

  const legacyLocation = await loadSavedReaderLocation();
  if (!legacyLocation) {
    return null;
  }
  const legacyTab = normalizeReaderTab({
    id: createReaderTabId(),
    ...legacyLocation,
  });
  return legacyTab
    ? {tabs: [legacyTab], activeTabId: legacyTab.id, updatedAt: legacyLocation.updatedAt}
    : null;
}

function resolveReaderBookValue(book, bookSelect) {
  const normalized = String(book || "").trim().toLowerCase();
  if (!normalized || !bookSelect) {
    return null;
  }
  const option = Array.from(bookSelect.options).find(
    (candidate) => candidate.value.trim().toLowerCase() === normalized,
  );
  return option?.value || null;
}

function resolveReaderChapterValue(chapter, chapterSelect, fallback) {
  const requested = String(Number(chapter || 0));
  if (chapterSelect?.querySelector(`option[value="${requested}"]`)) {
    return requested;
  }
  return String(fallback || "1");
}

function restoreSavedReaderLocation(location) {
  if (!location || !currentChapter) {
    rememberReaderLocation(1);
    return;
  }
  const sameChapter =
    String(location.book).toLowerCase() === String(currentChapter.book).toLowerCase() &&
    Number(location.chapter) === Number(currentChapter.chapter);
  const verse = Number(location.verse || 0);
  const verseExists = currentChapter.verses?.some(
    (candidate) => Number(candidate.verse) === verse,
  );
  if (sameChapter && verseExists) {
    scrollToVerse(verse, "auto");
    rememberReaderLocation(verse);
    return;
  }
  rememberReaderLocation(getVisibleReaderVerse() || 1);
}

function readerLocationPayload(verseNumber) {
  if (!currentChapter) {
    return null;
  }
  const verse = Number(verseNumber || 0);
  return {
    book: currentChapter.book,
    chapter: Number(currentChapter.chapter),
    verse: Number.isInteger(verse) && verse > 0 ? verse : null,
    translation: String(currentChapter.translation?.id || selectedTranslationId() || "")
      .trim()
      .toLowerCase(),
    updatedAt: new Date().toISOString(),
  };
}

function rememberReaderLocation(verseNumber) {
  const location = readerLocationPayload(verseNumber);
  if (!location) {
    return;
  }
  const tab = activeReaderTab();
  if (tab) {
    tab.book = location.book;
    tab.chapter = location.chapter;
    tab.translation = location.translation || tab.translation;
    tab.verse = location.verse;
    tab.updatedAt = location.updatedAt;
    persistReaderTabs();
  }
  pendingReaderLocation = location;
  try {
    localStorage.setItem(READER_LOCATION_STORAGE_KEY, JSON.stringify(location));
  } catch (_error) {
    // IndexedDB below is the durable local-storage path when localStorage is blocked.
  }
  if (readerLocationSaveTimer) {
    window.clearTimeout(readerLocationSaveTimer);
  }
  readerLocationSaveTimer = window.setTimeout(flushReaderLocationPersistence, 250);
}

function flushReaderLocationPersistence() {
  if (readerLocationSaveTimer) {
    window.clearTimeout(readerLocationSaveTimer);
    readerLocationSaveTimer = null;
  }
  const location = pendingReaderLocation;
  const tabs = pendingReaderTabsPersistence;
  pendingReaderLocation = null;
  pendingReaderTabsPersistence = null;
  const offlineDb = window.BHFOfflineDB;
  if (!offlineDb || typeof offlineDb.put !== "function") {
    return;
  }
  const writes = [];
  if (location) {
    writes.push(
      offlineDb.put("metadata", {
        id: READER_LOCATION_METADATA_ID,
        updatedAt: location.updatedAt,
        cachedAt: location.updatedAt,
        payload: location,
      }),
    );
  }
  if (tabs) {
    writes.push(
      offlineDb.put("metadata", {
        id: READER_TABS_METADATA_ID,
        updatedAt: tabs.updatedAt,
        cachedAt: tabs.updatedAt,
        payload: tabs,
      }),
    );
  }
  void Promise.all(writes).catch(() => undefined);
}

function readerReadingViewport(reader) {
  if (!reader) {
    return null;
  }
  const rect = reader.getBoundingClientRect();
  const internallyScrolling = reader.scrollHeight > reader.clientHeight + 1;
  if (internallyScrolling) {
    if (rect.bottom < 0 || rect.top > window.innerHeight) {
      return null;
    }
    const top = Math.max(0, rect.top);
    const bottom = Math.min(window.innerHeight, rect.bottom);
    if (bottom <= top) {
      return null;
    }
    return {top, bottom, line: top + (bottom - top) / 2, internallyScrolling};
  }
  return {
    top: 0,
    bottom: window.innerHeight,
    line: window.innerHeight / 2,
    internallyScrolling,
  };
}

function getVisibleReaderVerse() {
  const reader = activeReaderPane();
  if (!reader || !currentChapter) {
    return null;
  }
  const viewport = readerReadingViewport(reader);
  if (!viewport) {
    return null;
  }
  let closestVerse = null;
  let closestDistance = Number.POSITIVE_INFINITY;
  for (const verse of reader.querySelectorAll("[data-verse]")) {
    const rect = verse.getBoundingClientRect();
    if (rect.bottom <= viewport.top || rect.top >= viewport.bottom) {
      continue;
    }
    const verseNumber = Number(verse.dataset.verse || 0);
    if (rect.top <= viewport.line && viewport.line <= rect.bottom) {
      return verseNumber || null;
    }
    const distance = Math.min(
      Math.abs(rect.top - viewport.line),
      Math.abs(rect.bottom - viewport.line),
    );
    if (distance < closestDistance) {
      closestDistance = distance;
      closestVerse = verseNumber;
    }
  }
  return closestVerse || null;
}

function rememberVisibleReaderVerse() {
  const position = typeof currentReaderReadingPosition === "function"
    ? currentReaderReadingPosition()
    : null;
  const verse = position?.verse || getVisibleReaderVerse();
  if (verse) {
    const tab = activeReaderTab();
    if (tab && position?.verse === verse) {
      tab.verseOffset = position.offset;
    }
    rememberReaderLocation(verse);
  }
}

function normalizeRecentPassagesPayload(value) {
  const payload = value?.payload || value;
  const nav = window.BHFReaderNavigation;
  if (nav && typeof nav.normalizeRecentPassages === "function") {
    return nav.normalizeRecentPassages(payload, RECENT_PASSAGES_LIMIT);
  }
  return [];
}

function readLocalRecentPassages() {
  try {
    return normalizeRecentPassagesPayload(
      JSON.parse(localStorage.getItem(RECENT_PASSAGES_STORAGE_KEY) || "null"),
    );
  } catch (_error) {
    return [];
  }
}

async function loadSavedRecentPassages() {
  const localPassages = readLocalRecentPassages();
  const offlineDb = window.BHFOfflineDB;
  let storedPassages = [];
  if (offlineDb && typeof offlineDb.get === "function") {
    try {
      const record = await offlineDb.get("metadata", RECENT_PASSAGES_METADATA_ID);
      storedPassages = normalizeRecentPassagesPayload(record);
    } catch (_error) {
      // localStorage remains available if IndexedDB is unavailable or corrupt.
    }
  }
  if (!storedPassages.length) {
    return localPassages;
  }
  if (!localPassages.length) {
    return storedPassages;
  }
  const localTime = Date.parse(localPassages[0]?.updatedAt) || 0;
  const storedTime = Date.parse(storedPassages[0]?.updatedAt) || 0;
  return storedTime > localTime ? storedPassages : localPassages;
}

function persistRecentPassages() {
  const payload = {
    version: 1,
    updatedAt: new Date().toISOString(),
    passages: recentPassages,
  };
  try {
    localStorage.setItem(RECENT_PASSAGES_STORAGE_KEY, JSON.stringify(payload));
  } catch (_error) {
    // IndexedDB below is the durable local-storage path when localStorage is blocked.
  }
  const offlineDb = window.BHFOfflineDB;
  if (offlineDb && typeof offlineDb.put === "function") {
    void offlineDb.put("metadata", {
      id: RECENT_PASSAGES_METADATA_ID,
      updatedAt: payload.updatedAt,
      cachedAt: payload.updatedAt,
      payload,
    }).catch(() => undefined);
  }
}

function recordRecentPassage(book, chapter, verseStart = null, verseEnd = null, selectedVerses = null) {
  const nav = window.BHFReaderNavigation;
  if (!nav || typeof nav.recordRecentPassage !== "function") {
    return;
  }
  const entry = {
    book: String(book || "").trim(),
    chapter: Number(chapter),
    verseStart: verseStart ? Number(verseStart) : null,
    verseEnd: verseEnd ? Number(verseEnd) : null,
    selectedVerses: Array.isArray(selectedVerses) && selectedVerses.length
      ? selectedVerses
      : null,
  };
  if (!entry.book || !Number.isInteger(entry.chapter) || entry.chapter < 1) {
    return;
  }
  recentPassages = nav.recordRecentPassage(
    recentPassages,
    entry,
    RECENT_PASSAGES_LIMIT,
  );
  persistRecentPassages();
  renderRecentPassages();
}

function renderRecentPassages() {
  const emptyStates = typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-recent-passages-empty]"))
    : [];
  emptyStates.forEach((state) => { state.hidden = recentPassages.length > 0; });
  const hosts = typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-recent-passages]"))
    : [document.querySelector("[data-recent-passages]")].filter(Boolean);
  for (const host of hosts) {
    const list = host.querySelector("[data-recent-passages-list]");
    if (!list) continue;
    list.replaceChildren();
    host.hidden = recentPassages.length === 0;
    for (const entry of recentPassages) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "reader-recent-item";
      button.dataset.recentPassage = "true";
      button.dataset.reference = entry.reference;
      button.textContent = entry.reference;
      button.title = `Read ${entry.reference}`;
      button.setAttribute("aria-label", `Open recent passage ${entry.reference}`);
      list.appendChild(button);
    }
  }
}

async function handleRecentPassageClick(event) {
  const button = event.target.closest("[data-recent-passage]");
  if (!button) {
    return;
  }
  event.preventDefault();
  const reference = button.dataset.reference || "";
  if (!reference) {
    return;
  }
  await navigateFromReference(reference, {source: "recent"});
}

async function initializeReader() {
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  const translationSelect = document.querySelector("[data-reader-translation]");
  const translationImportButtons = Array.from(
    document.querySelectorAll("[data-reader-translation-import]"),
  );
  const reader = document.querySelector("#chapter-reader");
  if (!bookSelect || !chapterSelect || !reader) {
    return;
  }

  const defaultBook = reader.dataset.defaultBook || bookSelect.value || "John";
  if (!bookSelect.value && defaultBook) {
    bookSelect.value = defaultBook;
  }
  const initialBookChoice = bookSelect.value;
  const initialBookChanged = Boolean(initialBookChoice && initialBookChoice !== defaultBook);
  bookSelect.disabled = true;
  chapterSelect.disabled = true;

  recentPassages = await loadSavedRecentPassages();
  renderRecentPassages();

  const savedTabs = await loadSavedReaderTabs();
  if (savedTabs) {
    readerTabs = savedTabs.tabs;
    activeReaderTabId = savedTabs.activeTabId;
  } else {
    const initialTab = normalizeReaderTab({
      id: createReaderTabId(),
      book: bookSelect.value || defaultBook,
      chapter: reader.dataset.defaultChapter || 1,
      translation: readLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY) || readerDefaultTranslationId(),
    });
    readerTabs = initialTab ? [initialTab] : [];
    activeReaderTabId = initialTab?.id || null;
  }
  const activeTab = activeReaderTab();
  if (activeTab && initialBookChanged) {
    activeTab.book = initialBookChoice;
    activeTab.chapter = Number(reader.dataset.defaultChapter || 1);
    activeTab.data = null;
    activeTab.selection = null;
    activeTab.verse = null;
  } else {
    const restoredBook = resolveReaderBookValue(activeTab?.book, bookSelect);
    if (restoredBook && activeTab) {
      activeTab.book = restoredBook;
    } else if (activeTab) {
      activeTab.book = bookSelect.value || defaultBook;
      activeTab.chapter = Number(reader.dataset.defaultChapter || 1);
      activeTab.data = null;
      activeTab.selection = null;
      activeTab.verse = null;
    }
  }
  populateChapterOptions(bookSelect, chapterSelect);
  readerTabs = readerTabs.map((tab) => {
    const resolvedBook = resolveReaderBookValue(tab.book, bookSelect) || defaultBook;
    const bookOption = Array.from(bookSelect.options).find(
      (option) => option.value === resolvedBook,
    );
    const chapterCount = Number(bookOption?.dataset.chapters || 1);
    const chapter = Math.min(Math.max(Number(tab.chapter) || 1, 1), chapterCount);
    return {
      ...tab,
      book: resolvedBook,
      chapter,
      data: null,
    };
  });
  activeReaderTabId = activeReaderTab()?.id || readerTabs[0]?.id || null;
  if (!chapterSelect.options.length) {
    reader.innerHTML = `<p class="empty">No chapter data is available for ${escapeHtml(bookSelect.value || defaultBook)}.</p>`;
    return;
  }
  if (activeTab) {
    activeTab.chapter = Number(resolveReaderChapterValue(
      activeTab.chapter,
      chapterSelect,
      reader.dataset.defaultChapter || chapterSelect.options[0].value || "1",
    ));
  }
  const defaultChapter = resolveReaderChapterValue(
    activeTab?.chapter,
    chapterSelect,
    reader.dataset.defaultChapter || chapterSelect.options[0].value || "1",
  );
  chapterSelect.value = defaultChapter;
  if (translationSelect) {
    try {
      translationCatalogState = await loadTranslationState("/api/translations");
    } catch (_error) {
      translationCatalogState = null;
    }
    if (
      translationCatalogState?.default_translation &&
      !readLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY) &&
      !savedTabs
    ) {
      setSelectedTranslationId(translationCatalogState.default_translation);
    }
    syncTranslationSelectOptions();
    if (activeTab && !installedTranslationIds().has(activeTab.translation)) {
      activeTab.translation = selectedTranslationId();
    }
    translationSelect.value = activeTab?.translation || selectedTranslationId();
  }
  syncReaderControlsToActiveTab();
  renderReaderTabs();
  const initialReaderTab = activeReaderTab();
  await loadReaderChapter(
    initialReaderTab?.book || bookSelect.value || defaultBook,
    initialReaderTab?.chapter || chapterSelect.value || defaultChapter,
    {
      tabId: initialReaderTab?.id,
      translation: initialReaderTab?.translation,
      persistLocation: false,
    },
  );
  void preloadRestoredReaderTabs(initialReaderTab?.id);

  bookSelect.addEventListener("change", async () => {
    const tab = activeReaderTab();
    if (tab) {
      tab.book = bookSelect.value;
      tab.chapter = 1;
      tab.data = null;
      tab.selection = null;
      tab.verse = null;
    }
    populateChapterOptions(bookSelect, chapterSelect);
    chapterSelect.value = "1";
    await loadReaderChapter(bookSelect.value, chapterSelect.value);
    if (
      currentChapter
      && String(currentChapter.book) === String(bookSelect.value)
      && Number(currentChapter.chapter) === Number(chapterSelect.value)
    ) {
      recordRecentPassage(currentChapter.book, currentChapter.chapter);
    }
  });
  chapterSelect.addEventListener("change", async () => {
    const tab = activeReaderTab();
    if (tab) {
      tab.chapter = Number(chapterSelect.value || 1);
      tab.data = null;
      tab.selection = null;
      tab.verse = null;
    }
    await loadReaderChapter(bookSelect.value, chapterSelect.value);
    if (
      currentChapter
      && String(currentChapter.book) === String(bookSelect.value)
      && Number(currentChapter.chapter) === Number(chapterSelect.value)
    ) {
      recordRecentPassage(currentChapter.book, currentChapter.chapter);
    }
  });
  if (translationSelect) {
    translationSelect.addEventListener("change", async () => {
      const requestedTranslation = String(
        translationSelect.value || readerDefaultTranslationId(),
      ).toLowerCase();
      const previousTranslation = selectedTranslationId();
      try {
        const tab = activeReaderTab();
        if (tab) {
          const readingPosition = currentReaderReadingPosition();
          if (readingPosition) {
            tab.verse = readingPosition.verse;
            tab.verseOffset = readingPosition.offset;
          }
          tab.translation = requestedTranslation;
          tab.data = null;
        }
        readerNavigationToken += 1;
        await persistReaderDefaultTranslation(requestedTranslation);
        await loadReaderChapter(bookSelect.value, chapterSelect.value);
      } catch (error) {
        const tab = activeReaderTab();
        if (tab) {
          tab.translation = previousTranslation;
        }
        setSelectedTranslationId(previousTranslation);
        translationSelect.value = previousTranslation;
        renderChapter(null);
        const errorPane = activeReaderPane();
        if (errorPane) {
          errorPane.innerHTML = errorHtml(
            error.message || "Could not update translation.",
          );
        }
      }
    });
  }
  for (const translationImportButton of translationImportButtons) {
    translationImportButton.addEventListener("click", async () => {
      const insideSettingsSheet = Boolean(
        translationImportButton.closest("[data-reader-controls-sheet]"),
      );
      if (insideSettingsSheet) {
        closeReaderControlsSheet();
      }
      await openTranslationImportDialog();
    });
  }
  const translationManageButtons = Array.from(
    document.querySelectorAll("[data-reader-translation-manage]"),
  );
  for (const translationManageButton of translationManageButtons) {
    translationManageButton.addEventListener("click", async (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (translationManageButton.closest("[data-reader-controls-sheet]")) {
        closeReaderControlsSheet();
      }
      closeReaderSearchPanel();
      closeReaderLibraryPanel();
      await openTranslationSelector(translationManageButton);
    });
  }
  const readerTabList = document.querySelector("[data-reader-tab-list]");
  if (readerTabList) {
    readerTabList.addEventListener("click", handleReaderTabInteraction);
    readerTabList.addEventListener("keydown", (event) => {
      if (event.target.matches("[data-reader-tab-select]")) {
        handleReaderTabKeydown(event);
      }
    });
  }
  const newReaderTab = document.querySelector("[data-reader-new-tab]");
  if (newReaderTab) {
    newReaderTab.addEventListener("click", () => {
      void openNewReaderTab();
    });
  }
  document.addEventListener("selectionchange", updateSelectionFromDocument);
  window.addEventListener("scroll", rememberVisibleReaderVerse, {passive: true});
  reader.addEventListener("pointerdown", handleReaderPointerDown, {passive: true});
  window.addEventListener("pointermove", handleReaderPointerMove, {passive: true});
  window.addEventListener("pointerup", handleReaderPointerUp, {passive: true});
  window.addEventListener("pointercancel", handleReaderPointerCancel, {passive: true});
  window.addEventListener("blur", resetReaderTapGesture);
  reader.addEventListener("click", handleReaderActionButtonClick);
  reader.addEventListener("click", handleTranslationSelectorClick);
  document.addEventListener("click", handleChapterNavigationClick);
  const searchForm = document.querySelector("[data-bible-search]");
  const recentPassagesHosts = typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-recent-passages]"))
    : [document.querySelector("[data-recent-passages]")].filter(Boolean);
  for (const recentPassagesHost of recentPassagesHosts) {
    recentPassagesHost.addEventListener("click", handleRecentPassageClick);
  }
  const searchResultsBody = document.querySelector(
    "#reader-search-results-body",
  );
  if (searchForm) {
    searchForm.addEventListener("submit", submitBibleSearch);
    const queryInput = searchForm.querySelector("[name='query']");
    if (queryInput && typeof syncBibleSearchClearState === "function") {
      queryInput.addEventListener("input", syncBibleSearchClearState);
      syncBibleSearchClearState();
    }
    const clearButton = searchForm.querySelector("[data-search-clear]");
    if (clearButton) {
      clearButton.addEventListener("click", clearBibleSearchResults);
    }
  }
  if (searchResultsBody) {
    searchResultsBody.addEventListener("click", handleBibleSearchResultAction);
  }
  const addNoteButton = document.querySelector("[data-add-note]");
  if (addNoteButton) {
    addNoteButton.addEventListener("click", openNoteEditor);
    addNoteButton.disabled = false;
  }
  document.querySelectorAll("[data-new-note]").forEach((button) => {
    button.addEventListener("click", () => openNoteEditor());
  });
  document.querySelectorAll("[data-notes-view]").forEach((button) => {
    button.addEventListener("click", () => {
      void showNotesView(button.dataset.notesView);
    });
  });
  updateNotesViewControls();
  const attachNoteSelection = document.querySelector("[data-attach-note-selection]");
  if (attachNoteSelection) {
    attachNoteSelection.addEventListener("click", attachCurrentSelectionToNote);
  }
  const clearNoteReferenceButton = document.querySelector("[data-clear-note-reference]");
  if (clearNoteReferenceButton) {
    clearNoteReferenceButton.addEventListener("click", clearNoteReference);
  }
  const noteEditor = document.querySelector("#note-editor");
  if (noteEditor) {
    noteEditor.addEventListener("submit", saveNote);
  }
  const cancelNote = document.querySelector("[data-cancel-note]");
  if (cancelNote) {
    cancelNote.addEventListener("click", closeNoteEditor);
  }
  document.addEventListener("bhf:map-panel-opened", () => {
    activateAppSection("explore");
    activateWorkspaceTab("maps");
  });
  document.addEventListener("bhf:map-panel-closed", () => {
    syncMapWorkspaceEmptyState();
    closeWorkspaceDrawer();
  });
  wireAnswerPanelControls(document.querySelector("#answer-panel"));
  wireSaveStudyButtons(document);
  syncMapWorkspaceEmptyState();
  bookSelect.disabled = false;
  chapterSelect.disabled = false;
  document.documentElement.dataset.readerReady = "true";
}

function handleChapterNavigationClick(event) {
  const button = event.target.closest(
    "[data-next-chapter], [data-prev-chapter]",
  );
  if (!button) {
    return;
  }
  activateReaderPaneForElement(button);
  if (button.matches("[data-prev-chapter]")) {
    goToPreviousChapter();
    return;
  }
  goToNextChapter();
}

function initializeWorkspaceTabs() {
  const workspace = document.querySelector("[data-workspace-tabs]");
  if (!workspace) {
    return;
  }
  const tabs = Array.from(workspace.querySelectorAll("[data-workspace-tab]"));
  const defaultTab = workspace.dataset.defaultTab || "commentary";
  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activateWorkspaceTab(tab.dataset.workspaceTab);
    });
    tab.addEventListener("keydown", (event) =>
      handleWorkspaceTabKeydown(
        event,
        tabs.filter((candidate) => !candidate.hidden),
      ),
    );
  }
  setActiveWorkspaceTab(defaultTab);
}

function initializeAppNavigation() {
  const dock = document.querySelector("[data-app-dock]");
  const buttons = Array.from(
    dock?.querySelectorAll("[data-app-section]") || [],
  );
  if (!dock || buttons.length === 0) {
    return;
  }

  const initialSection = resolveInitialAppSection(readAppSectionPreference());
  activateAppSection(initialSection, {
    persist: false,
    focusReader: false,
  });

  for (const button of buttons) {
    button.addEventListener("click", () => {
      const section = button.dataset.appSection || "bible";
      activateAppSection(section);
    });
  }

  document.addEventListener("bhf:workspace-tab-changed", (event) => {
    const tabId = event.detail?.tabId;
    rememberWorkspaceSubtab(tabId);
    if (window.BHFStudyCompanion) {
      return;
    }
    const nextSection = appSectionFromWorkspaceTab(tabId);
    if (nextSection) {
      activateAppSection(nextSection);
    }
  });

  window.addEventListener("resize", handleAppViewportChange);
  window.addEventListener("scroll", scheduleAppDockVisibilityUpdate, {
    passive: true,
  });
  scheduleAppDockVisibilityUpdate();
}

function initializeWorkspaceBridge() {
  if (typeof window === "undefined") {
    return;
  }
  window.BHFWorkspace = {};
  window.BHFReader = {
    navigateToPassage,
    navigateFromReference,
    openPassageReference,
    getStudySelection: () => window.BHFStudySelection?.getState?.() || null,
    getNavigationState: () => {
      saveCurrentReaderTabState();
      const tab = activeReaderTab();
      return tab ? {tabId: tab.id, verse: tab.verse || null, verseOffset: tab.verseOffset ?? null} : null;
    },
    selectTab: async (tabId) => {
      const normalized = String(tabId || "");
      if (!normalized || activeReaderTabId === normalized) return Boolean(activeReaderTab());
      return await selectReaderTab(normalized, {preserveNavigation: true});
    },
    restoreReadingPosition: (state = {}) => {
      const tab = activeReaderTab();
      const verse = Number(state.verse || 0);
      if (!tab || !Number.isInteger(verse) || verse < 1) return false;
      const offset = Number(state.verseOffset);
      tab.verse = verse;
      tab.verseOffset = Number.isFinite(offset) ? Math.min(0.9, Math.max(0.1, offset)) : 0.5;
      persistReaderTabs();
      return scrollToVerseWithOffset(tab.verse, tab.verseOffset, "auto");
    },
    captureReadingAnchor: () => captureVisibleReaderAppearanceAnchor(),
    restoreReadingAnchor: (anchor) => restoreReaderAppearanceAnchor(anchor),
    loadChapterData: loadReaderChapterData,
  };
  window.BHFStudyActions = {
    perform: performCompanionStudyAction,
    openWorkspaceTab: activateWorkspaceTab,
    openCanonicalQuery,
    loadReadableTranslations,
    openTranslationManager: openTranslationSelector,
    savePassage: saveSelectedPassage,
    getSavedStudies: getSavedStudiesForSelection,
    syncAskSelection: syncAskFields,
    openLexicon: openLexiconWorkspace,
    openLexicalEntry,
    openLexicalConcordance,
    openTokenWordStudy,
  };
  window.addEventListener("popstate", handleLexiconHistoryNavigation);
}

function activateAppSection(sectionId, options = {}) {
  const nextSection = normalizeAppSection(sectionId);
  appSection = nextSection;
  document.body.dataset.appSection = nextSection;
  if (
    nextSection !== "bible" &&
    document.body.classList.contains("reader-mode")
  ) {
    // Reader mode is an immersive Bible view. Leave it when the user opens
    // another app section so that the section's controls remain usable.
    applyReaderMode(false, {persist: false});
  }
  syncAppDockState(nextSection);
  syncWorkspaceTabsForSection(nextSection);

  if (options.persist !== false) {
    persistAppSection(nextSection);
  }

  if (isCompactViewport()) {
    applyCompactSectionLayout(nextSection);
  } else {
    applyDesktopSectionLayout(nextSection, options);
  }
  scheduleAppDockVisibilityUpdate();
}

function ensureExploreMapBrowserOpen() {
  const panel = document.querySelector("#map-panel");
  if (panel && !panel.hidden) {
    return;
  }
  openMapPanel({mode: "browse"});
}

function syncAppDockState(sectionId) {
  const activeSection = normalizeAppSection(sectionId || appSection || "bible");
  document.querySelectorAll("[data-app-section]").forEach((button) => {
    const isActive = button.dataset.appSection === activeSection;
    button.classList.toggle("is-active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
}

function applyCompactSectionLayout(sectionId) {
  if (sectionId === "bible") {
    applyWorkspaceExpansion(false);
    closeWorkspaceDrawer();
    return;
  }

  applyWorkspaceMinimized(false);
  restoreMinimizedWorkspaceTab();
  setWorkspaceDrawerOpen(true);
}

function applyDesktopSectionLayout(sectionId, options = {}) {
  closeWorkspaceDrawer();
  if (sectionId === "bible") {
    applyWorkspaceExpansion(false);
    if (options.focusReader !== false) {
      focusReaderArea();
    }
    return;
  }

  if (document.body.classList.contains("reader-mode")) {
    applyReaderMode(false, {persist: false});
  }
  applyWorkspaceMinimized(false);
  restoreMinimizedWorkspaceTab();
  applyWorkspaceExpansion(false);
}

function handleAppViewportChange() {
  const nextSection = normalizeAppSection(
    appSection || readAppSectionPreference() || "bible",
  );
  activateAppSection(nextSection, {
    persist: false,
    focusReader: false,
  });
  scheduleAppDockVisibilityUpdate();
}

function scheduleAppDockVisibilityUpdate() {
  if (appDockScrollFrame !== null) {
    return;
  }
  appDockScrollFrame = window.requestAnimationFrame(() => {
    appDockScrollFrame = null;
    updateAppDockVisibilityForScroll();
  });
}

function updateAppDockVisibilityForScroll() {
  const dock = document.querySelector("[data-app-dock]");
  if (!dock) {
    return;
  }

  const scrollingElement =
    document.scrollingElement || document.documentElement;
  const maxScroll = Math.max(
    0,
    scrollingElement.scrollHeight - window.innerHeight,
  );
  const scrollTop = Math.max(
    window.scrollY || window.pageYOffset || 0,
    scrollingElement.scrollTop || 0,
  );
  const shouldHideDock =
    isCompactViewport() &&
    maxScroll > APP_DOCK_BOTTOM_HIDE_THRESHOLD_PX &&
    scrollTop >= maxScroll - APP_DOCK_BOTTOM_HIDE_THRESHOLD_PX;

  document.body.classList.toggle("app-dock-hidden-at-bottom", shouldHideDock);
  dock.toggleAttribute("inert", shouldHideDock);
  if (shouldHideDock) {
    dock.setAttribute("aria-hidden", "true");
    if (dock.contains(document.activeElement)) {
      document.activeElement.blur();
    }
  } else {
    dock.removeAttribute("aria-hidden");
  }
}

function focusReaderArea() {
  const reader = document.querySelector(".reader-column");
  if (!reader) {
    return;
  }
  reader.scrollIntoView({block: "start", behavior: "smooth"});
}

function appSectionFromWorkspaceTab(tabId) {
  if (!tabId) {
    return null;
  }
  if (tabId === "commentary") {
    return "bible";
  }
  if (tabId === "ask" || tabId === "lexicon" || tabId === "context") {
    return "ask";
  }
  if (["notes", "highlights", "saved", "recent"].includes(tabId)) {
    return "notes";
  }
  if (tabId === "maps" || tabId === "journey") {
    return "explore";
  }
  return null;
}

function appSectionToWorkspaceTab(sectionId) {
  const normalized = normalizeAppSection(sectionId);
  if (normalized === "bible") {
    return "commentary";
  }
  if (normalized === "ask") {
    const currentWorkspaceTab = getCurrentWorkspaceTab();
    if (currentWorkspaceTab === "ask" || currentWorkspaceTab === "lexicon" || currentWorkspaceTab === "context") {
      return currentWorkspaceTab;
    }
    return lastAskWorkspaceTab || "ask";
  }
  if (normalized === "notes") {
    const currentWorkspaceTab = getCurrentWorkspaceTab();
    if (
      currentWorkspaceTab === "notes" ||
      currentWorkspaceTab === "highlights" ||
      currentWorkspaceTab === "saved" ||
      currentWorkspaceTab === "recent"
    ) {
      return currentWorkspaceTab;
    }
    return lastNotesWorkspaceTab || "notes";
  }
  if (normalized === "explore") {
    const currentWorkspaceTab = getCurrentWorkspaceTab();
    if (currentWorkspaceTab === "maps" || currentWorkspaceTab === "journey" || currentWorkspaceTab === "ask") {
      return currentWorkspaceTab;
    }
    return lastExploreWorkspaceTab || "maps";
  }
  return normalized === "bible" ? null : normalized;
}

function rememberWorkspaceSubtab(tabId) {
  if (tabId === "ask" && appSection === "explore") {
    lastExploreWorkspaceTab = tabId;
  } else if (tabId === "ask" || tabId === "lexicon" || tabId === "context") {
    lastAskWorkspaceTab = tabId;
  } else if (tabId === "notes" || tabId === "highlights" || tabId === "saved" || tabId === "recent") {
    lastNotesWorkspaceTab = tabId;
  } else if (tabId === "maps" || tabId === "journey") {
    lastExploreWorkspaceTab = tabId;
  }
}

function getCurrentWorkspaceTab() {
  const activeTab = document.querySelector(
    ".workspace-tab[aria-selected='true']",
  );
  return activeTab?.dataset.workspaceTab || null;
}

function normalizeAppSection(sectionId) {
  const normalized = String(sectionId || "bible").toLowerCase();
  if (normalized === "studies") return "notes";
  if (normalized === "maps" || normalized === "journey") {
    return "explore";
  }
  if (["bible", "ask", "notes", "explore"].includes(normalized)) {
    return normalized;
  }
  return "bible";
}

function isCompactViewport() {
  return window.matchMedia(`(max-width: ${TABLET_BREAKPOINT}px)`).matches;
}

function readAppSectionPreference() {
  try {
    const saved = window.localStorage.getItem(APP_SECTION_STORAGE_KEY);
    const legacySaved = window.localStorage.getItem(
      LEGACY_MOBILE_SECTION_STORAGE_KEY,
    );
    return normalizeAppSection(saved || legacySaved || "bible");
  } catch (_error) {
    return "bible";
  }
}

function persistAppSection(sectionId) {
  try {
    window.localStorage.setItem(
      APP_SECTION_STORAGE_KEY,
      normalizeAppSection(sectionId),
    );
  } catch (_error) {
    // Ignore storage errors in restricted environments.
  }
}

function resolveInitialAppSection(savedSection) {
  const saved = normalizeAppSection(savedSection || "bible");
  return saved;
}

function initializeTheme() {
  const toggles = Array.from(document.querySelectorAll("[data-theme-toggle]"));
  if (toggles.length === 0) {
    return;
  }
  const savedTheme = readThemePreference();
  applyTheme(savedTheme, {persist: false});
  for (const toggle of toggles) {
    toggle.addEventListener("click", toggleTheme);
  }
}

function initializeReaderMode() {
  initializeReaderSpeechControls();
  const toggles = Array.from(
    document.querySelectorAll("[data-reader-mode-toggle]"),
  );
  if (toggles.length === 0) {
    return;
  }
  const savedMode = readReaderModePreference();
  applyReaderMode(savedMode, {persist: false});
  for (const toggle of toggles) {
    toggle.addEventListener("click", toggleReaderMode);
  }

  const reader = document.querySelector("#chapter-reader");
  if (reader) {
    reader.addEventListener("click", handleReaderSurfaceTap);
  }
  document.addEventListener("keydown", handleReaderModeKeydown);
}

function supportsReaderSpeech() {
  return Boolean(
    window.speechSynthesis &&
    typeof window.speechSynthesis.speak === "function" &&
    typeof window.SpeechSynthesisUtterance === "function",
  );
}

function supportsReaderMediaSession() {
  return Boolean("mediaSession" in navigator && navigator.mediaSession);
}

function readerSpeechVoiceKey(voice) {
  return String(voice?.voiceURI || `${voice?.name || ""}|${voice?.lang || ""}`);
}

function readReaderSpeechRate() {
  try {
    const saved = Number(window.localStorage.getItem(READER_SPEECH_RATE_STORAGE_KEY));
    if (READER_SPEECH_RATES.has(saved)) {
      return saved;
    }
  } catch (_error) {
    // Use the default rate when storage is unavailable.
  }
  return READER_SPEECH_DEFAULT_RATE;
}

function saveReaderSpeechRate(rate) {
  if (!READER_SPEECH_RATES.has(rate)) {
    return READER_SPEECH_DEFAULT_RATE;
  }
  try {
    window.localStorage.setItem(READER_SPEECH_RATE_STORAGE_KEY, String(rate));
  } catch (_error) {
    // The in-memory selection still applies in restricted environments.
  }
  return rate;
}

function readReaderSpeechAutoNextPreference() {
  try {
    const saved = window.localStorage.getItem(READER_SPEECH_AUTO_NEXT_STORAGE_KEY);
    if (saved === "on" || saved === "off") {
      return saved === "on";
    }
  } catch (_error) {
    // Use the default when storage is unavailable.
  }
  return READER_SPEECH_DEFAULT_AUTO_NEXT;
}

function saveReaderSpeechAutoNextPreference(enabled) {
  const nextEnabled = Boolean(enabled);
  try {
    window.localStorage.setItem(
      READER_SPEECH_AUTO_NEXT_STORAGE_KEY,
      nextEnabled ? "on" : "off",
    );
  } catch (_error) {
    // The in-memory selection still applies in restricted environments.
  }
  return nextEnabled;
}

function selectedReaderSpeechVoice() {
  if (readerSpeechVoicePreference === undefined) {
    try {
      readerSpeechVoicePreference =
        window.localStorage.getItem(READER_SPEECH_VOICE_STORAGE_KEY) || "";
    } catch (_error) {
      readerSpeechVoicePreference = "";
    }
  }
  const voiceKey = readerSpeechVoicePreference;
  if (!voiceKey || !supportsReaderSpeech()) {
    return null;
  }
  return window.speechSynthesis
    .getVoices()
    .find((voice) => readerSpeechVoiceKey(voice) === voiceKey) || null;
}

function refreshReaderSpeechVoices() {
  const voiceSelect = document.querySelector("[data-reader-speech-voice]");
  if (!voiceSelect || !supportsReaderSpeech()) {
    return;
  }
  const voices = window.speechSynthesis
    .getVoices()
    .slice()
    .sort((left, right) => {
      const leftLabel = `${left.lang} ${left.name}`;
      const rightLabel = `${right.lang} ${right.name}`;
      return leftLabel.localeCompare(rightLabel);
    });
  const savedVoice = selectedReaderSpeechVoice();
  voiceSelect.innerHTML = "";
  const automatic = document.createElement("option");
  automatic.value = "";
  automatic.textContent = "Default voice";
  voiceSelect.appendChild(automatic);
  for (const voice of voices) {
    const option = document.createElement("option");
    option.value = readerSpeechVoiceKey(voice);
    option.textContent = `${voice.name} (${voice.lang})${voice.default ? " — default" : ""}`;
    voiceSelect.appendChild(option);
  }
  voiceSelect.value = savedVoice ? readerSpeechVoiceKey(savedVoice) : "";
}

function changeReaderSpeechVoice(event) {
  const voiceKey = String(event.target.value || "");
  readerSpeechVoicePreference = voiceKey;
  try {
    if (voiceKey) {
      window.localStorage.setItem(READER_SPEECH_VOICE_STORAGE_KEY, voiceKey);
    } else {
      window.localStorage.removeItem(READER_SPEECH_VOICE_STORAGE_KEY);
    }
  } catch (_error) {
    // The selected voice still applies for the current browser session.
  }
  if (readerSpeechState !== "idle") {
    startReaderSpeechAtIndex(readerSpeechVerseIndex || 0);
  }
}

function readerSpeechElements() {
  return {
    controls: document.querySelector("[data-reader-speech-controls]"),
    listen: document.querySelector("[data-reader-speech-listen]"),
    pause: document.querySelector("[data-reader-speech-pause]"),
    stop: document.querySelector("[data-reader-speech-stop]"),
    rate: document.querySelector("[data-reader-speech-rate]"),
    voice: document.querySelector("[data-reader-speech-voice]"),
    autoNext: document.querySelector("[data-reader-speech-auto-next]"),
    status: document.querySelector("[data-reader-speech-status]"),
  };
}

function initializeReaderSpeechControls() {
  const {controls, listen, pause, stop, rate, voice, autoNext} = readerSpeechElements();
  if (!controls || !listen || !pause || !stop || !rate || !voice || !autoNext) {
    return;
  }
  controls.hidden = false;
  rate.value = String(readReaderSpeechRate());
  autoNext.checked = readReaderSpeechAutoNextPreference();
  listen.addEventListener("click", startReaderSpeech);
  pause.addEventListener("click", toggleReaderSpeechPause);
  stop.addEventListener("click", stopReaderSpeech);
  rate.addEventListener("change", changeReaderSpeechRate);
  voice.addEventListener("change", changeReaderSpeechVoice);
  autoNext.addEventListener("change", (event) =>
    saveReaderSpeechAutoNextPreference(event.target.checked),
  );
  refreshReaderSpeechVoices();
  if (supportsReaderSpeech()) {
    if (typeof window.speechSynthesis.addEventListener === "function") {
      window.speechSynthesis.addEventListener("voiceschanged", refreshReaderSpeechVoices);
    } else {
      window.speechSynthesis.onvoiceschanged = refreshReaderSpeechVoices;
    }
  }
  initializeReaderMediaSession();
  updateReaderSpeechControls();
  readerSpeechControlsScrollAnchorY = readerSpeechScrollY();
  window.addEventListener("scroll", scheduleReaderSpeechControlsVisibilityUpdate, {
    passive: true,
  });
}

function readerSpeechScrollY() {
  const scrollingElement =
    document.scrollingElement || document.documentElement;
  return Math.max(
    window.scrollY || window.pageYOffset || 0,
    scrollingElement?.scrollTop || 0,
  );
}

function setReaderSpeechControlsScrolledAway(shouldHide) {
  const {controls} = readerSpeechElements();
  if (!controls) {
    return;
  }
  controls.classList.toggle("is-scrolled-away", shouldHide);
  controls.toggleAttribute("inert", shouldHide);
  if (shouldHide) {
    controls.setAttribute("aria-hidden", "true");
    if (controls.contains(document.activeElement)) {
      document.activeElement.blur();
    }
  } else {
    controls.removeAttribute("aria-hidden");
  }
}

function scheduleReaderSpeechControlsVisibilityUpdate() {
  if (readerSpeechControlsScrollFrame !== null) {
    return;
  }
  readerSpeechControlsScrollFrame = window.requestAnimationFrame(() => {
    readerSpeechControlsScrollFrame = null;
    updateReaderSpeechControlsVisibilityForScroll();
  });
}

function updateReaderSpeechControlsVisibilityForScroll() {
  if (!document.body.classList.contains("reader-mode")) {
    setReaderSpeechControlsScrolledAway(false);
    return;
  }

  const scrollY = readerSpeechScrollY();
  const scrollDelta = scrollY - readerSpeechControlsScrollAnchorY;
  if (scrollY <= READER_SPEECH_SHOW_SCROLL_DELTA_PX) {
    setReaderSpeechControlsScrolledAway(false);
    readerSpeechControlsScrollAnchorY = scrollY;
  } else if (scrollDelta >= READER_SPEECH_HIDE_SCROLL_DELTA_PX) {
    setReaderSpeechControlsScrolledAway(true);
    readerSpeechControlsScrollAnchorY = scrollY;
  } else if (scrollDelta <= -READER_SPEECH_SHOW_SCROLL_DELTA_PX) {
    setReaderSpeechControlsScrolledAway(false);
    readerSpeechControlsScrollAnchorY = scrollY;
  }
}

function updateReaderSpeechControls() {
  const {controls, listen, pause, stop, rate, voice, autoNext, status} = readerSpeechElements();
  if (!controls || !listen || !pause || !stop || !rate || !voice || !autoNext || !status) {
    return;
  }
  controls.hidden = false;
  const supported = supportsReaderSpeech();
  const hasVerses = Array.isArray(currentChapter?.verses) && currentChapter.verses.length > 0;
  const isPlaying = readerSpeechState === "playing";
  const isPaused = readerSpeechState === "paused";
  listen.disabled = !supported || !hasVerses || readerSpeechState !== "idle";
  pause.disabled = !supported || readerSpeechState === "idle";
  stop.disabled = !supported || readerSpeechState === "idle";
  rate.disabled = !supported;
  voice.disabled = !supported;
  autoNext.disabled = !supported;
  pause.textContent = isPaused ? "Resume" : "Pause";
  pause.setAttribute("aria-label", isPaused ? "Resume Scripture reading" : "Pause Scripture reading");
  pause.setAttribute("aria-pressed", String(isPaused));
  if (readerSpeechStatusMessage) {
    status.textContent = readerSpeechStatusMessage;
  } else if (!supported) {
    status.textContent = "Text-to-speech is not available in this browser.";
  } else if (isPlaying && Number.isInteger(readerSpeechVerseIndex)) {
    status.textContent = `Reading verse ${currentChapter.verses[readerSpeechVerseIndex]?.verse || ""}.`;
  } else if (isPaused) {
    status.textContent = "Scripture reading paused.";
  } else {
    status.textContent = "";
  }
  updateReaderMediaSession();
}

function setReaderMediaSessionAction(action, handler) {
  if (!supportsReaderMediaSession()) {
    return;
  }
  try {
    navigator.mediaSession.setActionHandler(action, handler);
  } catch (_error) {
    // Browsers expose different subsets of Media Session actions.
  }
}

function initializeReaderMediaSession() {
  if (!supportsReaderMediaSession()) {
    return;
  }
  setReaderMediaSessionAction("play", () => {
    if (readerSpeechState === "paused") {
      resumeReaderSpeech();
    } else if (readerSpeechState === "idle" && document.body.classList.contains("reader-mode")) {
      startReaderSpeech();
    }
  });
  setReaderMediaSessionAction("pause", pauseReaderSpeech);
  setReaderMediaSessionAction("stop", stopReaderSpeech);
}

function updateReaderMediaSession() {
  if (!supportsReaderMediaSession()) {
    return;
  }
  try {
    navigator.mediaSession.playbackState =
      readerSpeechState === "playing"
        ? "playing"
        : readerSpeechState === "paused"
          ? "paused"
          : "none";
    if (readerSpeechState === "idle" || !currentChapter) {
      navigator.mediaSession.metadata = null;
      return;
    }
    if (typeof window.MediaMetadata === "function") {
      const verse = currentChapter.verses?.[readerSpeechVerseIndex];
      navigator.mediaSession.metadata = new window.MediaMetadata({
        title: `${currentChapter.book} ${currentChapter.chapter}${verse ? `:${verse.verse}` : ""}`,
        artist: String(currentChapter.translation?.name || currentChapter.translation?.id || "PLAISIO"),
        album: "PLAISIO",
      });
    }
  } catch (_error) {
    // Media Session integration is optional and must never interrupt speech.
  }
}

function setReaderSpeechHighlight(verseNumber) {
  clearReaderSpeechHighlights();
  const pane = activeReaderPane();
  const verse = pane?.querySelector(`.verse[data-verse="${Number(verseNumber)}"]`);
  verse?.classList.add("is-speaking");
}

function clearReaderSpeechHighlights() {
  document
    .querySelectorAll("#chapter-reader .verse.is-speaking")
    .forEach((verse) => verse.classList.remove("is-speaking"));
}

function startReaderSpeech() {
  if (!supportsReaderSpeech() || !Array.isArray(currentChapter?.verses)) {
    readerSpeechStatusMessage = !supportsReaderSpeech()
      ? "Text-to-speech is not available in this browser."
      : "Wait for the chapter to finish loading, then try Listen again.";
    updateReaderSpeechControls();
    return;
  }
  readerSpeechStatusMessage = "";
  startReaderSpeechAtIndex(0);
}

function startReaderSpeechAtIndex(startIndex) {
  if (!supportsReaderSpeech() || !Array.isArray(currentChapter?.verses)) {
    updateReaderSpeechControls();
    return;
  }
  readerSpeechStatusMessage = "";
  stopReaderSpeech();
  readerSpeechState = "playing";
  readerSpeechVerseIndex = Math.max(0, Number(startIndex) || 0);
  const session = (readerSpeechSession += 1);
  updateReaderSpeechControls();
  speakReaderSpeechVerse(session);
}

function speakReaderSpeechVerse(session) {
  if (
    session !== readerSpeechSession ||
    readerSpeechState !== "playing" ||
    !Array.isArray(currentChapter?.verses)
  ) {
    return;
  }
  const verse = currentChapter.verses[readerSpeechVerseIndex];
  if (!verse) {
    finishReaderSpeech(session);
    return;
  }
  const utterance = new window.SpeechSynthesisUtterance();
  utterance.text = verse.text;
  utterance.rate = readReaderSpeechRate();
  const selectedVoice = selectedReaderSpeechVoice();
  if (selectedVoice) {
    utterance.voice = selectedVoice;
  }
  utterance.onend = () => {
    clearReaderSpeechStartTimer();
    if (session !== readerSpeechSession || readerSpeechState !== "playing") {
      return;
    }
    readerSpeechVerseIndex += 1;
    speakReaderSpeechVerse(session);
  };
  utterance.onstart = () => {
    clearReaderSpeechStartTimer();
  };
  utterance.onerror = (event) => {
    clearReaderSpeechStartTimer();
    if (session === readerSpeechSession) {
      const detail = String(event?.error || "unknown error").replace(/[-_]/g, " ");
      readerSpeechStatusMessage = `Speech could not start (${detail}). Try Listen again or select another voice.`;
      stopReaderSpeech({preserveStatus: true});
    }
  };
  readerSpeechUtterance = utterance;
  setReaderSpeechHighlight(verse.verse);
  updateReaderSpeechControls();
  try {
    // Some browser speech engines can remain paused after an interrupted read.
    // Resuming before queuing is harmless when the engine is already active.
    window.speechSynthesis.resume();
    window.speechSynthesis.speak(utterance);
    scheduleReaderSpeechStartCheck(session, utterance);
  } catch (_error) {
    readerSpeechStatusMessage = "Speech could not start. Try Listen again or select another voice.";
    stopReaderSpeech({preserveStatus: true});
  }
}

function clearReaderSpeechStartTimer() {
  if (readerSpeechStartTimer !== null) {
    window.clearTimeout(readerSpeechStartTimer);
    readerSpeechStartTimer = null;
  }
}

function scheduleReaderSpeechStartCheck(session, utterance) {
  clearReaderSpeechStartTimer();
  readerSpeechStartTimer = window.setTimeout(() => {
    if (
      session !== readerSpeechSession ||
      readerSpeechState !== "playing" ||
      readerSpeechUtterance !== utterance ||
      window.speechSynthesis.speaking
    ) {
      return;
    }
    readerSpeechStatusMessage = "Speech did not begin. Try Listen again or select another voice.";
    stopReaderSpeech({preserveStatus: true});
  }, 3000);
}

function pauseReaderSpeech() {
  if (!supportsReaderSpeech()) {
    return;
  }
  if (readerSpeechState === "playing") {
    window.speechSynthesis.pause();
    readerSpeechState = "paused";
  }
  updateReaderSpeechControls();
}

function resumeReaderSpeech() {
  if (!supportsReaderSpeech()) {
    return;
  }
  if (readerSpeechState === "paused") {
    window.speechSynthesis.resume();
    readerSpeechState = "playing";
  }
  updateReaderSpeechControls();
}

function toggleReaderSpeechPause() {
  if (readerSpeechState === "paused") {
    resumeReaderSpeech();
  } else {
    pauseReaderSpeech();
  }
}

function changeReaderSpeechRate(event) {
  const rate = saveReaderSpeechRate(Number(event.target.value));
  event.target.value = String(rate);
  if (readerSpeechState !== "idle") {
    startReaderSpeechAtIndex(readerSpeechVerseIndex || 0);
  }
}

function finishReaderSpeech(session) {
  if (session !== readerSpeechSession) {
    return;
  }
  readerSpeechState = "idle";
  clearReaderSpeechStartTimer();
  readerSpeechVerseIndex = null;
  readerSpeechUtterance = null;
  clearReaderSpeechHighlights();
  updateReaderSpeechControls();
  if (readReaderSpeechAutoNextPreference()) {
    const continuationToken = (readerSpeechContinuationToken += 1);
    goToNextChapter({readerSpeechContinuationToken: continuationToken});
  }
}

function stopReaderSpeech(options = {}) {
  clearReaderSpeechStartTimer();
  readerSpeechSession += 1;
  if (!options.preserveReaderSpeechContinuation) {
    readerSpeechContinuationToken += 1;
  }
  if (supportsReaderSpeech() && (readerSpeechState !== "idle" || readerSpeechUtterance)) {
    window.speechSynthesis.cancel();
  }
  readerSpeechState = "idle";
  readerSpeechVerseIndex = null;
  readerSpeechUtterance = null;
  if (!options.preserveStatus) {
    readerSpeechStatusMessage = "";
  }
  clearReaderSpeechHighlights();
  updateReaderSpeechControls();
}

function initializeWorkspaceExpansion() {
  const toggles = Array.from(
    document.querySelectorAll("[data-workspace-expand-toggle]"),
  );
  if (toggles.length === 0) {
    return;
  }
  applyWorkspaceExpansion(false);
  for (const toggle of toggles) {
    toggle.addEventListener("click", toggleWorkspaceExpansion);
  }
}

function initializeWorkspaceMinimize() {
  const workspaceToggle = document.querySelector(
    "[data-workspace-minimize-toggle]",
  );
  const dockToggle = document.querySelector("[data-workspace-dock-toggle]");
  if (!workspaceToggle && !dockToggle) {
    return;
  }

  applyWorkspaceMinimized(false);
  workspaceToggle?.addEventListener("click", toggleWorkspaceMinimized);
  dockToggle?.addEventListener("click", toggleWorkspaceFromDock);
}

function applyWorkspaceMinimized(enabled) {
  const nextEnabled = Boolean(enabled);
  if (nextEnabled && !document.body.classList.contains("workspace-minimized")) {
    minimizedWorkspaceTab = getCurrentWorkspaceTab();
  }
  document.body.classList.toggle("workspace-minimized", nextEnabled);
  if (nextEnabled) {
    applyWorkspaceExpansion(false);
    closeWorkspaceDrawer();
  }

  const workspaceToggle = document.querySelector(
    "[data-workspace-minimize-toggle]",
  );
  if (workspaceToggle) {
    const accessibleLabel = nextEnabled
      ? "Restore workspace"
      : "Minimize workspace to dock";
    workspaceToggle.setAttribute("aria-label", accessibleLabel);
    workspaceToggle.setAttribute("title", accessibleLabel);
    workspaceToggle.setAttribute("aria-pressed", String(nextEnabled));
  }

  const dockToggle = document.querySelector("[data-workspace-dock-toggle]");
  if (dockToggle) {
    const accessibleLabel = "Restore workspace";
    setControlLabel(dockToggle, "Restore");
    dockToggle.hidden = !nextEnabled;
    dockToggle.setAttribute("aria-label", accessibleLabel);
    dockToggle.setAttribute("title", accessibleLabel);
    dockToggle.setAttribute("aria-pressed", String(nextEnabled));
  }
}

function toggleWorkspaceMinimized() {
  const nextEnabled = !document.body.classList.contains("workspace-minimized");
  applyWorkspaceMinimized(nextEnabled);
  if (nextEnabled) {
    activateAppSection("bible", {focusReader: true});
    document.querySelector("[data-workspace-dock-toggle]")?.focus();
  }
}

function toggleWorkspaceFromDock() {
  if (!document.body.classList.contains("workspace-minimized")) {
    return;
  }
  const tabToRestore = minimizedWorkspaceTab || "ask";
  const sectionToRestore = appSectionFromWorkspaceTab(tabToRestore) || "ask";
  applyWorkspaceMinimized(false);
  activateAppSection(sectionToRestore, {focusReader: false});
  activateWorkspaceTab(tabToRestore);
  minimizedWorkspaceTab = null;
}

function restoreMinimizedWorkspaceTab() {
  if (!minimizedWorkspaceTab) {
    return;
  }
  const tabToRestore = minimizedWorkspaceTab;
  minimizedWorkspaceTab = null;
  activateWorkspaceTab(tabToRestore);
}

function applyWorkspaceExpansion(enabled) {
  const nextEnabled = Boolean(enabled);
  document.body.classList.toggle("workspace-expanded", nextEnabled);
  if (nextEnabled) {
    closeWorkspaceDrawer();
  } else if (isCompactViewport()) {
    closeWorkspaceDrawer();
  }
  const toggles = document.querySelectorAll("[data-workspace-expand-toggle]");
  for (const toggle of toggles) {
    const accessibleLabel = nextEnabled
      ? "Collapse workspace"
      : "Expand workspace";
    setControlStatus(
      toggle,
      `Current value: ${nextEnabled ? "Expanded" : "Collapsed"}`,
    );
    toggle.setAttribute("aria-label", accessibleLabel);
    toggle.setAttribute("title", accessibleLabel);
    toggle.setAttribute("aria-pressed", String(nextEnabled));
    toggle.setAttribute("aria-expanded", String(nextEnabled));
  }
}

function toggleWorkspaceExpansion() {
  applyWorkspaceExpansion(
    !document.body.classList.contains("workspace-expanded"),
  );
}

function revealAnswerPanel(answerPanel) {
  if (!answerPanel || !isCompactViewport()) {
    return;
  }
  window.requestAnimationFrame(() => {
    if (answerPanel.isConnected) {
      answerPanel.scrollIntoView({block: "start", behavior: "smooth"});
    }
  });
}

function expandWorkspaceForMobileAnswer() {
  if (!isCompactViewport()) {
    return;
  }
  if (document.body.classList.contains("workspace-expanded")) {
    return;
  }
  applyWorkspaceExpansion(true);
}

function addMobileAnswerCloseControl(answerPanel) {
  if (!answerPanel || !isCompactViewport()) {
    return;
  }
  if (answerPanel.querySelector("[data-mobile-answer-close]")) {
    return;
  }
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "secondary mobile-answer-close";
  closeButton.textContent = "×";
  closeButton.setAttribute(
    "aria-label",
    "Close answer and return to the reader",
  );
  closeButton.setAttribute("title", "Close answer");
  closeButton.setAttribute("data-testid", "mobile-answer-close");
  closeButton.setAttribute("data-mobile-answer-close", "true");
  closeButton.addEventListener("click", closeMobileAnswerView);
  answerPanel.insertAdjacentElement("afterbegin", closeButton);
}

function closeMobileAnswerView() {
  if (!isCompactViewport()) {
    return;
  }
  applyWorkspaceExpansion(false);
}

function readReaderModePreference() {
  try {
    const saved = window.localStorage.getItem(READER_MODE_STORAGE_KEY);
    if (saved === "on" || saved === "off") {
      return saved === "on";
    }
  } catch (_error) {
    return false;
  }
  return false;
}

function applyReaderMode(enabled, options = {}) {
  const nextEnabled = Boolean(enabled);
  if (!nextEnabled) {
    stopReaderSpeech();
  }
  document.body.classList.toggle("reader-mode", nextEnabled);
  readerSpeechControlsScrollAnchorY = readerSpeechScrollY();
  setReaderSpeechControlsScrolledAway(false);
  if (nextEnabled) {
    closeWorkspaceDrawer();
    closeReaderControlsSheet();
    resetReaderMobileChrome();
  } else {
    updateReaderMobileChrome();
  }
  const toggles = document.querySelectorAll("[data-reader-mode-toggle]");
  for (const toggle of toggles) {
    setControlLabel(toggle, nextEnabled ? "Full view" : "Reader mode");
    setControlStatus(toggle, `Current value: ${nextEnabled ? "On" : "Off"}`);
    toggle.setAttribute("aria-pressed", String(nextEnabled));
  }
  const reader = document.querySelector("#chapter-reader");
  if (reader) {
    reader.setAttribute(
      "aria-label",
      nextEnabled
        ? "Scripture text. Tap the passage to show reading controls."
        : "Scripture text",
    );
  }
  if (options.persist !== false) {
    try {
      window.localStorage.setItem(
        READER_MODE_STORAGE_KEY,
        nextEnabled ? "on" : "off",
      );
    } catch (_error) {
      // Ignore storage errors in restricted environments.
    }
  }
}

function toggleReaderMode() {
  applyReaderMode(!document.body.classList.contains("reader-mode"));
}

function handleReaderSurfaceTap(event) {
  if (!document.body.classList.contains("reader-mode")) {
    return;
  }
  if (isAccidentalReaderTap(event)) {
    return;
  }
  if (
    event.target.closest(
      "button, a, input, select, textarea, summary, [role='button']",
    )
  ) {
    return;
  }
  event.preventDefault();
  event.stopImmediatePropagation();
  applyReaderMode(false);
}

function handleReaderModeKeydown(event) {
  if (
    document.body.classList.contains("reader-mode") &&
    event.key === "Escape"
  ) {
    event.preventDefault();
    applyReaderMode(false);
  }
}

function readThemePreference() {
  if (window.BHFTestMode) {
    return "light";
  }
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") {
      return saved;
    }
  } catch (_error) {
    return "light";
  }
  return window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function applyTheme(theme, options = {}) {
  const nextTheme = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = nextTheme;
  const chromeColor = getComputedStyle(document.documentElement).getPropertyValue("--app-bg").trim();
  if (chromeColor) {
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", chromeColor);
  }
  const toggles = document.querySelectorAll("[data-theme-toggle]");
  const isDark = nextTheme === "dark";
  for (const toggle of toggles) {
    setControlLabel(toggle, isDark ? "Light mode" : "Dark mode");
    setControlStatus(toggle, `Current value: ${isDark ? "Dark" : "Light"}`);
    toggle.setAttribute("aria-pressed", String(isDark));
  }
  if (options.persist !== false) {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, nextTheme);
    } catch (_error) {
      // Ignore storage errors in restricted environments.
    }
  }
}

function toggleTheme() {
  const currentTheme =
    document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  applyTheme(currentTheme === "dark" ? "light" : "dark");
}

function setControlLabel(control, compactLabel, fallbackLabel = compactLabel) {
  const label = control.querySelector("[data-control-label]");
  if (label) {
    label.textContent = compactLabel;
    return;
  }
  control.textContent = fallbackLabel;
}

function setControlStatus(control, text) {
  const status = control.querySelector("[data-control-status]");
  if (status) {
    status.textContent = text;
  }
}

function initializeReaderControlsSheet() {
  const sheet = document.querySelector("[data-reader-controls-sheet]");
  const triggers = Array.from(
    document.querySelectorAll("[data-reader-controls-trigger]"),
  );
  if (!sheet || triggers.length === 0) {
    return;
  }

  for (const trigger of triggers) {
    trigger.addEventListener("click", () => openReaderControlsSheet(trigger));
  }

  sheet.querySelectorAll("[data-reader-controls-close]").forEach((button) => {
    button.addEventListener("click", closeReaderControlsSheet);
  });

  sheet.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeReaderControlsSheet();
  });

  sheet.addEventListener("click", (event) => {
    if (event.target === sheet) {
      closeReaderControlsSheet();
      return;
    }
    const action = event.target.closest(
      "[data-theme-toggle], [data-reader-mode-toggle]",
    );
    if (action && sheet.contains(action) && !action.disabled) {
      window.setTimeout(closeReaderControlsSheet, 0);
    }
  });

  sheet.addEventListener("close", () => {
    document.body.classList.remove("reader-controls-sheet-open");
    triggers.forEach((trigger) => {
      trigger.classList.remove("is-active");
      trigger.setAttribute("aria-pressed", "false");
    });
    const appearanceOpen = Boolean(
      document.querySelector("[data-reader-appearance-dialog]")?.open,
    );
    const translationSelectorOpen = document.body.classList.contains(
      "translation-selector-open",
    );
    if (readerControlsTrigger?.isConnected && !appearanceOpen && !translationSelectorOpen) {
      readerControlsTrigger.focus();
    }
    readerControlsTrigger = null;
  });
}

function openReaderControlsSheet(trigger) {
  const sheet = document.querySelector("[data-reader-controls-sheet]");
  if (!sheet) {
    return;
  }
  readerControlsTrigger = trigger || document.activeElement;
  if (sheet.open) {
    return;
  }
  document.body.classList.add("reader-controls-sheet-open");
  triggersForOpenReaderControlsSheet().forEach((candidate) => {
    const active = candidate === readerControlsTrigger;
    candidate.classList.toggle("is-active", active);
    candidate.setAttribute("aria-pressed", String(active));
  });
  if (typeof sheet.showModal === "function") {
    sheet.showModal();
  } else {
    sheet.setAttribute("open", "");
  }
}

function triggersForOpenReaderControlsSheet() {
  return typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-reader-controls-trigger]"))
    : [document.querySelector("[data-reader-controls-trigger]")].filter(Boolean);
}

function closeReaderControlsSheet() {
  const sheet = document.querySelector("[data-reader-controls-sheet]");
  if (!sheet || !sheet.open) {
    return;
  }
  if (typeof sheet.close === "function") {
    sheet.close();
  } else {
    sheet.removeAttribute("open");
    document.body.classList.remove("reader-controls-sheet-open");
    if (readerControlsTrigger?.isConnected) {
      readerControlsTrigger.focus();
    }
    readerControlsTrigger = null;
  }
}

function isReaderMobileViewport() {
  if (typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(max-width: 680px)").matches;
}

function getReaderMobileScrollTop() {
  return window.scrollY ?? document.documentElement.scrollTop ?? document.body.scrollTop ?? 0;
}

function readerSearchPanelOpen() {
  return Boolean(
    document.querySelector("[data-reader-search-panel]")?.classList.contains("is-open"),
  );
}

function readerLibraryPanelOpen() {
  return Boolean(
    document.querySelector("[data-reader-tabs-panel]")?.classList.contains("is-open"),
  );
}

function readerMobileChromeLocked() {
  if (readerMobileChromePointerActive) {
    return true;
  }
  if (readerSearchPanelOpen() || readerLibraryPanelOpen()) {
    return true;
  }
  const searchResults = document.querySelector("#reader-search-results");
  if (searchResults && !searchResults.hidden) {
    return true;
  }
  if (document.querySelector("[data-reader-appearance-dialog]")?.open) {
    return true;
  }
  if (document.querySelector("[data-reader-controls-sheet]")?.open) {
    return true;
  }
  if (document.body.classList.contains("translation-selector-open")) {
    return true;
  }
  // Keyboard and programmatic focus keep the toolbar available. A completed
  // touch or pointer interaction releases this lock on its own.
  const activeElement = document.activeElement;
  if (
    readerMobileKeyboardModality
    && activeElement?.closest?.(
      ".reader-page > .header, .reader-toolbar, [data-reader-search-panel], [data-reader-tabs-panel], [data-reader-appearance-dialog], [data-reader-controls-sheet], [data-translation-selector]",
    )
  ) {
    return true;
  }
  return false;
}

function focusReaderMobileReturnTarget(primary, fallback) {
  for (const candidate of [primary, fallback]) {
    if (candidate?.isConnected && candidate.getClientRects?.().length) {
      candidate.focus?.({preventScroll: true});
      return true;
    }
  }
  return false;
}

function updateReaderMobileChrome() {
  if (document.body.classList.contains("reader-mode") || !isReaderMobileViewport()) {
    document.body.classList.remove("reader-mobile-chrome-hidden");
    readerMobileScrollController?.reset();
    return;
  }
  if (!readerMobileScrollController) {
    readerMobileScrollController = window.BHFReaderGesture?.createScrollToolbarController?.() || {
      update: () => false,
      reset: () => {},
      isHidden: () => false,
    };
    // Establish the first anchor from the current position so a layout-driven
    // scroll offset is not mistaken for a downward scroll gesture.
    readerMobileScrollController.reset(getReaderMobileScrollTop());
  }
  const locked = readerMobileChromeLocked();
  const hidden = readerMobileScrollController.update(getReaderMobileScrollTop(), {locked});
  document.body.classList.toggle(
    "reader-mobile-chrome-hidden",
    Boolean(hidden) && !locked,
  );
}

function resetReaderMobileChrome() {
  readerMobileChromePointerActive = false;
  if (readerMobileChromePointerReleaseTimer) {
    window.clearTimeout(readerMobileChromePointerReleaseTimer);
    readerMobileChromePointerReleaseTimer = null;
  }
  closeReaderSearchPanel();
  closeReaderLibraryPanel();
  document.body.classList.remove("reader-mobile-chrome-hidden");
  readerMobileScrollController?.reset(getReaderMobileScrollTop());
}

function closeReaderSearchPanel(options = {}) {
  const panel = document.querySelector("[data-reader-search-panel]");
  const toggle = document.querySelector("[data-reader-search-toggle]");
  const wasOpen = Boolean(panel?.classList.contains("is-open"));
  const returnTarget = readerSearchPanelReturnFocus || toggle;
  panel?.classList.remove("is-open");
  toggle?.setAttribute("aria-expanded", "false");
  toggle?.classList.remove("is-active");
  readerSearchPanelReturnFocus = null;
  if (wasOpen && options.restoreFocus) {
    focusReaderMobileReturnTarget(returnTarget, toggle);
  }
  updateReaderMobileChrome();
}

function openReaderSearchPanel(opener) {
  closeReaderLibraryPanel();
  const panel = document.querySelector("[data-reader-search-panel]");
  const toggle = document.querySelector("[data-reader-search-toggle]");
  if (!panel) {
    return;
  }
  readerSearchPanelReturnFocus = opener || toggle || document.activeElement;
  panel.classList.add("is-open");
  toggle?.setAttribute("aria-expanded", "true");
  toggle?.classList.add("is-active");
  panel.querySelector("input")?.focus({preventScroll: true});
  updateReaderMobileChrome();
}

function closeReaderLibraryPanel(options = {}) {
  const panel = document.querySelector("[data-reader-tabs-panel]");
  const toggle = document.querySelector("[data-reader-tabs-toggle]");
  const wasOpen = Boolean(panel?.classList.contains("is-open"));
  const returnTarget = readerLibraryPanelReturnFocus || toggle;
  panel?.classList.remove("is-open");
  toggle?.setAttribute("aria-expanded", "false");
  toggle?.classList.remove("is-active");
  readerLibraryPanelReturnFocus = null;
  if (wasOpen && options.restoreFocus) {
    focusReaderMobileReturnTarget(returnTarget, toggle);
  }
  updateReaderMobileChrome();
}

function openReaderLibraryPanel(opener) {
  closeReaderSearchPanel();
  const panel = document.querySelector("[data-reader-tabs-panel]");
  const toggle = document.querySelector("[data-reader-tabs-toggle]");
  if (!panel) {
    return;
  }
  readerLibraryPanelReturnFocus = opener || toggle || document.activeElement;
  panel.classList.add("is-open");
  toggle?.setAttribute("aria-expanded", "true");
  toggle?.classList.add("is-active");
  panel.querySelector("[data-reader-tabs-close]")?.focus({preventScroll: true});
  updateReaderMobileChrome();
}

function initializeReaderMobileChrome() {
  if (readerMobileChromeInitialized) {
    return;
  }
  readerMobileChromeInitialized = true;
  const searchToggle = document.querySelector("[data-reader-search-toggle]");
  const searchPanel = document.querySelector("[data-reader-search-panel]");
  const tabsToggle = document.querySelector("[data-reader-tabs-toggle]");
  const libraryPanel = document.querySelector("[data-reader-tabs-panel]");

  searchToggle?.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isReaderMobileViewport()) {
      searchPanel?.querySelector("input")?.focus();
      return;
    }
    if (readerSearchPanelOpen()) {
      closeReaderSearchPanel({restoreFocus: true});
    } else {
      openReaderSearchPanel(searchToggle);
    }
  });

  tabsToggle?.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isReaderMobileViewport()) {
      return;
    }
    if (readerLibraryPanelOpen()) {
      closeReaderLibraryPanel({restoreFocus: true});
    } else {
      openReaderLibraryPanel(tabsToggle);
    }
  });

  libraryPanel?.addEventListener("click", (event) => {
    if (event.target.closest("[data-reader-tabs-close]")) {
      event.preventDefault();
      closeReaderLibraryPanel({restoreFocus: true});
      return;
    }
    if (
      event.target.closest(
        "[data-reader-tab-select], [data-reader-tab-close], [data-reader-new-tab], .reader-recent-item",
      )
    ) {
      window.setTimeout(() => {
        if (isReaderMobileViewport()) {
          closeReaderLibraryPanel({restoreFocus: true});
        }
      }, 0);
    }
  });

  document.addEventListener("click", (event) => {
    if (!isReaderMobileViewport()) {
      return;
    }
    const target = event.target;
    if (
      readerSearchPanelOpen()
      && !target.closest?.("[data-reader-search-panel], [data-reader-search-toggle]")
    ) {
      closeReaderSearchPanel();
    }
    if (
      readerLibraryPanelOpen()
      && !target.closest?.("[data-reader-tabs-panel], [data-reader-tabs-toggle]")
    ) {
      closeReaderLibraryPanel();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") {
      return;
    }
    if (document.querySelector("[data-reader-appearance-dialog]")?.open) {
      return;
    }
    if (readerLibraryPanelOpen()) {
      event.preventDefault();
      closeReaderLibraryPanel({restoreFocus: true});
      return;
    }
    if (readerSearchPanelOpen()) {
      event.preventDefault();
      closeReaderSearchPanel({restoreFocus: true});
    }
  });

  document.addEventListener("bhf:reader-direct-reference-navigated", () => {
    if (isReaderMobileViewport() && readerSearchPanelOpen()) {
      closeReaderSearchPanel({restoreFocus: true});
    }
  });

  document.addEventListener("focusin", (event) => {
    if (
      event.target.closest?.(
        ".reader-page > .header, .reader-toolbar, [data-reader-search-panel], [data-reader-tabs-panel], [data-reader-appearance-dialog]",
      )
    ) {
      updateReaderMobileChrome();
    }
  });
  document.addEventListener("focusout", () => {
    window.setTimeout(updateReaderMobileChrome, 0);
  });

  const isChromeTarget = (target) => Boolean(
    target?.closest?.(
      ".reader-page > .header, .reader-toolbar, [data-reader-search-panel], [data-reader-tabs-panel]",
    ),
  );
  const clearChromePointerTimer = () => {
    if (readerMobileChromePointerReleaseTimer) {
      window.clearTimeout(readerMobileChromePointerReleaseTimer);
      readerMobileChromePointerReleaseTimer = null;
    }
  };
  const releaseChromePointer = () => {
    clearChromePointerTimer();
    if (!readerMobileChromePointerActive) {
      return;
    }
    readerMobileChromePointerActive = false;
    updateReaderMobileChrome();
  };
  const beginChromePointer = (target) => {
    readerMobileKeyboardModality = false;
    if (!isChromeTarget(target)) {
      return;
    }
    clearChromePointerTimer();
    readerMobileChromePointerActive = true;
    // Do not let a missing pointerup or touchend leave the toolbar locked.
    readerMobileChromePointerReleaseTimer = window.setTimeout(releaseChromePointer, 3000);
    updateReaderMobileChrome();
  };
  document.addEventListener("pointerdown", (event) => {
    beginChromePointer(event.target);
  }, {capture: true, passive: true});
  document.addEventListener("touchstart", (event) => {
    beginChromePointer(event.target);
  }, {capture: true, passive: true});
  document.addEventListener("keydown", () => {
    if (!readerMobileKeyboardModality) {
      readerMobileKeyboardModality = true;
      updateReaderMobileChrome();
    }
  }, {capture: true});
  window.addEventListener("pointerup", releaseChromePointer, {passive: true});
  window.addEventListener("pointercancel", releaseChromePointer, {passive: true});
  window.addEventListener("touchend", releaseChromePointer, {passive: true});
  window.addEventListener("touchcancel", releaseChromePointer, {passive: true});
  window.addEventListener("click", releaseChromePointer, {passive: true});
  window.addEventListener("blur", releaseChromePointer, {passive: true});
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      readerMobileKeyboardModality = false;
      releaseChromePointer();
    }
  });

  searchPanel?.addEventListener("keydown", () => {
    readerMobileKeyboardModality = true;
  });
  libraryPanel?.addEventListener("keydown", () => {
    readerMobileKeyboardModality = true;
  });

  window.addEventListener("scroll", updateReaderMobileChrome, {passive: true});
  window.addEventListener("resize", () => {
    if (!isReaderMobileViewport()) {
      closeReaderSearchPanel();
      closeReaderLibraryPanel();
    }
    // A viewport change can reflow the page and shift the scroll offset without
    // a user scroll. Re-anchor to the current position so the toolbar stays
    // visible and clickable after the transition.
    readerMobileScrollController?.reset(getReaderMobileScrollTop());
    updateReaderMobileChrome();
  });
  updateReaderMobileChrome();
}

function captureVisibleReaderAppearanceAnchor() {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  const viewport = readerReadingViewport(reader);
  if (!reader || !viewport) {
    return null;
  }
  let closest = null;
  let closestDistance = Number.POSITIVE_INFINITY;
  for (const verse of reader.querySelectorAll("[data-verse]")) {
    const rect = verse.getBoundingClientRect();
    if (rect.bottom <= viewport.top || rect.top >= viewport.bottom || rect.height <= 0) {
      continue;
    }
    const verseNumber = Number(verse.dataset.verse || 0);
    if (!verseNumber) {
      continue;
    }
    const ratio = Math.min(0.95, Math.max(0.05, (viewport.line - rect.top) / rect.height));
    if (rect.top <= viewport.line && viewport.line <= rect.bottom) {
      return {verse: verseNumber, ratio};
    }
    const distance = Math.min(
      Math.abs(rect.top - viewport.line),
      Math.abs(rect.bottom - viewport.line),
    );
    if (distance < closestDistance) {
      closestDistance = distance;
      closest = {verse: verseNumber, ratio};
    }
  }
  return closest;
}

function restoreReaderAppearanceAnchor(anchor) {
  if (!anchor?.verse) {
    return;
  }
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  const verse = reader?.querySelector(`[data-verse="${String(anchor.verse)}"]`);
  const viewport = readerReadingViewport(reader);
  if (!reader || !verse || !viewport) {
    return;
  }
  const rect = verse.getBoundingClientRect();
  const targetTop = viewport.line - rect.height * anchor.ratio;
  const delta = rect.top - targetTop;
  if (Math.abs(delta) < 0.5) {
    return;
  }
  if (viewport.internallyScrolling) {
    reader.scrollTop += delta;
  } else if (typeof window.scrollBy === "function") {
    window.scrollBy(0, delta);
  }
}

function currentReaderAppearancePreferences() {
  const api = window.BHFReaderAppearance;
  if (api?.readPreferences) {
    return api.readPreferences();
  }
  return {font: "classic-serif", fontSize: 18, lineHeight: 1.8};
}

function syncReaderAppearanceControls(preferences) {
  const api = window.BHFReaderAppearance;
  const normalized = api?.normalizePreferences
    ? api.normalizePreferences(preferences)
    : preferences;
  for (const input of document.querySelectorAll("[data-reader-appearance-font]")) {
    if (String(input.tagName || "").toUpperCase() === "SELECT") {
      input.value = normalized.font;
    } else {
      input.checked = input.value === normalized.font;
    }
  }
  const fontSizeLimits = api?.LIMITS?.fontSize || {min: 15, max: 48, step: 1};
  const fontSizeInput = document.querySelector("[data-reader-appearance-font-size]");
  if (fontSizeInput) {
    fontSizeInput.min = String(fontSizeLimits.min);
    fontSizeInput.max = String(fontSizeLimits.max);
    fontSizeInput.step = String(fontSizeLimits.step);
    fontSizeInput.value = String(normalized.fontSize);
    fontSizeInput.setAttribute?.("aria-valuetext", `${normalized.fontSize} pixels`);
  }
  const decrease = document.querySelector("[data-reader-appearance-font-size-decrease]");
  if (decrease) {
    decrease.disabled = normalized.fontSize <= fontSizeLimits.min;
  }
  const increase = document.querySelector("[data-reader-appearance-font-size-increase]");
  if (increase) {
    increase.disabled = normalized.fontSize >= fontSizeLimits.max;
  }
  const lineHeightInput = document.querySelector("[data-reader-appearance-line-height]");
  if (lineHeightInput) {
    lineHeightInput.value = String(normalized.lineHeight);
  }
  const fontSizeOutput = document.querySelector("[data-reader-appearance-font-size-value]");
  if (fontSizeOutput) {
    fontSizeOutput.textContent = `${normalized.fontSize} px`;
  }
  const lineHeightOutput = document.querySelector("[data-reader-appearance-line-height-value]");
  if (lineHeightOutput) {
    lineHeightOutput.textContent = String(Number(Number(normalized.lineHeight).toFixed(2)));
  }
  const summary = api?.preferenceSummary
    ? api.preferenceSummary(normalized)
    : `${normalized.font} · ${normalized.fontSize} px · ${normalized.lineHeight}`;
  for (const status of document.querySelectorAll("[data-reader-appearance-status]")) {
    status.textContent = summary;
  }
}

function restoreReaderAppearanceAnchorWhenFontLoads(anchor, font, sequence) {
  const api = window.BHFReaderAppearance;
  if (!api?.whenFontReady) {
    return;
  }
  api.whenFontReady(font).then(() => {
    if (sequence !== readerAppearanceApplySequence) {
      return;
    }
    restoreReaderAppearanceAnchor(anchor);
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        if (sequence === readerAppearanceApplySequence) {
          restoreReaderAppearanceAnchor(anchor);
        }
      });
    }
  });
}

function applyReaderAppearanceWithPosition(preferences) {
  const api = window.BHFReaderAppearance;
  if (!api?.applyPreferences) {
    return preferences;
  }
  const anchor = captureVisibleReaderAppearanceAnchor();
  readerAppearanceApplySequence += 1;
  const sequence = readerAppearanceApplySequence;
  const normalized = api.applyPreferences(preferences, document.documentElement);
  restoreReaderAppearanceAnchor(anchor);
  if (typeof window.requestAnimationFrame === "function") {
    window.requestAnimationFrame(() => {
      if (sequence === readerAppearanceApplySequence) {
        restoreReaderAppearanceAnchor(anchor);
      }
    });
  }
  restoreReaderAppearanceAnchorWhenFontLoads(anchor, normalized.font, sequence);
  syncReaderAppearanceControls(normalized);
  return normalized;
}

function updateReaderAppearanceFromControls() {
  const api = window.BHFReaderAppearance;
  if (!api?.savePreferences) {
    return;
  }
  const fontSelect = document.querySelector("[data-reader-appearance-font]");
  const selectedFont = fontSelect
    ? fontSelect
    : document.querySelector("[data-reader-appearance-font]:checked");
  const fontSizeInput = document.querySelector("[data-reader-appearance-font-size]");
  const lineHeightInput = document.querySelector("[data-reader-appearance-line-height]");
  const preferences = {
    font: selectedFont?.value || "classic-serif",
    fontSize: Number(fontSizeInput?.value ?? 18),
    lineHeight: Number(lineHeightInput?.value ?? 1.8),
  };
  const normalized = api.savePreferences(preferences);
  applyReaderAppearanceWithPosition(normalized);
}

function stepReaderAppearanceFontSize(direction) {
  const input = document.querySelector("[data-reader-appearance-font-size]");
  if (!input) {
    return;
  }
  const limits = window.BHFReaderAppearance?.LIMITS?.fontSize || {min: 15, max: 48, step: 1};
  const current = Number(input.value);
  const step = Number(limits.step) || 1;
  const requested = Number.isFinite(current) ? current + direction * step : limits.min;
  const next = Math.min(limits.max, Math.max(limits.min, Number(requested.toFixed(2))));
  if (next === current) {
    return;
  }
  input.value = String(next);
  updateReaderAppearanceFromControls();
}

function resetReaderAppearancePreferences() {
  const api = window.BHFReaderAppearance;
  if (!api?.resetPreferences) {
    return;
  }
  const anchor = captureVisibleReaderAppearanceAnchor();
  readerAppearanceApplySequence += 1;
  const defaults = api.resetPreferences(undefined, document.documentElement);
  restoreReaderAppearanceAnchor(anchor);
  if (typeof window.requestAnimationFrame === "function") {
    window.requestAnimationFrame(() => restoreReaderAppearanceAnchor(anchor));
  }
  syncReaderAppearanceControls(defaults);
}

function finishReaderAppearanceDialogClose() {
  document.body.classList.remove("reader-appearance-open");
  for (const toggle of document.querySelectorAll("[data-reader-appearance-toggle]")) {
    toggle.setAttribute("aria-expanded", "false");
    toggle.classList.remove("is-active");
  }
  const opener = readerAppearanceDialogReturnFocus;
  const usableOpener = opener?.isConnected
    && !opener.closest?.("[data-reader-controls-sheet]:not([open])")
    ? opener
    : null;
  const fallback = Array.from(
    document.querySelectorAll("[data-reader-appearance-toggle], [data-reader-controls-trigger]"),
  ).find((candidate) => candidate?.isConnected && candidate.getClientRects().length > 0);
  readerAppearanceDialogReturnFocus = null;
  (usableOpener || fallback)?.focus?.({preventScroll: true});
  updateReaderMobileChrome();
}

function openReaderAppearanceDialog(opener) {
  const dialog = document.querySelector("[data-reader-appearance-dialog]");
  if (!dialog) {
    return;
  }
  if (opener?.closest?.("[data-reader-controls-sheet]")) {
    closeReaderControlsSheet();
  }
  readerAppearanceDialogReturnFocus = opener || document.activeElement;
  syncReaderAppearanceControls(currentReaderAppearancePreferences());
  if (dialog.open) {
    return;
  }
  if (typeof dialog.showModal === "function") {
    dialog.showModal();
  } else {
    dialog.setAttribute("open", "");
    document.body.classList.add("reader-appearance-open");
  }
  for (const toggle of document.querySelectorAll("[data-reader-appearance-toggle]")) {
    toggle.setAttribute("aria-expanded", "true");
    toggle.classList.add("is-active");
  }
  const selectedFont = dialog.querySelector("[data-reader-appearance-font]")
    || dialog.querySelector("[data-reader-appearance-font]:checked");
  (selectedFont || dialog.querySelector("[data-reader-appearance-close]"))?.focus?.();
  updateReaderMobileChrome();
}

function closeReaderAppearanceDialog() {
  const dialog = document.querySelector("[data-reader-appearance-dialog]");
  if (!dialog) {
    return;
  }
  const isOpen = Boolean(dialog.open || dialog.hasAttribute("open"));
  if (!isOpen) {
    return;
  }
  if (typeof dialog.close === "function" && dialog.open) {
    dialog.close();
  } else {
    dialog.removeAttribute("open");
    finishReaderAppearanceDialogClose();
  }
}

function initializeReaderAppearance() {
  const dialog = document.querySelector("[data-reader-appearance-dialog]");
  if (!dialog || dialog.dataset.readerAppearanceReady === "true") {
    return;
  }
  dialog.dataset.readerAppearanceReady = "true";
  const initial = currentReaderAppearancePreferences();
  window.BHFReaderAppearance?.applyPreferences?.(initial, document.documentElement);
  syncReaderAppearanceControls(initial);
  for (const toggle of document.querySelectorAll("[data-reader-appearance-toggle]")) {
    toggle.setAttribute("aria-expanded", "false");
    toggle.addEventListener("click", (event) => {
      event.preventDefault();
      openReaderAppearanceDialog(toggle);
    });
  }
  for (const opener of document.querySelectorAll("[data-reader-appearance-open]")) {
    opener.addEventListener("click", (event) => {
      event.preventDefault();
      openReaderAppearanceDialog(opener);
    });
  }
  for (const input of document.querySelectorAll("[data-reader-appearance-font]")) {
    input.addEventListener("change", updateReaderAppearanceFromControls);
  }
  document.querySelector("[data-reader-appearance-font-size]")?.addEventListener(
    "input",
    updateReaderAppearanceFromControls,
  );
  document.querySelector("[data-reader-appearance-font-size-decrease]")?.addEventListener(
    "click",
    () => stepReaderAppearanceFontSize(-1),
  );
  document.querySelector("[data-reader-appearance-font-size-increase]")?.addEventListener(
    "click",
    () => stepReaderAppearanceFontSize(1),
  );
  document.querySelector("[data-reader-appearance-line-height]")?.addEventListener(
    "input",
    updateReaderAppearanceFromControls,
  );
  document.querySelector("[data-reader-appearance-reset]")?.addEventListener(
    "click",
    resetReaderAppearancePreferences,
  );
  for (const close of dialog.querySelectorAll(
    "[data-reader-appearance-close], [data-reader-appearance-done]",
  )) {
    close.addEventListener("click", closeReaderAppearanceDialog);
  }
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeReaderAppearanceDialog();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      closeReaderAppearanceDialog();
    }
  });
  dialog.addEventListener("close", finishReaderAppearanceDialogClose);
}

function workspaceTabsForSection(sectionId) {
  const normalized = normalizeAppSection(sectionId);
  if (normalized === "bible") {
    return ["commentary"];
  }
  if (normalized === "ask") {
    return ["ask", "lexicon", "context"];
  }
  if (normalized === "notes") {
    return ["notes", "highlights", "saved", "recent"];
  }
  if (normalized === "studies") {
    return ["saved"];
  }
  if (normalized === "explore") {
    return ["maps", "ask"];
  }
  return ["ask"];
}

function syncWorkspaceTabsForSection(sectionId) {
  const workspace = document.querySelector("[data-workspace-tabs]");
  if (!workspace) {
    return;
  }
  const normalizedSection = normalizeAppSection(sectionId);
  const visibleTabs = new Set(workspaceTabsForSection(normalizedSection));
  let visibleCount = 0;
  workspace.querySelectorAll("[data-workspace-tab]").forEach((tab) => {
    const isVisible = visibleTabs.has(tab.dataset.workspaceTab);
    tab.hidden = !isVisible;
    tab.tabIndex =
      isVisible && tab.getAttribute("aria-selected") === "true" ? 0 : -1;
    if (isVisible) {
      visibleCount += 1;
    }
  });
  const currentWorkspaceTab = getCurrentWorkspaceTab();
  if (!currentWorkspaceTab || !visibleTabs.has(currentWorkspaceTab)) {
    const fallbackTab = appSectionToWorkspaceTab(sectionId);
    if (fallbackTab) {
      setActiveWorkspaceTab(fallbackTab);
    }
  }
  const tabBar = workspace.querySelector("[data-workspace-tab-bar]");
  if (tabBar) {
    tabBar.hidden = visibleCount <= 1;
  }
}

function setActiveWorkspaceTab(tabId) {
  const workspace = document.querySelector("[data-workspace-tabs]");
  if (!workspace || !tabId) {
    return false;
  }
  const tabs = Array.from(workspace.querySelectorAll("[data-workspace-tab]"));
  const nextTab = tabs.find((tab) => tab.dataset.workspaceTab === tabId);
  if (!nextTab) {
    return false;
  }
  workspace.querySelectorAll("[data-workspace-tab]").forEach((tab) => {
    const isActive = tab.dataset.workspaceTab === tabId;
    tab.setAttribute("aria-selected", String(isActive));
    tab.tabIndex = isActive && !tab.hidden ? 0 : -1;
  });
  workspace.querySelectorAll("[data-workspace-pane]").forEach((pane) => {
    pane.hidden = pane.dataset.workspacePane !== tabId;
  });
  return true;
}

function resolveSubmitTargets(form) {
  const answerSelector = form.dataset.activeTarget || form.dataset.target;
  const statusSelector =
    form.dataset.activeStatusTarget || form.dataset.statusTarget;
  return {
    answerPanel: answerSelector ? document.querySelector(answerSelector) : null,
    statusPanel: statusSelector ? document.querySelector(statusSelector) : null,
  };
}

function resetSubmitTargets(form) {
  delete form.dataset.activeTarget;
  delete form.dataset.activeStatusTarget;
}

function requestJson(url, options = {}, fallbackMessage = "Request failed.") {
  if (typeof BHF_HTTP.requestJson === "function") {
    return BHF_HTTP.requestJson(url, options, fallbackMessage);
  }
  return fetch(resolveBackendUrl(url), options).then(async (response) => {
    const body = await response.text();
    let data;
    try {
      data = JSON.parse(body);
    } catch (_error) {
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("text/html") || /^\s*<!doctype html/i.test(body)) {
        throw new Error(
          `${fallbackMessage} (HTTP ${response.status}; the server returned HTML instead of JSON)`,
        );
      }
      throw new Error(`${fallbackMessage} (HTTP ${response.status}; invalid JSON response)`);
    }
    if (!response.ok) {
      const error = new Error(data.error || fallbackMessage);
      error.status = response.status;
      error.errorCategory = data.error_category || "";
      error.serverMessage = data.message || "";
      throw error;
    }
    return data;
  });
}

function requestText(url, options = {}, fallbackMessage = "Request failed.") {
  if (typeof BHF_HTTP.requestText === "function") {
    return BHF_HTTP.requestText(url, options, fallbackMessage);
  }
  return fetch(resolveBackendUrl(url), options).then(async (response) => {
    const data = await response.text();
    if (!response.ok) {
      throw new Error(data || fallbackMessage);
    }
    return data;
  });
}

function resolveBackendUrl(url) {
  if (typeof BHF_HTTP.resolveUrl === "function") {
    return BHF_HTTP.resolveUrl(url);
  }
  if (typeof window.BHFBackendRouting?.resolveUrl === "function") {
    return window.BHFBackendRouting.resolveUrl(url, BHF_RUNTIME);
  }
  if (String(BHF_RUNTIME.backendMode || "same-origin") === "remote") {
    throw new Error("BHF backend is not configured for this deployment.");
  }
  return String(url || "");
}

function handleWorkspaceTabKeydown(event, tabs) {
  const currentIndex = tabs.indexOf(event.currentTarget);
  if (currentIndex === -1) {
    return;
  }

  let nextIndex = null;
  if (event.key === "ArrowRight") {
    nextIndex = (currentIndex + 1) % tabs.length;
  } else if (event.key === "ArrowLeft") {
    nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
  } else if (event.key === "Home") {
    nextIndex = 0;
  } else if (event.key === "End") {
    nextIndex = tabs.length - 1;
  }

  if (nextIndex === null) {
    return;
  }

  event.preventDefault();
  const nextTab = tabs[nextIndex];
  if (!nextTab) {
    return;
  }
  activateWorkspaceTab(nextTab.dataset.workspaceTab);
  nextTab.focus();
}

function activateWorkspaceTab(tabId) {
  if (getCurrentWorkspaceTab() === tabId) {
    return;
  }
  if (!setActiveWorkspaceTab(tabId)) {
    return;
  }
  document.dispatchEvent(
    new CustomEvent("bhf:workspace-tab-changed", {
      detail: {tabId},
    }),
  );
}

function revealLexiconWorkspaceTab() {
  const workspace = document.querySelector("[data-workspace-tabs]");
  if (!workspace) return;
  const tab = workspace.querySelector('#workspace-tab-lexicon, [data-workspace-tab="lexicon"]');
  if (tab) {
    tab.hidden = false;
    tab.removeAttribute("aria-hidden");
  }
  const tabBar = workspace.querySelector("[data-workspace-tab-bar]");
  if (tabBar) tabBar.hidden = false;
}

function showLexiconWorkspaceRoot() {
  const root = document.querySelector("[data-lexicon-workspace-root]");
  if (root) root.hidden = false;
  const studyOutput = document.querySelector("[data-lexicon-study-output]");
  if (studyOutput) {
    studyOutput.hidden = true;
    if (studyOutput.dataset.preserveOnWorkspaceShow !== "true") {
      studyOutput.innerHTML = "";
    }
  }
  return Boolean(root);
}

function openLexiconWorkspace() {
  revealLexiconWorkspaceTab();
  activateWorkspaceTab("lexicon");
  if (isCompactViewport()) {
    setWorkspaceDrawerOpen(true);
  }
  showLexiconWorkspaceRoot();
  const workspace = window.BHFLexiconWorkspace;
  if (workspace) {
    workspace.init?.();
    workspace.showWorkspace?.();
  }
  return true;
}

function lexiconReferenceDataAttributes(parts = {}) {
  const book = String(parts.book || "").trim();
  const chapter = String(parts.chapter || "").trim();
  const verse = String(parts.verse || "").trim();
  if (!book || !chapter || !verse) return "";
  return ` data-lexicon-book="${escapeHtml(book)}" data-lexicon-chapter="${escapeHtml(chapter)}" data-lexicon-verse="${escapeHtml(verse)}"`;
}

function wordStudyReferenceParts(reference) {
  const match = String(reference || "").trim().match(/^(.+?)\s+(\d+):(\d+)$/);
  if (!match) return null;
  return {book: match[1].trim(), chapter: match[2], verse: match[3]};
}

async function openLexicalEntry(language = "", strongs = "", entryId = "", reference = null) {
  openLexiconWorkspace();
  const workspace = window.BHFLexiconWorkspace;
  if (!workspace || typeof workspace.openEntry !== "function") return false;
  const referenceParts = reference && typeof reference === "object" ? reference : {};
  await workspace.openEntry(
    {
      entryId: entryId || "",
      language: language || "",
      strongs: strongs || "",
      book: referenceParts.book || "",
      chapter: referenceParts.chapter || "",
      verse: referenceParts.verse || "",
    },
    {focusHeading: true},
  );
  return true;
}

async function openLexicalConcordance(language = "", strongs = "") {
  openLexiconWorkspace();
  const workspace = window.BHFLexiconWorkspace;
  if (!workspace || typeof workspace.openConcordance !== "function") return false;
  await workspace.openConcordance(
    {language: language || "", strongs: strongs || "", page: 1, testament: "all", book: ""},
    {focusHeading: true},
  );
  return true;
}

function currentReaderHistorySnapshot() {
  const selection = window.BHFStudySelection?.getState?.();
  if (currentChapter && currentChapter.book) {
    const matchesChapter = selection
      && String(selection.book || "").toLowerCase() === String(currentChapter.book).toLowerCase()
      && Number(selection.chapter) === Number(currentChapter.chapter);
    return {
      book: currentChapter.book,
      chapter: Number(currentChapter.chapter),
      verse: matchesChapter && selection.startVerse ? Number(selection.startVerse) : null,
    };
  }
  if (selection && selection.book && selection.chapter) {
    return {
      book: selection.book,
      chapter: Number(selection.chapter),
      verse: selection.startVerse ? Number(selection.startVerse) : null,
    };
  }
  return null;
}

async function withSuppressedLexiconCompanionHistory(callback) {
  const previous = Number(window.__bhfLexiconOccurrenceNavigation || 0);
  window.__bhfLexiconOccurrenceNavigation = previous + 1;
  try {
    return await callback();
  } finally {
    window.__bhfLexiconOccurrenceNavigation = previous;
  }
}

function tokenHistoryPayload(occurrence = {}, tokenBook, tokenChapter, tokenVerse) {
  return {
    book: tokenBook,
    chapter: tokenChapter,
    verse: tokenVerse,
    token_book: tokenBook,
    token_chapter: tokenChapter,
    token_verse: tokenVerse,
    word_position: Number(occurrence.word_position || occurrence.position || 0) || "",
    language: String(occurrence.language || "").toLowerCase(),
    surface_form: occurrence.surface_form || "",
    lemma: occurrence.lemma || "",
    strongs_number: occurrence.strongs_number || "",
    transliteration: occurrence.transliteration || "",
    reference: occurrence.reference || `${tokenBook} ${tokenChapter}:${tokenVerse}`,
  };
}

async function handleLexiconHistoryNavigation(event) {
  const state = event?.state?.bhfLexiconNavigation;
  const reader = state?.reader;
  if (!reader || !reader.book || !reader.chapter) return;
  await withSuppressedLexiconCompanionHistory(async () => {
    const verse = reader.verse ? Number(reader.verse) : null;
    await navigateToPassage(reader.book, Number(reader.chapter), verse, verse);
  });
  const occurrence = state.occurrence;
  if (occurrence && occurrence.token_book && occurrence.token_chapter && occurrence.token_verse) {
    const tokenOccurrence = {
      ...occurrence,
      token_book: occurrence.token_book,
      token_chapter: Number(occurrence.token_chapter),
      token_verse: Number(occurrence.token_verse),
      book: occurrence.token_book,
      chapter: Number(occurrence.token_chapter),
      verse: Number(occurrence.token_verse),
    };
    await requestTokenWordStudy(tokenOccurrence, {});
  }
}

async function requestTokenWordStudy(occurrence = {}, options = {}) {
  const tokenBook = occurrence.token_book || occurrence.book || "";
  const tokenChapter = Number(occurrence.token_chapter || occurrence.chapter || 0) || "";
  const tokenVerse = Number(occurrence.token_verse || occurrence.verse || 0) || "";
  if (!tokenBook || !tokenChapter || !tokenVerse) return false;
  const tokenReference = occurrence.reference || `${tokenBook} ${tokenChapter}:${tokenVerse}`;
  const pickerOnly = options.pickerOnly === true;
  const studyAction = {
    type: "word_study",
    book: tokenBook,
    chapter: tokenChapter,
    verseStart: tokenVerse,
    verseEnd: tokenVerse,
    tokenBook,
    tokenChapter,
    tokenVerse,
    originalLanguage: true,
    wordPosition: pickerOnly ? "" : (occurrence.word_position || ""),
    language: pickerOnly ? "" : String(occurrence.language || "").toLowerCase(),
    surfaceForm: pickerOnly ? "" : (occurrence.surface_form || ""),
    lemma: pickerOnly ? "" : (occurrence.lemma || ""),
    strongsNumber: pickerOnly ? "" : (occurrence.strongs_number || ""),
    selectedText: "",
    sourceTranslation: translationSelectOptionLabel(
      selectedTranslationId(),
      installedTranslationIds(),
    ),
    reference: tokenReference,
  };
  await requestDeterministicStudyAction(studyAction);
  return true;
}

async function openTokenWordStudy(occurrence = {}, options = {}) {
  const tokenBook = occurrence.token_book || occurrence.book || "";
  const tokenChapter = Number(occurrence.token_chapter || occurrence.chapter || 0) || "";
  const tokenVerse = Number(occurrence.token_verse || occurrence.verse || 0) || "";
  if (!tokenBook || !tokenChapter || !tokenVerse) return false;
  const page = options.navigateTo;
  if (page && page.book && page.chapter && page.verse) {
    const previous = currentReaderHistorySnapshot();
    await withSuppressedLexiconCompanionHistory(async () => {
      await navigateToPassage(page.book, page.chapter, page.verse, page.verse);
    });
    try {
      window.history.replaceState(
        {
          ...(window.history.state || {}),
          bhfLexiconNavigation: {reader: previous},
        },
        "",
        window.location.href,
      );
      window.history.pushState(
        {
          bhfLexiconNavigation: {
            reader: {
              book: page.book,
              chapter: Number(page.chapter),
              verse: Number(page.verse),
            },
            occurrence: tokenHistoryPayload(occurrence, tokenBook, tokenChapter, tokenVerse),
          },
        },
        "",
        window.location.href,
      );
    } catch (_error) {
      /* history may be unavailable in restricted contexts */
    }
  }
  return await requestTokenWordStudy(occurrence, options);
}

function setWorkspaceDrawerOpen(open) {
  const panel = document.querySelector("#study-panel");
  const nextOpen = Boolean(open);
  document.body.classList.toggle("workspace-drawer-open", nextOpen);
  if (panel) {
    panel.classList.toggle("is-open", nextOpen);
  }
}

function syncMapWorkspaceEmptyState() {
  const mapPanel = document.querySelector("#map-panel");
  const emptyState = document.querySelector("[data-map-pane-empty]");
  if (!emptyState) {
    return;
  }
  emptyState.hidden = Boolean(mapPanel) && !mapPanel.hidden;
  if (emptyState.hidden) {
    return;
  }
  const button = emptyState.querySelector("[data-open-map-browser]");
  if (button && !button.dataset.bound) {
    button.dataset.bound = "true";
    button.addEventListener("click", () => openMapPanel({mode: "browse"}));
  }
}

function closeWorkspaceDrawer() {
  const panel = document.querySelector("#study-panel");
  document.body.classList.remove("workspace-drawer-open");
  if (panel) {
    panel.classList.remove("is-open");
  }
}

function populateChapterOptions(bookSelect, chapterSelect) {
  const selected = bookSelect.selectedOptions[0] || bookSelect.options[0];
  const chapterCount = Number(selected?.dataset.chapters || 1);
  chapterSelect.innerHTML = "";
  for (let chapter = 1; chapter <= chapterCount; chapter += 1) {
    const option = document.createElement("option");
    option.value = String(chapter);
    option.textContent = String(chapter);
    chapterSelect.appendChild(option);
  }
}

async function loadReaderChapterData(book, chapter, translation, options = {}) {
  const normalizedBook = String(book || "").trim();
  const normalizedChapter = Number(chapter);
  const translationId = String(translation || readerDefaultTranslationId()).toLowerCase();
  const tab = options.tab || readerTabs.find((candidate) =>
    String(candidate.book || "").toLowerCase() === normalizedBook.toLowerCase()
      && Number(candidate.chapter) === normalizedChapter
      && String(candidate.translation || "").toLowerCase() === translationId,
  );
  const matches = (data) => Boolean(data
    && String(data.book || "").toLowerCase() === normalizedBook.toLowerCase()
    && Number(data.chapter) === normalizedChapter
    && String(data.translation?.id || translationId).toLowerCase() === translationId);
  if (options.useCache !== false) {
    if (!options.tab && matches(currentChapter)) return currentChapter;
    if (matches(tab?.data)) return tab.data;
  }
  const params = new URLSearchParams({translation: translationId});
  return requestJson(
    `/api/bible/${encodeURIComponent(normalizedBook)}/${encodeURIComponent(normalizedChapter)}?${params.toString()}`,
    options.signal ? {signal: options.signal} : {},
    "Could not load chapter.",
  );
}

async function loadReadableTranslations() {
  translationCatalogState = await loadTranslationState("/api/translations/installed");
  const installed = Array.isArray(translationCatalogState?.sections?.installed)
    ? translationCatalogState.sections.installed
    : Array.isArray(translationCatalogState?.translations)
      ? translationCatalogState.translations
      : [];
  return installed.filter((entry) => entry?.installed === true);
}

async function loadReaderChapter(book, chapter, options = {}) {
  if (!options.preserveNavigation) {
    readerNavigationToken += 1;
  }
  const continuationToken = options.readerSpeechContinuationToken;
  const shouldResumeReaderSpeech = Number.isInteger(continuationToken);
  stopReaderSpeech({preserveReaderSpeechContinuation: shouldResumeReaderSpeech});
  const reader = document.querySelector("#chapter-reader");
  if (!reader) {
    return;
  }
  const tab = readerTabs.find((candidate) => candidate.id === options.tabId) || activeReaderTab();
  if (tab && activeReaderTabId !== tab.id) {
    activeReaderTabId = tab.id;
  }
  const persistLocation = options.persistLocation !== false;
  const translationId = String(
    options.translation || tab?.translation || selectedTranslationId() || readerDefaultTranslationId(),
  ).toLowerCase();
  const requestToken = (readerLoadToken += 1);
  if (tab) {
    tab.book = book;
    tab.chapter = Number(chapter);
    tab.translation = translationId;
  }
  if (window.BHFCommentary) {
    const savedSelection = tab?.selection
      && String(tab.selection.book || "").trim().toLowerCase() === String(book).trim().toLowerCase()
      && Number(tab.selection.chapter) === Number(chapter)
      ? {...tab.selection, book, chapter: Number(chapter)}
      : {book, chapter: Number(chapter), selectedVerses: [], reference: `${book} ${chapter}`};
    window.BHFCommentary.focusSelection?.(savedSelection);
    if (typeof window.BHFCommentary.loadChapter === "function") {
      void window.BHFCommentary.loadChapter(book, chapter);
    }
  }
  reader.setAttribute("aria-busy", "true");
  readerNavigationPending = true;
  renderChapter(null);
  try {
    const preloaded = options.data;
    const canUsePreloaded = Boolean(
      preloaded
      && String(preloaded.book || "").toLowerCase() === String(book || "").trim().toLowerCase()
      && Number(preloaded.chapter) === Number(chapter)
      && String(preloaded.translation?.id || translationId).toLowerCase() === translationId,
    );
    const data = canUsePreloaded
      ? preloaded
      : await loadReaderChapterData(book, chapter, translationId, {
          tab,
          useCache: options.useCache !== false,
        });
    if (requestToken !== readerLoadToken) {
      return;
    }
    currentChapter = data;
    currentSelection = null;
    window.BHFStudySelection?.setChapter?.({
      book: data.book,
      chapter: Number(data.chapter),
      translation: String(data.translation?.id || translationId),
    }, "reader-chapter");
    currentNotes = [];
    currentHighlights = [];
    if (tab) {
      tab.data = data;
      tab.book = data.book;
      tab.chapter = Number(data.chapter);
      tab.translation = String(data.translation?.id || translationId).toLowerCase();
    }
    renderChapter(data);
    if (tab?.selection) {
      const savedSelection = {...tab.selection};
      applySelectionContext(savedSelection);
    }
    if (tab?.verse) {
      const availableVerses = (data.verses || []).map((candidate) => Number(candidate.verse));
      const anchorVerse = nearestAvailableVerseNumber(availableVerses, tab.verse);
      if (anchorVerse) {
        scrollToVerseWithOffset(anchorVerse, tab.verseOffset ?? 0.5, "auto");
      }
    }
    if (persistLocation) {
      rememberReaderLocation(getVisibleReaderVerse() || 1);
    }
    clearReaderSearchState();
    syncReaderControlsToActiveTab();
    syncAskFields();
    updateChapterNavigationState();
    if (
      shouldResumeReaderSpeech &&
      continuationToken === readerSpeechContinuationToken &&
      readReaderSpeechAutoNextPreference()
    ) {
      startReaderSpeechAtIndex(0);
    }
    if (window.BHFCommentary && typeof window.BHFCommentary.loadChapter === "function") {
      void window.BHFCommentary.loadChapter(data.book, data.chapter);
    }
    await Promise.all([
      loadNotes(data.book, data.chapter),
      loadHighlights(data.book, data.chapter),
      loadSavedStudies(data.book, data.chapter),
    ]);
    if (lastArchaeologyStudyAction) {
      void requestDeterministicStudyAction(
        {
          ...lastArchaeologyStudyAction,
          book: data.book,
          chapter: Number(data.chapter),
          verseStart: null,
          verseEnd: null,
          selectedVerses: [],
          selectedText: "",
          isSelection: false,
        },
        {chapterRefresh: true},
      );
    }
  } catch (error) {
    if (requestToken !== readerLoadToken) {
      return;
    }
    const fallbackTranslation = readerDefaultTranslationId();
    if (translationId !== fallbackTranslation) {
      if (tab) {
        tab.translation = fallbackTranslation;
        tab.data = null;
      }
      setSelectedTranslationId(fallbackTranslation);
      await loadReaderChapter(book, chapter, {...options, translation: fallbackTranslation, useCache: false});
      return;
    }
    renderChapter(null);
    const errorPane = activeReaderPane();
    if (errorPane) {
      errorPane.innerHTML = errorHtml(error.message || "Could not load chapter.");
    }
  } finally {
    if (requestToken === readerLoadToken) {
      reader.removeAttribute("aria-busy");
      readerNavigationPending = false;
    }
  }
}

function loadReaderTabData(tab) {
  if (!tab || tab.data) {
    return Promise.resolve(tab?.data || null);
  }
  if (tab.pendingLoad) {
    return tab.pendingLoad;
  }
  const translationId = String(tab.translation || readerDefaultTranslationId()).toLowerCase();
  const request = loadReaderChapterData(tab.book, tab.chapter, translationId, {tab, useCache: false}).then((data) => {
    tab.data = data;
    tab.book = data.book;
    tab.chapter = Number(data.chapter);
    tab.translation = String(data.translation?.id || translationId).toLowerCase();
    return data;
  });
  tab.pendingLoad = request.finally(() => {
    tab.pendingLoad = null;
  });
  return tab.pendingLoad;
}

async function preloadRestoredReaderTabs(activeTabId) {
  const pendingTabs = readerTabs.filter(
    (tab) => tab.id !== activeTabId && !tab.data,
  );
  if (!pendingTabs.length) {
    return;
  }
  await Promise.allSettled(pendingTabs.map((tab) => loadReaderTabData(tab)));
  // Do not replace a chapter the user started loading after refresh. The
  // active-tab loader owns the visible pane once the user switches tabs.
  if (activeReaderTabId === activeTabId) {
    const activeTab = activeReaderTab();
    renderChapter(currentChapter);
    if (activeTab?.verse) {
      const availableVerses = (currentChapter?.verses || [])
        .map((candidate) => Number(candidate.verse));
      const anchorVerse = nearestAvailableVerseNumber(availableVerses, activeTab.verse);
      if (anchorVerse) {
        scrollToVerseWithOffset(anchorVerse, activeTab.verseOffset ?? 0.5, "auto");
      }
    }
  }
}

function clearReaderSearchState() {
  if (typeof clearBibleSearchResults === "function") {
    clearBibleSearchResults();
  }
}

async function navigateToPassage(book, chapter, verseStart, verseEnd, options = {}) {
  const navigationToken = (readerNavigationToken += 1);
  if (options.newTab) {
    await openNewReaderTab({preserveNavigation: true});
  }
  if (navigationToken !== readerNavigationToken) {
    return false;
  }
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  const tab = activeReaderTab();
  if (bookSelect && chapterSelect) {
    bookSelect.value = book;
    populateChapterOptions(bookSelect, chapterSelect);
    chapterSelect.value = String(chapter);
  }
  if (tab) {
    tab.book = book;
    tab.chapter = Number(chapter);
    tab.data = null;
    tab.selection = null;
    tab.verse = verseStart ? Number(verseStart) : null;
  }
  readerNavigationPending = true;
  try {
    await loadReaderChapter(book, chapter, {
      translation: options.translation,
      data: options.data,
      preserveNavigation: true,
    });
  } finally {
    if (navigationToken === readerNavigationToken) {
      readerNavigationPending = false;
    }
  }
  if (navigationToken !== readerNavigationToken) {
    return false;
  }
  const chapterMatches = Boolean(
    currentChapter
    && String(currentChapter.book).toLowerCase() === String(book).toLowerCase()
    && Number(currentChapter.chapter) === Number(chapter)
  );
  const requestedSelectedVerses = (
    Array.isArray(options.selectedVerses) && options.selectedVerses.length
      ? options.selectedVerses
      : (verseStart && Number(verseEnd || verseStart) >= Number(verseStart)
          ? Array.from(
              {length: Number(verseEnd || verseStart) - Number(verseStart) + 1},
              (_value, index) => Number(verseStart) + index,
            )
          : [])
  )
    .map(Number)
    .filter((verse) => Number.isInteger(verse) && verse > 0)
    .filter((verse, index, list) => list.indexOf(verse) === index)
    .sort((left, right) => left - right);
  const availableVerses = new Set(
    (currentChapter?.verses || [])
      .map((candidate) => Number(candidate.verse))
      .filter((verse) => Number.isInteger(verse) && verse > 0),
  );
  const selectedVerses = requestedSelectedVerses.filter((verse) =>
    availableVerses.has(verse),
  );
  if (chapterMatches) {
    if (verseStart) {
      if (selectedVerses.length) {
        recordRecentPassage(
          currentChapter.book,
          currentChapter.chapter,
          selectedVerses[0],
          selectedVerses[selectedVerses.length - 1],
          selectedVerses,
        );
      }
    } else {
      recordRecentPassage(currentChapter.book, currentChapter.chapter);
    }
  }
  if (!verseStart || !selectedVerses.length) {
    clearReaderSelection();
    return true;
  }
  const context = {
    book,
    chapter: Number(chapter),
    startVerse: selectedVerses[0],
    endVerse: selectedVerses[selectedVerses.length - 1],
    selectedVerses,
    text: options.selectedText || collectSelectedVerseTextForNumbers(selectedVerses),
    selectedWord: options.selectedWord || null,
    isSelection: selectedVerses.length > 1,
  };
  applySelectionContext(context);
  scrollToVerse(selectedVerses[0]);
  return true;
}

function goToNextChapter(options = {}) {
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  if (!bookSelect || !chapterSelect) {
    return false;
  }
  const selectedBook = bookSelect.selectedOptions[0] || bookSelect.options[0];
  const chapterCount = Number(selectedBook?.dataset.chapters || 0);
  const currentChapterNumber = Number(chapterSelect.value || "0");
  if (
    !chapterCount ||
    !currentChapterNumber ||
    currentChapterNumber >= chapterCount
  ) {
    return false;
  }
  const nextChapter = currentChapterNumber + 1;
  chapterSelect.value = String(nextChapter);
  const tab = activeReaderTab();
  if (tab) {
    tab.chapter = nextChapter;
    tab.data = null;
    tab.selection = null;
    tab.verse = null;
  }
  const book = bookSelect.value;
  void loadReaderChapter(book, nextChapter, options).then(() => {
    if (
      currentChapter
      && String(currentChapter.book).toLowerCase() === String(book).toLowerCase()
      && Number(currentChapter.chapter) === nextChapter
    ) {
      recordRecentPassage(currentChapter.book, currentChapter.chapter);
    }
  });
  return true;
}

function goToPreviousChapter() {
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  if (!bookSelect || !chapterSelect) {
    return;
  }
  const currentChapterNumber = Number(chapterSelect.value || "0");
  if (!currentChapterNumber || currentChapterNumber <= 1) {
    return;
  }
  const previousChapter = currentChapterNumber - 1;
  chapterSelect.value = String(previousChapter);
  const tab = activeReaderTab();
  if (tab) {
    tab.chapter = previousChapter;
    tab.data = null;
    tab.selection = null;
    tab.verse = null;
  }
  const book = bookSelect.value;
  void loadReaderChapter(book, previousChapter).then(() => {
    if (
      currentChapter
      && String(currentChapter.book).toLowerCase() === String(book).toLowerCase()
      && Number(currentChapter.chapter) === previousChapter
    ) {
      recordRecentPassage(currentChapter.book, currentChapter.chapter);
    }
  });
}

function availableReaderBookMetadata() {
  const bookSelect = document.querySelector("[data-reader-book]");
  return Array.from(bookSelect?.options || []).map((option) => ({
    name: option.value,
    chapters: Number(option.dataset.chapters || 0),
  }));
}

function parsePassageReferenceDetailed(reference) {
  const nav = window.BHFReaderNavigation;
  if (!nav || typeof nav.parsePassageReference !== "function") {
    return {ok: false, reason: "unavailable", error: "Passage navigation is unavailable."};
  }
  return nav.parsePassageReference(reference, {
    books: availableReaderBookMetadata(),
  });
}

function parsePassageReference(reference) {
  const parsed = parsePassageReferenceDetailed(reference);
  return parsed.ok ? parsed : null;
}

async function resolveReaderPassageReference(reference) {
  const parsed = parsePassageReferenceDetailed(reference);
  if (!parsed.ok) {
    return parsed;
  }
  const translationId = String(
    activeReaderTab()?.translation || selectedTranslationId() || readerDefaultTranslationId(),
  ).toLowerCase();
  let data;
  try {
    data = await loadReaderChapterData(parsed.book, parsed.chapter, translationId, {
      useCache: true,
    });
  } catch (error) {
    return {
      ok: false,
      reason: "load_failed",
      error: error?.message || `Could not load ${parsed.book} ${parsed.chapter}.`,
    };
  }
  const verseNumbers = new Set(
    (data.verses || [])
      .map((verse) => Number(verse.verse))
      .filter((verse) => Number.isInteger(verse) && verse > 0),
  );
  if (parsed.verseStart != null && !verseNumbers.has(parsed.verseStart)) {
    return {
      ok: false,
      reason: "verse_out_of_range",
      error: `${parsed.book} ${parsed.chapter} does not have verse ${parsed.verseStart}.`,
    };
  }
  if (
    parsed.verseEnd != null
    && parsed.verseEnd !== parsed.verseStart
    && !verseNumbers.has(parsed.verseEnd)
  ) {
    return {
      ok: false,
      reason: "verse_out_of_range",
      error: `${parsed.book} ${parsed.chapter} does not have verse ${parsed.verseEnd}.`,
    };
  }
  return {ok: true, parsed, data};
}

async function navigateFromReference(reference, options = {}) {
  const navigationToken = (readerNavigationToken += 1);
  const resolved = await resolveReaderPassageReference(reference);
  if (navigationToken !== readerNavigationToken) {
    return {ok: false, reason: "superseded", cancelled: true, error: ""};
  }
  if (!resolved.ok) {
    return resolved;
  }
  const {parsed, data} = resolved;
  const navigated = await navigateToPassage(
    parsed.book,
    parsed.chapter,
    parsed.verseStart,
    parsed.verseEnd,
    {...options, data},
  );
  if (navigated === false) {
    return {ok: false, reason: "superseded", cancelled: true, error: ""};
  }
  return {ok: true, parsed, reference: parsed.reference};
}

async function openPassageReference(reference, options = {}) {
  const result = await navigateFromReference(reference, options);
  return Boolean(result.ok);
}

function renderChapter(data) {
  const reader = document.querySelector("#chapter-reader");
  if (!reader) {
    return;
  }
  const grid = document.createElement("div");
  grid.className = "reader-pane-grid";

  readerTabs.forEach((tab) => {
    if (tab.id === activeReaderTabId && data) {
      tab.data = data;
    }
    if (tab.data) {
      grid.appendChild(createReaderPane(tab.data, tab));
      return;
    }
    const loading = document.createElement("article");
    loading.className = "reader-pane reader-pane-loading";
    loading.dataset.readerPane = tab.id;
    loading.setAttribute("aria-label", `Loading ${readerTabLabel(tab)}`);
    loading.innerHTML = `<p class="empty">Loading ${escapeHtml(readerTabLabel(tab))}...</p>`;
    grid.appendChild(loading);
  });

  reader.innerHTML = "";
  reader.classList.toggle("has-multiple-reader-panes", readerTabs.length > 1);
  reader.appendChild(grid);
  scheduleAppDockVisibilityUpdate();
}

function createReaderPane(data, tab) {
  const pane = document.createElement("article");
  pane.className = "reader-pane";
  pane.dataset.readerPane = tab.id;
  pane.classList.toggle("is-active", tab.id === activeReaderTabId);
  pane.setAttribute("aria-label", `${data.book} ${data.chapter} ${String(data.translation?.id || tab.translation || "").toUpperCase()}`);

  const header = document.createElement("div");
  header.className = "reader-chapter-header";

  const passageHeading = document.createElement("div");
  passageHeading.className = "reader-passage-heading";

  const heading = document.createElement("h3");
  heading.textContent = `${data.book} ${data.chapter}`;

  const translation = data.translation || {};
  const abbreviation = translation.id || String(tab.translation || readerDefaultTranslationId()).toUpperCase();
  const translationBadge = document.createElement("button");
  translationBadge.type = "button";
  translationBadge.className = "reader-translation-badge";
  translationBadge.dataset.translationSelectorTrigger = "true";
  translationBadge.textContent = abbreviation;
  translationBadge.setAttribute(
    "aria-label",
    `Translation: ${abbreviation}. Open translation selector.`,
  );
  translationBadge.title = "Open translation selector";

  passageHeading.appendChild(heading);
  passageHeading.appendChild(translationBadge);
  header.appendChild(passageHeading);
  pane.appendChild(header);

  const paragraph = document.createElement("p");
  paragraph.className = "chapter-text";
  for (const verse of data.verses) {
    const verseSpan = document.createElement("span");
    verseSpan.className = "verse";
    verseSpan.dataset.verse = String(verse.verse);
    const savedSelection = selectedVerseNumbers(tab.selection);
    const isSelected = savedSelection.includes(Number(verse.verse));
    verseSpan.classList.toggle("selected", isSelected);
    if (isSelected) {
      verseSpan.dataset.selected = "true";
    }

    const number = document.createElement("button");
    number.type = "button";
    number.className = "verse-number";
    number.dataset.verseSelect = "true";
    number.textContent = String(verse.verse);
    number.setAttribute(
      "aria-label",
      `Select ${data.book} ${data.chapter}:${verse.verse}`,
    );
    number.setAttribute("aria-pressed", String(isSelected));
    number.addEventListener("click", (event) => {
      activateReaderPaneForElement(verseSpan);
      handleVerseSelectionClick(event, verseSpan);
    });

    const indicators = document.createElement("span");
    indicators.className = "verse-state-indicators";
    indicators.dataset.verseIndicators = "true";

    const text = document.createElement("span");
    text.className = "verse-text";
    text.textContent = verse.text + " ";

    verseSpan.appendChild(number);
    verseSpan.appendChild(indicators);
    verseSpan.appendChild(text);
    paragraph.appendChild(verseSpan);
  }
  pane.appendChild(paragraph);

  const footer = document.createElement("div");
  footer.className = "reader-chapter-footer reader-next-chapter-footer";
  footer.appendChild(createChapterNavButton("prev", "◀ Previous Chapter"));
  footer.appendChild(createChapterNavButton("next", "Next Chapter ▶"));
  pane.appendChild(footer);
  return pane;
}

function currentTranslationAbbreviation() {
  return (
    currentChapter?.translation?.id || selectedTranslationId().toUpperCase()
  );
}

async function handleTranslationSelectorClick(event) {
  const trigger = event.target.closest("[data-translation-selector-trigger]");
  if (!trigger) {
    return;
  }
  activateReaderPaneForElement(trigger);
  event.preventDefault();
  event.stopPropagation();
  await openTranslationSelector(trigger);
}

async function openTranslationSelector(trigger) {
  const dialog = ensureTranslationSelectorDialog();
  if (dialog.hidden) {
    translationSelectorReturnFocus = trigger || document.activeElement;
  }
  dialog.hidden = false;
  document.body.classList.add("translation-selector-open");
  dialog.setAttribute("aria-busy", "true");
  dialog.querySelector("[data-translation-selector-body]").innerHTML =
    `<p class="empty">Loading translations...</p>`;
  try {
    translationCatalogState = await loadTranslationState("/api/translations/catalog");
    renderTranslationSelector(translationCatalogState);
  } catch (error) {
    dialog.querySelector("[data-translation-selector-body]").innerHTML =
      errorHtml(error.message || "Could not load translations.");
  } finally {
    dialog.removeAttribute("aria-busy");
    const closeButton = dialog.querySelector(
      "[data-close-translation-selector]",
    );
    if (closeButton) {
      closeButton.focus();
    }
  }
  dialog.dataset.triggerSelector = trigger ? "reader" : "";
}

function ensureTranslationSelectorDialog() {
  let dialog = document.querySelector("[data-translation-selector]");
  if (dialog) {
    return dialog;
  }
  dialog = document.createElement("div");
  dialog.className = "translation-selector-overlay";
  dialog.dataset.translationSelector = "true";
  dialog.hidden = true;
  dialog.innerHTML = `
    <div class="translation-selector" role="dialog" aria-modal="true" aria-labelledby="translation-selector-title">
      <div class="translation-selector-header">
        <h2 id="translation-selector-title">Translations</h2>
        <button type="button" class="secondary icon-button" data-close-translation-selector aria-label="Close translation selector">×</button>
      </div>
      <div class="translation-selector-body" data-translation-selector-body></div>
    </div>
  `;
  dialog.addEventListener("click", (event) => {
    handleTranslationSelectorDialogClick(event);
    if (
      event.target === dialog ||
      event.target.closest("[data-close-translation-selector]")
    ) {
      closeTranslationSelector();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dialog.hidden) {
      closeTranslationSelector();
    }
  });
  document.body.appendChild(dialog);
  return dialog;
}

function closeTranslationSelector() {
  const dialog = document.querySelector("[data-translation-selector]");
  if (dialog) {
    dialog.hidden = true;
  }
  document.body.classList.remove("translation-selector-open");
  const opener = translationSelectorReturnFocus;
  translationSelectorReturnFocus = null;
  if (opener?.isConnected && opener.getClientRects?.().length) {
    opener.focus?.({preventScroll: true});
  }
  updateReaderMobileChrome();
}

function renderTranslationSelector(state) {
  const body = document.querySelector("[data-translation-selector-body]");
  if (!body) {
    return;
  }
  const sections = translationCatalogWithLocalState(state).sections || {};
  body.innerHTML = "";
  body.appendChild(
    renderTranslationSection("Installed", sections.installed || []),
  );
  const actions = document.createElement("div");
  actions.className =
    "translation-selector-entry-actions translation-import-actions";
  const importer = document.createElement("button");
  importer.type = "button";
  importer.className = "secondary";
  importer.dataset.translationImport = "";
  importer.textContent = "Import Bible";
  actions.appendChild(importer);
  body.appendChild(actions);
}

async function loadTranslationState(url) {
  const state = await requestJson(
    url,
    {},
    "Could not load translations.",
  );
  return mergeDeviceTranslations(state);
}

async function mergeDeviceTranslations(state) {
  const offlineDb = window.BHFOfflineDB;
  if (!offlineDb || typeof offlineDb.list !== "function") {
    return state;
  }
  let localEntries = [];
  try {
    localEntries = (await offlineDb.list("translations"))
      .map(deviceTranslationEntry)
      .filter(Boolean);
  } catch (_error) {
    return state;
  }
  if (!localEntries.length) {
    return state;
  }

  const localIds = new Set(localEntries.map((entry) => entry.id));
  const mergeEntries = (entries) => [
    ...(Array.isArray(entries) ? entries : []).filter(
      (entry) => !localIds.has(String(entry?.id || "").toLowerCase()),
    ),
    ...localEntries,
  ];
  const merged = {
    ...state,
    translations: mergeEntries(state?.translations),
    catalog: mergeEntries(state?.catalog),
    sections: {
      ...(state?.sections || {}),
      installed: mergeEntries(state?.sections?.installed),
    },
  };
  const selected = String(
    readLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY) || "",
  ).toLowerCase();
  if (localIds.has(selected)) {
    merged.default_translation = selected;
  } else if (selected && !["asv", "kjv"].includes(selected)) {
    writeLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY, readerDefaultTranslationId());
  }
  return merged;
}

function deviceTranslationEntry(record) {
  const payload = record?.payload || {};
  const dataset = payload.dataset || {};
  const installation = payload.installation || {};
  if (!installation.device_local || !dataset.translation) {
    return null;
  }
  const translation = dataset.translation;
  const id = String(
    payload.translation_id || translation.id || record.id || "",
  ).toLowerCase();
  if (!id || id === "asv" || id === "kjv") {
    return null;
  }
  return {
    id,
    name: String(translation.name || id.toUpperCase()),
    abbreviation: String(translation.id || id.toUpperCase()).toUpperCase(),
    language: translation.language || "en",
    language_code: translation.language || "en",
    bundled: false,
    install_mode: "device_local",
    license_status: "user_supplied",
    source: translation.source || "device import",
    installed: true,
    default: false,
    can_select: true,
    can_download: false,
    can_remove: true,
    can_set_default: true,
    status_label: "On this device",
    third_party: Boolean(installation.third_party || translation.third_party),
    third_party_notice: installation.third_party
      ? "Third-party resource imported from GitHub. PLAISIO does not host or support this translation."
      : "",
    source_url: translation.source_url || installation.source_url || "",
    source_revision: translation.source_revision || installation.source_revision || "",
    source_filename: translation.source_filename || installation.source_filename || "",
    repository_url: translation.repository_url || installation.repository_url || "",
    imported_at: translation.imported_at || installation.imported_at || "",
    copyright: translation.license || "",
    versification_status: translation.versification_status || installation.versification_status || "unverified",
    versification_note: translation.versification_note || installation.versification_note
      || "Book order and verse numbers are assumed to map directly to the source Hebrew, Aramaic, and Greek token references; versification is not verified.",
    created_date: record.cachedAt || "",
    device_local: true,
    private_local_install: true,
  };
}

function translationCatalogWithLocalState(state) {
  const selectedId = selectedTranslationId();
  const sections = state?.sections || {};
  const installed = Array.isArray(sections.installed) ? sections.installed : [];
  const decoratedInstalled = installed.map((entry) => ({
    ...entry,
    selected: String(entry.id || "").toLowerCase() === selectedId,
    can_select: true,
    can_set_default: true,
    can_remove: !entry.bundled,
    can_download: false,
    status_label: entry.id === "asv"
      ? "Built in"
      : (entry.device_local ? "On this device" : "Installed locally"),
  }));

  return {
    ...state,
    sections: {
      installed: decoratedInstalled,
    },
  };
}

function installedTranslationIds() {
  const ids = new Set(["asv", "kjv"]);
  if (
    translationCatalogState &&
    Array.isArray(translationCatalogState.sections?.installed)
  ) {
    for (const entry of translationCatalogState.sections.installed) {
      const id = String(entry.id || "").toLowerCase();
      if (id) {
        ids.add(id);
      }
    }
  }
  return ids;
}

function selectedTranslationId() {
  const fallback = readerDefaultTranslationId();
  const tabTranslation = String(activeReaderTab()?.translation || "").toLowerCase();
  const stored = String(
    tabTranslation || readLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY) || fallback,
  ).toLowerCase();
  return installedTranslationIds().has(stored) ? stored : fallback;
}

function setSelectedTranslationId(id) {
  const normalized = String(id || readerDefaultTranslationId()).toLowerCase();
  const selected = installedTranslationIds().has(normalized)
    ? normalized
    : readerDefaultTranslationId();
  const tab = activeReaderTab();
  if (tab) {
    tab.translation = selected;
    tab.data = null;
    persistReaderTabs();
  }
  writeLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY, selected);
  syncTranslationSelect(selected);
}

async function persistReaderDefaultTranslation(id) {
  const normalized = String(id || readerDefaultTranslationId()).toLowerCase();
  if (isDeviceLocalTranslation(normalized)) {
    writeLocalStorageValue(BHF_TRANSLATION_STORAGE_KEY, normalized);
    updateTranslationCatalogDefault(normalized);
    setSelectedTranslationId(normalized);
    return normalized;
  }
  const payload = await requestJson(
    "/api/settings/reader",
    {
      method: "PUT",
      headers: {Accept: "application/json", "Content-Type": "application/json"},
      body: JSON.stringify({default_translation: normalized}),
    },
    "Could not update default translation.",
  );
  const persisted = String(
    payload.default_translation || normalized,
  ).toLowerCase();
  updateTranslationCatalogDefault(persisted);
  setSelectedTranslationId(persisted);
  return persisted;
}

function updateTranslationCatalogDefault(id) {
  const normalized = String(id || readerDefaultTranslationId()).toLowerCase();
  if (!translationCatalogState) {
    return;
  }
  translationCatalogState.default_translation = normalized;
  const markDefault = (entries) => {
    if (!Array.isArray(entries)) {
      return;
    }
    for (const entry of entries) {
      entry.default = String(entry.id || "").toLowerCase() === normalized;
    }
  };
  markDefault(translationCatalogState.translations);
  markDefault(translationCatalogState.catalog);
  for (const entries of Object.values(translationCatalogState.sections || {})) {
    markDefault(entries);
  }
}

function readerDefaultTranslationId() {
  return String(
    translationCatalogState?.default_translation
      || document.querySelector("[data-reader-translation]")?.dataset.defaultTranslation
      || "kjv",
  ).toLowerCase();
}

function readLocalStorageValue(key) {
  try {
    return window.localStorage?.getItem(key);
  } catch {
    return null;
  }
}

function writeLocalStorageValue(key, value) {
  try {
    window.localStorage?.setItem(key, value);
  } catch {
    return false;
  }
  return true;
}

async function handleTranslationSelectorDialogClick(event) {
  const download = event.target.closest("[data-translation-download]");
  const importer = event.target.closest("[data-translation-import]");
  const select = event.target.closest("[data-translation-select]");
  const remove = event.target.closest("[data-translation-remove]");
  const makeDefault = event.target.closest("[data-translation-make-default]");
  if (!download && !importer && !select && !remove && !makeDefault) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();

  if (download) {
    await downloadTranslationFromGithub(download.dataset.translationDownload);
    await persistReaderDefaultTranslation(download.dataset.translationDownload);
    translationCatalogState = await loadTranslationState("/api/translations/installed");
    renderTranslationSelector(translationCatalogState);
    closeTranslationSelector();
    await reloadCurrentReaderChapter();
    announceStudyResourceChange("translations", "installed");
    return;
  }
  if (select) {
    await persistReaderDefaultTranslation(select.dataset.translationSelect);
    closeTranslationSelector();
    await reloadCurrentReaderChapter();
    return;
  }
  if (makeDefault) {
    await persistReaderDefaultTranslation(
      makeDefault.dataset.translationMakeDefault,
    );
    renderTranslationSelector(translationCatalogState);
    closeTranslationSelector();
    await reloadCurrentReaderChapter();
    return;
  }
  if (importer) {
    closeTranslationSelector();
    await openTranslationImportDialog();
    return;
  }
  if (remove) {
    await removeInstalledTranslation(remove.dataset.translationRemove);
    translationCatalogState = await loadTranslationState("/api/translations/installed");
    renderTranslationSelector(translationCatalogState);
    await reloadCurrentReaderChapter();
    announceStudyResourceChange("translations", "removed");
  }
}

function installTranslation(id) {
  syncTranslationSelectOptions();
}

function installImportedTranslation(id) {
  syncTranslationSelectOptions();
}

async function removeInstalledTranslation(id) {
  const normalized = String(id || "").toLowerCase();
  if (!normalized || ["asv", "kjv"].includes(normalized)) {
    return;
  }
  if (isDeviceLocalTranslation(normalized)) {
    await removeDeviceTranslation(normalized);
    return;
  }
  await requestJson(
    `/api/translations/${encodeURIComponent(normalized)}`,
    {
      method: "DELETE",
      headers: {Accept: "application/json"},
    },
    "Could not remove translation.",
  );
  const selectedBeforeRemoval = selectedTranslationId();
  if (selectedBeforeRemoval === normalized) {
    setSelectedTranslationId(readerDefaultTranslationId());
  }
}

async function reloadCurrentReaderChapter() {
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  const book = bookSelect?.value || currentChapter?.book || "John";
  const chapter = chapterSelect?.value || currentChapter?.chapter || "1";
  const tab = activeReaderTab();
  if (tab) {
    const readingPosition = currentReaderReadingPosition();
    if (readingPosition) {
      tab.verse = readingPosition.verse;
      tab.verseOffset = readingPosition.offset;
    }
    tab.data = null;
  }
  await loadReaderChapter(book, chapter, {useCache: false});
}

async function downloadTranslationFromGithub(id) {
  const normalized = String(id || "").toLowerCase();
  const metadata = await requestJson(
    `/api/translations/${encodeURIComponent(normalized)}/install`,
    {
      method: "POST",
      headers: {Accept: "application/json"},
    },
    "Could not download translation.",
  );
  persistTranslationDownloadMetadata(normalized, metadata);
  translationCatalogState = await loadTranslationState("/api/translations/installed");
  installTranslation(normalized);
  return metadata;
}

function persistTranslationDownloadMetadata(id, metadata) {
  let stored = {};
  try {
    stored = JSON.parse(
      readLocalStorageValue(BHF_TRANSLATION_DOWNLOAD_METADATA_KEY) || "{}",
    );
  } catch {
    stored = {};
  }
  stored[String(id || "").toLowerCase()] = metadata;
  writeLocalStorageValue(
    BHF_TRANSLATION_DOWNLOAD_METADATA_KEY,
    JSON.stringify(stored),
  );
}

function syncTranslationSelect(translationId = selectedTranslationId()) {
  syncTranslationSelectOptions();
  const translationSelect = document.querySelector("[data-reader-translation]");
  if (translationSelect && translationSelect.value !== translationId) {
    translationSelect.value = translationId;
  }
}

function syncTranslationSelectOptions() {
  const translationSelect = document.querySelector("[data-reader-translation]");
  if (!translationSelect) {
    return;
  }
  const state = translationCatalogState || {};
  const translations = Array.isArray(state.translations)
    ? state.translations
    : [];
  const selectedId = String(
    translationSelect.value || selectedTranslationId() || readerDefaultTranslationId(),
  ).toLowerCase();
  translationSelect.replaceChildren();
  for (const entry of translations) {
    const id = String(entry.id || "").toLowerCase();
    if (!id || !entry.installed) {
      continue;
    }
    const option = document.createElement("option");
    option.value = id;
    option.textContent = translationSelectOptionLabel(
      id,
      installedTranslationIds(),
      entry,
    );
    translationSelect.appendChild(option);
  }

  translationSelect.value = translations.some(
    (entry) =>
      entry.installed && String(entry.id || "").toLowerCase() === selectedId,
  )
    ? selectedId
    : selectedTranslationId();
  if (!translationSelect.options.length) {
    const fallbackOption = document.createElement("option");
    fallbackOption.value = readerDefaultTranslationId();
    fallbackOption.textContent = translationSelectOptionLabel(fallbackOption.value);
    translationSelect.appendChild(fallbackOption);
    translationSelect.value = fallbackOption.value;
  }
}

function translationSelectOptionLabel(
  translationId,
  installedIds = installedTranslationIds(),
  entry = null,
) {
  const normalized = String(translationId || "").toLowerCase();
  const resolved = entry || translationCatalogEntry(normalized);
  const abbreviation = resolved?.abbreviation || normalized.toUpperCase();
  const name = resolved?.name || abbreviation;
  return `${abbreviation} - ${name}`;
}

function isDeviceLocalTranslation(translationId) {
  return Boolean(translationCatalogEntry(translationId)?.device_local);
}

async function removeDeviceTranslation(translationId) {
  const offlineDb = window.BHFOfflineDB;
  if (!offlineDb) {
    throw new Error("Device translation storage is unavailable.");
  }
  const remove = offlineDb.remove || offlineDb.delete;
  if (typeof remove !== "function") {
    throw new Error("Device translation storage is unavailable.");
  }
  const normalized = String(translationId || "").toLowerCase();
  await remove.call(offlineDb, "translations", normalized);
  await remove.call(
    offlineDb,
    "apiResponses",
    `/api/translations/${encodeURIComponent(normalized)}/offline-data`,
  );
  if (selectedTranslationId() === normalized) {
    setSelectedTranslationId(readerDefaultTranslationId());
  }
}

async function importTranslationXml() {
  const form = document.querySelector("[data-translation-import-form]");
  const nameInput = form?.querySelector("[data-translation-import-name]");
  const fileInput = form?.querySelector("[data-translation-import-file]");
  const translationName = String(nameInput?.value || "").trim();
  if (!translationName) {
    throw new Error("Enter a translation name.");
  }
  const file =
    fileInput?.files && fileInput.files.length ? fileInput.files[0] : null;
  if (!file) {
    throw new Error("Choose an XML file to import.");
  }
  const normalized = translationIdFromName(translationName);
  if (!normalized) {
    throw new Error(
      "Use at least two letters or numbers in the translation name.",
    );
  }
  const xmlText = await file.text();
  const payload = parseDeviceTranslationXml(
    xmlText,
    normalized,
    translationName,
    file.name || `${normalized}.xml`,
  );
  const offlineDb = window.BHFOfflineDB;
  if (!offlineDb || typeof offlineDb.cacheApiResponse !== "function") {
    throw new Error("Device translation storage is unavailable.");
  }
  await offlineDb.cacheApiResponse(
    `/api/translations/${encodeURIComponent(normalized)}/offline-data`,
    payload,
  );
  const result = {
    translation_id: normalized,
    installed: true,
    availability: "device_local",
    offline_supported: true,
    device_local: true,
  };
  translationCatalogState = await loadTranslationState("/api/translations/installed");
  installImportedTranslation(normalized);
  await persistReaderDefaultTranslation(normalized);
  return result;
}

function announceStudyResourceChange(resource, action) {
  document.dispatchEvent(new CustomEvent("bhf:study-resources-changed", {
    detail: {resource, action},
  }));
}

function parseDeviceTranslationXml(
  xmlText,
  translationId,
  translationName,
  sourceFilename,
  provenance = null,
  catalogEntry = null,
) {
  const normalizedXml = String(xmlText || "").replace(/^\uFEFF/u, "");
  const documentNode = new DOMParser().parseFromString(normalizedXml, "application/xml");
  if (documentNode.querySelector("parsererror")) {
    throw new Error("Bible XML is not well-formed.");
  }
  const root = documentNode.documentElement;
  const books = [];
  const bookElements = Array.from(documentNode.getElementsByTagName("*"))
    .filter((element) => ["book", "biblebook"].includes(xmlLocalName(element)));
  for (const bookElement of bookElements) {
    const bookName = deviceBookName(bookElement);
    if (!bookName) {
      continue;
    }
    const chapters = [];
    for (const chapterElement of Array.from(bookElement.children || [])
      .filter((element) => xmlLocalName(element) === "chapter")) {
      const chapterNumber = xmlPositiveNumber(chapterElement, ["cnumber", "number", "n", "id"]);
      if (!chapterNumber) {
        continue;
      }
      const verses = [];
      for (const verseElement of Array.from(chapterElement.children || [])
        .filter((element) => ["verse", "vers"].includes(xmlLocalName(element)))) {
        const verseNumber = xmlPositiveNumber(verseElement, ["vnumber", "number", "n", "id"]);
        const text = String(verseElement.textContent || "").replace(/\s+/gu, " ").trim();
        if (verseNumber && text) {
          verses.push({book: bookName, chapter: chapterNumber, verse: verseNumber, text});
        }
      }
      if (verses.length) {
        chapters.push({chapter: chapterNumber, verses});
      }
    }
    if (chapters.length) {
      books.push({
        name: bookName,
        order: BHF_CANONICAL_BOOK_NAMES.indexOf(bookName) + 1,
        chapters,
      });
    }
  }
  if (!books.length || !books.some((book) => book.chapters.some((chapter) => chapter.verses.length))) {
    throw new Error("Bible XML contains no readable books and verses.");
  }
  books.sort((left, right) => left.order - right.order);
  const translation = {
    id: translationId.toUpperCase(),
    name: translationName,
    language: root.getAttribute("language") || root.getAttribute("language_code") || "en",
    publication_year: null,
    edition: catalogEntry?.edition || null,
    license: provenance
      ? (provenance.copyright || "Third-party resource; license status not stated in source metadata.")
      : "User imported local XML; This file comes from the user",
    source: provenance ? provenance.source_url : sourceFilename,
    source_note: provenance
      ? `Imported from GitHub. Third-party resource stored on this device only. Source revision ${provenance.source_revision}.`
      : "Device-only XML import. This file stays on your device.",
    versification_status: "unverified",
    versification_note: "Book order and verse numbers are assumed to map directly to the source Hebrew, Aramaic, and Greek token references; versification is not verified.",
    ...(provenance
      ? {
          third_party: true,
          provider: provenance.provider,
          repository_url: provenance.repository_url,
          source_url: provenance.source_url,
          source_filename: provenance.source_filename,
          source_revision: provenance.source_revision,
          import_token: provenance.import_token || "",
          attribution: provenance.attribution,
          copyright: provenance.copyright,
          import_eligibility: provenance.import_eligibility || "",
          eligibility_reason: provenance.eligibility_reason || "",
          imported_at: provenance.imported_at,
        }
      : {}),
  };
  return {
    translation_id: translationId,
    dataset: {translation, books},
    installation: {
      translation_id: translationId,
      installed: true,
      bundled: false,
      availability: "device_local",
      offline_supported: true,
      private_local_install: true,
      device_local: true,
      versification_status: "unverified",
      versification_note: "Book order and verse numbers are assumed to map directly to the source Hebrew, Aramaic, and Greek token references; versification is not verified.",
      ...(provenance
        ? {
            third_party: true,
            origin: "github_import",
            provider: provenance.provider,
            repository_url: provenance.repository_url,
            source_url: provenance.source_url,
            source_filename: provenance.source_filename,
            source_revision: provenance.source_revision,
            import_token: provenance.import_token || "",
            import_eligibility: provenance.import_eligibility || "",
            eligibility_reason: provenance.eligibility_reason || "",
            imported_at: provenance.imported_at,
          }
        : {}),
    },
  };
}

function xmlLocalName(element) {
  return String(element?.localName || element?.nodeName || "")
    .split(":")
    .pop()
    .toLowerCase();
}

function xmlAttribute(element, names) {
  for (const name of names) {
    const value = element?.getAttribute(name);
    if (value) {
      return value;
    }
  }
  return "";
}

function xmlPositiveNumber(element, names) {
  const match = String(xmlAttribute(element, names)).match(/\d+/u);
  return match ? Number(match[0]) : 0;
}

function deviceBookName(bookElement) {
  const rawName = xmlAttribute(bookElement, ["bname", "name", "book", "osisID"]);
  const rawNumber = xmlPositiveNumber(bookElement, ["bnumber", "number", "n", "id"]);
  if (rawNumber >= 1 && rawNumber <= BHF_CANONICAL_BOOK_NAMES.length) {
    return BHF_CANONICAL_BOOK_NAMES[rawNumber - 1];
  }
  const compact = rawName.toLowerCase().replace(/[^a-z0-9]/gu, "");
  const aliases = {
    gen: "Genesis", ex: "Exodus", lev: "Leviticus", num: "Numbers", deut: "Deuteronomy",
    ps: "Psalms", psalm: "Psalms", songofsolomon: "Song of Songs", canticles: "Song of Songs",
    rev: "Revelation",
  };
  if (aliases[compact]) {
    return aliases[compact];
  }
  return BHF_CANONICAL_BOOK_NAMES.find(
    (name) => name.toLowerCase().replace(/[^a-z0-9]/gu, "") === compact,
  ) || "";
}

let githubTranslationCatalogState = {
  status: "idle",
  catalog: null,
  promise: null,
  error: null,
};
let githubTranslationDownloadController = null;
let githubImportInFlight = null;
let githubImportDialogSession = 0;
const GITHUB_IMPORT_LOCK_NAME = "plaisio-github-translation-import";
const GITHUB_IMPORT_LEASE_KEY = "plaisio-github-translation-import-lease";
const GITHUB_IMPORT_LEASE_MS = 180000;
const GITHUB_IMPORT_ACK_KEY = "plaisio-github-import-lawful-use-ack";
let githubImportAcknowledgedInMemory = false;
let pendingGithubImportId = null;

function githubImportAcknowledged() {
  if (githubImportAcknowledgedInMemory) {
    return true;
  }
  try {
    if (window.sessionStorage?.getItem(GITHUB_IMPORT_ACK_KEY) === "true") {
      githubImportAcknowledgedInMemory = true;
      return true;
    }
  } catch (_error) {
    // Session storage can be unavailable; the in-memory flag still applies.
  }
  return false;
}

function acknowledgeGithubImport() {
  githubImportAcknowledgedInMemory = true;
  try {
    window.sessionStorage?.setItem(GITHUB_IMPORT_ACK_KEY, "true");
  } catch (_error) {
    // Session storage can be unavailable; the in-memory flag still applies.
  }
}

function createGithubImportToken() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function acquireGithubImportLock() {
  const locks = typeof navigator !== "undefined" ? navigator.locks : null;
  if (locks && typeof locks.request === "function") {
    return new Promise((resolve, reject) => {
      let releaseHold = null;
      const hold = new Promise((release) => {
        releaseHold = release;
      });
      locks.request(
        GITHUB_IMPORT_LOCK_NAME,
        {ifAvailable: true},
        (lock) => {
          if (!lock) {
            resolve(null);
            return undefined;
          }
          resolve(() => {
            if (releaseHold) {
              releaseHold();
            }
          });
          return hold;
        },
      ).catch(reject);
    });
  }
  const owner = createGithubImportToken();
  try {
    const storage = window.localStorage;
    const existing = JSON.parse(storage?.getItem(GITHUB_IMPORT_LEASE_KEY) || "null");
    if (existing && existing.owner !== owner && Number(existing.expiresAt) > Date.now()) {
      return Promise.resolve(null);
    }
    const lease = {owner, expiresAt: Date.now() + GITHUB_IMPORT_LEASE_MS};
    storage?.setItem(GITHUB_IMPORT_LEASE_KEY, JSON.stringify(lease));
    const stored = JSON.parse(storage?.getItem(GITHUB_IMPORT_LEASE_KEY) || "null");
    if (!stored || stored.owner !== owner) {
      return Promise.resolve(null);
    }
    return Promise.resolve(() => {
      try {
        const current = JSON.parse(
          window.localStorage?.getItem(GITHUB_IMPORT_LEASE_KEY) || "null",
        );
        if (!current || current.owner === owner) {
          window.localStorage?.removeItem(GITHUB_IMPORT_LEASE_KEY);
        }
      } catch (_error) {
        // Best-effort lock cleanup.
      }
    });
  } catch (_error) {
    return Promise.resolve(() => {});
  }
}

function githubImportArtifactToken(record) {
  const payload = record?.payload || {};
  return String(
    payload.installation?.import_token
      || payload.dataset?.translation?.import_token
      || "",
  );
}

async function removeGithubImportArtifacts(offlineDb, normalizedId, offlineDataUrl, token) {
  try {
    const record = await offlineDb.get("translations", normalizedId);
    if (record && githubImportArtifactToken(record) === token) {
      await offlineDb.remove("translations", normalizedId);
    }
  } catch (_error) {
    // Best-effort cleanup; never delete records this import did not write.
  }
  try {
    const response = await offlineDb.get("apiResponses", offlineDataUrl);
    if (response && githubImportArtifactToken(response) === token) {
      await offlineDb.remove("apiResponses", offlineDataUrl);
    }
  } catch (_error) {
    // Best-effort cleanup; never delete records this import did not write.
  }
}

async function openTranslationImportDialog() {
  githubImportDialogSession += 1;
  document.body.classList.add("translation-selector-open");
  try {
    translationCatalogState = await loadTranslationState("/api/translations/installed");
    const dialog = ensureTranslationImportDialog();
    renderTranslationImportDialogDetails();
    resetGithubImportDialog();
    dialog.hidden = false;
    const nameInput = dialog.querySelector("[data-translation-import-name]");
    if (nameInput) {
      nameInput.value = "";
    }
    const fileInput = dialog.querySelector("[data-translation-import-file]");
    if (fileInput) {
      fileInput.value = "";
    }
    void loadGithubImportCatalogIntoDialog();
  } catch (error) {
    document.body.classList.remove("translation-selector-open");
    throw error;
  }
}

function setTranslationImportTab(tabName) {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (!dialog) {
    return;
  }
  const selected = tabName === "manual" ? "manual" : "github";
  dialog.dataset.importDialogTab = selected;
  for (const tab of dialog.querySelectorAll("[data-translation-import-tab]")) {
    const active = tab.dataset.translationImportTab === selected;
    tab.setAttribute("aria-selected", active ? "true" : "false");
    tab.tabIndex = active ? 0 : -1;
  }
  const githubPanel = dialog.querySelector("[data-github-import-section]");
  if (githubPanel) {
    githubPanel.hidden = selected !== "github";
  }
  const manualPanel = dialog.querySelector("[data-translation-import-manual]");
  if (manualPanel) {
    manualPanel.hidden = selected !== "manual";
  }
}

function openGithubImportConsent(translationId) {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const consent = dialog?.querySelector("[data-github-import-consent]");
  if (!dialog || !consent) {
    return;
  }
  pendingGithubImportId = String(translationId || "").toLowerCase();
  const confirm = consent.querySelector("[data-github-import-confirm]");
  if (confirm) {
    confirm.checked = false;
  }
  const proceed = consent.querySelector("[data-github-import-confirm-continue]");
  if (proceed) {
    proceed.disabled = true;
  }
  consent.hidden = false;
  dialog.dataset.githubImportConsentState = "open";
}

function closeGithubImportConsent({discardPending = true} = {}) {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const consent = dialog?.querySelector("[data-github-import-consent]");
  if (consent) {
    consent.hidden = true;
  }
  if (dialog) {
    dialog.dataset.githubImportConsentState = "closed";
  }
  if (discardPending) {
    pendingGithubImportId = null;
  }
}

function updateGithubConsentContinueState() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const consent = dialog?.querySelector("[data-github-import-consent]");
  if (!consent) {
    return;
  }
  const confirmed = Boolean(
    consent.querySelector("[data-github-import-confirm]")?.checked,
  );
  const proceed = consent.querySelector("[data-github-import-confirm-continue]");
  if (proceed) {
    proceed.disabled = !confirmed;
  }
}

async function confirmGithubImportConsent() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const consent = dialog?.querySelector("[data-github-import-consent]");
  const confirm = consent?.querySelector("[data-github-import-confirm]");
  if (!dialog || !consent || !confirm?.checked) {
    return;
  }
  acknowledgeGithubImport();
  const translationId = pendingGithubImportId;
  pendingGithubImportId = null;
  consent.hidden = true;
  dialog.dataset.githubImportConsentState = "closed";
  updateGithubImportButtonState();
  if (!translationId) {
    return;
  }
  const session = githubImportDialogSession;
  try {
    await importGithubTranslation(translationId);
  } catch (error) {
    if (session === githubImportDialogSession) {
      setGithubImportStatus(
        error?.message || "Could not import the translation from GitHub.",
        "error",
      );
    }
  }
}

function handleTranslationImportTabKeydown(event) {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
    return;
  }
  const tab = event.target.closest("[data-translation-import-tab]");
  if (!tab) {
    return;
  }
  event.preventDefault();
  const dialog = tab.closest("[data-translation-import-dialog]");
  const tabs = Array.from(
    dialog?.querySelectorAll("[data-translation-import-tab]") || [],
  );
  if (!tabs.length) {
    return;
  }
  const index = tabs.indexOf(tab);
  const delta = event.key === "ArrowRight" ? 1 : -1;
  const next = tabs[(index + delta + tabs.length) % tabs.length];
  const nextName = next.dataset.translationImportTab;
  setTranslationImportTab(nextName);
  next.focus();
}

function ensureTranslationImportDialog() {
  let dialog = document.querySelector("[data-translation-import-dialog]");
  if (dialog) {
    return dialog;
  }
  dialog = document.createElement("div");
  dialog.className = "translation-selector-overlay";
  dialog.dataset.translationImportDialog = "true";
  dialog.hidden = true;
  dialog.innerHTML = `
    <form class="translation-selector translation-import-dialog" data-translation-import-form role="dialog" aria-modal="true" aria-labelledby="translation-import-title">
      <div class="translation-selector-header">
        <h2 id="translation-import-title">Import Bible</h2>
        <button type="button" class="secondary icon-button translation-selector-close" data-close-translation-import aria-label="Close import dialog">×</button>
      </div>
      <div class="translation-import-tabs" role="tablist" aria-label="Import method">
        <button type="button" class="translation-import-tab" id="translation-import-tab-github" role="tab" aria-selected="true" aria-controls="translation-import-panel-github" data-translation-import-tab="github">From GitHub</button>
        <button type="button" class="translation-import-tab" id="translation-import-tab-manual" role="tab" aria-selected="false" aria-controls="translation-import-panel-manual" data-translation-import-tab="manual" tabindex="-1">Upload XML</button>
      </div>
      <div class="translation-selector-body" data-translation-import-body>
        <section class="translation-import-section" id="translation-import-panel-github" role="tabpanel" aria-labelledby="translation-import-tab-github" data-github-import-section>
          <h3 id="translation-import-github-heading" class="translation-import-panel-heading">Import from GitHub</h3>
          <label class="translation-import-field translation-import-search">
            <span>Search translations</span>
            <input type="search" data-github-import-search placeholder="Search by abbreviation or name" autocomplete="off" aria-controls="translation-github-list" enterkeyhint="search">
          </label>
          <div class="translation-github-status-row">
            <p class="translation-github-status" data-github-import-status role="status" aria-live="polite" data-tone="info" hidden></p>
            <button type="button" class="secondary" data-github-import-retry hidden>Retry</button>
          </div>
          <div class="translation-selector-list translation-github-list" id="translation-github-list" data-github-import-list role="list" aria-label="English translations available from GitHub"></div>
          <details class="translation-github-repository-details">
            <summary>Source details</summary>
            <div class="translation-github-source">
              <span class="translation-github-icon" aria-hidden="true">
                <svg viewBox="0 0 16 16" width="16" height="16" focusable="false"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>
              </span>
              <a href="https://github.com/Beblia/Holy-Bible-XML-Format" target="_blank" rel="noopener noreferrer" data-github-repository-link>Beblia/Holy-Bible-XML-Format</a>
            </div>
            <p class="translation-github-source-note">Third-party translation XML files are hosted on GitHub. PLAISIO does not host or distribute them.</p>
          </details>
          <p class="translation-github-footer" data-github-import-footer>Imported translations are stored on this device only.</p>
        </section>
        <section class="translation-import-section" id="translation-import-panel-manual" role="tabpanel" aria-labelledby="translation-import-tab-manual" data-translation-import-manual hidden>
          <h3 id="translation-import-manual-heading" class="translation-import-panel-heading">Import Your Own XML File</h3>
          <label class="translation-import-field">
            <span>Translation name</span>
            <input type="text" data-translation-import-name autocomplete="off" required>
          </label>
          <div data-translation-import-details></div>
          <label class="translation-import-field">
            <span>XML file</span>
            <input type="file" accept=".xml,application/xml,text/xml" data-translation-import-file required>
          </label>
          <label class="check translation-import-confirm">
            <input type="checkbox" data-translation-import-confirm required>
            <span>I confirm that I obtained this XML file lawfully and have the right to use it on this device.</span>
          </label>
          <div class="translation-selector-entry-actions translation-import-actions">
            <button type="button" class="secondary" data-close-translation-import>Cancel</button>
            <button type="submit">Import Bible</button>
          </div>
        </section>
      </div>
      <div class="translation-import-consent" data-github-import-consent hidden role="dialog" aria-modal="true" aria-labelledby="translation-import-consent-title">
        <div class="translation-import-consent-panel">
          <div class="translation-import-consent-header">
            <h3 id="translation-import-consent-title">Before you import</h3>
            <button type="button" class="secondary icon-button translation-selector-close" data-close-github-import-consent aria-label="Close confirmation">×</button>
          </div>
          <div class="translation-import-consent-body">
            <p class="translation-license-explanation" data-github-import-disclaimer>PLAISIO supports XML imports but does not endorse, host, distribute, or provide support for third-party translation resources; users are responsible for obtaining translations lawfully.</p>
            <label class="check translation-import-confirm">
              <input type="checkbox" data-github-import-confirm>
              <span>I confirm that I have the right to use the translation I import on this device.</span>
            </label>
          </div>
          <div class="translation-selector-entry-actions translation-import-actions">
            <button type="button" class="secondary" data-close-github-import-consent>Cancel</button>
            <button type="button" data-github-import-confirm-continue disabled>Continue</button>
          </div>
        </div>
      </div>
    </form>
  `;
  dialog.addEventListener("click", (event) => {
    if (
      event.target === dialog ||
      event.target.closest("[data-close-translation-import]")
    ) {
      closeTranslationImportDialog();
      return;
    }
    if (event.target.closest("[data-translation-import-tab]")) {
      setTranslationImportTab(
        event.target.closest("[data-translation-import-tab]").dataset.translationImportTab,
      );
      return;
    }
    if (
      event.target.matches("[data-github-import-consent]") ||
      event.target.closest("[data-close-github-import-consent]")
    ) {
      event.preventDefault();
      closeGithubImportConsent();
      return;
    }
    if (event.target.closest("[data-github-import-confirm-continue]")) {
      event.preventDefault();
      void confirmGithubImportConsent();
      return;
    }
    if (event.target.closest("[data-github-translation-import]")) {
      void handleGithubTranslationImportClick(event);
      return;
    }
    if (event.target.closest("[data-github-import-retry]")) {
      event.preventDefault();
      void loadGithubImportCatalogIntoDialog({force: true});
    }
  });
  const form = dialog.querySelector("[data-translation-import-form]");
  form.addEventListener("submit", submitTranslationImportForm);
  form.addEventListener("keydown", handleTranslationImportTabKeydown);
  const githubConfirm = dialog.querySelector("[data-github-import-confirm]");
  githubConfirm?.addEventListener("change", () => {
    updateGithubConsentContinueState();
    updateGithubImportButtonState();
  });
  const githubSearch = dialog.querySelector("[data-github-import-search]");
  githubSearch?.addEventListener("input", () => {
    renderGithubTranslationList();
  });
  githubSearch?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dialog.hidden) {
      const consent = dialog.querySelector("[data-github-import-consent]");
      if (consent && !consent.hidden) {
        closeGithubImportConsent();
      } else {
        closeTranslationImportDialog();
      }
    }
  });
  document.body.appendChild(dialog);
  return dialog;
}

function closeTranslationImportDialog() {
  githubImportDialogSession += 1;
  if (githubTranslationDownloadController) {
    githubTranslationDownloadController.abort();
    githubTranslationDownloadController = null;
  }
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (dialog) {
    dialog.hidden = true;
    const consent = dialog.querySelector("[data-github-import-consent]");
    if (consent) {
      consent.hidden = true;
    }
    dialog.dataset.githubImportConsentState = "closed";
  }
  pendingGithubImportId = null;
  document.body.classList.remove("translation-selector-open");
}

function renderTranslationImportDialogDetails() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const details = dialog?.querySelector("[data-translation-import-details]");
  if (!details) {
    return;
  }
  details.innerHTML = "";
  const notice = document.createElement("p");
  notice.className = "translation-license-explanation";
  notice.textContent =
    "The imported file stays on this device.";
  details.appendChild(notice);
}

function githubTranslationModule() {
  return window.BHFGitHubTranslations || null;
}

function setGithubImportStatus(message, tone = "info") {
  const status = document.querySelector(
    "[data-translation-import-dialog] [data-github-import-status]",
  );
  if (!status) {
    return;
  }
  status.textContent = String(message || "");
  status.dataset.tone = tone;
  status.hidden = !message;
}

function setGithubImportBusy(busy) {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (!dialog) {
    return;
  }
  dialog.dataset.githubImportBusy = busy ? "true" : "false";
  updateGithubImportButtonState();
}

function updateGithubImportButtonState() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (!dialog) {
    return;
  }
  const busy = dialog.dataset.githubImportBusy === "true";
  for (const button of dialog.querySelectorAll("[data-github-translation-import]")) {
    button.disabled = busy;
  }
}

function resetGithubImportDialog() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (!dialog) {
    return;
  }
  const confirm = dialog.querySelector("[data-github-import-confirm]");
  if (confirm) {
    confirm.checked = false;
  }
  const consent = dialog.querySelector("[data-github-import-consent]");
  if (consent) {
    consent.hidden = true;
  }
  dialog.dataset.githubImportConsentState = "closed";
  pendingGithubImportId = null;
  updateGithubConsentContinueState();
  setTranslationImportTab("github");
  const search = dialog.querySelector("[data-github-import-search]");
  if (search) {
    search.value = "";
  }
  const retry = dialog.querySelector("[data-github-import-retry]");
  if (retry) {
    retry.hidden = true;
  }
  setGithubImportStatus("");
  const list = dialog.querySelector("[data-github-import-list]");
  if (list) {
    list.replaceChildren();
  }
  dialog.dataset.githubImportBusy = githubImportInFlight ? "true" : "false";
  if (githubTranslationCatalogState.status === "ready") {
    renderGithubTranslationList();
  } else {
    updateGithubImportButtonState();
  }
}

async function loadGithubTranslationCatalog(force = false) {
  const module = githubTranslationModule();
  if (!module) {
    throw new Error("GitHub translation import is not available.");
  }
  if (
    !force
    && githubTranslationCatalogState.status === "ready"
    && githubTranslationCatalogState.catalog
  ) {
    return githubTranslationCatalogState.catalog;
  }
  if (
    !force
    && githubTranslationCatalogState.status === "loading"
    && githubTranslationCatalogState.promise
  ) {
    return githubTranslationCatalogState.promise;
  }
  const promise = (async () => {
    let response;
    try {
      response = await fetch(module.CATALOG_PATH, {
        headers: {Accept: "application/json"},
        credentials: "same-origin",
      });
    } catch (_error) {
      throw new Error("Could not load the GitHub translation catalog.");
    }
    if (!response.ok) {
      throw new Error("Could not load the GitHub translation catalog.");
    }
    let payload;
    try {
      payload = await response.json();
    } catch (_error) {
      throw new Error("Could not load the GitHub translation catalog.");
    }
    try {
      return module.validateCatalog(payload);
    } catch (error) {
      throw new Error(error?.message || "Could not load the GitHub translation catalog.");
    }
  })();
  githubTranslationCatalogState = {
    status: "loading",
    catalog: null,
    promise,
    error: null,
  };
  try {
    const catalog = await promise;
    githubTranslationCatalogState = {
      status: "ready",
      catalog,
      promise: null,
      error: null,
    };
    return catalog;
  } catch (error) {
    githubTranslationCatalogState = {
      status: "error",
      catalog: null,
      promise: null,
      error,
    };
    throw error;
  }
}

async function loadGithubImportCatalogIntoDialog({force = false} = {}) {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  if (!dialog) {
    return;
  }
  const retry = dialog.querySelector("[data-github-import-retry]");
  if (retry) {
    retry.hidden = true;
  }
  const list = dialog.querySelector("[data-github-import-list]");
  if (list) {
    list.setAttribute("aria-busy", "true");
  }
  setGithubImportStatus("Loading GitHub translation catalog...");
  try {
    await loadGithubTranslationCatalog(force);
    setGithubImportStatus("");
    renderGithubTranslationList();
  } catch (error) {
    if (list) {
      list.replaceChildren();
    }
    setGithubImportStatus(
      error?.message || "Could not load the GitHub translation catalog.",
      "error",
    );
    if (retry) {
      retry.hidden = false;
    }
  } finally {
    if (list) {
      list.removeAttribute("aria-busy");
    }
  }
}

function renderGithubTranslationList() {
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const list = dialog?.querySelector("[data-github-import-list]");
  if (!list) {
    return;
  }
  const module = githubTranslationModule();
  const catalog =
    githubTranslationCatalogState.status === "ready"
      ? githubTranslationCatalogState.catalog
      : null;
  const search = dialog.querySelector("[data-github-import-search]");
  list.replaceChildren();
  if (!module || !catalog) {
    updateGithubImportButtonState();
    return;
  }
  const entries = module.filterCatalog(catalog.translations, search?.value || "");
  if (!entries.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.dataset.githubImportEmpty = "true";
    empty.textContent = "No translations match your search.";
    list.appendChild(empty);
    updateGithubImportButtonState();
    return;
  }
  const installed = installedTranslationIds();
  for (const entry of entries) {
    list.appendChild(renderGithubTranslationEntry(entry, {installed}));
  }
  updateGithubImportButtonState();
}

function githubDetailRow(label, value, className) {
  const paragraph = document.createElement("p");
  paragraph.className = className;
  const labelElement = document.createElement("span");
  labelElement.className = "translation-github-detail-label";
  labelElement.textContent = `${label}: `;
  paragraph.append(labelElement, value);
  return paragraph;
}

function renderGithubTranslationEntry(entry, {installed}) {
  const module = githubTranslationModule();
  const state = module.entryState(entry, installed);
  const row = document.createElement("article");
  row.className = "translation-selector-entry translation-github-entry";
  row.dataset.githubTranslationId = entry.id;
  row.dataset.githubImportEligibility = entry.import_eligibility;
  row.setAttribute("role", "listitem");

  const main = document.createElement("div");
  main.className = "translation-selector-entry-main translation-github-main";
  const primary = document.createElement("div");
  primary.className = "translation-github-row";

  const title = document.createElement("h4");
  title.className = "translation-github-title";
  title.setAttribute("aria-label", `${entry.abbreviation} — ${entry.name}`);
  const abbreviation = document.createElement("span");
  abbreviation.className = "translation-github-abbreviation";
  abbreviation.textContent = entry.abbreviation;
  const name = document.createElement("span");
  name.className = "translation-github-name";
  name.textContent = entry.name;
  title.append(abbreviation, name);
  primary.appendChild(title);

  const controls = document.createElement("div");
  controls.className = "translation-selector-entry-actions translation-github-row-actions";
  if (state.installed) {
    const installedBadge = document.createElement("span");
    installedBadge.className = "translation-license-indicator";
    installedBadge.dataset.githubTranslationInstalled = entry.id;
    installedBadge.textContent = "Installed";
    controls.appendChild(installedBadge);
  } else if (state.canImport) {
    const importButton = document.createElement("button");
    importButton.type = "button";
    importButton.className = "secondary";
    importButton.dataset.githubTranslationImport = entry.id;
    importButton.textContent = "Import";
    importButton.title = state.eligible
      ? "Download this public-domain source from GitHub and store it on this device."
      : "Download this third-party source from GitHub and store it on this device. Confirm you have the right to use it.";
    controls.appendChild(importButton);
  }
  primary.appendChild(controls);
  main.appendChild(primary);

  const details = document.createElement("details");
  details.className = "translation-github-details";
  const summary = document.createElement("summary");
  summary.textContent = "Details";
  details.appendChild(summary);
  const detailsBody = document.createElement("div");
  detailsBody.className = "translation-github-details-body";
  const meta = document.createElement("p");
  meta.className = "translation-github-meta";
  meta.textContent = module.THIRD_PARTY_SOURCE_LABEL;
  detailsBody.appendChild(meta);
  if (entry.edition) {
    detailsBody.appendChild(
      githubDetailRow("Edition", entry.edition, "translation-github-edition"),
    );
  }
  if (entry.copyright) {
    detailsBody.appendChild(
      githubDetailRow("Copyright", entry.copyright, "translation-github-copyright"),
    );
  }
  if (entry.attribution) {
    detailsBody.appendChild(
      githubDetailRow("Attribution", entry.attribution, "translation-github-attribution"),
    );
  }
  const sourceMeta = document.createElement("p");
  sourceMeta.className = "translation-github-source-meta";
  sourceMeta.textContent = entry.source_revision
    ? `${entry.xml_filename || "Source XML"} · Revision ${String(entry.source_revision).slice(0, 12)}`
    : String(entry.xml_filename || "Source XML");
  detailsBody.appendChild(sourceMeta);
  const sourceRow = document.createElement("p");
  sourceRow.className = "translation-license-actions";
  const link = document.createElement("a");
  link.href = module.sourcePageUrl(entry);
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "View source file";
  sourceRow.appendChild(link);
  detailsBody.appendChild(sourceRow);
  details.appendChild(detailsBody);
  main.appendChild(details);
  row.appendChild(main);
  return row;
}

async function handleGithubTranslationImportClick(event) {
  const button = event.target.closest("[data-github-translation-import]");
  if (!button) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  const translationId = String(
    button.dataset.githubTranslationImport || "",
  ).toLowerCase();
  if (!githubImportAcknowledged()) {
    openGithubImportConsent(translationId);
    return;
  }
  const session = githubImportDialogSession;
  try {
    await importGithubTranslation(translationId);
  } catch (error) {
    if (session === githubImportDialogSession) {
      setGithubImportStatus(
        error?.message || "Could not import the translation from GitHub.",
        "error",
      );
    }
  }
}

async function downloadGithubTranslationXml(entry, onProgress) {
  const module = githubTranslationModule();
  const controller = new AbortController();
  githubTranslationDownloadController = controller;
  const timeoutId = window.setTimeout(
    () => controller.abort(),
    module.DOWNLOAD_TIMEOUT_MS,
  );
  try {
    let response;
    try {
      response = await fetch(entry.xml_url, {
        method: "GET",
        headers: {Accept: "application/xml, text/xml, text/plain"},
        signal: controller.signal,
        credentials: "omit",
        cache: "no-store",
        referrerPolicy: "no-referrer",
      });
    } catch (error) {
      throw new Error(module.networkErrorMessage(error));
    }
    if (!response.ok) {
      throw new Error(module.httpStatusMessage(response.status));
    }
    const declaredLength = module.contentLength(
      response.headers.get("Content-Length"),
    );
    if (declaredLength > module.MAX_DOWNLOAD_BYTES) {
      throw new Error(module.tooLargeMessage());
    }
    let xmlText = "";
    if (response.body && typeof response.body.getReader === "function") {
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let received = 0;
      try {
        while (true) {
          const {done, value} = await reader.read();
          if (done) {
            break;
          }
          received += value.byteLength;
          if (received > module.MAX_DOWNLOAD_BYTES) {
            await reader.cancel().catch(() => undefined);
            throw new Error(module.tooLargeMessage());
          }
          xmlText += decoder.decode(value, {stream: true});
          if (typeof onProgress === "function") {
            onProgress(module.downloadProgressText(received, declaredLength));
          }
        }
      } catch (error) {
        if (module.isTooLargeError(error)) {
          throw error;
        }
        throw new Error(
          controller.signal.aborted
            ? module.networkErrorMessage({name: "AbortError"})
            : module.networkErrorMessage(error),
        );
      }
      xmlText += decoder.decode();
    } else {
      try {
        xmlText = await response.text();
      } catch (error) {
        throw new Error(
          controller.signal.aborted
            ? module.networkErrorMessage({name: "AbortError"})
            : module.networkErrorMessage(error),
        );
      }
      if (new TextEncoder().encode(xmlText).byteLength > module.MAX_DOWNLOAD_BYTES) {
        throw new Error(module.tooLargeMessage());
      }
    }
    if (!xmlText || !xmlText.trim()) {
      throw new Error("The downloaded XML file is empty.");
    }
    return xmlText;
  } finally {
    window.clearTimeout(timeoutId);
    if (githubTranslationDownloadController === controller) {
      githubTranslationDownloadController = null;
    }
  }
}

async function importGithubTranslation(translationId) {
  const module = githubTranslationModule();
  if (!module) {
    throw new Error("GitHub translation import is not available.");
  }
  const dialog = document.querySelector("[data-translation-import-dialog]");
  const confirm = dialog?.querySelector("[data-github-import-confirm]");
  if (!dialog || !(githubImportAcknowledged() || confirm?.checked)) {
    throw new Error(
      "Confirm that you have the right to use the translation before importing.",
    );
  }
  const normalizedId = String(translationId || "").toLowerCase();
  if (githubImportInFlight) {
    setGithubImportStatus(
      "Another translation import is already in progress. Wait for it to finish, then try again.",
    );
    return null;
  }
  const operation = {
    id: normalizedId,
    token: createGithubImportToken(),
    session: githubImportDialogSession,
  };
  githubImportInFlight = operation;
  setGithubImportBusy(true);
  let releaseLock = null;
  const statusForOperation = (message, tone = "info") => {
    if (operation.session === githubImportDialogSession) {
      setGithubImportStatus(message, tone);
    }
  };
  try {
    releaseLock = await acquireGithubImportLock();
    if (!releaseLock) {
      throw new Error(
        "Another translation import is already in progress in another tab. Wait for it to finish, then try again.",
      );
    }
    const catalog = await loadGithubTranslationCatalog();
    const entry = catalog.translations.find(
      (item) => String(item.id || "").toLowerCase() === normalizedId,
    );
    if (!entry) {
      throw new Error("Choose a translation from the GitHub catalog.");
    }
    module.validateCatalogEntry(entry);
    const offlineDb = window.BHFOfflineDB;
    if (
      !offlineDb
      || typeof offlineDb.cacheApiResponse !== "function"
      || typeof offlineDb.get !== "function"
      || typeof offlineDb.remove !== "function"
    ) {
      throw new Error("Device translation storage is unavailable.");
    }
    if (installedTranslationIds().has(normalizedId)) {
      statusForOperation(`${entry.abbreviation} is already installed on this device.`);
      if (operation.session === githubImportDialogSession) {
        translationCatalogState = await loadTranslationState("/api/translations/installed");
        renderGithubTranslationList();
      }
      return null;
    }
    const offlineDataUrl = `/api/translations/${encodeURIComponent(normalizedId)}/offline-data`;
    const existingRecord = await offlineDb.get("translations", normalizedId);
    const existingApiResponse = await offlineDb.get("apiResponses", offlineDataUrl);
    const existingClass = module.classifyExistingRecord(existingRecord, entry);
    if (existingClass === "duplicate") {
      statusForOperation(
        `${entry.abbreviation} is already imported on this device. Remove it first to import it again.`,
      );
      if (operation.session === githubImportDialogSession) {
        translationCatalogState = await loadTranslationState("/api/translations/installed");
        renderGithubTranslationList();
      }
      return null;
    }
    if (existingClass === "conflict" || (!existingRecord && existingApiResponse)) {
      statusForOperation(
        `A different record with the ID "${entry.id}" is already on this device. Remove it before importing this source.`,
        "error",
      );
      return null;
    }
    statusForOperation(`Downloading ${entry.abbreviation} from GitHub...`);
    const xmlText = await downloadGithubTranslationXml(entry, (text) => {
      statusForOperation(text);
    });
    statusForOperation(`Validating ${entry.abbreviation} XML...`);
    const provenance = {
      ...module.buildProvenance(entry),
      import_token: operation.token,
    };
    const payload = parseDeviceTranslationXml(
      xmlText,
      normalizedId,
      entry.name,
      entry.xml_filename || `${normalizedId}.xml`,
      provenance,
      entry,
    );
    module.validateImportedDataset(payload, entry);
    if (operation.session !== githubImportDialogSession) {
      return null;
    }
    statusForOperation(`Saving ${entry.abbreviation} to this device...`);
    const latestRecord = await offlineDb.get("translations", normalizedId);
    const latestApiResponse = await offlineDb.get("apiResponses", offlineDataUrl);
    if (latestRecord || latestApiResponse) {
      if (latestRecord && module.classifyExistingRecord(latestRecord, entry) === "duplicate") {
        statusForOperation(
          `${entry.abbreviation} is already imported on this device. Remove it first to import it again.`,
        );
      } else {
        statusForOperation(
          `A different record with the ID "${entry.id}" is already on this device. Remove it before importing this source.`,
          "error",
        );
      }
      return null;
    }
    try {
      await offlineDb.cacheApiResponse(offlineDataUrl, payload);
    } catch (error) {
      await removeGithubImportArtifacts(
        offlineDb,
        normalizedId,
        offlineDataUrl,
        operation.token,
      );
      if (module.isQuotaError(error)) {
        throw new Error(
          "There is not enough storage on this device to save this translation.",
        );
      }
      throw new Error(
        "The translation could not be saved on this device. Try again or import your own XML file.",
      );
    }
    translationCatalogState = await loadTranslationState("/api/translations/installed");
    installImportedTranslation(normalizedId);
    await persistReaderDefaultTranslation(normalizedId);
    await reloadCurrentReaderChapter();
    announceStudyResourceChange("translations", "imported");
    statusForOperation(
      `${entry.abbreviation} — ${entry.name} was imported and is available in the Bible reader on this device.`,
      "success",
    );
    return {
      translation_id: normalizedId,
      installed: true,
      availability: "device_local",
      offline_supported: true,
      device_local: true,
      source: "github",
      source_url: provenance.source_url,
      source_revision: provenance.source_revision,
    };
  } catch (error) {
    statusForOperation(
      error?.message || "Could not import the translation from GitHub.",
      "error",
    );
    throw error;
  } finally {
    if (releaseLock) {
      try {
        releaseLock();
      } catch (_error) {
        // Best-effort lock release.
      }
    }
    if (githubImportInFlight === operation) {
      githubImportInFlight = null;
    }
    setGithubImportBusy(Boolean(githubImportInFlight));
    renderGithubTranslationList();
  }
}

function translationIdFromName(name) {
  const normalized = String(name || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/gu, "-")
    .replace(/^-+|-+$/gu, "")
    .slice(0, 32);
  return /^[a-z0-9][a-z0-9_-]{1,31}$/u.test(normalized) ? normalized : "";
}

function translationCatalogEntry(translationId) {
  const id = String(translationId || "").toLowerCase();
  const catalog = Array.isArray(translationCatalogState?.catalog)
    ? translationCatalogState.catalog
    : [];
  return catalog.find((entry) => String(entry.id || "").toLowerCase() === id);
}

async function submitTranslationImportForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const confirmed = form.querySelector("[data-translation-import-confirm]");
  if (!confirmed?.checked) {
    return;
  }
  const submit = form.querySelector("button[type='submit']");
  submit.disabled = true;
  try {
    await importTranslationXml();
    closeTranslationImportDialog();
    await reloadCurrentReaderChapter();
    announceStudyResourceChange("translations", "imported");
  } catch (error) {
    const details = form.querySelector("[data-translation-import-details]");
    if (details) {
      details.insertAdjacentHTML(
        "afterbegin",
        errorHtml(error.message || "Could not import translation XML."),
      );
    }
  } finally {
    submit.disabled = false;
  }
}

function renderTranslationSection(title, entries) {
  const section = document.createElement("section");
  section.className = "translation-selector-section";
  const heading = document.createElement("h3");
  heading.textContent = title;
  section.appendChild(heading);
  if (!entries.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No translations in this section.";
    section.appendChild(empty);
    return section;
  }
  const list = document.createElement("div");
  list.className = "translation-selector-list";
  for (const entry of entries) {
    list.appendChild(renderTranslationEntry(entry));
  }
  section.appendChild(list);
  return section;
}

function renderTranslationEntry(entry) {
  const row = document.createElement("article");
  row.className = "translation-selector-entry";
  row.dataset.translationId = entry.id;

  const main = document.createElement("div");
  main.className = "translation-selector-entry-main";
  const title = document.createElement("h4");
  title.textContent = `${entry.abbreviation} — ${entry.status_label || entry.name}`;
  const subtitle = document.createElement("p");
  subtitle.textContent = entry.name;
  main.appendChild(title);
  main.appendChild(subtitle);
  if (entry.license_explanation) {
    const explanation = document.createElement("p");
    explanation.className = "translation-license-explanation";
    explanation.textContent = entry.license_explanation;
    main.appendChild(explanation);
  }
  if (entry.third_party_notice) {
    const notice = document.createElement("p");
    notice.className = "translation-license-explanation";
    notice.textContent = entry.third_party_notice;
    main.appendChild(notice);
  }
  if (entry.approved_source_url) {
    const source = document.createElement("p");
    source.className = "translation-license-actions";
    const link = document.createElement("a");
    link.href = entry.approved_source_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "GitHub source";
    source.appendChild(link);
    main.appendChild(source);
  }
  if (Array.isArray(entry.actions) && entry.actions.length) {
    const actions = document.createElement("p");
    actions.className = "translation-license-actions";
    actions.textContent = entry.actions.join(" · ");
    main.appendChild(actions);
  }

  const controls = document.createElement("div");
  controls.className = "translation-selector-entry-actions";
  if (
    entry.install_mode === "licensed_provider" ||
    entry.availability === "license_required"
  ) {
    const lock = document.createElement("span");
    lock.className = "translation-license-indicator";
    lock.textContent = "License required";
    controls.appendChild(lock);
  }
  if (entry.can_import || entry.availability === "license_required") {
    const importer = document.createElement("button");
    importer.type = "button";
    importer.className = "secondary";
    importer.dataset.translationImport = entry.id;
    importer.textContent = "Import";
    importer.title = "Import a legally obtained Bible file for local-only use.";
    controls.appendChild(importer);
  }
  if (entry.can_download) {
    const download = document.createElement("button");
    download.type = "button";
    download.className = "secondary";
    download.dataset.translationDownload = entry.id;
    download.textContent = "Install for offline use";
    download.title =
      "Download this approved third-party source for offline reading.";
    controls.appendChild(download);
  } else if (entry.can_select) {
    const select = document.createElement("button");
    select.type = "button";
    select.className = entry.selected ? "primary" : "secondary";
    select.dataset.translationSelect = entry.id;
    select.textContent = entry.selected ? "Selected" : "Select";
    select.disabled = Boolean(entry.selected);
    controls.appendChild(select);
    if (entry.can_set_default) {
      const makeDefault = document.createElement("button");
      makeDefault.type = "button";
      makeDefault.className = "secondary";
      makeDefault.dataset.translationMakeDefault = entry.id;
      makeDefault.textContent = "Set as default";
      makeDefault.title = "Use this translation as the reader default.";
      controls.appendChild(makeDefault);
    }
    if (entry.can_remove) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "secondary";
      remove.dataset.translationRemove = entry.id;
      remove.textContent = "Remove";
      remove.title = "Remove this translation from the local reader.";
      controls.appendChild(remove);
    }
  }
  row.appendChild(main);
  row.appendChild(controls);
  return row;
}

function createChapterNavButton(direction, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `secondary reader-${direction}-chapter`;
  if (direction === "prev") {
    button.dataset.prevChapter = "";
    button.setAttribute("aria-label", "Previous chapter");
    button.title = "Previous chapter";
  } else {
    button.dataset.nextChapter = "";
    button.setAttribute("aria-label", "Next chapter");
    button.title = "Next chapter";
  }
  button.textContent = label;
  return button;
}

function handleReaderPointerDown(event) {
  readerGestureTracker?.pointerDown(event);
}

function handleReaderPointerMove(event) {
  readerGestureTracker?.pointerMove(event);
}

function handleReaderPointerUp(event) {
  readerGestureTracker?.pointerUp(event);
}

function handleReaderPointerCancel(event) {
  readerGestureTracker?.pointerCancel(event);
}

function resetReaderTapGesture() {
  readerGestureTracker?.reset();
}

function isAccidentalReaderTap(event) {
  return Boolean(readerGestureTracker?.shouldSuppress(event));
}

function nearestAvailableVerseNumber(verses, targetVerse) {
  const target = Number(targetVerse);
  if (!Number.isFinite(target) || target <= 0) {
    return null;
  }
  const available = Array.from(
    new Set(
      (verses || [])
        .map((verse) => Number(verse))
        .filter((verse) => Number.isInteger(verse) && verse > 0),
    ),
  ).sort((left, right) => left - right);
  if (!available.length) {
    return null;
  }
  if (available.includes(target)) {
    return target;
  }
  return available.reduce((closest, verse) => {
    const distance = Math.abs(verse - target);
    const closestDistance = Math.abs(closest - target);
    if (distance < closestDistance) return verse;
    if (distance === closestDistance && verse < closest) return verse;
    return closest;
  }, available[0]);
}

function currentReaderReadingPosition() {
  const selected = selectedVerseNumbers(currentSelection);
  if (selected.length) {
    return {verse: Number(selected[0]), offset: 0.5};
  }
  const reader = activeReaderPane();
  const viewport = readerReadingViewport(reader);
  if (!reader || !viewport) {
    return null;
  }
  let closest = null;
  let closestDistance = Number.POSITIVE_INFINITY;
  for (const verse of reader.querySelectorAll("[data-verse]")) {
    const rect = verse.getBoundingClientRect();
    if (rect.bottom <= viewport.top || rect.top >= viewport.bottom || rect.height <= 0) {
      continue;
    }
    const verseNumber = Number(verse.dataset.verse || 0);
    if (!verseNumber) continue;
    if (rect.top <= viewport.line && viewport.line <= rect.bottom) {
      const offset = Math.min(0.9, Math.max(0.1, (viewport.line - rect.top) / rect.height));
      return {verse: verseNumber, offset};
    }
    const distance = Math.min(
      Math.abs(rect.top - viewport.line),
      Math.abs(rect.bottom - viewport.line),
    );
    if (distance < closestDistance) {
      closestDistance = distance;
      const rawOffset = (viewport.line - rect.top) / rect.height;
      closest = {
        verse: verseNumber,
        offset: Math.min(0.9, Math.max(0.1, rawOffset)),
      };
    }
  }
  return closest;
}

function handleVerseSelectionClick(event, verse) {
  if (!verse || !currentChapter) {
    return;
  }
  if (isAccidentalReaderTap(event)) {
    event.preventDefault();
    event.stopPropagation();
    return;
  }

  event.preventDefault();
  event.stopPropagation();

  const verseNumber = Number(verse.dataset.verse || "0");
  if (!verseNumber) {
    return;
  }

  clearDocumentSelection();

  if (event.shiftKey && currentSelection) {
    const context = contextFromVerseRange(
      currentSelection.startVerse,
      verseNumber,
    );
    if (context) {
      applySelectionContext(context);
    }
    return;
  }

  const selectedVerses = window.BHFStudySelection?.toggleSelectedVerse
    ? window.BHFStudySelection.toggleSelectedVerse(
        selectedVerseNumbers(currentSelection),
        verseNumber,
      )
    : (() => {
        const next = selectedVerseNumbers(currentSelection);
        const index = next.indexOf(verseNumber);
        if (index >= 0) next.splice(index, 1);
        else next.push(verseNumber);
        return next.sort((left, right) => left - right);
      })();

  const context = contextFromVerseNumbers(selectedVerses);
  if (context) {
    applySelectionContext(context);
  } else {
    clearReaderSelection();
  }
}

function handleReaderActionButtonClick(event) {
  if (isAccidentalReaderTap(event)) {
    event.preventDefault();
    return;
  }
  activateReaderPaneForElement(event.target);
  const verseSelect = event.target.closest("[data-verse-select]");
  if (!verseSelect) {
    const tappedVerse = event.target.closest("[data-verse]");
    if (tappedVerse && !event.target.closest("a, button, input, select, textarea")) {
      handleVerseSelectionClick(event, tappedVerse);
    }
    return;
  }
  const verse = verseSelect.closest("[data-verse]");
  if (!verse || !currentChapter) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  handleVerseSelectionClick(event, verse);
}

function collectSelectedVerseText(startVerse, endVerse) {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  if (!reader) {
    return "";
  }
  return Array.from(reader.querySelectorAll("[data-verse]"))
    .filter((verse) => {
      const number = Number(verse.dataset.verse);
      return startVerse <= number && number <= endVerse;
    })
    .map(
      (verse) => verse.querySelector(".verse-text")?.textContent.trim() || "",
    )
    .join(" ")
    .trim();
}

function collectSelectedVerseTextForNumbers(verseNumbers) {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  if (!reader) {
    return "";
  }
  return (verseNumbers || [])
    .map((verseNumber) => reader.querySelector(
      `[data-verse="${String(verseNumber)}"] .verse-text`,
    )?.textContent.trim() || "")
    .filter(Boolean)
    .join(" ");
}

function scrollToVerseWithOffset(verseNumber, offset = 0.5, behavior = "smooth") {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  const verse = reader?.querySelector(`[data-verse="${String(verseNumber)}"]`);
  if (!verse) {
    return false;
  }
  const safeOffset = Math.min(0.9, Math.max(0.1, Number(offset) || 0.5));
  const rect = verse.getBoundingClientRect();
  if (reader.scrollHeight > reader.clientHeight + 1) {
    const readerRect = reader.getBoundingClientRect();
    const targetTop = readerRect.top + reader.clientHeight / 2 - rect.height * safeOffset;
    const delta = rect.top - targetTop;
    if (behavior === "smooth" && typeof reader.scrollTo === "function") {
      reader.scrollTo({top: reader.scrollTop + delta, behavior: "smooth"});
    } else {
      reader.scrollTop += delta;
    }
    return true;
  }
  const targetTop = window.innerHeight / 2 - rect.height * safeOffset;
  const delta = rect.top - targetTop;
  if (behavior === "smooth") {
    window.scrollTo({top: Math.max(0, window.scrollY + delta), behavior: "smooth"});
  } else {
    window.scrollTo(0, Math.max(0, window.scrollY + delta));
  }
  return true;
}

function scrollToVerse(verseNumber, behavior = "smooth") {
  return scrollToVerseWithOffset(verseNumber, 0.5, behavior);
}

function selectionContextFromDocument() {
  const selection = window.getSelection();
  const reader = document.querySelector("#chapter-reader");
  if (
    !selection ||
    !reader ||
    selection.rangeCount === 0 ||
    selection.isCollapsed
  ) {
    return null;
  }
  const range = selection.getRangeAt(0);
  if (!reader.contains(range.commonAncestorContainer)) {
    return null;
  }
  const rangeElement = range.commonAncestorContainer.nodeType === Node.ELEMENT_NODE
    ? range.commonAncestorContainer
    : range.commonAncestorContainer.parentElement;
  const pane = rangeElement?.closest?.("[data-reader-pane]");
  const tab = pane ? readerTabs.find((candidate) => candidate.id === pane.dataset.readerPane) : null;
  if (tab && tab.id !== activeReaderTabId) {
    activateReaderPaneForElement(rangeElement);
  }
  const selectionReader = activeReaderPane() || reader;
  const selectedVerses = Array.from(
    selectionReader.querySelectorAll("[data-verse]"),
  ).filter((verse) => range.intersectsNode(verse));
  if (selectedVerses.length === 0) {
    return null;
  }
  const selectedText = selection.toString().trim();
  return {
    book: currentChapter.book,
    chapter: currentChapter.chapter,
    startVerse: Number(selectedVerses[0].dataset.verse),
    endVerse: Number(selectedVerses[selectedVerses.length - 1].dataset.verse),
    selectedVerses: selectedVerses.map((verse) => Number(verse.dataset.verse)),
    text: selectedText,
    selectedWord: selectedVerses.length === 1 && /^\S+$/.test(selectedText)
      ? {surfaceForm: selectedText}
      : null,
    isSelection: true,
    textSelection: true,
  };
}

function contextFromVerseRange(startVerse, endVerse) {
  if (!currentChapter) {
    return null;
  }
  const rangeStart = Math.min(Number(startVerse), Number(endVerse));
  const rangeEnd = Math.max(Number(startVerse), Number(endVerse));
  if (!rangeStart || !rangeEnd) {
    return null;
  }
  return {
    book: currentChapter.book,
    chapter: currentChapter.chapter,
    startVerse: rangeStart,
    endVerse: rangeEnd,
    selectedVerses: Array.from({length: rangeEnd - rangeStart + 1}, (_, index) => rangeStart + index),
    text: collectSelectedVerseText(rangeStart, rangeEnd),
    isSelection: rangeStart !== rangeEnd,
  };
}

function selectedVerseNumbers(context) {
  if (!context) {
    return [];
  }
  if (Array.isArray(context.selectedVerses) && context.selectedVerses.length > 0) {
    return Array.from(
      new Set(
        context.selectedVerses
          .map((verseNumber) => Number(verseNumber))
          .filter((verseNumber) => Number.isInteger(verseNumber) && verseNumber > 0),
      ),
    ).sort((left, right) => left - right);
  }
  const startVerse = Number(context.startVerse || 0);
  const endVerse = Number(context.endVerse || startVerse);
  if (!startVerse || !endVerse || endVerse < startVerse) {
    return [];
  }
  return Array.from({length: endVerse - startVerse + 1}, (_, index) => startVerse + index);
}

function contextFromVerseNumbers(verseNumbers) {
  if (!currentChapter) {
    return null;
  }
  const selected = Array.from(
    new Set(
      (verseNumbers || [])
        .map((verseNumber) => Number(verseNumber))
        .filter((verseNumber) => Number.isInteger(verseNumber) && verseNumber > 0),
    ),
  ).sort((left, right) => left - right);
  if (selected.length === 0) {
    return null;
  }
  return {
    book: currentChapter.book,
    chapter: currentChapter.chapter,
    startVerse: selected[0],
    endVerse: selected[selected.length - 1],
    selectedVerses: selected,
    text: selected
      .map((verseNumber) => (activeReaderPane() || document.querySelector("#chapter-reader"))
        ?.querySelector(`[data-verse="${String(verseNumber)}"] .verse-text`)
        ?.textContent.trim() || "")
      .filter(Boolean)
      .join(" "),
    isSelection: selected.length > 1,
  };
}

function createStudyAction(type, context) {
  const sourceTranslation =
    currentChapter?.translation?.id || selectedTranslationId().toUpperCase();
  const verseStart = context.startVerse == null ? null : Number(context.startVerse);
  const verseEnd = context.endVerse == null
    ? verseStart
    : Number(context.endVerse);
  const selectedWord = context.selectedWord && typeof context.selectedWord === "object"
    ? context.selectedWord
    : {};
  return {
    type,
    book: context.book,
    chapter: Number(context.chapter),
    verseStart,
    verseEnd,
    selectedVerses: selectedVerseNumbers(context),
    selectedText: context.text || "",
    isSelection: Boolean(context.isSelection),
    textSelection: Boolean(context.textSelection),
    sourceTranslation,
    selectedWord: Object.keys(selectedWord).length ? {...selectedWord} : null,
    wordPosition: selectedWord.wordPosition || selectedWord.position || null,
    surfaceForm: selectedWord.surfaceForm || selectedWord.surface_form || "",
    lemma: selectedWord.lemma || "",
    language: selectedWord.language || "",
    strongsNumber: selectedWord.strongsNumber || selectedWord.strongs_number || selectedWord.strongs || "",
  };
}

async function dispatchStudyAction(studyAction) {
  studyAction.type =
    BHF_STUDY_ACTION_ALIASES[studyAction.type] || studyAction.type;
  if (BHF_DETERMINISTIC_STUDY_ACTIONS.has(studyAction.type)) {
    applyStudyActionContext(studyAction);
    await requestDeterministicStudyAction(studyAction);
  } else if (studyAction.type === "note") {
    applyStudyActionContext(studyAction);
    openNoteEditor();
  } else if (studyAction.type === "highlight") {
    await createHighlight(studyAction);
  } else if (studyAction.type === "remove_highlight") {
    await removeHighlightsForContext(studyAction);
  } else if (studyAction.type === "save_study") {
    applyStudyActionContext(studyAction);
    await saveLatestStudy();
  } else if (studyAction.type === "open_map_panel") {
    applyStudyActionContext(studyAction);
    setFormValue("ask_mode", "");
    setFormValue("study_action", "");
    openMapPanel(studyAction);
  } else if (studyAction.type === "compare_archaeology") {
    applyStudyActionContext(studyAction);
    await requestDeterministicStudyAction({...studyAction, type: "archaeology"});
  } else if (studyAction.type === "compare_translations") {
    const trigger = document.activeElement;
    if (typeof window.BHFStudyCompanion?.openResource === "function") {
      await window.BHFStudyCompanion.openResource("translation_comparison", {
        trigger,
      });
    } else {
      const status = document.querySelector("[data-companion-action-status]");
      if (status) status.textContent = "Translation comparison is unavailable right now.";
    }
  } else if (window.BHFRuntimeConfig?.debug === true) {
    console.warn(`Unsupported study action: ${String(studyAction.type || "")}`);
  }
}

function companionSelectionContext() {
  const shared = window.BHFStudySelection?.getState?.();
  if (!shared?.book || !shared?.chapter) {
    return currentChapter
      ? {book: currentChapter.book, chapter: currentChapter.chapter}
      : null;
  }
  return {
    book: shared.book,
    chapter: shared.chapter,
    startVerse: shared.startVerse,
    endVerse: shared.endVerse,
    selectedVerses: shared.selectedVerses || [],
    text: shared.selectedText || "",
    selectedWord: shared.selectedWord || null,
    textSelection: Boolean(shared.textSelection),
    translation: shared.translation || selectedTranslationId(),
    isSelection: (shared.selectedVerses || []).length > 1,
  };
}

async function performCompanionStudyAction(type, overrides = {}) {
  const context = {...(companionSelectionContext() || {}), ...overrides};
  if (!context.book || !context.chapter) {
    if (type === "open_map_panel") {
      openMapPanel({mode: "browse"});
      return true;
    }
    return false;
  }
  await dispatchStudyAction(createStudyAction(type, context));
  return true;
}

function openCanonicalQuery(query) {
  activateWorkspaceTab("context");
  const form = document.querySelector("[data-canonical-browser-form]");
  const input = form?.querySelector("[name='q']");
  if (!form || !input) {
    return false;
  }
  input.value = String(query || "");
  input.dispatchEvent(new Event("input", {bubbles: true}));
  if (typeof form.requestSubmit === "function") {
    form.requestSubmit();
  } else {
    form.dispatchEvent(new Event("submit", {bubbles: true, cancelable: true}));
  }
  return true;
}

function savedStudyChapterKey(value) {
  return `${String(value?.book || "").trim().toLowerCase()}|${Number(value?.chapter || 0)}`;
}

function getSavedStudiesForSelection(selection, options = {}) {
  const key = savedStudyChapterKey(selection);
  if (!selection?.book || !selection?.chapter) return Promise.resolve([]);
  if (!options.refresh && savedStudiesCache.has(key)) {
    return Promise.resolve(savedStudiesCache.get(key));
  }
  return requestSavedStudies(selection.book, selection.chapter);
}

async function saveSelectedPassage() {
  const shared = window.BHFStudySelection?.getState?.();
  if (!shared?.book || !shared?.chapter || shared.hasPassageSelection !== true) {
    return false;
  }
  const title = shared.reference || `${shared.book} ${shared.chapter}`;
  await requestJson(
    "/api/saved-studies",
    {
      method: "POST",
      headers: {Accept: "application/json", "Content-Type": "application/json"},
      body: JSON.stringify({
        title,
        book: shared.book,
        chapter: shared.chapter,
        start_verse: shared.startVerse,
        end_verse: shared.endVerse,
        selected_text: shared.selectedText || "",
        source_translation: shared.translation || selectedTranslationId(),
        study_type: "passage",
        question: title,
        answer: shared.selectedText || `Saved passage: ${title}`,
        personal_notes: "",
        canonical_object_ids: [],
      }),
    },
    "Could not save this passage.",
  );
  await loadSavedStudies(shared.book, shared.chapter, {propagateError: true});
  return true;
}

function insertSelectedTextIntoAskQuestion(studyAction) {
  const question = document.querySelector('.ask-form [name="question"]');
  if (!question) {
    return;
  }

  const selectedText = String(studyAction.selectedText || "").trim();
  if (!selectedText) {
    question.focus();
    return;
  }

  const currentText = String(question.value || "");
  if (!currentText.trim()) {
    question.value = selectedText;
  } else if (!currentText.includes(selectedText)) {
    const separator = currentText.endsWith("\n") ? "\n" : "\n\n";
    question.value = `${currentText}${separator}${selectedText}`;
  }

  question.dispatchEvent(new Event("input", {bubbles: true}));
  question.focus();
  if (typeof question.setSelectionRange === "function") {
    const cursorPosition = question.value.length;
    question.setSelectionRange(cursorPosition, cursorPosition);
  }
}

function applyStudyActionContext(studyAction) {
  if (!studyAction.verseStart) {
    window.BHFStudySelection?.setChapter?.({
      book: studyAction.book,
      chapter: studyAction.chapter,
      translation: studyAction.sourceTranslation || selectedTranslationId(),
    }, "study-action-chapter");
    currentSelection = null;
    syncAskFields();
    return;
  }
  applySelectionContext({
    book: studyAction.book,
    chapter: studyAction.chapter,
    startVerse: studyAction.verseStart,
    endVerse: studyAction.verseEnd,
    selectedVerses: studyAction.selectedVerses,
    text: studyAction.selectedText,
    selectedWord: studyAction.selectedWord || null,
    textSelection: Boolean(studyAction.textSelection),
    isSelection:
      Boolean(studyAction.isSelection) ||
      studyAction.verseStart !== studyAction.verseEnd,
  });
}

let latestAlignmentResult = null;
let latestAlignmentSelection = null;

function shouldUseClientWordAlignment(studyAction, options = {}) {
  return Boolean(
    studyAction?.type === "word_study"
    && !options.fromWordStudyChoice
    && !studyAction.originalLanguage
    && studyAction.textSelection === true
    && window.BHFLexiconAlignment
    && typeof window.BHFLexiconAlignment.candidateTokensForSelection === "function",
  );
}

function alignmentVerseNumberForAction(studyAction) {
  const selected = Array.isArray(studyAction.selectedVerses) ? studyAction.selectedVerses : [];
  return Number(studyAction.verseStart || selected[0] || 0) || 0;
}

function alignmentTranslationIdForAction(studyAction) {
  const raw = String(studyAction.sourceTranslation || selectedTranslationId() || "").trim();
  if (raw.includes(" - ")) return raw.split(" - ")[0].trim().toLowerCase();
  return raw.toLowerCase();
}

async function loadAlignmentVerseText(studyAction, verseNumber) {
  const book = String(studyAction.book || "").trim();
  const chapter = Number(studyAction.chapter || 0) || 0;
  const translationId = alignmentTranslationIdForAction(studyAction);
  const verseFromChapter = (data) => {
    if (!data || !Array.isArray(data.verses)) return "";
    const verse = data.verses.find((candidate) => Number(candidate.verse) === Number(verseNumber));
    return String(verse?.text || verse?.text_plain || verse?.content || "").trim();
  };
  if (
    currentChapter
    && String(currentChapter.book || "").trim().toLowerCase() === book.toLowerCase()
    && Number(currentChapter.chapter) === chapter
    && String(currentChapter.translation?.id || "").toLowerCase() === translationId
  ) {
    const text = verseFromChapter(currentChapter);
    if (text) return text;
  }
  if (book && chapter && translationId) {
    try {
      const data = await loadReaderChapterData(book, chapter, translationId, {useCache: true});
      const text = verseFromChapter(data);
      if (text) return text;
    } catch (_error) {
      /* fall back to the rendered reader text below */
    }
  }
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  return String(
    reader?.querySelector(`[data-verse="${String(verseNumber)}"] .verse-text`)?.textContent || "",
  ).trim();
}

function alignmentTokenLanguageLabel(token) {
  return wordStudyLanguageLabel(token?.language || "");
}

function alignmentTokenMorphology(token) {
  return wordStudyTokenMorphology(token || {});
}

function alignmentTokenDefinition(token) {
  return String(token?.short_definition || token?.definition || "").trim();
}

function renderAlignmentTokenCard(token, options = {}) {
  const language = String(token?.language || "").toLowerCase();
  const attrs = wordStudyLanguageAttributes(language);
  const morph = options.morphology || alignmentTokenMorphology(token);
  const definition = alignmentTokenDefinition(token);
  const strongs = token?.strongs_number || "";
  const plainMorphology = token?.morphology_explanation?.plain_language || "";
  const contextual = token?.contextual_sense || {};
  const contextualItems = Array.isArray(contextual.items) ? contextual.items : [];
  const contextualHtml = contextualItems.length
    ? `<details class="alignment-token-contextual" data-alignment-token-contextual data-contextual-status="${escapeHtml(contextual.status || "")}">
        <summary>${contextual.status === "multiple_attested" ? "Multiple source-cited senses for this verse" : "Source-cited contextual sense"}</summary>
        ${contextual.uncertainty_note ? `<p class="alignment-token-uncertainty" role="note">${escapeHtml(contextual.uncertainty_note)}</p>` : ""}
        <ul>${contextualItems.map((item) => `<li><strong>${escapeHtml(item.source_label || item.source || "Source")}${item.sense_number ? ` · sense ${escapeHtml(item.sense_number)}` : ""}</strong><span>${escapeHtml(item.definition || "")}</span></li>`).join("")}</ul>
        <p class="alignment-token-contextual-note">${escapeHtml(contextual.note || "Contextual senses require an explicit scholarly source citation.")}</p>
      </details>`
    : "";
  const meta = [
    `${alignmentTokenLanguageLabel(token)} token ${token?.position || ""}`.trim(),
    strongs ? `Strong's ${strongs}` : (token?.resolution_status ? String(token.resolution_status).replaceAll("_", " ") : ""),
    token?.transliteration ? `Transliteration: ${token.transliteration}` : "",
    token?.lemma ? `Lemma: ${token.lemma}` : "",
  ].filter(Boolean).join(" · ");
  return `
    <div class="alignment-token-card" data-alignment-token-position="${escapeHtml(token?.position || "")}" data-alignment-token-strongs="${escapeHtml(strongs)}" data-alignment-token-language="${escapeHtml(language)}">
      <div class="alignment-token-heading">
        <strong class="word-study-source-word"${attrs}>${escapeHtml(token?.surface_form || token?.lemma || "token")}</strong>
        ${options.badge ? `<span class="alignment-state-badge" data-alignment-state="${escapeHtml(options.badgeState || "")}">${escapeHtml(options.badge)}</span>` : ""}
      </div>
      <p class="alignment-token-meta">${escapeHtml(meta)}</p>
      ${morph ? `<p class="alignment-token-morphology">${escapeHtml(morph)}</p>` : ""}
      ${plainMorphology ? `<p class="alignment-token-morphology-plain">${escapeHtml(plainMorphology)}</p>` : ""}
      ${contextualHtml}
      ${definition ? `<p class="alignment-token-definition">${escapeHtml(definition)}</p>` : ""}
      ${options.extraHtml || ""}
    </div>
  `;
}

function alignmentTranslationContext(studyAction) {
  const translationId = alignmentTranslationIdForAction(studyAction);
  let translationEntry = translationCatalogEntry(translationId);
  if (
    !translationEntry
    && currentChapter?.translation
    && String(currentChapter.translation.id || "").toLowerCase() === translationId
  ) {
    translationEntry = currentChapter.translation;
  }
  return {translationId, translationEntry};
}

function renderAlignmentVersificationAssumption(selectionResult, payload, studyAction) {
  const engine = window.BHFLexiconAlignment;
  const {translationId, translationEntry} = alignmentTranslationContext(studyAction);
  const assumption = selectionResult?.versification_assumption
    || engine.versificationAssumptionForTranslation?.({
      translationId,
      translationEntry,
      reference: payload?.reference,
    });
  if (!assumption) return "";
  return `<p class="alignment-versification-notice" data-alignment-versification-assumption data-versification-status="${escapeHtml(assumption.status || "unverified")}">${escapeHtml(assumption.notice)}</p>`;
}

function renderAlignmentCandidates(payload, studyAction, translationText) {
  const engine = window.BHFLexiconAlignment;
  const selectedText = String(studyAction.selectedText || "").trim();
  const {translationId, translationEntry} = alignmentTranslationContext(studyAction);
  const selectionResult = engine.candidateTokensForSelection({
    tokens: payload.tokens || [],
    translationText,
    selectionText: selectedText,
    translationId,
    translationEntry,
    reference: payload.reference,
  });
  const versification = payload.versification || {};
  const candidates = Array.isArray(selectionResult.candidates) ? selectionResult.candidates : [];
  const selectionLabel = selectedText
    ? `“${selectedText}”`
    : (studyAction.selectedWord?.surfaceForm ? `“${studyAction.selectedWord.surfaceForm}”` : "selection");
  const translationLabel = String(studyAction.sourceTranslation || alignmentTranslationIdForAction(studyAction) || "selected translation").toUpperCase();
  const versificationAssumption = renderAlignmentVersificationAssumption(selectionResult, payload, studyAction);
  const notice = versification.notice
    ? `<p class="alignment-versification-notice" data-alignment-versification-notice>${escapeHtml(versification.notice)}</p>`
    : "";
  const gaps = Array.isArray(versification.coverage_gaps) && versification.coverage_gaps.length
    ? `<p class="alignment-versification-notice" data-alignment-coverage-gap>Source edition coverage gap recorded for this verse. Missing tokens are not invented.</p>`
    : "";
  const sourceAttribution = Array.isArray(payload.sources) && payload.sources.length
    ? `<p class="alignment-source-note">Original-language tokens and source renderings: ${escapeHtml(payload.sources.map((source) => [source.name, source.revision, source.license].filter(Boolean).join(" · ")).join(" | "))}</p>`
    : "";
  const candidatesHtml = candidates.length
    ? candidates.slice(0, 12).map((candidate) => {
        const tokenCards = (candidate.tokens || []).map((token) => renderAlignmentTokenCard(token)).join("");
        const evidenceItems = (candidate.evidence || []).map((item) => `<li>${escapeHtml(item.label || item.type || "Candidate evidence")}</li>`).join("");
        const state = String(candidate.state || "possible_match");
        const stateLabel = candidate.state_label || engine.STATE_LABELS[state] || state;
        const associationLabel = candidate.association_label || engine.ASSOCIATION_LABELS[candidate.association_type] || "";
        const strongsLabel = candidate.strongs_number
          ? `Strong's ${candidate.strongs_number}`
          : (candidate.tokens || []).map((token) => token.strongs_number).filter(Boolean).join(" + ") || "Token set";
        const matchedLabel = candidate.matched_text ? `Matched English text: “${candidate.matched_text}”` : "";
        const multiwordLabel = candidate.multiword ? "Multiword rendering" : "";
        return `
          <li class="alignment-candidate" data-alignment-candidate data-alignment-rank="${escapeHtml(candidate.rank || "")}" data-alignment-state="${escapeHtml(state)}">
            <div class="alignment-candidate-header">
              <div>
                <p class="alignment-candidate-kicker">Candidate ${escapeHtml(candidate.rank || "")} · ${escapeHtml(strongsLabel)}</p>
                <h4>${escapeHtml((candidate.tokens || []).map((token) => token.surface_form).filter(Boolean).join(" + ") || "Original-language candidate")}</h4>
              </div>
              <span class="alignment-state-badge" data-alignment-state="${escapeHtml(state)}">${escapeHtml(stateLabel)}</span>
            </div>
            <p class="alignment-candidate-meta">${escapeHtml([associationLabel, matchedLabel, multiwordLabel].filter(Boolean).join(" · "))}</p>
            <div class="alignment-candidate-tokens">${tokenCards}</div>
            ${evidenceItems ? `<div class="alignment-evidence"><strong>Mapping evidence</strong><ul>${evidenceItems}</ul></div>` : ""}
            <div class="alignment-candidate-actions">
              <button type="button" class="primary" data-confirm-alignment="${escapeHtml(candidate.rank || "")}" data-testid="alignment-confirm">Confirm this token${(candidate.tokens || []).length > 1 ? " set" : ""}</button>
            </div>
          </li>
        `;
      }).join("")
    : "";
  const wordModels = selectionResult.verse_alignments?.words || [];
  const suppliedWords = wordModels
    .filter((word) => word.verified_supplied || word.state === "supplied")
    .map((word) => word.raw);
  const unknownWords = wordModels
    .filter((word) => word.state === "unknown_match")
    .map((word) => word.raw);
  const omittedTokens = (payload.tokens || []).filter((token, index) =>
    selectionResult.tokens?.[index]?.state === "omitted"
      || selectionResult.tokens?.[index]?.verified_omission === true);
  const unknownTokens = (payload.tokens || []).filter((token, index) =>
    selectionResult.tokens?.[index]?.state === "unknown_match");
  const manualTokensHtml = (payload.tokens || []).length
    ? `
      <details class="alignment-manual-tokens" data-alignment-manual-tokens>
        <summary>Choose a token directly (${escapeHtml((payload.tokens || []).length)} verse tokens)</summary>
        <p>Tokens are listed in original-language reading order. Select a token if the candidate list does not show the intended association.</p>
        <ol class="alignment-token-list">
          ${(payload.tokens || []).map((token, index) => {
            const tokenState = selectionResult.tokens?.[index]?.state || "no_equivalent";
            const stateLabel = engine.STATE_LABELS[tokenState] || tokenState;
            return `<li data-alignment-verse-token data-alignment-state="${escapeHtml(tokenState)}">
              ${renderAlignmentTokenCard(token, {badge: stateLabel, badgeState: tokenState})}
              <button type="button" class="secondary" data-alignment-token-index="${escapeHtml(index)}" data-testid="alignment-manual-token">Confirm token</button>
            </li>`;
          }).join("")}
        </ol>
      </details>
    `
    : "";
  const emptyMessage = !candidates.length
    ? `<p class="empty" data-alignment-no-candidate>${escapeHtml(selectionResult.message || payload.versification?.notice || "No original-language token has a verified source rendering or gloss match for this selection.")}</p>`
    : "";
  const unavailableTokens = !(payload.tokens || []).length
    ? `<p class="empty" data-alignment-edition-gap>${escapeHtml(payload.versification?.notice || `No original-language tokens are available for ${payload.reference || "this verse"}.`)}</p>`
    : "";
  return `
    <article class="answer deterministic-study-result word-study-result lexicon-alignment-result" data-deterministic-study-result data-alignment-result data-alignment-status="${escapeHtml(selectionResult.status || "")}">
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">Client-side alignment · ${escapeHtml(engine.ASSOCIATION_LABELS.probable_lexical_candidate)}</p>
          <h2>Word Alignment</h2>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button>
        </div>
      </header>
      <section class="alignment-selection-summary">
        <p><strong>Selected English selection:</strong> ${escapeHtml(selectionLabel)} in ${escapeHtml(translationLabel)} · ${escapeHtml(payload.reference || `${studyAction.book} ${studyAction.chapter}:${studyAction.verseStart}`)}</p>
        <p class="alignment-status-summary" data-alignment-status-label data-alignment-status="${escapeHtml(selectionResult.status || "")}"><strong>${escapeHtml(selectionResult.status_label || engine.STATE_LABELS.unknown_match || "Unknown match")}</strong> — ${escapeHtml(selectionResult.message || "")}</p>
        ${notice}${versificationAssumption}${gaps}
        <p class="alignment-confidence-note">${escapeHtml(engine.CONFIDENCE_NOTE)}</p>
        ${sourceAttribution}
      </section>
      ${unavailableTokens}
      ${emptyMessage}
      ${candidatesHtml ? `<section class="alignment-candidates-section"><h3>Candidate original-language tokens</h3><p>PLAISIO does not select among plausible lexical identities. Confirm the intended token or token set to open its lexical entry or concordance.</p><ol class="alignment-candidate-list">${candidatesHtml}</ol></section>` : ""}
      ${omittedTokens.length ? `<section class="alignment-omitted-section" data-alignment-omitted data-alignment-verified-omissions><h3>Verified omissions</h3><p>${escapeHtml(omittedTokens.length)} original-language token${omittedTokens.length === 1 ? "" : "s"} ${omittedTokens.length === 1 ? "is" : "are"} recorded as omitted by a verified edition mapping. Heuristic non-matches are not listed here.</p></section>` : ""}
      ${unknownTokens.length ? `<section class="alignment-unknown-section" data-alignment-unknown-tokens><h3>Unknown match for original-language tokens</h3><p>${escapeHtml(unknownTokens.length)} original-language token${unknownTokens.length === 1 ? "" : "s"} had no heuristic candidate in this translation: ${escapeHtml(unknownTokens.map((token) => `${token.surface_form || token.lemma || "token"}${token.strongs_number ? ` (${token.strongs_number})` : ""}`).join(", "))}. Their English rendering is unknown; PLAISIO does not treat them as verified omissions.</p></section>` : ""}
      ${unknownWords.length ? `<section class="alignment-unknown-section" data-alignment-unknown-words><h3>Unmatched English words (unknown match)</h3><p>These English words had no heuristic candidate in the verse token model: ${escapeHtml(unknownWords.join(", "))}. PLAISIO does not treat them as verified supplied words.</p></section>` : ""}
      ${suppliedWords.length ? `<section class="alignment-supplied-section" data-alignment-supplied data-alignment-verified-supplied><h3>Verified supplied words</h3><p>A verified edition mapping records these English words as supplied in this translation: ${escapeHtml(suppliedWords.join(", "))}.</p></section>` : ""}
      ${manualTokensHtml}
    </article>
  `;
}

function renderAlignmentConfirmation(panel, payload, selection, tokens, evidenceLabel) {
  if (!panel) return;
  const engine = window.BHFLexiconAlignment;
  const tokenList = Array.isArray(tokens) ? tokens : [];
  const actionButtons = tokenList.map((token) => {
    const language = String(token.language || "").toLowerCase();
    const strongs = token.strongs_number || "";
    if (!strongs || !language) return "";
    const entryId = token.lexical_entry?.source_entry_id || token.lexical_entry?.id || "";
    return `<div class="alignment-confirmed-actions">
      <button type="button" class="secondary" data-open-lexical-entry data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-lexicon-entry-id="${escapeHtml(entryId)}"${lexiconReferenceDataAttributes({book: token?.token_book || token?.book, chapter: token?.token_chapter || token?.chapter, verse: token?.token_verse || token?.verse})} data-testid="alignment-open-entry">Open lexical entry (${escapeHtml(strongs)})</button>
      <button type="button" class="secondary" data-open-lexicon-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="alignment-open-concordance">View concordance (${escapeHtml(strongs)})</button>
    </div>`;
  }).join("");
  const cards = tokenList.map((token) => renderAlignmentTokenCard(token, {
    badge: engine.ASSOCIATION_LABELS.user_confirmed,
    badgeState: "user_confirmed",
  })).join("");
  const versificationAssumption = renderAlignmentVersificationAssumption(null, payload, selection);
  latestAlignmentSelection = {selection, payload, tokens: tokenList};
  panel.innerHTML = `
    <article class="answer deterministic-study-result word-study-result lexicon-alignment-result" data-deterministic-study-result data-alignment-confirmed data-testid="alignment-confirmed">
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">User-confirmed association · client-side selection</p>
          <h2>Confirmed Token${tokenList.length > 1 ? " Set" : ""}</h2>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary" data-alignment-back-to-candidates>Back to candidates</button>
          <button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button>
        </div>
      </header>
      <p class="alignment-confirmed-note">${escapeHtml(evidenceLabel || "You confirmed this association. It is recorded as a user-confirmed association, not a verified edition-specific mapping.")}</p>
      ${versificationAssumption}
      <div class="alignment-candidate-tokens">${cards}</div>
      <div class="alignment-confirmed-nav">
        ${actionButtons}
      </div>
    </article>
  `;
  wireAlignmentControls(panel, payload, selection);
}

function wireAlignmentControls(panel, payload, studyAction) {
  if (!panel) return;
  wireDeterministicStudyControls(panel, {action: "word_study", metadata: {word_study: {status: "complete"}}}, studyAction);
  panel.querySelectorAll("[data-confirm-alignment]").forEach((button) => {
    button.addEventListener("click", () => {
      const rank = Number(button.dataset.confirmAlignment || "0");
      const wrapper = panel.querySelector("[data-alignment-candidates]");
      const result = latestAlignmentResult?.selectionResult;
      const candidate = result?.candidates?.find((item) => Number(item.rank) === rank);
      if (!candidate) return;
      renderAlignmentConfirmation(
        panel,
        payload,
        studyAction,
        candidate.tokens || [],
        `You confirmed candidate ${rank} for “${String(studyAction.selectedText || "").trim()}”. This is a user-confirmed association, not a verified edition-specific mapping.`,
      );
    });
  });
  panel.querySelectorAll("[data-alignment-token-index]").forEach((button) => {
    button.addEventListener("click", () => {
      const index = Number(button.dataset.alignmentTokenIndex);
      const token = (payload.tokens || [])[index];
      if (!token) return;
      renderAlignmentConfirmation(
        panel,
        payload,
        studyAction,
        [token],
        "You selected this token directly from the verse token list. This is a user-confirmed association, not a verified edition-specific mapping.",
      );
    });
  });
  panel.querySelector("[data-alignment-back-to-candidates]")?.addEventListener("click", () => {
    const cached = latestAlignmentResult;
    if (!cached) return;
    panel.innerHTML = renderAlignmentCandidates(cached.payload, cached.studyAction, cached.translationText);
    latestAlignmentResult = cached;
    wireAlignmentControls(panel, cached.payload, cached.studyAction);
  });
}

async function requestAlignedWordStudy(studyAction, options = {}) {
  const isWordStudy = true;
  if (!options.fromWordStudyChoice) {
    wordStudyNavigationStack = [];
  }
  lastArchaeologyStudyAction = null;
  removeLexiconReturnBar();
  interlinearUiState = null;
  activateWorkspaceTab("lexicon");
  setFormValue("ask_mode", "");
  setFormValue("study_action", "");
  setFormValue("deterministic_fact_packet", "");
  setMapContextValue("");
  const lexiconWorkspaceRoot = document.querySelector("[data-lexicon-workspace-root]");
  if (lexiconWorkspaceRoot) lexiconWorkspaceRoot.hidden = true;
  const studyOutput = document.querySelector("[data-lexicon-study-output]");
  if (studyOutput) {
    studyOutput.hidden = false;
    studyOutput.removeAttribute("data-preserve-on-workspace-show");
  }
  const answerPanel = document.querySelector("#lexicon-panel [data-lexicon-study-output]") || document.querySelector("#lexicon-panel");
  const statusPanel = document.querySelector("#status-panel");
  activeLiveAnswerPanel = answerPanel;
  latestDeterministicStudyResult = null;
  latestAlignmentResult = null;
  latestAlignmentSelection = null;
  if (statusPanel && typeof resetStatus === "function" && typeof startWaiting === "function") {
    resetStatus(statusPanel);
    startWaiting(statusPanel);
  }
  if (answerPanel) {
    answerPanel.setAttribute("aria-busy", "true");
    answerPanel.innerHTML = `<p class="empty">Loading original-language tokens for client-side alignment...</p>`;
  }
  const verseNumber = alignmentVerseNumberForAction(studyAction);
  const book = String(studyAction.book || "").trim();
  const chapter = Number(studyAction.chapter || 0) || 0;
  if (!book || !chapter || !verseNumber) {
    if (answerPanel) {
      answerPanel.innerHTML = `<article class="answer deterministic-study-result word-study-result lexicon-alignment-result" data-alignment-result data-alignment-status="no_equivalent"><p class="empty">Select a verse or a word in one verse to align it with original-language tokens.</p></article>`;
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
    return;
  }
  try {
    const tokensUrl = `/api/lexicon/verse-tokens?book=${encodeURIComponent(book)}&chapter=${encodeURIComponent(chapter)}&verse=${encodeURIComponent(verseNumber)}`;
    const payload = await requestJson(
      tokensUrl,
      {method: "GET", headers: {Accept: "application/json"}},
      "Could not load original-language tokens.",
    );
    const translationText = await loadAlignmentVerseText(studyAction, verseNumber);
    const {translationId, translationEntry} = alignmentTranslationContext(studyAction);
    const selectionResult = window.BHFLexiconAlignment.candidateTokensForSelection({
      tokens: payload.tokens || [],
      translationText,
      selectionText: String(studyAction.selectedText || "").trim(),
      translationId,
      translationEntry,
      reference: payload.reference,
    });
    latestAlignmentResult = {payload, studyAction: {...studyAction}, translationText, selectionResult};
    if (answerPanel) {
      answerPanel.innerHTML = renderAlignmentCandidates(payload, studyAction, translationText);
      wireAlignmentControls(answerPanel, payload, studyAction);
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
    if (statusPanel && typeof markStatusComplete === "function") {
      markStatusComplete(statusPanel, {
        message: "Original-language candidates ready for confirmation",
        percent_complete: 100,
      });
    }
    expandWorkspaceForMobileAnswer();
  } catch (error) {
    if (statusPanel && typeof markStatusFailed === "function") {
      markStatusFailed(statusPanel, error.message || "Original-language data could not be loaded.");
    }
    if (answerPanel) {
      const offline = typeof navigator !== "undefined" && navigator.onLine === false;
      answerPanel.innerHTML = `
        <article class="answer deterministic-study-result word-study-result lexicon-alignment-result" data-alignment-result data-alignment-unavailable data-testid="alignment-unavailable">
          <header class="answer-header"><div><p class="answer-eyebrow">Original-language data unavailable</p><h2>Word Alignment</h2></div><div class="answer-actions"><button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button></div></header>
          <p class="empty">${escapeHtml(offline ? "Original-language token data is unavailable offline. Install the optional offline lexicon in Settings > Install & offline data, or reconnect to load the required verse tokens." : `${error.message || "Original-language data could not be loaded right now."} You can also install the optional offline lexicon in Settings > Install & offline data.`)}</p>
          <p class="alignment-confidence-note">Your selected translation text was not sent to the server. Alignment runs only in your browser when the token data is available.</p>
        </article>
      `;
      wireDeterministicStudyControls(answerPanel, {action: "word_study", metadata: {word_study: {status: "complete"}}}, studyAction);
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
  } finally {
    if (typeof stopWaiting === "function") stopWaiting();
    if (answerPanel) answerPanel.removeAttribute("aria-busy");
  }
}

/* LX7 interactive interlinear Word Study controller. */
const INTERLINEAR_TOKEN_CACHE_LIMIT = 100;
const INTERLINEAR_DETAIL_CACHE_LIMIT = 100;
const INTERLINEAR_MAX_VERSES = 24;
const interlinearTokenCache = new Map();
const interlinearDetailCache = new Map();
let interlinearRequestSequence = 0;
let interlinearUiState = null;
let interlinearReturnContext = null;

function shouldUseInterlinearWordStudy(studyAction, options = {}) {
  return Boolean(
    studyAction?.type === "word_study"
    && !options.fromWordStudyChoice
    && !studyAction.originalLanguage
    && !studyAction.tokenBook
    && studyAction.textSelection !== true
    && window.BHFLexiconInterlinear
    && typeof window.BHFLexiconInterlinear.buildVerseModel === "function"
    && window.BHFLexiconAlignment
    && typeof window.BHFLexiconAlignment.alignVerse === "function",
  );
}

function interlinearTranslationLabel(studyAction) {
  const id = alignmentTranslationIdForAction(studyAction);
  return id ? id.toUpperCase() : "";
}

function interlinearVerseSelection(studyAction) {
  const raw = Array.isArray(studyAction?.selectedVerses)
    ? studyAction.selectedVerses
        .map((value) => Number(value))
        .filter((value) => Number.isInteger(value) && value > 0)
    : [];
  const unique = Array.from(new Set(raw)).sort((left, right) => left - right);
  if (unique.length) {
    const verses = unique.slice(0, INTERLINEAR_MAX_VERSES);
    return {verses, requestedCount: unique.length, truncated: unique.length > verses.length};
  }
  const start = Number(studyAction?.verseStart || 0) || 0;
  const end = Number(studyAction?.verseEnd || start || 0) || start;
  if (!start || !end || end < start) {
    return {verses: [], requestedCount: 0, truncated: false};
  }
  const requestedCount = end - start + 1;
  const count = Math.min(requestedCount, INTERLINEAR_MAX_VERSES);
  const verses = Array.from({length: count}, (_, index) => start + index);
  return {verses, requestedCount, truncated: requestedCount > verses.length};
}

async function loadInterlinearVerseTokens(book, chapter, verse) {
  const key = `${String(book || "").trim().toLowerCase()}|${Number(chapter)}|${Number(verse)}`;
  if (interlinearTokenCache.has(key)) {
    return interlinearTokenCache.get(key);
  }
  const url = `/api/lexicon/verse-tokens?book=${encodeURIComponent(book)}&chapter=${encodeURIComponent(chapter)}&verse=${encodeURIComponent(verse)}`;
  const payload = await requestJson(
    url,
    {method: "GET", headers: {Accept: "application/json"}},
    "Could not load original-language tokens.",
  );
  if (payload && typeof payload === "object") {
    if (interlinearTokenCache.size >= INTERLINEAR_TOKEN_CACHE_LIMIT) {
      const oldestKey = interlinearTokenCache.keys().next().value;
      interlinearTokenCache.delete(oldestKey);
    }
    interlinearTokenCache.set(key, payload);
  }
  return payload;
}

function buildInterlinearArticleHtml(ui) {
  const engine = window.BHFLexiconInterlinear;
  const versesHtml = engine.renderInterlinear({
    verses: ui.models,
    order: ui.order,
    selectedIdentity: ui.selectedIdentity,
    selectedSpan: ui.selectedSpan,
    confirmedIdentities: ui.confirmedIdentities,
  });
  const referencesLabel = ui.references.join(", ");
  const subtitle = [referencesLabel, ui.translationLabel].filter(Boolean).join(" · ");
  const limitNote = ui.truncated
    ? `<p class="word-study-order-note interlinear-limit-note" data-interlinear-limit-note>Showing the first ${ui.models.length} of ${ui.requestedVerseCount} selected verses. Narrow the passage selection for Word Study beyond ${INTERLINEAR_MAX_VERSES} verses.</p>`
    : "";
  return `
    <article class="answer deterministic-study-result word-study-result lexicon-interlinear"
      data-deterministic-study-result
      data-interlinear-word-study="true"
      data-testid="word-study-interlinear"
      data-order="${escapeHtml(ui.order)}">
      <header class="answer-header interlinear-header">
        <div>
          <p class="answer-eyebrow">interlinear · lexical study</p>
          <h2>Word Study</h2>
          <p class="interlinear-reference" data-interlinear-reference>${escapeHtml(subtitle)}</p>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button>
          <button type="button" class="secondary answer-save" data-deterministic-save>Save Study</button>
        </div>
      </header>
      <div class="interlinear-word-study word-study-reader" data-interlinear-word-study-root>
        <div class="interlinear-toolbar" role="group" aria-label="Word Study view controls">
          <div class="interlinear-order-toggle" role="group" aria-label="Interlinear word order">
            <button type="button" data-interlinear-order="translation" aria-pressed="true" data-testid="interlinear-order-translation">Translation order</button>
            <button type="button" data-interlinear-order="original" aria-pressed="false" data-testid="interlinear-order-original">Original-language order</button>
          </div>
          <button type="button" class="secondary" data-interlinear-toggle-token-list="true" aria-expanded="false" data-testid="interlinear-token-list-toggle">Detailed token list</button>
        </div>
        ${limitNote}
        <h3 class="interlinear-instructions">Multiple possible original-language words may match one English word; choose a candidate to confirm.</h3>
        <p class="word-study-order-note interlinear-guardrail" data-interlinear-guardrail>Original-language token identities are verified from the lexical dataset. Placement above English words shows probable lexical candidates from source renderings, glosses, and morphology — not verified edition-specific mappings. Choose an English word to see candidates and confirm. PLAISIO does not infer a token from English word position.</p>
        <p class="interlinear-legend" aria-label="Interlinear legend">
          <span><strong aria-hidden="true">?</strong> ambiguous candidate</span>
          <span>dotted or dashed underline = suggested alignment</span>
          <span><strong aria-hidden="true">!</strong> unresolved or no supported match</span>
          <span><strong aria-hidden="true">↕</strong> reordered candidate</span>
          <span><strong aria-hidden="true">✓</strong> user-confirmed</span>
          <span>unmapped = no supported association</span>
        </p>
        <div class="interlinear-notices" data-interlinear-notices role="status" aria-live="polite"></div>
        <div data-interlinear-host>${versesHtml}</div>
        <div class="interlinear-chooser" data-interlinear-chooser hidden aria-live="polite"></div>
        <section class="interlinear-selected-panel" data-word-study-selected-panel aria-labelledby="interlinear-selected-heading">
          <div class="interlinear-selected-head">
            <div class="interlinear-selected-heading-row">
              <h3 id="interlinear-selected-heading" data-word-study-selected-heading tabindex="-1">Selected word</h3>
              <button type="button" class="secondary interlinear-clear-selection" data-interlinear-clear-selection="true" data-word-study-back hidden>Back to verse</button>
            </div>
            <p class="interlinear-association-note" data-interlinear-association-note role="status" aria-live="polite">Select an original-language token or an English word to see its lexical details.</p>
            <div class="interlinear-confirm-row" data-interlinear-confirm-row></div>
          </div>
          <div class="interlinear-selected-detail" data-word-study-selected-detail>
            <p class="interlinear-empty-detail">Select an original-language token or an English word to see its lexical details.</p>
          </div>
        </section>
        <section class="interlinear-token-list-region" data-interlinear-token-list hidden aria-label="Detailed original-language token list"></section>
        <div class="visually-hidden" data-interlinear-announcer role="status" aria-live="polite" aria-atomic="true"></div>
      </div>
    </article>
  `;
}

function createInterlinearUiState(payload) {
  const models = Array.isArray(payload.models) ? payload.models : [];
  return {
    article: null,
    studyAction: {...(payload.studyAction || {})},
    models,
    references: models.map((model) => model.reference),
    translationId: payload.translationId || "",
    translationLabel: payload.translationLabel || "",
    requestedVerseCount: Number(payload.requestedVerseCount || models.length) || models.length,
    truncated: Boolean(payload.truncated),
    order: "translation",
    selectedIdentity: "",
    selectedToken: null,
    selectedEntry: null,
    selectedModel: null,
    selectedSpan: null,
    selectedAssociationState: "none",
    selectedWordText: "",
    confirmedIdentities: new Set(),
    confirmedAssociations: new Map(),
    chooser: null,
    tokenListRendered: false,
    selectedStudy: null,
    latestStudyResult: null,
    hydrationSequence: 0,
    announcer: "",
  };
}

function wireInterlinearArticle(answerPanel, ui) {
  const article = answerPanel?.querySelector("[data-deterministic-study-result][data-interlinear-word-study]");
  if (!article) return;
  ui.article = article;
  article.addEventListener("click", (event) => handleInterlinearArticleClick(event, ui));
  article.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && ui.chooser) {
      event.preventDefault();
      closeInterlinearChooser(ui);
    }
  });
}

function interlinearEntryForIdentity(ui, identity) {
  if (!ui || !identity) return null;
  for (const model of ui.models) {
    for (const entry of model.entries) {
      if (entry.identity === identity) return {model, entry};
    }
  }
  return null;
}

function findInterlinearPreselectEntry(ui, selectedWord) {
  if (!ui || !selectedWord || typeof selectedWord !== "object") return null;
  const position = Number(selectedWord.wordPosition || selectedWord.position || 0) || 0;
  if (!position) return null;
  const language = String(selectedWord.language || "").trim().toLowerCase();
  const tokenReferenceValue = String(
    selectedWord.tokenReference
    || selectedWord.reference
    || (selectedWord.tokenBook && selectedWord.tokenChapter && selectedWord.tokenVerse
      ? `${selectedWord.tokenBook} ${selectedWord.tokenChapter}:${selectedWord.tokenVerse}`
      : ""),
  ).trim().toLowerCase();
  if (tokenReferenceValue) {
    for (const model of ui.models) {
      for (const entry of model.entries) {
        if (Number(entry.token.position) !== position) continue;
        if (language && entry.language !== language) continue;
        if (entry.reference.toLowerCase() === tokenReferenceValue) return {model, entry};
      }
    }
  }
  const matches = [];
  for (const model of ui.models) {
    for (const entry of model.entries) {
      if (Number(entry.token.position) !== position) continue;
      if (language && entry.language !== language) continue;
      matches.push({model, entry});
    }
  }
  return matches.length === 1 ? matches[0] : (matches[0] || null);
}

function interlinearWordTextForSpan(model, indices) {
  if (!model || !Array.isArray(indices) || !indices.length) return "";
  const numeric = indices.map(Number).filter(Number.isFinite);
  if (!numeric.length) return "";
  const start = Math.min(...numeric);
  const end = Math.max(...numeric);
  const first = model.words[start];
  const last = model.words[end];
  if (
    model.translationText
    && first
    && last
    && Number.isFinite(first.start)
    && Number.isFinite(last.end)
    && first.start >= 0
    && last.end >= first.start
    && last.end <= model.translationText.length
  ) {
    return model.translationText.slice(first.start, last.end).trim();
  }
  return model.words.slice(start, end + 1).map((word) => word.raw || "").join(" ").trim();
}

function interlinearAssociationInfo(ui) {
  if (!ui?.selectedToken) {
    return {
      state: "none",
      text: "Select an original-language token or an English word to see its lexical details.",
      showConfirm: false,
      confirmed: false,
    };
  }
  const engine = window.BHFLexiconInterlinear;
  const token = ui.selectedToken;
  const lexicalStatus = engine.resolutionStatusLabel(token);
  const hasSpan = Boolean(ui.selectedSpan && Array.isArray(ui.selectedSpan.wordIndices) && ui.selectedSpan.wordIndices.length);
  const wordText = ui.selectedWordText || "this English span";
  if (ui.selectedAssociationState === "user_confirmed") {
    return {
      state: "user_confirmed",
      text: `User-confirmed association with “${wordText}”. This is your confirmed selection, not a verified edition-specific mapping.`,
      showConfirm: false,
      confirmed: true,
    };
  }
  if (ui.selectedAssociationState === "possible_candidate") {
    return {
      state: "possible_candidate",
      text: `Probable lexical candidate for “${wordText}” — suggested alignment, not a verified edition-specific mapping. Confirm to record your selection.`,
      showConfirm: hasSpan,
      confirmed: false,
    };
  }
  if (hasSpan) {
    return {
      state: "token",
      text: `Verified token identity. Highlighted English span shows the probable alignment candidate “${wordText}” — confirm it if this is the intended association.`,
      showConfirm: true,
      confirmed: false,
    };
  }
  return {
    state: "token_unmatched",
    text: `${lexicalStatus}. No supported English association is available for this token; it is retained in the unmatched tokens list.`,
    showConfirm: false,
    confirmed: false,
  };
}

function updateInterlinearAssociationPanel(ui) {
  const article = ui?.article;
  if (!article) return;
  const note = article.querySelector("[data-interlinear-association-note]");
  const confirmRow = article.querySelector("[data-interlinear-confirm-row]");
  const panel = article.querySelector("[data-word-study-selected-panel]");
  const clearButton = article.querySelector("[data-interlinear-clear-selection]");
  if (panel) panel.dataset.selectedAssociation = ui.selectedAssociationState || "none";
  if (note) note.textContent = interlinearAssociationInfo(ui).text;
  if (clearButton) clearButton.hidden = !ui.selectedToken;
  if (!confirmRow) return;
  const info = interlinearAssociationInfo(ui);
  const parts = [];
  if (info.confirmed) {
    parts.push(`<span class="interlinear-confirmed-badge" data-testid="interlinear-confirmed-badge">User-confirmed</span>`);
  }
  if (info.showConfirm) {
    parts.push(`<button type="button" class="secondary" data-interlinear-confirm-association="true" data-testid="interlinear-confirm-association">Confirm association with “${escapeHtml(ui.selectedWordText || "this English span")}”</button>`);
  }
  confirmRow.innerHTML = parts.join("");
}

function updateInterlinearSelectionDom(ui) {
  const article = ui?.article;
  if (!article) return;
  article.querySelectorAll("[data-interlinear-token]").forEach((button) => {
    const identity = button.getAttribute("data-token-identity") || "";
    const selected = Boolean(ui.selectedIdentity && identity === ui.selectedIdentity);
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", selected ? "true" : "false");
    if (selected) button.dataset.selected = "true";
    else delete button.dataset.selected;
    const confirmed = ui.confirmedIdentities.has(identity);
    button.classList.toggle("is-user-confirmed", confirmed);
    if (confirmed) button.dataset.userConfirmed = "true";
    else delete button.dataset.userConfirmed;
  });
  article.querySelectorAll("[data-interlinear-group]").forEach((group) => {
    let associated = false;
    if (ui.selectedSpan && ui.selectedSpan.reference === group.dataset.reference) {
      const start = Number(group.dataset.wordStart);
      const end = Number(group.dataset.wordEnd);
      associated = ui.selectedSpan.wordIndices.some((value) => {
        const numeric = Number(value);
        return numeric >= start && numeric <= end;
      });
    }
    group.classList.toggle("is-associated-span", associated);
    group.dataset.associated = associated ? "true" : "false";
    group.querySelectorAll("[data-interlinear-word]").forEach((button) => {
      button.dataset.associated = associated ? "true" : "false";
    });
    let chooserTarget = false;
    if (
      ui.chooser
      && ui.chooser.reference === group.dataset.reference
      && Number(group.dataset.wordStart) === ui.chooser.startWord
      && Number(group.dataset.wordEnd) === ui.chooser.endWord
    ) {
      chooserTarget = true;
    }
    group.classList.toggle("is-chooser-target", chooserTarget);
  });
  article.querySelectorAll(".word-study-choice[data-word-study-position]").forEach((button) => {
    const identity = `${button.dataset.wordStudyBook || ""} ${button.dataset.wordStudyChapter || ""}:${button.dataset.wordStudyVerse || ""}|${button.dataset.wordStudyPosition || ""}|${String(button.dataset.wordStudyLanguage || "").toLowerCase()}`;
    const selected = Boolean(ui.selectedIdentity && identity === ui.selectedIdentity);
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", selected ? "true" : "false");
  });
}

function setInterlinearAnnouncer(ui, message) {
  const text = String(message || "");
  ui.announcer = text;
  const region = ui?.article?.querySelector("[data-interlinear-announcer]");
  if (region) region.textContent = text;
}

function announceInterlinearSelection(ui) {
  if (!ui?.selectedToken) return;
  const engine = window.BHFLexiconInterlinear;
  const token = ui.selectedToken;
  const strongs = engine.strongsForToken(token);
  const statusLabel = engine.resolutionStatusLabel(token);
  const languageText = engine.languageLabel(token.language);
  const info = interlinearAssociationInfo(ui);
  setInterlinearAnnouncer(
    ui,
    `Selected ${token.surface_form || token.lemma || "token"}${strongs ? `, Strong's ${strongs}` : ""}${languageText ? `, ${languageText}` : ""}. ${statusLabel}. ${info.text}`,
  );
}

function renderBasicInterlinearDetail(ui) {
  const detail = ui?.article?.querySelector("[data-word-study-selected-detail]");
  if (!detail || !ui.selectedToken) return;
  const engine = window.BHFLexiconInterlinear;
  detail.dataset.selectedIdentity = ui.selectedIdentity;
  detail.dataset.hydrationState = "basic";
  detail.innerHTML = engine.renderSelectedDetailBasic(ui.selectedToken, {
    reference: ui.selectedModel?.reference || ui.references[0] || "",
  });
}

function interlinearDetailAction(ui, model, token, entry) {
  const engine = window.BHFLexiconInterlinear;
  const position = engine.tokenPosition(token);
  const tokenBook = token.token_book || token.book || model.book || ui.studyAction.book;
  const tokenChapter = Number(token.token_chapter || token.chapter || model.chapter || ui.studyAction.chapter) || ui.studyAction.chapter;
  const tokenVerse = Number(token.token_verse || token.verse || model.verse || ui.studyAction.verseStart) || model.verse;
  const strongs = engine.strongsForToken(token);
  const selectedWord = {
    wordPosition: position,
    language: entry.language,
    surfaceForm: token.surface_form || "",
    lemma: token.lemma || "",
    strongsNumber: strongs,
    tokenReference: entry.reference,
    reference: entry.reference,
    tokenBook,
    tokenChapter,
    tokenVerse,
  };
  return {
    type: "word_study",
    book: ui.studyAction.book,
    chapter: Number(ui.studyAction.chapter) || model.chapter,
    verseStart: Number(ui.studyAction.verseStart || model.verse) || model.verse,
    verseEnd: Number(ui.studyAction.verseEnd || ui.studyAction.verseStart || model.verse) || model.verse,
    selectedVerses: Array.isArray(ui.studyAction.selectedVerses) ? ui.studyAction.selectedVerses.slice() : [],
    selectedText: "",
    sourceTranslation: ui.studyAction.sourceTranslation,
    selectedWord,
    wordPosition: position,
    language: entry.language,
    surfaceForm: token.surface_form || "",
    lemma: token.lemma || "",
    strongsNumber: strongs,
    originalLanguage: true,
    tokenBook,
    tokenChapter,
    tokenVerse,
    reference: entry.reference || model.reference,
  };
}

function applyHydratedInterlinearDetail(ui, entry, record) {
  const detail = ui?.article?.querySelector("[data-word-study-selected-detail]");
  if (!detail) return;
  const study = record?.study && typeof record.study === "object" ? record.study : {};
  detail.dataset.selectedIdentity = entry.identity;
  if (study.status === "complete") {
    detail.innerHTML = renderWordStudyComplete(study);
    detail.dataset.hydrationState = "complete";
  } else {
    detail.querySelector(".interlinear-detail-loading")?.remove();
    detail.insertAdjacentHTML("beforeend", renderWordStudyUnavailable(study));
    detail.dataset.hydrationState = study.status || "unavailable";
  }
  ui.selectedStudy = study;
  ui.latestStudyResult = record.result || null;
  if (record.result) latestDeterministicStudyResult = record.result;
}

function hydrateInterlinearDetail(ui, model, entry, options = {}) {
  if (!ui || !model || !entry) return Promise.resolve();
  const cached = !options.force ? interlinearDetailCache.get(entry.identity) : null;
  if (cached) {
    applyHydratedInterlinearDetail(ui, entry, cached);
    return Promise.resolve();
  }
  const sequence = ++ui.hydrationSequence;
  const action = interlinearDetailAction(ui, model, entry.token, entry);
  return requestJson(
    "/api/study/actions",
    {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(deterministicStudyPayload(action)),
    },
    "Could not load Word Study detail.",
  )
    .then((result) => {
      if (interlinearUiState !== ui || ui.selectedIdentity !== entry.identity || sequence !== ui.hydrationSequence) {
        return;
      }
      const study = result?.metadata?.word_study && typeof result.metadata.word_study === "object"
        ? result.metadata.word_study
        : {};
      const record = {result, study};
      if (interlinearDetailCache.size >= INTERLINEAR_DETAIL_CACHE_LIMIT) {
        const oldestKey = interlinearDetailCache.keys().next().value;
        interlinearDetailCache.delete(oldestKey);
      }
      interlinearDetailCache.set(entry.identity, record);
      applyHydratedInterlinearDetail(ui, entry, record);
    })
    .catch((error) => {
      if (interlinearUiState !== ui || ui.selectedIdentity !== entry.identity || sequence !== ui.hydrationSequence) {
        return;
      }
      const detail = ui.article?.querySelector("[data-word-study-selected-detail]");
      if (!detail) return;
      detail.querySelector(".interlinear-detail-loading")?.remove();
      detail.insertAdjacentHTML(
        "beforeend",
        `<p class="lexicon-error interlinear-detail-error" role="alert" data-interlinear-detail-error>${escapeHtml(error?.message || "Expanded lexical detail could not be loaded.")} The basic lexical identity remains available above.</p>`,
      );
    });
}

function selectInterlinearToken(model, entry, options = {}) {
  const ui = interlinearUiState;
  if (!ui || !model || !entry) return Promise.resolve();
  ui.chooser = null;
  clearInterlinearChooserDom(ui);
  ui.selectedIdentity = entry.identity;
  ui.selectedToken = entry.token;
  ui.selectedEntry = entry;
  ui.selectedModel = model;
  const confirmedAssociation = ui.confirmedAssociations.get(entry.identity);
  let associationState = options.associationState || "token";
  let span = null;
  if (options.reference && Array.isArray(options.wordIndices) && options.wordIndices.length) {
    span = {reference: options.reference, wordIndices: options.wordIndices.map(Number).filter(Number.isFinite)};
  } else if (confirmedAssociation) {
    span = {
      reference: confirmedAssociation.reference,
      wordIndices: confirmedAssociation.wordIndices.slice(),
    };
    if (!options.associationState) associationState = "user_confirmed";
  } else if (
    entry.bestMatch
    && Array.isArray(entry.bestMatch.word_indices)
    && entry.bestMatch.word_indices.length
    && !["unknown_match", "no_equivalent", "omitted", "unresolved"].includes(entry.state)
  ) {
    span = {reference: model.reference, wordIndices: entry.bestMatch.word_indices.map(Number)};
  }
  if (associationState === "user_confirmed") {
    ui.confirmedIdentities.add(entry.identity);
    if (span) {
      ui.confirmedAssociations.set(entry.identity, {
        reference: span.reference,
        wordIndices: span.wordIndices.slice(),
      });
    }
  }
  ui.selectedAssociationState = associationState;
  ui.selectedSpan = span;
  ui.selectedWordText = span && span.wordIndices.length
    ? interlinearWordTextForSpan(model, span.wordIndices)
    : "";
  updateInterlinearSelectionDom(ui);
  updateInterlinearAssociationPanel(ui);
  renderBasicInterlinearDetail(ui);
  if (options.sync !== false) {
    syncWordStudyTokenSelection(model, entry.token);
  } else {
    markReaderWordStudyLink(model, entry.token);
  }
  if (options.announce !== false) announceInterlinearSelection(ui);
  return hydrateInterlinearDetail(ui, model, entry, {force: Boolean(options.forceHydrate)});
}

function clearInterlinearChooserDom(ui) {
  const region = ui?.article?.querySelector("[data-interlinear-chooser]");
  if (region) {
    region.hidden = true;
    region.innerHTML = "";
  }
}

function renderInterlinearChooser(ui) {
  const region = ui?.article?.querySelector("[data-interlinear-chooser]");
  if (!region) return;
  if (!ui.chooser) {
    region.hidden = true;
    region.innerHTML = "";
    return;
  }
  const engine = window.BHFLexiconInterlinear;
  const model = ui.models.find((item) => item.reference === ui.chooser.reference) || null;
  region.hidden = false;
  region.innerHTML = engine.renderCandidateChooser({
    wordGroup: ui.chooser.group,
    candidates: ui.chooser.candidates,
    model,
    wordText: ui.chooser.wordText,
  });
}

function closeInterlinearChooser(ui) {
  if (!ui?.chooser) return;
  const wordText = ui.chooser.wordText;
  ui.chooser = null;
  clearInterlinearChooserDom(ui);
  updateInterlinearSelectionDom(ui);
  setInterlinearAnnouncer(ui, `Candidate chooser closed for ${wordText}.`);
}

function confirmInterlinearCandidate(ui, button) {
  if (!ui?.chooser) return;
  const identity = button.getAttribute("data-candidate-identity") || button.dataset.candidateIdentity || "";
  const candidate = ui.chooser.candidates.find((item) => item.entry.identity === identity);
  if (!candidate) return;
  const chooser = ui.chooser;
  const model = ui.models.find((item) => item.reference === chooser.reference);
  if (!model) return;
  const wordIndices = [];
  for (let index = chooser.startWord; index <= chooser.endWord; index += 1) wordIndices.push(index);
  ui.confirmedIdentities.add(identity);
  ui.confirmedAssociations.set(identity, {reference: chooser.reference, wordIndices: wordIndices.slice()});
  void selectInterlinearToken(model, candidate.entry, {
    associationState: "user_confirmed",
    reference: chooser.reference,
    wordIndices,
    match: candidate.match,
    sync: true,
    announce: true,
  });
}

function handleInterlinearTokenButtonClick(ui, button) {
  const identity = button.getAttribute("data-token-identity") || button.dataset.tokenIdentity || "";
  const found = interlinearEntryForIdentity(ui, identity);
  if (!found) return;
  void selectInterlinearToken(found.model, found.entry, {sync: true, announce: true});
}

function handleInterlinearWordButtonClick(ui, button) {
  const engine = window.BHFLexiconInterlinear;
  const reference = button.dataset.reference || ui.references[0] || "";
  const startWord = Number(button.dataset.wordIndex);
  const endWord = Number(button.dataset.wordEnd == null ? startWord : button.dataset.wordEnd);
  if (!Number.isFinite(startWord) || !Number.isFinite(endWord)) return;
  const model = ui.models.find((item) => item.reference === reference);
  if (!model) return;
  const group = model.translation.groups.find((item) =>
    item.startWord === startWord && item.endWord === endWord,
  ) || null;
  const wordText = group ? group.text : String(button.textContent || "").trim();
  const candidates = engine.candidateTokensForSpan(model, startWord, endWord);
  if (candidates.length === 1) {
    const wordIndices = [];
    for (let index = startWord; index <= endWord; index += 1) wordIndices.push(index);
    const candidate = candidates[0];
    void selectInterlinearToken(model, candidate.entry, {
      associationState: "possible_candidate",
      reference,
      wordIndices,
      match: candidate.match,
      sync: true,
      announce: true,
    });
    return;
  }
  ui.chooser = {
    reference,
    startWord,
    endWord,
    wordText,
    candidates,
    group,
  };
  updateInterlinearSelectionDom(ui);
  renderInterlinearChooser(ui);
  if (candidates.length) {
    setInterlinearAnnouncer(
      ui,
      `${candidates.length} possible original-language candidates for ${wordText}. Choose a candidate to confirm.`,
    );
  } else {
    setInterlinearAnnouncer(
      ui,
      `No supported original-language candidate for ${wordText}. This English word is shown as unmapped.`,
    );
  }
}

function confirmSelectedInterlinearAssociation(ui) {
  if (!ui?.selectedEntry || !ui.selectedSpan) return;
  const identity = ui.selectedIdentity;
  ui.confirmedIdentities.add(identity);
  ui.confirmedAssociations.set(identity, {
    reference: ui.selectedSpan.reference,
    wordIndices: ui.selectedSpan.wordIndices.slice(),
  });
  ui.selectedAssociationState = "user_confirmed";
  updateInterlinearSelectionDom(ui);
  updateInterlinearAssociationPanel(ui);
  setInterlinearAnnouncer(
    ui,
    `User-confirmed association for ${ui.selectedToken?.surface_form || "token"} with “${ui.selectedWordText}”.`,
  );
}

function switchInterlinearOrder(ui, order) {
  if (!ui || !["translation", "original"].includes(order)) return;
  if (ui.order === order) return;
  ui.order = order;
  if (ui.chooser) {
    ui.chooser = null;
    clearInterlinearChooserDom(ui);
  }
  const article = ui.article;
  if (article) {
    article.dataset.order = order;
    article.querySelectorAll("[data-interlinear-order]").forEach((button) => {
      const active = button.dataset.interlinearOrder === order;
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    const host = article.querySelector("[data-interlinear-host]");
    if (host) {
      host.innerHTML = window.BHFLexiconInterlinear.renderInterlinear({
        verses: ui.models,
        order,
        selectedIdentity: ui.selectedIdentity,
        selectedSpan: ui.selectedSpan,
        confirmedIdentities: ui.confirmedIdentities,
      });
    }
    updateInterlinearSelectionDom(ui);
  }
  setInterlinearAnnouncer(
    ui,
    order === "original"
      ? "Showing original-language order. Token identities and scholarly information are unchanged."
      : "Showing translation order. Token identities and scholarly information are unchanged.",
  );
}

function interlinearTokenAsAmbiguity(token, model) {
  return {
    ...token,
    book: token.token_book || token.book || model.book,
    chapter: Number(token.token_chapter || token.chapter || model.chapter) || model.chapter,
    verse: Number(token.token_verse || token.verse || model.verse) || model.verse,
    position: token.position != null ? token.position : token.word_position,
  };
}

function buildAlternateTokenListHtml(ui) {
  const ambiguities = [];
  for (const model of ui.models) {
    for (const token of model.tokens) {
      ambiguities.push(interlinearTokenAsAmbiguity(token, model));
    }
  }
  const studyLike = {
    status: "ambiguous",
    message: "Detailed original-language token list",
    translation_id: ui.translationId || "",
    translation_text: "",
    ambiguities,
  };
  return `
    <div class="interlinear-token-list-head">
      <h3>Detailed original-language token list</h3>
      <p>Optional alternate view in original-language reading order. Select a token to open its details in the selected-word panel.</p>
    </div>
    ${renderWordStudyAmbiguity(studyLike)}
  `;
}

function toggleInterlinearTokenList(ui) {
  if (!ui?.article) return;
  const region = ui.article.querySelector("[data-interlinear-token-list]");
  const button = ui.article.querySelector("[data-interlinear-toggle-token-list]");
  if (!region || !button) return;
  const expanded = button.getAttribute("aria-expanded") === "true";
  if (expanded) {
    region.hidden = true;
    button.setAttribute("aria-expanded", "false");
    setInterlinearAnnouncer(ui, "Detailed original-language token list hidden.");
    return;
  }
  if (!ui.tokenListRendered) {
    region.innerHTML = buildAlternateTokenListHtml(ui);
    ui.tokenListRendered = true;
  }
  region.hidden = false;
  button.setAttribute("aria-expanded", "true");
  updateInterlinearSelectionDom(ui);
  setInterlinearAnnouncer(ui, "Detailed original-language token list shown.");
}

function handleAlternateTokenClick(ui, button) {
  const position = Number(button.dataset.wordStudyPosition || 0) || 0;
  const language = String(button.dataset.wordStudyLanguage || "").trim().toLowerCase();
  const reference = `${button.dataset.wordStudyBook || ""} ${button.dataset.wordStudyChapter || ""}:${button.dataset.wordStudyVerse || ""}`.trim();
  const identity = `${reference}|${position}|${language}`;
  const found = interlinearEntryForIdentity(ui, identity);
  if (found) {
    void selectInterlinearToken(found.model, found.entry, {sync: true, announce: true});
  }
}

function captureInterlinearReturnContext(ui) {
  const output = document.querySelector("[data-lexicon-study-output]");
  const panel = document.querySelector("#lexicon-panel");
  interlinearReturnContext = {
    identity: ui?.selectedIdentity || "",
    order: ui?.order || "translation",
    windowY: typeof window.scrollY === "number" ? window.scrollY : 0,
    outputScroll: output?.scrollTop || 0,
    panelScroll: panel?.scrollTop || 0,
  };
  if (output) output.dataset.preserveOnWorkspaceShow = "true";
}

function ensureLexiconReturnBar() {
  const root = document.querySelector("[data-lexicon-workspace-root]");
  if (!root) return null;
  let bar = root.querySelector("[data-lexicon-return-bar]");
  if (!bar) {
    bar = document.createElement("div");
    bar.className = "lexicon-return-bar";
    bar.dataset.lexiconReturnBar = "true";
    bar.innerHTML = `<button type="button" class="secondary" data-return-to-word-study data-testid="lexicon-return-to-word-study">Back to Word Study</button>`;
    bar.querySelector("[data-return-to-word-study]")?.addEventListener("click", () => returnToInterlinearWordStudy());
    root.prepend(bar);
  }
  bar.hidden = false;
  return bar;
}

function removeLexiconReturnBar() {
  document.querySelector("[data-lexicon-return-bar]")?.remove();
}

function findInterlinearTokenButton(identity) {
  if (!identity) return null;
  const output = document.querySelector("[data-lexicon-study-output]");
  if (!output) return null;
  const buttons = output.querySelectorAll("[data-interlinear-token]");
  for (const button of buttons) {
    if (button.getAttribute("data-token-identity") === identity) return button;
  }
  return null;
}

function returnToInterlinearWordStudy() {
  const context = interlinearReturnContext;
  const output = document.querySelector("[data-lexicon-study-output]");
  const root = document.querySelector("[data-lexicon-workspace-root]");
  interlinearReturnContext = null;
  removeLexiconReturnBar();
  if (root) root.hidden = true;
  if (output) {
    output.removeAttribute("data-preserve-on-workspace-show");
    output.hidden = false;
  }
  const ui = interlinearUiState;
  window.requestAnimationFrame(() => {
    if (context) {
      if (output) output.scrollTop = context.outputScroll || 0;
      const panel = document.querySelector("#lexicon-panel");
      if (panel) panel.scrollTop = context.panelScroll || 0;
      if (typeof window.scrollTo === "function") {
        window.scrollTo({top: context.windowY || 0, behavior: "auto"});
      }
    }
    const tokenButton = context?.identity ? findInterlinearTokenButton(context.identity) : null;
    if (tokenButton) {
      tokenButton.focus({preventScroll: true});
    } else {
      ui?.article?.querySelector("[data-word-study-selected-heading]")?.focus({preventScroll: true});
    }
  });
}

function openInterlinearEntry(ui, button) {
  captureInterlinearReturnContext(ui);
  ensureLexiconReturnBar();
  const reference = button.dataset.lexiconBook
    ? {
        book: button.dataset.lexiconBook,
        chapter: button.dataset.lexiconChapter || "",
        verse: button.dataset.lexiconVerse || "",
      }
    : null;
  void window.BHFStudyActions?.openLexicalEntry?.(
    button.dataset.lexiconLanguage || "",
    button.dataset.lexiconStrongs || "",
    button.dataset.lexiconEntryId || "",
    reference,
  );
}

function openInterlinearConcordance(ui, button) {
  captureInterlinearReturnContext(ui);
  ensureLexiconReturnBar();
  void window.BHFStudyActions?.openLexicalConcordance?.(
    button.dataset.lexiconLanguage || "",
    button.dataset.lexiconStrongs || "",
  );
}

function openInterlinearLexiconSearch(ui) {
  captureInterlinearReturnContext(ui);
  const root = document.querySelector("[data-lexicon-workspace-root]");
  if (root) root.hidden = false;
  const output = document.querySelector("[data-lexicon-study-output]");
  if (output) output.hidden = true;
  window.BHFLexiconWorkspace?.showWorkspace?.();
  window.BHFLexiconWorkspace?.focusSearch?.();
  ensureLexiconReturnBar();
}

async function saveInterlinearStudy(ui) {
  if (!ui) return;
  const engine = window.BHFLexiconInterlinear;
  const study = ui.selectedStudy && typeof ui.selectedStudy === "object" ? ui.selectedStudy : {};
  const token = ui.selectedToken;
  const result = ui.latestStudyResult || {
    action: "word_study",
    status: "complete",
    source: "deterministic",
    title: "Word Study",
    sections: [
      {
        title: "Interlinear Word Study",
        items: [
          `Passage: ${ui.references.join(", ")}`,
          token
            ? `Selected token: ${token.surface_form || token.lemma || "token"}${engine.strongsForToken(token) ? ` (${engine.strongsForToken(token)})` : ""}`
            : "No original-language token selected.",
          ...(ui.selectedWordText ? [`Associated English span: ${ui.selectedWordText}`] : []),
          ...(ui.selectedAssociationState === "user_confirmed" ? ["Association status: user-confirmed."] : []),
        ],
      },
    ],
    references: ui.references.slice(),
    confidence: 0.94,
    metadata: {word_study: {status: study.status || "complete", reference: ui.references[0] || ""}},
  };
  try {
    await saveDeterministicStudy(result, {...ui.studyAction, selectedText: ""});
    setInterlinearAnnouncer(ui, "Word Study saved.");
  } catch (error) {
    setInterlinearAnnouncer(ui, error?.message || "Could not save Word Study.");
  }
}


function clearInterlinearSelection(ui) {
  if (!ui) return;
  ui.chooser = null;
  clearInterlinearChooserDom(ui);
  ui.selectedIdentity = "";
  ui.selectedToken = null;
  ui.selectedEntry = null;
  ui.selectedModel = null;
  ui.selectedSpan = null;
  ui.selectedAssociationState = "none";
  ui.selectedWordText = "";
  ui.selectedStudy = null;
  ui.hydrationSequence += 1;
  const detail = ui.article?.querySelector("[data-word-study-selected-detail]");
  if (detail) {
    detail.innerHTML = `<p class="interlinear-empty-detail">Select an original-language token or an English word to see its lexical details.</p>`;
    delete detail.dataset.selectedIdentity;
    delete detail.dataset.hydrationState;
  }
  const heading = ui.article?.querySelector("[data-word-study-selected-heading]");
  if (heading) heading.textContent = "Selected word";
  updateInterlinearSelectionDom(ui);
  updateInterlinearAssociationPanel(ui);
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  reader?.querySelectorAll("[data-word-study-link]").forEach((verse) => {
    delete verse.dataset.wordStudyLink;
  });
  const shared = window.BHFStudySelection?.getState?.() || {};
  const model = ui.models[0] || {};
  const book = shared.book || ui.studyAction.book || model.book || "";
  const chapter = Number(shared.chapter || ui.studyAction.chapter || model.chapter || 0) || 0;
  const selectedVerses = Array.isArray(shared.selectedVerses) && shared.selectedVerses.length
    ? shared.selectedVerses.map(Number).filter((value) => Number.isInteger(value) && value > 0)
    : ui.references.map((reference) => Number(String(reference).split(":")[1])).filter((value) => Number.isInteger(value) && value > 0);
  const startVerse = selectedVerses.length ? selectedVerses[0] : Number(shared.startVerse || model.verse || 0) || 0;
  const endVerse = selectedVerses.length ? selectedVerses[selectedVerses.length - 1] : Number(shared.endVerse || startVerse || 0) || startVerse;
  if (book && chapter && startVerse) {
    applySelectionContext({
      book,
      chapter,
      startVerse,
      endVerse,
      selectedVerses,
      text: String(shared.selectedText || ""),
      selectedWord: null,
      textSelection: false,
      isSelection: selectedVerses.length > 1,
    });
  }
  setInterlinearAnnouncer(ui, "Selection cleared. Showing verse context.");
  ui.article?.querySelector("[data-word-study-selected-heading]")?.focus({preventScroll: true});
}

function handleInterlinearArticleClick(event, ui) {
  if (interlinearUiState !== ui) return;
  const target = event.target?.closest?.("button");
  if (!target || !ui.article?.contains(target)) return;
  if (target.matches("[data-interlinear-clear-selection], [data-word-study-back]")) {
    clearInterlinearSelection(ui);
    return;
  }
  if (target.matches("[data-interlinear-order]")) {
    switchInterlinearOrder(ui, target.getAttribute("data-interlinear-order"));
    return;
  }
  if (target.matches("[data-interlinear-toggle-token-list]")) {
    toggleInterlinearTokenList(ui);
    return;
  }
  if (target.matches("[data-lexicon-show-search]")) {
    openInterlinearLexiconSearch(ui);
    return;
  }
  if (target.matches("[data-deterministic-save]")) {
    void saveInterlinearStudy(ui);
    return;
  }
  if (target.matches("[data-interlinear-confirm-association]")) {
    confirmSelectedInterlinearAssociation(ui);
    return;
  }
  if (target.matches("[data-interlinear-chooser-cancel]")) {
    closeInterlinearChooser(ui);
    return;
  }
  if (target.matches("[data-interlinear-candidate]")) {
    confirmInterlinearCandidate(ui, target);
    return;
  }
  if (target.matches("[data-interlinear-token]")) {
    handleInterlinearTokenButtonClick(ui, target);
    return;
  }
  if (target.matches("[data-interlinear-word]")) {
    handleInterlinearWordButtonClick(ui, target);
    return;
  }
  if (target.matches(".word-study-choice[data-word-study-position]")) {
    if (ui.tokenListRendered && target.closest("[data-interlinear-token-list]")) {
      handleAlternateTokenClick(ui, target);
    }
    return;
  }
  if (target.matches("[data-open-lexical-entry]")) {
    openInterlinearEntry(ui, target);
    return;
  }
  if (target.matches("[data-open-lexicon-concordance]")) {
    openInterlinearConcordance(ui, target);
  }
}

function markReaderWordStudyLink(model, token) {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  if (!reader) return;
  reader.querySelectorAll("[data-word-study-link]").forEach((verse) => {
    delete verse.dataset.wordStudyLink;
  });
  const verseNumber = Number(model?.verse || token?.token_verse || 0) || 0;
  if (!verseNumber) return;
  const verse = reader.querySelector(`[data-verse="${String(verseNumber)}"]`);
  if (verse) verse.dataset.wordStudyLink = "true";
}

function syncWordStudyTokenSelection(model, token) {
  if (!token) return false;
  const shared = window.BHFStudySelection?.getState?.() || {};
  if (!shared.book || !shared.chapter) {
    markReaderWordStudyLink(model, token);
    return false;
  }
  const selectedVerses = Array.isArray(shared.selectedVerses) && shared.selectedVerses.length
    ? shared.selectedVerses.map(Number).filter((value) => Number.isInteger(value) && value > 0)
    : (Number(shared.startVerse) ? [Number(shared.startVerse)] : []);
  const fallbackVerse = Number(model?.verse || shared.startVerse || token.token_verse || 0) || 0;
  const startVerse = selectedVerses.length ? selectedVerses[0] : fallbackVerse;
  const endVerse = selectedVerses.length ? selectedVerses[selectedVerses.length - 1] : fallbackVerse;
  const tokenReference = token.token_reference
    || (token.token_book && token.token_chapter && token.token_verse
      ? `${token.token_book} ${token.token_chapter}:${token.token_verse}`
      : model?.reference || "");
  const selectedWord = {
    wordPosition: Number(token.position != null ? token.position : token.word_position) || null,
    language: String(token.language || "").toLowerCase(),
    surfaceForm: token.surface_form || "",
    lemma: token.lemma || "",
    strongsNumber: token.strongs_number || "",
    transliteration: token.transliteration || "",
    tokenReference,
    reference: tokenReference,
    tokenBook: token.token_book || model?.book || shared.book,
    tokenChapter: Number(token.token_chapter || model?.chapter || shared.chapter) || shared.chapter,
    tokenVerse: Number(token.token_verse || model?.verse || fallbackVerse) || fallbackVerse,
  };
  const context = {
    book: shared.book,
    chapter: shared.chapter,
    startVerse: startVerse || fallbackVerse,
    endVerse: endVerse || fallbackVerse,
    selectedVerses: selectedVerses.length ? selectedVerses : [fallbackVerse].filter(Boolean),
    text: String(shared.selectedText || ""),
    selectedWord,
    textSelection: false,
    isSelection: (selectedVerses.length || 1) > 1,
  };
  applySelectionContext(context);
  markReaderWordStudyLink(model, token);
  return true;
}

async function requestInterlinearWordStudy(studyAction, options = {}) {
  wordStudyNavigationStack = [];
  lastArchaeologyStudyAction = null;
  activateWorkspaceTab("lexicon");
  setFormValue("ask_mode", "");
  setFormValue("study_action", "");
  setFormValue("deterministic_fact_packet", "");
  setMapContextValue("");
  removeLexiconReturnBar();
  interlinearReturnContext = null;
  const lexiconWorkspaceRoot = document.querySelector("[data-lexicon-workspace-root]");
  if (lexiconWorkspaceRoot) lexiconWorkspaceRoot.hidden = true;
  const studyOutput = document.querySelector("[data-lexicon-study-output]");
  if (studyOutput) {
    studyOutput.hidden = false;
    studyOutput.removeAttribute("data-preserve-on-workspace-show");
  }
  const answerPanel = document.querySelector("#lexicon-panel [data-lexicon-study-output]") || document.querySelector("#lexicon-panel");
  const statusPanel = document.querySelector("#status-panel");
  activeLiveAnswerPanel = answerPanel;
  latestDeterministicStudyResult = null;
  latestAlignmentResult = null;
  latestAlignmentSelection = null;
  interlinearUiState = null;
  const requestSequence = ++interlinearRequestSequence;
  if (statusPanel && typeof resetStatus === "function" && typeof startWaiting === "function") {
    resetStatus(statusPanel);
    startWaiting(statusPanel);
  }
  if (answerPanel) {
    answerPanel.setAttribute("aria-busy", "true");
    answerPanel.innerHTML = `<p class="empty">Loading interactive interlinear Word Study...</p>`;
  }
  const book = String(studyAction.book || "").trim();
  const chapter = Number(studyAction.chapter || 0) || 0;
  const selection = interlinearVerseSelection(studyAction);
  const showUnavailable = (message, testId) => {
    if (!answerPanel) return;
    answerPanel.innerHTML = `
      <article class="answer deterministic-study-result word-study-result lexicon-interlinear" data-interlinear-unavailable="true" data-testid="${escapeHtml(testId || "interlinear-unavailable")}">
        <header class="answer-header">
          <div><p class="answer-eyebrow">Interlinear Word Study</p><h2>Word Study</h2></div>
          <div class="answer-actions"><button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button></div>
        </header>
        <p class="empty">${escapeHtml(message)}</p>
        <p class="alignment-confidence-note">Your selected translation text stays on this device and is not sent to the server.</p>
      </article>
    `;
    wireDeterministicStudyControls(answerPanel, {action: "word_study", metadata: {word_study: {status: "complete"}}}, studyAction);
    addMobileAnswerCloseControl(answerPanel);
    revealAnswerPanel(answerPanel);
  };
  if (!book || !chapter || !selection.verses.length) {
    showUnavailable("Select a verse or passage in the reader to open interactive Word Study.", "interlinear-unavailable");
    if (typeof stopWaiting === "function") stopWaiting();
    if (answerPanel) answerPanel.removeAttribute("aria-busy");
    return;
  }
  try {
    const {translationId, translationEntry} = alignmentTranslationContext(studyAction);
    const translationLabel = interlinearTranslationLabel(studyAction);
    const engine = window.BHFLexiconInterlinear;
    const alignmentEngine = window.BHFLexiconAlignment;
    const models = await Promise.all(selection.verses.map(async (verse) => {
      const [payload, translationText] = await Promise.all([
        loadInterlinearVerseTokens(book, chapter, verse),
        loadAlignmentVerseText(studyAction, verse).catch(() => ""),
      ]);
      const reference = payload?.reference || `${book} ${chapter}:${verse}`;
      const editionMappings = Array.isArray(payload?.alignment?.verified_edition_mappings)
        ? payload.alignment.verified_edition_mappings
        : [];
      const alignment = alignmentEngine.alignVerse({
        tokens: Array.isArray(payload?.tokens) ? payload.tokens : [],
        translationText,
        editionMappings,
        reference,
      });
      const model = engine.buildVerseModel({
        payload,
        alignment,
        translationText,
        reference,
        translationId,
        book: payload?.book || book,
        chapter: payload?.chapter || chapter,
        verse,
      });
      model.verse = verse;
      model.translationId = translationId;
      return model;
    }));
    if (requestSequence !== interlinearRequestSequence) return;
    const ui = createInterlinearUiState({
      models,
      studyAction,
      translationId,
      translationLabel,
      requestedVerseCount: selection.requestedCount,
      truncated: selection.truncated,
    });
    interlinearUiState = ui;
    if (answerPanel) {
      answerPanel.innerHTML = buildInterlinearArticleHtml(ui);
      wireInterlinearArticle(answerPanel, ui);
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
    if (statusPanel && typeof markStatusComplete === "function") {
      markStatusComplete(statusPanel, {
        message: "Interactive interlinear ready",
        percent_complete: 100,
      });
    }
    expandWorkspaceForMobileAnswer();
    const selectedWord = studyAction.selectedWord && typeof studyAction.selectedWord === "object"
      ? studyAction.selectedWord
      : (studyAction.wordPosition || studyAction.language
        ? {
            wordPosition: studyAction.wordPosition,
            language: studyAction.language,
            surfaceForm: studyAction.surfaceForm,
            lemma: studyAction.lemma,
            strongsNumber: studyAction.strongsNumber,
          }
        : null);
    const preselect = findInterlinearPreselectEntry(ui, selectedWord);
    if (preselect) {
      await selectInterlinearToken(preselect.model, preselect.entry, {
        sync: false,
        announce: false,
        preselect: true,
      });
    }
  } catch (error) {
    if (requestSequence !== interlinearRequestSequence) return;
    const offline = typeof navigator !== "undefined" && navigator.onLine === false;
    const message = offline
      ? "Original-language token data is unavailable offline. Install the optional offline lexicon in Settings > Install & offline data, or reconnect to load the required verse tokens."
      : `${error?.message || "Original-language token data could not be loaded right now."} You can also install the optional offline lexicon in Settings > Install & offline data.`;
    if (statusPanel && typeof markStatusFailed === "function") {
      markStatusFailed(statusPanel, error?.message || "Original-language token data could not be loaded.");
    }
    showUnavailable(message, "interlinear-unavailable");
  } finally {
    if (typeof stopWaiting === "function") stopWaiting();
    if (answerPanel) answerPanel.removeAttribute("aria-busy");
  }
}

async function requestDeterministicStudyAction(studyAction, options = {}) {
  if (shouldUseClientWordAlignment(studyAction, options)) {
    await requestAlignedWordStudy(studyAction, options);
    return;
  }
  if (shouldUseInterlinearWordStudy(studyAction, options)) {
    await requestInterlinearWordStudy(studyAction, options);
    return;
  }
  removeLexiconReturnBar();
  interlinearUiState = null;
  const isWordStudy = studyAction.type === "word_study";
  if (!options.fromWordStudyChoice) {
    wordStudyNavigationStack = [];
  }
  if (studyAction.type === "archaeology") {
    lastArchaeologyStudyAction = {...studyAction};
  } else if (!options.chapterRefresh) {
    lastArchaeologyStudyAction = null;
  }
  activateWorkspaceTab(isWordStudy ? "lexicon" : "ask");
  setFormValue("ask_mode", "");
  setFormValue("study_action", "");
  setFormValue("deterministic_fact_packet", "");
  setMapContextValue("");

  if (isWordStudy) {
    const lexiconWorkspaceRoot = document.querySelector("[data-lexicon-workspace-root]");
    if (lexiconWorkspaceRoot) lexiconWorkspaceRoot.hidden = true;
    const studyOutput = document.querySelector("[data-lexicon-study-output]");
    if (studyOutput) studyOutput.hidden = false;
  }
  const answerPanel = isWordStudy
    ? (document.querySelector("#lexicon-panel [data-lexicon-study-output]") || document.querySelector("#lexicon-panel"))
    : document.querySelector("#answer-panel");
  const statusPanel = document.querySelector("#status-panel");
  activeLiveAnswerPanel = answerPanel;
  latestDeterministicStudyResult = null;

  if (
    statusPanel &&
    typeof resetStatus === "function" &&
    typeof startWaiting === "function"
  ) {
    resetStatus(statusPanel);
    startWaiting(statusPanel);
  }
  if (answerPanel) {
    answerPanel.setAttribute("aria-busy", "true");
    const loadingMessage = shouldAutoOrganizeContext(studyAction)
      ? `Loading and organizing ${escapeHtml(studyActionLabel(studyAction.type).toLowerCase())}...`
      : `Loading deterministic ${escapeHtml(studyActionLabel(studyAction.type).toLowerCase())}...`;
    answerPanel.innerHTML = `<p class="empty">${loadingMessage}</p>`;
  }

  try {
    const result = await requestJson(
      "/api/study/actions",
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          ...deterministicStudyPayload(studyAction),
        }),
      },
      "Could not load deterministic study result.",
    );
    latestDeterministicStudyResult = result;
    if (answerPanel) {
      answerPanel.innerHTML = renderDeterministicStudyResult(result, {
        showWordStudyBack: isWordStudy && wordStudyNavigationStack.length > 0,
      });
      wireDeterministicStudyControls(answerPanel, result, studyAction);
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
    if (statusPanel && typeof markStatusComplete === "function") {
      markStatusComplete(statusPanel, {
        message:
          result.presentation?.mode === "ai"
            ? "Organized context ready"
            : result.status === "complete"
            ? "Deterministic result ready"
            : "Partial deterministic result ready",
        percent_complete: 100,
      });
    }
    expandWorkspaceForMobileAnswer();
  } catch (error) {
    if (statusPanel && typeof markStatusFailed === "function") {
      markStatusFailed(statusPanel, error.message || "Request failed.");
    }
    if (answerPanel) {
      const message = error.message || "Request failed.";
      answerPanel.innerHTML = `${errorHtml(message)}${isWordStudy && wordStudyNavigationStack.length > 0 ? `<div class="answer-actions"><button type="button" class="secondary" data-word-study-back>Back to word list</button></div>` : ""}`;
      wireWordStudyBackControl(answerPanel);
      addMobileAnswerCloseControl(answerPanel);
      revealAnswerPanel(answerPanel);
    }
  } finally {
    if (typeof stopWaiting === "function") {
      stopWaiting();
    }
    if (answerPanel) {
      answerPanel.removeAttribute("aria-busy");
    }
  }
}

function deterministicStudyPayload(studyAction) {
  const sourceTranslation = studyAction.sourceTranslation || selectedTranslationId();
  const activeTranslation = String(selectedTranslationId() || "").toLowerCase();
  const deviceLocalSource = Boolean(
    isDeviceLocalTranslation(String(sourceTranslation || "").toLowerCase())
    || isDeviceLocalTranslation(activeTranslation),
  );
  // Device-local imported translations stay on this device. Never send their
  // verse text, selected word, or question text to deterministic study routes.
  return {
    action: studyAction.type,
    book: studyAction.book,
    chapter: studyAction.chapter,
    verse_start: studyAction.verseStart,
    verse_end: studyAction.verseEnd,
    selected_verses: studyAction.selectedVerses || [],
    selected_text: deviceLocalSource ? "" : (studyAction.selectedText || ""),
    source_translation: sourceTranslation,
    word_position: studyAction.wordPosition || "",
    surface_form: studyAction.surfaceForm && !deviceLocalSource
      ? studyAction.surfaceForm
      : "",
    lemma: deviceLocalSource ? "" : (studyAction.lemma || ""),
    language: studyAction.language || "",
    strongs_number: studyAction.strongsNumber || "",
    query: deviceLocalSource
      ? ""
      : (document.querySelector('.ask-form [name="question"]')?.value || ""),
    ...(studyAction.originalLanguage === true || studyAction.tokenBook
      ? {
          original_language: true,
          token_book: studyAction.tokenBook || studyAction.book || "",
          token_chapter: studyAction.tokenChapter || studyAction.chapter || "",
          token_verse: studyAction.tokenVerse || studyAction.verseStart || "",
        }
      : {}),
  };
}

function shouldAutoOrganizeContext(studyAction) {
  return BHF_AUTO_ORGANIZED_CONTEXT_ACTIONS.has(studyAction?.type);
}

function renderDeterministicStudyResult(result, options = {}) {
  if (result?.action === "word_study" && result?.metadata?.word_study) {
    return renderWordStudyResult(result, options);
  }
  if (result?.action === "archaeology") {
    return renderArchaeologyResult(result);
  }
  if (result?.presentation && result?.evidence_packet) {
    return renderContextPresentation(result);
  }
  const sections = Array.isArray(result.sections) ? result.sections : [];
  const status = String(result.status || "unknown");
  const source = String(result.source || "deterministic");
  const confidence = Number(result.confidence || 0);
  const sectionHtml = sections.length
    ? sections.map(renderDeterministicSection).join("")
    : `<p class="empty">No deterministic Scripture or CKL facts were found for this action.</p>`;
  const refs = Array.isArray(result.references)
    ? result.references.filter(Boolean)
    : [];
  const refsHtml = refs.length
    ? `<section><h3>References</h3><ul>${refs.map((ref) => `<li>${escapeHtml(ref)}</li>`).join("")}</ul></section>`
    : "";
  return `
    <article class="answer deterministic-study-result" data-deterministic-study-result>
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">${escapeHtml(status)} - ${escapeHtml(source)} - ${Math.round(confidence * 100)}% confidence</p>
          <h2>${escapeHtml(result.title || "Study Result")}</h2>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary answer-save" data-deterministic-save>Save Study</button>
        </div>
      </header>
      ${sectionHtml}
      ${refsHtml}
    </article>
  `;
}

function renderArchaeologyResult(result) {
  const presentation = result.presentation || {};
  const items = Array.isArray(presentation.items)
    ? presentation.items.filter(Boolean).slice(0, 8)
    : [];
  const cards = items.length
    ? items.map((item) => {
        const media = Array.isArray(item.media) ? item.media : [];
        const bundledMedia = media.find(
          (candidate) =>
            candidate &&
            candidate.can_redistribute &&
            candidate.can_cache &&
            (candidate.image_url || candidate.local_asset_path),
        );
        const source = item.source || {};
        const primaryMedia = bundledMedia || media.find((candidate) => candidate && candidate.image_url);
        const attribution = primaryMedia && primaryMedia.attribution_text;
        const imageHtml = bundledMedia
          ? `<figure class="archaeology-media"><img loading="lazy" data-archaeology-media-image src="${escapeHtml(bundledMedia.image_url || bundledMedia.local_asset_path)}" alt="${escapeHtml(bundledMedia.title || item.title || "Archaeology evidence")}"><figcaption>${escapeHtml(bundledMedia.caption || "")}</figcaption><p class="archaeology-media-failure" aria-live="polite">Image unavailable. Source details remain below.</p></figure>`
          : `<div class="archaeology-media archaeology-media--empty" role="img" aria-label="Archaeology record; image unavailable for redistribution"><strong>Archaeology record</strong><span>Image unavailable for redistribution</span></div>`;
        const references = Array.isArray(item.scripture_references)
          ? item.scripture_references.filter(Boolean)
          : [];
        const cautions = Array.isArray(item.cautions)
          ? item.cautions.filter(Boolean)
          : [];
        const evidenceSources = Array.isArray(item.evidence_sources)
          ? item.evidence_sources.filter((source) => source && source.url)
          : [];
        const detailRows = [
          ["Discovery context", item.discovery_context],
          ["What was found", item.physical_description],
          ["Evidence summary", item.evidence_summary],
          ["Dating basis", item.dating_basis],
          ["Scholarly context", item.scholarly_context],
          ["Current location", item.current_location],
        ].filter(([, value]) => value);
        const detailsHtml = detailRows.length
          ? `<details class="archaeology-card-details"><summary>More details</summary><dl>${detailRows.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("")}</dl></details>`
          : "";
        const hasCoordinates = item.coordinates && item.coordinates.latitude !== null && item.coordinates.longitude !== null;
        return `
          <article class="archaeology-card" data-archaeology-id="${escapeHtml(item.id || "")}">
            ${imageHtml}
            <div class="archaeology-card-body">
              <p class="archaeology-card-kicker">${escapeHtml([item.item_type, item.date_display || item.period].filter(Boolean).join(" · "))}</p>
              <h3>${escapeHtml(item.title || "Archaeological Evidence")}</h3>
              ${item.site_name ? `<p class="archaeology-card-site">${escapeHtml(item.site_name)}</p>` : ""}
              <section class="archaeology-card-section"><h4>What you're looking at</h4><p>${escapeHtml(item.description || "No description is available.")}</p></section>
              ${item.biblical_relevance || item.significance ? `<section class="archaeology-card-section"><h4>Why it matters here</h4><p>${escapeHtml(item.biblical_relevance || item.significance)}</p></section>` : ""}
              ${item.evidence_summary ? `<section class="archaeology-card-section"><h4>Historical significance</h4><p>${escapeHtml(item.evidence_summary)}</p></section>` : ""}
              <p class="archaeology-card-confidence"><strong>${escapeHtml(String(item.confidence || "Unknown"))}</strong> evidence · ${escapeHtml(String(item.dispute_status || "not_disputed").replaceAll("_", " "))}</p>
              ${cautions.length ? `<aside class="archaeology-card-caution" role="note"><strong>Archaeological caution:</strong> ${escapeHtml(cautions.join(" "))}</aside>` : ""}
              ${detailsHtml}
              ${references.length ? `<p class="archaeology-card-references"><strong>Related passages:</strong> ${escapeHtml(references.join(", "))}</p>` : ""}
              ${attribution ? `<p class="archaeology-card-attribution"><strong>Photo:</strong> ${escapeHtml(attribution)}</p>` : ""}
              ${evidenceSources.length ? `<p class="archaeology-card-provenance"><strong>Data source:</strong> ${evidenceSources.map((source) => `<a href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.label || "Evidence record")} ↗</a>${source.source_type || source.license || source.scope ? ` <span>(${escapeHtml([source.source_type, source.license ? `License: ${source.license}` : "License: Not recorded", source.scope].filter(Boolean).join(" · "))})</span>` : ""}`).join("; ")}</p>` : ""}
              <div class="archaeology-card-actions">
                ${source.url ? `<a class="secondary-link" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">View Source ↗</a>` : ""}
                ${hasCoordinates ? `<button type="button" class="secondary" data-archaeology-map="${escapeHtml(item.id || "")}">View on Map</button>` : ""}
              </div>
            </div>
          </article>
        `;
      }).join("")
    : `<p class="empty">No curated archaeology evidence was found for this chapter or passage.</p>`;
  return `
    <article class="answer deterministic-study-result archaeology-result" data-deterministic-study-result>
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">Deterministic archaeological evidence</p>
          <h2>${escapeHtml(result.title || "Archaeology")}</h2>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary answer-save" data-deterministic-save>Save Study</button>
        </div>
      </header>
      <p class="archaeology-result-note">Evidence and interpretation are kept distinct. Archaeological records provide historical context and do not by themselves establish theological conclusions.</p>
      <div class="archaeology-card-list">${cards}</div>
    </article>
  `;
}

function renderContextPresentation(result) {
  const presentation = result.presentation || {};
  const facts = Array.isArray(presentation.key_facts)
    ? presentation.key_facts.filter((fact) => fact && fact.fact).slice(0, 6)
    : [];
  const later = Array.isArray(presentation.later_biblical_connections)
    ? presentation.later_biblical_connections.filter((item) => item && item.connection).slice(0, 6)
    : [];
  const sources = Array.isArray(presentation.sources)
    ? presentation.sources.filter(Boolean)
    : [];
  const caution = String(presentation.important_caution || "").trim();
  const confidenceLabel = (value) => {
    const normalized = String(value || "medium").toLowerCase();
    return normalized.charAt(0).toUpperCase() + normalized.slice(1);
  };
  const factsHtml = facts.length
    ? facts.map((fact) => `
      <article class="context-fact-card">
        <p class="context-fact">${escapeHtml(fact.fact)}</p>
        ${fact.why_it_matters ? `<p class="context-why"><strong>Why this matters:</strong> ${escapeHtml(fact.why_it_matters)}</p>` : ""}
        <p class="context-confidence">${escapeHtml(confidenceLabel(fact.confidence))} confidence</p>
      </article>
    `).join("")
    : `<p class="empty">No validated original-context facts were found for this selection.</p>`;
  const laterHtml = later.length
    ? `
      <section class="context-later-connections" aria-labelledby="later-biblical-connections-heading">
        <h3 id="later-biblical-connections-heading">Connections elsewhere in the Bible</h3>
        <p class="context-later-note">These connections come from elsewhere in the Bible, not from the passage’s original setting.</p>
        <div class="context-fact-list">
          ${later.map((item) => `
            <article class="context-fact-card context-later-card">
              <p class="context-fact">${escapeHtml(item.connection)}</p>
              ${item.reference ? `<p class="context-reference">${escapeHtml(item.reference)}</p>` : ""}
              <p class="context-confidence">${escapeHtml(confidenceLabel(item.confidence))} confidence</p>
            </article>
          `).join("")}
        </div>
      </section>
    `
    : "";
  const sourcesHtml = sources.length
    ? `
      <details class="context-study-details">
        <summary>Study Details</summary>
        <div class="context-source-list">
          ${sources.map((source) => `
            <div class="context-source-row">
              <strong>${escapeHtml(source.evidence_id || source.record_id || "Evidence")}</strong>
              <span>${escapeHtml([source.scope, source.evidence_type, source.relationship, source.confidence].filter(Boolean).join(" · "))}</span>
              ${source.retrieval_reason ? `<small>${escapeHtml(source.retrieval_reason)}</small>` : ""}
            </div>
          `).join("")}
        </div>
      </details>
    `
    : "";
  return `
    <article class="answer deterministic-study-result context-presentation" data-deterministic-study-result>
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">Validated CKL evidence</p>
          <h2>${escapeHtml(result.title || "Context")}</h2>
        </div>
        <div class="answer-actions">
          <button type="button" class="secondary answer-save" data-deterministic-save>Save Study</button>
        </div>
      </header>
      <section class="context-overview" aria-labelledby="context-overview-heading">
        <h3 id="context-overview-heading">At a glance</h3>
        <p>${escapeHtml(presentation.summary || "No overview is available.")}</p>
      </section>
      <section class="context-key-facts" aria-labelledby="context-key-facts-heading">
        <h3 id="context-key-facts-heading">What stands out</h3>
        <div class="context-fact-list">${factsHtml}</div>
      </section>
      ${caution ? `<aside class="context-caution" role="note"><strong>Important caution:</strong> ${escapeHtml(caution)}</aside>` : ""}
      ${laterHtml}
      ${sourcesHtml}
      <label class="saved-study-notes-field">
        <span>Personal notes</span>
        <textarea data-personal-notes rows="3" placeholder="Add your reflections or follow-up questions before saving."></textarea>
      </label>
    </article>
  `;
}

function renderWordStudyResult(result, options = {}) {
  const study = result.metadata?.word_study || {};
  const status = String(result.status || study.status || "unknown");
  const source = String(result.source || "ckl_sqlite");
  const confidence = Number(result.confidence || study.confidence || 0);
  const refs = Array.isArray(result.references)
    ? result.references.filter(Boolean)
    : [];
  const refsHtml = refs.length
    ? `<section><h3>References</h3><ul>${refs.map((ref) => `<li>${escapeHtml(ref)}</li>`).join("")}</ul></section>`
    : "";
  const bodyHtml =
    study.status === "ambiguous"
      ? renderWordStudyAmbiguity(study)
      : study.status === "complete"
        ? renderWordStudyComplete(study)
        : renderWordStudyUnavailable(study);
  return `
    <article class="answer deterministic-study-result word-study-result" data-deterministic-study-result>
      <header class="answer-header">
        <div>
          <p class="answer-eyebrow">${escapeHtml(status)} - ${escapeHtml(source)} - ${Math.round(confidence * 100)}% confidence</p>
          <h2>${escapeHtml(result.title || "Word Study")}</h2>
        </div>
        <div class="answer-actions">
          ${options.showWordStudyBack ? `<button type="button" class="secondary word-study-back" data-word-study-back>Back to word list</button>` : ""}
          <button type="button" class="secondary" data-lexicon-show-search data-testid="lexicon-show-search">Lexicon search</button>
          <button type="button" class="secondary answer-save" data-deterministic-save>Save Study</button>
        </div>
      </header>
      ${bodyHtml}
      ${refsHtml}
    </article>
  `;
}

function renderWordStudyContextual(contextual) {
  if (!contextual || typeof contextual !== "object") return "";
  const status = String(contextual.status || "");
  const reference = contextual.reference && contextual.reference.reference
    ? contextual.reference.reference
    : "";
  const items = Array.isArray(contextual.items) ? contextual.items : [];
  if (!items.length) {
    return `
      <section class="word-study-contextual" data-testid="word-study-contextual-sense" data-contextual-status="${escapeHtml(status || "not_attested")}">
        <h3>Contextual sense${reference ? ` for ${escapeHtml(reference)}` : ""}</h3>
        <p class="word-study-contextual-empty" role="status">No accepted scholarly source in the imported dataset cites this reference for a specific sense. No contextual sense is asserted; this does not mean the word has no meaning here.</p>
        <p class="word-study-order-note">${escapeHtml(contextual.note || "Contextual senses require an explicit scholarly source citation; they are never inferred from English wording or alignment candidates.")}</p>
      </section>
    `;
  }
  const kicker = status === "multiple_attested"
    ? "Multiple source-cited senses are possible for this reference"
    : "Source-attested contextual sense";
  return `
    <section class="word-study-contextual" data-testid="word-study-contextual-sense" data-contextual-status="${escapeHtml(status)}">
      <h3>Contextual sense${reference ? ` for ${escapeHtml(reference)}` : ""}</h3>
      <p class="word-study-contextual-kicker">${escapeHtml(kicker)}</p>
      ${contextual.uncertainty_note ? `<p class="word-study-uncertainty" role="note" data-word-study-contextual-uncertainty>${escapeHtml(contextual.uncertainty_note)}</p>` : ""}
      <ul class="word-study-contextual-list">
        ${items.map((item) => `<li data-contextual-sense-source="${escapeHtml(item.source || "")}" data-contextual-sense-id="${escapeHtml(item.sense_id || "")}">
          <div><span class="lexicon-chip">${escapeHtml(item.source_label || item.source || "Scholarly source")}</span>${item.sense_number ? ` <span class="word-study-sense-number">Sense ${escapeHtml(item.sense_number)}</span>` : ""}${item.label ? ` <span class="word-study-sense-label">${escapeHtml(item.label)}</span>` : ""}</div>
          <p>${escapeHtml(item.definition || "")}</p>
          <p class="word-study-contextual-citation">Source citation${reference ? ` for ${escapeHtml(reference)}` : ""}${item.source_reference ? ` (${escapeHtml(item.source_reference)})` : ""}.</p>
        </li>`).join("")}
      </ul>
      <p class="word-study-order-note">${escapeHtml(contextual.note || "Contextual senses require an explicit scholarly source citation; they are never inferred from English wording or alignment candidates.")}</p>
    </section>
  `;
}

function renderWordStudyGrammar(study) {
  const explanation = study.morphology_explanation && typeof study.morphology_explanation === "object"
    ? study.morphology_explanation
    : {};
  const plain = String(explanation.plain_language || "").trim();
  const code = String(explanation.code || study.morphology_code || "").trim();
  if (!plain && !code) return "";
  const detailRows = Array.isArray(explanation.details) ? explanation.details : [];
  const scholarly = explanation.scholarly_terms && typeof explanation.scholarly_terms === "object"
    ? explanation.scholarly_terms
    : {};
  return `
    <section class="word-study-grammar" data-testid="word-study-grammar" data-word-study-grammar>
      <h3>Grammar in plain language</h3>
      ${plain ? `<p class="word-study-grammar-plain">${escapeHtml(plain)}</p>` : `<p class="word-study-grammar-plain">Morphology code ${escapeHtml(code)}.</p>`}
      ${detailRows.length ? `<dl class="word-study-grammar-details">${detailRows.map((row) => `<div><dt>${escapeHtml(row.label || "")}</dt><dd>${escapeHtml(row.value || "")}</dd></div>`).join("")}</dl>` : ""}
      <details class="word-study-grammar-advanced">
        <summary>Morphology details and source expansion</summary>
        ${code ? `<p><strong>Original morphology code:</strong> <span class="lexicon-morph-code">${escapeHtml(code)}</span></p>` : ""}
        ${Object.keys(scholarly).length ? `<p><strong>Scholarly terms:</strong> ${escapeHtml(Object.entries(scholarly).map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(" · "))}</p>` : ""}
        ${explanation.source_explanation ? `<p><strong>Source expansion:</strong> ${escapeHtml(explanation.source_explanation)}</p>` : ""}
        ${explanation.source ? `<p class="word-study-order-note">${escapeHtml(explanation.source)}${explanation.license ? ` · ${escapeHtml(explanation.license)}` : ""}${explanation.attribution ? ` · ${escapeHtml(explanation.attribution)}` : ""}${explanation.source_revision ? ` · Revision ${escapeHtml(explanation.source_revision)}` : ""}</p>` : ""}
      </details>
    </section>
  `;
}

function renderWordStudyExpandedDepth(study) {
  const depth = study.expanded_depth && typeof study.expanded_depth === "object"
    ? study.expanded_depth
    : {};
  const language = String(study.language || "").toLowerCase();
  if (!depth.status) return "";
  if (depth.status === "strongs_gloss_only") {
    return `
      <section class="word-study-depth word-study-strongs-only" data-depth-status="strongs_gloss_only">
        <h3>Expanded lexical data</h3>
        <p class="word-study-order-note"><strong>Strong's gloss only.</strong> ${escapeHtml(depth.notice || "No expanded source senses are available for this entry.")}</p>
      </section>
    `;
  }
  const entries = Array.isArray(depth.expanded_entries) ? depth.expanded_entries : [];
  const semanticDomains = depth.semantic_domains || {};
  const domainItems = Array.isArray(semanticDomains.items) ? semanticDomains.items : [];
  const relations = depth.relations || {};
  const relationItems = Array.isArray(relations.items) ? relations.items : [];
  const groups = relations.groups || {};
  const rootItems = Array.isArray(groups.root) ? groups.root : [];
  const relatedItems = Array.isArray(groups.related_lemma) ? groups.related_lemma : [];
  const otherItems = Array.isArray(groups.other) ? groups.other : [];
  const sources = Array.isArray(depth.sources) ? depth.sources : [];
  const totalSenses = entries.reduce((sum, entry) => sum + Number(entry.senses_total || 0), 0);
  const sourceBlocks = entries.map((entry) => {
    const senses = Array.isArray(entry.senses) ? entry.senses : [];
    return `
      <article class="word-study-depth-source" data-depth-source="${escapeHtml(entry.source || "")}" data-expanded-entry-id="${escapeHtml(entry.id || "")}">
        <h4>${escapeHtml(entry.source_label || entry.source || "Scholarly source")}${entry.short_gloss ? ` <span class="word-study-depth-gloss">${escapeHtml(entry.short_gloss)}</span>` : ""}</h4>
        <p class="word-study-order-note">${escapeHtml([entry.lemma, entry.transliteration, entry.part_of_speech].filter(Boolean).join(" · "))}${entry.source_entry_id ? ` · Source identifier ${escapeHtml(entry.source_entry_id)}` : ""}</p>
        ${entry.definition ? (senses.length
          ? `<details class="word-study-depth-definition"><summary>Full source entry definition</summary><p>${escapeHtml(entry.definition)}</p></details>`
          : `<p>${escapeHtml(entry.definition)}</p>`) : ""}
        ${senses.length ? `<ol class="word-study-depth-senses">${senses.map((sense) => `<li data-sense-id="${escapeHtml(sense.id || "")}">${sense.sense_number ? `<strong>${escapeHtml(sense.sense_number)}</strong> ` : ""}${sense.label ? `<em>${escapeHtml(sense.label)}</em> ` : ""}<span>${escapeHtml(sense.definition || "")}</span></li>`).join("")}</ol>` : ""}
        ${entry.senses_truncated ? `<p class="word-study-order-note">Showing ${senses.length} of ${Number(entry.senses_total || senses.length)} senses from this source.</p>` : ""}
      </article>
    `;
  }).join("");
  const relationList = (items) => `<ul class="word-study-depth-relations">${items.map((item) => `<li data-relation-type="${escapeHtml(item.relation_type || "")}"><span${wordStudyLanguageAttributes(item.related_language || language)}>${escapeHtml(item.related_lemma || item.related_source_entry_id || "")}</span>${item.related_strongs_number ? ` <span class="lexicon-chip">${escapeHtml(item.related_strongs_number)}</span>` : ""}${item.related_source_entry_id ? ` <span class="word-study-order-note">Source index ${escapeHtml(item.related_source_entry_id)}</span>` : ""}</li>`).join("")}</ul>`;
  const relationGroups = [
    rootItems.length ? `<h4>Root links</h4>${relationList(rootItems)}` : "",
    relatedItems.length ? `<h4>Related lemmas</h4>${relationList(relatedItems)}` : "",
    otherItems.length ? `<h4>Other lexical relationships</h4>${relationList(otherItems)}` : "",
  ].filter(Boolean).join("");
  return `
    <section class="word-study-depth" data-depth-status="${escapeHtml(depth.status || "")}">
      <h3>Expanded lexical data</h3>
      <p class="word-study-order-note">${escapeHtml(depth.notice || "")}</p>
      <details class="word-study-depth-disclosure" data-depth-section="expanded-senses">
        <summary>Expanded lexical senses and definitions (${totalSenses} sense${totalSenses === 1 ? "" : "s"} · ${entries.length} source entr${entries.length === 1 ? "y" : "ies"})</summary>
        ${sourceBlocks}
      </details>
      <details class="word-study-depth-disclosure" data-depth-section="semantic-domains">
        <summary>Semantic domains ${domainItems.length ? `(${domainItems.length} recorded)` : "(not imported)"}</summary>
        <p class="word-study-order-note">${escapeHtml(semanticDomains.note || "")}</p>
        ${domainItems.length ? `<ul>${domainItems.map((item) => `<li><strong>${escapeHtml(item.domain_code || "")}</strong> ${escapeHtml(item.domain_label || "")} <span class="lexicon-chip">${escapeHtml(item.source || "")}</span></li>`).join("")}</ul>` : ""}
      </details>
      <details class="word-study-depth-disclosure" data-depth-section="relations">
        <summary>Root and related-word relationships (${Number(relations.total || relationItems.length)} recorded)</summary>
        <p class="word-study-order-note" data-root-guardrail>${escapeHtml(relations.note || "")}</p>
        ${relationGroups || `<p class="word-study-order-note">No source-recorded root or related-lemma links are available for this entry.</p>`}
      </details>
      ${sources.length ? `<details class="word-study-depth-disclosure" data-depth-section="depth-provenance">
        <summary>Expanded source attribution and licenses</summary>
        <ul>${sources.map((item) => { const p = item.provenance || {}; return `<li><strong>${escapeHtml(item.source_label || item.source || "Source")}</strong>: ${escapeHtml(p.attribution || "Attribution not recorded.")} · ${escapeHtml(p.license || "")}${p.revision ? ` · Pinned revision ${escapeHtml(p.revision)}` : ""}</li>`; }).join("")}</ul>
      </details>` : ""}
    </section>
  `;
}

function renderWordStudyComplete(study) {
  const language = String(study.language || "").toLowerCase();
  const languageLabel = wordStudyLanguageLabel(language);
  const wordAttrs = wordStudyLanguageAttributes(language);
  const facts = [
    ["Original Word", study.surface_form, wordAttrs],
    ["Lemma", study.lemma, wordAttrs],
    ["Transliteration", study.transliteration, ""],
    ["Language", languageLabel, ""],
    ["Strong's", study.strongs_number, ""],
    ["Morphology", wordStudyMorphologySummary(study), ""],
  ].filter(([, value]) => value);
  const range = Array.isArray(study.lexical_range)
    ? study.lexical_range.filter(Boolean).slice(0, 8)
    : [];
  const context = Array.isArray(study.contextual_information)
    ? study.contextual_information.filter(Boolean)
    : [];
  const sources = Array.isArray(study.sources)
    ? study.sources.filter(Boolean)
    : [];
  const entries = Array.isArray(study.lexical_entries)
    ? study.lexical_entries.filter(Boolean)
    : [];
  const primaryEntry = entries[0] || {};
  const entryDefinition = String(primaryEntry.definition || primaryEntry.glosses?.[0] || "").trim();
  const strongs = study.strongs_number || primaryEntry.strongs_number || "";
  const entryLanguage = primaryEntry.language || language;
  const entryId = primaryEntry.source_entry_id || primaryEntry.id || "";
  const studyReferenceParts = wordStudyReferenceParts(study.reference);
  const referenceAttrs = studyReferenceParts ? lexiconReferenceDataAttributes(studyReferenceParts) : "";
  const entryActions = strongs && entryLanguage
    ? `<div class="word-study-entry-actions">
        <button type="button" class="secondary" data-open-lexical-entry data-lexicon-language="${escapeHtml(entryLanguage)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-lexicon-entry-id="${escapeHtml(entryId)}"${referenceAttrs} data-testid="word-study-open-entry">Open lexical entry</button>
        <button type="button" class="secondary" data-open-lexicon-concordance data-lexicon-language="${escapeHtml(entryLanguage)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="word-study-open-concordance">View concordance</button>
      </div>`
    : "";
  return `
    <section class="word-study-reader">
      ${renderWordStudyTranslation(study)}
      <div class="word-study-facts">
        ${facts
          .map(
            ([label, value, attrs]) => `
          <div class="word-study-fact">
            <span>${escapeHtml(label)}</span>
            <strong${attrs || ""}>${escapeHtml(value)}</strong>
          </div>
        `,
          )
          .join("")}
      </div>
      ${entryActions}
      ${entryDefinition ? `<section class="word-study-definition"><h3>Source Definition</h3><p>${escapeHtml(entryDefinition)}</p></section>` : ""}
      ${renderWordStudyContextual(study.contextual_sense || (study.expanded_depth && study.expanded_depth.contextual_sense))}
      ${renderWordStudyGrammar(study)}
      ${renderWordStudyExpandedDepth(study)}
      ${range.length ? `<section class="word-study-range"><h3>General lexical range (Strong's glosses)</h3><ul>${range.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>` : ""}
      ${context.length ? `<section><h3>Study Notes</h3><ul>${context.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>` : ""}
      ${sources.length ? `<section><h3>Sources</h3><ul>${sources.map((source) => `<li>${escapeHtml(wordStudySourceLabel(source))}</li>`).join("")}</ul></section>` : ""}
    </section>
    ${renderWordStudyScholar(study)}
  `;
}

function wordStudyLanguageLabel(language) {
  const normalized = String(language || "").toLowerCase();
  if (normalized === "hebrew") return "Hebrew";
  if (normalized === "aramaic") return "Aramaic";
  if (normalized === "greek") return "Greek";
  return normalized ? normalized.charAt(0).toUpperCase() + normalized.slice(1) : "";
}

function wordStudyResolutionStatusLabel(word) {
  const status = String(word.resolution_status || "").toLowerCase();
  if (status === "resolved") return "Verified lexical identity";
  if (status === "prefix_or_particle") return "Prefix or particle — no Strong's entry";
  if (status === "source_gap") {
    const reason = word.resolution_reason ? ` (${String(word.resolution_reason).replaceAll("_", " ")})` : "";
    return `Source gap — unresolved${reason}`;
  }
  return status ? status.replaceAll("_", " ") : "Resolution status not recorded";
}

function wordStudyTokenMorphology(word) {
  const morphology = word.morphology && typeof word.morphology === "object" ? word.morphology : {};
  const keys = [
    "part_of_speech", "stem", "conjugation", "tense", "voice", "mood",
    "person", "gender", "number", "case", "state", "noun_type",
  ];
  const parts = keys
    .map((key) => morphology[key])
    .filter(Boolean)
    .map((value) => String(value).replaceAll("_", " "));
  const suffixes = Array.isArray(morphology.suffixes) ? morphology.suffixes : [];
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
  return combined.length ? combined.join(", ") : String(word.morphology_code || "");
}

function renderWordStudyAmbiguity(study) {
  const ambiguities = Array.isArray(study.ambiguities)
    ? study.ambiguities.filter(Boolean)
    : [];
  return `
    <section class="word-study-reader">
      ${renderWordStudyTranslation(study)}
      <h3>${escapeHtml(study.message || "Multiple possible original-language words found.")}</h3>
      <p class="word-study-order-note">Words are listed in the original text’s reading order. A translation may use a different order or several English words for one original-language word. Select a specific original-language token; PLAISIO does not infer a token from English word position.</p>
      <ol class="word-study-choice-list">
        ${ambiguities
          .map((word) => {
            const language = String(word.language || "");
            const morphology = wordStudyTokenMorphology(word);
            const statusLabel = wordStudyResolutionStatusLabel(word);
            const isSourceGap = String(word.resolution_status || "").toLowerCase() === "source_gap";
            const strongs = isSourceGap ? "" : String(word.strongs_number || "");
            const plainMorphology = word.morphology_explanation && word.morphology_explanation.plain_language
              ? String(word.morphology_explanation.plain_language).trim()
              : "";
            const tokenContext = word.contextual_sense || {};
            const tokenContextStatus = String(tokenContext.status || "");
            const hasContextualSense = tokenContextStatus === "attested" || tokenContextStatus === "multiple_attested";
            const tokenReference = word.book && word.chapter && word.verse
              ? `${word.book} ${word.chapter}:${word.verse}`
              : "";
            const meta = [
              tokenReference,
              word.transliteration ? `Transliteration: ${word.transliteration}` : "",
              word.lemma ? `Lemma: ${word.lemma}` : "",
              strongs ? `Strong's: ${strongs}` : "",
              word.position ? `Word position: ${word.position}` : "",
            ].filter(Boolean).join(" · ");
            const conciseDefinition = String(word.short_definition || word.gloss || "").trim();
            const clippedDefinition = conciseDefinition.length > 180
              ? `${conciseDefinition.slice(0, 177)}…`
              : conciseDefinition;
            const actions = strongs && language
              ? `<div class="word-study-token-actions">
                  <button type="button" class="secondary" data-open-lexical-entry data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}"${lexiconReferenceDataAttributes({book: word.book, chapter: word.chapter, verse: word.verse})} data-testid="word-study-token-open-entry">Open lexical entry</button>
                  <button type="button" class="secondary" data-open-lexicon-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="word-study-token-open-concordance">Concordance</button>
                </div>`
              : "";
            return `
          <li>
            <button type="button" class="word-study-choice" data-word-study-position="${escapeHtml(word.position || "")}" data-word-study-book="${escapeHtml(word.book || "")}" data-word-study-chapter="${escapeHtml(word.chapter || "")}" data-word-study-verse="${escapeHtml(word.verse || "")}" data-word-study-language="${escapeHtml(language)}" data-word-study-surface="${escapeHtml(word.surface_form || "")}" data-word-study-lemma="${escapeHtml(word.lemma || "")}" data-word-study-strongs="${escapeHtml(strongs)}" data-testid="word-study-token-choice">
              <strong class="word-study-source-word"${wordStudyLanguageAttributes(language)}>${escapeHtml(word.surface_form || word.lemma || "word")}</strong>
              ${meta ? `<span class="word-study-token-meta">${escapeHtml(meta)}</span>` : ""}
              ${morphology ? `<span class="word-study-token-morphology">${escapeHtml(morphology)}</span>` : ""}
              ${plainMorphology && plainMorphology !== morphology ? `<span class="word-study-token-morphology-plain">${escapeHtml(plainMorphology)}</span>` : ""}
              ${hasContextualSense ? `<span class="word-study-token-contextual" data-contextual-status="${escapeHtml(tokenContextStatus)}">${tokenContextStatus === "multiple_attested" ? "Multiple source-cited senses for this verse" : "Source-cited contextual sense available"}</span>` : ""}
              ${clippedDefinition ? `<span class="word-study-token-gloss">${escapeHtml(clippedDefinition)}</span>` : ""}
              <span class="word-study-token-status" data-resolution-status="${escapeHtml(word.resolution_status || "")}">${escapeHtml(statusLabel)}</span>
            </button>
            ${actions}
          </li>
        `;
          })
          .join("")}
      </ol>
    </section>
  `;
}

function renderWordStudyUnavailable(study) {
  const guardrails = Array.isArray(study.guardrails)
    ? study.guardrails.filter(Boolean)
    : [];
  return `
    <section class="word-study-reader">
      ${renderWordStudyTranslation(study)}
      <p class="empty">${escapeHtml(study.message || "No deterministic lexical data was found for this word study.")}</p>
    </section>
    <details class="word-study-scholar">
      <summary>Scholar View</summary>
      ${guardrails.length ? `<section><h3>Safeguards</h3><ul>${guardrails.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>` : ""}
    </details>
  `;
}

function renderWordStudyTranslation(study) {
  const text = String(study.translation_text || "").trim();
  if (!text) {
    return "";
  }
  const translation = String(study.translation_id || "selected").trim().toUpperCase();
  return `
    <section class="word-study-translation" aria-label="Selected translation text">
      <h3>Selected translation${translation ? ` (${escapeHtml(translation)})` : ""}</h3>
      <p>${escapeHtml(text)}</p>
    </section>
  `;
}

function wordStudyLanguageAttributes(language) {
  const normalized = String(language || "").toLowerCase();
  if (normalized === "hebrew" || normalized === "aramaic") {
    return ' lang="he" dir="rtl"';
  }
  if (normalized === "greek") {
    return ' lang="el" dir="ltr"';
  }
  return "";
}

function renderWordStudyScholar(study) {
  const morphologyRows = keyValueRows(study.morphology || {});
  const entries = Array.isArray(study.lexical_entries)
    ? study.lexical_entries.filter(Boolean)
    : [];
  const senses = entries.flatMap((entry) =>
    (entry.senses || []).map((sense) => ({...sense, entry})),
  );
  const occurrences = Array.isArray(study.representative_occurrences)
    ? study.representative_occurrences.filter(Boolean)
    : [];
  const sources = Array.isArray(study.sources)
    ? study.sources.filter(Boolean)
    : [];
  return `
    <details class="word-study-scholar">
      <summary>Scholar View</summary>
      ${morphologyRows.length ? `<section><h3>Full Morphology</h3>${renderKeyValueTable(morphologyRows)}</section>` : ""}
      ${study.morphology_explanation && study.morphology_explanation.source_explanation ? `<section><h3>Morphology Source Expansion</h3><p>${escapeHtml(study.morphology_explanation.source_explanation)}</p><p class="word-study-order-note">${escapeHtml([study.morphology_explanation.source, study.morphology_explanation.license, study.morphology_explanation.attribution, study.morphology_explanation.source_revision].filter(Boolean).join(" · "))}</p></section>` : ""}
      ${Array.isArray(study.guardrails) && study.guardrails.length ? `<section><h3>Safeguards</h3><ul>${study.guardrails.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>` : ""}
      ${senses.length ? `<section><h3>Lexical Senses</h3><ul>${senses.map((sense) => `<li>${escapeHtml(wordStudySenseLabel(sense))}</li>`).join("")}</ul></section>` : ""}
      ${entries.length ? `<section><h3>Source Identifiers</h3><ul>${entries.map((entry) => `<li>${escapeHtml([entry.source, entry.source_entry_id, entry.license].filter(Boolean).join(" - "))}</li>`).join("")}</ul></section>` : ""}
      ${occurrences.length ? `<section><h3>Occurrence List</h3><ul>${occurrences.map((word) => `<li>${escapeHtml(wordStudyOccurrenceLabel(word))}</li>`).join("")}</ul></section>` : ""}
      ${sources.length ? `<section><h3>Dataset Information</h3><ul>${sources.map((source) => `<li>${escapeHtml(wordStudyDatasetLabel(source))}</li>`).join("")}</ul></section>` : ""}
    </details>
  `;
}

function wordStudyMorphologySummary(study) {
  const morphology = study.morphology || {};
  const keys = [
    "part_of_speech",
    "stem",
    "conjugation",
    "tense",
    "voice",
    "mood",
    "person",
    "gender",
    "number",
    "case",
    "state",
  ];
  const parts = keys.map((key) => morphology[key]).filter(Boolean);
  return parts.length ? parts.join(", ") : study.morphology_code || "";
}

function keyValueRows(value) {
  return Object.entries(value || {})
    .filter(
      ([, item]) => item !== null && item !== undefined && String(item).trim(),
    )
    .map(([key, item]) => [key.replace(/_/g, " "), String(item)]);
}

function renderKeyValueTable(rows) {
  return `
    <dl class="word-study-key-values">
      ${rows
        .map(
          ([key, value]) => `
        <div>
          <dt>${escapeHtml(key)}</dt>
          <dd>${escapeHtml(value)}</dd>
        </div>
      `,
        )
        .join("")}
    </dl>
  `;
}

function wordStudySourceLabel(source) {
  return (
    [source.name, source.license].filter(Boolean).join(" - ") ||
    "Lexical source"
  );
}

function wordStudyDatasetLabel(source) {
  return [source.name, source.revision, source.license, source.attribution]
    .filter(Boolean)
    .join(" - ");
}

function wordStudySenseLabel(sense) {
  return [sense.gloss, sense.definition, sense.semantic_domain]
    .filter(Boolean)
    .join(" - ");
}

function wordStudyOccurrenceLabel(word) {
  const reference =
    word.reference ||
    [
      word.book,
      word.chapter && word.verse ? `${word.chapter}:${word.verse}` : "",
    ]
      .filter(Boolean)
      .join(" ");
  return [reference, word.surface_form, word.morphology_code]
    .filter(Boolean)
    .join(" - ");
}

function renderDeterministicSection(section) {
  const items = Array.isArray(section.items)
    ? section.items.filter(Boolean)
    : [];
  if (!items.length) {
    return "";
  }
  const cardSectionTitles = new Set(["themes", "people", "places", "cross references"]);
  const sectionTitle = String(section.title || "").trim().toLowerCase();
  const isCardSection = cardSectionTitles.has(sectionTitle);
  const sectionSlug = sectionTitle.replace(/\s+/g, "-");
  const sectionClass = isCardSection
    ? `deterministic-section deterministic-${sectionSlug}-section`
    : "deterministic-section";
  const listClass = isCardSection
    ? "deterministic-item-list deterministic-card-list"
    : "deterministic-item-list";
  return `
    <section class="${sectionClass}">
      <h3>${escapeHtml(section.title || "Section")}</h3>
      <ul class="${listClass}">${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
    </section>
  `;
}

function wireDeterministicStudyControls(answerPanel, result, studyAction) {
  wireWordStudyChoiceControls(answerPanel, studyAction);
  wireWordStudyBackControl(answerPanel);
  answerPanel
    .querySelector("[data-lexicon-show-search]")
    ?.addEventListener("click", () => {
      document.querySelector("[data-lexicon-workspace-root]")?.removeAttribute("hidden");
      const studyOutput = document.querySelector("[data-lexicon-study-output]");
      if (studyOutput) studyOutput.hidden = true;
      window.BHFLexiconWorkspace?.showWorkspace?.();
      window.BHFLexiconWorkspace?.focusSearch?.();
    });
  answerPanel
    .querySelectorAll("[data-open-lexical-entry]")
    .forEach((button) => {
      button.addEventListener("click", () => {
        void window.BHFStudyActions?.openLexicalEntry?.(
          button.dataset.lexiconLanguage || "",
          button.dataset.lexiconStrongs || "",
          button.dataset.lexiconEntryId || "",
          button.dataset.lexiconBook
            ? {
                book: button.dataset.lexiconBook,
                chapter: button.dataset.lexiconChapter || "",
                verse: button.dataset.lexiconVerse || "",
              }
            : null,
        );
      });
    });
  answerPanel
    .querySelectorAll("[data-open-lexicon-concordance]")
    .forEach((button) => {
      button.addEventListener("click", () => {
        void window.BHFStudyActions?.openLexicalConcordance?.(
          button.dataset.lexiconLanguage || "",
          button.dataset.lexiconStrongs || "",
        );
      });
    });
  answerPanel.querySelectorAll("[data-archaeology-media-image]").forEach((image) => {
    const markFailed = () => {
      image.hidden = true;
      image.parentElement?.classList.add("archaeology-media--failed");
    };
    if (image.complete && !image.naturalWidth) {
      markFailed();
      return;
    }
    image.addEventListener("error", markFailed, {once: true});
  });
  answerPanel.querySelectorAll("[data-archaeology-map]").forEach((button) => {
    button.addEventListener("click", () => {
      openMapPanel({
        ...studyAction,
        archaeologyId: button.dataset.archaeologyMap || "",
      });
    });
  });
  answerPanel
    .querySelector("[data-deterministic-save]")
    ?.addEventListener("click", async () => {
      await saveDeterministicStudy(result, studyAction);
    });
}

function wireWordStudyBackControl(answerPanel) {
  answerPanel
    ?.querySelector("[data-word-study-back]")
    ?.addEventListener("click", () => restorePreviousWordStudy(answerPanel));
}

function restorePreviousWordStudy(answerPanel) {
  const previous = wordStudyNavigationStack.pop();
  if (!previous || !answerPanel) {
    return;
  }
  applyStudyActionContext(previous.studyAction);
  latestDeterministicStudyResult = previous.result;
  answerPanel.innerHTML = renderDeterministicStudyResult(previous.result, {
    showWordStudyBack: wordStudyNavigationStack.length > 0,
  });
  wireDeterministicStudyControls(answerPanel, previous.result, previous.studyAction);
  addMobileAnswerCloseControl(answerPanel);
  revealAnswerPanel(answerPanel);
}

function wireWordStudyChoiceControls(answerPanel, studyAction) {
  answerPanel
    .querySelectorAll("[data-word-study-position]")
    .forEach((button) => {
      button.addEventListener("click", async () => {
        const wordPosition = Number(button.dataset.wordStudyPosition || "0");
        if (!wordPosition) {
          return;
        }
        if (latestDeterministicStudyResult) {
          wordStudyNavigationStack.push({
            result: latestDeterministicStudyResult,
            studyAction: {...studyAction},
          });
        }
        const selectedWord = {
          wordPosition,
          language: button.dataset.wordStudyLanguage || "",
          surfaceForm: button.dataset.wordStudySurface || "",
          lemma: button.dataset.wordStudyLemma || "",
          strongsNumber: button.dataset.wordStudyStrongs || "",
        };
        const tokenBook = button.dataset.wordStudyBook || studyAction.tokenBook || studyAction.book || "";
        const tokenChapter = Number(button.dataset.wordStudyChapter || studyAction.tokenChapter || studyAction.chapter || 0) || "";
        const tokenVerse = Number(button.dataset.wordStudyVerse || studyAction.tokenVerse || studyAction.verseStart || 0) || "";
        const nextAction = {
          ...studyAction,
          type: "word_study",
          ...selectedWord,
          selectedWord,
          tokenBook,
          tokenChapter,
          tokenVerse,
          originalLanguage: Boolean(tokenBook && tokenChapter && tokenVerse),
        };
        applyStudyActionContext(nextAction);
        await requestDeterministicStudyAction(nextAction, {fromWordStudyChoice: true});
      });
    });
}

function compactDeterministicResult(result) {
  return {
    action: result.action,
    status: result.status,
    source: result.source,
    title: result.title,
    sections: (result.sections || []).slice(0, 8).map((section) => ({
      title: section.title,
      items: (section.items || []).slice(0, 6),
      source: section.source || "deterministic",
    })),
    references: (result.references || []).slice(0, 12),
    confidence: result.confidence,
    metadata: {
      reference: result.metadata?.reference,
      object_ids: (result.metadata?.object_ids || []).slice(0, 12),
      word_study_prompt_context:
        result.metadata?.word_study_prompt_context || "",
    },
  };
}

async function saveDeterministicStudy(result, studyAction) {
  const notesField = document.querySelector("#answer-panel [data-personal-notes]");
  const payload = {
    title: result.title || studyActionLabel(result.action || studyAction.type),
    book: studyAction.book,
    chapter: studyAction.chapter,
    start_verse: studyAction.verseStart,
    end_verse: studyAction.verseEnd,
    selected_text: studyAction.selectedText || "",
    study_type: result.action || studyAction.type,
    question: result.title || "",
    answer: deterministicStudyMarkdown(result),
    personal_notes: notesField?.value || "",
    canonical_object_ids: result.metadata?.object_ids || [],
  };
  await requestJson(
    "/api/saved-studies",
    {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    },
    "Could not save deterministic study.",
  );
  await loadSavedStudies(currentChapter?.book, currentChapter?.chapter);
}

function deterministicStudyMarkdown(result) {
  if (result.presentation && result.evidence_packet) {
    return contextPresentationMarkdown(result);
  }
  const lines = [`# ${result.title || "Study Result"}`, ""];
  (result.sections || []).forEach((section) => {
    lines.push(`## ${section.title || "Section"}`);
    (section.items || []).forEach((item) => lines.push(`- ${item}`));
    lines.push("");
  });
  if ((result.references || []).length) {
    lines.push("## References");
    result.references.forEach((ref) => lines.push(`- ${ref}`));
  }
  return lines.join("\n").trim();
}

function contextPresentationMarkdown(result) {
  const presentation = result.presentation || {};
  const lines = [`# ${result.title || "Context"}`, ""];
  if (presentation.summary) {
    lines.push(String(presentation.summary), "");
  }
  const facts = Array.isArray(presentation.key_facts) ? presentation.key_facts : [];
  if (facts.length) {
    lines.push("## What Stands Out");
    facts.forEach((fact) => {
      if (!fact?.fact) {
        return;
      }
      const why = fact.why_it_matters ? ` — ${fact.why_it_matters}` : "";
      lines.push(`- ${fact.fact}${why}`);
    });
    lines.push("");
  }
  if (presentation.important_caution) {
    lines.push("## Important Caution", String(presentation.important_caution), "");
  }
  const connections = Array.isArray(presentation.later_biblical_connections)
    ? presentation.later_biblical_connections
    : [];
  if (connections.length) {
    lines.push("## Connections Elsewhere in the Bible");
    connections.forEach((connection) => {
      if (connection?.connection) {
        lines.push(`- ${connection.connection}${connection.reference ? ` (${connection.reference})` : ""}`);
      }
    });
  }
  return lines.join("\n").trim();
}

function studyActionLabel(action) {
  return String(action || "study action").replace(/_/g, " ");
}

function clearDocumentSelection() {
  const selection = window.getSelection();
  if (selection) {
    selection.removeAllRanges();
  }
}

function updateSelectionFromDocument() {
  const context = selectionContextFromDocument();
  if (!context) {
    return;
  }
  applySelectionContext(context);
}

function applySelectionContext(context) {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  if (!reader || !context) {
    return;
  }

  const selectedVerses = selectedVerseNumbers(context);
  currentSelection = {
    ...context,
    selectedVerses,
    startVerse: selectedVerses[0] || Number(context.startVerse),
    endVerse: selectedVerses[selectedVerses.length - 1] || Number(context.endVerse || context.startVerse),
    isSelection: selectedVerses.length > 1,
    textSelection: Boolean(context.textSelection),
  };
  window.BHFStudySelection?.setSelection?.({
    book: currentSelection.book,
    chapter: currentSelection.chapter,
    startVerse: currentSelection.startVerse,
    endVerse: currentSelection.endVerse,
    selectedVerses: currentSelection.selectedVerses,
    selectedText: currentSelection.text,
    translation: currentChapter?.translation?.id || selectedTranslationId(),
    selectedWord: currentSelection.selectedWord || null,
    textSelection: Boolean(currentSelection.textSelection),
  }, "reader-selection");
  const tab = activeReaderTab();
  if (tab) {
    tab.selection = {...currentSelection};
  }
  rememberReaderLocation(Number(context.startVerse));

  reader.querySelectorAll("[data-verse]").forEach((verse) => {
    const verseNumber = Number(verse.dataset.verse || "0");
    const selected = selectedVerses.includes(verseNumber);

    verse.classList.toggle("selected", selected);
    if (selected) {
      verse.dataset.selected = "true";
    } else {
      delete verse.dataset.selected;
    }

    const verseButton = verse.querySelector("[data-verse-select]");
    if (verseButton) {
      verseButton.setAttribute("aria-pressed", String(selected));
      verseButton.setAttribute(
        "aria-label",
        selected
          ? `Deselect ${currentChapter.book} ${currentChapter.chapter}:${verseNumber}`
          : `Select ${currentChapter.book} ${currentChapter.chapter}:${verseNumber}`,
      );
    }
  });

  syncAskFields();
  if (window.BHFCommentary && typeof window.BHFCommentary.focusSelection === "function") {
    window.BHFCommentary.focusSelection(currentSelection);
  }
}

function clearReaderSelection() {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");

  if (reader) {
    reader.querySelectorAll("[data-verse]").forEach((verse) => {
      verse.classList.remove("selected");
      delete verse.dataset.selected;

      const verseNumber = Number(verse.dataset.verse || "0");
      const verseButton = verse.querySelector("[data-verse-select]");

      if (verseButton) {
        verseButton.setAttribute("aria-pressed", "false");

        if (currentChapter) {
          verseButton.setAttribute(
            "aria-label",
            `Select ${currentChapter.book} ${currentChapter.chapter}:${verseNumber}`,
          );
        }
      }
    });
  }

  currentSelection = null;
  window.BHFStudySelection?.clearSelection?.("reader-selection-clear");
  const tab = activeReaderTab();
  if (tab) {
    tab.selection = null;
    persistReaderTabs();
  }
  syncAskFields();
  if (window.BHFCommentary && typeof window.BHFCommentary.clearSelection === "function") {
    window.BHFCommentary.clearSelection();
  }
}

function highlightsForContext(context) {
  if (!context || !currentHighlights.length) {
    return [];
  }
  const startVerse = Number(context.startVerse || context.verseStart || 0);
  const endVerse = Number(context.endVerse || context.verseEnd || startVerse);
  if (!startVerse || !endVerse) {
    return [];
  }
  return currentHighlights.filter((highlight) =>
    rangesOverlap(
      startVerse,
      endVerse,
      Number(highlight.start_verse),
      Number(highlight.end_verse || highlight.start_verse),
    ),
  );
}

function isContextHighlighted(context) {
  return highlightsForContext(context).length > 0;
}

function notesForVerse(verseNumber) {
  return currentNotes.filter((note) =>
    highlightContainsVerse(note, verseNumber),
  );
}

function highlightsForVerse(verseNumber) {
  return currentHighlights.filter((highlight) =>
    highlightContainsVerse(highlight, verseNumber),
  );
}

function highlightContainsVerse(record, verseNumber) {
  const startVerse = Number(record.start_verse || record.verseStart || 0);
  const endVerse = Number(record.end_verse || record.verseEnd || startVerse);
  return Boolean(
    startVerse &&
    endVerse &&
    startVerse <= verseNumber &&
    verseNumber <= endVerse,
  );
}

function rangesOverlap(startA, endA, startB, endB) {
  return startA <= endB && startB <= endA;
}

function applyVerseStateIndicatorsToReader() {
  const reader = activeReaderPane() || document.querySelector("#chapter-reader");
  if (!reader) {
    return;
  }
  reader.querySelectorAll("[data-verse]").forEach((verse) => {
    const verseNumber = Number(verse.dataset.verse);
    const indicatorContainer = verse.querySelector("[data-verse-indicators]");
    if (!indicatorContainer) {
      return;
    }
    const notes = notesForVerse(verseNumber);
    const highlights = highlightsForVerse(verseNumber);
    const highlightColors = Array.from(
      new Set(
        highlights
          .map((highlight) => String(highlight.color || "").trim())
          .filter(Boolean),
      ),
    );

    verse.classList.toggle("has-notes", notes.length > 0);
    verse.classList.toggle("has-highlights", highlightColors.length > 0);
    indicatorContainer.innerHTML = "";
    const indicatorLabels = [];

    if (notes.length > 0) {
      const noteIndicator = document.createElement("span");
      noteIndicator.className = "verse-state-indicator verse-state-note";
      noteIndicator.title =
        notes.length === 1 ? "Has note" : `Has ${notes.length} notes`;
      noteIndicator.textContent = "N";
      noteIndicator.setAttribute("aria-hidden", "true");
      indicatorLabels.push(
        notes.length === 1 ? "Has note" : `Has ${notes.length} notes`,
      );
      indicatorContainer.appendChild(noteIndicator);
    }

    highlightColors.forEach((color) => {
      const highlightIndicator = document.createElement("span");
      highlightIndicator.className = `verse-state-indicator verse-state-highlight highlight-${color}`;
      highlightIndicator.dataset.highlightColor = color;
      highlightIndicator.title = `${color} highlight`;
      highlightIndicator.setAttribute("aria-hidden", "true");
      indicatorLabels.push(`${color} highlight`);
      indicatorContainer.appendChild(highlightIndicator);
    });
    if (indicatorLabels.length > 0) {
      indicatorContainer.setAttribute("role", "img");
      indicatorContainer.setAttribute("aria-label", indicatorLabels.join(", "));
    } else {
      indicatorContainer.removeAttribute("role");
      indicatorContainer.removeAttribute("aria-label");
    }
  });
}

function syncAskFields() {
  if (!currentChapter) {
    return;
  }
  const studySelection = window.BHFStudySelection?.getState?.() || {
    book: currentChapter.book,
    chapter: currentChapter.chapter,
    startVerse: currentSelection?.startVerse || null,
    endVerse: currentSelection?.endVerse || null,
    selectedVerses: currentSelection?.selectedVerses || [],
    selectedText: currentSelection?.text || "",
    translation: selectedTranslationId(),
    hasPassageSelection: Boolean(currentSelection),
  };
  setFormValue("reader_book", studySelection.book || currentChapter.book);
  setFormValue("reader_chapter", studySelection.chapter || currentChapter.chapter);
  setFormValue(
    "reader_start_verse",
    studySelection.hasPassageSelection ? studySelection.startVerse : "",
  );
  setFormValue(
    "reader_end_verse",
    studySelection.hasPassageSelection ? studySelection.endVerse : "",
  );
  setFormValue(
    "reader_selected_verses",
    studySelection.hasPassageSelection ? JSON.stringify(studySelection.selectedVerses || []) : "",
  );
  setFormValue(
    "reader_selected_text",
    studySelection.hasPassageSelection ? studySelection.selectedText : "",
  );
  setFormValue(
    "reader_selected_word",
    studySelection.selectedWord ? JSON.stringify(studySelection.selectedWord) : "",
  );
  setFormValue("reader_translation", studySelection.translation || selectedTranslationId());

  const summary = document.querySelector("#selection-summary");
  const addNoteButton = document.querySelector("[data-add-note]");
  if (isGeneralQuestionScope()) {
    if (summary) {
      summary.textContent = "Search across Scripture and the research collections. Your question is not limited to the selected passage.";
    }
    if (addNoteButton) {
      addNoteButton.disabled = false;
    }
  } else if (studySelection.hasPassageSelection) {
    const reference = studySelection.reference || formatReference(
      studySelection.book,
      studySelection.chapter,
      studySelection.startVerse,
      studySelection.endVerse,
    );
    const translationLabel = translationSelectOptionLabel(
      selectedTranslationId(),
      installedTranslationIds(),
    );
    if (summary) {
      summary.textContent = `Selected ${translationLabel} ${reference}`;
    }
    if (addNoteButton) {
      addNoteButton.disabled = false;
    }
  } else {
    if (summary) {
      summary.textContent = "";
    }
    if (addNoteButton) {
      addNoteButton.disabled = false;
    }
  }
  if (noteContext) {
    refreshNoteReferenceActions();
  }
  if (notesView === "passage") {
    renderNotes(notesForCurrentPassage());
  }
}

function updateChapterNavigationState() {
  const bookSelect = document.querySelector("[data-reader-book]");
  const chapterSelect = document.querySelector("[data-reader-chapter]");
  const nextButtons = document.querySelectorAll("[data-next-chapter]");
  const prevButtons = document.querySelectorAll("[data-prev-chapter]");
  if (
    !bookSelect ||
    !chapterSelect ||
    (nextButtons.length === 0 && prevButtons.length === 0)
  ) {
    return;
  }
  const selectedBook = bookSelect.selectedOptions[0] || bookSelect.options[0];
  const chapterCount = Number(
    selectedBook?.dataset.chapters || chapterSelect.options.length || 0,
  );
  const currentChapterNumber = Number(chapterSelect.value || "0");
  const available = Boolean(
    chapterCount && currentChapterNumber && currentChapterNumber < chapterCount,
  );
  const canGoBack = Boolean(currentChapterNumber && currentChapterNumber > 1);
  nextButtons.forEach((button) => {
    button.disabled = !available;
    button.setAttribute(
      "aria-label",
      available
        ? `Go to chapter ${currentChapterNumber + 1}`
        : "No next chapter available",
    );
    button.title = available ? "Next chapter" : "No next chapter available";
  });
  prevButtons.forEach((button) => {
    button.disabled = !canGoBack;
    button.setAttribute(
      "aria-label",
      canGoBack
        ? `Go to chapter ${currentChapterNumber - 1}`
        : "No previous chapter available",
    );
    button.title = canGoBack
      ? "Previous chapter"
      : "No previous chapter available";
  });
}

function setFormValue(name, value) {
  const input = document.querySelector(`.ask-form [name="${name}"]`);
  if (input) {
    input.value = value;
  }
}

function isGeneralQuestionScope() {
  return false;
}

function setMapContextValue(context) {
  const input = document.querySelector(`.ask-form [name="map_context"]`);
  if (!input) {
    return;
  }
  input.value = context ? JSON.stringify(context) : "";
}

function buildReaderMapContext(studyAction) {
  const passageReference = `${studyAction.book} ${studyAction.chapter}:${studyAction.verseStart}-${studyAction.verseEnd}`;
  return {
    passage_reference: passageReference,
    book: studyAction.book,
    chapter: studyAction.chapter,
    verse_start: studyAction.verseStart,
    verse_end: studyAction.verseEnd,
    selected_text: studyAction.selectedText || "",
    source_translation:
      studyAction.sourceTranslation ||
      translationSelectOptionLabel(
        selectedTranslationId(),
        installedTranslationIds(),
      ),
    note: "Structured map context from the reader selection. A more specific place will be supplied after the map resolves curated data.",
  };
}

function openMapPanel(context) {
  activateAppSection("explore");
  activateWorkspaceTab("maps");
  if (isCompactViewport()) {
    setWorkspaceDrawerOpen(true);
  }
  const panel = document.querySelector("#map-panel");
  if (panel) {
    panel.hidden = false;
  }
  syncMapWorkspaceEmptyState();
  if (window.BHFMaps && typeof window.BHFMaps.openMapPanel === "function") {
    const hasPassageContext = Boolean(
      context && (context.book || context.chapter),
    );
    window.BHFMaps.openMapPanel(hasPassageContext ? context : {mode: "browse"});
    return;
  }
  const hasPassageContext = Boolean(
    context && (context.book || context.chapter),
  );
  window.BHFPendingMapPanelContext = hasPassageContext
    ? context
    : {mode: "browse"};
}
