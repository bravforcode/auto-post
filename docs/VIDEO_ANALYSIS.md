# Video-analysis reliability baseline

The control plane queues public-only jobs in Celery and the separate local
worker owns media retrieval and model execution. Job submissions accept an
`Idempotency-Key`; reusing the same key with a different request is rejected.
Transient worker timeouts, connection failures, heartbeat loss, and HTTP 408,
425, 429, or 5xx responses are retried with bounded exponential backoff. Auth,
configuration, and ordinary client errors are not retried automatically.

## Control-plane contract and publish gate

The API is the durable control plane; the heavy worker is an authenticated,
separate process. `POST /api/v1/video-analysis/jobs` snapshots the consent and
analysis options into the job. `allow_cloud_media` defaults to `false`, and
`allow_transcript_egress` is an independent explicit opt-in. A transcript may
only leave the local worker when that consent is true and PII redaction is
enabled. Production and staging require a JWT, an HTTPS worker URL, and a
worker token (normally loaded from `VIDEO_ANALYSIS_WORKER_TOKEN_FILE`).

Source URLs are public-only: the control plane rejects credentials, local
names, literal non-global IPs, and—immediately before forwarding a job—the
current DNS answer for any non-literal hostname when it resolves to a
non-global address. This is a preflight defense, not a complete egress
boundary. The external worker must repeat the IP check at connect time, reject
redirects to a newly resolved private/non-global address, and run with an
egress firewall that permits only the intended public HTTP(S) retrieval path.
Release evidence must include those worker-side checks; a control-plane-only
DNS lookup is not sufficient protection against rebinding.

`GET /api/v1/video-analysis/jobs` returns safe summaries; the selected-job
endpoint and timeline endpoint apply role-aware redaction. The persisted
contract must resolve every evidence reference and retain stage-specific
coverage. Draft creation is not a publish path: the social API and Celery task
both re-check result hash, readiness, cleanup, analysis review, and editorial
approval before dispatch.

