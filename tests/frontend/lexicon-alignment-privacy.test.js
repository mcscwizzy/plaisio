const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const engineSource = fs.readFileSync(
  path.join(__dirname, "..", "..", "bhf_web", "static", "lexicon-alignment.js"),
  "utf8",
);
const htmxSource = fs.readFileSync(
  path.join(__dirname, "..", "..", "bhf_web", "static", "htmx-lite.js"),
  "utf8",
);
const routerSource = fs.readFileSync(
  path.join(__dirname, "..", "..", "bhf_web", "static", "resource-router.js"),
  "utf8",
);
const fixture = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "fixtures", "lexicon_lx4_alignment.json"), "utf8"),
);
const engine = require("../../bhf_web/static/lexicon-alignment.js");

const SENTINEL_TEXT = "PRIVATE_SENTINEL_LX4_TRANSLATION_TEXT_9f4c";
const SENTINEL_WORD = "PRIVATE_SENTINEL_LX4_SELECTED_WORD_7b2d";

function functionBody(source, startMarker, endMarker) {
  const start = source.indexOf(startMarker);
  assert.ok(start >= 0, `missing marker ${startMarker}`);
  const end = source.indexOf(endMarker, start + startMarker.length);
  assert.ok(end > start, `missing end marker ${endMarker}`);
  return source.slice(start, end);
}

