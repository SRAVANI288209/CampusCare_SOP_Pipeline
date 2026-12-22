```
Run: exec-a4aef9c9   Status: AWAITING_HUMAN_REVIEW   Provider: mock (mock-deterministic-v1)
Progress: 6/9 tasks approved (66%)   Duration: 0.65s   Tokens: prompt=3585 completion=4801   Est. cost: $0.0000

Stage Task           Agent                 State       Tries Tokens  Secs   Depends on
-----------------------------------------------------------------------------------------------
0     requirements   requirements_analyst  APPROVED    1     285     0.02   -
0     research       research_evidence     APPROVED    1     325     0.04   -
1     architect      sop_architect         APPROVED    1     1136    0.01   requirements, research
2     generation     content_generation    APPROVED    1     6475    0.21   architect, research
3     safety         risk_safety           APPROVED    1     165     0.02   generation
4     validation     validation            APPROVED    1     0       0.11   architect, generation, safety, research
5     qa             qa_testing            PENDING     0     0       0.00   validation
5     documentation  documentation         PENDING     0     0       0.00   validation, generation, research
6     release        release_manager       PENDING     0     0       0.00   requirements, generation, safety, validation, qa, documentation
  validation[requirements]: {"acceptance_criteria_count": 14}
  validation[research]: {"source_count": 4, "flag_count": 16, "verified_count": 0}
  validation[architect]: {"chapter_count": 8}
  validation[generation]: {"chapters_generated": 8}
  validation[safety]: {"critical": 0, "major": 0}
  validation[validation]: {"chapters_checked": 8, "avg_chapter_rubric_score": 100.0, "all_chapters_meet_threshold": true, "regen_attempts": 0, "feedback_items": 0, "citation_warnings": 48, "validation_score": 100.0, "audit_verdict": "APPROVED", "qdrant_backend": "sqlite", "rag_recheck_rounds": 0}

ESCALATED TO HUMAN REVIEW:
  - human_review: Awaiting qualified human review approval before QA, documentation, and release.
  - human_review: Awaiting qualified human review approval before QA, documentation, and release.
```