Operational checks are intentionally non-mutating:

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --json
.\venv\Scripts\python.exe scripts\validate_contract.py
Invoke-WebRequest http://127.0.0.1:8000/readyz
Invoke-WebRequest http://127.0.0.1:8000/metrics
```

`/readyz` reports database, broker, and analysis-worker dependency state using
safe categories only. `/metrics` exposes low-cardinality queue depth, stage
latency, timeout, coverage, cleanup, unmetered-usage, and blocked-publish
signals; it must not be used as a content or billing proof.

Social provider dispatches use a durable outbox attempt with a stable
entity/provider idempotency key. A running attempt has a 15-minute lease and
Celery beat reconciles expired leases every five minutes. Provider external IDs
are unique within each provider. A provider receipt
with a later failure is `partial`; a replay skips stored external IDs. A run
with no receipt becomes `manual_required`, never a fabricated success.

The worker keeps ASR, PaddleOCR, and privacy subprocesses persistent inside an
MCP session. Each stage reports status, error code, elapsed time, and heartbeat
loss separately. A successful result is not inferred from worker configuration:
PaddleOCR and model readiness are confirmed by a real frame request.

The default visual mode is now bounded `full_frame`: FFmpeg decodes every frame
at the requested output rate up to `max_scan_frames` (3,600 by default), and
the result sets `complete_frame_scan` false when a cap or source-rate mismatch
prevents proof of complete coverage. agy routes `standard` analysis to
`gemini-3.8-flash-medium` and `detailed` analysis to
`gemini-3.8-flash-high`, unless `SOCIAL_VIDEO_AGY_MODEL` is explicitly set.
This selects a CLI model; it does not prove which Google account or billing
plan is active.

When the agy CLI must reuse the selected local Gemini account, set
`SOCIAL_VIDEO_AGY_GEMINI_DIR` to that CLI profile (on this Windows host,
`C:\Users\menum\.gemini`) and restart the MCP/plugin process. The local
account selection can be inspected without printing OAuth values, but billing
attribution remains outside the evidence returned by agy.

Full-frame decode is separate from OCR scheduling: PaddleOCR runs at 3 fps by
default in full-frame mode to keep the Windows CPU worker bounded, while every
decoded frame still receives a SHA-256 artifact record. Set
`SOCIAL_VIDEO_FULL_FRAME_OCR_EVERY_FRAME=1` for strict per-frame OCR; the
rate-limited path caps OCR at 48 frames by default and the result reports
extracted-frame and OCR-frame counts separately. Strict mode removes the OCR
cap, uses native source-frame decoding when FFprobe proves the source count,
automatically selects the bounded PaddleOCR `mobile` profile, and sets
`complete_full_frame_ocr=true` only when every frame has an `available` or
`empty` OCR response with no skipped/failed frame. The result also includes
`ocr_model_profile`, `ocr_frames_attempted`, `ocr_frames_completed`, and
`ocr_frames_failed`. Set `SOCIAL_VIDEO_PADDLEOCR_PROFILE=server` for an
accuracy-first comparison run.

The validated Windows runtime uses faster-whisper with a persistent CPU worker,
PaddleOCR `th`/`ch`/`en` routing, and Presidio plus Thai custom recognizers.
PaddleOCR's MKL-DNN/PIR path is disabled by default because the installed
PaddlePaddle 3.x Windows runtime can fail at inference in that path; the worker
keeps heartbeats during the model cold start and the Node client permits up to
five minutes before timing out. The privacy worker uses a persistent Presidio
pattern engine with a lightweight blank spaCy pipeline for deterministic
email/phone/Thai-ID recognition rather than loading the large English NER
model. Its first Python/Presidio import can still be slow on Windows, so the
privacy client permits a bounded 180-second cold start and reuses the worker
afterward. `privacy.presidio_invoked` is the runtime proof that Presidio's
analyzer actually ran; `privacy.presidio_available` only proves that the engine
initialized. A positive OpenCV face/plate detection still requires a representative
test image; an empty detection list is never treated as proof that a frame has
no PII.

For agy, the same privacy provenance is copied into the redacted evidence
`manifest.json` without retaining entity values. The CLI prompt permits a
Presidio-used claim only when `manifest.privacy.presidio_invoked` is true.

Speaker diarization uses `pyannote/speaker-diarization-community-1` when
`pyannote.audio` and a Hugging Face token are configured. The adapter prefers
exclusive diarization output and maps transcript segments by maximum temporal
overlap. `SOCIAL_VIDEO_DIARIZATION_DEVICE` and optional speaker-count bounds
are forwarded to pyannote. No token means `not_configured`, not a guessed
speaker label.

The native fallback is configured separately from pip. On Windows, set
`SOCIAL_VIDEO_WHISPER_CPP_COMMAND` to `whisper-cli.exe` and
`SOCIAL_VIDEO_WHISPER_CPP_MODEL` to a verified GGML model. The tested local
installation used `whisper.cpp` 1.9.2 with multilingual `ggml-base.bin` (SHA-1
`465707469ff3a37a2b9b8d8f89f2f99de7299dac`); the official
[model catalogue](https://github.com/ggml-org/whisper.cpp/blob/master/models/README.md)
is the source of model filenames and checksums. Restart the MCP process after
changing user-level environment variables.

## Runtime validation snapshot

The Windows CPU fixture run used public OpenCV/CCPD images and a controlled
speech WAV kept outside the repository. It verified:

- faster-whisper persistent ASR: available, timestamped segments, exact text
  on the controlled English fixture;
- whisper.cpp fallback: available, exact text, and `whisper-cli` JSON offsets
  normalized into seconds;
- PaddleOCR 3.7: Thai and Chinese fixtures exact at the checked tokens; the
  English fixture was honest about one `50` → `5O` character error;
- OpenCV privacy redaction: face detection on the face fixture and plate
  detection on both CCPD plate fixtures after multi-scale cascade probing;
  every redacted output had a different SHA-256 from its source.

This is a smoke/compatibility validation, not a production accuracy claim.
The corpus protocol still requires more languages, noise, motion blur, scene
cuts, negatives, and human-checked ground truth before selecting a production
model.

## Benchmark before model choice

Copy `evaluation/video_analysis_benchmark_manifest.example.json`, add a local
gold corpus, and keep private media outside the repository. A runner should
write predictions in this shape:

```json
{
  "predictions": [
    {
      "entry_id": "thai_subtitle_001",
      "model": "ppocr-th-v1",
      "transcript": "...",
      "ocr": "...",
      "critical_tokens": ["ราคา"],
      "latency_ms": 1234,
      "media_sha256": "...",
      "audio_sha256": "...",
      "frames": [{"artifact_sha256": "..."}],
      "evidence_ledger": [{"id": "..."}]
    }
  ]
}
```

Score measured candidates with:

```powershell
python evaluation/video_analysis_benchmark.py `
  --manifest evaluation/video_analysis_benchmark_manifest.json `
  --predictions evaluation/predictions.json `
  --output evaluation/benchmark-result.json
```

The utility reports CER, OCR recall, critical-token recall, provenance
completeness, latency, coverage, and a transparent composite score. It only
selects a model when that model has measured predictions for every manifest
entry; otherwise it returns `selected_model: null`. It does not claim a winner
from marketing metrics or from installed-package presence. See
`evaluation/benchmark_corpus/README.md` for the collection protocol and the
redacted evaluator smoke set.

## Deferred scaling

Temporal workflow orchestration and GPU worker autoscaling are intentionally
deferred until the correctness gates above are green and the corpus has real
latency/error measurements. The current Celery queue, bounded retry policy,
worker heartbeat, idempotency key, and telemetry provide the smaller baseline
needed to make that later migration measurable.

## Research-backed component choices

The implementation follows the official repositories and documentation for
[faster-whisper](https://github.com/SYSTRAN/faster-whisper),
[whisper.cpp](https://github.com/ggml-org/whisper.cpp),
[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR),
[OpenCV](https://github.com/opencv/opencv),
[Microsoft Presidio](https://github.com/microsoft/presidio), and
[PySceneDetect](https://github.com/Breakthrough/PySceneDetect). These sources
establish available capabilities and APIs; accuracy, latency, and model choice
remain local benchmark questions.

For the deferred production layers, the research shortlist is
[Celery task retry/ack semantics](https://docs.celeryq.dev/en/stable/userguide/tasks.html),
[Temporal's Python SDK](https://github.com/temporalio/sdk-python),
[OpenTelemetry Python](https://github.com/open-telemetry/opentelemetry-python),
[RapidOCR ONNX Runtime](https://github.com/RapidAI/RapidOCR),
[ByteTrack](https://github.com/FoundationVision/ByteTrack), and
[Qwen3-VL](https://github.com/QwenLM/Qwen3-VL). They are candidates, not
automatic upgrades: introduce them only after benchmark and privacy gates
show that the additional runtime is justified.
