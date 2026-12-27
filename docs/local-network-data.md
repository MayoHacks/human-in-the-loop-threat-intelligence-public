# Local network data: handling note

The rules for the one data class [ADR-0030](adr/0030-define-phase-18-passive-network-asset-import-and-topology.md)
adds: **a person's own network observations, imported from files, kept local.** The policy is in
[`safety-and-scope.md`](safety-and-scope.md), "Phase 18 local network observations boundary". This note is
the practical side. The Nmap XML importer (18B), the CSV asset-list importer, and the read-only summary
command (18C), the assessment and baseline commands (18D), the read-only API and the topology view
(18E, 18F), and local reports (18H) are built.

## The mode setting

`NETWORK_DISCOVERY_MODE` is read from the environment, as `ANALYST_PROVIDER` is.

| Value | Meaning |
|---|---|
| `off` (default, and when unset) | Import commands refuse. The API serves no network data. The dashboard shows no topology page |
| `passive` | Imports and the read-only views work. The application still sends nothing to any host |
| `active` | Everything `passive` allows, **plus** the dashboard's SCAN button (Phase 19, ADR-0032). The only mode in which the application can send a packet, and only when you click and confirm |

An unrecognized value is an error, never a silent default. When the mode is not `off`, every surface that
shows network data carries a persistent "local network data" label.

