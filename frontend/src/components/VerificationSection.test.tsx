import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";

import { makeVerificationCheckResult, makeVerificationResult } from "../test/factories";
import { VerificationSection } from "./VerificationSection";

describe("VerificationSection", () => {
  test('renders "No verification result is available for this packet." when null', () => {
    render(<VerificationSection verificationResult={null} />);

    expect(
      screen.getByText(/no verification result is available for this packet/i),
    ).toBeInTheDocument();
  });

  test("renders overall status and all checks with correct pass/fail text", () => {
    const result = makeVerificationResult({
      overall_status: "PASSED_WITH_UNVERIFIED_PROPERTIES",
      checks: [
        makeVerificationCheckResult({
          check_id: "check-a",
          passed: true,
          detail: "Check A detail text.",
        }),
        makeVerificationCheckResult({
          check_id: "check-b",
          passed: false,
          detail: "Check B detail text.",
        }),
      ],
    });

    render(<VerificationSection verificationResult={result} />);

    expect(
      screen.getByText(/overall status: passed_with_unverified_properties/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/check-a: pass/i)).toBeInTheDocument();
    expect(screen.getByText(/check-b: fail/i)).toBeInTheDocument();
    expect(screen.getByText(/check a detail text/i)).toBeInTheDocument();
    expect(screen.getByText(/check b detail text/i)).toBeInTheDocument();
  });

  test("a failing check's text renders FAIL independent of its CSS class", () => {
    const result = makeVerificationResult({
      checks: [makeVerificationCheckResult({ check_id: "check-x", passed: false })],
    });

    render(<VerificationSection verificationResult={result} />);

    const failingItem = screen.getByText(/check-x: fail/i);
    expect(failingItem.textContent).toMatch(/FAIL/);
  });

  test("never uses the words approved/truth/authorized/operationally valid", () => {
    const result = makeVerificationResult({
      overall_status: "passed",
      checks: [makeVerificationCheckResult({ passed: true })],
    });

    const { container } = render(<VerificationSection verificationResult={result} />);

    const text = container.textContent ?? "";
    expect(text).not.toMatch(/approved/i);
    expect(text).not.toMatch(/\btruth\b/i);
    expect(text).not.toMatch(/authorized/i);
    expect(text).not.toMatch(/operationally valid/i);
  });

  test("has no detectable automated accessibility violations", async () => {
    const { container } = render(
      <VerificationSection verificationResult={makeVerificationResult()} />,
    );

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
