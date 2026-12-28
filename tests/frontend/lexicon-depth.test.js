const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const workspace = require("../../bhf_web/static/lexicon-workspace.js");
const lexiconJs = fs.readFileSync(
  path.join(__dirname, "..", "..", "bhf_web", "static", "lexicon-workspace.js"),
  "utf8",
);
const htmxLite = fs.readFileSync(
  path.join(__dirname, "..", "..", "bhf_web", "static", "htmx-lite.js"),
  "utf8",
);

function baseDepth(overrides = {}) {
  return {
    status: "expanded",
    display_status: "Expanded scholarly lexical data",
    notice:
      "Expanded definitions and senses come from accepted scholarly sources; source senses are not a claim about every occurrence.",
    expanded_entries: [
      {
        id: "tbesg:G3056:G3056",
        source: "STEPBible TBESG",
        source_label: "TBESG",
        lemma: "λόγος",
        transliteration: "logos",
        part_of_speech: "N-M",
        short_gloss: "word",
        definition: "λόγος, -ου, ὁ, word, speech.",
        senses_total: 2,
        senses_truncated: false,
        provenance: {
          source_entry_id: "G3056",
          license: "CC BY 4.0",
          attribution: "Tyndale House Cambridge and STEPBible.org",
          revision: "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c",
        },
        senses: [
          {
            id: "tbesg-sense:G3056:G3056:I:1",
            sense_number: "I",
            label: "",
            definition: "speech, discourse",
            sample_citations: [{ reference: "John 1:1" }],
          },
          {
            id: "tbesg-sense:G3056:G3056:II:2",
            sense_number: "II",
            label: "",
            definition: "the Divine Word",
            sample_citations: [],
          },
        ],
      },
    ],
    semantic_ranges: { status: "source_senses", by_source: [] },
    semantic_domains: {
      status: "not_available",
      items: [],
      total: 0,
      note: "No license-cleared semantic-domain dataset is imported in LX5.",
    },
    relations: {
      items: [],
      total: 0,
      truncated: false,
      groups: { root: [], related_lemma: [], other: [] },
      note: "A historical root or related word does not determine a word's meaning in context.",
    },
    sources: [
      {
        source: "STEPBible TBESG",
        source_label: "STEPBible TBESG",
        provenance: {
          attribution: "Tyndale House Cambridge and STEPBible.org",
          license: "CC BY 4.0",
          license_url: "https://creativecommons.org/licenses/by/4.0/",
          revision: "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c",
        },
      },
    ],
    guardrails: [
      "Contextual senses require a verse citation attached to a specific source sense.",
    ],
    contextual_sense: {
      status: "no_reference",
      reference: null,
      items: [],
      total: 0,
      truncated: false,
      note: "Contextual senses are shown only when an accepted scholarly source explicitly cites this verse for a numbered sense.",
    },
    ...overrides,
  };
}