In every mode, the API answers only requests addressed to `localhost`, `127.0.0.1` or `[::1]`, so a web page that
re-points its own name at your computer cannot read this data through your browser. Start the API on `127.0.0.1`
(`--host 127.0.0.1`, which is also uvicorn's default), never on `0.0.0.0`, so other devices cannot reach it.

**About `active`.** Do not set it until the dashboard's scan button exists (work item 19E): until then the dashboard
does not know the value. Scanning also needs Nmap, which you install yourself (the application never installs,
downloads or bundles it), and runs only on your own Windows machine as a normal user, against a private network of at
most 256 addresses that this computer is attached to. `NETWORK_SCAN_ALLOWED_RANGES` (a comma-separated list of private
CIDR ranges) replaces that rule when you set it; a bad value stops the application starting. Run the application as a
single process, with `--no-proxy-headers`, and do not set `FORWARDED_ALLOW_IPS` (`--workers` and `--reload` are not
supported with scanning). The scan routes accept requests only from
this machine's own dashboard, with a per-session token; see the ADR-0018 amendment of 2026-11-28.

## If a scan fails

The page says "the scan did not finish and nothing was saved", and for a failed scan adds the step that failed, in fixed words
(never anything from the scan): **Nmap reported an error (exit code N)** (the most common cause is a network with no usable
connection from this computer, such as the virtual network a tool like WSL, Hyper-V or Docker creates: pick another network),
**Nmap could not be started**, **Nmap finished but wrote no result**, **its result could not be saved**, **the scan could not be
stopped cleanly** (check Task Manager for a leftover Nmap), or **the scan stopped unexpectedly**. The same fixed code and exit
code are in the scan record (`scan-record.jsonl`, beside the imports), which holds no address or name from the scan.

## If the vulnerability index cannot be read

The pre-built vulnerability index (`backend/.local-public-data/index`, built by `scripts.build_vulnerability_index`) makes an
assessment take seconds instead of minutes. If this account cannot read it, nothing fails: the assessment quietly uses the
slower full path. You can tell in three ways: the saved assessment's coverage has `index_unreadable: 1`, the import page says
"The pre-built vulnerability index could not be read on this computer", and the build command ends with "The index was built,
but this account cannot read it back".

The cause found on Windows was a folder with a private permission list, which a normal (non-elevated) window of an
administrator-group account cannot use. The build no longer creates its folder that way, so a rebuild from a normal window
works. A folder left that way by an older build is repaired once, from an **Administrator** PowerShell window (it changes only
that one folder, which is a cache you can rebuild):

```powershell
takeown /f "<repository>\backend\.local-public-data\index" /r /d y
icacls "<repository>\backend\.local-public-data\index" /reset /t
```

Then rebuild from a normal window (`cd backend; uv run python -m scripts.build_vulnerability_index`) and check that
`Get-ChildItem backend\.local-public-data\index` lists files. Run both lines: `takeown` alone is not enough.

## Allowed inputs

| Input | Status |
|---|---|
| Nmap XML (`-oX`) | First, in 18B |
| A plain CSV asset list (a documented column set) | 18C |
| Anything else | Needs the user's approval of the input and its parsing limits first |

The application never runs a scanner. You produce the file with your own tool, on your own network, and
the application reads it.

## Before you import

- The data must describe a network you **own or are authorized to assess**. The import command requires a
  statement to that effect and records it in the import manifest. Do not import data about a network you
  do not own or are not authorized to assess, or third-party or public scan data.
- Know that a hostname can name a person (a device called after its owner). Review the file first if that
  matters to you.

## Importing a file

From `backend/` (or with `PYTHONPATH=backend` set from the repository root):

```bash
NETWORK_DISCOVERY_MODE=passive python -m scripts.import_network_observations --file scan.xml --attest-own-network
```

MAC addresses are **kept locally by default** (the ADR-0030 amendment of 2026-11-26): add `--drop-mac` to drop them
at import. `--keep-mac` is still accepted and does nothing. See "MAC addresses" below for what they are used for
and where they may appear. Importing a file again with the *other* MAC setting is refused and changes nothing
(see "Importing again with the other MAC setting" below). The command prints counts and the file's SHA-256
(no addresses or names). Records go to `backend/.local-network-data/<sha256>/` (override with
`NETWORK_OBSERVATIONS_DIR`; a path inside the repository other than that ignored default is refused), as `manifest.json` and `records.json`. Importing the same file again leaves the
first import untouched.

## Importing a CSV asset list (18C)

The CSV importer accepts a UTF-8 file (a leading UTF-8 BOM is allowed) with a header row. Columns may
appear in any order; `address` is required and all other columns are optional:

| Column | Meaning |
|---|---|
| `address` | Required IPv4 or IPv6 address |
| `hostname` | Optional host name; repeated rows for the same address union their host names |
| `mac` | Optional MAC address, kept unless `--drop-mac` is given. Colon or hyphen form (`00-1A-...` as Windows prints it) is accepted and stored in the colon form; a cell that is not a MAC address is left out and counted (`mac_values_dropped`), never a reason to reject the file |
| `protocol` | `tcp`, `udp`, `sctp`, or `ip`; required when a `port` is supplied |
| `port` | Optional integer from 0 through 65535 |
| `state` | Service state; defaults to `open` |
| `service_name`, `product`, `version` | Optional service identification fields |
| `cpe` | Optional CPE string beginning with `cpe:` |

A row with neither `protocol` nor `port` describes a host only. A service row needs both. Rows with the same
address describe one asset; for a repeated `(address, protocol, port)`, the first service row is kept.
Unknown columns and malformed rows reject the whole file. The importer uses the standard-library CSV
parser, caps files at 20 MiB and 200,000 data rows, and writes the same manifest/records format as the Nmap
importer. The committed synthetic example is
[`backend/tests/fixtures/netobs/synthetic_assets.csv`](../backend/tests/fixtures/netobs/synthetic_assets.csv).

From `backend/` (or with `PYTHONPATH=backend` set from the repository root):

```bash
NETWORK_DISCOVERY_MODE=passive python -m scripts.import_asset_list \
    --file assets.csv --attest-own-network
```

MAC addresses are kept by default, as for Nmap XML; `--drop-mac` drops them. Output is one JSON object with
counts, the source hash, whether the import was already present, and how many `mac` cells were left out; it
contains no address, host name, MAC address, or path. A rejected file writes no import.

## Assessing an import (18D)

`NETWORK_DISCOVERY_MODE=passive python -m scripts.assess_network_observations --import-id <source-sha256>` (from
`backend/`) applies the 18D rules to one stored import: an inferred device type, legacy cleartext services, deviation from
the accepted baseline, and possible matches against the local KEV, NVD, and EPSS snapshots. The default output is counts
only. `--assets` adds per-asset findings with evidence and the whole data notice (`docs/data-notices.md`), because it shows
CVE identifiers. Nothing is written or sent. Results are "possible match" and "no known issues as of <snapshot date>",
never "vulnerable" or "safe"; a missing baseline or snapshot is reported as an input that was not checked. `--save` stores the result beside the import (`assessments/<source-sha256>.json`, replaced by a newer run) so the
dashboard's topology view can show it. The dashboard does not run the assessment itself, with one exception: in `active`
mode, a scan you start from the dashboard is saved as a new import and assessed by the same code (ADR-0032 D8). Details:
`docs/phase-18/18d-implementation-note.md`.

### Prebuilt vulnerability index (19A)

The assessment can use a local, derived index of NVD software matches, plus cached KEV and EPSS
records. It is stored under `index/` beside the public-data snapshots (normally
`backend/.local-public-data/index/`), is git-ignored with that directory, and contains no network
observations. Each assessment validates only the NVD shards for the imported service names; if a
part is missing, stale, corrupt, oversized, or symlinked, that part falls back to the snapshot
loader. After saving or refreshing public-data snapshots, rebuild the index from `backend/` with:

```bash
python -m scripts.build_vulnerability_index
```

Use `--root <snapshot-directory>` to select another local snapshot root. The command reads saved
snapshots only, makes no network request, and prints one JSON summary.

## Local reports (18H)

In the topology view, the device panel has a **Reports on this device** section. **Create report** opens a
form: choose which of the device's issue categories to record (or none) and write a note of up to 2,000
characters, then **Save report**. A report is **your own observation for follow-up**: it approves, rejects,
escalates, and decides nothing, it has no author, severity, or assignee, and nothing is created until you
press Save. It needs a saved assessment (`assess_network_observations --save`), because the server copies the
device's type, status, findings, and the snapshot dates from it; you cannot type evidence into a report.

- **Where they are.** `backend/.local-network-data/reports/<import id>/<report id>.json`, one file per report,
  named by its own SHA-256, written once and never changed or deleted by the application (a correction is a new
  report). At most 200 per import. They are in the same git-ignored folder as the imports.
- **Exports.** Each saved report can be downloaded as **Markdown** (a link; the server sends a file) or
  **JSON** (your browser saves it). Every export says it **contains local network data**, says the assessment is
  a machine assessment not reviewed by a person and the note is yours, words the status as "possible match" or
  "no known issues as of <date>" (never "vulnerable" or "safe"), fences everything that came from the import so
  it cannot change the document, and includes the **whole data notice** when it shows anything derived from the
  KEV, NVD, or EPSS data (a CVE finding, a Bad or Good status, or the snapshot dates). The application writes no
  export file itself; the file lands wherever your browser saves downloads, and **where it goes from there is
  your decision**: nothing is sent anywhere, and no connector to a ticketing or reporting system exists.
- **Restart the API** after updating to a version with reports (an API started earlier has no report routes).

## Naming a device (19I)

In the device panel you can give a device **your own name** (up to 80 characters), and **lock** it so it stays across
scans. A name is **your label**: plain text you wrote, shown beside the address and the inferred type with a "your label"
marker, and never used by any assessment. It does not change a device's type, status, or findings, and it is not a
finding.

- **Which device a name belongs to.** The device's **hardware address (MAC)** when the import kept a usable one (the
  same rule as the baseline check: not randomized, not on two devices), otherwise its **address**. A name kept by
  address says so ("this name follows the address, not the device"): if the router gives the device a new address, the
  name stays behind. If a device named by address later shows a usable hardware address, the panel offers **Link this
  name to the hardware address**; it is never moved on its own. An import made **without** hardware addresses
  (`--drop-mac`, or a scan that recorded none) shows "labels not matched in this import" for names kept by hardware
  address; they are not lost.
