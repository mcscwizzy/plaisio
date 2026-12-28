#!/usr/bin/env node
/**
 * Measure LX4 client-side alignment latency with the committed verification
 * fixtures. No network or storage access is used.
 *
 * Usage:
 *   node tools/benchmark_lexicon_lx4_alignment.mjs [--iterations N] [--json]
 */

import { performance } from "node:perf_hooks";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const engine = require(path.join(root, "bhf_web/static/lexicon-alignment.js"));
const fixture = JSON.parse(
  readFileSync(path.join(root, "tests/fixtures/lexicon_lx4_alignment.json"), "utf8"),
);

const args = process.argv.slice(2);
let iterations = 200;
const jsonOnly = args.includes("--json");
const iterationFlag = args.indexOf("--iterations");
if (iterationFlag >= 0 && args[iterationFlag + 1]) {
  iterations = Number(args[iterationFlag + 1]);
  if (!Number.isInteger(iterations) || iterations < 10) {
    throw new Error("--iterations must be an integer of at least 10.");
  }
}

function caseEntry(reference) {
  const entry = fixture.cases[reference];
  if (!entry) throw new Error(`Missing fixture case: ${reference}`);
  return entry;
}

const singleWordEntry = caseEntry("John 1:1");
const multiwordEntry = caseEntry("John 3:16");
const comparisonEntry = caseEntry("John 1:1");
const comparisonReferences = [
  "Genesis 1:1",
  "Psalms 51:1",
  "John 1:1",
  "John 3:16",
  "Psalms 23:6",
];

const importedEntry = (id, name) => ({
  id,
  abbreviation: id.toUpperCase(),
  name,
  device_local: true,
  third_party: false,
  origin: "manual_xml",
  versification_status: "unverified",
});

const fiveTranslations = [
  {
    entry: { id: "kjv", abbreviation: "KJV", name: "King James Version", installed: true },
    text: comparisonEntry.translations.kjv,
  },
  {
    entry: { id: "asv", abbreviation: "ASV", name: "American Standard Version", installed: true },
    text: comparisonEntry.translations.asv,
  },
  {
    entry: importedEntry("device-local-lx4-1", "Device Local LX4 One"),
    text: "In the beginning was the Word, and the Word was with God, and the Word was God. sanctuary",
  },
  {
    entry: importedEntry("device-local-lx4-2", "Device Local LX4 Two"),
    text: "At the start the Word was there, and the Word was with God, and the Word was God.",
  },
  {
    entry: importedEntry("device-local-lx4-3", "Device Local LX4 Three"),
    text: "In the beginning the Word existed, and the Word was with God, and the Word was God.",
  },
];

const scenarios = [
  {
    name: "single_word_selection",
    description: "One selected English word: John 1:1 KJV, “Word”.",
    run() {
      return engine.candidateTokensForSelection({
        tokens: singleWordEntry.payload.tokens,
        translationText: singleWordEntry.translations.kjv,
        selectionText: "Word",
        translationId: "kjv",
        translationEntry: { id: "kjv", abbreviation: "KJV", installed: true },
        reference: "John 1:1",
      });
    },
  },
  {
    name: "multiword_selection",
    description: "Multiword phrase selection: John 3:16 KJV, “only begotten”.",
    run() {
      return engine.candidateTokensForSelection({
        tokens: multiwordEntry.payload.tokens,
        translationText: multiwordEntry.translations.kjv,
        selectionText: "only begotten",
        translationId: "kjv",
        translationEntry: { id: "kjv", abbreviation: "KJV", installed: true },
        reference: "John 3:16",
      });
    },
  },
  {
    name: "comparison_2_translations_1_verse",
    description: "Compare Translations matrix: John 1:1 with KJV and ASV.",
    run() {
      return fiveTranslations.slice(0, 2).map(({ entry, text }) =>
        engine.alignVerse({
          tokens: comparisonEntry.payload.tokens,
          translationText: text,
          translationId: entry.id,
          translationEntry: entry,
          reference: "John 1:1",
        }),
      );
    },
  },
  {
    name: "comparison_5_translations_1_verse",
    description:
      "Compare Translations matrix: John 1:1 with five translations (two bundled and three device-local imported).",
    run() {
      return fiveTranslations.map(({ entry, text }) =>
        engine.alignVerse({
          tokens: comparisonEntry.payload.tokens,
          translationText: text,
          translationId: entry.id,
          translationEntry: entry,
          reference: "John 1:1",
        }),
      );
    },
  },
  {
    name: "comparison_5_translations_5_verses",
    description:
      "Compare Translations upper UI bound: five selected verses × five translations (25 alignment models).",
    run() {
      const results = [];
      for (const reference of comparisonReferences) {
        const entry = caseEntry(reference);
        for (const { entry: translation, text } of fiveTranslations) {
          const translationText = translation.id === "kjv" || translation.id === "asv"
            ? entry.translations[translation.id]
            : text;
          results.push(
            engine.alignVerse({
              tokens: entry.payload.tokens,
              translationText,
              translationId: translation.id,
              translationEntry: translation,
              reference,
            }),
          );
        }
      }
      return results;
    },
  },
];

function percentile(sorted, fraction) {
  if (!sorted.length) return 0;
  const index = Math.min(sorted.length - 1, Math.ceil(sorted.length * fraction) - 1);
  return sorted[Math.max(0, index)];
}

function measure(run, count) {
  for (let warmup = 0; warmup < 20; warmup += 1) run();
  const samples = [];
  let lastResult;
  for (let sample = 0; sample < count; sample += 1) {
    const started = performance.now();
    lastResult = run();
    samples.push(performance.now() - started);
  }
  const sorted = samples.slice().sort((left, right) => left - right);
  const mean = samples.reduce((sum, value) => sum + value, 0) / samples.length;
  return {
    iterations: count,
    min_ms: Number(sorted[0].toFixed(4)),
    median_ms: Number(percentile(sorted, 0.5).toFixed(4)),
    p95_ms: Number(percentile(sorted, 0.95).toFixed(4)),
    max_ms: Number(sorted[sorted.length - 1].toFixed(4)),
    mean_ms: Number(mean.toFixed(4)),
    last_result_shape: Array.isArray(lastResult)
      ? { models: lastResult.length }
      : { status: lastResult?.status || null, candidates: lastResult?.candidates?.length || 0 },
  };
}

const output = {
  benchmark: "lexicon_lx4_alignment_latency",
  engine_version: engine.ENGINE_VERSION,
  measured_at: new Date().toISOString(),
  environment: {
    node: process.version,
    platform: process.platform,
    architecture: process.arch,
    cpu: (await import("node:os")).cpus()[0]?.model || "unknown",
    iterations,
    warmup_iterations: 20,
    clock: "performance.now()",
  },
  scenarios: scenarios.map((scenario) => ({
    name: scenario.name,
    description: scenario.description,
    ...measure(scenario.run, iterations),
  })),
};

if (jsonOnly) {
  console.log(JSON.stringify(output, null, 2));
} else {
  console.log(`LX4 alignment latency (${output.engine_version})`);
  console.log(`${output.environment.node} · ${output.environment.platform}/${output.environment.architecture}`);
  console.log(`${output.environment.cpu}`);
  console.log(`${iterations} iterations after 20 warmups; values in milliseconds.`);
  for (const scenario of output.scenarios) {
    console.log(
      `${scenario.name}: median=${scenario.median_ms} p95=${scenario.p95_ms} min=${scenario.min_ms} max=${scenario.max_ms} mean=${scenario.mean_ms} (${scenario.description})`,
    );
  }
}
