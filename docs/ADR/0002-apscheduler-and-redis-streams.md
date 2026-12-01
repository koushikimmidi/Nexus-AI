# ADR-0002: APScheduler + Redis Streams instead of Celery

- Status: Proposed (2026-11-26)
- Context: Single user, single host; needs calendar-aware schedules and an internal event bus.
- Decision: APScheduler (driven by the trading_calendar table) for schedules; Redis Streams with consumer groups for events. No Celery.
- Consequences: One fewer broker/worker model; idempotent handlers required; revisit if workloads need horizontal scaling.
