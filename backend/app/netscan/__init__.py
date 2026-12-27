"""The active scan runner (Phase 19, ADR-0032): the only package that starts a program.

Everything here is local: it finds the Nmap the person installed, validates a target network the
server itself derived or was configured with, starts Nmap with a fixed argument list and no shell,
and hands the finished XML to the existing importer and assessment. It never sends a packet itself
(it imports no networking module; only Nmap sends packets), never logs a scan's content, and is
reached only from the API routes added in a later work item. Nothing in ``app.analyst``, ``app.mcp``
or any scheduled code can import it (``tests/unit/netscan/test_architecture_boundary.py``).
"""
