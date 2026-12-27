# 0030. Define Phase 18: passive network asset import and a topology view (defensive, local, opt-in)

## Status

**Accepted** by the user on 2026-11-20 (see "Acceptance record"). It was proposed by Claude the same day at
the user's direction (see "Origin"). Acceptance is a scope decision: it authorizes the
`docs/safety-and-scope.md` amendment described in D3, and nothing else.

- **Passive and import-only first.** The application sends no packet to any host. It reads files the
  owner already has about their own network. Active scanning is **not** part of this ADR (D8 records the
  conditions a later ADR must meet).
- **Off by default, opt-in, local.** Nothing in this phase runs unless the person hosting the
  application turns it on (D4).
- **Planned, not done.** Every item under "Decision" is a plan. Each becomes work only as its own
  ADR-0027 task (D9); acceptance of this ADR starts none by itself.
- **Evidence convention.** Each claim in "Context" cites a path, a record, or a primary source and says
  where a source could not be verified. What is unverified is listed in D10 as a gate or an open
  decision, not assumed.

## Origin

On 2026-11-20 the user asked whether the project scans a network and reports vulnerabilities, and whether
a person hosting it locally could choose between active and passive scanning. The answer was no (see
Context 1 and 2). The user asked to incorporate it, and to add a topology graph that appears as a scan
or import discovers the network, so a person can see what is good, bad, normal, and suspicious. Claude
recommended a passive, import-only first step with active scanning as a later, separately approved step,
and the user answered "go with your recommendation". This ADR records that plan.

## Context

1. **The project does not scan today, and policy forbids it.** No scanning code exists in the
   repository (a search of `backend/`, `frontend/src/`, and `docs/` for `nmap`, `masscan`, `port scan`,
   `network scan`, `scapy`, `shodan`, and raw `socket` imports finds only the policy text that forbids
   scanning and unrelated test comments about import scans). `docs/safety-and-scope.md` forbids it in three places: "Phase 16 real public
   dataset boundary" ("any scanning of or interaction with a real system" and "The system never
   patches, blocks, scans, or changes anything"); the Phase 13 section ("No network, port, or
   vulnerability scanning, and no exploit execution", for the agent tool surface); and "Mandatory
   constraints" (no component may combine reading sensitive data with an external action without a
   human decision between them). ADR-0029 D7 lists "no scanning of any system" as a non-goal.
2. **The application has no host or network model.** Its entities are synthetic and tactical-themed
   (ADR-0006; `backend/app/schemas/entities.py`, `scenario.py`). The records that carry assessments are
   typed synthetic-only: `is_synthetic: Literal[True]` in `backend/app/schemas/assessment.py`,
   `audit.py`, `claims.py`, `analyst.py`, with an ingestion gate (`backend/app/services/ingestion.py`)
   and a non-nullable column (ADR-0029 Context 2). Network observations cannot flow through those
   records, and this phase does not change them (D5).
3. **Phase 16 supplies the vulnerability side.** ADR-0029 allows exactly three public sources (CISA
   KEV, EPSS, NVD) for defensive vulnerability prioritization; 16A is done and 16B to 16E have not
   started (`docs/roadmap.md`, Phase 16 row). A software identification from the owner's network is the
   input that turns those public records into "which of my systems is affected", with a human deciding.
4. **The data would be a new data class.** `docs/safety-and-scope.md` excludes "non-public data of any
   kind" and protected personal data. Addresses, hostnames, open ports, and device names from a real
   network are non-public, and a hostname can name a person (for example a phone). That data is the
   owner's own, but it needs its own rules (D3), and it must never leave the machine, including through
   the optional external analyst provider (Phase 6: `ANALYST_PROVIDER=anthropic`, read in
   `backend/app/config.py`).
5. **Nmap XML as the first input (verified 2026-11-20).** The format is documented as intended for
   programs ("I strongly recommend that programmers interact with Nmap through the XML interface",
   `nmap.org/book/output-formats-xml-output.html`) and defined by `nmap.dtd`
   (`github.com/nmap/nmap`, `docs/nmap.dtd`). Names used here, from the DTD: `nmaprun` (attributes
   `scanner`, `args`, `start`, `version`, `xmloutputversion`); `host` with `status`, `address` (`addr`,
   `addrtype`), `hostnames/hostname` (`name`, `type`), and `ports/port` (`protocol`, `portid`) holding
   `state` and `service` (`name`, `product`, `version`, `extrainfo`, `method`, `conf`) with `cpe`
   children such as `cpe:/a:openbsd:openssh:5.3p1`. **Not verified:** whether current Nmap output
   carries a DOCTYPE or a stylesheet processing instruction (the book's sample is from Nmap 5.59BETA3
   and shows no DOCTYPE and one stylesheet instruction), and neither page gives guidance on parsing
   untrusted XML. The parser therefore applies its own limits (D5).
6. **Matching software to vulnerabilities is the hard part.** KEV entries carry a vendor and product
   name and a CVE, not a CPE; matching an Nmap service string to a CVE is fuzzy and has false positives
   and false negatives. NVD CPE configurations improve it but need the NVD snapshot (Phase 16, 16B to
   16D). The status rules (D6) therefore claim "possible match", cite their evidence, and carry a
   confidence, never a verdict.

## Decision

1. **D1 - A passive, import-only network phase.** Phase 18 lets a person import observations about
   their own network from files into local, hashed records, derive a deterministic status for each
   asset with the evidence behind it, and view the result as a topology graph and an equivalent table.
   The application sends no packet to any scanned or observed host. It takes no remediation or other
   action, and nothing in it is a decision: statuses are machine assessments for a human reviewer.
2. **D2 - Inputs (an allowlist).**

   | Input | Used for | Notes |
   |---|---|---|
   | Nmap XML (`-oX`) | Hosts, addresses, hostnames, ports and states, service names, products, versions, CPEs | First, and the only one in 18B |
   | A plain CSV asset list (a documented column set) | Hosts the owner knows about but did not scan | 18C |

   Any other input (Zeek logs, flow records, ARP or DHCP tables, packet captures, cloud inventories,
   software bills of materials) needs the user's approval of that input and its parsing limits first.
3. **D3 - Policy amendment (on acceptance).** `docs/safety-and-scope.md` gains a "Local network
   observations" section that adds exactly one data class, the **owner's own network observations,
   imported from files, kept local**, and states: the application sends nothing to any observed host
   (passive only); no observation or field derived from it ever leaves the machine, including in any
   prompt to an external analyst provider (enforced by an architecture test, D5); the data is stored
   only in a git-ignored local directory and is never committed (fixtures use the documentation address
   ranges, D5); a person attests at import that the data describes a network they own or are
   authorized to assess, and the attestation is recorded in the manifest; MAC addresses are dropped at
   import unless the owner opts in, and hostnames stay local (never in a commit, a README screenshot, or
   a published artifact). It keeps every other constraint unchanged: no autonomous action, no personal
   data beyond what the owner's own network contains and keeps local, no third-party networks, human
   authority over every consequential decision. The amendment is its own task (18A) and is not made by
   accepting this ADR alone.
