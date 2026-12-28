const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const engine = require("../../bhf_web/static/lexicon-alignment.js");
const interlinear = require("../../bhf_web/static/lexicon-interlinear.js");
const fixture = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "fixtures", "lexicon_lx4_alignment.json"), "utf8"),
);

function realModel(reference, translation = "kjv") {
  const entry = fixture.cases[reference];
  const translationText = entry.translations[translation] || "";
  const alignment = engine.alignVerse({
    tokens: entry.payload.tokens,
    translationText,
    reference,
  });
  return interlinear.buildVerseModel({
    payload: entry.payload,
    alignment,
    translationText,
    reference,
    translationId: translation,
    book: entry.payload.book,
    chapter: entry.payload.chapter,
    verse: entry.payload.verse,
  });
}

function syntheticModel(name) {
  const item = fixture.synthetic[name];
  const alignment = engine.alignVerse({
    tokens: item.tokens,
    translationText: item.translationText,
    reference: "Synthetic 1:1",
  });
  return interlinear.buildVerseModel({
    payload: {reference: "Synthetic 1:1", tokens: item.tokens, versification: {status: "mapped", can_align: true}},
    alignment,
    translationText: item.translationText,
    reference: "Synthetic 1:1",
    translationId: "synthetic",
  });
}

function stripHiddenAndTags(html) {
  return html
    .replace(/<span class="visually-hidden[\s\S]*?<\/span>/g, "")
    .replace(/<[^>]+>/g, "")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, "\"")
    .replace(/&#39;/g, "'");
}

function visibleTranslationText(html) {
  const pattern = /<span class="interlinear-text-gap">([^<]*)<\/span>|<button type="button" class="interlinear-word[\s\S]*?data-testid="word-study-english-word"[\s\S]*?>([\s\S]*?)<\/button>/g;
  const parts = [];
  let match;
  while ((match = pattern.exec(html))) {
    parts.push(match[1] != null ? match[1] : match[2]);
  }
  return stripHiddenAndTags(parts.join(""));
}

test("LX7 interlinear module is pure, escapes markup, and never performs I/O", () => {
  assert.match(interlinear.INTERLINEAR_VERSION, /^lx7-/);
  const source = fs.readFileSync(
    path.join(__dirname, "..", "..", "bhf_web", "static", "lexicon-interlinear.js"),
    "utf8",
  );
  assert.equal(/\bfetch\s*\(/.test(source), false);
  assert.equal(/localStorage|sessionStorage|indexedDB/.test(source), false);
  assert.equal(/document\.|window\./.test(source), false);
  assert.equal(interlinear.escapeHtml("<script>\"'&"), "&lt;script&gt;&quot;&#39;&amp;");
});

test("LX7 language metadata separates Greek, Hebrew, and Aramaic direction and attributes", () => {
  assert.equal(interlinear.orientationForLanguage("hebrew"), "rtl");
  assert.equal(interlinear.orientationForLanguage("aramaic"), "rtl");
  assert.equal(interlinear.orientationForLanguage("greek"), "ltr");
  assert.equal(interlinear.languageAttributes("hebrew"), ' lang="he" dir="rtl"');
  assert.equal(interlinear.languageAttributes("aramaic"), ' lang="he" dir="rtl"');
  assert.equal(interlinear.languageAttributes("greek"), ' lang="el" dir="ltr"');
  assert.equal(interlinear.resolutionStatusLabel({resolution_status: "prefix_or_particle"}), "Prefix or particle — no Strong's entry");
  assert.equal(interlinear.resolutionStatusLabel({resolution_status: "source_gap", resolution_reason: "no_source_token"}), "Source gap — unresolved (no source token)");
  assert.equal(interlinear.strongsForToken({resolution_status: "source_gap", strongs_number: "G9999"}), "");
});

test("John 1:1 keeps three distinct logos identities and candidate lookup across repeated words", () => {
  const model = realModel("John 1:1");
  assert.equal(model.entries.length, 17);
  const logos = model.entries.filter((entry) => entry.token.strongs_number === "G3056");
  assert.equal(logos.length, 3);
  assert.deepEqual(logos.map((entry) => interlinear.tokenPosition(entry.token)), [5, 8, 17]);
  const identities = new Set(logos.map((entry) => entry.identity));
  assert.equal(identities.size, 3);
  assert.equal(logos.every((entry) => entry.identity.startsWith("John 1:1|")), true);

  const candidates = interlinear.candidateTokensForSpan(model, 5, 5);
  assert.equal(candidates.length, 3);
  assert.deepEqual(
    new Set(candidates.map((candidate) => candidate.entry.identity)),
    identities,
  );

  const reordered = model.entries.find((entry) => entry.token.position === 17);
  assert.equal(reordered.bestMatch.reordered, true);
  assert.equal(reordered.bestMatch.matched_text, "Word");
});

test("John 1:1 translation order preserves the displayed wording, punctuation, and spacing", () => {
  const model = realModel("John 1:1");
  const html = interlinear.renderInterlinear({verses: [model], order: "translation"});
  assert.equal(html.includes('data-order-direction="rtl"'), false);
  assert.equal(html.includes('data-interlinear-flow="translation" lang="en" dir="ltr"'), true);
  assert.equal(visibleTranslationText(html), fixture.cases["John 1:1"].translations.kjv);
  assert.equal(html.includes('data-reordered="true"'), true);
});

test("Original-language order follows canonical token order and direction without changing identities", () => {
  const greek = realModel("John 1:1");
  const greekHtml = interlinear.renderInterlinear({verses: [greek], order: "original"});
  assert.equal(greekHtml.includes('data-interlinear-flow="original" data-order-direction="ltr" lang="el" dir="ltr"'), true);
  const identityPattern = /data-token-identity="([^"]+)" data-word-position="([^"]+)"/g;
  const originalPositions = [...greekHtml.matchAll(identityPattern)].map((match) => Number(match[2]));
  assert.deepEqual(originalPositions, greek.tokens.map((token) => Number(token.position)));
  assert.deepEqual(new Set([...greekHtml.matchAll(identityPattern)].map((match) => match[1])), new Set(greek.entries.map((entry) => entry.identity)));
  assert.equal(greekHtml.includes("Reordered (heuristic)"), true);

  const hebrew = realModel("Daniel 2:4");
  assert.equal(hebrew.direction, "rtl");
  const hebrewHtml = interlinear.renderInterlinear({verses: [hebrew], order: "original"});
  assert.equal(hebrewHtml.includes('data-interlinear-flow="original" data-order-direction="rtl" lang="he" dir="rtl"'), true);
  assert.equal(hebrewHtml.includes('class="interlinear-original-rendering" lang="en" dir="ltr"'), true);
  const hebrewFlowHtml = hebrewHtml.split('data-interlinear-unmatched="true"')[0];
  const hebrewPositions = [...hebrewFlowHtml.matchAll(identityPattern)].map((match) => Number(match[2]));
  assert.deepEqual(hebrewPositions, hebrew.tokens.map((token) => Number(token.position)));
});

test("Genesis 1:1 retains Hebrew prefixes, articles, and unmatched particles explicitly", () => {
  const model = realModel("Genesis 1:1");
  const html = interlinear.renderInterlinear({verses: [model], order: "translation"});
  assert.equal(model.entries.length, 7);
  // The direct-object particle H853 has no supported association and stays visible.
  const unmatched = model.translation.unmatched.map((entry) => entry.token.strongs_number);
  assert.equal(unmatched.includes("H853"), true);
  assert.equal(html.includes('data-interlinear-unmatched="true"'), true);
  assert.equal(html.includes('data-alignment-state="unknown_match"'), true);
  // Prefixed forms and definite articles are not stripped from the display.
  for (const surface of ["בְּ/רֵאשִׁ֖ית", "הַ/שָּׁמַ֖יִם", "וְ/אֵ֥ת", "הָ/אָֽרֶץ"]) {
    assert.equal(html.includes(interlinear.escapeHtml(surface)), true, surface);
  }
  const withoutMeta = stripHiddenAndTags(html.replace(/<button[\s\S]*?<\/button>/g, ""));
  assert.equal(withoutMeta.includes("remain available for study and are not discarded"), true);
});

test("Daniel 2:4 aligns Aramaic tokens without forcing them into English positions", () => {
  const model = realModel("Daniel 2:4");
  const html = interlinear.renderInterlinear({verses: [model], order: "translation"});
  assert.equal(html.includes('lang="en" dir="ltr"'), true);
  const aramaicTokens = model.entries.filter((entry) => entry.language === "aramaic");
  assert.equal(aramaicTokens.length > 0, true);
  assert.equal(html.includes('class="interlinear-token-form" lang="he" dir="rtl"'), true);
  assert.equal(html.includes("Unmatched original-language tokens"), model.translation.unmatched.length > 0);
});

test("Edition gaps and no-equivalent references render explicit notices without tokens", () => {
  const gap = realModel("John 7:53");
  assert.equal(gap.canAlign, false);
  const gapHtml = interlinear.renderInterlinear({verses: [gap], order: "translation"});
  assert.equal(gapHtml.includes('data-versification-status="edition_gap"'), true);
  assert.equal(gapHtml.includes('data-interlinear-empty="true"'), true);
  assert.equal(gapHtml.includes("edition_gap"), true);
  assert.equal(gapHtml.includes("interlinear-token-form"), false);
  assert.equal(gapHtml.includes(fixture.cases["John 7:53"].translations.kjv), true);

  const noEquivalent = interlinear.buildVerseModel({
    payload: {
      reference: "Acts 8:37",
      book: "Acts",
      chapter: 8,
      verse: 37,
      tokens: [],
      versification: {
        status: "no_equivalent",
        can_align: false,
        notice: "Acts 8:37 has no equivalent original-language verse in this dataset. No tokens were supplied.",
      },
    },
    alignment: {tokens: [], words: []},
    translationText: "And Philip said, If thou believest with all thine heart, thou mayest.",
    reference: "Acts 8:37",
  });
  const noEquivalentHtml = interlinear.renderInterlinear({verses: [noEquivalent], order: "translation"});
  assert.equal(noEquivalentHtml.includes('data-versification-status="no_equivalent"'), true);
  assert.equal(noEquivalentHtml.includes("no equivalent original-language verse"), true);
  assert.equal(noEquivalentHtml.includes("interlinear-token-form"), false);
});

test("Synthetic guardrails preserve reordered, many-to-many, omitted, supplied, and unresolved state", () => {
  const reordered = syntheticModel("reordered");
  const reorderedHtml = interlinear.renderInterlinear({verses: [reordered], order: "translation"});
  const reorderedHtmlOriginal = interlinear.renderInterlinear({verses: [reordered], order: "original"});
  assert.equal(reordered.entries.some((entry) => entry.bestMatch && entry.bestMatch.reordered), true);
  assert.equal(reorderedHtml.includes('data-reordered="true"'), true);
  assert.equal(reorderedHtmlOriginal.includes("Reordered (heuristic)"), true);

  // Real multi-word and multi-token relationships are labeled explicitly.
  const daniel = realModel("Daniel 2:4");
  const danielHtml = interlinear.renderInterlinear({verses: [daniel], order: "translation"});
  assert.equal(daniel.translation.groups.find((group) => group.text === "for ever").relationship, "one-to-many");
  assert.equal(daniel.translation.groups.some((group) => group.relationship === "many-to-one"), true);
  assert.equal(danielHtml.includes('data-relationship="one-to-many"'), true);
  assert.equal(danielHtml.includes('data-relationship="many-to-one"'), true);

  const many = syntheticModel("many_to_many");
  const manyHtml = interlinear.renderInterlinear({verses: [many], order: "translation"});
  assert.equal(visibleTranslationText(manyHtml), fixture.synthetic.many_to_many.translationText);

  const unresolved = syntheticModel("unresolved_and_explicit_mapping");
  const unresolvedHtml = interlinear.renderInterlinear({verses: [unresolved], order: "translation"});
  assert.equal(unresolvedHtml.includes('data-resolution-status="source_gap"'), true);
  assert.equal(unresolvedHtml.includes('data-interlinear-unmatched="true"'), true);
  assert.equal(unresolvedHtml.includes("ἄγνωστον"), true);
  assert.equal(unresolvedHtml.includes("Unresolved source gap"), true);
  const unresolvedOriginalHtml = interlinear.renderInterlinear({verses: [unresolved], order: "original"});
  assert.equal(unresolvedOriginalHtml.includes("No English rendering"), true);

  // Supplied/omitted words are explicit markers when no token placement exists.
  const suppliedModel = interlinear.buildVerseModel({
    payload: {
      reference: "Synthetic 1:2",
      tokens: [],
      versification: {status: "mapped", can_align: true},
    },
    alignment: {
      tokens: [],
      words: [
        {raw: "grace", start: 0, end: 5, state: "verified_alignment", candidate_token_indices: []},
        {raw: " supplied", start: 5, end: 14, state: "supplied", candidate_token_indices: []},
        {raw: " omitted", start: 14, end: 22, state: "omitted", candidate_token_indices: []},
      ],
    },
    translationText: "grace supplied omitted",
    reference: "Synthetic 1:2",
  });
  assert.equal(suppliedModel.canAlign, false);
  const withToken = interlinear.buildVerseModel({
    payload: {
      reference: "Synthetic 1:3",
      tokens: [{position: 1, language: "greek", surface_form: "λόγος", lemma: "λόγος", strongs_number: "G3056", resolution_status: "resolved"}],
      versification: {status: "mapped", can_align: true},
    },
    alignment: {
      tokens: [{state: "verified_alignment", state_label: "Verified alignment", best_match: {matched_text: "word", word_indices: [0], score: 1}, matches: [], token: {position: 1}}],
      words: [
        {raw: "word", start: 0, end: 4, state: "verified_alignment", candidate_token_indices: [0]},
        {raw: " supplied", start: 4, end: 13, state: "supplied", candidate_token_indices: []},
        {raw: " omitted", start: 13, end: 21, state: "omitted", candidate_token_indices: []},
      ],
    },
    translationText: "word supplied omitted",
    reference: "Synthetic 1:3",
  });
  const withTokenHtml = interlinear.renderInterlinear({verses: [withToken], order: "translation"});
  assert.equal(withTokenHtml.includes("interlinear-word-marker--supplied"), true);
  assert.equal(withTokenHtml.includes("interlinear-word-marker--omitted"), true);
  assert.equal(withTokenHtml.includes("data-mapping-state=\"supplied\""), true);
  assert.equal(withTokenHtml.includes("data-mapping-state=\"omitted\""), true);
});

test("Selected detail basic output includes verified facts, gloss, plain morphology, and actions", () => {
  const model = realModel("John 1:1");
  const logos = model.entries.find((entry) => entry.token.position === 5);
  const html = interlinear.renderSelectedDetailBasic(logos.token, {reference: "John 1:1"});
  assert.equal(html.includes("λόγος"), true);
  assert.equal(html.includes("G3056"), true);
  assert.equal(html.includes("Transliteration"), true);
  assert.equal(html.includes('data-testid="word-study-open-entry"'), true);
  assert.equal(html.includes('data-testid="word-study-open-concordance"'), true);
  assert.equal(html.includes('lang="el" dir="ltr"'), true);
  const sourceGap = interlinear.renderSelectedDetailBasic({
    language: "greek",
    surface_form: "ἄγνωστον",
    resolution_status: "source_gap",
    resolution_reason: "no_lexical_entry",
  }, {reference: "Synthetic 1:1"});
  assert.equal(sourceGap.includes("Source gap — unresolved (no lexical entry)"), true);
  assert.equal(sourceGap.includes("word-study-open-entry"), false);
  assert.equal(sourceGap.includes("No lexical entry action is asserted"), true);
});

test("Candidate chooser requires explicit candidate confirmation and handles no-candidate words", () => {
  const model = realModel("John 1:1");
  const logos = model.entries.filter((entry) => entry.token.strongs_number === "G3056");
  const candidates = interlinear.candidateTokensForSpan(model, 5, 5);
  const chooser = interlinear.renderCandidateChooser({
    wordGroup: model.translation.groups.find((group) => group.startWord === 4),
    candidates,
    model,
    wordText: "Word",
  });
  assert.equal((chooser.match(/data-interlinear-candidate="true"/g) || []).length, 3);
  assert.equal(chooser.includes('data-testid="interlinear-chooser-cancel"'), true);
  assert.equal(chooser.includes("does not choose silently"), true);
  assert.equal(chooser.includes("Confirm this candidate"), true);
  for (const entry of logos) assert.equal(chooser.includes(entry.identity), true);

  const empty = interlinear.renderCandidateChooser({
    wordGroup: {startWord: 0, endWord: 0, verseReference: "John 1:1", text: "In"},
    candidates: [],
    model,
    wordText: "In",
  });
  assert.equal(empty.includes("No supported candidate"), true);
  assert.equal(empty.includes("does not infer an original-language token from English word position"), true);
  assert.equal(empty.includes("interlinear-candidate"), false);
});

test("Multi-verse passage rendering never mixes tokens or identities between verses", () => {
  const john = realModel("John 1:1");
  const psalms = realModel("Psalms 23:6");
  const passage = interlinear.buildPassageModel([john, psalms]);
  assert.deepEqual(passage.references, ["John 1:1", "Psalms 23:6"]);
  const html = interlinear.renderInterlinear({verses: passage.verses, order: "translation"});
  assert.equal(html.includes('data-interlinear-verse="true" data-reference="John 1:1"'), true);
  assert.equal(html.includes('data-interlinear-verse="true" data-reference="Psalms 23:6"'), true);
  const identities = [...html.matchAll(/data-token-identity="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(new Set(identities).size, identities.length);
  assert.equal(identities.every((identity) => identity.startsWith("John 1:1|") || identity.startsWith("Psalms 23:6|")), true);
  const johnSection = html.split('data-reference="Psalms 23:6"')[0];
  assert.equal(johnSection.includes("Psalms 23:6|"), false);
  assert.equal(johnSection.includes("Psalms 23:6"), false);
  const psalmsSection = html.split('data-reference="Psalms 23:6"').slice(1).join("Psalms 23:6");
  assert.equal(psalmsSection.includes("John 1:1|"), false);
});

test("Interlinear markup escapes private translation and token strings before display", () => {
  const model = interlinear.buildVerseModel({
    payload: {
      reference: "Synthetic 1:4",
      tokens: [{position: 1, language: "greek", surface_form: "<img src=x>", lemma: "λόγος", strongs_number: "G3056", resolution_status: "resolved"}],
      versification: {status: "mapped", can_align: true},
    },
    alignment: {
      tokens: [{state: "possible_match", state_label: "Possible match", best_match: {matched_text: "word", word_indices: [0], score: 1}, matches: [], token: {position: 1}}],
      words: [{raw: "word", start: 0, end: 4, state: "possible_match", candidate_token_indices: [0]}],
    },
    translationText: "word",
    reference: "Synthetic 1:4",
  });
  const html = interlinear.renderInterlinear({verses: [model], order: "translation"});
  assert.equal(html.includes("<img src=x>"), false);
  assert.equal(html.includes("&lt;img src=x&gt;"), true);
  const detail = interlinear.renderSelectedDetailBasic(model.entries[0].token, {reference: "Synthetic 1:4"});
  assert.equal(detail.includes("<img src=x>"), false);
  assert.equal(detail.includes("&lt;img src=x&gt;"), true);
});
