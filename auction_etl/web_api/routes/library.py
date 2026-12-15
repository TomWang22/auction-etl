"""Pressing library + completeness / readiness list APIs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.cohort_curation_wizard import (
    ATTACHMENT_KINDS,
    OBSERVATION_STATES,
    apply_observation_changes,
    cohort_progress,
    export_cohort_workbook,
    list_attachments,
    list_cohort_audit,
    list_cohorts,
    list_evidence_sources,
    load_cohort,
    load_observation_rows,
    save_attachment,
)
from auction_etl.services.completeness_history import (
    list_assigned_listings as list_history_assignments,
    list_snapshots,
    list_timeline,
    snapshot_coverage,
)
from auction_etl.services.completeness_reference import (
    load_pressing_reference_rows,
    load_pressing_reference_summary,
)
from auction_etl.services.media_aware_reference import (
    apply_reference_changes,
    preview_reference_changes,
)
from auction_etl.services.deterministic_verdicts import list_rules, set_rule_active
from auction_etl.services.evidence_intake import list_active_sources
from auction_etl.services.media_profile_admin import (
    apply_profile_changes,
    list_media_types,
    load_profile_editor,
    preview_profile_changes,
)
from auction_etl.services.normalization_readiness import (
    list_readiness,
    readiness_summary,
)
from auction_etl.services.normalization_workbench import (
    COMPARABLE_DECISIONS,
    WORK_TABLES,
    apply_workbook,
    list_comparable_candidates,
    list_queue,
    list_work_batches,
    preview_workbook,
    save_comparable_review,
)
from auction_etl.services.pressing_reference_admin import list_component_types
from auction_etl.services.pressing_reference_catalog import list_pressing_references
from auction_etl.services.reference_record_admin import (
    list_audit_events,
    list_bulk_batches,
    restore_reference_event,
)
from auction_etl.services.state_safe_completeness import (
    evaluate_listing,
    list_assigned_listings,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/library", tags=["library"])


class ReferenceRowBody(BaseModel):
    action: str = "UPSERT"
    component_code: str = Field(min_length=1, max_length=64)
    variant_key: str = ""
    variant_label: str | None = None
    expectation_state: str = Field(min_length=1, max_length=32)
    expected_quantity: int | None = None
    evidence_source: str | None = None
    confidence: float | None = None
    notes: str | None = None


class ReferencePreviewBody(BaseModel):
    rows: list[ReferenceRowBody] = Field(min_length=1)


class ReferenceApplyBody(ReferencePreviewBody):
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirmation_token: str = Field(min_length=8, max_length=512)
    confirmed_catalog: str = Field(min_length=1, max_length=128)
    scope_confirmed: bool = False


class ScoringRuleActiveBody(BaseModel):
    active: bool
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)


class MediaProfileRowBody(BaseModel):
    component_code: str = Field(min_length=1, max_length=64)
    enabled: bool = False
    field_group: str | None = None
    sort_order: int | None = None
    notes: str | None = None
    display_name: str | None = None
    persisted: bool | None = None


class MediaProfilePreviewBody(BaseModel):
    rows: list[MediaProfileRowBody] = Field(min_length=1)


class MediaProfileApplyBody(MediaProfilePreviewBody):
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirmation_token: str = Field(min_length=8, max_length=512)


class RecordRestoreBody(BaseModel):
    audit_event_id: int = Field(ge=1)
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirm: bool = False


class NormalizeWorkbookBody(BaseModel):
    work_type: str = Field(min_length=1, max_length=64)
    csv_text: str = Field(min_length=1, max_length=5_000_000)
    filename: str | None = Field(default=None, max_length=256)


class NormalizeWorkbookApplyBody(NormalizeWorkbookBody):
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirm: bool = False


class ObservationChangeBody(BaseModel):
    action: str = Field(min_length=1, max_length=32)
    marketplace: str = Field(min_length=1, max_length=64)
    listing_id: str = Field(min_length=1, max_length=128)
    component_code: str = Field(min_length=1, max_length=64)
    variant_key: str = ""
    variant_label: str | None = None
    observation_state: str | None = None
    observed_quantity: int | None = None
    normalized_condition: str | None = None
    source_condition_text: str | None = None
    evidence_source: str | None = None
    confidence: float | None = None
    evidence_url: str | None = None
    notes: str | None = None


class ObservationApplyBody(BaseModel):
    rows: list[ObservationChangeBody] = Field(min_length=1)
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirm: bool = False


class AttachmentRegisterBody(BaseModel):
    attachment_kind: str = Field(min_length=1, max_length=64)
    uri: str = Field(min_length=1, max_length=4000)
    sha256: str = Field(min_length=64, max_length=64)
    source_key: str | None = Field(default=None, max_length=128)
    mime_type: str | None = Field(default=None, max_length=128)
    captured_at: str | None = Field(default=None, max_length=64)
    page_reference: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=4000)
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirm: bool = False


class ComparableReviewBody(BaseModel):
    marketplace: str = Field(min_length=1, max_length=64)
    listing_id: str = Field(min_length=1, max_length=128)
    comparable_marketplace: str = Field(min_length=1, max_length=64)
    comparable_listing_id: str = Field(min_length=1, max_length=128)
    decision: str = Field(min_length=1, max_length=32)
    actor: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    confirm: bool = False


def _require_system_admin(account: AccountContext) -> None:
    if not account.is_system_admin:
        raise HTTPException(
            status_code=403,
            detail="Shared reference writes are system-admin only.",
        )


@router.get("/pressings")
def pressings(
    q: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_pressing_references(get_engine(), search=q, limit=limit)
    # Keep grid payload lean.
    slim = []
    for row in rows:
        slim.append(
            jsonable(
                {
                    "pressing_reference_id": row.get("pressing_reference_id"),
                    "artist": row.get("artist"),
                    "canonical_title": row.get("canonical_title"),
                    "catalog_number": row.get("catalog_number"),
                    "label": row.get("label"),
                    "release_year": row.get("release_year"),
                    "release_country": row.get("release_country"),
                    "release_format": row.get("release_format"),
                    "release_type": row.get("release_type"),
                    "matrices": row.get("matrices"),
                }
            )
        )
    return {"rows": slim, "total": len(slim)}


@router.get("/completeness/listings")
def completeness_listings(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=2000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_assigned_listings(
        get_engine(),
        search=q or None,
        account_id=str(account.account_id),
    )
    return {"rows": [jsonable(row) for row in rows[:limit]], "total": len(rows)}


@router.get("/completeness/evaluate")
def completeness_evaluate(
    marketplace: str = Query(..., min_length=1),
    listing_id: str = Query(..., min_length=1),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Evaluate one assigned listing against its pressing master (Streamlit parity)."""
    _ = account
    try:
        result = evaluate_listing(
            get_engine(),
            marketplace=marketplace,
            listing_id=listing_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result.to_dict())


