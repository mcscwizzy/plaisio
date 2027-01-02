# PLAISIO documentation

PLAISIO is the public beta Bible study workspace at
<https://plaisio-bible.vercel.app/>, built on the open-source **Biblical
Hermeneutics Framework (BHF)**. The **Canonical Knowledge Library (CKL)** is the
authoritative research library behind Narrative Explorer. See the
[project README](../README.md#plaisio-bhf-and-ckl) for the distinction between
PLAISIO, BHF, and CKL.

## Start here

- [PLAISIO README](../README.md) — public beta address, features, screenshots,
  research coverage, limitations, and acknowledgments.
- [Contributing guide](../CONTRIBUTING.md) — reporting problems and
  contributing to PLAISIO, BHF, documentation, or research.
- [Code of conduct](../CODE_OF_CONDUCT.md) and
  [Governance & Neutrality Charter](../GOVERNANCE.md).
- [Changelog](../CHANGELOG.md) and [citation metadata](../CITATION.cff).

## For users

- [Using the PLAISIO website and PWA](web-pwa.md) — public beta address, reader
  workflow, installation, and offline behavior.
- [Install and run with Docker](docker.md) — local install, configuration,
  persistent data, updates, and operations.
- [Local Data & Backup](study-vault-sync.md) — personal study record backup,
  user-selected backup folders, encryption, and restore guidance.
- [Tyndale Open Study Notes](tyndale-study-notes.md) — active, separately
  attributed notes service and reader.
- [Word study](word-study.md), [Maps and archaeology](archaeology.md),
  [Translation management](translations.md),
  [PR #132 acceptance review](pr-132-acceptance-review.md), and
  [World English Bible integration proposal](world-english-bible-proposal.md).
- [PLAISIO visual identity](brand/plaisio.md) — palette, application icons, and
  visual acceptance.
- [Use BHF prompt profiles with Claude, ChatGPT, or Gemini](how-to-use/claude-chatgpt-gemini.md),
  [local models](how-to-use/local-models.md), and
  [small 7B models](how-to-use/small-models-7b.md).

## For developers

- [PLAISIO architecture](architecture.md) — runtime, evidence flow, services,
  and packaging boundaries.
- [Local-first Data & Backup report](local-data-backup-report.md) —
  provider-agnostic backup architecture, migration, verification, and deferred
  browser checks.
- [Local build and development](local-development.md) — setup, databases,
  tests, packaging, and maintainer tools.
- [Frontend and backend routing](deployment-routing.md) — same-origin and
  split-host deployment configuration.
- [Website and PWA](web-pwa.md) — hosted, self-hosted, and offline boundaries.
- [UI-07 reader-first research UX](ui-modernization/ui07/ux-change-report.md)
  and [UI-07A contrast polish](ui-modernization/ui07a/contrast-polish-report.md)
  — current reader/Study Companion layout and accessibility checks.
- [UI refinement acceptance report](ui-refinement-acceptance-report.md) —
  built-in How to Use PLAISIO guide, grouped Settings, Data & Backup, My
  Study navigation, responsive/accessibility polish, before/after screenshots,
  and verification evidence.
- [GUI duplication audit and remediation](gui-duplication-audit-report.md)
  — Explore subjects, Research Library collections/tools, responsive and
  accessibility duplicate checks before podcast onboarding.
- [Contextual presentation](contextual-presentation.md) and
  [deterministic narration](deterministic_narration.md).
- [Testing guide](../tests/README.md),
  [hybrid browser test strategy](testing/browser-test-strategy.md),
  [Playwright migration register](testing/playwright-migration-register.md),
  [test infrastructure performance](testing/test-infrastructure-performance.md),
  [test failure register](testing/test-failure-register.md), and
  [test modernization report](testing/test-modernization-report.md).
- [Tooling reference](../tools/README.md),
  [examples and sample configurations](../examples/README.md),
  [compile the lexicon](compile-lexicon.md), and
  [local BHF Agent evals](evals.md).
- CKL performance reports: [CKP1 baseline](ckl-performance-ckp1-report.md),
  [CKP2 study-database access](ckl-performance-ckp2-report.md),
  [CKP3 projection and provider](ckl-performance-ckp3-report.md),
  [CKP4 Research Library index](ckl-performance-ckp4-report.md), and
  [CKP5 storage, Scripture scalability, and deployment acceptance](ckl-performance-ckp5-report.md).
- [Issue templates](../.github/ISSUE_TEMPLATE/) and
  [pull request template](../.github/PULL_REQUEST_TEMPLATE.md).

## For research contributors

- [Philosophy](philosophy.md), [glossary](glossary.md),
  [style guide](style-guide.md), and
  [framework module specification](module-spec.md).
- [Narrative Explorer and PLAISIO research](narrative-explorer/README.md) —
  passage routes, evidence navigation, curation inputs, and public research
  beta labels.
- [Evidence and connection contract](narrative-explorer/03-evidence-and-connection-contract.md)
  — stable evidence identity, source, and connection rules.
- [Canonical Knowledge Library](canonical_knowledge_library.md) — CKL source,
  authoring, retrieval, review states, and governance.
- [NE-9C scholarly relationship curation](narrative-explorer/ne9c-scholarly-curation.md)
  and its [final report](narrative-explorer/ne9c-bulk-curation/final-report.md).
- [NE-10 evidence discovery audit](narrative-explorer/ne10-evidence-discovery-audit.md)
  and [results](narrative-explorer/ne10-results.md).
- [Naked Bible research rights and retrieval](naked-bible-research-rights-and-retrieval.md)
  and the [public beta release report](narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-release-report.md)
  and [community beta coverage report](narrative-explorer/naked-bible-transcript-audit/community-beta/community-beta-coverage-report.md)
  and [Phase 6C release acceptance](narrative-explorer/naked-bible-transcript-audit/community-beta/community-beta-release-acceptance.md).
- Podcast research ingestion: [architecture](podcast-ingestion-architecture.md),
  [data contract](podcast-ingestion-data-contract.md),
  [registry and validation](podcast-ingestion-registry-and-validation.md),
  [ten-phase roadmap](podcast-ingestion-roadmap.md),
  [PRI1 report](podcast-ingestion-pri1-report.md),
  [PRI2 report](podcast-ingestion-pri2-report.md),
  [PRI3 report](podcast-ingestion-pri3-report.md),
  [PRI4 report](podcast-ingestion-pri4-report.md),
  [PRI5 report](podcast-ingestion-pri5-report.md),
  [PRI6 report](podcast-ingestion-pri6-report.md),
  [PRI7 report](podcast-ingestion-pri7-report.md),
  [PRI8 report](podcast-ingestion-pri8-report.md),
  [PRI9 report](podcast-ingestion-pri9-report.md),
  [PRI10A report](podcast-ingestion-pri10a-report.md),
  [PRI10A metadata-only pilot plans](podcast-ingestion-pri10a-pilot-plans.md),
  [PRI10B report](podcast-ingestion-pri10b-report.md), and
  [operational runbook](podcast-ingestion-operations-runbook.md). PRI2 implements the universal
  source registry, versioned schemas, deterministic validators, and read-only
  Naked Bible compatibility adapter. PRI3 implements resumable discovery,
  metadata verification, authorized source acquisition, and deterministic
  transcript normalization with mocked synthetic fixtures only. PRI4 implements
  the isolated SQLite job queue, Freebuff-first worker orchestration, versioned
  prompt templates, and proposal inbox recovery with synthetic fixtures only.
  PRI5 implements model-independent extraction contracts, Scripture mapping,
  classification, source grounding, duplicate detection, resumable chunk
  coverage, and deterministic validation reports with synthetic fixtures only.
  PRI6 implements human-only editorial review, independent rights decisions, a
  fail-closed publication eligibility gate, and deterministic publication
  artifact generation with verification and rollback using synthetic fixtures
  only. PRI7 implements the private, local-only PLAISIO Research Console under
  `tools/research_console/` (FastAPI, Jinja2, SQLite, lightweight JS/CSS; default
  bind `127.0.0.1:8790`) with all eleven primary pages, synthetic demo
  workspace, local session/CSRF/origin protection, worker prompt/inbox
  workflow, editorial review, rights, publication, prompt management, and
  private backups. PRI8 hardens local request/session/path security, adds an
  explicitly authorized Git publication workflow (verified artifact preview,
  allowlisted staging, dedicated branch/worktree, confirmed commit/push/draft
  PR to `preview`, operation history; never merge or protected-branch push),
  adds honest worker operational states and the synthetic Freebuff smoke
  workflow, hardens backup dry-run/rollback, and proves deployment exclusion.
  No real transcripts are acquired, no real research is ingested or published,
  no real GitHub action was performed, no public artifacts changed, and actual
  operator-attended Freebuff smoke execution remains outstanding. PRI9
  implements the read-only, source-independent public podcast runtime adapter,
  generic research discovery and offline/PWA integration, and synthetic-only
  scale, packaging, and deployment acceptance; see the
  [PRI9 report](podcast-ingestion-pri9-report.md). PRI10A completes raw PDF
  extraction, bounded same-URL refresh with checksum revalidation, extended
  generic multi-podcast scaling, deployment boundary verification, exact
  operator-attended Freebuff smoke instructions, and metadata-only pilot plans;
  see the [PRI10A report](podcast-ingestion-pri10a-report.md). PRI10B redesigns
  the private Research Console around a guided six-section Research Studio
  workflow (Dashboard, Podcasts, Research, Review, Publish, Settings) with
  copyable documented Freebuff prompts, bounded read-only proposal polling,
  explicit ingestion, resumable continuation, readable review cards,
  plain-language publication readiness, and a guided synthetic smoke screen;
  all existing routes, permissions, rights controls, and publication gates are
  preserved. See the [PRI10B report](podcast-ingestion-pri10b-report.md) and
  [operational runbook](podcast-ingestion-operations-runbook.md). PRI10
  onboarding has not started; Forgotten Jesus and BEMA Discipleship remain gated
  on recorded rights decisions and owner approval.
- [Phase 6F research discovery and readability report](archive/implementation-reports/navigation/phase6f-research-discovery-refinement.md)
  — passage-aware Explore research, simpler disclosures, mobile/PWA readability,
  and acceptance evidence.
- [Maps and archaeology](archaeology.md),
  [archaeology data quality audit](archaeology-data-quality-audit-2026-12-17.md),
  and [CKL parent scope integrity audit](ckl-parent-scope-integrity-audit.md).
- [Lexicon architecture](lexicon-architecture.md),
  [lexicon sources](lexicon-sources.md), [word study](word-study.md), and
  [translation management](translations.md).
- [LX1 lexicon readiness audit](lexicon-v1-readiness-audit.md) — measured
  architecture and coverage audit, prioritized gap analysis, LX2–LX6 phased
  proposal, 1.0 acceptance criteria, and Hebrew/Aramaic/Greek test cases.
- [LX2 lexical data integrity report](lexicon-v1-lx2-report.md) — implemented
  Aramaic classification, Greek Strong's mapping, word forms, provenance,
  normalization, coverage results, remaining blockers, and LX3 scope.
- [LX3 search, concordance, and Word Study report](lexicon-v1-lx3-report.md) —
  deterministic lexical search, lexicon workspace, entry detail, paginated
  concordance, discoverable original-language Word Study, and acceptance
  evidence.
- [LX4 translation-independent word alignment report](lexicon-v1-lx4-report.md) —
  client-side alignment engine, verified source-rendering sidecar, reader
  Word Study confirmation flow, Compare Translations token matrix, privacy
  sentinel coverage, verification cases, and known limitations.
- [LX5 contextual lexical depth report](lexicon-v1-lx5-report.md) —
  BDB/TBESG expanded definitions, numbered senses, source-cited contextual
  lookups, plain-language morphology, source audit, coverage, performance, and
  remaining limitations.
- [LX6 offline, performance, and release readiness report](lexicon-v1-lx6-report.md) —
  optional offline lexicon pack, privacy boundaries, query indexes,
  deployment resource checks, mobile/accessibility fixes, and promotion
  handoff.
- [LX7 interactive interlinear Word Study report](lexicon-v1-lx7-report.md) —
  compact interlinear Word Study, dual word-order modes, selection and
  confirmation flow, alignment guardrails, selected-word detail panel, mobile
  and accessibility evidence, offline compatibility, screenshots, performance,
  and outstanding owner acceptance items (AC-O2 BLOCKED).
- [Data retention](bhf-data-retention.md) — what is source data, runtime
  output, and historical evidence.

### Evidence depth records

- [ED-1A Evidence Depth audit](evidence-depth/ed1a/01-current-inventory.md) —
  current CKL baseline, evidence-depth methodology, chapter coverage, research
  backlog, ten pilots, and the proposed ED-1B transaction.
- [ED-1B](evidence-depth/ed1b/README.md), [ED-1C](evidence-depth/ed1c/README.md),
  [ED-2A](evidence-depth/ed2a/README.md),
  [ED-2 master](evidence-depth/ed2-master/README.md),
  [ED-3](evidence-depth/ed3/README.md), [ED-4](evidence-depth/ed4/README.md),
  [ED-5](evidence-depth/ed5/README.md), [ED-6](evidence-depth/ed6/README.md),
  and [ED-7](evidence-depth/ed7/README.md).
- [CKL enrichment progress](evidence-depth/ckl-enrichment/README.md).

## For maintainers

- [Security policy](../SECURITY.md) — private vulnerability reporting and safe
  testing scope.
- [Production security architecture](security/production-security-architecture.md)
  — runtime gates, security headers, request limits, PWA caching, packaging,
  and CI boundaries.
- [Phase 6D security findings](security/phase6d-security-findings.md) —
  prioritized audit findings, fixes, verification, and owner actions.
- [Contributing guide](../CONTRIBUTING.md) — feedback workflow, module rules,
  documentation rules, and release checks.
- [Governance & Neutrality Charter](../GOVERNANCE.md) and
  [Code of Conduct](../CODE_OF_CONDUCT.md).
- [Historical decisions index](maintenance/historical-decisions.md) — Git
  references for major research and architecture milestones, including NE-7R3
  Commentary retirement, NE-9C, NE-10, and immutable release tags.
- [Phase 6B repository and documentation audit](maintenance/phase6b-repository-documentation-audit.md)
  — what was updated, archived, removed, and retained in this modernization pass.
- [Release management](release-management.md) — protected preview and master
  branches, pull request checks, mandatory full regression, fail-closed
  production release gate, Dependabot targeting, and Vercel deployment policy.
- [Repository rename audit](maintenance/plaisio-repository-rename-audit.md)
  — post-rename integration checks, updated references, and retained references
  for `mcscwizzy/plaisio`.
- [Repository cleanup report](maintenance/repository-cleanup-report.md),
  [repository modernization report](maintenance/repository-modernization-report.md),
  [repository cleanup preflight](maintenance/repository-cleanup-preflight.md),
  and [worktree, branch, and disk usage audit](maintenance/git-worktree-disk-audit.md).
- [Historical implementation archive](archive/README.md) — superseded plans,
  design specifications, and completed implementation/acceptance reports.
- [Release and packaging workflow](local-development.md#python-package) and
  [data retention](bhf-data-retention.md).

## Historical archive and documentation policy

The [historical archive](archive/README.md) holds superseded planning material
and [completed implementation reports](archive/implementation-reports/README.md).
Git history preserves earlier copies and original paths. Historical research
decisions, CKL methodology, source identities, evidence records, and
hermeneutical classification rules remain part of the maintained research
record and are not moved into the archive. Archive files are dated snapshots:
commands, paths, and phase names inside them describe the state when they were
written.
