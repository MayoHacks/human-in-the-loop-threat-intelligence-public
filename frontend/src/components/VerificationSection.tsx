import type { VerificationResult } from "../api/reviewPacket";
import { SECTION_IDS } from "../utils/detailSections";
import { SectionIndex } from "./SectionIndex";

export interface VerificationSectionProps {
  verificationResult: VerificationResult | null;
  /** The 01 to 08 label shown in the summary; none shown when absent. */
  sectionIndex?: string;
}

/**
 * Renders one packet's deterministic verification output. This is
 * deterministic validation output only -- NOT truth, approval, or
 * operational validity. This component's own copy never uses the words
 * "approved", "truth", "authorized", or "operationally valid" -- only
 * "deterministic verification", "passed"/"failed" (as literal check
 * results), and "overall status".
 *
 * Wrapped in a native `<details>` (collapsed by default -- potentially
 * many checks).
 */
export function VerificationSection({ verificationResult, sectionIndex }: VerificationSectionProps) {
  if (verificationResult === null) {
    return (
      <div id={SECTION_IDS.verification} className="verification-section">
        <p role="status">No verification result is available for this packet.</p>
      </div>
    );
  }

  return (
    <div id={SECTION_IDS.verification} className="verification-section">
      <details>
        <summary>
          <SectionIndex value={sectionIndex} />
          Deterministic Verification ({verificationResult.checks.length} checks)
        </summary>

        <p>Overall status: {verificationResult.overall_status}</p>

        <ul>
          {verificationResult.checks.map((check) => (
            <li
              key={check.check_id}
              className={check.passed ? "verification-check--pass" : "verification-check--fail"}
            >
              {/* The pass/fail text itself always carries the meaning --
                  the CSS class above is an accent only, never the sole
                  signal (color is never used alone, ADR-0018 D15). */}
              <p>
                {check.check_id}: {check.passed ? "PASS" : "FAIL"}
              </p>
              <p>{check.detail}</p>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