4. **D4 - The mode setting.** A local environment variable, `NETWORK_DISCOVERY_MODE`, read the way
   `ANALYST_PROVIDER` is, with three meanings:

   | Value | Meaning |
   |---|---|
   | `off` (the default and the value when unset) | Import commands refuse; the API serves no network data; the dashboard shows no topology page |
   | `passive` | Import commands and the read-only views work; the application still sends nothing to any host |
   | `active` | **Reserved and rejected** with a clear error until a later ADR accepts active discovery (D8) |

   An unrecognized value is an error, never a silent default. When the mode is not `off`, every surface
   that shows network data says so with a persistent label (a third labeling mode beside "synthetic data"
   and "public dataset"): for example "LOCAL NETWORK DATA, passive import". It never shows the synthetic
   banner for that data, as ADR-0029 D4 requires for real data.
5. **D5 - Records, storage, and safeguards.**
   - New record types, separate from every existing one: an import manifest (source file name, SHA-256,
     size, tool and version read from the file, import time, the attestation), an asset, a service
     observation, and a link between assets. Each carries `data_origin: local_network_observation` and
     the manifest's hash. They are never labeled synthetic, and the `is_synthetic: Literal[True]`
     schemas, their ingestion gate, and the database are **unchanged**.
   - **No migration, no database table, and no new dependency** in the first items: records live as
     hashed files in a git-ignored local directory, as Phase 16 snapshots do, and parsing uses the
     standard library. A later item may propose persistence, with its own ADR amendment.
   - **XML safety.** The importer enforces a file-size cap and an element-count cap; it rejects a
     DOCTYPE that has an internal subset or any entity declaration, accepts a bare DOCTYPE or none, and
     resolves no external entity, no network reference, and no stylesheet. It reads only the files the
     person names.
   - **No egress.** An architecture test forbids any module under `backend/app/analyst/` (including
     its `providers`) and `backend/app/mcp/` from importing the new record types, and the import and view
     code opens no network connection.
   - **Fixtures are synthetic.** Test and demo data use only the documentation ranges `192.0.2.0/24`,
     `198.51.100.0/24`, `203.0.113.0/24` and private ranges invented for the purpose, and names ending in
     `.example` or `.invalid`. No real scan output is ever committed.
6. **D6 - Statuses (deterministic, explained, never a verdict).** Each asset gets one or more statuses
   from versioned rules, with the evidence, the rule version, and a confidence, and each is shown as a
   machine assessment that has not been reviewed. The first proposed definitions (open for the user, D10):

   | Status | Proposed rule |
   |---|---|
   | **Bad** | A service on the asset has a possible match to a vulnerability in the KEV snapshot (shown with the CVE, the KEV date added, the snapshot date, and the match confidence) |
   | **Suspicious** | The asset deviates from an accepted baseline: a new host, a new open port or service, or a changed service version. The baseline is an earlier import that a **person** accepts; nothing is accepted automatically |
   | **Good** | The software on the asset is identified, matches the baseline, and has no possible match in the dataset snapshot. Always worded "no known issues as of <snapshot date>", never "safe" |
   | **Normal** | In the baseline and unchanged, but the software could not be identified well enough to check for vulnerabilities |
   | **Unknown** | Not enough information to say |

   Precedence when several apply: Bad, then Suspicious, then Good or Normal; the asset keeps every
   status it earned and the view shows all of them. Absence of evidence is not evidence of safety, and
   the labels and the legend say so. No status triggers any action.
7. **D7 - Non-goals.** No packet sent by the application. No active scan, probe, ping sweep, banner grab,
   or any other interaction with a host. No exploit, proof of concept, or credential testing. No
   remediation, patching, blocking, quarantining, or change of any system. No third-party or public
   network data, and no data from a network the person does not own or is not authorized to assess. No
   cloud upload, telemetry, or external provider ever sees the data. No automatic baseline acceptance. No
   new dependency, no database table, and no migration in 18A to 18C. No change to the synthetic
   assessment pipeline, its human-review workflow, or the `HumanReview` mutation set. No radar, sweep,
   crosshair, map, or targeting visuals (ADR-0018 D16).
8. **D8 - Active discovery (deferred; conditions recorded now).** Active scanning is **not** authorized
   here. A later ADR may propose it only if it meets all of these: off by default and reachable only
   through `NETWORK_DISCOVERY_MODE=active`; started by a human, never on a schedule or by an agent or tool;
   limited to an explicit allowlist of address ranges the owner configures (private ranges by default;
   a public range needs a stated reason), with a recorded attestation of ownership or authorization, and
   refusal of any target outside the list; rate-limited and cancellable; no exploit, no credential
   guessing, no intrusive checks; every run audited; the dashboard shows an unmistakable "active" label
   while it runs; and the agent tool surface keeps its Phase 13 prohibition (no tool may start a scan).
   That ADR needs its own acceptance and its own `docs/safety-and-scope.md` amendment.
9. **D9 - Work items** (each its own ADR-0027 task after acceptance; lanes are a plan).

   | ID | Outcome (planned) | Lane |
   |---|---|---|
   | **18A** | The `docs/safety-and-scope.md` amendment (D3), a `docs/local-network-data.md` handling note (inputs, limits, attestation, what is never committed), and the roadmap row | Claude |
   | **18B** | Record types, the import manifest, a hardened Nmap XML importer and an import command (mode-gated, attestation required), the architecture test (D5), and synthetic fixtures with tests | Claude |
   | **18C** | A CSV asset-list importer and a summary command over an import (counts, subnets, services), after 18B | Codex |
   | **18D** | The baseline mechanism (a person accepts an import) and the deterministic status rules (D6) with evidence, including matching to the Phase 16 snapshots; starts after 16B to 16D, or with KEV-only name matching if the user chooses to proceed earlier | Claude |
   | **18E** | A read-only API over a local import and the mode status, and the dashboard's mode label and an empty state (an ADR-0018 trust-boundary amendment for the new routes) | Claude |
   | **18F** | The topology view: first a design pass in the room (graph and table, the status shapes, the legend, the spawn-in motion and its reduced-motion fallback), then the implementation | Claude, then Codex or Claude |
   | **18G** | Closeout: documentation current, exit criteria checked | Claude |

   18A to 18C do not depend on Phase 16. 18D depends on 16B to 16D for its data. Claude's items and
   Codex's items own disjoint files (named per task).
