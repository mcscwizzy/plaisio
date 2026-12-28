/* Translation-independent lexical alignment pipeline (LX4).
 *
 * The browser computes all English-to-original-language candidate scoring.
 * Server data contains only original-language tokens and verified source
 * renderings. Translation text stays in the browser, including device-local
 * XML and GitHub-imported translations.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFLexiconAlignment = Object.freeze(api);
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const ENGINE_VERSION = "lx4-2";
  const AMBIGUITY_THRESHOLD = 0.08;
  const ORDER_WEIGHT = 0.04;
  const CONFIDENCE_NOTE =
    "Candidate scores are deterministic heuristic ranking signals from verified source renderings, glosses, morphology, and a weak word-order tiebreaker. They are not verified scholarly alignments.";

  const STATE_LABELS = Object.freeze({
    verified_alignment: "Verified alignment",
    possible_match: "Possible match",
    ambiguous_match: "Ambiguous match",
    unknown_match: "Unknown match",
    no_equivalent: "No verified equivalent",
    omitted: "Verified omission",
    supplied: "Verified supplied word",
    unresolved: "Unresolved source gap",
  });

  const STATE_DESCRIPTIONS = Object.freeze({
    verified_alignment:
      "An edition-specific verified mapping or explicit user confirmation identifies this association.",
    possible_match:
      "One probable lexical candidate matched. Confirm it before treating it as the intended token.",
    ambiguous_match:
      "More than one lexical candidate remains plausible. Choose the intended token; PLAISIO does not select one silently.",
    unknown_match:
      "No heuristic candidate matched. The association is unknown; it is not a verified omission or supplied word.",
    no_equivalent:
      "The source edition records no lexical equivalent for this reference.",
    omitted:
      "A verified edition mapping records this original-language token as omitted in this translation.",
    supplied:
      "A verified edition mapping records this translation word as supplied.",
    unresolved:
      "The token has a recorded source gap or unresolved lexical identity; no definition was invented.",
  });

  const ASSOCIATION_LABELS = Object.freeze({
    verified_edition_mapping: "Verified edition-specific mapping",
    probable_lexical_candidate: "Probable lexical candidate (heuristic)",
    user_confirmed: "User-confirmed association",
    unknown_match: "Unknown match (not verified)",
  });

  const FUNCTION_WORDS = new Set([
    "a", "an", "and", "as", "at", "be", "before", "between", "but", "by", "for",
    "from", "he", "her", "him", "his", "in", "into", "is", "it", "its", "me", "my",
    "of", "on", "or", "our", "she", "that", "the", "their", "them", "then", "there",
    "these", "they", "this", "those", "to", "under", "unto", "up", "upon", "us",
    "was", "were", "which", "who", "with", "you", "your",
  ]);

  const PREFIX_FUNCTION_WORDS = new Set([
    "a", "an", "and", "as", "at", "be", "before", "by", "for", "from", "in",
    "into", "of", "on", "or", "that", "the", "to", "under", "unto", "upon", "with",
  ]);

  const IRREGULAR_INFLECTIONS = Object.freeze({
    been: "be", was: "be", were: "be", am: "be", is: "be", are: "be",
    became: "become", began: "begin", begun: "begin", brought: "bring",
    bought: "buy", came: "come", did: "do", done: "do", drank: "drink",
    fed: "feed", felt: "feel", found: "find", gave: "give", given: "give",
    gone: "go", went: "go", had: "have", has: "have", hath: "have",
    heard: "hear", held: "hold", kept: "keep", knew: "know", known: "know",
    laid: "lay", led: "lead", left: "leave", made: "make", met: "meet",
    paid: "pay", ran: "run", read: "read", risen: "rise", rose: "rise",
    said: "say", saith: "say", saw: "see", seen: "see", sold: "sell",
    sent: "send", spoke: "speak", spoken: "speak", stood: "stand",
    took: "take", taken: "take", taught: "teach", told: "tell",
    thought: "think", understood: "understand", wrote: "write",
    written: "write", doth: "do", doeth: "do",
  });

  const MODERNIZED_ALIASES = Object.freeze({
    thee: "you", thou: "you", thy: "your", thine: "your", ye: "you",
    hath: "have", doth: "do", saith: "say", unto: "to", upon: "on",
  });

  function stripDiacritics(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  function normalizeEnglishWord(value) {
    let word = stripDiacritics(String(value || "")).toLowerCase().replace(/[’`]/g, "'");
    word = word.replace(/^[^a-z0-9]+|[^a-z0-9]+$/g, "");
    if (word.endsWith("'s")) word = word.slice(0, -2);
    word = word.replace(/'/g, "");
    return word;
  }

  function tokenizeEnglish(text) {
    const source = String(text || "");
    const words = [];
    const pattern = /[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*/g;
    let match;
    while ((match = pattern.exec(source)) !== null) {
      const normalized = normalizeEnglishWord(match[0]);
      if (!normalized) continue;
      words.push({
        index: words.length,
        raw: match[0],
        normalized,
        start: match.index,
        end: match.index + match[0].length,
      });
    }
    return words;
  }

  function wordForms(value) {
    const normalized = normalizeEnglishWord(value);
    if (!normalized) return new Set();
    const forms = new Set([normalized]);
    const alias = MODERNIZED_ALIASES[normalized];
    if (alias) {
      forms.add(alias);
      forms.add(...wordForms(alias));
    }
    if (IRREGULAR_INFLECTIONS[normalized]) {
      forms.add(IRREGULAR_INFLECTIONS[normalized]);
    }
    const length = normalized.length;
    if (length > 3 && normalized.endsWith("ies")) {
      forms.add(`${normalized.slice(0, -3)}y`);
    }
    if (length > 4 && normalized.endsWith("eth")) {
      forms.add(normalized.slice(0, -3));
      forms.add(`${normalized.slice(0, -3)}e`);
    }
    if (length > 3 && normalized.endsWith("es")) {
      forms.add(normalized.slice(0, -2));
      forms.add(normalized.slice(0, -1));
    }
    if (length > 2 && normalized.endsWith("s") && !normalized.endsWith("ss")) {
      forms.add(normalized.slice(0, -1));
    }
    if (length > 3 && normalized.endsWith("ed")) {
      forms.add(normalized.slice(0, -2));
      forms.add(normalized.slice(0, -1));
    }
    if (length > 4 && normalized.endsWith("ing")) {
      forms.add(normalized.slice(0, -3));
      forms.add(`${normalized.slice(0, -3)}e`);
    }
    if (length > 4 && normalized.endsWith("ly")) {
      const stem = normalized.slice(0, -2);
      if (stem.length >= 3) forms.add(stem);
    }
    return forms;
  }

  function formsOverlap(left, right) {
    const leftForms = left instanceof Set ? left : wordForms(left);
    const rightForms = right instanceof Set ? right : wordForms(right);
    for (const form of leftForms) {
      if (rightForms.has(form)) return true;
    }
    return false;
  }

  function parseGlossPhrases(text) {
    const phrases = [];
    const seen = new Set();
    const cleaned = stripDiacritics(String(text || ""))
      .replace(/\([^)]*\)/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!cleaned) return phrases;
    for (let segment of cleaned.split(/[;,]/)) {
      segment = segment
        .replace(/^(?:properly|figuratively|literally|by implication|i\.?e\.?|specifically|especially|also|or|and|to|a|an|the)\s+/i, "")
        .replace(/[.:]+$/g, "")
        .trim();
      if (!segment) continue;
      const words = tokenizeEnglish(segment);
      if (!words.length || words.length > 4) continue;
      const phrase = words.map((word) => word.normalized).join(" ");
      if (!phrase || seen.has(phrase)) continue;
      if (phrase.split(" ").every((word) => word.length < 2 && word !== "a")) continue;
      seen.add(phrase);
      phrases.push(phrase);
    }
    return phrases;
  }

  function transliterationAliases(value) {
    const base = stripDiacritics(String(value || ""))
      .toLowerCase()
      .replace(/[^a-z]/g, "");
    if (!base) return [];
    const aliases = new Set([base]);
    if (base.startsWith("ch")) aliases.add(`h${base.slice(2)}`);
    for (const alias of Array.from(aliases)) {
      aliases.add(alias.replace(/c(?=[^h])/g, "s"));
      if (alias.startsWith("ch")) aliases.add(`h${alias.slice(2)}`);
    }
    return Array.from(aliases).filter((alias) => alias.length > 2);
  }

  function tokenRenderings(token) {
    const candidates = [];
    const seen = new Set();
    const add = (phrase, source, weight, raw) => {
      const words = tokenizeEnglish(phrase).map((word) => word.normalized);
      if (!words.length || words.length > 4) return;
      const key = words.join(" ");
      if (seen.has(key)) return;
      seen.add(key);
      candidates.push({
        phrase: key,
        words,
        source,
        weight,
        raw: raw || phrase,
      });
    };
    const renderings = Array.isArray(token?.renderings) ? token.renderings : [];
    for (const rendering of renderings) {
      add(rendering, "source_rendering", 1, rendering);
    }
    for (const phrase of parseGlossPhrases(token?.short_definition || token?.gloss || "")) {
      add(phrase, "gloss", 0.92, phrase);
    }
    const definition = String(token?.definition || "").trim();
    const shortDefinition = String(token?.short_definition || "").trim();
    if (definition && definition !== shortDefinition) {
      for (const phrase of parseGlossPhrases(definition)) {
        add(phrase, "gloss", 0.88, phrase);
      }
    }
    for (const alias of transliterationAliases(token?.transliteration)) {
      add(alias, "transliteration", 0.62, token?.transliteration || alias);
    }
    return candidates;
  }

  function morphologyObject(token) {
    return token?.morphology && typeof token.morphology === "object" ? token.morphology : {};
  }

  function hasPrefixClass(token, classes) {
    const morphology = morphologyObject(token);
    const prefixes = Array.isArray(morphology.prefixes) ? morphology.prefixes : [];
    if (prefixes.some((prefix) => classes.has(String(prefix?.part_of_speech || "").toLowerCase()))) {
      return true;
    }
    const suffixes = Array.isArray(morphology.suffixes) ? morphology.suffixes : [];
    return suffixes.some((suffix) => {
      const particle = String(suffix?.particle_type || "").toLowerCase();
      const pos = String(suffix?.part_of_speech || "").toLowerCase();
      return classes.has(particle) || classes.has(pos);
    });
  }

  function prefixTypes(token) {
    const morphology = morphologyObject(token);
    const types = [];
    const prefixes = Array.isArray(morphology.prefixes) ? morphology.prefixes : [];
    for (const prefix of prefixes) {
      const pos = String(prefix?.part_of_speech || "").toLowerCase();
      const particle = String(prefix?.particle_type || "").toLowerCase();
      if (pos) types.push(particle || pos);
    }
    return types;
  }

  const PREFIX_RENDERING_WORDS = Object.freeze({
    "definite article": ["the"],
    article: ["the"],
    conjunction: ["and", "but", "or"],
    preposition: ["in", "at", "by", "with", "to", "for", "from", "on", "upon", "as", "of", "into"],
  });

  function prefixFunctionMatches(token, tokenIndex, words) {
    if (!words.length) return [];
    const morphology = morphologyObject(token);
    const types = new Set();
    const prefixes = Array.isArray(morphology.prefixes) ? morphology.prefixes : [];
    for (const prefix of prefixes) {
      const pos = String(prefix?.part_of_speech || "").toLowerCase();
      const particle = String(prefix?.particle_type || "").toLowerCase();
      if (particle) types.add(particle);
      else if (pos) types.add(pos);
    }
    const suffixes = Array.isArray(morphology.suffixes) ? morphology.suffixes : [];
    for (const suffix of suffixes) {
      const particle = String(suffix?.particle_type || "").toLowerCase();
      if (particle) types.add(particle);
    }
    const results = [];
    for (const type of types) {
      const allowedWords = PREFIX_RENDERING_WORDS[type];
      if (!allowedWords) continue;
      const weight = type === "preposition" ? 0.72 : 0.8;
      for (const allowedWord of allowedWords) {
        words.forEach((word, wordIndex) => {
          if (word.normalized !== allowedWord) return;
          const lexicalScore = weight;
          results.push({
            tokenIndex,
            token,
            wordIndices: [wordIndex],
            lexicalScore,
            matchKind: "prefix_morphology",
            rendering: {
              phrase: allowedWord,
              words: [allowedWord],
              source: "morphology",
              weight: 1,
              raw: `${type} prefix`,
            },
            exact: true,
            start: wordIndex,
            length: 1,
            evidence: [
              {
                type: "morphology_prefix",
                label: `Recorded ${type} prefix morphology supports rendering “${word.raw}”.`,
                value: lexicalScore,
                source: "morphology",
                rendering: allowedWord,
                matched_text: word.raw,
              },
            ],
          });
        });
      }
    }
    return results;
  }

  function prefixSupportedWords(token) {
    const supported = new Set();
    const morphology = morphologyObject(token);
    const prefixes = Array.isArray(morphology.prefixes) ? morphology.prefixes : [];
    const suffixes = Array.isArray(morphology.suffixes) ? morphology.suffixes : [];
    const typeSet = new Set();
    for (const prefix of prefixes) {
      const pos = String(prefix?.part_of_speech || "").toLowerCase();
      const particle = String(prefix?.particle_type || "").toLowerCase();
      if (particle) typeSet.add(particle);
      else if (pos) typeSet.add(pos);
    }
    for (const suffix of suffixes) {
      const particle = String(suffix?.particle_type || "").toLowerCase();
      if (particle) typeSet.add(particle);
    }
    for (const type of typeSet) {
      const wordsForType = PREFIX_RENDERING_WORDS[type];
      if (!wordsForType) continue;
      for (const word of wordsForType) supported.add(word);
    }
    return supported;
  }

  function tokenIsOmittable(token) {
    const morphology = morphologyObject(token);
    const pos = String(morphology.part_of_speech || token?.part_of_speech || "").toLowerCase();
    const particle = String(morphology.particle_type || "").toLowerCase();
    if (["article", "particle", "conjunction", "preposition"].includes(pos)) return true;
    if (particle) return true;
    if (String(token?.resolution_status || "").toLowerCase() === "prefix_or_particle") return true;
    const prefixes = Array.isArray(morphology.prefixes) ? morphology.prefixes : [];
    if (
      prefixes.length
      && prefixes.every((prefix) => {
        const prefixPos = String(prefix?.part_of_speech || "").toLowerCase();
        return ["article", "particle", "conjunction", "preposition"].includes(prefixPos);
      })
    ) {
      return true;
    }
    return false;
  }

  function baseLexicalScore(source, exact) {
    if (source === "source_rendering") return exact ? 0.9 : 0.72;
    if (source === "gloss") return exact ? 0.82 : 0.64;
    if (source === "morphology") return exact ? 0.8 : 0.7;
    return exact ? 0.58 : 0.5;
  }

  function evidenceForMatch(token, rendering, words, startIndex, exact, matchKind) {
    const matchedText = words
      .slice(startIndex, startIndex + rendering.words.length)
      .map((word) => word.raw)
      .join(" ");
    const sourceLabel = rendering.source === "source_rendering"
      ? `Source rendering “${rendering.raw}”`
      : rendering.source === "gloss"
        ? `Source gloss “${rendering.raw}”`
        : rendering.source === "morphology"
          ? `Recorded morphology (${rendering.raw})`
          : `Transliteration “${rendering.raw}”`;
    const evidence = [
      {
        type: `${rendering.source}_${exact ? "exact" : "inflection"}`,
        label: exact
          ? `${sourceLabel} matches “${matchedText}” exactly.`
          : `${sourceLabel} matches “${matchedText}” by inflection or stem (candidate match).`,
        value: baseLexicalScore(rendering.source, exact),
        source: rendering.source,
        rendering: rendering.raw,
        matched_text: matchedText,
      },
    ];
    if (matchKind === "prefix_span_expansion") {
      const prefixText = prefixTypes(token).filter(Boolean).join(", ") || "prefix";
      evidence.push({
        type: "prefix_span_expansion",
        label: `Recorded ${prefixText} morphology supports including “${matchedText}” as one phrase span.`,
        value: 0.05,
        source: "morphology",
      });
    }
    return evidence;
  }

  function matchRenderingsForToken(token, tokenIndex, words) {
    if (!words.length) return [];
    const matchesBySpan = new Map();
    const renderings = tokenRenderings(token);
    for (const rendering of renderings) {
      const phraseLength = rendering.words.length;
      const phraseForms = rendering.words.map((word) => wordForms(word));
      for (let start = 0; start <= words.length - phraseLength; start += 1) {
        let exact = true;
        let matched = true;
        for (let offset = 0; offset < phraseLength; offset += 1) {
          const word = words[start + offset];
          const exactWord = word.normalized === rendering.words[offset];
          if (!exactWord && !formsOverlap(phraseForms[offset], word.normalized)) {
            matched = false;
            break;
          }
          if (!exactWord) exact = false;
        }
        if (!matched) continue;
        let lexicalScore = baseLexicalScore(rendering.source, exact) * rendering.weight;
        if (phraseLength === 1 && rendering.words[0].length === 1 && rendering.words[0] !== "a") {
          lexicalScore *= 0.55;
        }
        if (rendering.source === "gloss") lexicalScore *= 0.96;
        if (rendering.source === "transliteration") lexicalScore *= 0.9;
        const wordIndices = [];
        for (let offset = 0; offset < phraseLength; offset += 1) {
          wordIndices.push(start + offset);
        }
        recordMatch(matchesBySpan, {
          tokenIndex,
          token,
          wordIndices,
          lexicalScore,
          matchKind: phraseLength > 1 ? "multiword" : (exact ? "exact" : "inflection"),
          rendering,
          exact,
          start,
          length: phraseLength,
          evidence: evidenceForMatch(
            token,
            rendering,
            words,
            start,
            exact,
            phraseLength > 1 ? "multiword" : "lexical",
          ),
        });
      }
    }

    for (const match of prefixFunctionMatches(token, tokenIndex, words)) {
      recordMatch(matchesBySpan, match);
    }

    // Prefix morphology may support an adjacent function word (for example
    // Hebrew בְּ/רֵאשִׁית renders "In the beginning").
    const prefixWordClasses = new Set(["preposition", "conjunction", "article", "definite article", "particle"]);
    if (hasPrefixClass(token, prefixWordClasses)) {
      const supported = prefixSupportedWords(token);
      const baseMatches = Array.from(matchesBySpan.values());
      for (const match of baseMatches) {
        if (match.length > 4) continue;
        let expandedStart = match.start;
        let added = 0;
        while (expandedStart > 0 && added < 2) {
          const previous = words[expandedStart - 1];
          if (!previous || !PREFIX_FUNCTION_WORDS.has(previous.normalized)) break;
          expandedStart -= 1;
          added += 1;
        }
        if (added === 0) continue;
        const absorbedWords = [];
        for (let index = expandedStart; index < match.start; index += 1) {
          absorbedWords.push(words[index].normalized);
        }
        if (!absorbedWords.some((word) => supported.has(word))) continue;
        const wordIndices = [];
        for (let index = expandedStart; index < match.start + match.length; index += 1) {
          wordIndices.push(index);
        }
        const lexicalScore = Math.max(0.5, match.lexicalScore * 0.9);
        const evidence = [
          ...match.evidence,
          {
            type: "prefix_span_expansion",
            label: `Recorded ${prefixTypes(token).filter(Boolean).join(", ") || "prefix"} morphology supports the phrase span “${wordIndices.map((index) => words[index].raw).join(" ")}”.`,
            value: 0.04,
            source: "morphology",
          },
        ];
        recordMatch(matchesBySpan, {
          ...match,
          wordIndices,
          lexicalScore,
          matchKind: "prefix_span_expansion",
          evidence,
        });
      }
    }
    return Array.from(matchesBySpan.values()).sort((left, right) => {
      if (right.lexicalScore !== left.lexicalScore) return right.lexicalScore - left.lexicalScore;
      if (left.start !== right.start) return left.start - right.start;
      return String(left.rendering.source).localeCompare(String(right.rendering.source));
    });
  }

  function recordMatch(matchesBySpan, candidate) {
    const key = `${candidate.wordIndices.join(",")}`;
    const existing = matchesBySpan.get(key);
    if (!existing || candidate.lexicalScore > existing.lexicalScore) {
      matchesBySpan.set(key, {
        ...candidate,
        start: candidate.wordIndices[0],
        end: candidate.wordIndices[candidate.wordIndices.length - 1],
        length: candidate.wordIndices.length,
        matchedText: candidate.wordIndices
          .map((index) => {
            const words = candidate._words;
            return words ? words[index].raw : "";
          })
          .filter(Boolean)
          .join(" "),
      });
    }
  }

  function orderScoreFor(tokenIndex, tokenCount, wordStart, wordCount) {
    if (!tokenCount || !wordCount) return 0;
    const tokenPosition = tokenCount > 1 ? tokenIndex / (tokenCount - 1) : 0;
    const wordPosition = wordCount > 1 ? wordStart / (wordCount - 1) : 0;
    const proximity = 1 - Math.min(1, Math.abs(tokenPosition - wordPosition));
    return Math.round(ORDER_WEIGHT * proximity * 1000) / 1000;
  }

  function tokenSummary(token) {
    const language = String(token?.language || "").toLowerCase();
    return {
      position: Number(token?.position || 0),
      token_reference: token?.token_reference || "",
      token_book: token?.token_book || "",
      token_chapter: token?.token_chapter || 0,
      token_verse: token?.token_verse || 0,
      language,
      surface_form: token?.surface_form || "",
      lemma: token?.lemma || "",
      transliteration: token?.transliteration || null,
      strongs_number: token?.strongs_number || null,
      morphology_code: token?.morphology_code || null,
      morphology: morphologyObject(token),
      part_of_speech: token?.part_of_speech || null,
      short_definition: token?.short_definition || null,
      definition: token?.definition || null,
      renderings: Array.isArray(token?.renderings) ? token.renderings.slice(0, 12) : [],
      resolution_status: token?.resolution_status || null,
      resolution_reason: token?.resolution_reason || null,
      source: token?.source || null,
      renderings_source: token?.renderings_source || null,
      lexical_entry: token?.lexical_entry || null,
    };
  }

  function editionMappingState(mapping) {
    const raw = String(
      mapping?.state || mapping?.relationship || mapping?.kind || mapping?.type || "",
    ).toLowerCase();
    if (mapping?.omitted === true || ["omitted", "omission", "token_omission"].includes(raw)) {
      return "omitted";
    }
    if (mapping?.supplied === true || ["supplied", "supplied_word", "supply"].includes(raw)) {
      return "supplied";
    }
    return "aligned";
  }

  function mappingEvidence(mapping, label) {
    return {
      type: "verified_edition_mapping",
      label: label || `Verified edition mapping from ${mapping?.edition || mapping?.source || "recorded edition source"}.`,
      value: 1,
      source: mapping?.source || "verified_edition_mapping",
    };
  }

  function isImportedTranslationEntry(entry) {
    if (!entry || typeof entry !== "object") return false;
    const installMode = String(entry.install_mode || entry.availability || "").toLowerCase();
    const origin = String(entry.origin || "").toLowerCase();
    const versification = String(entry.versification_status || "").toLowerCase();
    return entry.device_local === true
      || installMode === "device_local"
      || entry.private_local_install === true
      || entry.third_party === true
      || origin === "github_import"
      || versification === "unverified";
  }

  function versificationAssumptionForTranslation(input) {
    const entry = input?.translationEntry && typeof input.translationEntry === "object"
      ? input.translationEntry
      : {};
    if (!isImportedTranslationEntry(entry)) return null;
    const translationId = String(input?.translationId || entry.id || "").toLowerCase() || null;
    const abbreviation = String(entry.abbreviation || "").trim();
    const name = String(entry.name || "").trim();
    const label = abbreviation && name && abbreviation.toLowerCase() !== name.toLowerCase()
      ? `${abbreviation} — ${name}`
      : (name || abbreviation || (translationId ? translationId.toUpperCase() : "Imported translation"));
    const assumedReference = input?.reference || null;
    return {
      status: "unverified",
      translation_id: translationId,
      translation_label: label,
      assumed_reference: assumedReference,
      assumption: "direct_reference_mapping_unverified",
      notice:
        `Versification has not been verified for imported translation ${label}. `
        + "PLAISIO assumes that its book order and verse numbers map directly to the source "
        + "Hebrew, Aramaic, and Greek token references"
        + (assumedReference ? ` for ${assumedReference}` : "")
        + ". Psalm titles, merged verses, and other numbering differences may not align. "
        + "This is an explicit verse mapping assumption, not a verified edition mapping.",
    };
  }

  function alignVerse(input) {
    const tokens = Array.isArray(input?.tokens) ? input.tokens : [];
    const translationText = String(input?.translationText || "");
    const words = tokenizeEnglish(translationText);
    const editionMappings = Array.isArray(input?.editionMappings) ? input.editionMappings : [];
    const tokenCount = tokens.length;
    const wordCount = words.length;
    const verifiedSuppliedByWord = new Map();
    for (const mapping of editionMappings) {
      if (editionMappingState(mapping) !== "supplied" || !Array.isArray(mapping?.word_indices)) continue;
      for (const rawIndex of mapping.word_indices) {
        const index = Number(rawIndex);
        if (!Number.isInteger(index) || index < 0 || index >= wordCount) continue;
        if (!verifiedSuppliedByWord.has(index)) {
          verifiedSuppliedByWord.set(index, {
            source: mapping.source || "verified_edition_mapping",
            edition: mapping.edition || "",
            phrase: mapping.phrase || "",
            evidence: mappingEvidence(mapping, `Verified edition mapping records “${words[index]?.raw || "this word"}” as supplied in this translation.`),
          });
        }
      }
    }

    const tokenResults = tokens.map((token, tokenIndex) => {
      const rawMatches = matchRenderingsForToken(token, tokenIndex, words);
      const dedupedMatches = new Map();
      for (const match of rawMatches) {
        const spanKey = match.wordIndices.join(",");
        const existing = dedupedMatches.get(spanKey);
        if (!existing) {
          dedupedMatches.set(spanKey, {...match, evidence: match.evidence.map((item) => ({...item}))});
        } else {
          if (match.lexicalScore > existing.lexicalScore) {
            existing.lexicalScore = match.lexicalScore;
            existing.matchKind = match.matchKind;
            existing.rendering = match.rendering;
            existing.exact = match.exact;
          }
          existing.evidence = existing.evidence.concat(match.evidence);
        }
      }
      const matches = Array.from(dedupedMatches.values()).map((match) => {
        const orderScore = orderScoreFor(tokenIndex, tokenCount, match.start, wordCount);
        const score = Math.round((match.lexicalScore + orderScore) * 1000) / 1000;
        return {
          token_index: tokenIndex,
          token_positions: [Number(token.position || 0)].filter(Boolean),
          token_references: token.token_reference ? [token.token_reference] : [],
          word_indices: match.wordIndices.slice(),
          matched_text: words.length
            ? match.wordIndices.map((index) => words[index].raw).join(" ")
            : "",
          phrase: match.rendering.phrase,
          source: match.rendering.source,
          raw_rendering: match.rendering.raw,
          match_kind: match.matchKind,
          exact: Boolean(match.exact),
          lexical_score: Math.round(match.lexicalScore * 1000) / 1000,
          order_score: orderScore,
          score,
          multiword: match.wordIndices.length > 1,
          reordered: false,
          association_type: "probable_lexical_candidate",
          state: "possible_match",
          evidence: match.evidence.map((item) => ({...item})),
        };
      });
      // Apply explicit verified edition mappings when a caller supplies them.
      // Unmatched heuristic candidates are never converted into verified
      // omissions or supplied words.
      const tokenMappings = editionMappings.filter(
        (mapping) => mapping
          && Number(mapping.token_position) === Number(token.position)
          && (mapping.token_reference || token.token_reference || "") === (token.token_reference || mapping.token_reference || ""),
      );
      let verifiedOmission = null;
      for (const mapping of tokenMappings) {
        const mappingState = editionMappingState(mapping);
        if (mappingState === "omitted") {
          if (!verifiedOmission) {
            verifiedOmission = {
              source: mapping.source || "verified_edition_mapping",
              edition: mapping.edition || "",
              reason: mapping.reason || "verified_edition_mapping_omission",
              evidence: mappingEvidence(
                mapping,
                `Verified edition mapping from ${mapping.edition || "recorded edition source"} records this token as omitted.`,
              ),
            };
          }
          continue;
        }
        if (mappingState !== "aligned" || !Array.isArray(mapping.word_indices)) continue;
        matches.unshift({
          token_index: tokenIndex,
          token_positions: [Number(token.position || 0)],
          token_references: token.token_reference ? [token.token_reference] : [],
          word_indices: mapping.word_indices.map(Number),
          matched_text: mapping.word_indices
            .map((index) => words[Number(index)]?.raw || "")
            .join(" "),
          phrase: mapping.phrase || "",
          source: "verified_edition_mapping",
          raw_rendering: mapping.phrase || "",
          match_kind: "verified_edition_mapping",
          exact: true,
          lexical_score: 1,
          order_score: 0,
          score: 1,
          multiword: mapping.word_indices.length > 1,
          reordered: false,
          association_type: "verified_edition_mapping",
          state: "verified_alignment",
          evidence: [mappingEvidence(mapping)],
        });
      }
      matches.sort((left, right) => {
        if (right.score !== left.score) return right.score - left.score;
        if (right.lexical_score !== left.lexical_score) return right.lexical_score - left.lexical_score;
        if (left.word_indices[0] !== right.word_indices[0]) {
          return (left.word_indices[0] ?? 0) - (right.word_indices[0] ?? 0);
        }
        return String(left.phrase).localeCompare(String(right.phrase));
      });
      for (const match of matches) {
        if (match.association_type === "verified_edition_mapping") {
          match.state = "verified_alignment";
        }
      }
      let state = "unknown_match";
      let stateDetail = STATE_DESCRIPTIONS.unknown_match;
      let omissionReason = null;
      let unknownReason = null;
      if (String(token?.resolution_status || "").toLowerCase() === "source_gap") {
        state = "unresolved";
        stateDetail = STATE_DESCRIPTIONS.unresolved;
      } else if (verifiedOmission) {
        state = "omitted";
        stateDetail = STATE_DESCRIPTIONS.omitted;
        omissionReason = verifiedOmission.reason;
      } else if (!matches.length) {
        state = "unknown_match";
        stateDetail = STATE_DESCRIPTIONS.unknown_match;
        unknownReason = token?.unrepresented_in_english === true
          ? "source_rendering_unrepresented_in_english"
          : (tokenIsOmittable(token)
            ? "function_word_without_heuristic_match"
            : "no_rendering_match");
      } else {
        const topLexical = Math.max(...matches.map((match) => match.lexical_score));
        const plausible = matches.filter(
          (match) => match.lexical_score >= topLexical - AMBIGUITY_THRESHOLD,
        );
        if (matches[0].state === "verified_alignment") {
          state = "verified_alignment";
          stateDetail = STATE_DESCRIPTIONS.verified_alignment;
        } else if (plausible.length > 1) {
          state = "ambiguous_match";
          stateDetail = STATE_DESCRIPTIONS.ambiguous_match;
        } else {
          state = "possible_match";
          stateDetail = STATE_DESCRIPTIONS.possible_match;
        }
        for (const match of matches) {
          if (match.state !== "verified_alignment") {
            match.state = state === "verified_alignment" ? "verified_alignment" : state;
          }
        }
      }
      return {
        token_index: tokenIndex,
        token: tokenSummary(token),
        state,
        state_label: STATE_LABELS[state] || state,
        state_detail: stateDetail,
        verified_omission: Boolean(verifiedOmission),
        omission_reason: omissionReason,
        unknown_reason: unknownReason,
        verified_mapping: verifiedOmission
          ? {source: verifiedOmission.source, edition: verifiedOmission.edition, evidence: verifiedOmission.evidence}
          : null,
        matches,
        best_match: matches[0] || null,
      };
    });

    // Reordering is explicit: a token's matched span appears before an earlier
    // token's matched span in the translation.
    let maxWordStart = -1;
    for (const tokenResult of tokenResults) {
      const best = tokenResult.best_match;
      if (!best || !best.word_indices.length) continue;
      if (best.word_indices[0] < maxWordStart) {
        best.reordered = true;
      } else {
        maxWordStart = best.word_indices[0];
      }
    }

    const wordsModel = words.map((word) => ({
      index: word.index,
      raw: word.raw,
      normalized: word.normalized,
      state: "unknown_match",
      state_label: STATE_LABELS.unknown_match,
      candidate_token_indices: [],
      candidate_token_positions: [],
      ambiguous: false,
      supplied: false,
      verified_supplied: false,
      unknown_match: true,
    }));
    for (const tokenResult of tokenResults) {
      for (const match of tokenResult.matches) {
        for (const wordIndex of match.word_indices) {
          const wordModel = wordsModel[wordIndex];
          if (!wordModel) continue;
          if (!wordModel.candidate_token_indices.includes(tokenResult.token_index)) {
            wordModel.candidate_token_indices.push(tokenResult.token_index);
            wordModel.candidate_token_positions.push(tokenResult.token.position);
          }
        }
      }
    }
    for (const wordModel of wordsModel) {
      const verifiedSupplied = verifiedSuppliedByWord.get(wordModel.index);
      if (verifiedSupplied) {
        wordModel.state = "supplied";
        wordModel.state_label = STATE_LABELS.supplied;
        wordModel.supplied = true;
        wordModel.verified_supplied = true;
        wordModel.unknown_match = false;
        wordModel.verified_mapping = {
          source: verifiedSupplied.source,
          edition: verifiedSupplied.edition,
          phrase: verifiedSupplied.phrase,
          evidence: verifiedSupplied.evidence,
        };
      } else if (wordModel.candidate_token_indices.length) {
        wordModel.state = wordModel.candidate_token_indices.length > 1
          ? "ambiguous_match"
          : "possible_match";
        wordModel.state_label = STATE_LABELS[wordModel.state];
        wordModel.ambiguous = wordModel.candidate_token_indices.length > 1;
        wordModel.supplied = false;
        wordModel.verified_supplied = false;
        wordModel.unknown_match = false;
      } else {
        wordModel.state = "unknown_match";
        wordModel.state_label = STATE_LABELS.unknown_match;
        wordModel.supplied = false;
        wordModel.verified_supplied = false;
        wordModel.unknown_match = true;
      }
    }

    const links = [];
    for (const tokenResult of tokenResults) {
      if (!tokenResult.matches.length) {
        links.push({
          token_index: tokenResult.token_index,
          token_positions: [Number(tokenResult.token.position || 0)].filter(Boolean),
          token_references: tokenResult.token.token_reference ? [tokenResult.token.token_reference] : [],
          word_indices: [],
          matched_text: "",
          state: tokenResult.state,
          state_label: tokenResult.state_label,
          association_type: tokenResult.verified_omission ? "verified_edition_mapping" : "unknown_match",
          verified_omission: Boolean(tokenResult.verified_omission),
          unknown_reason: tokenResult.unknown_reason || null,
          score: 0,
          evidence: tokenResult.verified_mapping?.evidence ? [tokenResult.verified_mapping.evidence] : [],
        });
        continue;
      }
      for (const match of tokenResult.matches) {
        links.push({
          token_index: tokenResult.token_index,
          token_references: match.token_references,
          token_positions: match.token_positions,
          word_indices: match.word_indices,
          matched_text: match.matched_text,
          state: match.state,
          state_label: STATE_LABELS[match.state] || match.state,
          association_type: match.association_type,
          score: match.score,
          evidence: match.evidence,
          multiword: match.multiword,
          reordered: match.reordered,
        });
      }
    }

    const summary = {
      token_count: tokenCount,
      word_count: wordCount,
      matched_tokens: tokenResults.filter((item) => item.state === "possible_match" || item.state === "ambiguous_match" || item.state === "verified_alignment").length,
      ambiguous_tokens: tokenResults.filter((item) => item.state === "ambiguous_match").length,
      omitted_tokens: tokenResults.filter((item) => item.state === "omitted").length,
      unknown_match_tokens: tokenResults.filter((item) => item.state === "unknown_match").length,
      no_equivalent_tokens: tokenResults.filter((item) => item.state === "no_equivalent").length,
      unresolved_tokens: tokenResults.filter((item) => item.state === "unresolved").length,
      supplied_words: wordsModel.filter((item) => item.verified_supplied).length,
      unknown_match_words: wordsModel.filter((item) => item.state === "unknown_match").length,
      reordered_tokens: tokenResults.filter((item) => item.best_match?.reordered).length,
      multiword_tokens: tokenResults.filter((item) => item.best_match?.multiword).length,
    };

    return {
      engine_version: ENGINE_VERSION,
      translation_word_count: wordCount,
      versification_assumption: versificationAssumptionForTranslation({
        translationId: input?.translationId,
        translationEntry: input?.translationEntry,
        reference: input?.reference,
      }),
      words: wordsModel,
      tokens: tokenResults,
      links,
      summary,
      confidence_note: CONFIDENCE_NOTE,
      state_labels: STATE_LABELS,
      association_labels: ASSOCIATION_LABELS,
    };
  }

  function findSelectionWordIndices(selectionWords, verseWords) {
    if (!selectionWords.length || !verseWords.length) return [];
    const normalized = selectionWords.map((word) => word.normalized);
    for (let start = 0; start <= verseWords.length - normalized.length; start += 1) {
      let matched = true;
      for (let offset = 0; offset < normalized.length; offset += 1) {
        if (verseWords[start + offset].normalized !== normalized[offset]) {
          matched = false;
          break;
        }
      }
      if (matched) {
        return normalized.map((_item, offset) => start + offset);
      }
    }
    return [];
  }

  function matchSelectionWithoutTranslation(tokens, selectionWords) {
    const syntheticText = selectionWords.map((word) => word.raw).join(" ");
    const model = alignVerse({tokens, translationText: syntheticText});
    return {model, wordIndices: model.words.map((word) => word.index)};
  }

  function candidateForMatch(tokenResult, match, words, selectionIndices, selectionWords, tokenOrderIndex, tokenCount) {
    const overlap = match.word_indices.filter((index) => selectionIndices.includes(index));
    const coverage = selectionIndices.length ? overlap.length / selectionIndices.length : 0;
    const precision = match.word_indices.length ? overlap.length / match.word_indices.length : 0;
    const selectionFit = coverage + precision;
    const token = tokenResult.token;
    const matchedText = match.matched_text
      || (selectionIndices.length
        ? selectionIndices.map((index) => words[index]?.raw || "").join(" ")
        : selectionWords.map((word) => word.raw).join(" "));
    const evidence = match.evidence.map((item) => ({...item}));
    if (match.order_score > 0) {
      evidence.push({
        type: "order_tiebreaker",
        label: "Word order is used only as a weak tiebreaker; lexical evidence determines the candidate.",
        value: match.order_score,
        source: "order",
      });
    }
    const score = Math.round(
      (match.lexical_score * 0.85 + match.order_score + 0.06 * coverage + 0.06 * precision) * 1000,
    ) / 1000;
    return {
      candidate_type: "token",
      token_positions: [Number(token.position || 0)].filter(Boolean),
      tokens: [token],
      token_indices: [tokenResult.token_index],
      strongs_number: token.strongs_number || null,
      language: token.language || "",
      matched_word_indices: match.word_indices.slice(),
      matched_text: matchedText,
      multiword: match.word_indices.length > 1,
      span_reordered: Boolean(match.reordered),
      coverage: Math.round(coverage * 1000) / 1000,
      precision: Math.round(precision * 1000) / 1000,
      lexical_score: match.lexical_score,
      order_score: match.order_score,
      score,
      state: match.association_type === "verified_edition_mapping" ? "verified_alignment" : "possible_match",
      state_label: match.association_type === "verified_edition_mapping"
        ? STATE_LABELS.verified_alignment
        : STATE_LABELS.possible_match,
      association_type: match.association_type || "probable_lexical_candidate",
      association_label: ASSOCIATION_LABELS[match.association_type || "probable_lexical_candidate"],
      evidence,
      match_kind: match.match_kind,
      source: match.source,
      phrase: match.phrase,
    };
  }

  function adjacentArticleTokenSet(tokenResult, tokenResults, selectionIndices) {
    const baseIndices = tokenResult.best_match?.word_indices || [];
    if (!baseIndices.some((index) => selectionIndices.includes(index))) return [];
    const sets = [];
    const baseToken = tokenResult.token;
    const candidates = tokenResults.filter((other) => other.token_index !== tokenResult.token_index);
    for (const other of candidates) {
      const otherToken = other.token;
      if (String(otherToken.token_reference || "") !== String(baseToken.token_reference || "")) continue;
      const otherMorphology = otherToken.morphology || {};
      const otherPos = String(otherMorphology.part_of_speech || otherToken.part_of_speech || "").toLowerCase();
      const otherHasArticle = otherPos === "article"
        || hasPrefixClass(otherToken, new Set(["definite article", "article"]));
      if (!otherHasArticle) continue;
      if (Math.abs(Number(otherToken.position) - Number(baseToken.position)) !== 1) continue;
      // The article must not itself be a lexical match for the selected words.
      if (other.matches.some((match) => match.word_indices.some((index) => selectionIndices.includes(index)))) {
        continue;
      }
      const tokenSet = [otherToken, baseToken].sort(
        (left, right) => Number(left.position) - Number(right.position),
      );
      sets.push({
        candidate_type: "token_set",
        token_positions: tokenSet.map((token) => Number(token.position)),
        tokens: tokenSet,
        token_indices: [other.token_index, tokenResult.token_index],
        strongs_number: baseToken.strongs_number || null,
        language: baseToken.language || "",
        matched_word_indices: baseIndices.slice(),
        matched_text: tokenResult.best_match.matched_text,
        multiword: baseIndices.length > 1,
        span_reordered: Boolean(tokenResult.best_match.reordered),
        coverage: 1,
        precision: 1,
        lexical_score: Math.round(tokenResult.best_match.lexical_score * 0.87 * 1000) / 1000,
        order_score: tokenResult.best_match.order_score,
        score: Math.round((tokenResult.best_match.lexical_score * 0.87 + tokenResult.best_match.order_score) * 1000) / 1000,
        state: "possible_match",
        state_label: STATE_LABELS.possible_match,
        association_type: "probable_lexical_candidate",
        association_label: ASSOCIATION_LABELS.probable_lexical_candidate,
        evidence: [
          {
            type: "adjacent_article_support",
            label: `Adjacent ${otherToken.surface_form || "article"} (${otherToken.strongs_number || "article"}) is an article or particle next to the matched token; confirm this token set if the article belongs with “${tokenResult.best_match.matched_text || baseToken.surface_form || "the word"}”.`,
            value: 0.87,
            source: "morphology",
          },
        ],
        match_kind: "token_set",
        source: "morphology",
        phrase: tokenResult.best_match.phrase,
      });
    }
    return sets;
  }

  function phraseTokenSetCandidate(tokenResults, selectionIndices, words) {
    if (selectionIndices.length < 2) return [];
    const ordered = selectionIndices
      .map((wordIndex) => {
        const candidates = tokenResults.filter((tokenResult) =>
          tokenResult.matches.some((match) => match.word_indices.includes(wordIndex)));
        candidates.sort((left, right) => (right.best_match?.lexical_score || 0) - (left.best_match?.lexical_score || 0));
        return candidates[0] || null;
      })
      .filter(Boolean);
    const unique = [];
    for (const candidate of ordered) {
      if (!unique.includes(candidate)) unique.push(candidate);
    }
    if (unique.length < 2 || unique.length !== ordered.length) return [];
    if (unique.some((candidate) => candidate.matches.filter((match) =>
      match.word_indices.some((index) => selectionIndices.includes(index))).length === 0)) {
      return [];
    }
    const tokens = unique.map((candidate) => candidate.token);
    const baseScore = unique.reduce(
      (sum, candidate) => sum + (candidate.best_match?.lexical_score || 0),
      0,
    ) / unique.length;
    return [{
      candidate_type: "token_set",
      token_positions: tokens.map((token) => Number(token.position)),
      tokens,
      token_indices: unique.map((candidate) => candidate.token_index),
      strongs_number: null,
      language: tokens[0]?.language || "",
      matched_word_indices: selectionIndices.slice(),
      matched_text: selectionIndices.map((index) => words[index]?.raw || "").join(" "),
      multiword: true,
      span_reordered: false,
      coverage: 1,
      precision: 1,
      lexical_score: Math.round(baseScore * 0.9 * 1000) / 1000,
      order_score: 0,
      score: Math.round(baseScore * 0.9 * 1000) / 1000,
      state: "possible_match",
      state_label: STATE_LABELS.possible_match,
      association_type: "probable_lexical_candidate",
      association_label: ASSOCIATION_LABELS.probable_lexical_candidate,
      evidence: [
        {
          type: "phrase_token_set",
          label: `A set of ${tokens.length} original-language tokens matched different words in the selected phrase. Confirm the set only if each token belongs to the phrase.`,
          value: 0.9,
          source: "lexical_candidates",
        },
      ],
      match_kind: "token_set",
      source: "lexical_candidates",
      phrase: "",
    }];
  }

  function candidateTokensForSelection(input) {
    const tokens = Array.isArray(input?.tokens) ? input.tokens : [];
    const translationText = String(input?.translationText || "");
    const selectionText = String(input?.selectionText || "").trim();
    const editionMappings = Array.isArray(input?.editionMappings) ? input.editionMappings : [];
    const selectionWords = tokenizeEnglish(selectionText);
    const model = alignVerse({
      tokens,
      translationText,
      editionMappings,
      translationId: input?.translationId,
      translationEntry: input?.translationEntry,
      reference: input?.reference,
    });
    const verseWords = model.words.length
      ? model.words.map((word) => ({index: word.index, raw: word.raw, normalized: word.normalized}))
      : [];
    let selectionIndices = findSelectionWordIndices(selectionWords, verseWords);
    let usedModel = model;
    let matchedWords = verseWords;
    if (!selectionIndices.length && selectionWords.length && !verseWords.length) {
      const fallback = matchSelectionWithoutTranslation(tokens, selectionWords);
      usedModel = fallback.model;
      matchedWords = usedModel.words;
      selectionIndices = fallback.wordIndices;
    } else if (!selectionIndices.length && selectionWords.length) {
      // Selection may come from a translation where the verse text did not load.
      const fallback = matchSelectionWithoutTranslation(tokens, selectionWords);
      usedModel = fallback.model;
      matchedWords = usedModel.words;
      selectionIndices = fallback.wordIndices;
    }

    const candidates = [];
    if (selectionIndices.length) {
      for (const tokenResult of usedModel.tokens) {
        for (const match of tokenResult.matches) {
          if (!match.word_indices.some((index) => selectionIndices.includes(index))) continue;
          const candidate = candidateForMatch(
            tokenResult,
            match,
            matchedWords,
            selectionIndices,
            selectionWords,
            tokenResult.token_index,
            usedModel.tokens.length,
          );
          const existingIndex = candidates.findIndex(
            (item) => item.candidate_type === "token"
              && item.token_indices.length === 1
              && item.token_indices[0] === candidate.token_indices[0],
          );
          if (existingIndex >= 0) {
            const existing = candidates[existingIndex];
            const candidateFit = (candidate.coverage || 0) + (candidate.precision || 0);
            const existingFit = (existing.coverage || 0) + (existing.precision || 0);
            const preferCandidate = candidateFit > existingFit
              || (candidateFit === existingFit && candidate.score > existing.score);
            if (preferCandidate) {
              candidates[existingIndex] = candidate;
            }
          } else {
            candidates.push(candidate);
          }
        }
      }
      for (const tokenResult of usedModel.tokens) {
        for (const setCandidate of adjacentArticleTokenSet(tokenResult, usedModel.tokens, selectionIndices)) {
          candidates.push(setCandidate);
        }
      }
      for (const setCandidate of phraseTokenSetCandidate(usedModel.tokens, selectionIndices, matchedWords)) {
        candidates.push(setCandidate);
      }
    }

    candidates.sort((left, right) => {
      if (right.score !== left.score) return right.score - left.score;
      if (right.lexical_score !== left.lexical_score) return right.lexical_score - left.lexical_score;
      if (right.coverage !== left.coverage) return right.coverage - left.coverage;
      const leftPosition = Number(left.token_positions[0] || 0);
      const rightPosition = Number(right.token_positions[0] || 0);
      if (leftPosition !== rightPosition) return leftPosition - rightPosition;
      return String(left.strongs_number || "").localeCompare(String(right.strongs_number || ""));
    });

    const ranked = candidates.map((candidate, index) => ({
      ...candidate,
      rank: index + 1,
    }));

    let status = "no_equivalent";
    let statusLabel = STATE_LABELS.no_equivalent;
    let message = "";
    if (!selectionWords.length) {
      status = "no_equivalent";
      statusLabel = STATE_LABELS.no_equivalent;
      message = "Select an English word or phrase to align with original-language tokens.";
    } else if (!ranked.length) {
      const selectedVerifiedSupplied = selectionIndices.length > 0
        && selectionIndices.every((index) => usedModel.words[index]?.verified_supplied === true);
      if (selectedVerifiedSupplied) {
        status = "supplied";
        statusLabel = STATE_LABELS.supplied;
        message = "A verified edition mapping records this selected word as supplied in this translation.";
      } else {
        status = "unknown_match";
        statusLabel = STATE_LABELS.unknown_match;
        message = "No lexical candidate matched this selection. The match is unknown: PLAISIO has not verified that the word is supplied by the translator or uses wording outside the recorded source renderings.";
      }
    } else {
      const top = ranked[0];
      const plausible = ranked.filter(
        (candidate) => candidate.lexical_score >= top.lexical_score - AMBIGUITY_THRESHOLD
          && candidate.coverage >= top.coverage - 0.01,
      );
      if (top.state === "verified_alignment") {
        status = "verified_alignment";
        statusLabel = STATE_LABELS.verified_alignment;
        message = "A recorded mapping identifies this association.";
      } else if (plausible.length > 1) {
        status = "ambiguous_match";
        statusLabel = STATE_LABELS.ambiguous_match;
        message = "More than one lexical candidate remains plausible. Choose the intended token or token set; PLAISIO does not select one silently.";
      } else {
        status = "possible_match";
        statusLabel = STATE_LABELS.possible_match;
        message = "A probable lexical candidate matched. Confirm it before treating it as the intended token.";
      }
      for (const candidate of ranked) {
        if (candidate.state !== "verified_alignment") {
          candidate.state = status === "ambiguous_match" && candidate.lexical_score >= top.lexical_score - AMBIGUITY_THRESHOLD
            ? "ambiguous_match"
            : "possible_match";
          candidate.state_label = STATE_LABELS[candidate.state];
        }
      }
    }

    return {
      engine_version: ENGINE_VERSION,
      selection_text: selectionText,
      selection_words: selectionWords.map((word) => word.raw),
      selection_word_indices: selectionIndices.slice(),
      matched_words: selectionIndices.length
        ? selectionIndices.map((index) => matchedWords[index]?.raw || "").filter(Boolean)
        : [],
      status,
      status_label: statusLabel,
      message,
      requires_confirmation: status !== "verified_alignment" && status !== "supplied" && selectionWords.length > 0,
      association_type: status === "verified_alignment"
        ? "verified_edition_mapping"
        : (status === "unknown_match"
          ? "unknown_match"
          : (status === "supplied" ? "verified_edition_mapping" : "probable_lexical_candidate")),
      association_label: status === "verified_alignment" || status === "supplied"
        ? ASSOCIATION_LABELS.verified_edition_mapping
        : (status === "unknown_match"
          ? ASSOCIATION_LABELS.unknown_match
          : ASSOCIATION_LABELS.probable_lexical_candidate),
      confidence_note: CONFIDENCE_NOTE,
      versification_assumption: model.versification_assumption,
      candidates: ranked,
      verse_alignments: usedModel,
      tokens: tokens.map((token, index) => ({
        ...tokenSummary(token),
        token_index: index,
        state: usedModel.tokens[index]?.state || "unknown_match",
        state_label: usedModel.tokens[index]?.state_label || STATE_LABELS.unknown_match,
        verified_omission: Boolean(usedModel.tokens[index]?.verified_omission),
        omission_reason: usedModel.tokens[index]?.omission_reason || null,
        unknown_reason: usedModel.tokens[index]?.unknown_reason || null,
      })),
    };
  }

  function renderTokenPhrase(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  return {
    ENGINE_VERSION,
    CONFIDENCE_NOTE,
    STATE_LABELS,
    STATE_DESCRIPTIONS,
    ASSOCIATION_LABELS,
    normalizeEnglishWord,
    tokenizeEnglish,
    wordForms,
    formsOverlap,
    parseGlossPhrases,
    transliterationAliases,
    tokenRenderings,
    editionMappingState,
    isImportedTranslationEntry,
    versificationAssumptionForTranslation,
    alignVerse,
    candidateTokensForSelection,
    renderTokenPhrase,
  };
});
