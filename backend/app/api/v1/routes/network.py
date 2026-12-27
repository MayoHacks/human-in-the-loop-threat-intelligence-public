"""Network routes (ADR-0018 amendments 2026-11-22, 2026-11-23, and 2026-11-24; ADR-0030).

Four ``GET`` routes under ``/api/v1/network``: the discovery mode, the stored imports, one import,
and the saved assessment of one import (18F); and the local reports of 18H: one ``POST`` to create
a report and two ``GET`` routes to list and read them. With ``NETWORK_DISCOVERY_MODE`` unset or
``off`` the data routes answer ``404`` and serve nothing; the mode route always answers so the
dashboard can label itself. Responses are never cached (``Cache-Control: no-store``) because they
describe the owner's own network. The routes are synchronous (file reads run in the thread pool).
Only the report ``POST`` takes a body and writes anything, and only through
``app.netobs.reports``, which copies the evidence from the saved assessment. This module imports
only ``app.netobs.reader`` and ``app.netobs.reports`` from the network package.
"""

from collections.abc import Callable, Coroutine
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute
from starlette.types import Message

from app.api.v1.deps import ClockDep
from app.api.v1.schemas.network import (
    CreateNetworkReportRequest,
    NetworkAssessment,
    NetworkAsset,
    NetworkAssetAssessment,
    NetworkDeviceType,
    NetworkFinding,
    NetworkImportDetail,
    NetworkImportSummary,
    NetworkLink,
    NetworkModeResponse,
    NetworkReport,
    NetworkReportAssessmentInfo,
    NetworkReportAsset,
    NetworkReportLabel,
    NetworkReportSummary,
    NetworkService,
)
from app.netobs import reader, reports
from app.netobs.reader import ImportManifest

