const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const engine = require("../../bhf_web/static/lexicon-alignment.js");
const fixture = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "fixtures", "lexicon_lx4_alignment.json"), "utf8"),
);

function realCase(reference) {
  return fixture.cases[reference];
}

function selection(reference, translation, text, selectionText, extra = {}) {
  const entry = realCase(reference);
  return engine.candidateTokensForSelection({
    tokens: entry.payload.tokens,
    translationText: entry.translations[translation],
    selectionText,
    ...extra,
  });
}

test("LX4 engine labels heuristic candidates without claiming verified mappings", () => {
  assert.match(engine.ENGINE_VERSION, /^lx4-/);
  assert.match(engine.CONFIDENCE_NOTE, /not verified scholarly alignments/i);
  assert.equal(engine.ASSOCIATION_LABELS.probable_lexical_candidate.includes("heuristic"), true);
  assert.equal(engine.ASSOCIATION_LABELS.user_confirmed, "User-confirmed association");
  assert.equal(engine.ASSOCIATION_LABELS.verified_edition_mapping, "Verified edition-specific mapping");
  const result = selection("Genesis 1:1", "kjv", "In the beginning", "beginning");
  assert.equal(result.association_type, "probable_lexical_candidate");
  assert.equal(result.requires_confirmation, true);
  assert.equal(result.candidates.every((candidate) => candidate.association_type !== "verified_edition_mapping"), true);
});

test("Genesis 1:1 aligns bara/create and gives multiword bereshit a phrase candidate", () => {
  const created = selection("Genesis 1:1", "kjv", null, "created");
  assert.equal(created.status, "possible_match");
  assert.equal(created.candidates[0].strongs_number, "H1254");
  assert.equal(created.candidates[0].evidence.some((item) => item.type === "source_rendering_inflection"), true);

  const beginning = selection("Genesis 1:1", "kjv", null, "beginning");
  assert.equal(beginning.candidates[0].strongs_number, "H7225");

  const phrase = selection("Genesis 1:1", "kjv", null, "In the beginning");
  assert.equal(phrase.candidates[0].strongs_number, "H7225");
  assert.equal(phrase.candidates[0].matched_text, "In the beginning");
  assert.equal(phrase.candidates[0].multiword, true);
  assert.equal(phrase.candidates[0].evidence.some((item) => item.type === "prefix_span_expansion"), true);

  const asv = selection("Genesis 1:1", "asv", null, "heavens");
  assert.equal(asv.candidates.some((candidate) => candidate.strongs_number === "H8064"), true);
});

test("Genesis 1:1 keeps direct-object particle matches unknown rather than verified omissions", () => {
  const entry = realCase("Genesis 1:1");
  const model = engine.alignVerse({
    tokens: entry.payload.tokens,
    translationText: entry.translations.kjv,
  });
  const particles = model.tokens.filter((item) => item.token.strongs_number === "H853");
  assert.equal(particles.length, 2);
  assert.equal(particles[0].state, "unknown_match");
  assert.equal(particles[0].state_label, "Unknown match");
  assert.equal(particles[0].omission_reason, null);
  assert.equal(particles[0].verified_omission, false);
  assert.equal(particles[0].unknown_reason, "function_word_without_heuristic_match");
  // The second direct-object particle carries a conjunction prefix, so the
  // client pipeline records a probable match for "and" without claiming it is verified.
  assert.equal(particles[1].state, "possible_match");
  assert.equal(particles[1].best_match.matched_text, "and");
  assert.equal(model.tokens[0].token.surface_form.includes("רֵאשִׁ"), true);
  assert.equal(model.tokens[1].token.strongs_number, "H1254");
  assert.equal(model.tokens[1].token.morphology_code, "HVqp3ms");
});

test("Psalm 23:6 aligns hesed across KJV mercy and ASV lovingkindness without a translation lexicon", () => {
  const kjv = selection("Psalms 23:6", "kjv", null, "mercy");
  assert.equal(kjv.candidates[0].strongs_number, "H2617");
  assert.equal(kjv.candidates[0].token_positions[0], 3);
  const asv = selection("Psalms 23:6", "asv", null, "lovingkindness");
  assert.equal(asv.candidates[0].strongs_number, "H2617");
  assert.equal(asv.candidates[0].matched_text, "lovingkindness");
  assert.equal(asv.candidates[0].evidence.some((item) => item.type === "source_rendering_exact"), true);
});