10. **D10 - Gates and open decisions** (not decided here; the user answers before the item that needs
    them).
    - **Status definitions (D6):** especially what "Good" means and whether "Bad" should wait for NVD
      configuration matching to reduce false positives.
    - **Ordering:** whether Phase 18 starts before Phase 17 (the evaluation design note, 16E) and before
      Phase 15's implementation part 2 and the motion lab, or after them. Claude's recommendation is to
      finish the Phase 15 design pass first so the topology view is built on the final design system,
      and to start 18A to 18C in parallel because they touch no frontend file.
    - **Further inputs (D2)** and their parsing limits.
    - **Persistence and review records:** whether node statuses ever need a recorded human review (a
      new review record type and a migration, with its own ADR amendment), or stay "shown, not reviewed".
    - **Graph rendering:** hand-written SVG with no dependency (the default) or a named library, decided
      in the 18F design pass. The default view must also be usable without the graph (a table with the
      same statuses), because a graph alone does not meet the accessibility baseline (ADR-0018 D15).
    - **MAC addresses and hostnames:** the proposed default (drop MACs, keep hostnames local) is the
      user's to confirm.
11. **D11 - Exit criteria** (observable; none is claimed met here). The phase closes when 18A to 18G
    are done or waived by the user in a recorded comment, and:
    - the safety-and-scope amendment is merged and adds only the data class in D3;
    - with `NETWORK_DISCOVERY_MODE` unset or `off`, the import command refuses, the API serves no network
      data, and the dashboard shows no topology page; with `active`, startup fails with a clear error;
    - the Nmap importer rejects an oversized file and a file with an entity declaration, accepts a
      valid synthetic file, and a second import of the same file reproduces the same hash;
    - an architecture test proves no analyst, provider, or MCP module can reach the new record types;
    - the topology view and its table show each asset's statuses with their evidence, label the data as
      local network data, work with the keyboard, name every status in text and shape (not color alone),
      respect reduced motion, and use only synthetic data in every committed screenshot and fixture;
    - no packet-sending code, no migration, and no dependency was added (until a decision under D10
      says otherwise), and the existing synthetic pipeline and its tests are unchanged.

## Amendment (2026-11-22): the topology view, device details, and local reports

At the user's direction (2026-11-22) the topology view is scoped more fully. The user described it as a map of the
network, in the spirit of Cisco Packet Tracer, that shows devices and IoT; where the person clicks a device and sees
its issue categories and the reasons for them; where more detail the scan picked up can be expanded; and where a
ticket or report can be opened from the device. The user then chose, in answer to one question, that **a ticket or
report is local only in the first version**. This amendment records that scope. D1 to D8 and D11 are unchanged.

1. **Device types (inferred, never asserted).** 18D adds a deterministic, versioned classification of each asset into
   a device type: router or gateway, network device, server, workstation, printer, camera, other IoT or embedded
   device, and unknown. The rules read only the imported data (service names, products, versions, CPEs, host-name
   patterns, and a MAC vendor only if the person opted to keep MAC addresses). Each classification shows its
   evidence and a confidence, and says "inferred". It is a label to help a person read the map, never a determination.
2. **Issue categories and reasons.** Alongside the D6 statuses, each asset lists the categories that apply, each with
   the rule, its evidence, and a confidence, and each a machine assessment not yet reviewed:
   - a possible match to a known-exploited vulnerability (KEV snapshot), or to a vulnerability with a high EPSS score;
   - a deviation from an accepted baseline (new host, new open port or service, changed version);
   - an exposed legacy or cleartext service (for example telnet or ftp) found open;
   - software that could not be identified well enough to check.
   Categories describe what was observed and why it matters for review. They give no exploitation steps, no proof of
   concept, and no step-by-step remediation; vendor advisory links are references only and are never fetched.
3. **The map and the device panel (18F).** The topology view shows assets as typed nodes (icon, shape, and text label
   for the device type), links from the recorded traceroutes, and each node's status and issue categories as text
   and shape as well as color. Selecting a node opens a panel with the issue categories and their reasons; a
   control expands everything the import recorded for the device (addresses, host names, ports and states,
   services, versions, CPEs, and its links). A table with the same content is the accessible equivalent. The nodes
   spawn in as the import loads, with the motion decisions of the design record (opacity and transform, once, off under
   reduced motion). The view is designed in the room first (D9, 18F).