router = APIRouter(prefix="/network", tags=["network"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _summary(manifest: ImportManifest) -> NetworkImportSummary:
    return NetworkImportSummary(
        import_id=manifest.source_sha256,
        source_format=manifest.source_format,
        source_file_name=manifest.source_file_name,
        source_size_bytes=manifest.source_size_bytes,
        tool_name=manifest.tool_name,
        tool_version=manifest.tool_version,
        scan_started_at=manifest.scan_started_at,
        imported_at=manifest.imported_at,
        mac_addresses_kept=manifest.mac_addresses_kept,
        host_count=manifest.host_count,
        service_count=manifest.service_count,
        link_count=manifest.link_count,
    )


@router.get("/mode", response_model=NetworkModeResponse)
def get_network_mode(response: Response) -> NetworkModeResponse:
    _no_store(response)
    return NetworkModeResponse(mode=reader.current_mode())


@router.get("/imports", response_model=list[NetworkImportSummary])
def list_network_imports(response: Response) -> list[NetworkImportSummary]:
    _no_store(response)
    reader.require_data_mode()
    return [_summary(m) for m in reader.list_imports()]


@router.get("/imports/{import_id}", response_model=NetworkImportDetail)
def get_network_import(import_id: str, response: Response) -> NetworkImportDetail:
    _no_store(response)
    reader.require_data_mode()
    imported = reader.load_import(import_id)
    assets = imported.assets[: reader.MAX_ASSETS_PER_IMPORT]
    kept = {a.asset_id for a in assets}
    return NetworkImportDetail(
        manifest=_summary(imported.manifest),
        assets=tuple(
            NetworkAsset(
                asset_id=a.asset_id,
                address=a.address,
                address_family=a.address_family,
                hostnames=a.hostnames,
                mac_address=a.mac_address,
                mac_vendor=a.mac_vendor,
            )
            for a in assets
        ),
        services=tuple(
            NetworkService(
                observation_id=s.observation_id,
                asset_id=s.asset_id,
                protocol=s.protocol,
                port=s.port,
                state=s.state,
                service_name=s.service_name,
                product=s.product,
                version=s.version,
                extra_info=s.extra_info,
                identification_method=s.identification_method,
                identification_confidence=s.identification_confidence,
                cpes=s.cpes,
            )
            for s in imported.services
            if s.asset_id in kept
        ),
        links=tuple(
            NetworkLink(
                link_id=link.link_id,
                from_address=link.from_address,
                to_address=link.to_address,
                kind=link.kind,
            )
            for link in imported.links
        ),
        total_assets=len(imported.assets),
        truncated=len(imported.assets) > len(assets),
    )


@router.get("/imports/{import_id}/assessment", response_model=NetworkAssessment)
def get_network_assessment(import_id: str, response: Response) -> NetworkAssessment:
    """The assessment saved by the assessment command, or ``404`` if none was saved. Nothing is
    computed here: a request never reads the public-data snapshots."""
    _no_store(response)
    reader.require_data_mode()
    stored = reader.load_assessment(import_id)
    result = stored.assessment
    return NetworkAssessment(
        import_id=result.import_sha256,
        generated_at=stored.generated_at,
        baseline_import_id=result.baseline_import_sha256,
        snapshot_kev=result.snapshots.kev,
        snapshot_nvd=result.snapshots.nvd,
        snapshot_epss=result.snapshots.epss,
        inputs_missing=result.inputs_missing,
        rule_versions=result.rule_versions,
        coverage=result.coverage,
        assessments=tuple(
            NetworkAssetAssessment(
                asset_id=item.asset_id,
                address=item.address,
                device_type=NetworkDeviceType(
                    device_type=item.device_type.device_type,
                    confidence=item.device_type.confidence,
                    evidence=item.device_type.evidence,
                    rule=item.device_type.rule,
                )
                if item.device_type is not None
                else None,
                statuses=item.statuses,
                display_status=item.display_status,
                findings=tuple(
                    NetworkFinding(
                        category=f.category,
                        rule=f.rule,
                        confidence=f.confidence,
                        evidence=f.evidence,
                    )
                    for f in item.findings
                ),
                notes=item.notes,
            )
            for item in sorted(result.assessments, key=lambda a: a.asset_id)[
                : reader.MAX_ASSETS_PER_IMPORT
            ]
        ),
    )


def _replayed(request: Request, body: bytes) -> Request:
    """A request with the same scope whose body is already read: ``body`` is delivered once."""
    delivered = False

    async def receive() -> Message:
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(request.scope, receive)


class _BoundedReportBodyRoute(APIRoute):
    """Checks a report request **before** FastAPI reads or parses its body (ADR-0018 amendment
    2026-11-24): the mode must be ``passive`` or ``active`` (``404`` otherwise), the body must
    be declared ``application/json`` (``415``), a declared length over the limit is refused
    without reading anything, and a streamed body is cut off the moment it passes the limit
    (``413``). Only a body of at most ``MAX_REQUEST_BYTES`` ever reaches validation."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            reader.require_data_mode()
            if not request.headers.get("content-type", "").lower().startswith("application/json"):
                raise reports.ReportMediaTypeError
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > reports.MAX_REQUEST_BYTES:
                raise reports.ReportTooLargeError
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > reports.MAX_REQUEST_BYTES:
                    raise reports.ReportTooLargeError
            return await original(_replayed(request, bytes(body)))

        return handler


_reports_write = APIRouter(route_class=_BoundedReportBodyRoute)


def _report_dto(report: reports.Report) -> NetworkReport:
    device = report.device_type
    info = report.assessment
    return NetworkReport(
        data_label=report.data_label,
        assessment_label=report.assessment_label,
        report_id=report.report_id,
        created_at=report.created_at,
        import_id=report.import_id,
        asset=NetworkReportAsset(
            asset_id=report.asset.asset_id,
            address=report.asset.address,
            hostnames=report.asset.hostnames,
            subnet=report.asset.subnet,
        ),
        device_type=NetworkDeviceType(
            device_type=device.device_type,
            confidence=device.confidence,
            evidence=device.evidence,
            rule=device.rule,
        )
        if device is not None
        else None,
        statuses=report.statuses,
        display_status=report.display_status,
        status_words=reports.status_words(report),
        findings=tuple(
            NetworkFinding(
                category=f.category, rule=f.rule, confidence=f.confidence, evidence=f.evidence
            )
            for f in report.findings
        ),
        assessment=NetworkReportAssessmentInfo(
            generated_at=info.generated_at,
            baseline_import_id=info.baseline_import_id,
            snapshot_kev=info.snapshot_kev,
            snapshot_nvd=info.snapshot_nvd,
            snapshot_epss=info.snapshot_epss,
            rule_versions=info.rule_versions,
            inputs_missing=info.inputs_missing,
        ),
        note=report.note,
        label=NetworkReportLabel(name=report.label.name, as_of=report.label.as_of)
        if report.label is not None
        else None,
        data_notice=reports.report_data_notice(report),
    )


@_reports_write.post("/imports/{import_id}/reports", response_model=NetworkReport, status_code=201)
def create_network_report(
    import_id: str,
    body: CreateNetworkReportRequest,
    response: Response,
    clock: ClockDep,
) -> NetworkReport:
    _no_store(response)
    report = reports.create_report(
        import_id,
        body.asset_id,
        tuple(body.categories),
        body.note,
        clock=clock,
        include_label=body.include_label,
    )
    return _report_dto(report)


@router.get("/imports/{import_id}/reports", response_model=list[NetworkReportSummary])
def list_network_reports(import_id: str, response: Response) -> list[NetworkReportSummary]:
    _no_store(response)
    reader.require_data_mode()
    return [
        NetworkReportSummary(
            report_id=s.report_id,
            created_at=s.created_at,
            asset_id=s.asset_id,
            categories=s.categories,
            has_note=s.has_note,
        )
        for s in reports.list_reports(import_id)
    ]


@router.get("/imports/{import_id}/reports/{report_id}", response_model=NetworkReport)
def get_network_report(
    import_id: str,
    report_id: str,
    response: Response,
    format: Literal["json", "markdown"] = "json",  # noqa: A002 -- the query parameter's name
) -> NetworkReport | Response:
    reader.require_data_mode()
    report = reports.load_report(import_id, report_id)
    if format == "markdown":
        return Response(
            content=reports.render_markdown(report),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="report-{report.report_id[:12]}.md"',
                "X-Content-Type-Options": "nosniff",
            },
        )
    _no_store(response)
    return _report_dto(report)


router.include_router(_reports_write)
