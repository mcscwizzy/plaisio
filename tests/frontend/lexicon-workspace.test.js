const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const workspace = require("../../bhf_web/static/lexicon-workspace.js");
const template = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/templates/index.html"),
  "utf8",
);
const lexiconJs = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/lexicon-workspace.js"),
  "utf8",
);
const htmxLite = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/htmx-lite.js"),
  "utf8",
);
const companion = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/study-companion.js"),
  "utf8",
);
const resourceRouter = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/resource-router.js"),
  "utf8",
);
const style = fs.readFileSync(
  path.resolve(__dirname, "../../bhf_web/static/style.css"),
  "utf8",
);

test("original-language text uses RTL for Hebrew and Aramaic and LTR for Greek", () => {
  assert.equal(workspace.languageAttributes("hebrew"), ' lang="he" dir="rtl"');
  assert.equal(workspace.languageAttributes("aramaic"), ' lang="he" dir="rtl"');
  assert.equal(workspace.languageAttributes("greek"), ' lang="el" dir="ltr"');
  assert.equal(workspace.languageAttributes(""), "");
});

test("raw part-of-speech codes use verified readable labels and keep unknown codes", () => {
  assert.equal(workspace.partOfSpeechLabel("n-m"), "Noun Masculine");
  assert.equal(workspace.partOfSpeechLabel("n-f"), "Noun Feminine");
  assert.equal(workspace.partOfSpeechLabel("v"), "Verb");
  assert.equal(workspace.partOfSpeechLabel("n-pr-loc"), "Proper Name Location");
  assert.equal(workspace.partOfSpeechLabel("a-gent"), "Gentilic Adjective");
  assert.equal(
    workspace.partOfSpeechLabel("n-pr-loc n-pr-m"),
    "Proper Name Location, Proper Name Masculine",
  );
  assert.equal(workspace.partOfSpeechLabel("unverified-pos"), "unverified-pos");
  assert.equal(workspace.partOfSpeechLabel(""), "");
  assert.match(lexiconJs, /partOfSpeechLabel\(entry\.part_of_speech\)/);
  assert.match(lexiconJs, /title="Source code: /);
});

test("morphology formatting includes decoded attributes and pronominal suffixes", () => {
  assert.equal(
    workspace.morphologyText(
      {
        part_of_speech: "verb",
        stem: "qal",
        conjugation: "perfect",
        person: "third",
        gender: "masculine",
        number: "singular",
      },
      "HVqp3ms",
    ),
    "verb, qal, perfect, third, masculine, singular",
  );
  assert.equal(
    workspace.morphologyText(
      {
        part_of_speech: "noun",
        gender: "masculine",
        number: "singular",
        state: "construct",
        suffixes: [
          {
            person: "second",
            gender: "masculine",
            number: "singular",
            part_of_speech: "suffix",
            suffix_type: "pronominal",
          },
        ],
      },
      "HNcmsc/Sp2ms",
    ),
    "noun, masculine, singular, construct, suffix: second masculine singular suffix pronominal",
  );
  assert.equal(workspace.morphologyText({}, "N-NSM"), "N-NSM");
});

test("kinds of versification mappings are labelled explicitly", () => {
  assert.equal(
    workspace.navigationStatusLabel({
      status: "merged",
      primary_english_reference: {reference: "Psalms 51:1"},
    }),
    "Merged into Psalms 51:1",
  );
  assert.equal(workspace.navigationStatusLabel({status: "split"}), "Split mapping — choose manually");
  assert.equal(workspace.navigationStatusLabel({status: "ambiguous"}), "Ambiguous mapping — choose manually");
  assert.equal(workspace.navigationStatusLabel({status: "partial"}), "Partial mapping — choose manually");
  assert.equal(workspace.navigationStatusLabel({status: "no_equivalent"}), "No English equivalent");
  assert.equal(workspace.navigationStatusLabel({status: "token_only"}), "Token-only reference");
  assert.equal(workspace.navigationStatusLabel({status: "edition_gap"}), "Edition coverage gap");
});

test("rejected lexical mapping classifications are marked rejected", () => {
  assert.equal(workspace.isRejectedClassification({classification: "incompatible_lexical_assignment"}), true);
  assert.equal(workspace.isRejectedClassification({classification: "unclassified_lemma_mismatch"}), true);
  assert.equal(workspace.isRejectedClassification({classification: "normalized_script"}), false);
  assert.equal(workspace.isRejectedClassification({classification: "dictionary_inflection"}), false);
});

test("book filters are partitioned by testament", () => {
  assert.deepEqual(workspace.booksForTestament("new"), [
    "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians",
    "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians",
    "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus",
    "Philemon", "Hebrews", "James", "1 Peter", "2 Peter", "1 John",
    "2 John", "3 John", "Jude", "Revelation",
  ]);
  assert.equal(workspace.booksForTestament("old").includes("Psalms"), true);
  assert.equal(workspace.booksForTestament("old").includes("John"), false);
  assert.equal(workspace.booksForTestament("all").length, 66);
});

test("occurrence rendering exposes verified fields, RTL text, statuses, and escapes content", () => {
  const html = workspace.renderOccurrence(
    {
      book: "Psalms",
      chapter: 23,
      verse: 6,
      reference: "Psalms 23:6",
      word_position: 3,
      language: "hebrew",
      surface_form: "וָ/חֶ֣סֶד",
      lemma: "חֶסֶד",
      transliteration: "cheçed",
      strongs_number: "H2617",
      morphology_code: "HC/Ncmsa",
      morphology: {part_of_speech: "noun", number: "singular"},
      resolution_status: "resolved",
      navigation: {
        status: "mapped",
        can_navigate: true,
        primary_english_reference: {reference: "Psalms 23:6"},
      },
    },
    0,
  );
  assert.match(html, /Psalms 23:6 · word 3/);
  assert.match(html, /lang="he" dir="rtl"/);
  assert.match(html, /H2617/);
  assert.match(html, /noun, singular/);
  assert.match(html, /Maps to Psalms 23:6/);
  const unsafe = workspace.renderOccurrence(
    {
      reference: "<img src=x onerror=alert(1)>",
      surface_form: "<script>alert(1)</script>",
      language: "hebrew",
      resolution_status: "source_gap",
      navigation: {status: "ambiguous", can_navigate: false},
    },
    1,
  );
  assert.doesNotMatch(unsafe, /<script>/);
  assert.doesNotMatch(unsafe, /<img/);
  assert.match(unsafe, /Ambiguous mapping — choose manually/);
});

test("Lexicon workspace markup and entry points are present in the template", () => {
  assert.match(template, /data-testid="lexicon-search-input"/);
  assert.match(template, /data-testid="lexicon-language-filter"/);
  assert.match(template, /data-lexicon-results-region/);
  assert.match(template, /data-lexicon-entry-region/);
  assert.match(template, /data-lexicon-concordance-region/);
  assert.match(template, /data-lexicon-concordance-testament/);
  assert.match(template, /data-lexicon-concordance-book/);
  assert.match(template, /data-lexicon-study-output/);
  assert.match(template, /data-passage-action="word_study"/);
  assert.match(template, /data-companion-resource="word_study"/);
  assert.match(template, /lexicon-workspace\.js/);
  assert.match(style, /styles\/lexicon\.css/);
  for (const filter of ["All languages", "Hebrew", "Aramaic", "Greek"]) {
    assert.ok(template.includes(filter), filter);
  }
});

test("workspace fetches bounded lexical APIs and explicit offline errors only", () => {
  assert.match(lexiconJs, /\/api\/lexicon\/search\?/);
  assert.match(lexiconJs, /\/api\/lexicon\/entries\//);
  assert.match(lexiconJs, /\/api\/lexicon\/entry\?/);
  assert.match(lexiconJs, /\/api\/lexicon\/concordance\?/);
  assert.match(lexiconJs, /SEARCH_PAGE_SIZE = 20/);
  assert.match(lexiconJs, /CONCORDANCE_PAGE_SIZE = 25/);
  assert.match(lexiconJs, /not available offline/);
  assert.match(lexiconJs, /AbortController/);
  assert.match(lexiconJs, /searchSequence/);
  assert.doesNotMatch(lexiconJs, /localStorage|sessionStorage|indexedDB/);
  assert.doesNotMatch(lexiconJs, /https?:\/\//);
});

test("Word Study exposes original-language token list and Lexicon entry/concordance actions", () => {
  assert.match(htmxLite, /data-open-lexical-entry/);
  assert.match(htmxLite, /data-open-lexicon-concordance/);
  assert.match(htmxLite, /data-lexicon-show-search/);
  assert.match(htmxLite, /data-word-study-book=/);
  assert.match(htmxLite, /originalLanguage: Boolean\(tokenBook/);
  assert.match(htmxLite, /original_language: true/);
  assert.match(htmxLite, /wordStudyResolutionStatusLabel/);
  assert.match(htmxLite, /PLAISIO does not infer a token from English word position/);
  assert.match(htmxLite, /function openTokenWordStudy/);
  assert.match(htmxLite, /await navigateToPassage\(page\.book, page\.chapter, page\.verse, page\.verse\)/);
  assert.match(htmxLite, /deviceLocalSource \? "" : \(studyAction\.selectedText/);
  assert.match(htmxLite, /isDeviceLocalTranslation\(String\(sourceTranslation/);
  assert.match(htmxLite, /isDeviceLocalTranslation\(activeTranslation\)/);
});

test("Study Companion and research sources expose visible Word Study entry points", () => {
  assert.match(companion, /action === "word_study"\) void openResource\("word_study"/);
  assert.match(companion, /id: "word_study", mode: "explore", label: "Word Study"/);
  assert.match(companion, /BHFStudyActions\?\.openLexicon/);
  assert.match(resourceRouter, /researchResourceButton\("Open Word Study", "word_study"\)/);
});
