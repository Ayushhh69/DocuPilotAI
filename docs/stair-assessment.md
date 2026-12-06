# STAIR assessment for DocuPilot AI

Source: [STAIR: STructure Aware Information Retriever](https://arxiv.org/pdf/2609.03874), version 2, 13 October 2026. Reviewed against the supplied invoice architecture.

## What the paper establishes

STAIR fine-tunes a retriever to select table-of-contents leaf sections using a query and the full ToC. SearchTome covers 18 textbooks across six domains; queries are synthetically generated. Reported Recall@1 is 82.6 versus 76.9 for DSI: 5.7 percentage points, approximately 7.4% relative. The reported near-zero hallucination rate concerns invalid section identifiers, not correctness of invoice values or generated answers. Training ingests corpus knowledge into model parameters; this is more than prompting an ordinary LLM with headings.

## Engineering assessment (proposed adaptations, not paper results)

Direct fit for the short-invoice MVP is limited: invoices generally lack a ToC and the task is field/table extraction, not book-section retrieval. Do not replace native PDF parsing, OCR, arithmetic validation, provenance, or approval with STAIR. No invoice accuracy, latency, cost or new-supplier generalization has been established by this paper.

Useful transferable idea: preserve meaningful structure. Normalize text/PDF blocks into document → page → region → row/cell, with explicit region IDs, bounding boxes and reading order. Suggested regions are supplier header, buyer header, invoice metadata, line items, tax summary, totals and payment terms. This hierarchy is our adaptation and is not STAIR's evaluated algorithm.

For uncertain fields, a future extractor could select valid region IDs, then extract values only from those regions. Verify identifiers and coordinates server-side, retain full source evidence, and allow abstention. Add parent/sibling context when needed; total labels and values may be separated and tables may span pages. Never discard the complete source based solely on routing.

Potential benefits to test: less irrelevant model context, fewer supplier/buyer confusions, and clearer review highlights. Potential costs: layout-analysis latency and routing misses. Short invoices may be cheaper and more accurate to process whole.

Avoid corpus-specific fine-tuning on confidential tenant invoices initially. A parametric index complicates updates, tenant separation and deletion. Store document structure in tenant-scoped data instead; keep inference stateless where practical. These are architecture concerns inferred from our product requirements, not measured findings of the paper.

## Experiment before adoption

Use the planned permissioned 50–100 invoice evaluation set, including scans, multi-page tables, repeated totals and unseen supplier layouts. Hold out entire suppliers. Compare native/OCR plus full-context extraction against the same extraction model with region routing; separately ablate hierarchy and constrained region selection. Measure field exact match, line-item accuracy, evidence-box correctness, routing recall, abstention, reviewer correction time, p50/p95 latency and cost per page. Require no critical-field regression and demonstrate lower total review or processing cost before adopting. Keep arithmetic checks and approval identical in each arm.

## Suggested order

1. Finish the invoice MVP and establish baseline quality.
2. Add layout blocks, stable region IDs, highlight overlays and line-item extraction.
3. Benchmark optional structure-aware routing for long or difficult invoices.
4. Revisit ToC retrieval if the product later supports contracts, policy manuals or long financial reports.

No STAIR model, benchmark, or unmeasured performance claim is included in the current application.