4. **Local reports (new item 18H).** From a device, a person may **create a report** (the user's word is ticket): a
   record that the person creates, containing the device, the issue categories they select, the evidence as shown,
   and a note they write. It is stored in the same git-ignored local directory as the import, and it can be
   exported as a file (Markdown or JSON) that the person chooses to save and share. A report is a **human act** that
   records a person's observation for follow-up; it does not approve, reject, escalate, or decide anything, and it
   triggers no action. Every export is labeled as containing local network data. **No connector to any external
   ticketing or reporting system is part of this ADR**; one-way export to a system the person runs would need its
   own ADR, because it moves network data off the machine.
5. **A new write surface, bounded.** Reports are the first thing in Phase 18 that is written by a person through the
   application. 18H therefore needs an amendment to the ADR-0018 trust boundary for one local write route (create
   and read a report) and nothing else, no dependency, and no database table in its first form (hashed files, as
   the imports are). It adds no mutation to `HumanReview` or to the synthetic pipeline.
6. **The live map is deferred.** A map that appears during a scan needs the application to run the scan, which is
   active discovery and stays deferred to its own ADR (D8). In this version the map appears when an import is
   opened, which is after a scan the person ran with their own tool.
7. **Work items.** 18D gains the device-type classification and the issue categories (item 1 and 2). 18F is the topology
   view, the device panel, and the expandable details (item 3). **18H (new, Claude, after 18E and the 18F design
   pass):** local reports and export (item 4 and 5). 18G (closeout) follows 18H.
8. **Added exit criteria.** The map and its table show device types and issue categories with their evidence and say
   "inferred"; the device panel and the expandable details work with the keyboard and name every state in text and
   shape; a report can be created from a device, is stored locally, is never sent anywhere, and exports as a file
   labeled as containing local network data; nothing is sent to an external system; and the architecture test still
   proves that no analyst, provider, or MCP module can reach the records or the reports.
9. **Open decisions (for the user, before the item that needs them).** The device-type list and which signals may be
   used (in particular whether MAC vendor lookup is allowed when MACs are kept); the issue-category list and the
   legacy-service list; the report's fields and export formats; and where the export is saved.

## Acceptance record

- Accepted by the user in chat on 2026-11-20: "I accept ADR 0030, merge #134".
- Acceptance authorizes the D3 amendment as task 18A and no other work.
- **Amendment (2026-11-22):** the user chose a local-only ticket or report in chat ("Yes, we will start with local only"). The user instructed the merge of its pull request ("merge #140", 2026-11-22), which accepts it.

## Alternatives considered

- **ALT-1 - Build active scanning first.** Rejected: it is the highest-risk capability (it touches real
  systems, and misconfiguration can reach networks the owner does not control). The import path
  delivers most of the value (inventory, vulnerability matching, topology) without sending a packet, and
  proves the review flow before any probe exists.
- **ALT-2 - Passive sniffing from a network interface.** Rejected for now: it needs elevated
  privileges and captures third-party traffic and payloads, which raises the personal-data problem
  sharply. A future ADR can reconsider it with its own limits.
- **ALT-3 - Wrap an existing scanner (run Nmap from the application).** Rejected: it is active scanning
  by another name and needs D8's conditions first.
- **ALT-4 - Only a table, no graph.** Rejected as the sole view, since the user asked for a topology
  graph; the table stays as the accessible equivalent.
- **ALT-5 - Store imports in the database now.** Rejected for the first items: a migration on a new
  data class should follow the file-based first step and its review, as Phase 16 did.
- **ALT-6 - Let an LLM summarize the network.** Rejected: the data must not leave the machine and the
  statuses must stay deterministic and explainable.

## Consequences

- **Risk carried:** match quality (Context 6). A status can be wrong; the design shows the evidence and
  a confidence and never a verdict, and the exit criteria require a hand-checked fixture.
- **Privacy surface:** a new class of local, non-public data. The safeguards are structural (no egress by
  test, local git-ignored storage, synthetic fixtures), not only written rules.
- **Policy change:** the project's stance moves from "never touches a real system" to "reads the owner's
  own observation files"; active discovery remains forbidden and is the largest later decision.
- **Scope pressure:** this competes with Phase 15's remaining work, Phase 16B to 16E, and Phase 17; D10
  records the ordering question for the user.
- **Reversibility:** every item is a normal reviewed change undone by a revert pull request; the policy
  amendment is a docs change.

## Relationship to other records

- **`docs/safety-and-scope.md`:** amended only on acceptance and only as D3 says. The Phase 13 and Phase
  16 prohibitions on scanning stand until D8's later ADR.
- **ADR-0029** (Phase 16): supplies the public vulnerability data; its D7 non-goal "no scanning of any
  system" is unchanged and still true of Phase 16. This ADR is a separate phase with its own scope.
- **ADR-0018** (dashboard): the trust boundary and accessibility baseline (D15, D16) apply; 18E amends
  the boundary for new read-only routes.
- **ADR-0006 / ADR-0014:** unchanged; the synthetic theme and the optional analyst provider are not
  involved, and the provider must never see this data.
- **ADR-0027:** the method for every item. **ADR-0028** (Phase 15): its design pass supplies the design
  system the topology view uses (see D10, ordering).

## Evidence index

| Claim | Source |
|---|---|
| The project has no scanner or host model | A search of `backend/`, `frontend/src/`, and `docs/` for scanning tools and raw sockets (2026-11-20); `backend/app/schemas/entities.py`, `scenario.py` |
| Scanning is forbidden today | `docs/safety-and-scope.md`: "Phase 16 real public dataset boundary", "Phase 13" section, "Mandatory constraints"; ADR-0029 D7 |
| Synthetic-only types, gate, and column | `backend/app/schemas/assessment.py`, `audit.py`, `claims.py`, `analyst.py`; `backend/app/services/ingestion.py`; ADR-0029 Context 2 |
| Phase 16 state | `docs/roadmap.md`, Phase 16 row (16A done; 16B to 16E not started) |
| Environment-variable mode pattern | `backend/app/config.py` (`ANALYST_PROVIDER` read with a validated allowlist) |
| Nmap XML structure and intent | `https://nmap.org/book/output-formats-xml-output.html` (sample from Nmap 5.59BETA3), `https://raw.githubusercontent.com/nmap/nmap/master/docs/nmap.dtd`, read 2026-11-20 |
| Nmap DOCTYPE and parsing-safety guidance not found | The two pages above (neither addresses it); the importer's limits are this ADR's own (D5) |
| KEV has vendor and product names, not CPEs | ADR-0029 Context 3 and `docs/real-data-sources.md` |


## Amendment (2026-11-22, accepted): the 18D decisions

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #160, 2026-11-22). It records
the user's decisions of 2026-11-22 (a one-question-at-a-time session) on the items D6 and the 2026-11-22 amendment left
open for 18D. D1 to D11 and the earlier amendment stand except where this one refines them.

1. **The baseline is accepted by a command, not a browser button.** A new command in 18D (working name
   `accept_baseline.py`) takes one stored import, requires `NETWORK_DISCOVERY_MODE=passive` and the same ownership
   attestation as the import commands, and writes an append-only local record beside the imports (the import's hash,
   the time, the attestation text, and the previous baseline's hash if any). One baseline is current per observations
   directory (one local network); earlier ones are kept. Nothing is accepted automatically. The dashboard only
   **displays** the accepted baseline; it adds no browser write route. The read-only display needs one more `GET`
   route, which is covered by a short ADR-0018 amendment when 18D builds it. Reports (18H) remain the only planned
   browser write.
2. **Bad requires a version-aware match.** A KEV entry names a vendor and a product but carries no version range, so a
   name-only match would flag every asset running that product. **Bad** therefore requires a match that is both on the
   KEV snapshot **and** version-aware through the NVD record's affected-software data for that CVE. A name-only KEV
   match is shown as the issue category **"possible match, version not checked"** (low confidence) and does **not**
   change the status. With no NVD snapshot loaded, no asset reaches Bad. Every Bad shows the CVE, the KEV date added,
   the snapshot dates, the match method, and the rule version.
3. **The other statuses stand as D6 wrote them.** **Good** is worded "no known issues as of <snapshot date>", never
   "safe"; precedence is unchanged. An exposed legacy service is an **issue category**, not a status: a camera with
   Telnet open is not "Bad" (the topology design room's sample data showed it that way and is to be corrected).
4. **Legacy and cleartext services, version `legacy-services-v1`.** An asset gets the category when a recorded open
   service is Telnet (23/tcp), FTP (21/tcp), rsh, rlogin, or rexec (512 to 514/tcp), or TFTP (69/udp), identified by the
   recorded service name, or by the well-known port when the service name is absent. HTTP and SNMP are deliberately not
   on the list (plain HTTP is ubiquitous, and a scan cannot tell SNMP v3 from v1 or v2c). Each hit shows the port, the
   recorded service name, the list version, and a confidence, and claims only that the service was found open.
5. **High EPSS, version `epss-high-v1`.** For a **version-aware** match to a CVE that is **not** on KEV, the category
   "high EPSS score" applies when the EPSS score is **0.10 or higher**. The evidence shows the score, its date, and the
   EPSS model version (`data-notices.md`). It is an issue category only and never sets a status. A CVE that is on KEV
   is handled by item 2.
6. **Device types, version `device-type-v1`.** The types are those of the 2026-11-22 amendment (router or gateway,
   network device, server, workstation, printer, camera, other IoT or embedded, unknown), inferred only from what the
   import recorded: service names, products, versions, CPEs, which ports are open, and host-name patterns. **No MAC
   vendor lookup in the first version** (a vendor-prefix table is a new data source and would need its own review); it
   is kept as a possible later signal, added by its own amendment if the guesses prove too weak. Each guess shows its
   evidence, a confidence, and the word "inferred".
7. **Still open (for the user, before the item that needs them):** the report's fields, export formats, and where an
   export is saved (18H); and the exact version-aware matching method over NVD's affected-software data, which 18D's
   implementation note will propose and the user will confirm before it is built.
8. **Data this needs.** 18D reads the Phase 16 KEV, EPSS, and NVD snapshots (fetched by the user with the 16C command)
   through the 16D loader. Until a snapshot exists, the matching rules report "no data" and never a clean result.
   Fetching real data remains the user's act.


## Amendment (2026-11-24, accepted): the 18H report decisions, three rule versions, and the vendor and OS signals

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #179, 2026-11-24). It records
the answers Claude proposed to the items the 2026-11-22 amendments left open for 18H, and what early trials changed in the 18D rules. The items marked **(decide)** were the user's to confirm or
change before merging; the user merged it as written. D1 to D11 and the earlier amendments stand except
where this one refines them. The trust boundary for the write route is the ADR-0018 amendment of the same date.

1. **(decide) What a report holds.** The report id, the time created (UTC), the import id, the device as the assessment saw
   it (asset id, address, host names, subnet), the inferred device type with its evidence, confidence, and rule version,
   the machine status, the findings the person selected (category, rule, confidence, evidence, copied by the server from
   the saved assessment, never typed), the assessment's time, snapshot dates, rule versions, and missing inputs, and **one
   free-text note** of at most 2,000 characters. It has no author, reviewer, approval, severity, priority, or assignee
   field, because it decides nothing and the application has no accounts (D20). Proposed because it is the smallest record
   that lets a person say "I looked at this device and this is what I saw" without reopening the scan.
2. **(decide) Export formats and where they go.** **Markdown** (for reading and pasting into a ticket the person writes by
   hand) and **JSON** (the whole record). The export is produced on request and downloaded by the person's browser to
   wherever the person's browser saves files; the application writes no export file and has no export folder. Every export
   says it contains local network data and carries the whole data notice. Proposed because a server-side export folder
   would be a second place network data is kept, and because the person chooses where a file goes.
3. **(decide) Reports are append-only.** There is no edit or delete in the application. A correction is a new report; a
   person may delete a file by hand. Proposed to keep the first write surface as small as the ADR-0018 amendment can bound.
4. **Reports, bounded as item 5 of the 2026-11-22 amendment required.** One write route, in the ADR-0018 amendment of
   2026-11-24, with hashed files like the imports, no database table, no dependency, and no change to `HumanReview` or the
   synthetic pipeline. Nothing here adds a connector to an external system.
5. **The rule versions after the first real scan.** An assessment states the version of each rule that produced it, so
   these changes are versioned, and an assessment saved before one keeps its older label and is re-run to pick up the new
   rule. The changes, with the evidence in `docs/phase-18/18d-implementation-note.md`:
   - **`device-type-v2`** (note 7b). A web page on ports 80 and 443 counted as two signals and any web port hid the Windows
     host signals, so some devices were wrongly typed "server". Web and SSH signals are now one weak
     signal together, only a strong server signal hides the workstation signals, and common router host names mean router or gateway. This **supersedes the label in item 6 of the 18D amendment above** (`device-type-v1`).
   - **`baseline-deviation-v2`** (note 7c). A service that nmap had not identified in the baseline scan and did in the
     later one was reported as a changed version. A product or version is now compared only where both scans recorded it;
     an unrecorded value is "not comparable", never a difference. New host and new open port are unchanged.
   - **`status-v2`** (note 7d). **This refines the definition of Good** in item 3 of the 18D amendment ("software
     identified"). A device could be Good with no CPE on any open service, so nothing had been checked against the
     vulnerability data. A device now counts as having identified software only when **every open service has a CPE**; a
     device that matches the baseline without that is Normal ("could not be identified well enough to check"). Good is
     rarer and means every service was checkable and nothing matched, still worded "no known issues as of <snapshot
     date>", never "safe".
6. **MAC vendor and OS detection stay deferred.** In a trial, OS detection added too little to justify new
   stored fields, a new privacy opt-in, and a new data source, so it is **not added**. It is reopened only if a
   larger network shows many silent devices. Adding rules for the products and services that devices do show is
   the cheaper path and needs no amendment.
7. **Closed by this amendment:** the report's fields, export formats, and where an export is saved (item 7 of the 18D
   amendment) once the user merges it. Still open: nothing for 18H. 18G (closeout) follows 18H and should check
   `docs/safety-and-scope.md` against the reports, which hold only data the import already holds and the person's own note.


## Amendment (2026-11-26, accepted): MAC addresses kept locally by default, used only to recognize the same host

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #200, 2026-11-27). It
records the user's direction of 2026-11-26 to keep MAC addresses, to recognize a device whose address changed.
The user confirmed the identity rule (item 4) and that past imports need no MAC (item 6) in chat the same day. A read-only
safety review of the first draft found the gaps that items 2, 3, 4, 6, 7 and 9 now close. D1 to D11 and the earlier amendments
stand except where this one changes them. **(decide)** marks what is still the user's to confirm or change before merging.

1. **The default changes.** D3 (and the 18B decision) dropped MAC addresses at import unless the owner opted in. From the work
   item that implements this (19G, ADR-0032), the importers keep them by default, and a new option `--drop-mac` drops them.
   `--keep-mac` stays accepted and does nothing, so no script breaks. The manifest's `mac_addresses_kept` records which
   happened. Until 19G merges, the opt-in rule stands unchanged.
2. **Why this is consistent, said precisely.** The reason for dropping was that a MAC is a persistent hardware identifier. The
   user's point is that a model inside the application cannot read it: an architecture test stops every analyst, provider and
   MCP module from importing the network records (D5), so **there is no runtime path in the application** from a MAC to a
   model, and host names, which name a person more directly, are already kept locally. **What the test does not cover:** any other program on this computer that reads files can open the local
   data directory. This amendment does not change that.
   The data stays local, in the same git-ignored
   directory, under the same rules.
3. **Where a kept MAC may and may not appear.** It may appear in exactly two places (plus one named local file, the label store
   added by the next amendment, item 4j): the **detail** API route
   `GET /network/imports/{import id}` (which already returns `mac_address` for each asset when kept) and, from that, the device
   panel's expanded "everything the import recorded" details. It never appears in the import list route, the assessment, the
   map labels or table rows or their search text, a local report or its Markdown or JSON export, the assessment's notes or
   evidence strings (including anything the v3 rule adds), a log line, error message or URL, the counts-only output of any
   command, a screenshot or README, or a committed fixture other than the ranges in item 7. Nothing about a MAC reaches any
   external provider. **No test enforces this today** (only the importer, the panel, and "a MAC does not change
   classification" are tested); **19G adds one**, built as an allow-list over the report and export schemas, the list and
   assessment routes, the counts output, and the table search text, so a new place cannot start carrying a MAC unnoticed.
4. **Use: recognizing the same host across two scans, nothing else (confirmed by the user).** A new rule version
   `baseline-deviation-v3` identifies a host by its MAC when **both** scans recorded a **usable** one for it, and otherwise by
   address exactly as `-v2` does. A MAC is usable only if it is **universally administered** (bit 0x02 of the first byte is 0)
   and **unicast** (bit 0x01 is 0) and not a placeholder (all zeros, all ones, or a value one address repeats across several
   hosts). Locally administered MACs, such as the private Wi-Fi addresses phones use, are never an identity because they can
   change per network. The cases:
   - **Same MAC, different address:** the same host. The address change is recorded in the assessment's notes (without the MAC)
     and shown in the device panel as "recognized by its hardware address; address changed", and the coverage numbers count
     the hosts recognized this way. It is information, never a status. Ports and versions are compared on the matched host.
   - **Same address, a different usable MAC in each scan:** a different host (the address was reassigned). The current host is
     new (`new-host`), and the old one appears only as "present in the baseline, absent now".
   - **A MAC on more than one address in one scan, or held by two hosts across the two scans, or a MAC match whose address is
     now occupied by another host:** ambiguous. The causes are dual-stack IPv4 and IPv6, alias addresses, and a router
     answering for others (proxy ARP), not "two interfaces" (those have two MACs). The rule falls back to address for those
     hosts, which is the `-v2` result.
   - **A baseline or scan with no MACs** behaves exactly as `-v2`.
   - **Residual risk, accepted here and for the user to confirm: (decide).** A rogue device that copies a known device's MAC
     is "the same host at a new address" while the original is offline, where `-v2` would have flagged the unseen address. A
     docking station or USB adapter that passes its MAC through between machines gives a false "same host". Ports and versions
     are still compared, and the device panel shows why "new host" did not fire. This is acceptable for a single-owner
     decision-support tool and is stated so that no one reads v3 as a security control.
   - **Provenance:** a saved assessment is replaced by a newer run, never edited. After 19G, an assessment made with v3 says so
     in its `rule_versions`, and earlier ones keep their older label until re-run.
5. **What does not change.** No MAC vendor lookup (item 6 of the 2026-11-24 amendment stands: it is a new data source and
   needs its own review; the next amendment, of the same date, reopens the vendor name that Nmap itself reports).
   Device-type rules do not use the MAC. The statuses and their definitions are unchanged; only which host counts as "new"
   changes, through item 4.
6. **Existing imports: no backfill (confirmed by the user).** The imports already stored had their MACs dropped and keep
   comparing by address; the user said they need no MAC. **`--drop-mac` and idempotency:** importing is idempotent by the file's
   hash, so a repeat import adds nothing. 19G compares the requested setting with the stored manifest's `mac_addresses_kept` and,
   if they differ, says so in fixed text and changes nothing, so `--drop-mac` can never silently leave MACs behind. 19G also
   documents how to delete one stored import, so an owner who wants a MAC gone can do it.
7. **Fixtures.** Committed test data uses only MAC addresses that cannot belong to a real device: locally administered ones (as
   before), and, for the universally administered case item 4 needs, the range IANA reserves for documentation,
   `00-00-5E-00-53-00` to `00-00-5E-00-53-FF` (RFC 9542, section 2.1.4, which obsoletes RFC 7042; verified against the RFC text on 2026-11-27, when 19G was built). The existing
   test `backend/tests/unit/netobs/test_fixtures_are_synthetic.py` (`test_mac_addresses_are_locally_administered`) requires every
   fixture MAC to be locally administered, so 19G loosens it for **exactly** that 256-address range and nothing else, in colon
   form (the form the importers read), and adds a check to `backend/tests/security/test_real_data_indicators.py` that no
   committed text contains a MAC-shaped string outside the two allowed kinds.
8. **The scan button depends on a fact not yet verified.** Nmap normally learns a MAC from the local network's address-resolution
   exchange, which needs raw-packet access. ADR-0032 requires that the application never elevate, so an unprivileged scan may
   return no MACs at all. ADR-0032's check list (19B) gains "does a normal-user scan record MACs". If it does not, keeping them
   by default still helps imports of scans the owner runs with more rights, and the button's scans keep comparing by address.
9. **Work item 19G (Claude, after this amendment is accepted; independent of 19C to 19F).** The importer defaults and
   `--drop-mac` (Nmap and CSV importers), the manifest check in item 6, `baseline-deviation-v3` with the notes, panel text and
   coverage change in item 4, the tests (identity by MAC, the locally administered, multicast and placeholder fallbacks, the
   ambiguity and reassigned-address cases, an address change with the same MAC, a baseline without MACs, the allow-list in item 3,
   and the fixture changes in item 7), and the documentation updates. **CSV rule:** a `mac` cell that is not a MAC is dropped
   with a count (the row and the file are kept), and the hyphen form that Windows prints (`00-1A-...`) is accepted and written
   in the colon form; today a malformed cell rejects the whole file when MACs are kept, which would break previously accepted
   files once the default flips. 19G owns `backend/app/netobs/importer.py`, `nmap_xml.py`, `csv_assets.py`,
   `assess/deviation.py`, the two import commands, the topology panel text and its test, their tests, and
   `docs/local-network-data.md`; none of these is touched by 19C to 19F.
10. **Policy text (carried by this pull request, taking effect when 19G merges).** `docs/safety-and-scope.md` gains the rule
    in item 3, and its Phase 18 "Personal data" sentence and its Phase 19 sentence about MAC addresses point to it; the old
    opt-in wording stands until 19G merges. `docs/local-network-data.md` says the same.
11. **Added exit criteria for 19G.** With default settings an import keeps the MAC, and with `--drop-mac` it does not, and a
    conflicting repeat import is refused in fixed text; a second scan of a device under a new address is not reported as a new
    host when both scans have its usable MAC, and a reassigned address is; no command, route other than the detail route,
    report, export, note or log carries a MAC (the allow-list test); a CSV with a hyphenated or malformed MAC is still
    accepted; and the existing synthetic pipeline and tests are unchanged.


## Amendment (2026-11-26, accepted): the vendor as a clue and a signal, and device names the person controls

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #200, 2026-11-27). It
builds on the MAC amendment above and records the user's direction of 2026-11-26. The user asked how non-technical people
could tell what a device is, since an address or a MAC is not meaningful to them. Claude proposed three things (show the
maker as a clue; let the person name a device; use the maker as one more signal in the device-type rules), and the user
chose all three, and described the naming behaviour: a person can name a device as often as they like, **lock** the name so
it holds across future scans, and **unlock and change it** when the device is gone (broken, sold, or given to someone else on
the network). The user also confirmed, in chat the same day, that **the current name is copied into a local report** and that
**the label store is an allowed local carrier of the MAC**. A read-only safety review of the first draft of this amendment
found three design promises that could not hold as written (items 4h, 4i and 4a below) and the gaps that items 1 to 7 now
close. D1 to D11 and the earlier amendments stand except where this one changes them.

**Evidence.** Nmap reports a maker name for only part of the devices, so it is a partial signal.

1. **The vendor comes from Nmap, and this amendment supersedes item 6 of the 2026-11-24 amendment.** That item decided not to add
   the vendor, naming "new stored fields" and "a new privacy opt-in for keeping vendor names" as its costs and reopening it only
   if a larger network showed many silent devices. This is not that measurement. It is reopened
   because the user chose it for the sake of non-technical users, the opt-in cost is moot once MACs are kept by default, and
   the vendor is data Nmap already reports: its XML puts the maker's name on the MAC address entry (`vendor="..."`) from its own
   prefix table. The importers keep it as an optional `mac_vendor` field on the asset, next to the MAC, kept and dropped with it
   (`--drop-mac` drops both). The application adds no vendor table, no lookup, and sends nothing. The existing cleaner limits it
   to 512 characters; the dashboard elides it for display (about 60 characters), and the same control-character and
   bidirectional-character filter as for labels (item 4e) is applied to it at import, because an imported file can carry any
   string. Imports already stored have no vendor and are not backfilled.
2. **The vendor as a clue.** Where the device type is unknown, the dashboard says so in words a non-technical person can use,
   for example "Unknown device, made by <maker>", instead of a bare question mark. The maker also appears in the device panel's
   details and as a table column, and is searchable. It is labelled as reported by Nmap, never as a determination of what the
   device is. **Where the vendor may appear:** the detail route, the device panel and the table (column and search) only. It is
   **never** in an evidence string, an assessment, a report or export, a log or error message, a counts output, or a committed
   file; fixtures and documents use invented maker names and the user's real vendor strings never appear in either. An imported
   asset with no MAC says "no hardware address recorded" in the panel, so a missing vendor does not look like a bug.
3. **The vendor as a signal: `device-type-v3`.** The device-type rules gain one weak signal from the maker. A small,
   hand-curated, versioned list in the repository (like `legacy-services-v1`) maps some makers to a type hint: makers of
   cameras, of printers, of network gear, and of gateways and set-top boxes. Makers of many kinds of device (computers, phones,
   chips and radio modules) give **no** type hint and appear only as the clue in item 2. The list names real companies; that is
   public product-category knowledge, not personal data, and it is advisory because rebranded modules, reassigned prefixes and
   an out-of-date Nmap table make any such list imperfect.
   - **Evidence.** The rule's evidence token is a category such as `maker-hint:camera`, never the maker's name (so nothing in the
     assessment, a report or an export carries the vendor string).
   - **Confidence, written as a rule and tested.** A maker hint alone is **low**. With consistent service evidence it is at most
     **medium** (an explicit cap, so the existing "two signals is high" step cannot lift it). A hint that conflicts with a
     service-based type loses to the service-based type, both shown as evidence. **Exception, the tie-break:** the weak
     web-or-SSH-only "server" signal is not service evidence of that kind and loses to a maker hint; this is the kind of case it
     addresses, and 19H confirms it on the four devices above before relying on it.
   - **Honest limits.** The vendor is derived from the first three bytes of a MAC, which the device itself chooses, so a device
     can claim a camera or printer maker's prefix and be typed accordingly at low confidence (hostname tokens such as "printer"
     already behave the same way). The rule is decision support. Nothing in the status, finding or legacy-service rules reads the
     device type, and a device must never be skipped because of its type.
4. **Device names the person controls (the user's design).**
   - **a. What a name is.** The person's own label for a device, plain text up to **80 Unicode code points**, kept **per local
     network**. A local network is an observations directory, the same unit that already scopes the accepted baseline (the
     2026-11-22 amendment: "one baseline is current per observations directory (one local network)"). A person who scans two
     networks (home and office are often both `192.168.1.x`) keeps them in separate directories (`NETWORK_OBSERVATIONS_DIR`), and
     the documentation says so; otherwise an address-keyed name would appear on a different device.
   - **b. Which device it belongs to.** The device's usable MAC (the MAC amendment's item 4, including its ambiguity rules: a MAC on
     several addresses, proxy ARP, dual-stack) when it has one in that import, otherwise its address. For an address-identified
     device the dashboard says "this name follows the address, not the device". A device first named by address that later shows
     a usable MAC is **not** moved automatically: the person is offered "link this name to the hardware address". If a later
     import has no MAC (`--drop-mac`, or a scan that did not record one), a MAC-keyed name is not shown there, and the dashboard says
     "labels not matched in this import". Each label shows "set on <date>", so a name on an old import reads as dated.
   - **c. Lock and unlock, and what the lock is.** A name can be set and changed freely while unlocked. **Locking** states "this
     name is settled": the server then **refuses** to change or clear it (HTTP 409) until the person **unlocks** it, which takes an
     explicit confirmation, checked inside the file lock. Unlocking is always available, so a name can be changed or cleared when
     the device is broken, sold, or given to someone else. This guards against accidents, a stale browser tab, and a mistaken
     click. It is **not** protection against a person or program with local access, because the application has no login; and scans
     never write labels, so an unlocked name also survives scans. The wording says "your name stays", never "verified".
   - **d. Stored as events, never edited, and what `clear` means.** Each action (set, change, lock, unlock, clear) is an
     append-only event in the same git-ignored local directory, in a new module that uses the same directory check as the importer.
     The current name is the state after the latest event; order is the **sequence number**, not the clock. **Clear does not erase:**
     the old name stays in the history, and the control says so ("clear the name; the history keeps it"). A person who wants a name
     gone deletes the label file by hand, which removes every label; the application has no delete. The history is the label store's
     own record and is not an audit or decision record. **State machine:** set and change need unlocked; lock needs a name; unlock
     needs locked; clear needs unlocked; clear on a locked name is refused; set after clear is allowed; clear drops no lock because
     a locked name cannot be cleared.
   - **e. Allowed text.** The server **rejects** (it does not silently alter) a name that is empty or whitespace-only, longer than 80
     code points, or contains control characters, Unicode format characters (zero-width, byte-order mark), or bidirectional
     override and isolate characters. Names are normalized to NFC. The dashboard shows them as plain text only.
   - **f. A label must never pass for a finding.** Every place a label is shown (map, table, device panel, report, export, and the
     text a screen reader announces) carries a visible **"your label"** marker in a distinct style, beside the address and the
     inferred type, which are always shown; a label never occupies the status slot. The map's character clip splits on code points
     so it cannot hide or split a name's tail unevenly without the marker.
   - **g. What a name may never do.** It never influences a device type, status, finding, or any rule. An architecture test
     asserts that nothing under `app/netobs/assess` imports the label module (this is what makes "a name never changes a
     finding" provable). The label module is separate from the import records, uses `get_observations_root()`, and the existing
     architecture tests are extended in step: `reports.py` importing it to copy the name is an allowed edge, the API modules may
     import it only through the label routes' module, and no analyst, provider or MCP module can reach it. It is the person's
     own words, local, and never sent anywhere. Labels often name a person ("Sam's phone"), so they follow the host-name rule:
     never in a commit, a README, a screenshot, or a published artifact; fixtures use invented labels.
   - **h. The label route contract (so the MAC never reaches a URL or log).** The browser sends `import_id` and `asset_id` in a JSON
     body; the **server** derives the key from the import. No key appears in a URL path or query, a response, an error message, or a
     log; responses carry the name, its lock state, the sequence number and the time, never the key. The routes reuse the bounded
     JSON-body route class the reports use (content type, body size, passive-mode gate, `extra="forbid"`), and label-store errors use
     fixed text. Each write carries the sequence number it was based on, and a stale one is refused (HTTP 409) with a refreshed view,
     so two tabs cannot silently overwrite each other. Caps, enforced on read as for reports: events per device, devices per
     network, file size and request size (the first values are set in the 19I note, in the neighbourhood of the reports' 200 and
     16 KiB).
   - **i. Copying the name into a report (confirmed by the user).** The **server** copies the current name from the store when a
     report is made; the browser never supplies it. The report form shows the name that will be copied and lets the person leave it
     out. The report records it as "your label, as of <time>", fenced like every other text that came from outside in the Markdown
     export, never with the key. **Report hashes stay valid:** the label field is left out of the report's canonical form when it
     is absent, so every existing report still verifies (a test proves an old report still reads), because a report's identity is the
     hash of its own contents. This amends item 1 of the 2026-11-24 amendment (a report's fields) and its item 7 (a report holds
     only data the import already holds and the person's note): it now also holds the person's own label, copied from the store;
     ADR-0018's report items (2, 5, 8) are amended to match by the ADR-0018 amendment in 19I.
   - **j. The label store as a carrier of the MAC (confirmed by the user).** It holds the identity key, the MAC for MAC-identified
     devices. It is the one additional carrier named in the MAC amendment's item 3, local and git-ignored, and nothing else in it
     carries a MAC; the 19G allow-list test is extended to the label routes and file.
   - **k. A write route.** Saving a label is a person's act through the application, so 19I needs a short ADR-0018 trust-boundary
     amendment for one more local write route family (create an event, read the current labels), as 18H's reports did. It adds no
     dependency and no database table, and no change to `HumanReview` or the synthetic pipeline.
5. **Dependencies, and a fact not yet verified.** The vendor exists only when a MAC is kept (19G) and Nmap reports one. Whether a
   normal-user scan records MACs and vendors is the 19B check. If it does not, scans the owner runs with more rights keep the
   benefit and the button's scans fall back to address identity and no vendor.
6. **Work items, and their order.** 19H and 19I edit the dashboard files and API files that 19D and 19E (ADR-0032) also own, so
   **they start after 19E merges**; 19G stays independent. 19H and 19I follow each other.

   | ID | Outcome (planned) | Lane | Starts |
   |---|---|---|---|
   | **19H** | The `mac_vendor` field, the "made by" clue, column and search, `device-type-v3` with the confirmed maker list and its confidence cap, and tests | Claude (importer, record, API field, rule), then Codex (the dashboard text) after the API contract merges | After 19E and 19G |
   | **19I** | The label store and its routes, the report copy, the ADR-0018 amendment, and in the dashboard the naming control with lock and unlock, the history, the "your label" marker, and labels in the map, table and search | Claude (store, routes, tests), then Codex (the dashboard) after the API contract merges | After 19H |

   A short review of the naming control's wording and layout with the user comes before 19I's dashboard part, as 18F did for the
   topology view.
7. **Added exit criteria.** The device panel and table show the maker as a clue for an unknown device, labelled as reported by
   Nmap, and no evidence string, report, export, log or committed file carries it; with a confirmed maker list, a device whose
   maker is a camera or gateway maker and whose services are consistent gets that type with its evidence, capped at medium, and the
   weak web-only "server" signal loses to it (a test); a person can name, lock, unlock, change and clear a name, a locked name is
   refused by the server until unlocked, a stale write is refused, and the history shows each event; a name never changes a type,
   status or finding (an import test proves nothing under `app/netobs/assess` can reach the store); every place a label appears
   marks it "your label"; an old report still verifies; and no label, vendor or MAC reaches a log, an error, a counts output, a
   URL, a route outside the allow-lists, or any external provider.


## Amendment (2026-11-28, accepted): the `active` mode is now defined (19D)

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #209, 2026-11-28). It
updates this ADR's **D4 table** for the one row that [ADR-0032](0032-define-phase-19-scan-button-active-nmap-scan-of-the-owners-own-network.md)
(accepted 2026-11-26, D3) changes, and nothing else. D8's conditions were met by ADR-0032 D2 and its table.

| Value | Meaning (replaces the `active` row of the D4 table) |
|---|---|
| `active` | Includes everything `passive` allows, and additionally lets the owner start a scan of their own network from the dashboard (ADR-0032). It is the only mode in which the scan routes answer, and nothing else in the application sends a packet |

`passive` is unchanged: it still sends nothing to any host. An unrecognized value is still an error that stops startup,
and its message now names all three values. In code, every gate that required exactly `passive` now requires `passive`
or `active` (`require_data_mode()`); `require_passive_mode()` remains for any caller that must stay passive-only, and
`require_active_mode()` gates the scan routes and the scan manager. The persistent label rule in D4 ("when the mode is not
`off`, every surface that shows network data says so") is unchanged; the wording for `active` is chosen with the dashboard
in work item 19E.
