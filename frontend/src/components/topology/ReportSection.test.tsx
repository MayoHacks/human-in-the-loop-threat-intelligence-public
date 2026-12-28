import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "../../api/client";
import {
  type NetworkReport,
  type NetworkReportSummary,
  createNetworkReport,
  getNetworkReport,
  listNetworkReports,
} from "../../api/networkReports";
import { ReportSection } from "./ReportSection";

vi.mock("../../api/networkReports", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/networkReports")>()),
  createNetworkReport: vi.fn(),
  getNetworkReport: vi.fn(),
  listNetworkReports: vi.fn(),
}));

const IMPORT_ID = "a".repeat(64);
const ASSET_ID = "asset-1";

function summary(overrides: Partial<NetworkReportSummary> = {}): NetworkReportSummary {
  return {
    report_id: "b".repeat(64),
    created_at: "2026-11-24T14:30:00Z",
    asset_id: ASSET_ID,
    categories: ["baseline_deviation"],
    has_note: true,
    ...overrides,
  };
}

function report(overrides: Partial<NetworkReport> = {}): NetworkReport {
  return {
    data_origin: "local_network_observation",
    data_label: "Contains local network data. It was made on this machine.",
    assessment_label: "Machine assessment, not reviewed by a person. The note is the person's own.",
    report_id: "b".repeat(64),
    created_at: "2026-11-24T14:30:00Z",
    import_id: IMPORT_ID,
    asset: { asset_id: ASSET_ID, address: "192.0.2.10", hostnames: [], subnet: "192.0.2.0/24" },
    device_type: null,
    statuses: ["suspicious"],
    display_status: "suspicious",
    status_words: "Suspicious: differs from the accepted baseline (new host, port, service, or version)",
    findings: [
      {
        category: "baseline_deviation",
        rule: "baseline-deviation-v2",
        confidence: "high",
        evidence: ["new-port:tcp/49152"],
      },
    ],
    assessment: {
      generated_at: "2026-11-24T14:00:00Z",
      baseline_import_id: null,
      snapshot_kev: null,
      snapshot_nvd: null,
      snapshot_epss: null,
      rule_versions: {},
      inputs_missing: [],
    },
    note: "seen on site",
    data_notice: null,
    ...overrides,
  };
}

function renderSection(
  props: Partial<React.ComponentProps<typeof ReportSection>> = {},
) {
  return render(
    <ReportSection
      importId={IMPORT_ID}
      assetId={ASSET_ID}
      categories={["baseline_deviation", "legacy_service"]}
      {...props}
    />,
  );
}

