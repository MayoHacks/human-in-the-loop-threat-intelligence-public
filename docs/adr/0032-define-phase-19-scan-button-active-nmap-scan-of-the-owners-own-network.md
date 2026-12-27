# 0032. Define Phase 19: a SCAN button that runs Nmap against the owner's own network (active, local, opt-in)

## Status

**Accepted** on 2026-11-26: the user merged the pull request that carries it (PR #197). Claude proposed it on 2026-11-25 at
the user's direction (see "Origin"). That pull request also carried the matching `docs/safety-and-scope.md` section (D3), the
Phase 19 task file, and the roadmap row, so one merge accepted the ADR and that policy text together. Acceptance authorized
work items 19A and 19B (D13) and nothing else; 19C to 19F each started only after the gate named in D13. Merging changed no
behavior: `NETWORK_DISCOVERY_MODE=active` stayed rejected until 19D merged. The "Acceptance record" near the end lists what
landed. This header was brought in line with it on 2026-12-20, when Phase 19 was closed out.

- **Active, so it needs its own decision.** ADR-0030 deferred active scanning and recorded the conditions a later ADR
  must meet (its D8). This ADR is that later ADR. D2 maps each of those conditions to a decision here.
- **Off by default, opt-in, local, human-started.** Nothing here runs unless the person hosting the application sets
  `NETWORK_DISCOVERY_MODE=active`, and no scan starts without a person's click and confirmation each time (D4, D5, D9).
- **Own network only.** Targets are limited to a subnet attached to the person's own machine (or ranges the owner
  explicitly allows), at most one /24, and the server refuses anything else regardless of what the browser sends (D4).
- **Planned, not done.** Every item under "Decision" is a plan. Each becomes work only as its own ADR-0027 task (D13).
- **Evidence convention.** Each claim in "Context" cites a path, a record, or a primary source. What could not be
  verified is listed in D12 as a gate, never assumed.
- **Review.** A read-only safety review and a read-only architecture review of the first draft each returned findings;
  this revision records the changes they led to (the first draft is not kept). Reviews are advisory.

## Origin