- **One network per folder.** Names are kept **per observations folder**. Home and office networks are often both
  `192.168.1.x`, so keep each in its own folder (`NETWORK_OBSERVATIONS_DIR`), or an address-keyed name would show on a
  different device.
- **Lock and unlock.** A locked name cannot be changed or cleared until you **unlock** it, which asks you to confirm.
  This guards against slips and a stale browser tab. It is **not** a security lock: the application has no login, and
  anyone who can use it or read the folder can unlock a name.
- **Clear does not erase.** Clearing a name keeps it in the history ("set on <date>", every change). To remove every
  name and all history, delete `backend/.local-network-data/labels/events.jsonl` by hand; the application never deletes.
- **Where it is.** `backend/.local-network-data/labels/events.jsonl`, one line per action, in the same git-ignored
  folder as the imports. It holds the hardware address a name belongs to (the one place besides the import itself that
  does), so it is as private as an import. Names often name a person: **never put one in a commit, a README, a
  screenshot, or anything you publish.**
- **In a report.** The report form shows the name that will be copied and lets you leave it out (the box starts ticked,
  and you can untick it each time). The server copies it from the store; the report records "your label, as of <time>",
  fenced in the Markdown export, never with the hardware address. A report made before names existed still opens and
  verifies.
- **Restart the API** after updating to a version with names (an API started earlier has no label routes).

