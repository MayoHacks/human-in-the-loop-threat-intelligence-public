import type { NetworkAssessment, NetworkAssetAssessment } from "../../api/networkAssessment";
import type { NetworkDeviceLabel } from "../../api/networkLabels";
import type {
  NetworkAsset,
  NetworkImportDetail,
  NetworkLink,
  NetworkService,
} from "../../api/network";

export function makeAsset(address: string, assetId = `asset:${address}`): NetworkAsset {
  return {
    asset_id: assetId,
    address,
    address_family: address.includes(":") ? "ipv6" : "ipv4",
    hostnames: [`host-${assetId.replaceAll(":", "-")}.example`],
    mac_address: null,
    mac_vendor: null,
  };
}

export function makeDeviceLabel(assetId: string, overrides: Partial<NetworkDeviceLabel> = {}): NetworkDeviceLabel {
  return {
    asset_id: assetId,
    name: "Hallway printer",
    locked: false,
    sequence: 1,
    set_at: "2026-12-19T12:00:00Z",
    locked_at: null,
    identified_by: "hardware_address",
    link_available: false,
    history: [{ sequence: 1, action: "set", name: "Hallway printer", at: "2026-12-19T12:00:00Z" }],
    ...overrides,
  };
}

export function makeService(assetId: string, observationId: string): NetworkService {
  return {
    observation_id: observationId,
    asset_id: assetId,
    protocol: "tcp",
    port: 443,
    state: "open",
    service_name: "https",
    product: "synthetic-service",
    version: "1.0",
    extra_info: null,
    identification_method: "table",
    identification_confidence: null,
    cpes: [],
  };
}

export function makeLink(from: string, to: string, linkId: string): NetworkLink {
  return { link_id: linkId, from_address: from, to_address: to, kind: "traceroute_hop" };
}

export function makeNetworkDetail(
  overrides: Partial<Pick<NetworkImportDetail, "assets" | "services" | "links" | "total_assets" | "truncated">> = {},
): NetworkImportDetail {
  const assets = overrides.assets ?? [];
  const services = overrides.services ?? [];
  const links = overrides.links ?? [];
  return {
    data_origin: "local_network_observation",
    manifest: {
      import_id: "synthetic-import",
      source_format: "nmap_xml",
      source_file_name: "synthetic.xml",
      source_size_bytes: 128,
      tool_name: "nmap",
      tool_version: "synthetic",
      scan_started_at: null,
      imported_at: "2026-01-01T00:00:00Z",
      mac_addresses_kept: false,
      host_count: assets.length,
      service_count: services.length,
      link_count: links.length,
    },
    assets,
    services,
    links,
    total_assets: overrides.total_assets ?? assets.length,
    truncated: overrides.truncated ?? false,
  };
}

/** Synthetic analogue of the four-host Nmap fixture; the gateway is a hop only. */
export function fourHostDetail(): NetworkImportDetail {
  const assets = [
    makeAsset("192.0.2.10"),
    makeAsset("192.0.2.20"),
    makeAsset("192.0.2.30"),
    makeAsset("2001:db8:1::40"),
  ];
  return makeNetworkDetail({
    assets,
    services: [
      makeService(assets[0]!.asset_id, "service-a"),
      makeService(assets[0]!.asset_id, "service-b"),
      makeService(assets[1]!.asset_id, "service-c"),
    ],
    links: [
      makeLink("192.0.2.1", "192.0.2.10", "link-a"),
      makeLink("192.0.2.1", "192.0.2.20", "link-b"),
    ],
  });
}

export function makeAssetAssessment(
  asset: NetworkAsset,
  overrides: Partial<NetworkAssetAssessment> = {},
): NetworkAssetAssessment {
  return {
    asset_id: asset.asset_id,
    address: asset.address,
    device_type: { device_type: "server", confidence: "medium", evidence: ["port:tcp/443"], rule: "device-type-v2" },
    statuses: ["normal"],
    display_status: "normal",
    findings: [],
    notes: [],
    ...overrides,
  };
}

/** A synthetic assessment of `fourHostDetail()`: one bad, one suspicious, one normal, one unassessed. */
export function fourHostAssessment(detail: NetworkImportDetail): NetworkAssessment {
  const [a, b, c] = detail.assets;
  return {
    data_origin: "local_network_observation",
    import_id: detail.manifest.import_id,
    generated_at: "2026-11-23T12:00:00Z",
    baseline_import_id: null,
    snapshot_kev: "2026-11-01",
    snapshot_nvd: "2026-11-02",
    snapshot_epss: null,
    inputs_missing: ["baseline", "epss_snapshot"],
    rule_versions: { "device-type": "device-type-v2" },
    coverage: { services_checked: 3, services_without_usable_cpe: 1 },
    assessments: [
      makeAssetAssessment(a!, {
        statuses: ["bad", "suspicious"],
        display_status: "bad",
        findings: [
          {
            category: "kev_version_match",
            rule: "kev-version-match-v1",
            confidence: "medium",
            evidence: ["cve:CVE-0000-00001", "service:tcp/443"],
          },
          {
            category: "legacy_service",
            rule: "legacy-services-v1",
            confidence: "high",
            evidence: ["service:telnet", "tcp/23"],
          },
        ],
      }),
      makeAssetAssessment(b!, {
        device_type: { device_type: "printer", confidence: "high", evidence: ["port:tcp/9100"], rule: "device-type-v2" },
        statuses: ["suspicious"],
        display_status: "suspicious",
        findings: [
          { category: "baseline_deviation", rule: "baseline-deviation-v2", confidence: "high", evidence: ["new-port:tcp/9100"] },
        ],
      }),
      makeAssetAssessment(c!, { device_type: null, notes: ["no accepted baseline"] }),
    ],
  };
}