test("Psalm 51 keeps the LX2 merged versification explicit and ambiguous mercy stays ambiguous", () => {
  const entry = realCase("Psalms 51:1");
  assert.equal(entry.payload.versification.status, "merged");
  assert.match(entry.payload.versification.notice, /merged|versification/i);
  assert.equal(entry.payload.tokens.some((token) => token.token_verse === 2), true);
  assert.equal(entry.payload.tokens.some((token) => token.token_verse === 3), true);

  const mercy = selection("Psalms 51:1", "kjv", null, "mercy");
  assert.equal(mercy.status, "ambiguous_match");
  assert.deepEqual(
    new Set(mercy.candidates.slice(0, 2).map((candidate) => candidate.strongs_number)),
    new Set(["H2617", "H7356"]),
  );
  assert.equal(mercy.requires_confirmation, true);

  const hesed = selection("Psalms 51:1", "kjv", null, "lovingkindness");
  assert.equal(hesed.status, "possible_match");
  assert.equal(hesed.candidates[0].strongs_number, "H2617");
});

test("Daniel 2:4 includes Aramaic lexical alignment and does not silently choose a language", () => {
  const entry = realCase("Daniel 2:4");
  assert.equal(entry.payload.tokens.some((token) => token.language === "aramaic" && token.strongs_number === "H4430"), true);
  const king = selection("Daniel 2:4", "kjv", null, "king");
  assert.equal(king.status, "ambiguous_match");
  const aramaic = king.candidates.find((candidate) => candidate.language === "aramaic");
  assert.ok(aramaic);
  assert.equal(aramaic.strongs_number, "H4430");
  assert.equal(aramaic.tokens[0].morphology.part_of_speech, "noun");
  assert.equal(king.candidates.some((candidate) => candidate.strongs_number === "H4428" && candidate.language === "hebrew"), true);
});

test("John 1:1 repeated logos and God occurrences remain separate ambiguous candidates", () => {
  const entry = realCase("John 1:1");
  const logosTokens = entry.payload.tokens.filter((token) => token.strongs_number === "G3056");
  assert.equal(logosTokens.length, 3);
  const word = selection("John 1:1", "kjv", null, "Word");
  assert.equal(word.status, "ambiguous_match");
  const logosPositions = new Set(
    word.candidates
      .filter((candidate) => candidate.strongs_number === "G3056" && candidate.candidate_type === "token")
      .flatMap((candidate) => candidate.token_positions),
  );
  assert.deepEqual(logosPositions, new Set([5, 8, 17]));
  assert.equal(word.candidates.every((candidate) => candidate.state !== "verified_alignment"), true);

  const god = selection("John 1:1", "kjv", null, "God");
  assert.equal(god.status, "ambiguous_match");
  assert.deepEqual(
    new Set(god.candidates.filter((candidate) => candidate.strongs_number === "G2316" && candidate.candidate_type === "token").flatMap((candidate) => candidate.token_positions)),
    new Set([12, 14]),
  );

  const was = selection("John 1:1", "kjv", null, "was");
  assert.equal(was.candidates.filter((candidate) => candidate.strongs_number === "G2258").length >= 3, true);
});

test("John 1:3 distinguishes G1520 one from G1519 and synthetic missing G1519 stays absent", () => {
  const entry = realCase("John 1:3");
  assert.equal(entry.payload.tokens.some((token) => token.strongs_number === "G1519"), false);
  const one = selection("John 1:3", "kjv", "All things were made by him; and without him was not one thing made that was made.", "one");
  assert.equal(one.candidates.some((candidate) => candidate.strongs_number === "G1520"), true);
  assert.equal(one.candidates.some((candidate) => candidate.strongs_number === "G1519"), false);
  assert.equal(one.status, "ambiguous_match");

  const g1520 = entry.payload.tokens.find((token) => token.strongs_number === "G1520");
  const syntheticTokens = [
    {
      position: 1,
      language: "greek",
      surface_form: "εἰς",
      transliteration: "eis",
      strongs_number: "G1519",
      morphology_code: "P",
      morphology: {part_of_speech: "preposition"},
      short_definition: "to or into",
      renderings: ["into", "to", "in", "for"],
    },
    g1520,
  ];
  const synthetic = engine.candidateTokensForSelection({
    tokens: syntheticTokens,
    translationText: "not one thing",
    selectionText: "one",
  });
  assert.equal(synthetic.status, "possible_match");
  assert.equal(synthetic.candidates[0].strongs_number, "G1520");
  assert.equal(synthetic.candidates.some((candidate) => candidate.strongs_number === "G1519"), false);
});

