# ADR-0001: Record architecture decisions

- **Status:** Accepted
- **Date:** 2026-12-08
- **Related requirements:** None directly; this is a process decision that applies to all FRs and QAs

## Context

This project is built with AI assistance. AI can produce code quickly, and design choices can slip in without anyone deliberately making them. Decisions must stay owned by the author and be traceable to the requirements in [01-problem-and-requirements.md](../01-problem-and-requirements.md).

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: No formal record | No overhead; fastest start | Reasoning is lost; AI has no boundaries to follow; hard to trace choices to requirements |
| B: One big design doc | Everything in one place; easy to read from start to finish | Goes stale; decision history and rejected options get overwritten |
| C: ADRs per decision | Small and focused; keeps history and alternatives; links each decision to requirements | Requires writing before coding; many small files |

## Decision

Option C. Every decision that adds a component or library, or changes an interface, gets an ADR in `docs/adr/` before implementation. ADRs follow [0000-template.md](0000-template.md).

## Consequences

- **Easier:** Explaining the design in interviews, and giving AI clear boundaries to work within.
- **Harder:** Requires writing before coding.
- **Revisit if:** The overhead stalls the project.
