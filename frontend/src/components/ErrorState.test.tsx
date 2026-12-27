import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { ApiError } from "../api/client";
import { ErrorState } from "./ErrorState";

describe("ErrorState", () => {
  test("renders bounded fixed copy for a recognized backend error code", () => {
    const error = new ApiError({
      status: 404,
      code: "record_not_found",
      message: "internal repository detail that must never reach the DOM",
    });

    render(<ErrorState error={error} />);

    expect(screen.getByText(/requested record was not found/i)).toBeInTheDocument();
    expect(screen.queryByText(/internal repository detail/i)).not.toBeInTheDocument();
  });

  test("renders a bounded generic message for an unrecognized error code, never the raw message", () => {
    const error = new ApiError({
      status: 400,
      code: "some_future_unrecognized_code",
      message: "raw backend text that should never be echoed verbatim",
    });

    render(<ErrorState error={error} />);

    expect(screen.getByText("Something went wrong. Please try again.")).toBeInTheDocument();
    expect(screen.queryByText(/raw backend text/i)).not.toBeInTheDocument();
  });

  test("renders a bounded network-failure message when status/code are null", () => {
    const error = new ApiError({ status: null, code: null, message: "TypeError: Failed to fetch" });

    render(<ErrorState error={error} />);

    expect(screen.getByText(/unable to reach the api/i)).toBeInTheDocument();
    expect(screen.queryByText(/typeerror/i)).not.toBeInTheDocument();
  });

  test("renders as an accessible alert region", () => {
    const error = new ApiError({ status: 500, code: "internal_error", message: "x" });

    render(<ErrorState error={error} />);

    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