test("John 3:16 supports reordered multiword renderings and irregular gave", () => {
  const begotten = selection("John 3:16", "kjv", null, "only begotten");
  assert.equal(begotten.status, "possible_match");
  assert.equal(begotten.candidates[0].strongs_number, "G3439");
  assert.equal(begotten.candidates[0].multiword, true);
  assert.equal(begotten.candidates[0].matched_text, "only begotten");

  const gave = selection("John 3:16", "kjv", null, "gave");
  assert.equal(gave.candidates[0].strongs_number, "G1325");
  assert.equal(gave.candidates[0].evidence.some((item) => item.type === "source_rendering_inflection"), true);
  assert.equal(gave.candidates[0].evidence.some((item) => item.type === "order_tiebreaker"), true);

  const asvGod = selection("John 3:16", "asv", null, "God");
  assert.equal(asvGod.candidates[0].strongs_number, "G2316");
  assert.equal(asvGod.candidates[0].token_positions[0], 5);
});

test("unmatched Greek articles and English words are unknown matches, not verified omissions or supplied words", () => {
  const omitted = engine.alignVerse({
    tokens: fixture.synthetic.omitted_articles.tokens,
    translationText: fixture.synthetic.omitted_articles.translationText,
  });
  const articles = omitted.tokens.filter((item) => item.token.strongs_number === "G3588");
  assert.equal(articles.length, 5);
  assert.equal(articles.every((item) => item.state === "unknown_match"), true);
  assert.equal(articles.every((item) => item.state_label === "Unknown match"), true);
  assert.equal(articles.every((item) => item.verified_omission === false), true);
  assert.equal(articles.every((item) => item.omission_reason === null), true);

  const variant = engine.alignVerse({
    tokens: fixture.synthetic.variant_and_supplied.tokens,
    translationText: fixture.synthetic.variant_and_supplied.translationText,
  });
  for (const raw of ["truly", "formed"]) {
    const word = variant.words.find((item) => item.raw === raw);
    assert.equal(word.state, "unknown_match");
    assert.equal(word.state_label, "Unknown match");
    assert.equal(word.supplied, false);
    assert.equal(word.verified_supplied, false);
    assert.equal(word.unknown_match, true);
  }
  assert.equal(variant.summary.supplied_words, 0);
  assert.equal(variant.summary.unknown_match_words, 2);
  const formed = engine.candidateTokensForSelection({
    tokens: fixture.synthetic.variant_and_supplied.tokens,
    translationText: fixture.synthetic.variant_and_supplied.translationText,
    selectionText: "formed",
  });
  assert.equal(formed.status, "unknown_match");
  assert.equal(formed.status_label, "Unknown match");
  assert.equal(formed.candidates.length, 0);
  assert.match(formed.message, /match is unknown|has not verified/i);
  assert.doesNotMatch(formed.message, /is a supplied word|verified supplied/i);

  const unresolvedModel = engine.alignVerse({
    tokens: fixture.synthetic.unresolved_and_explicit_mapping.tokens,
    translationText: "the word",
  });
  assert.equal(unresolvedModel.tokens[1].state, "unresolved");
  assert.equal(unresolvedModel.tokens[1].best_match, null);
});

test("reordered and many-to-many relationships are represented explicitly", () => {
  const reordered = engine.alignVerse({
    tokens: fixture.synthetic.reordered.tokens,
    translationText: fixture.synthetic.reordered.translationText,
  });
  assert.equal(reordered.tokens[0].best_match.reordered, false);
  assert.equal(reordered.tokens[1].best_match.reordered, true);
  assert.equal(reordered.summary.reordered_tokens, 1);

  const many = engine.candidateTokensForSelection({
    tokens: fixture.synthetic.many_to_many.tokens,
    translationText: fixture.synthetic.many_to_many.translationText,
    selectionText: "grace",
  });
  assert.equal(many.status, "ambiguous_match");
  assert.deepEqual(
    new Set(many.candidates.map((candidate) => candidate.strongs_number)),
    new Set(["G5485", "G1515"]),
  );
});

