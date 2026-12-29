/* Interactive interlinear Word Study model and renderer (LX7).
 *
 * Pure presentation and alignment-organization helpers. The module performs no
 * network, storage, or DOM side effects. It consumes verse token payloads from
 * /api/lexicon/verse-tokens, translation text held by the reader, and the LX4
 * alignment model, and returns escaped HTML strings for the compact interlinear
 * and selected-word detail panel.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFLexiconInterlinear = Object.freeze(api);
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const INTERLINEAR_VERSION = "lx7-1";

  const STATE_LABELS = {
    verified_alignment: "Verified alignment",
    user_confirmed: "User-confirmed association",
    possible_match: "Possible match",
    ambiguous_match: "Ambiguous match",
    unknown_match: "Unknown match",
    no_equivalent: "No verified equivalent",
    omitted: "Verified omission",
    supplied: "Verified supplied word",
    unresolved: "Unresolved source gap",
  };

  const LANGUAGE_LABELS = {
    hebrew: "Hebrew",
    aramaic: "Aramaic",
    greek: "Greek",
  };

  const UNMATCHED_STATES = new Set([
    "unknown_match",
    "no_equivalent",
    "omitted",
    "unresolved",
  ]);

  const MORPHOLOGY_KEYS = [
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

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function normalizeLanguage(language) {
    return String(language || "").trim().toLowerCase();
  }

  function languageLabel(language) {
    const normalized = normalizeLanguage(language);
    if (LANGUAGE_LABELS[normalized]) return LANGUAGE_LABELS[normalized];
    if (!normalized) return "";
    return normalized.charAt(0).toUpperCase() + normalized.slice(1);
  }

  function languageAttributes(language) {
    const normalized = normalizeLanguage(language);
    if (normalized === "hebrew" || normalized === "aramaic") {
      return ' lang="he" dir="rtl"';
    }
    if (normalized === "greek") {
      return ' lang="el" dir="ltr"';
    }
    return "";
  }

  function orientationForLanguage(language) {
    const normalized = normalizeLanguage(language);
    return normalized === "hebrew" || normalized === "aramaic" ? "rtl" : "ltr";
  }

  function tokenReference(token, fallbackReference) {
    const direct = String(token && token.token_reference || "").trim();
    if (direct) return direct;
    const book = String(token && (token.token_book || token.book) || "").trim();
    const chapter = Number(token && (token.token_chapter || token.chapter) || 0) || 0;
    const verse = Number(token && (token.token_verse || token.verse) || 0) || 0;
    if (book && chapter && verse) return `${book} ${chapter}:${verse}`;
    return String(fallbackReference || "").trim();
  }

  function tokenPosition(token) {
    const value = Number(token && (token.position != null ? token.position : token.word_position));
    return Number.isFinite(value) ? value : 0;
  }

  function tokenIdentity(token, fallbackReference) {
    const reference = tokenReference(token, fallbackReference) || "verse";
    return `${reference}|${tokenPosition(token)}|${normalizeLanguage(token && token.language)}`;
  }

  function shortReference(reference, baseReference) {
    const tokenMatch = String(reference || "").trim().match(/^(.+?)\s+(\d+):(\d+)$/);
    const baseMatch = String(baseReference || "").trim().match(/^(.+?)\s+(\d+):(\d+)$/);
    if (!tokenMatch) return String(reference || "");
    if (baseMatch && tokenMatch[1].trim().toLowerCase() === baseMatch[1].trim().toLowerCase()) {
      return `${tokenMatch[2]}:${tokenMatch[3]}`;
    }
    return String(reference || "");
  }

  function resolutionStatusLabel(token) {
    const status = normalizeLanguage(token && token.resolution_status);
    if (status === "resolved") return "Verified lexical identity";
    if (status === "prefix_or_particle") return "Prefix or particle — no Strong's entry";
    if (status === "source_gap") {
      const reason = token && token.resolution_reason
        ? ` (${String(token.resolution_reason).replaceAll("_", " ")})`
        : "";
      return `Source gap — unresolved${reason}`;
    }
    if (!status) return "Verified lexical identity";
    return status.replaceAll("_", " ");
  }

  function alignmentStateLabel(state, providedLabel) {
    if (providedLabel) return String(providedLabel);
    return STATE_LABELS[String(state || "")] || String(state || "Unknown match");
  }

  function morphologySummary(morphology) {
    const morphologyObject = morphology && typeof morphology === "object" ? morphology : {};
    const parts = MORPHOLOGY_KEYS
      .map((key) => morphologyObject[key])
      .filter((value) => value != null && String(value).trim());
    return parts.length ? parts.join(", ") : "";
  }

  function plainMorphology(token) {
    const explanation = token && token.morphology_explanation;
    if (explanation && typeof explanation === "object") {
      const plain = String(explanation.plain_language || "").trim();
      if (plain) return plain;
      const summary = String(explanation.summary || "").trim();
      if (summary) return summary;
    }
    return "";
  }

  function tokenGloss(token) {
    const candidates = [
      token && token.short_definition,
      token && token.gloss,
      token && token.lexical_entry && token.lexical_entry.short_definition,
      token && token.definition,
      token && token.lexical_entry && token.lexical_entry.definition,
    ];
    for (const candidate of candidates) {
      const text = String(candidate || "").trim();
      if (text) return text;
    }
    return "";
  }

  function strongsForToken(token) {
    const status = normalizeLanguage(token && token.resolution_status);
    if (status === "source_gap") return "";
    return String(token && token.strongs_number || "").trim();
  }

  function matchedText(match) {
    if (!match) return "";
    return String(match.matched_text || "").replace(/\s+/g, " ").trim();
  }

  function isOriginalOrder(language) {
    return orientationForLanguage(language) === "rtl";
  }

  function buildVerseModel(input = {}) {
    const payload = input.payload && typeof input.payload === "object" ? input.payload : {};
    const alignment = input.alignment && typeof input.alignment === "object" ? input.alignment : {};
    const tokens = Array.isArray(payload.tokens) ? payload.tokens.filter(Boolean) : [];
    const rawWords = Array.isArray(alignment.words) ? alignment.words : [];
    const translationText = String(input.translationText || "");
    // The LX4 alignment engine returns word rows without character offsets.
    // Recover them sequentially so punctuation, spacing, and verse boundaries
    // come from the displayed translation text itself.
    let offsetCursor = 0;
    const words = rawWords.map((word) => {
      if (!word || typeof word !== "object") return word;
      if (Number.isFinite(word.start) && Number.isFinite(word.end)) {
        offsetCursor = Math.max(offsetCursor, Number(word.end));
        return word;
      }
      const raw = String(word.raw || "");
      if (!raw || !translationText) return word;
      let index = translationText.indexOf(raw, offsetCursor);
      if (index < 0) index = translationText.toLowerCase().indexOf(raw.toLowerCase(), offsetCursor);
      if (index < 0) return word;
      offsetCursor = index + raw.length;
      return {...word, start: index, end: offsetCursor};
    });
    const reference = String(
      input.reference
      || payload.requested_reference
      || payload.reference
      || `${payload.book || input.book || ""} ${payload.chapter || input.chapter || ""}:${payload.verse || input.verse || ""}`,
    ).trim();
    const verseNumber = Number(payload.verse || input.verse || 0) || 0;
    const book = String(payload.book || input.book || "").trim();
    const chapter = Number(payload.chapter || input.chapter || 0) || 0;
    const translationId = String(input.translationId || "").trim();

    const alignmentTokens = Array.isArray(alignment.tokens) ? alignment.tokens : [];
    const entries = tokens.map((token, index) => {
      const result = alignmentTokens[index] && typeof alignmentTokens[index] === "object"
        ? alignmentTokens[index]
        : {};
      const state = String(result.state || "unknown_match");
      const bestMatch = result.best_match && typeof result.best_match === "object"
        ? result.best_match
        : null;
      return {
        tokenIndex: index,
        token,
        result,
        state,
        stateLabel: alignmentStateLabel(state, result.state_label),
        matches: Array.isArray(result.matches) ? result.matches : [],
        bestMatch,
        identity: tokenIdentity(token, reference),
        reference: tokenReference(token, reference),
        language: normalizeLanguage(token.language),
      };
    });

    const placements = [];
    const placedTokenIndices = new Set();
    for (const entry of entries) {
      const match = entry.bestMatch;
      if (!match || !Array.isArray(match.word_indices) || !match.word_indices.length) continue;
      if (UNMATCHED_STATES.has(entry.state)) continue;
      const indices = match.word_indices
        .map((value) => Number(value))
        .filter((value) => Number.isInteger(value) && value >= 0 && value < words.length);
      if (!indices.length) continue;
      const start = Math.min(...indices);
      const end = Math.max(...indices);
      let placement = placements.find((item) => item.start === start && item.end === end);
      if (!placement) {
        placement = {start, end, entries: []};
        placements.push(placement);
      }
      placement.entries.push({entry, match});
    }
    placements.sort((left, right) => left.start - right.start || left.end - right.end);

    function wordSlice(startWord, endWord) {
      const first = words[startWord];
      const last = words[endWord];
      if (
        translationText
        && first
        && last
        && Number.isFinite(first.start)
        && Number.isFinite(last.end)
        && first.start >= 0
        && last.end >= first.start
        && last.end <= translationText.length
      ) {
        return translationText.slice(first.start, last.end);
      }
      return words.slice(startWord, endWord + 1).map((word) => word.raw || "").join(" ");
    }

    function candidatesForSpan(startWord, endWord, tokenEntries) {
      const candidateIndices = new Set();
      for (let index = startWord; index <= endWord; index += 1) {
        const list = Array.isArray(words[index] && words[index].candidate_token_indices)
          ? words[index].candidate_token_indices
          : [];
        for (const candidateIndex of list) {
          const numeric = Number(candidateIndex);
          if (Number.isInteger(numeric) && numeric >= 0 && numeric < tokenEntries.length) {
            candidateIndices.add(numeric);
          }
        }
      }
      if (!candidateIndices.size) {
        for (const entry of tokenEntries) {
          const hasSpanMatch = entry.matches.some((match) =>
            Array.isArray(match.word_indices)
            && match.word_indices.some((wordIndex) => {
              const numeric = Number(wordIndex);
              return numeric >= startWord && numeric <= endWord;
            }),
          );
          if (hasSpanMatch) candidateIndices.add(entry.tokenIndex);
        }
      }
      return candidateIndices;
    }

    function groupState(tokensInGroup, candidateCount, startWord) {
      if (tokensInGroup.length > 1) {
        return tokensInGroup.some((item) => item.entry.state === "verified_alignment")
          ? "verified_alignment"
          : "ambiguous_match";
      }
      if (tokensInGroup.length === 1) return tokensInGroup[0].entry.state;
      const wordState = words[startWord] && words[startWord].state;
      if (wordState === "supplied" || wordState === "omitted") return wordState;
      if (candidateCount > 0) return "ambiguous_match";
      return "unknown_match";
    }

    function relationshipFor(startWord, endWord, tokensInGroup) {
      const phrase = endWord > startWord;
      if (phrase && tokensInGroup.length > 1) return "many-to-many";
      if (phrase) return "one-to-many";
      if (tokensInGroup.length > 1) return "many-to-one";
      if (!tokensInGroup.length) return "unmapped";
      return "one-to-one";
    }

    function makeGroup(startWord, endWord, tokensInGroup) {
      const candidateIndices = candidatesForSpan(startWord, endWord, entries);
      const sortedTokens = tokensInGroup.slice().sort((left, right) => left.entry.tokenIndex - right.entry.tokenIndex);
      const state = groupState(sortedTokens, candidateIndices.size, startWord);
      return {
        kind: endWord > startWord ? "phrase" : "word",
        startWord,
        endWord,
        text: wordSlice(startWord, endWord),
        state,
        stateLabel: alignmentStateLabel(state),
        candidateCount: candidateIndices.size,
        tokens: sortedTokens,
        relationship: relationshipFor(startWord, endWord, sortedTokens),
        verseReference: reference,
        translationId,
      };
    }

    const groups = [];
    let cursorWord = 0;
    while (cursorWord < words.length) {
      let phrasePlacement = null;
      for (const placement of placements) {
        if (placement.start === cursorWord && placement.end > cursorWord) {
          if (!phrasePlacement || placement.end > phrasePlacement.end) phrasePlacement = placement;
        }
      }
      const start = phrasePlacement ? phrasePlacement.start : cursorWord;
      const end = phrasePlacement ? phrasePlacement.end : cursorWord;
      const contained = [];
      for (const placement of placements) {
        if (placement.start >= start && placement.start <= end && placement.end <= end) {
          for (const item of placement.entries) {
            if (!placedTokenIndices.has(item.entry.tokenIndex)) {
              contained.push(item);
              placedTokenIndices.add(item.entry.tokenIndex);
            }
          }
        }
      }
      groups.push(makeGroup(start, end, contained));
      cursorWord = end + 1;
    }
    // Any placement that overlapped an already-created group stays visible
    // rather than being silently dropped.
    for (const placement of placements) {
      for (const item of placement.entries) {
        if (placedTokenIndices.has(item.entry.tokenIndex)) continue;
        const target = groups.find((group) => placement.start >= group.startWord && placement.start <= group.endWord);
        if (target) {
          target.tokens.push(item);
          target.tokens.sort((left, right) => left.entry.tokenIndex - right.entry.tokenIndex);
          target.candidateCount = candidatesForSpan(target.startWord, target.endWord, entries).size;
          target.state = groupState(target.tokens, target.candidateCount, target.startWord);
          target.stateLabel = alignmentStateLabel(target.state);
          target.relationship = relationshipFor(target.startWord, target.endWord, target.tokens);
          placedTokenIndices.add(item.entry.tokenIndex);
        }
      }
    }

    const unmatched = entries.filter((entry, index) =>
      UNMATCHED_STATES.has(entry.state) || !placedTokenIndices.has(index),
    );

    const original = entries.map((entry) => {
      const match = entry.bestMatch;
      const rendering = matchedText(match);
      const reordered = Boolean(match && match.reordered);
      const multiword = Boolean(match && (match.multiword || (match.word_indices || []).length > 1));
      return {
        entry,
        match,
        rendering,
        reordered,
        multiword,
      };
    });

    const versification = payload.versification && typeof payload.versification === "object"
      ? payload.versification
      : {};
    const canAlign = versification.can_align !== false && tokens.length > 0;
    const direction = entries.length
      ? orientationForLanguage(entries[0].language)
      : "ltr";

    return {
      reference,
      requestedReference: String(payload.requested_reference || reference),
      book,
      chapter,
      verse: verseNumber,
      translationId,
      payload,
      alignment,
      tokens,
      entries,
      words,
      translationText,
      versification,
      canAlign,
      direction,
      translation: {groups, unmatched},
      original,
    };
  }

  function buildPassageModel(verses) {
    const list = Array.isArray(verses) ? verses.filter(Boolean) : [];
    return {
      verses: list,
      references: list.map((verse) => verse.reference),
    };
  }

  function isConfirmed(entry, options) {
    const confirmed = options && options.confirmedIdentities;
    if (!confirmed) return false;
    if (typeof confirmed.has === "function") return confirmed.has(entry.identity);
    if (Array.isArray(confirmed)) return confirmed.includes(entry.identity);
    return false;
  }

  function tokenMarker(entry, options, context) {
    const markers = [];
    if (entry.state === "ambiguous_match" || (context === "unmatched" && entry.state === "ambiguous_match")) {
      markers.push("?");
    }
    if (entry.state === "unresolved" || entry.state === "unknown_match" || entry.state === "no_equivalent" || entry.state === "omitted") {
      markers.push("!");
    }
    if (entry.bestMatch && entry.bestMatch.reordered) markers.push("↕");
    if (isConfirmed(entry, options)) markers.push("✓");
    return Array.from(new Set(markers)).join(" ");
  }

  function renderTokenChip(entry, model, options = {}, context = "translation") {
    const token = entry.token || {};
    const language = normalizeLanguage(token.language);
    const attrs = languageAttributes(language);
    const strongs = strongsForToken(token);
    const displayForm = String(token.surface_form || token.lemma || "word");
    const statusLabel = resolutionStatusLabel(token);
    const stateLabel = entry.stateLabel;
    const reference = entry.reference || model.reference;
    const referenceDiffers = reference && model.reference && reference !== model.reference;
    const selected = options.selectedIdentity === entry.identity;
    const confirmed = isConfirmed(entry, options);
    const markers = tokenMarker(entry, options, context);
    const position = tokenPosition(token);
    const tokenRefLabel = referenceDiffers ? shortReference(reference, model.reference) : "";
    const relation = options.relationship || "";
    const reordered = Boolean(entry.bestMatch && entry.bestMatch.reordered);
    const multiword = Boolean(entry.bestMatch && (entry.bestMatch.multiword || (entry.bestMatch.word_indices || []).length > 1));
    const stateText = stateLabel;
    const originalRenderingHtml = options.originalRenderingHtml || "";
    const showStateLabel = Boolean(options.showStateLabel);
    const ariaParts = [
      displayForm,
      strongs ? `Strong's ${strongs}` : statusLabel,
      languageLabel(language),
      `lexical identity: ${statusLabel}`,
      `alignment: ${stateLabel}`,
      reordered ? "reordered candidate" : "",
      multiword ? "multiword rendering" : "",
      reference,
      position ? `word position ${position}` : "",
      selected ? "selected" : "",
      confirmed ? "user-confirmed association" : "",
    ].filter(Boolean);
    const metaParts = [
      strongs,
      statusLabel,
      token.lemma ? `Lemma: ${token.lemma}` : "",
      token.transliteration ? `Transliteration: ${token.transliteration}` : "",
      reference,
      position ? `Word position: ${position}` : "",
      entry.stateLabel ? `Alignment: ${entry.stateLabel}` : "",
    ].filter(Boolean);
    const classes = [
      "interlinear-token",
      context === "original" ? "interlinear-original-unit" : "",
      context === "unmatched" ? "interlinear-unmatched-token" : "",
      selected ? "is-selected" : "",
      confirmed ? "is-user-confirmed" : "",
      reordered ? "is-reordered" : "",
    ].filter(Boolean).join(" ");
    const dataAttrs = [
      `data-testid="word-study-token-choice"`,
      `data-interlinear-token="true"`,
      `data-token-identity="${escapeHtml(entry.identity)}"`,
      `data-word-position="${escapeHtml(position || "")}"`,
      `data-word-study-position="${escapeHtml(position || "")}"`,
      `data-word-study-book="${escapeHtml(token.token_book || model.book || "")}"`,
      `data-word-study-chapter="${escapeHtml(token.token_chapter || model.chapter || "")}"`,
      `data-word-study-verse="${escapeHtml(token.token_verse || model.verse || "")}"`,
      `data-word-study-language="${escapeHtml(language)}"`,
      `data-word-study-surface="${escapeHtml(token.surface_form || "")}"`,
      `data-word-study-lemma="${escapeHtml(token.lemma || "")}"`,
      `data-word-study-strongs="${escapeHtml(strongs)}"`,
      `data-language="${escapeHtml(language)}"`,
      `data-strongs="${escapeHtml(strongs)}"`,
      `data-reference="${escapeHtml(model.reference)}"`,
      `data-token-reference="${escapeHtml(reference)}"`,
      `data-alignment-state="${escapeHtml(entry.state)}"`,
      `data-resolution-status="${escapeHtml(normalizeLanguage(token.resolution_status))}"`,
      `data-reordered="${reordered ? "true" : "false"}"`,
      `data-multiword="${multiword ? "true" : "false"}"`,
      relation ? `data-relationship="${escapeHtml(relation)}"` : "",
      selected ? 'data-selected="true"' : "",
      confirmed ? 'data-user-confirmed="true"' : "",
      `aria-pressed="${selected ? "true" : "false"}"`,
    ].filter(Boolean).join(" ");
    const visibleMarkers = markers
      ? `<span class="interlinear-token-marker" aria-hidden="true">${escapeHtml(markers)}</span>`
      : "";
    const stateLine = showStateLabel
      ? `<span class="interlinear-token-state" data-token-state="${escapeHtml(entry.state)}">${escapeHtml(stateText)}</span>`
      : "";
    const refLine = tokenRefLabel
      ? `<span class="interlinear-token-ref" title="${escapeHtml(reference)}">${escapeHtml(tokenRefLabel)}</span>`
      : "";
    return `
      <button type="button" class="${classes}" ${dataAttrs} aria-label="${escapeHtml(ariaParts.join(", "))}">
        <span class="interlinear-token-form"${attrs}>${escapeHtml(displayForm)}</span>
        ${visibleMarkers}
        ${originalRenderingHtml}
        ${stateLine}
        ${refLine}
        <span class="visually-hidden interlinear-token-accessible-meta">${escapeHtml(metaParts.join(" · "))}</span>
      </button>
    `;
  }

  function originalStateText(item) {
    const state = item.entry.state;
    const labels = [];
    if (state === "unresolved") labels.push("Unresolved source gap");
    else if (state === "unknown_match") labels.push("No supported English match");
    else if (state === "no_equivalent") labels.push("No verified equivalent");
    else if (state === "omitted") labels.push("Verified omission");
    else if (state === "supplied") labels.push("Verified supplied word");
    else if (state === "verified_alignment") labels.push("Verified alignment");
    else if (state === "ambiguous_match") labels.push("Ambiguous candidate");
    else if (state === "possible_match") labels.push("Probable candidate");
    if (item.reordered) labels.push("Reordered (heuristic)");
    if (item.multiword) labels.push("Multiword rendering");
    return labels.join(" · ");
  }

  function candidateTokensForSpan(model, startWord, endWord) {
    if (!model || !Array.isArray(model.entries) || !Array.isArray(model.words)) return [];
    const start = Number(startWord);
    const end = Number(endWord == null ? start : endWord);
    if (!Number.isFinite(start) || !Number.isFinite(end)) return [];
    const candidateIndices = new Set();
    for (let index = start; index <= end; index += 1) {
      const word = model.words[index];
      const list = Array.isArray(word && word.candidate_token_indices) ? word.candidate_token_indices : [];
      for (const candidateIndex of list) {
        const numeric = Number(candidateIndex);
        if (Number.isInteger(numeric) && numeric >= 0 && numeric < model.entries.length) candidateIndices.add(numeric);
      }
    }
    const candidates = [];
    for (const entry of model.entries) {
      const matchingSpanMatches = entry.matches.filter((match) =>
        Array.isArray(match.word_indices)
        && match.word_indices.some((wordIndex) => {
          const numeric = Number(wordIndex);
          return numeric >= start && numeric <= end;
        }),
      );
      if (candidateIndices.has(entry.tokenIndex) || matchingSpanMatches.length) {
        const exactMatch = matchingSpanMatches.find((match) => {
          const indices = (match.word_indices || []).map((value) => Number(value));
          return Math.min(...indices) === start && Math.max(...indices) === end;
        });
        const overlapping = [...matchingSpanMatches].sort((left, right) => {
          const leftRange = Math.min(...(left.word_indices || []).map(Number));
          const rightRange = Math.min(...(right.word_indices || []).map(Number));
          if (leftRange === rightRange) return Number(right.score || 0) - Number(left.score || 0);
          return Math.abs(leftRange - start) - Math.abs(rightRange - start);
        })[0];
        const match = exactMatch || overlapping || entry.bestMatch || null;
        const spanScore = match
          ? Number(match.score || 0)
          : Number(entry.bestMatch && entry.bestMatch.score || 0);
        candidates.push({
          entry,
          match,
          exactSpan: Boolean(exactMatch),
          score: spanScore,
        });
      }
    }
    candidates.sort((left, right) => {
      if (left.exactSpan !== right.exactSpan) return left.exactSpan ? -1 : 1;
      if (right.score !== left.score) return right.score - left.score;
      return left.entry.tokenIndex - right.entry.tokenIndex;
    });
    return candidates;
  }

  function renderTokenRow(tokens, model, options) {
    if (!tokens.length) return "";
    return `<span class="interlinear-token-row">${tokens.map((item) =>
      renderTokenChip(item.entry, model, {
        ...options,
        relationship: options.relationship,
      }, "translation"),
    ).join("")}</span>`;
  }

  function groupAssociated(group, options) {
    const span = options && options.selectedSpan;
    if (!span || !span.reference || span.reference !== group.verseReference) return false;
    const indices = Array.isArray(span.wordIndices) ? span.wordIndices : span.word_indices;
    if (!Array.isArray(indices) || !indices.length) return false;
    return indices.some((value) => {
      const numeric = Number(value);
      return numeric >= group.startWord && numeric <= group.endWord;
    });
  }

  function isChooserTarget(group, options) {
    const target = options && options.chooserTarget;
    if (!target || !target.reference || target.reference !== group.verseReference) return false;
    return target.startWord === group.startWord && target.endWord === group.endWord;
  }

  function wordAriaLabel(group, options) {
    const label = group.kind === "phrase" ? "English phrase" : "English word";
    const text = group.text.trim();
    const candidateCount = Number(group.candidateCount || 0);
    if (candidateCount > 1) {
      return `${label} “${text}”. ${candidateCount} possible original-language candidates. Choose a candidate to confirm.`;
    }
    if (candidateCount === 1) {
      return `${label} “${text}”. One probable original-language candidate. Select to see lexical details.`;
    }
    if (group.state === "supplied") return `${label} “${text}”. Verified supplied word.`;
    if (group.state === "omitted") return `${label} “${text}”. Verified omission.`;
    return `${label} “${text}”. Unmapped; no supported original-language candidate.`;
  }

  function renderWordGroup(group, model, options = {}) {
    const associated = groupAssociated(group, options);
    const chooserTarget = isChooserTarget(group, options);
    const tokensHtml = renderTokenRow(group.tokens, model, {
      ...options,
      relationship: group.relationship,
    });
    const mapped = group.tokens.length > 0;
    let marker = "";
    if (!mapped) {
      if (group.state === "supplied") {
        marker = `<span class="interlinear-word-marker interlinear-word-marker--supplied" aria-hidden="true">supplied</span>`;
      } else if (group.state === "omitted") {
        marker = `<span class="interlinear-word-marker interlinear-word-marker--omitted" aria-hidden="true">omitted</span>`;
      } else if (Number(group.candidateCount || 0) > 0) {
        marker = `<span class="interlinear-word-marker" aria-hidden="true" title="${escapeHtml(`${group.candidateCount} possible original-language candidate${group.candidateCount === 1 ? "" : "s"}`)}">?</span>`;
      } else {
        marker = `<span class="interlinear-word-marker interlinear-word-marker--unmapped" aria-hidden="true">unmapped</span>`;
      }
    }
    const classes = [
      "interlinear-group",
      mapped ? "has-tokens" : "is-unmapped",
      associated ? "is-associated-span" : "",
      chooserTarget ? "is-chooser-target" : "",
      group.kind === "phrase" ? "is-phrase" : "",
    ].filter(Boolean).join(" ");
    const selectedWord = associated && options.selectedSpan ? "true" : "false";
    return `
      <span class="${classes}"
        data-interlinear-group="true"
        data-reference="${escapeHtml(group.verseReference)}"
        data-group-kind="${escapeHtml(group.kind)}"
        data-word-start="${escapeHtml(group.startWord)}"
        data-word-end="${escapeHtml(group.endWord)}"
        data-mapping-state="${escapeHtml(group.state)}"
        data-relationship="${escapeHtml(group.relationship)}"
        data-candidate-count="${escapeHtml(group.candidateCount)}"
        data-associated="${selectedWord}"
        data-has-tokens="${mapped ? "true" : "false"}">
        ${tokensHtml}
        <span class="interlinear-word-row">
          <button type="button" class="interlinear-word word-study-english-word"
            data-testid="word-study-english-word"
            data-interlinear-word="true"
            data-reference="${escapeHtml(group.verseReference)}"
            data-word-index="${escapeHtml(group.startWord)}"
            data-word-end="${escapeHtml(group.endWord)}"
            data-mapping-state="${escapeHtml(group.state)}"
            data-relationship="${escapeHtml(group.relationship)}"
            data-candidate-count="${escapeHtml(group.candidateCount)}"
            data-associated="${selectedWord}"
            aria-label="${escapeHtml(wordAriaLabel(group, options))}">${escapeHtml(group.text)}</button>
          ${marker}
        </span>
      </span>
    `;
  }

  function renderTranslationFlow(model, options) {
    const groups = model.translation.groups;
    if (!groups.length) return "";
    let html = "";
    let cursor = 0;
    let lastEnd = null;
    let usedOffsets = false;
    for (const group of groups) {
      const first = model.words[group.startWord];
      const last = model.words[group.endWord];
      const hasOffsets = Boolean(
        model.translationText
        && first
        && last
        && Number.isFinite(first.start)
        && Number.isFinite(last.end)
        && first.start >= 0
        && last.end >= first.start
        && last.end <= model.translationText.length,
      );
      if (hasOffsets) {
        usedOffsets = true;
        if (first.start > cursor) {
          html += `<span class="interlinear-text-gap">${escapeHtml(model.translationText.slice(cursor, first.start))}</span>`;
        }
        cursor = last.end;
      } else if (lastEnd != null) {
        html += `<span class="interlinear-text-gap"> </span>`;
      }
      html += renderWordGroup(group, model, options);
      lastEnd = group.endWord;
    }
    if (usedOffsets && model.translationText && cursor < model.translationText.length) {
      html += `<span class="interlinear-text-gap">${escapeHtml(model.translationText.slice(cursor))}</span>`;
    }
    return `<div class="interlinear-flow interlinear-flow--translation" data-interlinear-flow="translation" lang="en" dir="ltr">${html}</div>`;
  }

  function renderOriginalFlow(model, options) {
    const items = model.original;
    if (!items.length) return "";
    const direction = model.direction === "rtl" ? "rtl" : "ltr";
    const language = items[0] && items[0].entry.language;
    const flowAttrs = direction === "rtl" ? ' lang="he" dir="rtl"' : ' lang="el" dir="ltr"';
    const html = items.map((item) => {
      const rendering = item.rendering;
      const stateText = originalStateText(item);
      const selected = Boolean(options.selectedIdentity && options.selectedIdentity === item.entry.identity);
      const renderingHtml = rendering
        ? `<span class="interlinear-original-rendering${selected ? " is-associated-rendering" : ""}" lang="en" dir="ltr">${escapeHtml(rendering)}</span>`
        : `<span class="interlinear-original-rendering interlinear-original-rendering--none${selected ? " is-associated-rendering" : ""}" lang="en" dir="ltr">No English rendering</span>`;
      const stateLine = stateText && item.reordered
        ? `<span class="interlinear-original-state" data-token-state="${escapeHtml(item.entry.state)}">${escapeHtml(stateText)}</span>`
        : (!rendering || ["unresolved", "unknown_match", "no_equivalent", "omitted", "supplied", "verified_alignment"].includes(item.entry.state))
          ? `<span class="interlinear-original-state" data-token-state="${escapeHtml(item.entry.state)}">${escapeHtml(stateText)}</span>`
          : "";
      return renderTokenChip(item.entry, model, {
        ...options,
        relationship: "original-order",
        originalRenderingHtml: `${renderingHtml}${stateLine}`,
      }, "original");
    }).join("");
    return `<div class="interlinear-flow interlinear-flow--original" data-interlinear-flow="original" data-order-direction="${escapeHtml(direction)}"${flowAttrs}>${html}</div>`;
  }

  function renderUnmatchedTokens(model, options) {
    const unmatched = model.translation.unmatched;
    if (!unmatched.length) return "";
    const items = unmatched.map((entry) => renderTokenChip(entry, model, {
      ...options,
      relationship: "unmatched",
      showStateLabel: true,
    }, "unmatched")).join("");
    return `
      <section class="interlinear-unmatched" data-interlinear-unmatched="true" aria-label="${escapeHtml(`${model.reference} unmatched original-language tokens`)}">
        <h4 class="interlinear-unmatched-heading">Unmatched original-language tokens</h4>
        <p class="interlinear-unmatched-note">These tokens have no supported English association in the selected translation. They remain available for study and are not discarded.</p>
        <div class="interlinear-unmatched-list">${items}</div>
      </section>
    `;
  }

  function renderVerseBlock(model, options = {}) {
    const order = options.order === "original" ? "original" : "translation";
    const versification = model.versification || {};
    const status = String(versification.status || "mapped");
    const notice = String(versification.notice || "").trim();
    const translationSuffix = model.translationId ? ` · ${model.translationId.toUpperCase()}` : "";
    const shouldShowNotice = Boolean(notice) && status !== "mapped";
    const noticeHtml = shouldShowNotice
      ? `<p class="interlinear-versification-notice" data-testid="interlinear-versification-notice" data-versification-status="${escapeHtml(status)}" role="note">${escapeHtml(notice)}</p>`
      : "";
    const plainText = String(model.translationText || "").trim();
    let bodyHtml = "";
    if (!model.canAlign) {
      const gapMessage = notice
        || (status === "edition_gap" || status === "no_equivalent"
          ? `${model.reference} has no equivalent original-language tokens in the imported dataset. No token alignment is asserted.`
          : `${model.reference} has no original-language tokens available for alignment.`);
      bodyHtml = `
        <p class="interlinear-empty" data-interlinear-empty="true" data-versification-status="${escapeHtml(status)}">${escapeHtml(gapMessage)}</p>
        ${plainText ? `<p class="interlinear-gap-translation" lang="en" dir="ltr">${escapeHtml(plainText)}</p>` : ""}
        ${renderUnmatchedTokens(model, options)}
      `;
    } else {
      const flowHtml = order === "original"
        ? renderOriginalFlow(model, options)
        : renderTranslationFlow(model, options);
      bodyHtml = `${flowHtml}${renderUnmatchedTokens(model, options)}`;
    }
    const directionLabel = model.direction === "rtl" ? "Right to left" : "Left to right";
    return `
      <section class="interlinear-verse" data-interlinear-verse="true" data-reference="${escapeHtml(model.reference)}" data-versification-status="${escapeHtml(status)}" data-token-count="${escapeHtml(model.tokens.length)}">
        <header class="interlinear-verse-header">
          <h3>${escapeHtml(model.reference)}${escapeHtml(translationSuffix)}</h3>
          <span class="interlinear-verse-meta">${escapeHtml(directionLabel)}${status !== "mapped" ? ` · ${escapeHtml(status.replaceAll("_", " "))}` : ""}</span>
        </header>
        ${noticeHtml}
        ${bodyHtml}
      </section>
    `;
  }

  function renderInterlinear({verses = [], order = "translation", selectedIdentity = "", selectedSpan = null, chooserTarget = null, confirmedIdentities = null} = {}) {
    const list = Array.isArray(verses) ? verses.filter(Boolean) : [];
    const options = {order, selectedIdentity, selectedSpan, chooserTarget, confirmedIdentities};
    if (!list.length) {
      return `<div class="interlinear-verses" data-interlinear-verses><p class="empty">Select a verse to load an interlinear display.</p></div>`;
    }
    return `<div class="interlinear-verses" data-interlinear-verses>${list.map((verse) => renderVerseBlock(verse, options)).join("")}</div>`;
  }

  function renderSelectedDetailBasic(token, context = {}) {
    const safeToken = token && typeof token === "object" ? token : {};
    const language = normalizeLanguage(safeToken.language);
    const attrs = languageAttributes(language);
    const strongs = strongsForToken(safeToken);
    const statusLabel = resolutionStatusLabel(safeToken);
    const isSourceGap = normalizeLanguage(safeToken.resolution_status) === "source_gap";
    const morphology = morphologySummary(safeToken.morphology);
    const plain = plainMorphology(safeToken);
    const gloss = tokenGloss(safeToken);
    const lexicalEntry = safeToken.lexical_entry && typeof safeToken.lexical_entry === "object"
      ? safeToken.lexical_entry
      : {};
    const entryId = lexicalEntry.source_entry_id || lexicalEntry.id || safeToken.lexicon_entry_id || "";
    const reference = tokenReference(safeToken, context.reference);
    const referenceParts = String(reference || "").match(/^(.+?)\s+(\d+):(\d+)$/);
    const referenceAttrs = referenceParts
      ? ` data-lexicon-book="${escapeHtml(referenceParts[1].trim())}" data-lexicon-chapter="${escapeHtml(referenceParts[2])}" data-lexicon-verse="${escapeHtml(referenceParts[3])}"`
      : "";
    const facts = [
      ["Original Word", safeToken.surface_form || "", attrs],
      ["Lemma", safeToken.lemma || "", attrs],
      ["Transliteration", safeToken.transliteration || "", ""],
      ["Language", languageLabel(language), ""],
      ["Strong's", strongs, ""],
      ["Morphology", morphology || safeToken.morphology_code || "", ""],
    ].filter(([, value]) => String(value || "").trim());
    const actions = strongs && language && !isSourceGap
      ? `<div class="word-study-entry-actions">
          <button type="button" class="secondary" data-open-lexical-entry data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-lexicon-entry-id="${escapeHtml(entryId)}"${referenceAttrs} data-testid="word-study-open-entry">Open lexical entry</button>
          <button type="button" class="secondary" data-open-lexicon-concordance data-lexicon-language="${escapeHtml(language)}" data-lexicon-strongs="${escapeHtml(strongs)}" data-testid="word-study-open-concordance">View concordance</button>
        </div>`
      : `<p class="word-study-order-note">${escapeHtml(statusLabel)}. No lexical entry action is asserted for this token.</p>`;
    const glossHtml = gloss
      ? `<p class="word-study-basic-gloss" data-interlinear-basic-gloss>${escapeHtml(gloss)}</p>`
      : "";
    const plainHtml = plain
      ? `<section class="interlinear-basic-morphology-section">
          <h3>Plain-language morphology</h3>
          <p class="word-study-basic-morphology" data-interlinear-basic-morphology>${escapeHtml(plain)}</p>
        </section>`
      : "";
    const statusHtml = `<p class="interlinear-basic-status" data-token-resolution-status="${escapeHtml(normalizeLanguage(safeToken.resolution_status))}">${escapeHtml(statusLabel)}</p>`;
    return `
      <div class="word-study-reader interlinear-detail-basic" data-interlinear-basic-detail="true">
        <div class="word-study-facts">
          ${facts.map(([label, value, factAttrs]) => `
            <div class="word-study-fact">
              <span>${escapeHtml(label)}</span>
              <strong${factAttrs || ""}>${escapeHtml(value)}</strong>
            </div>
          `).join("")}
        </div>
        ${glossHtml}
        ${plainHtml}
        ${statusHtml}
        ${actions}
        ${strongs && language && !isSourceGap ? `<p class="word-study-order-note interlinear-detail-loading" role="status">Loading expanded scholarly detail…</p>` : ""}
      </div>
    `;
  }

  function renderCandidateChooser({wordGroup = null, candidates = [], model = null, wordText = ""} = {}) {
    const reference = wordGroup && wordGroup.verseReference || (model && model.reference) || "";
    const startWord = wordGroup && wordGroup.startWord;
    const endWord = wordGroup && wordGroup.endWord;
    const text = String(wordText || (wordGroup && wordGroup.text) || "").trim();
    const cancelButton = `<button type="button" class="secondary interlinear-chooser-cancel" data-interlinear-chooser-cancel="true" data-testid="interlinear-chooser-cancel">Cancel</button>`;
    if (!candidates.length) {
      return `
        <div class="interlinear-chooser-content" data-interlinear-chooser-content data-reference="${escapeHtml(reference)}">
          <div class="interlinear-chooser-head">
            <h3>No supported candidate for “${escapeHtml(text)}”</h3>
            <p class="interlinear-chooser-note">PLAISIO does not infer an original-language token from English word position. This English word is shown as unmapped. Unmatched original-language tokens remain available below.</p>
            ${cancelButton}
          </div>
        </div>
      `;
    }
    const items = candidates.map((candidate, index) => {
      const entry = candidate.entry;
      const token = entry.token || {};
      const language = normalizeLanguage(token.language);
      const attrs = languageAttributes(language);
      const strongs = strongsForToken(token);
      const displayForm = String(token.surface_form || token.lemma || "word");
      const statusLabel = resolutionStatusLabel(token);
      const match = candidate.match;
      const rendering = matchedText(match);
      const flags = [];
      if (match && match.reordered) flags.push("Reordered (heuristic)");
      if (match && (match.multiword || (match.word_indices || []).length > 1)) flags.push("Multiword rendering");
      const stateText = entry.stateLabel || alignmentStateLabel(entry.state);
      const detailParts = [
        strongs || statusLabel,
        token.lemma ? token.lemma : "",
        languageLabel(language),
        reference,
        entry.bestMatch ? `Best match: ${matchedText(entry.bestMatch) || "none"}` : "",
        ...flags,
      ].filter(Boolean);
      const aria = [
        `Confirm ${displayForm}`,
        strongs ? `Strong's ${strongs}` : statusLabel,
        languageLabel(language),
        stateText,
        rendering ? `rendering ${rendering}` : "",
        reference,
        ...flags,
      ].filter(Boolean).join(", ");
      return `
        <button type="button" class="interlinear-candidate" data-interlinear-candidate="true" data-testid="interlinear-candidate" data-candidate-index="${escapeHtml(index)}" data-candidate-identity="${escapeHtml(entry.identity)}" data-token-identity="${escapeHtml(entry.identity)}" data-word-position="${escapeHtml(tokenPosition(token))}" data-candidate-rank="${escapeHtml(index + 1)}" aria-label="${escapeHtml(aria)}">
          <strong class="interlinear-candidate-form"${attrs}>${escapeHtml(displayForm)}</strong>
          <span class="interlinear-candidate-meta">${escapeHtml(detailParts.join(" · "))}</span>
          <span class="interlinear-candidate-state" data-alignment-state="${escapeHtml(entry.state)}">${escapeHtml(stateText)}${rendering ? ` · “${escapeHtml(rendering)}”` : ""}</span>
          <span class="interlinear-candidate-confirm">Confirm this candidate</span>
        </button>
      `;
    }).join("");
    return `
      <div class="interlinear-chooser-content" data-interlinear-chooser-content data-reference="${escapeHtml(reference)}" data-word-start="${escapeHtml(startWord == null ? "" : startWord)}" data-word-end="${escapeHtml(endWord == null ? "" : endWord)}">
        <div class="interlinear-chooser-head">
          <h3>Choose an original-language candidate for “${escapeHtml(text)}”</h3>
          <p class="interlinear-chooser-note">More than one lexical candidate is plausible. PLAISIO does not choose silently; select the token you intend to study to record a user-confirmed association.</p>
          ${cancelButton}
        </div>
        <div class="interlinear-candidate-list" role="list">
          ${items}
        </div>
      </div>
    `;
  }

  return {
    INTERLINEAR_VERSION,
    STATE_LABELS,
    escapeHtml,
    tokenIdentity,
    tokenReference,
    tokenPosition,
    shortReference,
    languageLabel,
    languageAttributes,
    orientationForLanguage,
    resolutionStatusLabel,
    alignmentStateLabel,
    morphologySummary,
    plainMorphology,
    tokenGloss,
    strongsForToken,
    buildVerseModel,
    buildPassageModel,
    candidateTokensForSpan,
    renderInterlinear,
    renderVerseBlock,
    renderCandidateChooser,
    renderSelectedDetailBasic,
  };
});