@router.get("/completeness/history")
def completeness_history_overview(
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    coverage = snapshot_coverage(get_engine())
    return {"stats": jsonable(coverage)}


@router.get("/completeness/history/snapshots")
def completeness_snapshots(
    marketplace: str = Query(..., min_length=1),
    listing_id: str = Query(..., min_length=1),
    limit: int = Query(default=50, ge=1, le=500),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_snapshots(
        get_engine(),
        marketplace=marketplace,
        listing_id=listing_id,
        limit=limit,
    )
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.get("/completeness/history/timeline")
def completeness_timeline(
    marketplace: str = Query(..., min_length=1),
    listing_id: str = Query(..., min_length=1),
    limit: int = Query(default=200, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Chronological completeness change events for one listing."""
    rows = list_timeline(
        get_engine(),
        marketplace=marketplace,
        listing_id=listing_id,
        limit=limit,
    )
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.get("/pressing-contents/{pressing_id}")
def pressing_contents(
    pressing_id: int,
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    engine = get_engine()
    try:
        summary = load_pressing_reference_summary(engine, pressing_id)
        rows = load_pressing_reference_rows(engine, pressing_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "pressing_id": pressing_id,
        "summary": jsonable(summary),
        "rows": [jsonable(row) for row in rows],
    }


@router.post("/pressing-contents/{pressing_id}/preview")
def pressing_contents_preview(
    pressing_id: int,
    body: ReferencePreviewBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Preview master-reference UPSERT/DELETE mutations without writing."""
    _require_system_admin(account)
    try:
        preview = preview_reference_changes(
            get_engine(),
            pressing_id,
            [row.model_dump() for row in body.rows],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(preview.to_dict())


@router.post("/pressing-contents/{pressing_id}/apply")
def pressing_contents_apply(
    pressing_id: int,
    body: ReferenceApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Apply reviewed master-reference mutations for one exact pressing."""
    _require_system_admin(account)
    if not body.scope_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Exact-pressing scope must be confirmed.",
        )
    try:
        result = apply_reference_changes(
            get_engine(),
            pressing_id,
            [row.model_dump() for row in body.rows],
            actor=body.actor or account.display_name,
            reason=body.reason,
            confirmation_token=body.confirmation_token,
            confirmed_catalog=body.confirmed_catalog,
            scope_confirmed=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)


@router.get("/readiness")
def data_quality(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=2000),
    minimum_comparables: int = Query(default=3, ge=1, le=50),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_readiness(
        get_engine(),
        search=q or None,
        minimum_comparables=minimum_comparables,
        limit=limit,
    )
    stats = readiness_summary(rows)
    # Drop heavy nested objects for the grid.
    slim = []
    for row in rows:
        slim.append(
            jsonable(
                {
                    "marketplace": row.get("marketplace"),
                    "listing_id": row.get("listing_id"),
                    "title": row.get("title"),
                    "artist": row.get("artist"),
                    "catalog_number": row.get("catalog_number"),
                    "media_type": row.get("media_type"),
                    "pressing_id": row.get("pressing_id"),
                    "readiness_status": row.get("readiness_status"),
                    "normalization_ready": row.get("normalization_ready"),
                    "selected_price_usd": row.get("selected_price_usd"),
                    "match_basis": row.get("match_basis"),
                    "match_confidence": row.get("match_confidence"),
                    "blockers": row.get("blockers"),
                    "reference_status": row.get("reference_status"),
                }
            )
        )
    return {
        "rows": slim,
        "total": len(slim),
        "stats": stats,
    }


@router.get("/evidence/sources")
def evidence_sources(
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        sources = list_active_sources(get_engine())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    rows = [
        {
            "source_key": source.source_key,
            "display_name": source.display_name,
            "source_type": source.source_type,
            "label": source.label,
        }
        for source in sources
    ]
    return {"rows": rows, "total": len(rows)}


@router.get("/completeness/history/assignments")
def history_assignments(
    limit: int = Query(default=300, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_history_assignments(get_engine())
    return {"rows": [jsonable(row) for row in rows[:limit]], "total": len(rows)}


@router.get("/scoring-rules")
def scoring_rules(
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = list_rules(get_engine())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.patch("/scoring-rules/{rule_code}/active")
def scoring_rule_set_active(
    rule_code: str,
    body: ScoringRuleActiveBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Activate or deactivate one deterministic verdict rule (system-admin)."""
    _require_system_admin(account)
    try:
        row = set_rule_active(
            get_engine(),
            rule_code,
            body.active,
            actor=body.actor or account.display_name,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"row": jsonable(row)}


@router.get("/media-types")
def media_types(
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        values = list_media_types(get_engine())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rows": [{"media_type": value} for value in values], "total": len(values)}


@router.get("/media-profiles/{media_type}")
def media_profile(
    media_type: str,
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = load_profile_editor(get_engine(), media_type)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "media_type": media_type,
        "rows": [jsonable(row) for row in rows],
        "total": len(rows),
    }


@router.post("/media-profiles/{media_type}/preview")
def media_profile_preview(
    media_type: str,
    body: MediaProfilePreviewBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Preview media-profile mutations without writing."""
    _require_system_admin(account)
    try:
        preview = preview_profile_changes(
            get_engine(),
            media_type,
            [row.model_dump() for row in body.rows],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(preview.to_dict())


@router.post("/media-profiles/{media_type}/apply")
def media_profile_apply(
    media_type: str,
    body: MediaProfileApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Apply reviewed media-profile mutations (system-admin)."""
    _require_system_admin(account)
    try:
        result = apply_profile_changes(
            get_engine(),
            media_type,
            [row.model_dump() for row in body.rows],
            actor=body.actor or account.display_name,
            reason=body.reason,
            confirmation_token=body.confirmation_token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)


@router.get("/components")
def components(
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = list_component_types(get_engine())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.get("/cohorts")
def cohorts(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = list_cohorts(get_engine(), search=q or None)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    slim = [jsonable(row) for row in rows[:limit]]
    return {"rows": slim, "total": len(rows)}


@router.get("/cohorts/{pressing_id}/progress")
def cohort_progress_view(
    pressing_id: int,
    _account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Eleven-stage Guided workflow completion for one pressing cohort."""
    try:
        progress = cohort_progress(get_engine(), pressing_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return jsonable(progress)


@router.get("/cohorts/{pressing_id}/audit")
def cohort_audit_view(
    pressing_id: int,
    limit: int = Query(default=200, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Reference + normalization audit events for one pressing cohort."""
    try:
        audit = list_cohort_audit(get_engine(), pressing_id, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    def _slim(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        slim: list[dict[str, Any]] = []
        for row in events[:limit]:
            slim.append(
                {
                    "id": row.get("id"),
                    "entity_type": row.get("entity_type"),
                    "action": row.get("action"),
                    "actor": row.get("actor"),
                    "reason": row.get("reason"),
                    "batch_id": row.get("batch_id"),
                    "created_at": row.get("created_at"),
                }
            )
        return slim

    reference_events = _slim(list(audit.get("reference_events") or []))
    normalization_events = _slim(list(audit.get("normalization_events") or []))
    return {
        "reference_events": [jsonable(row) for row in reference_events],
        "normalization_events": [jsonable(row) for row in normalization_events],
        "total": len(reference_events) + len(normalization_events),
    }


@router.get("/cohorts/{pressing_id}/observations")
def cohort_observations(
    pressing_id: int,
    _account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Listing component observations for one exact pressing cohort."""
    try:
        cohort = load_cohort(get_engine(), pressing_id)
        rows = load_observation_rows(get_engine(), pressing_id)
        components = list_component_types(get_engine())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    listings = [
        {
            "marketplace": row.get("marketplace"),
            "listing_id": row.get("listing_id"),
            "title": row.get("title"),
        }
        for row in cohort.get("listings") or []
    ]
    return {
        "pressing_id": pressing_id,
        "rows": [jsonable(row) for row in rows],
        "listings": [jsonable(row) for row in listings],
        "component_codes": [
            str(row.get("code") or "")
            for row in components
            if row.get("code")
        ],
        "observation_states": list(OBSERVATION_STATES),
        "total": len(rows),
    }


@router.post("/cohorts/{pressing_id}/observations/apply")
def cohort_observations_apply(
    pressing_id: int,
    body: ObservationApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Apply UPSERT/DELETE listing observations for one cohort (system-admin)."""
    _require_system_admin(account)
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm the observation changes before applying.",
        )
    try:
        result = apply_observation_changes(
            get_engine(),
            pressing_id,
            [row.model_dump() for row in body.rows],
            actor=body.actor or account.display_name,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)


@router.get("/cohorts/{pressing_id}/attachments")
def cohort_attachments(
    pressing_id: int,
    _account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Active evidence attachment metadata for one pressing cohort."""
    try:
        rows = list_attachments(get_engine(), pressing_id)
        sources = list_evidence_sources(get_engine())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    slim = []
    for row in rows:
        slim.append(
            {
                "id": row.get("id"),
                "attachment_kind": row.get("attachment_kind"),
                "uri": row.get("uri"),
                "sha256": row.get("sha256"),
                "source_key": row.get("source_key"),
                "mime_type": row.get("mime_type"),
                "captured_at": row.get("captured_at"),
                "page_reference": row.get("page_reference"),
                "notes": row.get("notes"),
                "created_at": row.get("created_at"),
                "created_by": row.get("created_by"),
            }
        )
    return {
        "pressing_id": pressing_id,
        "rows": [jsonable(row) for row in slim],
        "source_keys": [
            str(row.get("source_key") or "")
            for row in sources
            if row.get("source_key")
        ],
        "attachment_kinds": list(ATTACHMENT_KINDS),
        "total": len(slim),
    }


@router.post("/cohorts/{pressing_id}/attachments")
def cohort_attachment_register(
    pressing_id: int,
    body: AttachmentRegisterBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Register URI + SHA-256 evidence metadata for one pressing (system-admin)."""
    _require_system_admin(account)
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm the attachment registration before applying.",
        )
    try:
        saved = save_attachment(
            get_engine(),
            pressing_id,
            source_key=body.source_key,
            attachment_kind=body.attachment_kind,
            uri=body.uri,
            sha256=body.sha256,
            mime_type=body.mime_type,
            captured_at=body.captured_at,
            page_reference=body.page_reference,
            notes=body.notes,
            actor=body.actor or account.display_name,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(saved)


@router.get("/cohorts/{pressing_id}/comparables")
def cohort_comparables(
    pressing_id: int,
    marketplace: str = Query(min_length=1),
    listing_id: str = Query(min_length=1),
    _account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Exact-pressing comparable candidates for one target listing in the cohort."""
    try:
        cohort = load_cohort(get_engine(), pressing_id)
        candidates = list_comparable_candidates(
            get_engine(),
            marketplace,
            listing_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    identities = {
        (str(row.get("marketplace")), str(row.get("listing_id")))
        for row in cohort.get("listings") or []
    }
    if (marketplace, listing_id) not in identities:
        raise HTTPException(
            status_code=400,
            detail="Target listing is not assigned to this pressing cohort.",
        )
    return {
        "pressing_id": pressing_id,
        "marketplace": marketplace,
        "listing_id": listing_id,
        "rows": [jsonable(row) for row in candidates],
        "decisions": list(COMPARABLE_DECISIONS),
        "total": len(candidates),
    }


@router.post("/cohorts/{pressing_id}/comparables/apply")
def cohort_comparables_apply(
    pressing_id: int,
    body: ComparableReviewBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save one comparable-review decision for listings in this cohort."""
    _require_system_admin(account)
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm the comparable decision before applying.",
        )
    decision = body.decision.strip().upper()
    if decision not in COMPARABLE_DECISIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported comparable decision: {body.decision}",
        )
    try:
        cohort = load_cohort(get_engine(), pressing_id)
        identities = {
            (str(row.get("marketplace")), str(row.get("listing_id")))
            for row in cohort.get("listings") or []
        }
        if (body.marketplace, body.listing_id) not in identities:
            raise ValueError("Target listing is not assigned to this pressing cohort.")
        saved = save_comparable_review(
            get_engine(),
            marketplace=body.marketplace,
            listing_id=body.listing_id,
            comparable_marketplace=body.comparable_marketplace,
            comparable_listing_id=body.comparable_listing_id,
            decision=decision,
            actor=body.actor or account.display_name,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(saved)


@router.get("/cohorts/{pressing_id}/workbook.csv")
def cohort_workbook_csv(
    pressing_id: int,
    work_type: str = Query(default="CONDITION"),
    _account: AccountContext = Depends(require_account),
) -> Response:
    """Download a CONDITION / ANALYSIS_FACTOR worksheet for one cohort."""
    normalized = work_type.strip().upper()
    if normalized not in WORK_TABLES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported work type: {work_type}",
        )
    try:
        payload = export_cohort_workbook(
            get_engine(),
            pressing_id,
            normalized,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    filename = f"pressing-{pressing_id}-{normalized.lower()}.csv"
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/normalize/queue")
def normalize_queue(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=2000),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = list_queue(get_engine(), search=q or None, limit=limit)
        batches = list_work_batches(get_engine(), limit=50)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "rows": [jsonable(row) for row in rows],
        "batches": [jsonable(row) for row in batches],
        "total": len(rows),
        "work_types": list(WORK_TABLES.keys()),
    }


@router.post("/normalize/preview")
def normalize_preview(
    body: NormalizeWorkbookBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Dry-run a CONDITION / ANALYSIS_FACTOR worksheet CSV."""
    _require_system_admin(account)
    work_type = body.work_type.strip().upper()
    if work_type not in WORK_TABLES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported work type: {work_type}",
        )
    try:
        preview = preview_workbook(
            get_engine(),
            work_type,
            body.csv_text.encode("utf-8"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(preview)


@router.post("/normalize/apply")
def normalize_apply(
    body: NormalizeWorkbookApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Apply a validated normalization worksheet (system-admin)."""
    _require_system_admin(account)
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm the preview before applying the batch.",
        )
    work_type = body.work_type.strip().upper()
    if work_type not in WORK_TABLES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported work type: {work_type}",
        )
    try:
        result = apply_workbook(
            get_engine(),
            work_type,
            body.csv_text.encode("utf-8"),
            actor=body.actor or account.display_name,
            reason=body.reason,
            filename=body.filename,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)


@router.get("/record-maintenance")
def record_maintenance(
    limit: int = Query(default=100, ge=1, le=500),
    _account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        batches = list_bulk_batches(get_engine(), limit=limit)
        events = list_audit_events(get_engine(), limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    # Keep after_state only for restorable pressing-component events.
    slim_events = []
    for row in events:
        entity = str(row.get("entity_type") or "")
        after_state = row.get("after_state")
        restorable = (
            entity == "PRESSING_COMPONENT_EXPECTATION" and after_state is not None
        )
        slim_events.append(
            jsonable(
                {
                    "id": row.get("id"),
                    "entity_type": row.get("entity_type"),
                    "action": row.get("action"),
                    "reason": row.get("reason"),
                    "actor": row.get("actor"),
                    "batch_id": row.get("batch_id"),
                    "created_at": row.get("created_at"),
                    "restorable": restorable,
                    "after_state": after_state if restorable else None,
                }
            )
        )
    return {
        "batches": [jsonable(row) for row in batches],
        "events": slim_events,
        "stats": {
            "bulk_batches": len(batches),
            "audit_events": len(events),
            "restorable_events": sum(1 for row in slim_events if row.get("restorable")),
        },
    }


@router.post("/record-maintenance/restore")
def record_maintenance_restore(
    body: RecordRestoreBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Restore a pressing-component reference audit after-state (system-admin)."""
    _require_system_admin(account)
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm the restore before applying it.",
        )
    try:
        result = restore_reference_event(
            get_engine(),
            body.audit_event_id,
            actor=body.actor or account.display_name,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)