test("verified edition mappings are distinct and heuristic candidates stay probable", () => {
  const tokens = fixture.synthetic.unresolved_and_explicit_mapping.tokens;
  const model = engine.alignVerse({
    tokens,
    translationText: "the word",
    editionMappings: [{token_position: 1, word_indices: [1], edition: "test edition", phrase: "word"}],
  });
  assert.equal(model.tokens[0].state, "verified_alignment");
  assert.equal(model.tokens[0].best_match.association_type, "verified_edition_mapping");
  assert.equal(model.tokens[0].best_match.score, 1);
  assert.equal(model.tokens[1].state, "unresolved");

  const heuristic = engine.alignVerse({
    tokens,
    translationText: "the word",
  });
  assert.equal(heuristic.tokens[0].state, "possible_match");
  assert.equal(heuristic.tokens[0].best_match.association_type, "probable_lexical_candidate");
});

test("unmapped verses and edition gaps return explicit gaps without invented tokens", () => {
  const gap = realCase("John 7:53");
  assert.equal(gap.payload.versification.can_align, false);
  assert.equal(gap.payload.tokens.length, 0);
  assert.equal(gap.payload.versification.status, "edition_gap");
  assert.match(gap.payload.versification.notice, /edition|Macula|MorphGNT/i);
  const selectionResult = engine.candidateTokensForSelection({
    tokens: gap.payload.tokens,
    translationText: gap.translations.kjv,
    selectionText: "went",
  });
  assert.equal(selectionResult.candidates.length, 0);
  assert.equal(selectionResult.status, "unknown_match");
  assert.equal(selectionResult.status_label, "Unknown match");
  assert.match(selectionResult.message, /match is unknown|lexical candidate/i);
});

test("selection works without verse text by matching the selected English words", () => {
  const entry = realCase("John 3:16");
  const result = engine.candidateTokensForSelection({
    tokens: entry.payload.tokens,
    translationText: "",
    selectionText: "only begotten",
  });
  assert.equal(result.candidates[0].strongs_number, "G3439");
  assert.equal(result.candidates[0].matched_text, "only begotten");
  assert.equal(result.requires_confirmation, true);
});


