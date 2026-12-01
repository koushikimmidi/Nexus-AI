# ADR-0003: Implement indicators in-house (NumPy/Polars)

- Status: Accepted (implemented in Phase 4, 2026-11-26; 18 tests incl. causality property test)
- Context: TA-Lib needs a C library (painful on Windows/Docker builds); pandas-ta maintenance status uncertain; spec requires versioned, reference-tested indicators with no look-ahead.
- Decision: Implement the ~25 required indicators ourselves, each versioned and unit-tested against reference values, with a no-look-ahead property test.
- Consequences: Small upfront cost (~1 week); no fragile dependency; full control over warm-up and NaN semantics.
