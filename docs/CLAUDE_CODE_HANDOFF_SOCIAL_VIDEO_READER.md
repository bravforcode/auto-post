# Claude Code Handoff: Social Video Reader

วันที่จัดทำ: 2026-09-16, Asia/Bangkok

เอกสารนี้ใช้ส่งต่อให้ Claude Code รับช่วงพัฒนาระบบวิเคราะห์ social video
โดยเฉพาะ TikTok public ให้ต่อจากสถานะจริงในเครื่องนี้

## กฎบังคับ

- รับเฉพาะ URL สาธารณะหรือไฟล์ที่ผู้ใช้มีสิทธิ์และส่งมาเอง
- ห้าม CAPTCHA bypass, anti-bot/stealth evasion, cookie theft/import,
  access-control bypass หรือ private-post access
- ห้ามอ้างว่าเห็น/ได้ยินสิ่งที่ไม่มี evidence
- field ที่ไม่ใช่ source literal ต้องมี evidence_refs และ classification
- verified ใช้เฉพาะเมื่อมี external verifier และ verified_by
- Presidio ใช้จริงเฉพาะผลที่มี privacy.presidio_invoked=true
- ห้าม secret, token, cookie หรือ raw PII ใน log/evidence/Git
- 100% หมายถึง exact match กับ human-annotated corpus เท่านั้น

## อ่านก่อนแก้

1. C:\AGENTS.md
2. C:\auto-post\.wolf\OPENWOLF.md
3. C:\auto-post\.wolf\anatomy.md
4. C:\auto-post\.wolf\cerebrum.md
5. C:\auto-post\.wolf\memory.md
6. C:\Users\menum\plugins\social-video-reader\README.md
7. C:\auto-post\docs\VIDEO_ANALYSIS.md
8. C:\auto-post\requirements-video-analysis.txt
9. C:\auto-post\contracts\social_video_analysis.schema.json

ก่อนแก้:

~~~powershell
node C:\Users\menum\.config\opencode\scripts\claims.mjs board
~~~

ถ้ามี active claim ของ session อื่น ให้หยุดและไม่ bypass board

## Path ทั้งหมดที่เกี่ยวข้อง

### Canonical plugin source: แก้ที่นี่

- C:\Users\menum\plugins\social-video-reader
- C:\Users\menum\plugins\social-video-reader\scripts\social_video_reader.mjs
- C:\Users\menum\plugins\social-video-reader\scripts\ocr_worker.py
- C:\Users\menum\plugins\social-video-reader\scripts\privacy_worker.py
- C:\Users\menum\plugins\social-video-reader\scripts\diarize.py
- C:\Users\menum\plugins\social-video-reader\scripts\modules\asr_client.mjs
- C:\Users\menum\plugins\social-video-reader\scripts\modules\privacy_client.mjs
- C:\Users\menum\plugins\social-video-reader\README.md
- C:\Users\menum\plugins\social-video-reader\.mcp.json
- C:\Users\menum\plugins\social-video-reader\.codex-plugin\plugin.json
- C:\Users\menum\plugins\social-video-reader\tests\social_video_reader.test.mjs

### Active MCP cache: ตรวจ hash เท่านั้น

- C:\Users\menum\.codex\plugins\cache\personal\social-video-reader\0.3.1+codex.20260914190000

### Staging

- C:\social-video-reader-on-demand
- C:\social-video-reader-on-demand\scripts\social_video_reader.mjs
- C:\social-video-reader-on-demand\tests\social_video_reader.test.mjs

### Auto-Post integration

- C:\auto-post\backend\video_analysis
- C:\auto-post\backend\video_analysis\schemas.py
- C:\auto-post\backend\tasks\video_analysis_tasks.py
- C:\auto-post\backend\api\video_analysis.py
- C:\auto-post\contracts\social_video_analysis.schema.json
- C:\auto-post\docs\VIDEO_ANALYSIS.md
- C:\auto-post\evaluation\video_analysis_benchmark.py
- C:\auto-post\evaluation\video_analysis_benchmark_manifest.example.json
- C:\auto-post\evaluation\benchmark_corpus\manifest.smoke.json
- C:\auto-post\evaluation\benchmark_corpus\README.md
- C:\auto-post\tests\test_video_analysis_benchmark.py