test("alignment engine is pure client-side and performs no network or storage I/O", () => {
  for (const forbidden of ["fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "indexedDB", "localStorage"]) {
    assert.equal(engineSource.includes(forbidden), false, `engine must not use ${forbidden}`);
  }
  const sentinelTranslation = `In the beginning ${SENTINEL_TEXT} God created the heaven and the earth.`;
  const entry = fixture.cases["Genesis 1:1"];
  const result = engine.candidateTokensForSelection({
    tokens: entry.payload.tokens,
    translationText: sentinelTranslation,
    selectionText: "created",
  });
  assert.equal(result.candidates[0].strongs_number, "H1254");
  // Client-side matching may read local translation text in browser memory, but
  // it never builds a server request from it.
  assert.equal(engineSource.includes("selected_text"), false);
  assert.equal(engineSource.includes("translation_text"), false);
});

function bodyUntilNextFunction(source, startMarker) {
  const start = source.indexOf(startMarker);
  assert.ok(start >= 0, `missing marker ${startMarker}`);
  const rest = source.slice(start + startMarker.length);
  const next = rest.search(/\n(?:async )?function /);
  assert.ok(next > 0, `missing next function after ${startMarker}`);
  return source.slice(start, start + startMarker.length + next);
}

test("reader alignment fetch uses only reference parameters and never posts selected words", () => {
  const alignmentBody = bodyUntilNextFunction(
    htmxSource,
    "async function requestAlignedWordStudy",
  );
  assert.match(
    alignmentBody,
    /\/api\/lexicon\/verse-tokens\?book=\$\{encodeURIComponent\(book\)\}&chapter=\$\{encodeURIComponent\(chapter\)\}&verse=\$\{encodeURIComponent\(verseNumber\)\}/,
  );
  assert.equal(alignmentBody.includes("/api/study/actions"), false);
  const tokenUrlLine = alignmentBody
    .split("\n")
    .find((line) => line.includes("/api/lexicon/verse-tokens?"));
  for (const forbidden of ["selectedText", "selectedWord", "translationText", SENTINEL_WORD, SENTINEL_TEXT]) {
    assert.equal(tokenUrlLine.includes(forbidden), false, `token URL must not include ${forbidden}`);
  }
  assert.match(alignmentBody, /method: "GET"/);
  assert.match(alignmentBody, /candidateTokensForSelection/);
  // Text selection is detected explicitly and preserves verse-click behavior.
  assert.match(htmxSource, /textSelection: true/);
  assert.match(htmxSource, /shouldUseClientWordAlignment\(studyAction, options\)/);
});

test("LX7 interlinear fetches tokens by reference only and keeps translation text local", () => {
  const tokenBody = bodyUntilNextFunction(
    htmxSource,
    "async function loadInterlinearVerseTokens",
  );
  assert.match(
    tokenBody,
    /\/api\/lexicon\/verse-tokens\?book=\$\{encodeURIComponent\(book\)\}&chapter=\$\{encodeURIComponent\(chapter\)\}&verse=\$\{encodeURIComponent\(verse\)\}/,
  );
  assert.equal(tokenBody.includes("selectedText"), false);
  assert.equal(tokenBody.includes("selectedWord"), false);
  assert.equal(tokenBody.includes("translationText"), false);
  assert.match(tokenBody, /method: "GET"/);

  const detailActionBody = functionBody(
    htmxSource,
    "function interlinearDetailAction",
    "function applyHydratedInterlinearDetail",
  );
  assert.match(detailActionBody, /type: "word_study"/);
  assert.match(detailActionBody, /selectedText: ""/);
  assert.match(detailActionBody, /originalLanguage: true/);
  assert.equal(detailActionBody.includes("translationText"), false);
  // Device-local translation stripping remains applied to the lazy detail request.
  const hydrateBody = functionBody(
    htmxSource,
    "function hydrateInterlinearDetail",
    "function selectInterlinearToken",
  );
  assert.match(hydrateBody, /deterministicStudyPayload\(action\)/);
  assert.equal(hydrateBody.includes("translationText"), false);
  assert.equal(htmxSource.includes("Your selected translation text stays on this device and is not sent to the server."), true);
});

test("translation comparison performs matching in the browser and sends only references to token API", () => {
  const comparisonBody = functionBody(
    routerSource,
    "async function renderTranslationComparison",
    "async function renderArchaeologyForPassage",
  );
  assert.match(
    comparisonBody,
    /\/api\/lexicon\/verse-tokens\?book=\$\{encodeURIComponent\(selection\.book\)\}&chapter=\$\{encodeURIComponent\(Number\(selection\.chapter\)\)\}&verse=\$\{encodeURIComponent\(verseNumber\)\}/,
  );
  assert.match(comparisonBody, /window\.BHFLexiconAlignment\.alignVerse/);
  assert.equal(comparisonBody.includes("selectedText"), false);
  assert.equal(comparisonBody.includes("selectedWord"), false);
  const tokenUrlLine = comparisonBody
    .split("\n")
    .find((line) => line.includes("/api/lexicon/verse-tokens?"));
  for (const forbidden of ["selectedText", "selectedWord", SENTINEL_WORD, SENTINEL_TEXT, "translationText"]) {
    assert.equal(tokenUrlLine.includes(forbidden), false, `comparison token URL must not include ${forbidden}`);
  }
  // Comparison explicitly labels uncertainty, missing, multiword, and reordered states.
  assert.match(comparisonBody, /STATE_LABELS/);
  assert.match(comparisonBody, /unknown_match/);
  assert.match(comparisonBody, /versificationAssumptionForTranslation/);
  assert.match(comparisonBody, /comparisonVersificationAssumption/);
  assert.match(comparisonBody, /No English word matched this token/);
  assert.match(comparisonBody, /omission is not verified/);
  assert.match(comparisonBody, /Verified omission/);
  assert.match(comparisonBody, /unknown match; not verified supplied/);
  assert.match(comparisonBody, /Multiword rendering/);
  assert.match(comparisonBody, /Reordered rendering/);
});

test("device-local deterministic study payload stripping remains present for privacy compatibility", () => {
  const payloadBody = functionBody(
    htmxSource,
    "function deterministicStudyPayload",
    "function shouldAutoOrganizeContext",
  );
  assert.match(payloadBody, /isDeviceLocalTranslation/);
  assert.match(payloadBody, /selected_text: deviceLocalSource \? ""/);
  assert.match(payloadBody, /surface_form: studyAction\.surfaceForm && !deviceLocalSource/);
  assert.match(payloadBody, /lemma: deviceLocalSource \? ""/);
  assert.match(payloadBody, /query: deviceLocalSource/);
  assert.ok(SENTINEL_TEXT.length > 10 && SENTINEL_WORD.length > 10);
});


test("reader alignment renders imported-translation versification assumptions and keeps unknown matches separate", () => {
  const renderBody = functionBody(
    htmxSource,
    "function renderAlignmentCandidates",
    "function renderAlignmentConfirmation",
  );
  assert.match(renderBody, /alignmentTranslationContext/);
  assert.match(renderBody, /renderAlignmentVersificationAssumption/);
  const assumptionBody = functionBody(
    htmxSource,
    "function renderAlignmentVersificationAssumption",
    "function renderAlignmentCandidates",
  );
  assert.match(assumptionBody, /versificationAssumptionForTranslation/);
  assert.match(assumptionBody, /data-alignment-versification-assumption/);
  assert.match(renderBody, /data-alignment-unknown-tokens/);
  assert.match(renderBody, /data-alignment-unknown-words/);
  assert.match(renderBody, /not treat them as verified omissions/);
  assert.match(renderBody, /not treat them as verified supplied words/);
  const requestBody = functionBody(
    htmxSource,
    "async function requestAlignedWordStudy",
    "async function requestDeterministicStudyAction",
  );
  assert.match(requestBody, /translationEntry,/);
  assert.match(requestBody, /reference: payload.reference/);
  // The token request still carries only reference parameters after the merge.
  assert.match(
    requestBody,
    /\/api\/lexicon\/verse-tokens\?book=\$\{encodeURIComponent\(book\)\}&chapter=\$\{encodeURIComponent\(chapter\)\}&verse=\$\{encodeURIComponent\(verseNumber\)\}/,
  );
});
