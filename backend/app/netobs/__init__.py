"""Local network observations (Phase 18, ADR-0030): passive import only.

This package reads files a person already holds about their own network and turns them into local,
hashed records. It **sends nothing to any host**: no module here opens a socket or runs a program,
and an architecture test (``backend/tests/unit/netobs/test_architecture_boundary.py``) enforces
that, and that no analyst, provider, or MCP module can reach these types. The policy is
``docs/safety-and-scope.md`` ("Phase 18 local network observations boundary") and the handling rules
are ``docs/local-network-data.md``.
"""