worktree มี user changes/untracked files จำนวนมาก ห้ามใช้
git reset --hard, git checkout --, recursive delete หรือ revert งานที่ไม่เกี่ยวข้อง

## MCP tools และ request

ใช้ read_social_url สำหรับ full pipeline, read_media_file สำหรับ local media,
summarize_social_url สำหรับ content fields, translate_social_url สำหรับ
translation, social_video_capabilities สำหรับ readiness และ
social_video_provider_probe สำหรับ text-only connectivity

~~~json
{
  "url": "https://www.tiktok.com/@santeluca/video/7681401583359331616",
  "ai_provider": "agy_cli",
  "transcribe": true,
  "force_transcribe": true,
  "analyze_visuals": true,
  "visual_scan": "full_frame",
  "analysis_depth": "detailed",
  "translate_to": "th",
  "check_claims": true,
  "redact_pii": true,
  "browser_fallback": true,
  "allow_cloud_media": false
}
~~~

full_frame คือ decode/OCR ทุกเฟรมเมื่อ strict flag เปิด ไม่ใช่ VLM ทุกเฟรม

## Pipeline ที่ติดตั้งแล้ว

URL validation -> public retrieval -> duration/placeholder check -> FFmpeg ->
persistent Faster-Whisper -> whisper.cpp fallback -> adaptive/native frame scan
-> PaddleOCR Thai/Chinese/English -> temporal text tracking -> Presidio +
OpenCV face/plate redaction -> evidence ledger/hash -> low-confidence/keyframe
VLM -> observed/derived/inferred/verified claims -> structured partial result

## Configuration

### Whisper fallback

~~~powershell
$env:SOCIAL_VIDEO_WHISPER_CPP_COMMAND = 'C:\tools\whisper.cpp\Release\whisper-cli.exe'
$env:SOCIAL_VIDEO_WHISPER_CPP_MODEL = 'C:\tools\whisper.cpp\models\ggml-base.bin'
~~~

### Strict full-frame PaddleOCR

~~~powershell
$env:SOCIAL_VIDEO_FULL_FRAME_OCR_EVERY_FRAME = "1"
$env:SOCIAL_VIDEO_PADDLEOCR_PROFILE = "mobile"
$env:SOCIAL_VIDEO_OCR_TIMEOUT_MS = "600000"
$env:SOCIAL_VIDEO_OCR_HEARTBEAT_TIMEOUT_MS = "180000"
~~~

mobile ใช้ลด Windows memory pressure; server ใช้หลัง benchmark/GPU
mixed-language ต้องแยก/เทียบ th, ch, en

### Presidio

หลักอยู่ที่:

- C:\Users\menum\plugins\social-video-reader\scripts\privacy_worker.py
- C:\Users\menum\plugins\social-video-reader\scripts\modules\privacy_client.mjs

available เป็น readiness เท่านั้น; invoked=true เป็น proof
ห้ามใส่ entity value ดิบใน manifest

### Hugging Face/diarization

ไฟล์ C:\Users\menum\plugins\social-video-reader\scripts\diarize.py
ใช้ pyannote/speaker-diarization-community-1 และอ่าน
PYANNOTE_AUTH_TOKEN, HF_TOKEN หรือ HUGGINGFACE_TOKEN

ผู้ใช้สร้าง Read token ที่ https://huggingface.co/settings/tokens และ
ยอมรับ model conditions เอง แล้วตรวจ:

~~~powershell
python C:\Users\menum\plugins\social-video-reader\scripts\diarize.py --check
~~~

ผ่านจริงต้อง exit 0 และผลวิเคราะห์ต้องมี
transcript.speaker_segmentation.status=available พร้อม start/end/speaker

### Gemini/agy

~~~powershell
$env:SOCIAL_VIDEO_AI_PROVIDER = "agy_cli"
$env:SOCIAL_VIDEO_ANALYSIS_DEPTH = "detailed"
$env:SOCIAL_VIDEO_VISUAL_SCAN = "full_frame"
$env:SOCIAL_VIDEO_AGY_GEMINI_DIR = "C:\Users\menum\.gemini"
~~~

