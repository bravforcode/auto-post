"""API and worker contract for social-video analysis.

The worker may return a richer payload, but the persisted result always keeps
the stable envelope below.  Evidence describes what was retrieved/observed;
it is not an assertion that a claim is true.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.video_analysis.policy import validate_analysis_options, validate_public_source_url

CONTRACT_VERSION = "1.0.0"
CONTRACT_TYPE = "social_video_analysis"

AnalysisMode = Literal["fast", "deep", "forensic"]
JobStatus = Literal[
    "queued",
    "running",
    "completed",
    "partial",
    "failed",
    "blocked_public_access",
    "requires_user_action",
]


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    kind: str = "derived"
    source: str = "retrieved_source"
    verification: Literal["observed", "provider_reported", "derived", "not_verified"] = "not_verified"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    text: str | None = None
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    artifact_ref: str | None = None
    artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")

    @model_validator(mode="after")
    def require_hash_for_artifact(self) -> "EvidenceItem":
        if self.artifact_ref and not self.artifact_sha256:
            raise ValueError(
                f"evidence '{self.id}' references artifact '{self.artifact_ref}' "
                "without a artifact_sha256"
            )
        return self


class TimelineEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    start_sec: float = Field(ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    kind: str = "derived"
    text: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class TranscriptSegment(BaseModel):
    model_config = ConfigDict(extra="allow")

    start_sec: float = Field(ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    text: str = ""
    speaker: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class TranscriptContract(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str = "not_found"
    language: str | None = None
    text: str = ""
    segments: list[TranscriptSegment] = Field(default_factory=list)
    speaker_segmentation: dict[str, Any] = Field(default_factory=dict)
    coverage: dict[str, Any] | None = None


class VisualFrame(BaseModel):
    model_config = ConfigDict(extra="allow")

    timestamp_sec: float = Field(ge=0.0)
    frame_index: int | None = Field(default=None, ge=1)
    ocr_text: str | None = None
    artifact_ref: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class VisualContract(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str = "not_found"
    frames: list[VisualFrame] = Field(default_factory=list)
    frame_sampling: dict[str, Any] | None = None
    coverage: dict[str, Any] | None = None
    scenes: list[Any] = Field(default_factory=list)
    detected_text: list[Any] = Field(default_factory=list)


class AnalysisSource(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str = Field(min_length=1)
    canonical_url: str | None = None
    platform: str | None = None
    access_mode: Literal["public_only"] = "public_only"
    retrieval_status: str = "retrieved"


class AnalysisJobMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    mode: AnalysisMode
    allow_cloud_media: bool = False
    allow_transcript_egress: bool = False
    save_media: bool = False
    worker_id: str | None = None


class AnalysisProvenance(BaseModel):
    model_config = ConfigDict(extra="allow")

    public_only: bool
    retrieved_at: datetime
    provider_calls: list[Any] = Field(default_factory=list)


_PII_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

_FIELD_EVIDENCE_REF_KEYS = {
    "evidence_ref",
    "evidence_id",
    "evidence_refs",
    "evidence_ids",
    "refs",
}


def _field_evidence_has_refs(entry: Any) -> bool:
    if isinstance(entry, str):
        return bool(entry.strip())
    if isinstance(entry, (list, tuple)):
        return any(_field_evidence_has_refs(item) for item in entry)
    if isinstance(entry, dict):
        return any(
            str(key).lower() in _FIELD_EVIDENCE_REF_KEYS and _field_evidence_has_refs(nested)
            for key, nested in entry.items()
        )
    return False


class VideoAnalysisContract(BaseModel):
    """The persisted envelope, distinct from the nested analysis summary."""

    model_config = ConfigDict(extra="allow")

    schema_version: Literal[CONTRACT_VERSION]
    contract_type: Literal[CONTRACT_TYPE]
    job: AnalysisJobMetadata
    source: AnalysisSource
    status: JobStatus
    coverage: dict[str, Any] = Field(default_factory=dict)
    analysis_result_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    input_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    complete_ocr_scan: bool | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    evidence_ledger: list[dict[str, Any]] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    transcript: TranscriptContract
    translated_transcript: dict[str, Any] | None = None
    visual_analysis: VisualContract
    analysis: AnalysisContract
    claims: list[Any] = Field(default_factory=list)
    fact_check: dict[str, Any] | None = None
    provenance: AnalysisProvenance
    limitations: list[str] = Field(default_factory=list)
    privacy: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    telemetry: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_evidence_references(self) -> "VideoAnalysisContract":
        evidence_ids = {item.id for item in self.evidence}
        references = _collect_evidence_refs(self.analysis)
        references.update(_collect_evidence_refs(self.transcript))
        references.update(_collect_evidence_refs(self.visual_analysis))
        references.update(_collect_evidence_refs(self.timeline))
        references.update(_collect_evidence_refs(self.claims))
        unresolved = sorted(ref for ref in references if ref not in evidence_ids)
        if unresolved:
            raise ValueError(
                "unresolved evidence reference(s): " + ", ".join(unresolved)
            )
        return self

    @model_validator(mode="after")
    def validate_claim_verification(self) -> "VideoAnalysisContract":
        for index, claim in enumerate(self.claims):
            if not isinstance(claim, dict):
                continue
            verified = (
                claim.get("verified") is True
                or claim.get("verification_status") == "verified"
            )
            if not verified:
                continue
            verified_by = claim.get("verified_by")
            has_source = isinstance(verified_by, list) and any(
                isinstance(entry, str) and entry.strip() for entry in verified_by
            )
            if not has_source:
                label = claim.get("id") or f"claims[{index}]"
                raise ValueError(
                    f"claim '{label}' is marked verified but verified_by is empty"
                )
        return self

    @model_validator(mode="after")
    def validate_field_evidence_refs(self) -> "VideoAnalysisContract":
        field_evidence = self.analysis.field_evidence
        if isinstance(field_evidence, dict):
            for field_name, entry in field_evidence.items():
                if not _field_evidence_has_refs(entry):
                    raise ValueError(
                        f"field_evidence['{field_name}'] has no evidence references"
                    )
        return self

    @model_validator(mode="after")
    def validate_presidio_claim(self) -> "VideoAnalysisContract":
        privacy = self.privacy if isinstance(self.privacy, dict) else {}
        if privacy.get("presidio_used") is True and privacy.get("presidio_invoked") is not True:
            raise ValueError(
                "privacy.presidio_used=true without privacy.presidio_invoked=true"
            )
        return self

    @model_validator(mode="after")
    def validate_no_raw_pii_after_redaction(self) -> "VideoAnalysisContract":
        privacy = self.privacy if isinstance(self.privacy, dict) else {}
        if privacy.get("presidio_invoked") is not True:
            return self
        texts: list[tuple[str, str]] = []
        if self.transcript.text:
            texts.append(("transcript.text", self.transcript.text))
        for segment in self.transcript.segments:
            if segment.text:
                texts.append(("transcript.segments[].text", segment.text))
        for item in self.evidence:
            if item.text:
                texts.append(("evidence[].text", item.text))
        for frame in self.visual_analysis.frames:
            if frame.ocr_text:
                texts.append(("visual_analysis.frames[].ocr_text", frame.ocr_text))
        for label, text in texts:
            match = _PII_EMAIL_PATTERN.search(text)
            if match:
                raise ValueError(
                    f"raw PII detected in {label} after privacy.presidio_invoked=true "
                    f"(email-like value found)"
                )
        return self


class AnalysisContract(BaseModel):
    model_config = ConfigDict(extra="allow")

    summary: str | None = None
    key_points: list[Any] = Field(default_factory=list)
    hook: str | None = None
    audience: list[Any] = Field(default_factory=list)
    emotional_tone: list[Any] = Field(default_factory=list)
    call_to_action: str | None = None
    editing_techniques: list[Any] = Field(default_factory=list)
    content_ideas: list[Any] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    field_evidence: dict[str, Any] = Field(default_factory=dict)


_EVIDENCE_REFERENCE_KEYS = {
    "evidence_ref",
    "evidence_id",
    "evidence_refs",
    "evidence_ids",
    "refs",
}


def _collect_evidence_refs(value: Any, *, in_field_evidence: bool = False) -> set[str]:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        references: set[str] = set()
        for key, nested in value.items():
            key_name = str(key).lower()
            is_reference_key = key_name in _EVIDENCE_REFERENCE_KEYS
            if in_field_evidence and (
                "evidence" in key_name or key_name.endswith(("refs", "ids"))
            ):
                is_reference_key = True
            if is_reference_key:
                references.update(_collect_reference_values(nested))
            elif key_name == "field_evidence":
                references.update(_collect_evidence_refs(nested, in_field_evidence=True))
            elif isinstance(nested, (dict, list, tuple, BaseModel)):
                references.update(
                    _collect_evidence_refs(nested, in_field_evidence=in_field_evidence)
                )
        return references
    if isinstance(value, (list, tuple)):
        references: set[str] = set()
        for nested in value:
            references.update(
                _collect_evidence_refs(nested, in_field_evidence=in_field_evidence)
            )
        return references
    return set()


def _collect_reference_values(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value} if value else set()
    if isinstance(value, (list, tuple, set)):
        return {
            item
            for nested in value
            for item in _collect_reference_values(nested)
        }
    if isinstance(value, dict):
        return {
            item
            for nested in value.values()
            for item in _collect_reference_values(nested)
        }
    return set()


class VideoAnalysisOptions(BaseModel):
    model_config = ConfigDict(extra="allow")

    transcribe: bool = True
    force_transcribe: bool = False
    analyze_visuals: bool = True
    translate_to: str = "th"
    check_claims: bool = True
    redact_pii: bool = True
    browser_fallback: bool = True
    ai_provider: Literal["auto", "agy_cli", "gemini", "openai", "local"] = "auto"
    gemini_mode: Literal["auto", "off", "required"] = "auto"
    gemini_thinking_level: Literal["low", "medium", "high"] = "high"
    allow_cloud_media: bool = False
    allow_transcript_egress: bool = False
    save_media: bool = False
    save_media_dir: str = ""
    video_quality: Literal["standard", "highest"] = "standard"
    visual_scan: Literal["adaptive", "sampled", "scene_change", "full_frame"] = "adaptive"
    frame_rate: int = Field(default=60, ge=1, le=60)
    scene_threshold: float = Field(default=0.3, ge=0.01, le=0.9)
    max_scan_frames: int = Field(default=3600, ge=1, le=3600)
    max_frames: int = Field(default=24, ge=1, le=24)
    max_chars: int = Field(default=60000, ge=1000, le=100000)
    adaptive_base_fps: float = Field(default=1.5, ge=0.25, le=5.0)
    adaptive_burst_fps: float = Field(default=6.0, ge=1.0, le=12.0)

    @model_validator(mode="after")
    def validate_policy(self) -> "VideoAnalysisOptions":
        validate_analysis_options(self)
        return self


class VideoAnalysisJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    url: str = Field(min_length=1, max_length=4096)
    mode: AnalysisMode = "deep"
    options: VideoAnalysisOptions = Field(default_factory=VideoAnalysisOptions)

    @field_validator("url")
    @classmethod
    def public_http_url(cls, value: str) -> str:
        return validate_public_source_url(value)


class VideoAnalysisJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    idempotency_key: str | None = None
    source_url: str
    mode: str
    status: str
    allow_cloud_media: bool
    allow_transcript_egress: bool = False
    save_media: bool
    options: dict[str, Any]
    result: dict[str, Any] | None
    error_message: str | None
    worker_id: str | None
    attempt_count: int
    cost_usd: float
    cleanup_status: str
    human_review_status: str
    analysis_review_status: str
    analysis_reviewed_by: str | None = None
    analysis_reviewed_at: datetime | None = None
    analysis_result_hash: str | None = None
    readiness: dict[str, Any] | None = None
    created_by: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    dispatch: dict[str, Any] | None = None


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _source(raw: dict[str, Any], url: str) -> dict[str, Any]:
    value = raw.get("source") if isinstance(raw.get("source"), dict) else {}
    return {
        **value,
        "url": value.get("url") or url,
        "access_mode": "public_only",
        "retrieval_status": value.get("retrieval_status") or "retrieved",
    }


def _normalise_coverage(
    payload: dict[str, Any],
    transcript_raw: dict[str, Any],
    visual_raw: dict[str, Any],
) -> dict[str, Any]:
    raw = payload.get("coverage")
    coverage = dict(raw) if isinstance(raw, dict) else {}
    transcript_coverage = transcript_raw.get("coverage")
    if isinstance(transcript_coverage, dict):
        coverage.setdefault("transcript", transcript_coverage)
    visual_coverage = visual_raw.get("coverage")
    if isinstance(visual_coverage, dict):
        coverage.setdefault("visual", visual_coverage)
    elif any(key in coverage for key in ("ocr", "vision", "frames")):
        coverage.setdefault("visual", {
            key: coverage[key]
            for key in ("frames", "ocr", "vision")
            if key in coverage
        })
    return coverage


def normalize_worker_result(
    raw: Any,
    *,
    job_id: str,
    source_url: str,
    mode: str,
    allow_cloud_media: bool,
    save_media: bool,
    allow_transcript_egress: bool = False,
    worker_id: str | None = None,
) -> dict[str, Any]:
    """Convert plugin/worker output into a stable, JSON-serialisable envelope."""
    is_worker_envelope = (
        isinstance(raw, dict)
        and raw.get("ok") is True
        and isinstance(raw.get("analysis"), dict)
    )
    payload = raw.get("analysis") if is_worker_envelope else raw
    if not isinstance(payload, dict):
        raise ValueError("worker returned no JSON analysis object")
    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), list) else []
    if not evidence and isinstance(payload.get("evidence_refs"), list):
        evidence = payload["evidence_refs"]
    evidence_items: list[dict[str, Any]] = []
    for index, item in enumerate(evidence):
        if isinstance(item, str):
            evidence_items.append({
                "id": f"evidence.{index + 1}",
                "kind": "derived",
                "source": "worker_output",
                "verification": "not_verified",
                "confidence": 0.0,
                "text": item[:1200],
                "start_sec": None,
                "end_sec": None,
                "artifact_ref": None,
            })
            continue
        if isinstance(item, dict):
            evidence_items.append({
                "id": str(item.get("id") or f"evidence.{index + 1}"),
                "kind": str(item.get("kind") or item.get("type") or "derived"),
                "source": str(item.get("source") or "worker_output"),
                "verification": str(item.get("verification") or "not_verified"),
                "confidence": max(0.0, min(1.0, float(item.get("confidence") or 0.0))),
                "text": item.get("text"),
                "start_sec": _float(item.get("start_sec", item.get("start"))),
                "end_sec": _float(item.get("end_sec", item.get("end"))),
                "artifact_ref": item.get("artifact_ref"),
                "artifact_sha256": item.get("artifact_sha256") or item.get("sha256"),
                "frame_pts_ms": item.get("frame_pts_ms", item.get("pts_ms")),
                "frame_index": item.get("frame_index", item.get("index")),
                "text_track_ids": list(item.get("text_track_ids") or []),
            })
    transcript_raw = payload.get("transcript") if isinstance(payload.get("transcript"), dict) else {}
    transcript_segments: list[dict[str, Any]] = []
    for index, segment in enumerate(transcript_raw.get("segments") or []):
        if not isinstance(segment, dict):
            continue
        transcript_segments.append({
            "start_sec": _float(segment.get("start_sec", segment.get("start"))) or 0.0,
            "end_sec": _float(segment.get("end_sec", segment.get("end"))),
            "text": str(segment.get("text") or ""),
            "speaker": segment.get("speaker"),
            "evidence_ids": list(segment.get("evidence_ids") or ([segment["evidence_ref"]] if segment.get("evidence_ref") else [])),
            "audio_sha256": segment.get("audio_sha256"),
        })
    visual_raw = payload.get("visual_analysis") if isinstance(payload.get("visual_analysis"), dict) else {}
    coverage = _normalise_coverage(payload, transcript_raw, visual_raw)
    visual_frames: list[dict[str, Any]] = []
    for index, frame in enumerate(visual_raw.get("frames") or []):
        if not isinstance(frame, dict):
            continue
        visual_frames.append({
            "timestamp_sec": _float(frame.get("timestamp_sec", frame.get("start"))) or 0.0,
            "frame_index": frame.get("frame_index", frame.get("index", index + 1)),
            "ocr_text": frame.get("ocr_text"),
            "ocr_status": frame.get("ocr_status"),
            "ocr_engine": frame.get("ocr_engine"),
            "ocr_confidence": frame.get("ocr_confidence", frame.get("confidence")),
            "ocr_observations": list(frame.get("ocr_observations") or []),
            "pts_ms": frame.get("pts_ms"),
            "sha256": frame.get("sha256"),
            "artifact_sha256": frame.get("artifact_sha256") or frame.get("sha256"),
            "artifact_ref": frame.get("artifact_ref"),
            "text_track_ids": list(frame.get("text_track_ids") or []),
            "redaction": frame.get("redaction"),
            "evidence_ids": list(frame.get("evidence_ids") or ([frame["evidence_ref"]] if frame.get("evidence_ref") else [])),
        })
    analysis = payload.get("analysis") if isinstance(payload.get("analysis"), dict) else {}
    fact_check = payload.get("fact_check") if isinstance(payload.get("fact_check"), dict) else {}
    claims = payload.get("claims")
    if not isinstance(claims, list):
        claims = fact_check.get("claims") if isinstance(fact_check.get("claims"), list) else []
    provenance_raw = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
    provenance = dict(provenance_raw)
    # The control plane owns the consent/public-access snapshot. Worker output
    # may contribute provenance details, but it cannot broaden consent or turn
    # a private/unknown access path into a public-only claim.
    provenance["public_only"] = True
    provenance["retrieved_at"] = provenance.get("retrieved_at") or payload.get("fetched_at") or _now_iso()
    provider_calls = provenance.get("provider_calls")
    provenance["provider_calls"] = list(provider_calls) if isinstance(provider_calls, list) else []
    provenance["consent"] = {
        "allow_cloud_media": allow_cloud_media,
        "allow_transcript_egress": allow_transcript_egress,
        "save_media": save_media,
    }
    result = {
        "schema_version": CONTRACT_VERSION,
        "contract_type": CONTRACT_TYPE,
        "job": {
            "id": job_id,
            "mode": mode,
            "allow_cloud_media": allow_cloud_media,
            "allow_transcript_egress": allow_transcript_egress,
            "save_media": save_media,
            "worker_id": worker_id,
        },
        "source": _source(payload, source_url),
        "status": str(payload["status"] if "status" in payload else "completed"),
        "coverage": coverage,
        "analysis_result_hash": payload.get("analysis_result_hash"),
        "input_sha256": payload.get("input_sha256"),
        "complete_ocr_scan": payload.get("complete_ocr_scan"),
        "metadata": payload.get("metadata") or {},
        "caption": payload.get("caption"),
        "media": payload.get("media"),
        "providers": payload.get("providers") or {},
        "evidence": evidence_items,
        "evidence_sources": payload.get("evidence_sources") or payload.get("evidence") or [],
        "timeline": payload.get("timeline") or payload.get("timeline_summary") or [],
        "transcript": {
            "status": str(transcript_raw.get("status") or "not_found"),
            "language": transcript_raw.get("language") or transcript_raw.get("detected_language"),
            "text": str(transcript_raw.get("text") or ""),
            "segments": transcript_segments,
            "speaker_segmentation": transcript_raw.get("speaker_segmentation") or {},
            "coverage": transcript_raw.get("coverage"),
            "provider": transcript_raw.get("source"),
            "model": transcript_raw.get("model"),
            "engine": transcript_raw.get("engine"),
            "fallback_chain": list(transcript_raw.get("fallback_chain") or []),
            "audio_sha256": transcript_raw.get("audio_sha256"),
            "telemetry": transcript_raw.get("telemetry") or {},
        },
        "translated_transcript": payload.get("translated_transcript"),
        "visual_analysis": {
            "status": str(visual_raw.get("status") or "not_found"),
            "frames": visual_frames,
            "frame_sampling": visual_raw.get("frame_sampling"),
            "coverage": visual_raw.get("coverage") or coverage.get("visual"),
            "scenes": visual_raw.get("scenes") or [],
            "detected_text": visual_raw.get("detected_text") or [],
            "people": visual_raw.get("people") or [],
            "products": visual_raw.get("products") or [],
            "editing_techniques": visual_raw.get("editing_techniques") or [],
            "text_tracks": visual_raw.get("text_tracks") or [],
            "evidence_ledger": visual_raw.get("evidence_ledger") or [],
            "vision_sampling": visual_raw.get("vision_sampling") or {},
            "privacy": visual_raw.get("privacy") or {},
        },
        "analysis": analysis,
        "claims": claims,
        "fact_check": payload.get("fact_check") if isinstance(payload.get("fact_check"), dict) else None,
        "evidence_ledger": payload.get("evidence_ledger") if isinstance(payload.get("evidence_ledger"), list) else [],
        "usage": payload.get("usage") if isinstance(payload.get("usage"), dict) else {},
        "telemetry": payload.get("telemetry") if isinstance(payload.get("telemetry"), dict) else {},
        "provenance": provenance,
        "limitations": list(payload.get("limitations") or []),
        "privacy": payload.get("privacy") or {},
    }
    # Preserve explicit worker status. Unknown values are unsafe to promote
    # to completed, while an omitted status remains backward-compatible.
    if result["status"] not in {
        "queued",
        "running",
        "completed",
        "partial",
        "failed",
        "blocked_public_access",
        "requires_user_action",
    }:
        result["status"] = "partial"
    references = _collect_evidence_refs({
        "analysis": result["analysis"],
        "transcript": result["transcript"],
        "visual_analysis": result["visual_analysis"],
        "timeline": result["timeline"],
        "claims": result["claims"],
    })
    evidence_ids = {str(item.get("id")) for item in evidence_items if item.get("id")}
    for reference in sorted(references - evidence_ids):
        evidence_items.append({
            "id": reference,
            "kind": "derived",
            "source": "worker_output_reference",
            "verification": "not_verified",
            "confidence": 0.0,
            "text": None,
            "start_sec": None,
            "end_sec": None,
            "artifact_ref": None,
        })
    result["evidence"] = evidence_items
    VideoAnalysisContract.model_validate(result)
    return result


def validate_video_analysis_contract(value: Any) -> VideoAnalysisContract:
    """Validate the complete persisted envelope before downstream use."""
    return VideoAnalysisContract.model_validate(value)
