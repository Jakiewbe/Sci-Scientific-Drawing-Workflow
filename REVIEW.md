# REVIEW.md — Phase 5 Interdisciplinary Expansion Review Criteria

## Scope & Intent
- Phase 5 deliverables: the `membrane_bilayer` generator (validator / 3D geometry / SVG+PPTX 2.5D / anchor projection / default color keys), two interdisciplinary examples (`perovskite_qd_solar_cell`, `mrna_lnp_delivery`) with their verified outputs and QA images, the COD 9008667 LiF provenance and PPTX cutaway fixes, two domain Design Skills, MCP `-32603` loop fault isolation, agent-contract protected-path split, skill counts, and `tests/test_phase5_suite.py`.
- Frozen `poc/` and `vendor/` MUST remain untouched. The baseline for this review is `f3cbe94`.

## High-Priority Review Focus
1. **Generator Correctness**: `membrane_bilayer` validation (bounds, bool rejection, non-empty color keys, head-group overlap guard: effective `thickness >= 10/3 * head_radius`) must match 3D geometry (no tail crossing the midplane), native SVG/PPTX 2D/2.5D rendering, anchor projection (including out-of-range coordinates), and `GENERATOR_DEFAULT_COLOR_KEYS`. No unsupported-generator or crash paths; 3D part names and materials must stay deterministic.
2. **Scientific Integrity of Examples**: CIF-derived evidence must remain bound to the cited COD 9008667 LiF CIF and its SHA-256; the Data badge applies to the LiF crystal structure, while the proposed interface relation stays hypothetical/dashed. Schematic vs hypothetical evidence must stay honest; entity/formula/relation/evidence consistency must hold; unknown or fabricated claims are blockers.
3. **Render and Layout Quality**: Re-run strict audits and inspect the tracked QA images for clipping, overlap, text legibility and evidence badges. Verify the generator parameters used in both examples produce the intended bilayer, QD core/shell and LNP cutaway, and that SVG and PPTX both show the core-shell cutaway.
4. **MCP Fault Isolation**: `run_mcp_server` must convert unexpected handler exceptions into JSON-RPC `-32603` for requests, stay silent for notifications, sanitize host paths, keep the loop alive, and never leak non-JSON stdout.
5. **Contract, Skills, and Packaging Parity**: New skills must be discoverable through `skills_catalog`, MCP resources, wheel packaging and docs. Counts (10 bundled = workflow + 9 Design Skills) must be consistent across README, `docs/agent_contract.md`, workflow skill and tests; audit vs analyze-ref protected paths must be described per tool.
6. **Regression Safety**: Existing generator validation, 2.5D/3D builds, strict audits, MCP sandbox/locks/packaging and Phase 1–4 suites must remain green.

## Noise Reduction
- Skip pure code-style nitpicks. Merge findings sharing one root cause.
- Distinguish verified facts from inferences; cite exact file paths and line numbers.