standard routes ไป gemini-3.8-flash-medium; detailed ไป
gemini-3.8-flash-high แต่ agy ไม่พิสูจน์ billing/subscription
รับเฉพาะ evidence.json, transcript.txt และ redacted keyframes
timeout/empty ต้องรายงาน fallback ไม่ใช่ success

## Evidence ของ target จริง

Target:

- https://www.tiktok.com/@santeluca/video/7681401583359331616

Directory:

- C:\auto-post\artifacts\social-video-reader\evidence\evidence-1789551639459-032f785b48494bc1
- manifest.json: 24 redacted keyframes
- evidence.json: full result/every-frame metrics
- transcript.txt: transcript export

ผลจริง:

- 27.066667 seconds; native frames 812/812 at 30 fps
- OCR attempted/completed 812/812; failed/skipped 0/0
- complete_frame_scan=true; complete_full_frame_ocr=true
- OCR text frames 790; empty frames 22; temporal tracks 166
- Faster-Whisper available: 6 timestamped English segments
- Presidio invoked/used=true/true; detected entities=0
- OpenCV face/plate redaction available
- raw media/audio ใน agy package=false/false
- claims 4, externally verified 0
- agy high timeout 600 seconds; medium direct result empty partial
- analysis provider=extractive fallback; diarization unavailable เพราะไม่มี HF token

Hashes:

~~~text
media_sha256=806fabfbdd4ba823558308cb297e54bd83b6099cc181cde8a1fd59ce15cfcc06
audio_sha256=56c051a028f60b4a5a5cfb0db2013fab99abe6871aff86c02a59134c380eeacf
manifest_sha256=D7EB5B0003AFB86E7905DC5D80979173325EA2BA173670DD1AED30F9A4B60D10
~~~

## Transcript ที่ตรวจได้

~~~text
[00:00.30–00:05.58] She says she only dates rich guys, so I showed her my Bakugan collection during our first date.
[00:05.58–00:08.74] And she was so impressed she walked away and never came back.
[00:09.58–00:11.58] Wish I had someone to play together with oh.
[00:12.18–00:16.54] Well, this one right here can fetch over 6k man [ท้ายไม่แน่ชัด].
[00:17.26–00:20.62] Handcrafted by my guy from [Chenhai ไม่แน่ชัด]. It doesn't get any better than this man.
[00:21.50–00:26.50] You met me at a very Chinese time in my life. Get yours at [domain/link phrase ไม่แน่ชัด].
~~~

อย่าแก้คำที่ไม่แน่ชัดจากบริบทหรือเดา domain

## Content classification

- observed: transcript, Bakugan collection, source claims over 6k/handcrafted
- derived: CTA ช่วงท้ายให้ซื้อสินค้าและอ้าง link in bio
- inferred: hook rich guys/Bakugan; audience comedy/collectibles/product novelty
- emotion: เสียดสีได้เพียง inference ไม่ใช่ observed
- unavailable: valid Gemini semantics, provider Thai translation, speaker labels,
  exact cut/beat-sync/edit list จากทุกเฟรม
- verified: ไม่มี; fact check เป็น source-consistency-only

## Exact benchmark

ไฟล์ evaluator:

- C:\auto-post\evaluation\video_analysis_benchmark.py
- C:\auto-post\tests\test_video_analysis_benchmark.py
- C:\auto-post\evaluation\video_analysis_benchmark_manifest.example.json
- C:\auto-post\evaluation\benchmark_corpus\README.md

manifest ต้องเป็น human-annotated จริง และมี human_annotated=true ที่ top-level
หรือ metadata.human_annotated=true:

~~~powershell
python C:\auto-post\evaluation\video_analysis_benchmark.py --manifest C:\auto-post\evaluation\video_analysis_benchmark.json --predictions C:\auto-post\evaluation\predictions.json --require-exact --output C:\auto-post\evaluation\benchmark-result-exact.json
~~~

บังคับ complete corpus, transcript accuracy 1.0, normalized full-string OCR
equality 1.0, critical-token recall 1.0 และ provenance completeness 1.0
ถ้าไม่มี annotation จะ fail closed; smoke corpus ไม่ใช่ production benchmark

