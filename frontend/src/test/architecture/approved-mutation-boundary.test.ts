/**
 * Task 10E.3-10E.4 approved-mutation architecture-boundary test (ADR-0018
 * D7/D9), superseding Task 10B's blanket `no-mutation-boundary.test.ts`
 * (deleted by this same change).
 *
 * That earlier test proved zero mutating capability existed anywhere in
 * production source, because Tasks 10B-10D were 100% read-only. Task 10E.3
 * legitimately introduces exactly one mutation primitive
 * (`frontend/src/api/reviews.ts`'s `completeHumanReview`), so a blanket
 * "no POST anywhere" rule is now obsolete rather than merely weaker -- it
 * would fail against this repository's own now-correct code. This
 * replacement proves the narrower, still-hard boundary Task 10E actually
 * requires:
 *
 * 1. a quoted `POST` HTTP-verb literal may appear in exactly one production
 *    source file (`/src/api/reviews.ts`) and nowhere else;
 * 2. a quoted `PUT`/`PATCH`/`DELETE` HTTP-verb literal may appear NOWHERE in
 *    production source, including in `reviews.ts` itself -- Task 10E's CORS
 *    widening (Task 10E.2) and its frontend helper both grant/use POST
 *    only, never any other mutating verb; and
 * 3. no production source file references either of this repository's two
 *    other, pre-existing, already-unauthenticated review-lifecycle POST
 *    routes (`.../submit`, `.../reviews/start`) by path -- CORS itself is
 *    method/origin-based, not route-based (ADR-0018 D9 amendment), so this
 *    application-layer boundary is what actually keeps the frontend
 *    confined to the one approved route.
 *
 * This is deliberately a plain-text, word/quote-boundary-scoped regex scan,
 * not an AST-based parser: a planning-stage analysis already determined
 * that a regex scanner cannot reliably prove *same-call* method/path
 * pairing (e.g. that the specific `fetch`/`apiFetch` call using the `POST`
 * literal is the same one using the `/reviews` path) across arbitrary
 * multi-line call syntax without adding a JS/TS AST-parser dependency,
 * which ADR-0018 D18's minimal-dependency direction does not justify here.
 * This test and `frontend/src/api/reviews.test.ts` therefore form one
 * *layered* boundary instead: this file proves WHICH file(s) may contain
 * the approved verb and that no forbidden verb/path exists anywhere,
 * while `reviews.test.ts` independently proves `completeHumanReview`
 * itself actually calls the exact approved path with the exact expected
 * method. Neither file alone proves the full property; together they do.
 *
 * Production-source scope: `frontend/src/**\/*.{ts,tsx}` EXCLUDING
 * `*.test.{ts,tsx}` files. This exclusion did not matter for the retired
 * `no-mutation-boundary.test.ts` (no test file needed a forbidden literal
 * while zero mutation existed anywhere), but is now load-bearing:
 * `reviews.test.ts` must legitimately assert `method: "POST"` as a literal
 * to test the one approved helper, and a test file is never part of the
 * built application and cannot itself issue a real network call outside
 * the test runner -- so it is not "production source" for this boundary's
 * purposes.
 *
 * Source text is read via Vite's own `import.meta.glob` (`?raw` query,
 * `eager: true`), never imported/executed/evaluated as a module -- mirrors
 * the retired test's own technique and `backend/tests/unit/
 * test_human_authority_boundary.py`'s AST-based, no-execution-of-scanned-
 * source philosophy at the mechanical level a plain-text scan can reach.
 */

import { describe, expect, test } from "vitest";

/** The one production source file allowed to contain a quoted `POST`
 * literal (Vite's `import.meta.glob` key format: rooted at `/src/...`). */
const APPROVED_MUTATION_FILE = "/src/api/reviews.ts";

/** The second production source file allowed to contain a quoted `POST` literal: the local report
 * routes (ADR-0018 amendment 2026-11-24, 18H). Both files may hold `POST`; neither may hold any other
 * mutating verb. */