test("verified omission and verified supplied words are distinct from unknown heuristic matches", () => {
  const tokens = fixture.synthetic.variant_and_supplied.tokens;
  const translationText = fixture.synthetic.variant_and_supplied.translationText;
  const baseline = engine.alignVerse({tokens, translationText});
  const formed = baseline.tokens.find((item) => item.token.strongs_number === "H1254");
  assert.equal(formed.state, "unknown_match");
  assert.equal(formed.verified_omission, false);
  assert.equal(formed.omission_reason, null);
  assert.equal(baseline.summary.omitted_tokens, 0);
  assert.equal(baseline.summary.unknown_match_tokens, 2);

  const verifiedOmission = engine.alignVerse({
    tokens,
    translationText,
    editionMappings: [{
      token_position: 2,
      token_reference: "Genesis 1:1",
      state: "omitted",
      edition: "Synthetic verified edition",
      source: "synthetic_verified_mapping",
      reason: "verified_test_omission",
    }],
  });
  const omitted = verifiedOmission.tokens.find((item) => item.token.strongs_number === "H1254");
  assert.equal(omitted.state, "omitted");
  assert.equal(omitted.state_label, "Verified omission");
  assert.equal(omitted.verified_omission, true);
  assert.equal(omitted.omission_reason, "verified_test_omission");
  assert.equal(verifiedOmission.summary.omitted_tokens, 1);
  assert.equal(verifiedOmission.summary.unknown_match_tokens, 1);
  assert.equal(omitted.best_match, null);
  assert.equal(verifiedOmission.links.some((link) => link.state === "omitted" && link.verified_omission === true && link.association_type === "verified_edition_mapping"), true);

  const verifiedSupplied = engine.alignVerse({
    tokens,
    translationText,
    editionMappings: [{
      word_indices: [4],
      state: "supplied",
      edition: "Synthetic verified edition",
      source: "synthetic_verified_mapping",
    }],
  });
  const supplied = verifiedSupplied.words.find((word) => word.raw === "formed");
  assert.equal(supplied.state, "supplied");
  assert.equal(supplied.state_label, "Verified supplied word");
  assert.equal(supplied.supplied, true);
  assert.equal(supplied.verified_supplied, true);
  assert.equal(verifiedSupplied.summary.supplied_words, 1);
  assert.equal(verifiedSupplied.summary.unknown_match_words, 1);

  const suppliedSelection = engine.candidateTokensForSelection({
    tokens,
    translationText,
    selectionText: "formed",
    editionMappings: [{
      word_indices: [4],
      state: "supplied",
      edition: "Synthetic verified edition",
    }],
  });
  assert.equal(suppliedSelection.status, "supplied");
  assert.equal(suppliedSelection.status_label, "Verified supplied word");

  const flaggedToken = {
    position: 1,
    token_reference: "Synthetic 1:1",
    language: "hebrew",
    surface_form: "אֵת",
    strongs_number: "H0001",
    unrepresented_in_english: true,
    short_definition: "",
    renderings: [],
  };
  const flagged = engine.alignVerse({tokens: [flaggedToken], translationText: "and the earth"});
  assert.equal(flagged.tokens[0].state, "unknown_match");
  assert.equal(flagged.tokens[0].verified_omission, false);
  assert.equal(flagged.tokens[0].omission_reason, null);
  assert.equal(flagged.tokens[0].unknown_reason, "source_rendering_unrepresented_in_english");
  assert.equal(flagged.summary.omitted_tokens, 0);
});

test("imported translations declare unverified versification assumptions explicitly", () => {
  const importedEntry = {
    id: "device-local-lx4-test",
    abbreviation: "DLX4",
    name: "Device Local LX4 Test",
    device_local: true,
    third_party: false,
    origin: "manual_xml",
    versification_status: "unverified",
  };
  const assumption = engine.versificationAssumptionForTranslation({
    translationId: "device-local-lx4-test",
    translationEntry: importedEntry,
    reference: "Psalms 51:1",
  });
  assert.equal(assumption.status, "unverified");
  assert.equal(assumption.translation_id, "device-local-lx4-test");
  assert.equal(assumption.assumed_reference, "Psalms 51:1");
  assert.equal(assumption.assumption, "direct_reference_mapping_unverified");
  assert.match(assumption.notice, /Versification has not been verified/i);
  assert.match(assumption.notice, /assumes that its book order and verse numbers map directly/i);
  assert.match(assumption.notice, /Psalm titles, merged verses/i);
  assert.match(assumption.notice, /not a verified edition mapping/i);
  assert.equal(engine.isImportedTranslationEntry(importedEntry), true);
  assert.equal(
    engine.versificationAssumptionForTranslation({
      translationId: "kjv",
      translationEntry: {id: "kjv", abbreviation: "KJV", name: "King James Version", installed: true},
    }),
    null,
  );
  const githubEntry = {
    id: "web",
    abbreviation: "WEB",
    name: "World English Bible",
    device_local: true,
    third_party: true,
    origin: "github_import",
  };
  assert.equal(
    engine.versificationAssumptionForTranslation({translationId: "web", translationEntry: githubEntry}).status,
    "unverified",
  );
  const entry = realCase("Psalms 51:1");
  const model = engine.alignVerse({
    tokens: entry.payload.tokens,
    translationText: entry.translations.kjv,
    translationId: importedEntry.id,
    translationEntry: importedEntry,
    reference: "Psalms 51:1",
  });
  assert.equal(model.versification_assumption.status, "unverified");
  assert.match(model.versification_assumption.notice, /mercy|Psalms 51:1/);
  const selectionResult = engine.candidateTokensForSelection({
    tokens: entry.payload.tokens,
    translationText: entry.translations.kjv,
    selectionText: "mercy",
    translationId: importedEntry.id,
    translationEntry: importedEntry,
    reference: "Psalms 51:1",
  });
  assert.equal(selectionResult.versification_assumption.status, "unverified");
});