ตรวจล่าสุด: benchmark tests 23 passed, py_compile ผ่าน, diff check ผ่าน,
final code-quality review APPROVE

## TikTok access

ระบบไม่ทำ automated login, CAPTCHA bypass, stealth, cookie export/import
หรือ private post access

ใช้ทางการ:

- Display API/Login Kit สำหรับ user-authorized OAuth
- Research API เฉพาะผู้มีคุณสมบัติตามเกณฑ์
- oEmbed สำหรับ public metadata/embed
- private media ของเจ้าของบัญชี: export ผ่าน official UI แล้วส่ง local path
  เข้า read_media_file

References:

- https://developers.tiktok.com/docs/en/display-api-get-started
- https://developers.tiktok.com/docs/en/research-api-get-started
- https://developers.tiktok.com/docs/en/embed-videos
- https://github.com/yt-dlp/yt-dlp

## Verification commands

~~~powershell
Set-Location C:\auto-post
python -m pytest -q tests\test_video_analysis_benchmark.py
python -m py_compile evaluation\video_analysis_benchmark.py
git diff --check -- evaluation\video_analysis_benchmark.py tests\test_video_analysis_benchmark.py evaluation\video_analysis_benchmark_manifest.example.json evaluation\benchmark_corpus\README.md
node --check C:\Users\menum\plugins\social-video-reader\scripts\social_video_reader.mjs
node --test C:\Users\menum\plugins\social-video-reader\tests\social_video_reader.test.mjs
node --check C:\social-video-reader-on-demand\scripts\social_video_reader.mjs
node --test C:\social-video-reader-on-demand\tests\social_video_reader.test.mjs
python -m py_compile C:\Users\menum\plugins\social-video-reader\scripts\ocr_worker.py
python -m py_compile C:\Users\menum\plugins\social-video-reader\scripts\privacy_worker.py
python -m py_compile C:\Users\menum\plugins\social-video-reader\scripts\diarize.py
~~~

pip check ของ global environment ยังมี invalid distributions/conflicts เดิม
ควรใช้ venv ก่อน production

## Backlog ให้ทำต่อ

P0: แก้ agy timeout/stdout/parser, compact redacted evidence, bounded retry,
medium fallback, malformed/empty/timeout fixtures และ valid status=available

P0: ตั้ง HF token โดยผู้ใช้, รัน local diarization fixture, ทดสอบ overlapping
speakers/no-speech และยืนยัน speaker segments จริง

P1: สร้าง stratified human corpus Thai/Chinese/English, numeric, scrolling,
blur, cuts, low resolution และ restricted PII; benchmark mobile/server

P1: เพิ่ม schema rejection สำหรับ raw PII, non-hashed evidence,
presidio_used=true โดยไม่มี invocation, field ไม่มี refs และ verified claim
ที่ verified_by ว่าง

P2: ค่อยเพิ่ม Temporal/GPU pool/distributed queue/autoscaling หลัง correctness,
idempotency, deterministic manifest, retry safety, redaction และ cleanup ผ่าน

## Definition of done

- canonical/cache/staging hash ตรงกัน
- public-only/no-bypass tests ผ่าน
- Whisper heartbeat/fallback และ PaddleOCR benchmark ผ่าน
- Presidio invocation proof อยู่ใน manifest
- diarization actual output หรือ not_configured ที่ถูกต้อง
- Gemini valid หรือ failure taxonomy ถูกต้อง
- OCR coverage แยกจาก OCR correctness
- exact benchmark ใช้ human corpus
- ไม่มี secret/PII/raw media หลุด
- รายงาน absolute paths, exit codes, provider evidence, hashes และ limitations

## Start

~~~powershell
Set-Location C:\auto-post
Get-Content C:\auto-post\docs\CLAUDE_CODE_HANDOFF_SOCIAL_VIDEO_READER.md
node C:\Users\menum\.config\opencode\scripts\claims.mjs board
git status --short
~~~

ทำงานเป็น stage เล็ก ๆ ไม่ล้างงานเดิม และห้ามรายงาน perfect/complete
ถ้า evidence ยัง partial