const APPROVED_REPORTS_FILE = "/src/api/networkReports.ts";
const APPROVED_SCAN_FILE = "/src/api/networkScan.ts";
const APPROVED_LABELS_FILE = "/src/api/networkLabels.ts";
const APPROVED_MUTATION_FILES: readonly string[] = [
  APPROVED_MUTATION_FILE, APPROVED_REPORTS_FILE, APPROVED_SCAN_FILE, APPROVED_LABELS_FILE,
];

const ALWAYS_FORBIDDEN_METHODS = ["PUT", "PATCH", "DELETE"] as const;

// Matches a quoted HTTP-verb string literal, e.g. `"PUT"`, `'DELETE'`,
// `` `PATCH` `` -- never a bare substring match, so an unrelated identifier
// can never trip this rule. These three verbs are forbidden everywhere,
// with no per-file exception.
const QUOTED_ALWAYS_FORBIDDEN_METHOD_PATTERN = new RegExp(
  `(["'\`])(${ALWAYS_FORBIDDEN_METHODS.join("|")})\\1`,
);

// Matches a quoted `POST` string literal only -- allowed in exactly one
// file (`APPROVED_MUTATION_FILE`), forbidden everywhere else.
const QUOTED_POST_PATTERN = /(["'`])POST\1/;

// The two other, pre-existing, already-unauthenticated review-lifecycle
// POST routes this repository's frontend must never call from any
// production source file. Plain substring matches (not quote-anchored):
// deliberately conservative, since a false negative here (missing a real
// forbidden path reference) is worse than a false positive, and no
// legitimate reason exists for either substring to appear in real,
// non-comment production code.
const FORBIDDEN_MUTATION_PATH_SUBSTRINGS = ["/submit", "/reviews/start"] as const;

export interface MutationBoundaryViolation {
  file: string;
  line: number;
  description: string;
}

/**
 * Strips `/* ... *\/` block comments and `// ...` line comments before
 * scanning -- identical technique to the retired `no-mutation-boundary.
 * test.ts`, reused verbatim, so this file's own extensive doc-comment prose
 * (which routinely *discusses* forbidden verbs and paths, as this very
 * module docstring does) can never trip a false positive. Block-comment
 * removal blanks non-newline characters only, so line numbers stay
 * accurate. The line-comment strip requires the `//` not be immediately
 * preceded by `:`, so a `"http://..."`/`"https://..."` string literal is
 * never truncated.
 */
function stripComments(source: string): string {
  const withoutBlockComments = source.replace(/\/\*[\s\S]*?\*\//g, (match) =>
    match.replace(/[^\n]/g, " "),
  );
  return withoutBlockComments
    .split("\n")
    .map((line) => line.replace(/(^|[^:])\/\/.*$/, "$1"))
    .join("\n");
}

/**
 * Pure, mechanical detection over already-read source text. Never imports,
 * executes, or evaluates `source` -- a plain line-oriented regex sweep
 * only, exactly like the production sweep below uses.
 */
export function findApprovedMutationBoundaryViolations(
  sourcesByFile: Readonly<Record<string, string>>,
): MutationBoundaryViolation[] {
  const violations: MutationBoundaryViolation[] = [];

  for (const [file, rawSource] of Object.entries(sourcesByFile)) {
    const lines = stripComments(rawSource).split("\n");
    const isApprovedMutationFile = APPROVED_MUTATION_FILES.includes(file);

    for (const [index, line] of lines.entries()) {
      const lineNumber = index + 1;

      if (file !== APPROVED_SCAN_FILE && ["/network/scan/start", "/network/scan/cancel", "X-Scan-Token"].some((value) => line.includes(value))) {
        violations.push({ file, line: lineNumber, description: "scan mutation path or token header outside the scan API module" });
      }
      if ((file === APPROVED_SCAN_FILE || file === "/src/hooks/useScanStatus.ts" || file.startsWith("/src/components/scan/")) && /\b(localStorage|sessionStorage|indexedDB)\b|document\s*\.\s*cookie/.test(line)) {
        violations.push({ file, line: lineNumber, description: "scan code must not persist the token" });
      }

      const alwaysForbiddenMatch = QUOTED_ALWAYS_FORBIDDEN_METHOD_PATTERN.exec(line);
      if (alwaysForbiddenMatch !== null) {
        violations.push({
          file,
          line: lineNumber,
          description: `forbidden HTTP-verb literal (never allowed, any file): ${alwaysForbiddenMatch[0]}`,
        });
      }

      const postMatch = QUOTED_POST_PATTERN.exec(line);
      if (postMatch !== null && !isApprovedMutationFile) {
        violations.push({
          file,
          line: lineNumber,
          description: `POST literal outside the approved mutation files (${APPROVED_MUTATION_FILES.join(", ")}): ${postMatch[0]}`,
        });
      }

      for (const forbiddenPath of FORBIDDEN_MUTATION_PATH_SUBSTRINGS) {
        if (line.includes(forbiddenPath)) {
          violations.push({
            file,
            line: lineNumber,
            description: `forbidden mutation-route path reference: ${forbiddenPath}`,
          });
        }
      }
    }
  }

  return violations;
}

// --- Required self-test matrix of the detector's own logic ---------------
// (mirrors the backend's own required self-test-matrix pattern and the
// retired test's own convention: one positive fixture alone is materially
// insufficient assurance for hand-rolled detection logic like this.)

const SELF_TEST_CASES: readonly (readonly [
  description: string,
  sourcesByFile: Readonly<Record<string, string>>,
  expectFlagged: boolean,
])[] = [
  [
    "POST literal inside the approved mutation file is not flagged",
    { [APPROVED_MUTATION_FILE]: 'return apiFetch(url, { method: "POST", body });' },
    false,
  ],
  [
    "POST literal inside the local report routes file is not flagged",
    { [APPROVED_REPORTS_FILE]: 'return apiFetch(url, { method: "POST", body });' },
    false,
  ],
  [
    "PUT literal is flagged even inside the local report routes file",
    { [APPROVED_REPORTS_FILE]: 'fetch(url, { method: "PUT" });' },
    true,
  ],
  [
    "POST literal outside the approved mutation file is flagged",
    { "/src/api/other.ts": 'fetch(url, { method: "POST" });' },
    true,
  ],
  [
    "single-quoted POST literal outside the approved file is flagged",
    { "/src/pages/SomePage.tsx": "fetch(url, { method: 'POST' });" },
    true,
  ],
  [
    "PUT literal is flagged even inside the approved mutation file",
    { [APPROVED_MUTATION_FILE]: 'fetch(url, { method: "PUT" });' },
    true,
  ],
  [
    "PATCH literal is flagged anywhere",
    { "/src/api/other.ts": "const method = `PATCH`;" },
    true,
  ],
  [
    "DELETE literal is flagged anywhere",
    { "/src/api/other.ts": "const method = 'DELETE';" },
    true,
  ],
  [
    "a literal /submit path reference is flagged",
    { "/src/api/other.ts": 'apiFetch(`/api/v1/assessments/${id}/submit`, { method: "POST" });' },
    true,
  ],
  [
    "a literal /reviews/start path reference is flagged",
    {
      "/src/api/other.ts":
        'apiFetch(`/api/v1/assessments/${id}/reviews/start`, { method: "POST" });',
    },
    true,
  ],
  [
    "true negative: a benign GET fetch call",
    { "/src/api/other.ts": 'fetch(url, { method: "GET" });' },
    false,
  ],
  [
    "true negative: the approved /reviews path does not collide with the forbidden /reviews/start substring",
    {
      [APPROVED_MUTATION_FILE]:
        'apiFetch(`/api/v1/assessments/${id}/reviews`, { method: "POST" });',
    },
    false,
  ],
  [
    "true negative: a line comment merely discussing a forbidden verb/path in prose",
    { "/src/api/other.ts": "// never call POST /assessments/{id}/submit from here" },
    false,
  ],
  [
    "true negative: a block comment merely discussing a forbidden verb/path in prose",
    {
      "/src/api/other.ts":
        "/**\n * never call PUT, PATCH, or DELETE, and never /reviews/start\n */",
    },
    false,
  ],
  [
    "true negative: a URL string literal is never truncated by line-comment stripping",
    { "/src/api/other.ts": 'const url = "http://127.0.0.1:8000/health";' },
    false,
  ],
];

describe("findApprovedMutationBoundaryViolations self-test matrix", () => {
  for (const [description, sourcesByFile, expectFlagged] of SELF_TEST_CASES) {
    test(description, () => {
      const violations = findApprovedMutationBoundaryViolations(sourcesByFile);
      expect(violations.length > 0).toBe(expectFlagged);
    });
  }
});

// --- Production sweep: every real frontend/src/**/*.{ts,tsx} file, minus
//     test files -- see this file's own top-of-file docstring for why the
//     test-file exclusion is now load-bearing. -----------------------------

const ALL_SOURCE_FILES = import.meta.glob("/src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

const TEST_FILE_PATTERN = /\.test\.tsx?$/;

const PRODUCTION_SOURCE_FILES: Record<string, string> = Object.fromEntries(
  Object.entries(ALL_SOURCE_FILES).filter(([file]) => !TEST_FILE_PATTERN.test(file)),
);

test("the production sweep scans a non-empty, real set of source files, including the approved mutation module, and excludes test files", () => {
  const files = Object.keys(PRODUCTION_SOURCE_FILES);
  expect(files.length).toBeGreaterThan(0);
  expect(files).toContain("/src/main.tsx");
  expect(files).toContain("/src/components/AppShell.tsx");
  expect(files).toContain(APPROVED_MUTATION_FILE);
  expect(files).toContain(APPROVED_REPORTS_FILE);
  expect(files).toContain(APPROVED_SCAN_FILE);
  expect(files).toContain(APPROVED_LABELS_FILE);
  // Guards against the test-file exclusion regex silently failing to match.
  expect(files).not.toContain("/src/api/reviews.test.ts");
  expect(files).not.toContain("/src/api/assessments.test.ts");
  // This file itself is never present in `import.meta.glob`'s own results
  // (Vite never includes the calling file), and would also be excluded by
  // the test-file filter above even if it were.
  expect(files).not.toContain("/src/test/architecture/approved-mutation-boundary.test.ts");
});

test("exactly the four approved production source files contain a POST capability", () => {
  const filesWithQuotedPost = Object.entries(PRODUCTION_SOURCE_FILES)
    .filter(([, rawSource]) => QUOTED_POST_PATTERN.test(stripComments(rawSource)))
    .map(([file]) => file);

  expect([...filesWithQuotedPost].sort()).toEqual([...APPROVED_MUTATION_FILES].sort());
});

test("the label surfaces use no browser storage or console calls", () => {
  const files = [
    APPROVED_LABELS_FILE,
    APPROVED_REPORTS_FILE,
    "/src/pages/NetworkImportPage.tsx",
    "/src/components/topology/LabelSection.tsx",
    "/src/components/topology/DevicePanel.tsx",
    "/src/components/topology/ReportSection.tsx",
    "/src/components/topology/TopologyMap.tsx",
    "/src/components/topology/TopologyTable.tsx",
    "/src/utils/topology/labels.ts",
    "/src/utils/topology/assessment.ts",
    "/src/utils/topology/model.ts",
  ];
  for (const file of files) {
    expect(PRODUCTION_SOURCE_FILES[file]).toBeDefined();
    expect(stripComments(PRODUCTION_SOURCE_FILES[file]!)).not.toMatch(
      /\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s*\.\s*cookie\b|\bconsole\s*\./,
    );
  }
  expect(findApprovedMutationBoundaryViolations({ [APPROVED_LABELS_FILE]: 'const method = "POST";' })).toEqual([]);
  expect(findApprovedMutationBoundaryViolations({ "/src/components/topology/LabelSection.tsx": 'const method = "POST";' })).not.toEqual([]);
});

describe("scan boundary self-tests", () => {
  test("only the scan API module may contain the scan mutation paths and token header", () => {
    for (const value of ["/network/scan/start", "/network/scan/cancel", "X-Scan-Token"]) {
      expect(findApprovedMutationBoundaryViolations({ [APPROVED_SCAN_FILE]: `const path = '${value}';` })).toEqual([]);
      for (const file of [APPROVED_REPORTS_FILE, APPROVED_MUTATION_FILE, "/src/pages/Other.tsx"]) {
        expect(findApprovedMutationBoundaryViolations({ [file]: `const path = '${value}';` })).not.toEqual([]);
      }
    }
  });
  test("scan source forbids persistence and every other mutating verb remains forbidden", () => {
    for (const file of [APPROVED_SCAN_FILE, "/src/hooks/useScanStatus.ts", "/src/components/scan/ScanPanel.tsx"]) {
      for (const value of ["localStorage", "sessionStorage", "indexedDB", "document.cookie", "document . cookie"]) {
        expect(findApprovedMutationBoundaryViolations({ [file]: `const store = ${value};` })).not.toEqual([]);
      }
      for (const method of ALWAYS_FORBIDDEN_METHODS) {
        expect(findApprovedMutationBoundaryViolations({ [file]: `const method = '${method}';` })).not.toEqual([]);
      }
    }
    expect(findApprovedMutationBoundaryViolations({ [APPROVED_SCAN_FILE]: 'const method = "POST";' })).toEqual([]);
  });
});

test("no production source file contains a forbidden HTTP-verb literal or a forbidden mutation-route path reference", () => {
  const violations = findApprovedMutationBoundaryViolations(PRODUCTION_SOURCE_FILES);

  expect(violations).toEqual([]);
});

// --- Task 10F.2: import-boundary hardening for the new shared
//     review-decision module and the form that now depends on it. The
//     verb-literal sweep above already proves the new module carries no
//     mutation capability (it contains no `POST` etc. of its own), but
//     that alone does not prove it never gained a transitive *import path*
//     into the mutation module -- these two tests check that directly by
//     scanning each file's own import statements as plain text, matching
//     this file's existing regex/text philosophy rather than adding an
//     AST/parser dependency. -----------------------------------------------

const DOMAIN_REVIEW_DECISIONS_FILE = "/src/domain/reviewDecisions.ts";
const HUMAN_REVIEW_ACTION_FORM_FILE = "/src/components/HumanReviewActionForm.tsx";

// Matches an import/re-export specifier ending in `.../client"` or
// `.../reviews"` (any quote style) -- e.g. `from "./client"`,
// `from "../api/reviews"` -- but never `"../domain/reviewDecisions"` (ends
// in "reviewDecisions", not "reviews").
const IMPORTS_CLIENT_OR_REVIEWS_MODULE_PATTERN = /from\s+["'`][^"'`]*\/(client|reviews)["'`]/;

function assertNoNetworkOrMutationCoupling(file: string): void {
  const source = PRODUCTION_SOURCE_FILES[file];
  expect(source, `expected ${file} to be present in the production sweep`).toBeDefined();
  const stripped = stripComments(source ?? "");

  expect(stripped).not.toMatch(IMPORTS_CLIENT_OR_REVIEWS_MODULE_PATTERN);
  expect(stripped).not.toContain("apiFetch");
  expect(stripped).not.toContain("completeHumanReview");
}

test("the shared review-decision module (frontend/src/domain/reviewDecisions.ts) imports no part of reviews.ts or client.ts and contains no HTTP-verb literal of any kind", () => {
  assertNoNetworkOrMutationCoupling(DOMAIN_REVIEW_DECISIONS_FILE);

  const stripped = stripComments(PRODUCTION_SOURCE_FILES[DOMAIN_REVIEW_DECISIONS_FILE] ?? "");
  expect(QUOTED_POST_PATTERN.test(stripped)).toBe(false);
  expect(QUOTED_ALWAYS_FORBIDDEN_METHOD_PATTERN.test(stripped)).toBe(false);
});

test("HumanReviewActionForm.tsx still imports no part of reviews.ts or client.ts after the Task 10F.2 shared-module extraction (the form remains network-isolated)", () => {
  assertNoNetworkOrMutationCoupling(HUMAN_REVIEW_ACTION_FORM_FILE);
});
