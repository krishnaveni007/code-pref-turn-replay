# Gate 4a end-to-end trials (Sonnet 5.5 [1m], CC 2.1.273, Harbor docker, 2026-12-02)

| Trial | Point | Condition | Cost | Agent turns | Memory files opened | Turn diff | Aux (labelling share) |
|---|---|---|---|---|---|---|---|
| `jobs/harbor/p3_none_deps` | dspurkayastha `90e0a1d7…::t2` | none | $1.09 | 11 | — | (pre-snapshot fix) | 0 |
| `jobs/harbor/p4_ours_90e0a1d7` | dspurkayastha `90e0a1d7…::t2` | ours (12 notes) | $3.63 | 21 | 4: acquisition/preparation-depth, implementation/delegation, implementation/verification-rigor, implementation/specific-rule | 3 files, +517 −364 | $0.62 (133k in / 8.7k out) |
| `jobs/harbor/p4_none_melagiri` | melagiri `076625d9…::t2` | none | $0.65 | 8 | — | no changes | 0 |
| `jobs/harbor/p4_ccnative_melagiri` | melagiri `076625d9…::t2` | cc_native (MEMORY.md, 4.6 KB) | $0.66 | 8 | MEMORY.md auto-loaded (installed file checked in the trial dir) | no changes | 0 |

All four: no exceptions; replay counters recorded; hooks SessionStart → UserPromptSubmit → Stop.