## Summarizing existing imports (18C)

The read-only summary command requires `NETWORK_DISCOVERY_MODE=passive` (or `active`, which includes it). Select one import by its exact
64-character lowercase SHA-256, or list the hashes, counts, and import times for all imports:

```bash
NETWORK_DISCOVERY_MODE=passive python -m scripts.summarize_network_observations \
    --source-sha256 <source-sha256>
NETWORK_DISCOVERY_MODE=passive python -m scripts.summarize_network_observations --list
```

The single-import summary reports totals, service counts by state, the ten most common service names, and
host counts by IPv4 `/24` and IPv6 `/64`. It never prints a host name, individual address, MAC address, or
filesystem path, and it changes no files. A malformed or unreadable import is refused with fixed error
text.

## What the importer does (limits, as built)

- Reads only the file you name; resolves no external entity, no network reference, and no stylesheet.
- Enforces a 20 MiB file-size cap, a 200,000-element cap, and UTF-8 only; rejects a file that declares any
  entity or DTD markup or whose DOCTYPE has an internal subset (a bare DOCTYPE, or none, is accepted); and
  accepts only regular, non-symlink input files.
- Keeps MAC addresses locally unless you pass `--drop-mac` (see "MAC addresses" below).
- Records a manifest: file name, SHA-256, size, the tool and version read from the file, the import time,
  and your attestation. Importing the same file again reproduces the same hash.
- Writes records to a git-ignored local directory. No database table and no migration.

## What never happens

- **Nothing is committed.** Raw files, manifests, records, screenshots of real data, and real hostnames or
  addresses stay out of the repository, issues, pull requests, and published documentation.
- **Nothing leaves the machine.** No upload, telemetry, or external service sees the data, and no
  observation or derived value goes into any prompt or request to the optional analyst provider or any
  agent or MCP tool. An architecture test enforces that those modules cannot import the new record types.
- **No packet is sent** to any host named in or derived from the data.
- **No action is taken.** No remediation, patching, blocking, or change of any system, and no automatic
  baseline: a baseline is an earlier import that a person accepts.

## Fixtures and demos

Committed test data and any demo use only the documentation ranges `192.0.2.0/24`, `198.51.100.0/24`, and
`203.0.113.0/24`, invented private ranges, and names ending in `.example` or `.invalid`. A real scan output
is never committed, even redacted. MAC addresses in committed files are limited to locally administered addresses and
the ranges RFC 9542 (which obsoletes RFC 7042, section 2.1.4) assigns for documentation: unicast
`00-00-5E-00-53-00` to `-FF` and multicast `01-00-5E-90-10-00` to `-FF`; a test scans the repository for any other.

## MAC addresses

