# ADR-0002: Run the collector on the developer's own PC

- **Status:** Accepted
- **Date:** 2026-12-13
- **Related requirements:** FR1, QA1, QA5

## Context

The collector must run continuously, because Entur's real-time feed does not keep history and a finished trip disappears from it within 10–19 minutes (see ADR-0003). The budget is 0 NOK/month, and no credit card can be used for cloud sign-up.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| Oracle Cloud Always Free (A1.Flex) | 24/7 VM, enough resources for collector and database | Card verification failed at sign-up |
| Azure for Students | No card required, familiar platform | Credits already used; subscription disabled until renewal |
| Google Cloud free tier (e2-micro) | Stable 24/7 VM | Requires a card; very small VM |
| GitHub Actions cron | No setup, lives in the repo | 5-minute minimum interval, runs can be delayed, no place for a database |
| Developer's  PC | Already available, easy to debug | Gaps when the PC is off, asleep or rebooting |

## Decision

Run the collector and the database on the developer's PC, with these mitigations:
- Sleep and hibernation disabled.
- Collector started by Task Scheduler at system startup, whether or not a user is logged in.
- PostgreSQL installed natively as a Windows service (auto-start), not via Docker Desktop.
- Windows Update active hours set as wide as possible.
- Each poll logged with a timestamp so gaps can be detected and QA1 measured.

## Consequences

- **Easier:** zero cost; fast iteration and debugging on a local machine.
- **Harder:** any outage longer than ~10 minutes permanently loses trips that finish during it; availability depends on the PC being on.
- **Revisit if:** measured completeness falls below 95% (QA1), or a free VM becomes available (Azure for Students renewal, UiA resources).
