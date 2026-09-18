# Video-analysis benchmark corpus

This directory is the contract and collection protocol for the local gold
corpus. Raw clips are intentionally not checked in: collect only public or
explicitly consented media, keep the files outside the repository, and record
their SHA-256 values in a private manifest.

Build a stratified set rather than choosing a model from one easy clip:

- Thai, Chinese, and English speech and on-screen text.
- Clean audio, music/noise, accents, overlapping speech, and no-speech clips.
- Static captions, scrolling captions, numeric prices/dates, scene cuts, and
  text that disappears between samples.
- Portrait and landscape video, low resolution, motion blur, and compression.
- PII-containing clips kept in a restricted split for redaction tests only.

Each entry should have a human-checked transcript with segment timestamps,
OCR text with frame/timestamp references, critical tokens, and a media hash.
Run every candidate model on the same entry set with the same sampling and
privacy policy. The selector requires complete corpus coverage; a model with
one excellent clip and missing failures cannot win.

The checked-in `manifest.smoke.json` is a tiny redacted text-only smoke set for
testing the evaluator. It is not a production accuracy claim or a 100%
accuracy guarantee, and must not be used as a production model-selection
corpus. Copy the example manifest, add local paths
and human annotations, then run:

```powershell
python evaluation/video_analysis_benchmark.py `
  --manifest evaluation/video_analysis_benchmark_manifest.json `
  --predictions evaluation/predictions.json `
  --output evaluation/benchmark-result.json
```

The `--require-exact` gate accepts either the manifest's top-level
`"human_annotated": true` or `"metadata": {"human_annotated": true}`. It
fails closed when neither location contains the literal `true`. Keep the
value `false` until a human has actually reviewed the complete corpus. After
that review, run the exact-match check with:

```powershell
python evaluation/video_analysis_benchmark.py `
  --manifest evaluation/video_analysis_benchmark.json `
  --predictions evaluation/predictions.json `
  --require-exact
```

The result reports transcript CER, OCR recall, critical-token recall,
provenance completeness, latency, coverage, and the selected model. When no
complete measured corpus exists, `selected_model` remains `null`.

For local runtime checks, keep a separate manifest per stage when comparing
models (for example, an ASR manifest and an OCR manifest). A single mixed
manifest is useful for end-to-end coverage, but it should not select an ASR
model when OCR entries are missing or vice versa. Privacy fixtures belong in a
restricted split and should record expected entity types, detection boxes,
source/output hashes, and whether the redacted artifact actually changed;
the generic evaluator does not treat an empty detector result as a pass.