MAC addresses are kept locally by default (ADR-0030, the MAC amendment of 2026-11-26), in the same git-ignored folder
as everything else. They exist for one purpose: **recognizing the same device across two scans**. When you compare a
scan with the accepted baseline (`baseline-deviation-v3`), a device that got a new address from your router is no
longer reported as a new host if both scans recorded the same **usable** MAC for it. The assessment then says
"recognized by its hardware address; address changed from <old address>" (the old address, never the MAC) and the
coverage numbers count how many devices were recognized this way.

- **Usable means:** universally administered (not a private or random address, which can change per network),
  unicast, not the all-zero placeholder, and on exactly one device in that scan. Anything else falls back to the
  address, which is what happened before. A baseline imported without MACs behaves exactly as before.
- **A reassigned address** (the same address, a different usable MAC in each scan) is a different device: it is
  reported as a new host, and the old one appears only as "in the baseline, absent now".
- **Limit:** a device that copies a known MAC can look like the same host at a new address while the original is
  offline. This is decision support, not a security control.
- **Where a MAC may appear:** the import's detail route and the device panel's "Everything the import recorded"
  details (which says "no hardware address recorded" when there is none). Never in the import list, an assessment
  (including its notes), a report or its export, any command's counts-only output, an error, a log, a screenshot, or
  a committed file. A test enforces the routes and schemas.
- **It is not used for anything else:** the application looks nothing up from a MAC.
- **The maker's name** that Nmap itself reports beside a MAC is kept and dropped with it (see "The maker of a
  device" below).
- **Existing imports** were made before MACs were kept by default, so they have none and are not backfilled; they keep
  comparing by address.

### The maker of a device

Nmap's XML often names the maker of a network card, from its own table. An Nmap XML import keeps that name beside
the MAC (`--drop-mac` drops both; a CSV asset list has no such column). It is a clue reported by Nmap, not a
determination of what the device is, and many devices have none.

- **Where it may appear:** the import's detail route, the device panel, and the table. Never in an assessment, a
  report or its export, a command's output, an error, a log, or a committed file.
- **As one weak device-type signal** (`device-type-v3`, with the hand-curated list `maker-hints-v1` in
  `backend/app/netobs/assess/maker_hints.py`): makers of cameras, printers, internet gateways and set-top boxes,
  and network gear hint at a type. Makers of many kinds of device give no hint. A maker alone is **low**
  confidence, with one consistent signal **medium**, and it never lifts a type to high. Any service or host-name
  signal beats a maker that disagrees, except a bare web or SSH port. The evidence says `maker-hint:<type>`,
  never the maker's name.
- **Limit:** a device chooses its own hardware address, so it can pose as another maker's. Nothing in the status
  or finding rules reads the device type.
- **Existing imports** have no maker's name; import a new scan, then assess it again.

### Importing again with the other MAC setting

Importing is idempotent by the file's hash, so importing the same file again reports "already imported". If you
import it again with the *other* MAC setting (for example `--drop-mac` for a file already imported with MACs kept),
the command refuses with a fixed message and changes nothing, so a setting can never silently do nothing. To import
the file again with the other setting, delete that one import first: remove its folder
`backend/.local-network-data/<sha256>/` and, if you made them, its assessment
`backend/.local-network-data/assessments/<sha256>.json` and its reports folder
`backend/.local-network-data/reports/<sha256>/`; then import again. Nothing else holds a copy.

## What the statuses mean

Each asset gets deterministic, versioned, explained statuses from the rules in ADR-0030 D6 (bad, suspicious,
good, normal, unknown), each with its evidence and a confidence, shown as not reviewed by a person. A
possible vulnerability match is not a finding of fact: matching software to vulnerabilities has false
positives and false negatives. "Good" means "no known issues as of the dataset date", never "safe", and it
needs **every open service to have a CPE** (otherwise nothing could be checked, and a device that matches
the baseline is "Normal"). "Bad" means "possible match to a known-exploited vulnerability, version
checked", never "vulnerable".

## Deleting your data

Imports, assessments, baselines, reports, and your device names live in one git-ignored local directory; deleting
it removes them (to remove only the names, delete its `labels` folder). Nothing else holds a copy, except any report you chose to download: those files are yours, so delete
them too.