On 2026-11-25 the user said the dashboard is built around importing an Nmap file and asked for a SCAN button: the person
clicks it, a loading visual or progress bar runs, and the data populates without a manual import. Over one-question-at-a-time
decisions in chat the same day, the user chose: the scan **detects the local subnet and asks for confirmation** ("yes,
detect and confirm"); **Nmap is used and the user installs it** ("yes, continue with Nmap"), with no bundled copy and no
home-built scanner; **two fixed depths, Quick and Standard**; the **pre-built KEV/NVD index is built first** ("yes, build
the index first"); **all four protection layers** for the scan route ("yes, use all four layers"); and **each scan saved as a
new import** ("yes, save each scan as a new import"). The user also asked that the permission-prompt allowlist be held until
after this ADR work. This ADR records those decisions and the design that follows from them.

## Context

1. **The dashboard does not import anything today; the command line does.** The importers are
   `backend/scripts/import_network_observations.py` and `import_asset_list.py` over `app/netobs/importer.py`
   (`import_nmap_file`, `import_asset_list_file`). A search of `backend/` for those functions finds them only in those
   scripts, `app/netobs/`, and tests. The API only reads stored imports and writes local reports. A SCAN button is
   therefore the first route that creates network data and the first code that runs a program.
2. **Each import is its own record.** `app/netobs/records.py` defines an `ImportManifest` per import, and
   `app/netobs/summary.py` lists imports; nothing is overwritten by importing another file. A scan can be stored as one more
   import with no change to the data model.
3. **The passive package is mechanically passive, and the web process is boxed in.**
   `backend/tests/unit/netobs/test_architecture_boundary.py` forbids `app.netobs` from importing `socket`, `ssl`, `urllib`,
   `http`, `httpx`, `requests`, `aiohttp`, `smtplib`, `ftplib`, `telnetlib`, `subprocess`, `multiprocessing`, or `asyncio`, and
   from importing `app.api`, `app.analyst`, `app.mcp`, and the storage and model packages. It pins the modules outside
   `app.netobs` that may import it to five commands and three API modules, limits the API modules to `app.netobs.reader`
   (read-only) and `app.netobs.reports` (the one writer), and allows only `assess_network_observations.py` to import the
   assessment writer (`app.netobs.assess.store`). **Verified nuance:** these tests check direct imports only; `reports.py`
   already imports `get_observations_root` from the importer, so the importer module is loaded in the web process today.
   What the web process cannot do today is call a writer or start a program through a path the tests allow. The scan hand-off
   changes that, so it needs a new package with its own allow-list, and the tests it changes are named in D6.
4. **The importer needs version detection and traceroute, and nothing else from Nmap.** `app/netobs/nmap_xml.py` reads
   hosts, addresses (and a MAC only with `keep_mac`), host names, each port's state, the service's name, product, version,
   extra information and CPEs, and the traceroute hops. It does not read OS guesses or script output. The scan
   therefore needs service-version detection (`-sV`) and traceroute and has no use for OS detection (`-O`) or scripts. In a Phase 18 trial, OS detection added little (ADR-0030, 2026-11-24 amendment, item 6); that is a small sample, and it is the reason OS detection is left out of the first version, not a
   proof it never helps.
5. **An assessment takes about ten minutes today.** `app/netobs/assess/runner.py` reads every stored NVD page on every
   run (218 pages in the user's snapshot) and builds a vulnerability index limited to the names found in that one scan
   (`app/netobs/assess/matching.py`, `build_index`, `wanted_names`); it also loads the latest KEV and EPSS files in full.
   The Phase 18 closeout records the pre-built index as deferred ("a full assessment takes about ten minutes",
   `docs/phase-18/18g-closeout.md`). A button that finishes a scan and then leaves the page empty for ten minutes would
   feel broken, so the index comes first (D11). The floor after the index is the KEV and EPSS reading, not only NVD.
6. **The API has no authentication, and one network write route.** `docs/safety-and-scope.md` ("Current access-control
   posture") records a single-analyst, local-only posture with no login, deferred until the API or dashboard leaves the
   developer's machine. The only browser write route for network data is the local report route (ADR-0030, 2026-11-24
   amendment); the dashboard also has the ADR-0018 `HumanReview` routes. A route that causes packets to be sent is a far
   larger capability, so the protection layers in D9 are required before it exists. The dashboard runs on a different
   origin from the API (`backend/app/api/app.py`: `_DASHBOARD_ORIGINS`, `_DASHBOARD_ALLOWED_METHODS = ["GET", "POST"]`,
   `_DASHBOARD_ALLOWED_HEADERS = ["Accept", "Content-Type"]`), and the file says not to widen the headers without revisiting
   ADR-0018, so a token header is a CORS change that the ADR-0018 amendment must name.
7. **The mode is a gate that `active` would break today.** `mode.py` accepts `off` and `passive`; `active` raises
   `ActiveDiscoveryNotAuthorizedError`, and `create_app` calls `current_mode()` (`api/app.py`, the "fails startup here" line),
   so `active` does fail at startup now (verified). Every importer, the assessment runner, the baseline and summary code,
   and every data route call `require_passive_mode()`, which requires **exactly** `passive`. Making `active` live without
   more would make every import, view and the scan's own hand-off refuse in `active` mode. D3 therefore says `active` includes
   everything `passive` allows.
8. **The API can run in Docker, where a scan would target the wrong network.** `infra/Dockerfile` runs `uvicorn
   app.api.app:create_app --host 0.0.0.0` inside the container. On Windows a container sits on a virtual network, so
   subnet detection and Nmap would see the container's network, not the owner's LAN. The first version supports the local
   run only (D8). It also runs a single uvicorn process with no `--workers`, which the job state in D7 relies on.
9. **Nmap is separate software.** It is not a Python package, the application does not include it, and it must be installed
   by the person (Nmap's Windows installer also installs Npcap). Nmap's documentation recommends that programs read its XML
   output, which is how the importer already works (`nmap.org/book/output-formats-xml-output.html`, ADR-0030 Context 5).
10. **Progress can come from Nmap's own records, but this is not yet verified.** Nmap's XML format defines a `taskprogress`
    element with `task`, `time` and `percent` attributes and an optional `remaining` (`svn.nmap.org/nmap/docs/nmap.dtd`).
    **Not verified:** how `--stats-every` interacts with XML output on the current Nmap for Windows, and how reliably the
    element can be read while the scan runs (D12).
11. **Traceroute without administrator rights on Windows is not verified.** Nmap's install documentation says Windows
    restricts raw sockets and that Npcap works around it (`nmap.org/book/inst-windows`), and an Nmap developer message says
    an `--unprivileged` mode forces TCP connect calls for discovery and port scanning (`seclists.org/nmap-dev/2016/q3/256`).
    No source found says how `--traceroute` behaves unprivileged. It probably needs raw packets. This decides how rich the
    topology links are on a non-administrator scan, so it is a check (D12), and the application never elevates (D8).
12. **Names and addresses can leave the machine by a side channel.** Nmap resolves host names by reverse DNS by default, which
    sends a query containing each scanned address to the machine's configured resolver. **With traceroute, it also resolves
    the address of each hop, and a hop beyond the local network can be a public router address** (so the earlier
    "only private addresses" claim was wrong). The device-type rules use host names. D12 leaves the choice to the user on the corrected facts.

## Decision

1. **D1 - A SCAN button for the owner's own network.** Phase 19 lets a person start an Nmap scan of their own local
   network from the dashboard, watch its progress, cancel it, and have the result saved as a new import and assessed,
   without handling a file. The existing file import stays as the fallback. Statuses and assessments are unchanged:
   machine assessments for a human reviewer, never verdicts, nothing in them triggers an action.
2. **D2 - How this meets ADR-0030 D8.** Each condition that ADR set for active discovery, and where it is met:

   | ADR-0030 D8 condition | Met by |
   |---|---|
   | Off by default; reachable only through `NETWORK_DISCOVERY_MODE=active` | D3 |
   | Started by a human, never on a schedule, by an agent, or by a tool | D4 (a click and a confirmation each time), D9, D10. **Limit, stated plainly:** at the HTTP level the server cannot tell a person's click from a program on the same machine that copies the page's requests; a hostile local program is out of scope (D9), and the structural guarantee is that no agent, MCP, analyst or scheduled code path exists that can start a scan (D10) |
   | An explicit allowlist of ranges the owner configures; private by default; refusal of any target outside | D4 (attached-subnet rule and `NETWORK_SCAN_ALLOWED_RANGES`, server-side check) |
   | A recorded attestation of ownership or authorization | D5 |
   | Rate-limited and cancellable | D6 (a pinned timing template and `--max-rate`, a hard timeout) and D7 (Cancel) |
   | No exploit, no credential guessing, no intrusive checks | D6 (no scripts, no OS detection, a pinned light `--version-intensity`, fixed arguments), D14. Version detection does send probes to open ports and can upset a fragile service; the confirmation says so (Consequences) |
   | Every run audited | D8 (a scan record for every attempt, in the Phase 18 file pattern, not `audit.record_event`; it is a local file the person could edit by hand, so it is a record, not tamper-proof evidence) |
   | An unmistakable "active" label while it runs | D7 |
   | The agent tool surface keeps its Phase 13 prohibition | D10 |
   | Its own acceptance and its own `docs/safety-and-scope.md` amendment | This ADR's acceptance and D3's section |

3. **D3 - The mode, and the policy amendment (carried by this pull request).**
   - **On merge nothing changes.** `active` keeps raising at startup until 19D.
   - **When 19D merges, `active` becomes valid and includes everything `passive` allows.** The gate that requires exactly
     `passive` becomes a gate that requires `passive` or `active` (a new `require_data_mode()`, with `require_passive_mode()`
     kept for callers that must remain passive-only), `NetworkDiscoveryMode` and the API's mode schema gain `active`, and the
     tests and docstrings that say "reserved" (`mode.py`, `reader.py`, `docs/local-network-data.md`, ADR-0030's D4 table
     by an amendment note) are updated. 19D owns those files.
   - **The mode is fixed at startup, and the scan routes answer per request.** As today, an invalid mode fails `create_app`.
     The scan routes are always registered and answer 404 (like the other network routes) unless the mode is `active`, so
     tests that set the environment keep working. In `off` and `passive` the button is disabled with a reason.
   - **Policy text.** `docs/safety-and-scope.md` gains a "Phase 19 active network scan boundary" section, and its three
     existing "no scan" sentences (the Phase 16 section's two, and the Phase 18 section's passive-only paragraph and
     still-forbidden bullet) each gain "except as the Phase 19 boundary allows, once it takes effect". The Phase 13
     prohibition for the agent surface stands unamended.
4. **D4 - Targets (server-enforced).**
   - **What counts as "own network".** By default the target must lie inside a **subnet directly attached to this
     machine**, derived by the server from the machine's own interfaces (the detection mechanism is pinned in 19C; the proposal
     is Nmap's own interface listing, so `netscan` needs no socket code). The page proposes that subnet and shows it for
     confirmation. The person may narrow it to a sub-range, never widen it. A VPN or corporate network the machine is
     attached to is a network the machine is on, which is why the attestation (D5) matters and the confirmation names the target.
   - **Owner-configured ranges.** `NETWORK_SCAN_ALLOWED_RANGES` (a comma-separated list of CIDR ranges) replaces the
     attached-subnet rule when set: the target may then be any /24 inside those ranges. Every listed range must lie inside the
     three IPv4 RFC 1918 blocks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) by explicit containment, **not** by Python's
     `is_private`, which is also true for loopback, link-local, documentation and reserved ranges and false for 100.64/10.
     Anything else is an error at startup, never silently accepted. A public range is not supported in this phase.
   - **At most one /24** (256 addresses), IPv4 only. The network and broadcast addresses of a /24 are inside it and are
     scanned; the person's own gateway is a normal target.
   - **The target is a validated network, never a string passed on.** The server parses the text with the standard library
     into one IPv4 network and passes `str()` of that parsed network to Nmap, preceded by `--`. Hostnames, lists, Nmap range
     syntax, whitespace, IPv6 (including IPv4-mapped forms), leading-zero octets, and anything starting with `-` are rejected
     before any process starts. With hostnames rejected there is nothing to rebind.
   - The browser sends only a profile name and a target.
5. **D5 - Authorization, each time.** The confirmation dialog shows the target, the profile, the expected duration, a plain
   warning that probing can upset fragile devices such as old printers and cameras, and a checkbox ("I own this network or
   am authorized to scan it"). The server requires the attestation and records the same attestation text the importer
   records, in the scan record (D8) and the saved import's manifest.
6. **D6 - The runner, its profiles, and where it lives.**
   - **A new package, `app/netscan/`**, holds the only code that starts a program. `app/netobs` stays free of `subprocess`,
     `asyncio` and the other forbidden imports. `netscan` itself imports no `socket`, `ssl`, `urllib`, `http` or HTTP
     client: only Nmap sends packets.
   - **Tests that change, named so the widening is a decision:** in `test_architecture_boundary.py`, the allow-list of modules
     outside `app.netobs` that import it is extended by exactly the `app.netscan` modules that need `mode`, the importer, the
     assessment runner, and the assessment writer (`store`), and the API modules may import `app.netscan` and still only
     `reader` and `reports` of `app.netobs`; `test_only_the_assessment_command_writes_assessments` (the 18F rule that the
     API never writes an assessment) is amended to add `app.netscan`, and the ADR-0018 amendment in 19D says the web process now
     writes assessments after a scan; `docs/local-network-data.md` ("the dashboard never runs the assessment itself") is
     updated. A new test pins `netscan`: the only package under `app/` and `scripts/` (tests excluded) that imports
     `subprocess`, no analyst or MCP module imports it, and it imports no networking module. 19A separately adds one entry
     to `backend/tests/unit/publicdata/test_boundary_and_fixtures.py` for its own module.
   - **Nmap is run without a shell**, with `subprocess.Popen` from an argument list the server builds from a fixed template
     per profile, in a worker thread (the existing routes are synchronous; `asyncio.subprocess` is not used). Nothing from the
     browser, the environment, or a file is placed in an argument except the validated target (D4).
   - **Locating Nmap.** The runner looks for `nmap` on the system path and in Nmap's standard install folder, runs it once
     with its version flag, and records the version. If it is missing or too old to read, the feature reports exactly that
     and the button is disabled with a short message and the download link. The application never installs, downloads,
     bundles, or updates Nmap or Npcap.
   - **Profiles** (a proposal; the exact argument list is pinned in the 19C implementation note after the 19B checks, and
     the user confirms it there):

     | Profile | Ports | Always | Never |
     |---|---|---|---|
     | **Quick** (the default) | the 100 most common TCP ports | service-version detection at a pinned light intensity, traceroute, XML output, a pinned timing template with `--max-rate` and `--max-retries`, periodic progress, a hard host and overall timeout | OS detection, scripts, UDP, all-ports, aggressive mode, user-supplied arguments |
     | **Standard** | the 1000 most common TCP ports | the same | the same |

     Proposed overall timeouts are 10 minutes for Quick and 30 for Standard. At a timeout, a cancel, or a failure the whole
     process tree is stopped (a Windows-capable method chosen in 19C and tested with a fake Nmap) and nothing is saved.
   - **MAC addresses are dropped**, as in the importer's default. The button has no opt-in to keep them in this phase.
   - **Nmap's output is scan content.** The runner never logs the argument list, standard output, standard error, an address, or a
     host name; failure messages are fixed text; the job's status route carries counts and a state, never names. The XML is
     written only to a git-ignored staging directory under the local observations directory and is deleted on every outcome except
     a successful hand-off to the importer. The structured log formatter and the correlation-id middleware never see any of it.
7. **D7 - Jobs, progress, and the "active" label.**
   - **One scan job at a time, claimed atomically** (a check-and-set before any process is created, not a read then a start); a
     second request is refused. The job registry lives on the application state (`app.state`), one per application, never a
     module-level singleton. **One server process is assumed** (as `infra/Dockerfile` runs today); multiple workers and
     `--reload` are unsupported and the docs say so.
   - **States:** `running`, `importing`, `assessing`, `done`, `failed`, `cancelled`, `timed_out`. If the import is saved but the
     assessment fails, the outcome is **`imported_not_assessed`**: the import exists (it is real data) and the scan record says
     both facts; a person can run the assessment later. A scan that is stopped before the hand-off saves no import.
   - **Progress** comes from Nmap's own progress records when they can be read (Context 10) and is otherwise an indeterminate
     bar with elapsed time and a count of hosts found; the bar never invents a percentage. A **Cancel** button stops the
     process tree. While a job runs, every page shows a persistent **"ACTIVE SCAN"** label, which needs the page to poll the job
     state globally (a 19E requirement).
   - **Shutdown and restart.** The application's shutdown hook stops a running Nmap. Job state is in memory, so a restarted server
     does not remember a running job; the scan record shows it as `interrupted` (D8). A refreshed page finds a running job again
     only while the server process lives.
8. **D8 - Results, the scan record, and the environment.**
   - **A finished scan is saved as a new import** through the existing importer (the same size, element and entity limits and
     the same attestation, idempotent by hash), then assessed with the existing assessment, which is saved with the existing
     writer. A failed, cancelled, refused or timed-out scan saves no import.
   - **The scan record** is an append-only file in the same git-ignored local directory as the imports. Each attempt writes a
     start entry and a finish entry (time, profile, the **validated** target CIDR, Nmap version, the attestation text, the
     outcome, the import hash if one was saved); a start with no finish is shown as `interrupted`. It holds no host name,
     banner, address from the scan, or other scan content. **Refused attempts** write a fixed reason code and no raw request text,
     and are coalesced to at most one entry per reason per minute with a count, so a hostile page cannot flood the file. The file
     is opened for append only by the code, and a person with file access could still edit it by hand; it is a record, not
     tamper-proof evidence.
   - **Supported environment:** the application running directly on the person's own Windows machine, as a normal user. The
     application never requests or acquires administrator rights. In Docker, or when no attached private subnet is found, the
     button is disabled with a plain reason. Docker support is deferred and needs its own decision.
9. **D9 - Protecting the scan route (all four layers required).** The scan routes are refused unless each holds, and every
   route involved, **including the one that hands out the token**, passes layers 1 and 2:
   1. **Loopback only.** The request's peer is the loopback interface (`127.0.0.1`, `::1`, and `::ffff:127.0.0.1` all counted) and
      its `Host` header names `localhost`, `127.0.0.1` or `[::1]`, with an optional port (this also blocks DNS rebinding). The
      peer address and Host are read through an injectable seam so tests can supply them.
   2. **Origin check.** The `Origin` must exactly equal one of the dashboard's configured origins (`_DASHBOARD_ORIGINS`); a
      missing `Origin`, `null`, or a prefix or substring match is refused. The request must be `Content-Type: application/json`.
   3. **Per-session token.** The page fetches a random token (at least 32 bytes) once per server process from a `GET` route
      that passes layers 1 and 2, and sends it in a named header on every scan request. The server compares it in constant time,
      rotates it on restart, and never puts it in a URL or a log. A cross-origin page that triggers the `GET` cannot read the
      response, because the CORS allow-list names only the dashboard origins.
   4. **Confirmation and one at a time.** The attestation (D5) is in the request, a second scan is refused (D7), and every
      attempt, including a refused one, is recorded (D8).

   **CORS changes, named:** the dashboard's allowed headers gain the one token header (the file's own rule says to revisit
   ADR-0018 first), and the allowed methods gain any verb the cancel route uses (POST, if cancel is a POST). **ADR-0018 gets a
   trust-boundary amendment in 19D** naming the scan routes, the CORS change, and the web process now saving assessments.
   **Out of scope, stated:** a hostile program running as the same user on the machine can read the page's traffic, fetch the
   token, send any `Origin`, or run Nmap itself; these layers defend against other websites and accidental or cross-site
   requests, not against local malware. No login system is added.
10. **D10 - No agent, tool, or provider reach.** The scan cannot be started by the analyst, an agent, an MCP tool, or any
    scheduled job, because no such code path exists and the import test in D6 keeps it that way. No scan content or target
    reaches any external provider. The Phase 13 prohibition ("no network, port, or vulnerability scanning" on the agent
    surface) is unchanged. A local agent that speaks HTTP to the API is covered by the limit in D2.
11. **D11 - The index comes first (work item 19A).** A pre-built, hash-keyed index of the Phase 16 public data, built by a
    local command from the stored snapshots, which the assessment uses when it is current and otherwise falls back to
    today's path. It is passive (no packets, no program), derived from public data only, stored in the git-ignored
    public-data directory, and must produce an assessment identical to today's path on the same inputs. The NVD part is keyed on
    the NVD snapshots and the matching code; the KEV part on the KEV snapshot; and any EPSS part on the EPSS snapshot **and**
    the NVD key (it holds scores only for CVEs the NVD index can match), or else holds the whole EPSS file. A daily KEV or
    EPSS refresh therefore never forces a rebuild of the NVD part, and an NVD refresh never leaves a stale EPSS subset. It is not part
    of the scan and may merge before the rest of this ADR is built. Its target is that an assessment takes seconds, not
    minutes; the real figure is measured by the user on their own data.
12. **D12 - Gates and open decisions (not decided here).**
    - **Checks the user runs by hand first (19B):** whether Nmap's traceroute works as a normal user on the user's Windows
      machine, and what works with Npcap installed and not; whether the interface listing gives the attached subnet;
      whether `--stats-every` progress can be read from the XML while the scan runs; and the real time of Quick and Standard
      on the user's own network. Claude does not run scans; the user runs documented commands on their own network and
      reports. **The 19B note holds only yes or no outcomes and timings, never an address, host name, or Nmap output,** and
      its example commands use documentation ranges only. If traceroute needs elevation, the first version scans without it
      and the topology view says its links are fewer.
    - **Reverse DNS (Context 12):** keep Nmap's default (host names kept, which the device-type rules use; each scanned
      address, and each traceroute hop, is sent to the configured resolver, and a hop can be a public address), or turn it off
      for the scan (`-n`: no queries and no host names, so device typing loses its name signal). Recommendation, on the
      corrected facts: **turn it off for hops but keep it for the scanned hosts** if Nmap can do that (to be checked in 19B);
      otherwise keep the default for the first version and say so on the confirmation dialog. The user decides before 19C.
    - **The profile arguments and timeouts (D6):** pinned in the 19C implementation note.
    - **Deferred, each needing its own ADR:** Docker, IPv6, public ranges, scheduled or repeated scans, UDP, all-port scans,
      OS detection, scripts, a built-in scanner, multiple server workers, and a login system.
13. **D13 - Work items** (each its own ADR-0027 task; lanes are a plan, and files are disjoint at any one time).

    | ID | Outcome (planned) | Lane | Starts |
    |---|---|---|---|
    | **19A** | The pre-built vulnerability index and its build command (D11), with a test that proves the assessment is unchanged | Codex | On acceptance |
    | **19B** | The by-hand checks (D12), recorded in a note, and the reverse-DNS decision | The user, then Claude records | On acceptance, in parallel with 19A |
    | **19C** | `app/netscan/` and its tests: Nmap discovery, subnet detection, target validation, the argument builder, the runner (thread, timeout, cancel, progress), the import and assessment hand-off, the scan record, and the new and amended architecture tests (D6) | Claude | After 19A is merged and 19B is recorded |
    | **19D** | The API routes with the four layers (D9), the token route, the app-state job registry and the shutdown hook, the mode becoming live (`mode.py`, `reader.py`, the API mode schema, the docs), the CORS change, and the ADR-0018 amendment | Claude | After 19C |
    | **19E** | The dashboard: the SCAN button and its disabled states, the confirmation dialog, the progress bar and Cancel, the global "ACTIVE SCAN" label, the frontend mode type, and the frontend mutation-boundary test | Codex | After 19D's API contract is merged |
    | **19F** | Closeout: documentation current (including the README sentence "sends no packet and runs no scan"), the exit criteria checked, and the user's own manual run | Claude | After 19E |

    Two guard tests (`test_architecture_boundary.py`, `test_boundary_and_fixtures.py`) are edited by 19A (Codex) and later by
    19C and 19D (Claude); the order in the table keeps those edits serial, and 19C re-reads both before starting. Between 19D
    and 19E the API accepts `active` while the old frontend does not know the value; the feature is not usable then, and the
    person is told not to set `active` until 19E merges.
14. **D14 - Non-goals.** No exploit, proof of concept, credential testing, or intrusive check. No scan outside the owner's
    attached or allowed private ranges, none above one /24, and none started by anything but a person's click. No remediation,
    patching, blocking, quarantining or change of any system. No bundled or downloaded Nmap or Npcap, no use of administrator
    rights by the application, and no new Python dependency. No change to the synthetic assessment pipeline, the
    `HumanReview` mutation set, or the existing passive importers (the file import keeps working unchanged). No scan data
    committed, written to any log or console, or sent to any external service. No authentication system.
15. **D15 - Exit criteria** (observable; none is claimed met here). The phase closes when 19A to 19F are done or waived by
    the user in a recorded comment, and:
    - with the mode `off` or `passive`, the scan routes answer 404 and the button is disabled with a reason; with `active`
      and no Nmap, the button is disabled with a reason; with `active` and Nmap, it works; and in `active` the file import and
      the views still work;
    - the server refuses a target outside the attached subnet or the allowed ranges, above one /24, malformed (including
      hostnames, lists, leading zeros, IPv6 and a leading dash), or sent without the attestation, the token, an exact dashboard
      origin, a loopback peer and a local Host, or a JSON content type, each proven by a test; a test proves that two
      simultaneous requests start exactly one scan; and a test proves refused attempts cannot grow the scan record without
      bound;
    - Nmap is started without a shell from a fixed argument list, and a test proves no browser-supplied text reaches an
      argument other than the validated network;
    - a finished scan appears as a new import and is assessed; a cancelled, failed or timed-out scan saves nothing; an import
      saved with a failed assessment is recorded as `imported_not_assessed`; every attempt leaves a scan record with no scan
      content; and a test proves no argument list, Nmap output, address or host name is written to any log;
    - the architecture tests prove `app.netobs` is still passive, that only `app.netscan` imports `subprocess` and no network
      module, and that no analyst, provider or MCP module reaches the scan code;
    - the assessment after a scan takes seconds on the user's own data (19A), measured and recorded;
    - the user ran a real scan of their own network from the button, and the result matched a scan they ran by hand;
    - every committed fixture, test and screenshot uses only the documentation address ranges and invented private ranges, and
      invented names.

## Acceptance record

**Accepted.** The user merged the pull request that carries this ADR (PR #197, 2026-11-26). That acceptance took in D3's
policy section and authorized 19A and 19B only; each later work item was authorized in conversation and landed by its own
pull request (19A #198 and #199, 19G #201, 19C #208, 19D #209, 19E #211, 19F #217, 19H #228 and #230, 19I #231, #232 and
#233). Phase 19's closeout, with each exit criterion and what is still open, is `docs/phase-19/19f-closeout.md`.

## Alternatives considered

- **ALT-1 - Bundle Nmap with the application.** Rejected: Nmap and Npcap have their own redistribution licenses, bundling
  makes the project responsible for shipping scanner security updates, and the application would carry a binary it never
  audits. The person installs it and the application detects it.
- **ALT-2 - Write a Python scanner and drop Nmap.** Rejected for this phase: a connect scan is easy, but accurate service and
  version identification relies on a probe database built over decades, and wrong versions produce wrong vulnerability
  matches. It may return as a separate, clearly lower-confidence mode under its own ADR.
- **ALT-3 - Let the person type any target and any options.** Rejected: free text reaching a scanner is both a safety risk
  (scanning networks the owner does not control) and an injection risk. The server owns the arguments and validates the
  target.
- **ALT-4 - Run the scan inside the Docker container.** Rejected for the first version: the container sees the wrong
  network (Context 8), and host networking would need a separate decision.
- **ALT-5 - Replace the displayed data with each scan.** Rejected: a failed scan could damage what the person has, and it
  loses history and the baseline comparison. Each scan is a new import.
- **ALT-6 - Add a login system first.** Rejected as out of scope: the risks this phase addresses are other websites and
  cross-site or accidental requests, which loopback, origin, token and confirmation address without accounts. A hostile
  program already running as the person on the same machine is not addressed by a login either, and is out of scope.
- **ALT-7 - Ship the button before the index.** Rejected: the page would sit empty for about ten minutes after every scan.
- **ALT-8 - Put the runner in `app.netobs`.** Rejected: it would weaken the passive guarantee ADR-0030 D5 made and its test.
- **ALT-9 - Allow any private /24 by default.** Rejected after review: it would accept a corporate, university or VPN network the
  machine can reach. The default is a subnet attached to this machine; wider ranges need the owner to set them.

## Consequences

- **Policy change:** the project moves from "never sends a packet" to "sends packets only when the owner clicks, to a network
  the owner's machine is on or the owner has allowed, with Nmap the owner installed". The previous guarantee is kept for every
  other path by a structural test, not only by wording.
- **New risk surface:** the first code that starts a program, the first route that causes packets to be sent, and the first time
  the web process writes an assessment. The controls are the four layers, the fixed arguments, the range rule, the scan record,
  and the architecture tests.
- **A scan can still disturb fragile devices.** Version detection sends probes to open ports, and some printers, cameras and old
  embedded services react badly. The profiles are limited, the rate, retries and version intensity are pinned, and the
  confirmation says so, but the risk is not zero.
- **The scan record is not tamper-proof,** and the layers do not stop local malware.
- **Windows detail is unverified** (traceroute rights, progress records, Npcap, the interface listing), which is why 19B precedes 19C.
- **Reversibility:** each item is a reviewed change undone by a revert pull request; with the mode unset the feature is off.

## Relationship to other records

- **ADR-0030:** this is the later ADR its D8 requires; D1 to D7 there (passive import, the file importers, the statuses) are
  unchanged, its D4 mode table gains an amendment note in 19D, and ALT-3 there ("wrap an existing scanner") is overtaken by this
  ADR under D8's conditions.
- **ADR-0018:** the trust boundary gains the scan routes, the CORS change, and the web process writing assessments, by an amendment
  written in 19D. **ADR-0009:** its revisit conditions are unchanged and are not triggered while the application stays on the
  person's own machine.
- **ADR-0020 (Phase 13):** the agent surface keeps its prohibition on scanning.
- **ADR-0029 / ADR-0031:** unaffected. 19A reads their snapshots and changes none.
- **ADR-0027:** the method for every item.

## Evidence index

| Claim | Source |
|---|---|
| Imports are done by scripts, the API reads | `backend/scripts/import_network_observations.py`, `backend/app/netobs/importer.py`; a search of `backend/` for `import_nmap_file` and `import_asset_list_file` (2026-11-25) |
| Each import is a separate record | `backend/app/netobs/records.py` (`ImportManifest`), `backend/app/netobs/summary.py` |
| The boundary tests and their allow-lists | `backend/tests/unit/netobs/test_architecture_boundary.py`; `backend/tests/unit/publicdata/test_boundary_and_fixtures.py` |
| `reports.py` already imports the importer module | `backend/app/netobs/reports.py` (`from app.netobs.importer import get_observations_root`) |
| `active` fails at startup; every gate requires exactly `passive` | `backend/app/netobs/mode.py`; `backend/app/api/app.py` (`create_app` calls `current_mode()`); callers of `require_passive_mode` |
| The importer's inputs | `backend/app/netobs/nmap_xml.py` |
| The assessment reads every NVD page each run | `backend/app/netobs/assess/runner.py`, `matching.py`; `docs/phase-18/18g-closeout.md` |
| Assessment `coverage` is a `dict[str, int]` | `backend/app/netobs/assess/records.py` |
| CORS origins, methods, and headers | `backend/app/api/app.py` (`_DASHBOARD_ORIGINS`, `_DASHBOARD_ALLOWED_METHODS`, `_DASHBOARD_ALLOWED_HEADERS`) |
| The API runs in Docker bound to `0.0.0.0`, one process | `infra/Dockerfile` (the `CMD` line) |
| Single-analyst, local-only access posture | `docs/safety-and-scope.md`, "Current access-control posture" |
| `taskprogress` exists in Nmap's XML | `https://svn.nmap.org/nmap/docs/nmap.dtd` (read 2026-11-25); behavior with `--stats-every` **not verified** |
| Windows raw-socket restriction and Npcap | `https://nmap.org/book/inst-windows` (as found by search 2026-11-25; the page text was not read in full) |
| An unprivileged mode forces connect scans | `https://seclists.org/nmap-dev/2016/q3/256` (2016 message, as found by search; current behavior **not verified**) |
| Traceroute behavior unprivileged on Windows; Nmap's interface listing on Windows | **Not found**; open checks (D12) |
| OS detection added little in a trial | `docs/adr/0030-...md`, 2026-11-24 amendment, item 6 |


## Amendment (2026-11-26, accepted): MAC addresses, the 19B check list, and work item 19G

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #200, 2026-11-27). It records
the consequences for this ADR of the ADR-0030 amendment of the same date (MAC addresses kept locally by default, used only to
recognize the same host). D1 to D15 stand except where this one changes them.

1. **D6, the MAC sentence (and Context 4's "and a MAC only with `keep_mac`").** "MAC addresses are dropped, as in the importer's default. The button has no opt-in to keep them in
   this phase" is replaced by: the scan's result goes through the importer, so a MAC is kept if Nmap reports one and the
   Phase 18 rule in force applies (dropped until 19G merges, kept locally by default after). The button adds no option of its own
   and never asks Nmap for more than it reports. The application still never elevates.
2. **D12, the 19B checks gain one.** Whether a normal-user scan, run with the profile's proposed arguments, records MAC
   addresses at all. The 19B note records only yes or no and a count, never an address.
3. **D13, a new work item.** **19G** (Claude; after the ADR-0030 amendment is accepted; independent of 19C to 19F): the importer
   defaults, `--drop-mac`, and `baseline-deviation-v3`, as the ADR-0030 amendment item 9 lists. It owns files that 19C to 19F do
   not touch. D13's rule that Claude's and Codex's files are disjoint at any one time still holds.
4. **Why it belongs here.** The scan button makes repeated scans of one network routine, and repeated scans are where an
   address-only identity would produce false "new host" findings whenever the router gives a device a new address. 
5. **More work items, from the ADR-0030 amendment on the vendor and device names (same date).** **19H** (the maker Nmap
   reports, shown as a clue and used as one more weak signal in the device-type rules) and **19I** (device names the person
   locks and unlocks) **start after 19E merges** (and after 19G), in that order, because they edit the dashboard and API files that
   19D and 19E own, so the rule that Claude's and Codex's files are disjoint at any one time holds. Both are split Claude then
   Codex after the API contract merges. 19G stays independent of 19C to 19F. The maker exists only if Nmap reports a MAC, so the 19B check list also records whether a
   normal-user scan records the maker's name.