test("LX5 expanded depth uses progressive disclosure and labels sources, domains, and root guardrails", () => {
  const html = workspace.renderExpandedDepth(baseDepth(), "greek");
  assert.match(html, /data-lexicon-expanded-depth/);
  assert.match(html, /data-depth-section="expanded-senses"/);
  assert.match(html, /<details/);
  assert.match(html, /<summary>Expanded senses and definitions/);
  assert.match(html, /2 senses · 1 source entry/);
  assert.match(html, /data-depth-source="STEPBible TBESG"/);
  assert.match(html, /Source identifier: G3056/);
  assert.match(html, /speech, discourse/);
  assert.match(html, /Source citations: John 1:1/);
  assert.match(html, /data-depth-section="semantic-domains"/);
  assert.match(html, /not imported/);
  assert.match(html, /No license-cleared semantic-domain dataset is imported in LX5/);
  assert.match(html, /data-root-guardrail/);
  assert.match(html, /does not determine a word&#39;s meaning|does not determine a word's meaning/);
  assert.match(html, /data-depth-section="depth-provenance"/);
  assert.match(html, /CC BY 4\.0/);
  assert.match(html, /5de0a47f35f0fc13dfe1430d104e5db8a4285f9c/);
  assert.match(html, /Contextual senses require a verse citation/);
  assert.match(html, /lang="el" dir="ltr"/);
});

test("LX5 strongs-gloss-only entries state the limit and do not invent senses or domains", () => {
  const html = workspace.renderExpandedDepth(
    {
      status: "strongs_gloss_only",
      notice:
        "Only a Strong's gloss is available for this entry in the imported dataset. The gloss gives a general lexical range, not the meaning of every occurrence.",
    },
    "hebrew",
  );
  assert.match(html, /data-depth-status="strongs_gloss_only"/);
  assert.match(html, /Strong&#39;s gloss only|Strong's gloss only/);
  assert.match(html, /Only a Strong&#39;s gloss is available|Only a Strong's gloss is available/);
  assert.doesNotMatch(html, /data-depth-source=/);
  assert.doesNotMatch(html, /semantic-domain-list|lexicon-sense-item/);
});

test("LX5 contextual senses distinguish attested, uncertain, and not-attested states", () => {
  assert.equal(
    workspace.renderContextualSenseSection({ status: "no_reference", items: [] }),
    "",
  );

  const attested = workspace.renderContextualSenseSection({
    status: "attested",
    reference: { reference: "John 1:1" },
    items: [
      {
        source: "STEPBible TBESG",
        source_label: "TBESG",
        sense_id: "tbesg-sense:G3056:G3056:III:3",
        sense_number: "III",
        definition: "the Divine Word or Logos",
        source_reference: "Jhn.1.1",
      },
    ],
    total: 1,
    truncated: false,
    uncertain: false,
    note: "Contextual senses are shown only when an accepted scholarly source explicitly cites this verse for a numbered sense.",
  });
  assert.match(attested, /data-contextual-status="attested"/);
  assert.match(attested, /Contextual sense for John 1:1/);
  assert.match(attested, /Source-attested contextual sense/);
  assert.match(attested, /Sense III/);
  assert.match(attested, /the Divine Word or Logos/);
  assert.match(attested, /Source citation for John 1:1 \(Jhn\.1\.1\)/);
  assert.doesNotMatch(attested, /data-contextual-uncertainty/);

  const multiple = workspace.renderContextualSenseSection({
    status: "multiple_attested",
    reference: { reference: "John 3:8" },
    items: [
      {
        source: "STEPBible TBESG",
        source_label: "TBESG G4151G",
        sense_id: "tbesg-sense:G4151G:G4151:1.a:2",
        sense_number: "1.a",
        definition: "wind",
        source_reference: "Jhn.3.8",
      },
      {
        source: "STEPBible TBESG",
        source_label: "TBESG G4151H",
        sense_id: "tbesg-sense:G4151H:G4151:1.a:2",
        sense_number: "1.a",
        definition: "wind",
        source_reference: "Jhn.3.8",
      },
    ],
    total: 2,
    truncated: false,
    uncertain: true,
    uncertainty_note:
      "More than one source sense cites this reference. The sources do not settle a single contextual sense here; compare the attested options rather than treating one as certain.",
  });
  assert.match(multiple, /data-contextual-status="multiple_attested"/);
  assert.match(multiple, /Multiple source-cited senses are possible here/);
  assert.match(multiple, /data-contextual-uncertainty/);
  assert.match(multiple, /do not settle a single contextual sense/);
  assert.match(multiple, /TBESG G4151G/);
  assert.match(multiple, /TBESG G4151H/);
  assert.equal((multiple.match(/data-contextual-sense-source=/g) || []).length, 2);

  const notAttested = workspace.renderContextualSenseSection({
    status: "not_attested",
    reference: { reference: "Psalms 23:6" },
    items: [],
    total: 0,
    truncated: false,
    uncertain: false,
    note: "Contextual senses are shown only when an accepted scholarly source explicitly cites this verse for a numbered sense.",
  });
  assert.match(notAttested, /data-contextual-status="not_attested"/);
  assert.match(notAttested, /No accepted scholarly source in the imported dataset cites Psalms 23:6/);
  assert.match(notAttested, /No contextual sense is asserted/);
  assert.match(notAttested, /does not mean the word has no meaning here/);
  assert.doesNotMatch(notAttested, /data-contextual-sense-source=/);
});

test("LX5 UI escapes source text and never embeds external request URLs in workspace JS", () => {
  const unsafe = workspace.renderContextualSenseSection({
    status: "attested",
    reference: { reference: "John 1:1" },
    items: [
      {
        source: "STEPBible TBESG",
        sense_id: 'x"><img src=x onerror=alert(1)>',
        sense_number: "<script>alert(1)</script>",
        definition: '<b>word</b><img src=x onerror=alert(1)>',
        source_reference: "Jhn.1.1<script>",
      },
    ],
    total: 1,
    note: "<script>alert(1)</script>",
  });
  assert.doesNotMatch(unsafe, /<script>/);
  assert.doesNotMatch(unsafe, /<img/);
  assert.match(unsafe, /&lt;script&gt;/);
  assert.match(unsafe, /&lt;img src=x onerror=alert\(1\)&gt;/);

  assert.doesNotMatch(lexiconJs, /https?:\/\//);
  assert.doesNotMatch(lexiconJs, /localStorage|sessionStorage|indexedDB/);
  assert.doesNotMatch(lexiconJs, /selected_text|translation_text|selected_word/);
});

test("LX5 workspace and Word Study markup expose depth, contextual, and plain-grammar hooks", () => {
  assert.equal(typeof workspace.renderEntryDetail, "function");
  assert.equal(typeof workspace.renderContextualSenseSection, "function");
  assert.equal(typeof workspace.renderExpandedDepth, "function");
  assert.match(lexiconJs, /data-depth-status/);
  assert.match(lexiconJs, /data-contextual-status/);
  assert.match(lexiconJs, /expanded_depth_available/);
  assert.match(lexiconJs, /morphology_explanation/);
  assert.match(lexiconJs, /referenceParams/);
  assert.match(lexiconJs, /params\.set\("book"/);
  assert.match(lexiconJs, /params\.set\(key, value\)/);
  assert.match(htmxLite, /Grammar in plain language/);
  assert.match(htmxLite, /Morphology details and source expansion/);
  assert.match(htmxLite, /renderWordStudyExpandedDepth/);
  assert.match(htmxLite, /data-testid="word-study-contextual-sense"/);
  assert.match(htmxLite, /data-alignment-token-contextual/);
  assert.match(htmxLite, /expanded_depth/);
  assert.match(htmxLite, /contextual_sense/);
  assert.match(htmxLite, /strongs_gloss_only/);
  assert.doesNotMatch(htmxLite, /OPENAI|ANTHROPIC|LLM generated lexical/i);
});
