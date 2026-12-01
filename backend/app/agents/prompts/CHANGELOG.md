# Prompt changelog (spec §22.3)

Every prompt is versioned by file name. Changing a prompt means a new file and a new entry here, and the evaluation
suite (`python -m app.cli run-evals --llm`) must be re-run before the new version is used.

| Version | Date | Agent | Change | Eval result |
|---|---|---|---|---|
| news_classifier_v1 | 2026-11-27 | news_classifier | Initial: taxonomy-constrained classification, untrusted-content blocks, verbatim cited entity mentions, injection flag | not yet run (no API key) |
| exposure_extractor_v1 | 2026-11-27 | exposure_extractor | Initial: exposure facts from company PDFs, verbatim page-cited quotes (checked by code), numbers must appear in the quote | not yet run (no API key) |
| research_analyst_v1 | 2026-11-27 | research_analyst | Initial: cited findings over a NEXUS evidence bundle; recommendation = evidence support, not a trade call | not yet run (no API key) |
| devils_advocate_v1 | 2026-11-27 | devils_advocate | Initial: strongest cited case against an approved paper trade; invalidation conditions | not yet run (no API key) |
| market_narrative_v1 | 2026-11-27 | market_narrative | Initial: cited explanation of computed market backdrop; no outside facts | not yet run (no API key) |
