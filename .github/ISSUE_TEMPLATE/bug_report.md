---
name: Bug report
about: Something doesn't work as documented
title: "[Bug] "
labels: bug
---

**What happened**
A clear description of the problem.

**Expected**
What you expected instead.

**Steps to reproduce**
1.
2.
3.

**Environment**
- OS and Docker version:
- NEXUS AI version / commit:
- Mode (PAPER / ASSISTED / AUTO):

**Logs**
Relevant output of `docker compose logs api worker` (run `python scripts/secrets_scan.py --logs` first and remove
any keys, tokens or account identifiers).

> Security issue? Do not file it here. See SECURITY.md.