describe("ReportSection", () => {
  beforeEach(() => {
    vi.mocked(listNetworkReports).mockReset().mockResolvedValue([]);
    vi.mocked(createNetworkReport).mockReset();
    vi.mocked(getNetworkReport).mockReset();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("says the report stays on this machine and decides nothing, and creates nothing by itself", async () => {
    renderSection();
    expect(await screen.findByText(/no report has been made for this device/i)).toBeInTheDocument();
    expect(screen.getByText(/stays on this machine/i)).toHaveTextContent(
      /approves, rejects, escalates, and decides nothing, and nothing is sent anywhere/i,
    );
    expect(screen.getByRole("button", { name: "Create report" })).toBeInTheDocument();
    expect(createNetworkReport).not.toHaveBeenCalled();
  });

  test("the form lists the device's categories, limits the note, and needs a choice or a note", async () => {
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));

    const group = screen.getByRole("group", { name: /issue categories to record/i });
    expect(within(group).getAllByRole("checkbox")).toHaveLength(2);
    expect(within(group).getByRole("checkbox", { name: "Deviation from baseline" })).toHaveFocus();
    const note = screen.getByRole("textbox", { name: /note \(your own words\)/i });
    expect(note).toHaveAttribute("maxlength", "2000");
    await user.type(note, "abc");
    expect(screen.getByText("3 of 2000 characters")).toBeInTheDocument();
    await user.clear(note);

    await user.click(screen.getByRole("button", { name: "Save report" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose at least one issue category or write a note.",
    );
    expect(createNetworkReport).not.toHaveBeenCalled();
  });

  test("saving sends the device, the chosen categories, and the note, then refreshes the list and returns focus", async () => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockResolvedValue(report());
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.click(screen.getByRole("checkbox", { name: "Deviation from baseline" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "seen on site");
    vi.mocked(listNetworkReports).mockResolvedValue([summary()]);

    await user.click(screen.getByRole("button", { name: "Save report" }));

    await waitFor(() => expect(createNetworkReport).toHaveBeenCalledTimes(1));
    expect(createNetworkReport).toHaveBeenCalledWith(IMPORT_ID, {
      asset_id: ASSET_ID,
      categories: ["baseline_deviation"],
      note: "seen on site",
      include_label: false,
    });
    expect(await screen.findByText(/report saved on this machine/i)).toBeInTheDocument();
    expect(screen.queryByRole("form")).toBeNull();
    // Focus moves in an effect, which can run just after the message appears.
    await waitFor(() => expect(screen.getByRole("button", { name: "Create report" })).toHaveFocus());
    expect(await screen.findByRole("list", { name: /saved reports on this device/i })).toBeInTheDocument();
    expect(listNetworkReports).toHaveBeenCalledTimes(2);
  });

  test("a note alone is enough", async () => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockResolvedValue(report({ findings: [] }));
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "only words");
    await user.click(screen.getByRole("button", { name: "Save report" }));
    await waitFor(() =>
      expect(createNetworkReport).toHaveBeenCalledWith(IMPORT_ID, {
        asset_id: ASSET_ID,
        categories: [],
        note: "only words",
        include_label: false,
      }),
    );
  });

  test("a device with no categories still offers a note and puts focus on it", async () => {
    const user = userEvent.setup();
    renderSection({ categories: [] });
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    expect(screen.getByText(/no issue categories\. you can still record a note/i)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /note/i })).toHaveFocus();
  });

  test.each([true, false])("includes only the chosen report-label flag (%s) and resets it on reopening", async (include) => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockResolvedValue(report());
    renderSection({ labelName: "Hallway printer" });
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    const checkbox = screen.getByRole("checkbox", { name: "Include my label" });
    expect(checkbox).toBeChecked();
    if (!include) await user.click(checkbox);
    await user.type(screen.getByRole("textbox", { name: /note/i }), "Example observation");
    await user.click(screen.getByRole("button", { name: "Save report" }));
    expect(createNetworkReport).toHaveBeenCalledExactlyOnceWith(IMPORT_ID, {
      asset_id: ASSET_ID, categories: [], note: "Example observation", include_label: include,
    });
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    expect(screen.getByRole("checkbox", { name: "Include my label" })).toBeChecked();
  });

  test("a saved report displays its original label, date, address and inferred type", async () => {
    const user = userEvent.setup();
    vi.mocked(listNetworkReports).mockResolvedValue([summary()]);
    vi.mocked(getNetworkReport).mockResolvedValue(report({
      label: { name: "Hallway printer", as_of: "2026-12-19T12:00:00Z" },
    }));
    renderSection({ labelName: "Spare camera" });
    await user.click(await screen.findByRole("button", { name: "Show report" }));
    expect(await screen.findByText("Hallway printer", { selector: "bdi" })).toBeVisible();
    expect(screen.getByText("your label")).toBeVisible();
    expect(screen.getByText(/as of 2026-12-19/)).toBeVisible();
    expect(screen.getByText(/192\.0\.2\.10 · Unknown \(inferred\)/)).toBeVisible();
  });

  test("after a failed label refresh, the owner can still opt out and save", async () => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockResolvedValue(report());
    renderSection({ labelName: "Hallway printer", labelAvailable: false });
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    const checkbox = screen.getByRole("checkbox", { name: "Include my label" });
    expect(checkbox).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save report" })).toBeDisabled();
    await user.click(checkbox);
    await user.type(screen.getByRole("textbox", { name: /note/i }), "Example note");
    await user.click(screen.getByRole("button", { name: "Save report" }));
    expect(createNetworkReport).toHaveBeenCalledExactlyOnceWith(IMPORT_ID, {
      asset_id: ASSET_ID, categories: [], note: "Example note", include_label: false,
    });
  });

  test("Escape closes the form only, so the panel behind it stays open, and discards nothing silently", async () => {
    const user = userEvent.setup();
    const outer = vi.fn();
    render(
      <div onKeyDown={outer}>
        <ReportSection importId={IMPORT_ID} assetId={ASSET_ID} categories={["legacy_service"]} />
      </div>,
    );
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "draft");

    await user.keyboard("{Escape}");

    expect(outer).not.toHaveBeenCalledWith(expect.objectContaining({ key: "Escape" }));
    expect(screen.queryByRole("textbox", { name: /note/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Create report" })).toHaveFocus();
    expect(createNetworkReport).not.toHaveBeenCalled();
  });

  test("a refused save says why in words, keeps what was typed, and never claims it was saved", async () => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockRejectedValue(
      new ApiError({
        status: 422,
        code: "report_invalid",
        message: "A chosen issue category does not apply to that device.",
      }),
    );
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "keep this text");
    await user.click(screen.getByRole("button", { name: "Save report" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A chosen issue category does not apply to that device. Nothing was saved.",
    );
    expect(screen.getByRole("textbox", { name: /note/i })).toHaveValue("keep this text");
    expect(screen.queryByText(/report saved/i)).toBeNull();
  });

  test("an unknown failure shows fixed text, never the server's", async () => {
    const user = userEvent.setup();
    vi.mocked(createNetworkReport).mockRejectedValue(
      new ApiError({ status: 503, code: "report_not_saved", message: "/secret/path/leaked" }),
    );
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "x");
    await user.click(screen.getByRole("button", { name: "Save report" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The report could not be saved. Nothing was sent anywhere. Try again.");
    expect(alert).not.toHaveTextContent("secret");
  });

  test("only this device's reports are listed, newest as the server ordered them", async () => {
    vi.mocked(listNetworkReports).mockResolvedValue([
      summary({ report_id: "c".repeat(64), asset_id: "another-asset" }),
      summary({ report_id: "d".repeat(64), categories: ["baseline_deviation", "legacy_service"] }),
    ]);
    renderSection();
    const list = await screen.findByRole("list", { name: /saved reports on this device/i });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent("Deviation from baseline, Exposed legacy service");
    expect(items[0]).toHaveTextContent("with a note");
    expect(items[0]).toHaveTextContent(/CST|CDT|UTC|GMT/); // shown in the viewer's own time zone
  });

  test("showing a report reads it and renders every string as text, not markup", async () => {
    const user = userEvent.setup();
    vi.mocked(listNetworkReports).mockResolvedValue([summary()]);
    vi.mocked(getNetworkReport).mockResolvedValue(report({ note: "<img src=x onerror=alert(1)>\nline two" }));
    const { container } = renderSection();
    await user.click(await screen.findByRole("button", { name: "Show report" }));

    expect(await screen.findByText(/line two/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("new-port:tcp/49152")).toBeInTheDocument();
    expect(screen.getByText(/machine assessment, not reviewed by a person/i)).toBeInTheDocument();
    expect(screen.getByText(/contains local network data/i)).toBeInTheDocument();
    expect(screen.getByText(/suspicious: differs from the accepted baseline/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hide report" })).toHaveAttribute("aria-expanded", "true");
  });

  test("the Markdown download is a link to the server's attachment, and JSON is saved by the browser", async () => {
    const user = userEvent.setup();
    vi.mocked(listNetworkReports).mockResolvedValue([summary()]);
    vi.mocked(getNetworkReport).mockResolvedValue(report());
    const create = vi.fn<(blob: Blob) => string>(() => "blob:test");
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    renderSection();

    const link = await screen.findByRole("link", { name: "Download Markdown" });
    expect(link).toHaveAttribute("href", expect.stringContaining(`/reports/${"b".repeat(64)}?format=markdown`));

    await user.click(screen.getByRole("button", { name: "Download JSON" }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledTimes(1);
    const blob = create.mock.calls[0]?.[0] as Blob;
    expect(JSON.parse(await blob.text())).toMatchObject({ report_id: "b".repeat(64), note: "seen on site" });
    expect(revoke).toHaveBeenCalledWith("blob:test");
  });

  test("a device with no assessment entry cannot have a report and offers no way to start one", async () => {
    renderSection({ assetId: null, categories: [] });
    expect(await screen.findByText(/no report can be made for it/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create report" })).toBeNull();
  });

  test("when the reports cannot be loaded it says so and still allows a new one", async () => {
    vi.mocked(listNetworkReports).mockRejectedValue(
      new ApiError({ status: 503, code: "network_data_unavailable", message: "x" }),
    );
    renderSection();
    expect(await screen.findByText(/reports could not be loaded/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create report" })).toBeInTheDocument();
  });

  test("has no accessibility violations with the form open or the list shown", async () => {
    const user = userEvent.setup();
    vi.mocked(listNetworkReports).mockResolvedValue([summary()]);
    const { container } = renderSection();
    await screen.findByRole("list", { name: /saved reports/i });
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Create report" }));
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("ReportSection while a save is pending", () => {
  beforeEach(() => {
    vi.mocked(listNetworkReports).mockReset().mockResolvedValue([]);
    vi.mocked(createNetworkReport).mockReset();
  });

  test("the form is locked, so nothing typed during the save can be lost, and Escape does not drop it", async () => {
    const user = userEvent.setup();
    let finish: (value: NetworkReport) => void = () => undefined;
    vi.mocked(createNetworkReport).mockReturnValue(
      new Promise<NetworkReport>((resolve) => {
        finish = resolve;
      }),
    );
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.click(screen.getByRole("checkbox", { name: "Deviation from baseline" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "first words");
    await user.click(screen.getByRole("button", { name: "Save report" }));

    expect(screen.getByRole("button", { name: /saving/i })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Deviation from baseline" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Exposed legacy service" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: /note/i })).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: /note/i }), " ignored");
    expect(screen.getByRole("textbox", { name: /note/i })).toHaveValue("first words");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("textbox", { name: /note/i })).toBeInTheDocument(); // still open
    expect(createNetworkReport).toHaveBeenCalledTimes(1);

    finish(report());
    expect(await screen.findByText(/report saved on this machine/i)).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /note/i })).toBeNull();
  });

  test("after a refused save the form is editable again and the cursor is back in it", async () => {
    const user = userEvent.setup();
    let fail: (reason: unknown) => void = () => undefined;
    vi.mocked(createNetworkReport).mockReturnValue(
      new Promise<NetworkReport>((_resolve, reject) => {
        fail = reject;
      }),
    );
    renderSection();
    await user.click(await screen.findByRole("button", { name: "Create report" }));
    await user.type(screen.getByRole("textbox", { name: /note/i }), "keep");
    await user.click(screen.getByRole("button", { name: "Save report" }));
    expect(screen.getByRole("checkbox", { name: "Deviation from baseline" })).toBeDisabled();

    fail(new ApiError({ status: 503, code: "report_not_saved", message: "x" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Deviation from baseline" })).toBeEnabled();
    expect(screen.getByRole("textbox", { name: /note/i })).not.toHaveAttribute("readonly");
    expect(screen.getByRole("textbox", { name: /note/i })).toHaveValue("keep");
    // Focus moves in an effect, which can run just after the alert appears.
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Deviation from baseline" })).toHaveFocus());
  });
});
