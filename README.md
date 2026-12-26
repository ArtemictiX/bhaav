# BHAAV (भाव) — Structural Quote & Estimate Auditor

> **Track:** Resolution 03 — Save More Money (Sarvam AI Year-End Hackathon, Dec 25–30, 2026)  
> **Summary:** Audit Indian garage job cards, contractor *kaccha* estimates, and move-out deposit deductions in seconds — deterministic Python `Decimal` math, India GST/consumer checks, zoomed line-proof crops, 10 Indian languages, and spoken pushback rehearsal.

## What BHAAV Solves

[Try the synthetic garage estimate](https://bhaav-staging.vercel.app/?sample=garage#review). The four charges add up to ₹15,600. The printed subtotal is ₹16,000. Open **Items** to check the original lines, then **Reply** to ask the garage about the ₹400 discrepancy. Only record savings if the vendor confirms a reduction.

The hosted demo uses synthetic samples and manual entry. Live document extraction, translation and speech require a separately configured backend.

**Core trust contract:**
- **Code does 100% of the arithmetic** (Python `Decimal`, never an LLM). Every discrepancy is labeled as an arithmetic mismatch — never inflated into "predicted savings".
- **Unreadable rows stay explicit.** If a line cannot be read reliably, totals remain **inconclusive** until the user fixes it beside the zoomed line excerpt.
- **No invented fair-market prices.** BHAAV checks structure, arithmetic, statutory rules, and Estimate-vs-Final Bill diffs, then drafts polite questions and WhatsApp replies.

## Architecture

```mermaid
flowchart LR
    U[Bill Photo / PDF] --> C["1. clef (Visual Pre-Flight)\nlegible · cropped · style"]
    C --> E["2. Sarvam Vision Extract\nJSON rows + tight bbox_norm"]
    E --> M["3. Deterministic Engine (Python Decimal)\nMath + India GST/Consumer Rules + Diff"]
    E --> P["4. Sarvam Prism (1 Batched Call)\nVague / Overlap / Abstain Gate"]
    M --> Q["5. Sarvam 105B (reasoning_effort=none)\nPolite Questions + Rupee Guard"]
    P --> Q
    M --> W["Copy-Ready WhatsApp Composer\nEN / HI / Hinglish + Mayura v1 (10 Indic langs)"]
    M --> V["Spoken Verdict & Rehearsal\nSaaras v4 STT + Prism Meters + Bulbul v4 Flash"]
```

## Sarvam AI Products Used (6 Official Products)

| Official Product | Model(s) | Load-Bearing Role | Source |
| :--- | :--- | :--- | :--- |
| **Document AI** | `sarvam-vision-v1` (`Extract`, `basic`/`advanced`) | Structured extraction of line items, taxes, totals, terms & per-row `bbox_norm` coordinates | [extract.py](backend/app/sarvam/extract.py) |
| **Sarvam Prism** *(incl. visual `clef`)* | `clef`, `sarvam-prism` (`POST /v2/systemone`) | Synchronous photo legibility gate, batched structural/omission audit, abstention gate & rehearsal turn steering | [preflight.py](backend/app/sarvam/preflight.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Sarvam 105B** | `sarvam-105b`, `sarvam-105b-conversations` | Polite diagnostic questions (`reasoning_effort="none"`, deterministic rupee-grounding check), Prism fallback & vendor roleplay | [questions.py](backend/app/sarvam/questions.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Mayura / Sarvam Translate** | `mayura:v1` (`formal`, `fully-native`) | Translates verified verdicts and WhatsApp drafts across 10 Indian languages with multiset rupee preservation | [translate.py](backend/app/sarvam/translate.py) |
| **Bulbul** | `bulbul:v4-flash` (`bulbul:v3` fallback) | Expressive Indian spoken verdicts & vendor rehearsal voice with native-script validation | [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Saaras** | `saaras:v4` (`codemix`, keyterm prompting) | Push-to-talk rehearsal transcription (≤ 2 MiB / ≤ 30s) with user transcript confirmation before send | [rehearse.py](backend/app/sarvam/rehearse.py) |

## 10 Indian Languages (+ English) Supported

BHAAV supports **10 Indian languages** (`hi-IN`, `bn-IN`, `ta-IN`, `te-IN`, `mr-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN`, `od-IN`) plus `en-IN` across Spoken Verdicts (`Bulbul v4 Flash` with SDK-verified speakers per language), WhatsApp Draft translation (`Mayura v1`), and 10-script Indic numeral normalization (`०-९`, `০-৯`, `૦-૯`, `੦-੯`, `୦-୯`, `௦-௯`, `౦-౯`, `೦-೯`, `൦-൯`).

> **Verification honesty note:** Live end-to-end audio synthesis has been verified on **Hindi (`hi-IN`)** and **Odia (`od-IN`)** so far; the remaining 8 Indic voices are wired with SDK-verified speakers and offline-tested, pending a dedicated live retest after our SOV rupee-multiset fix.

## Live Smoke Verification (Synthetic Fixtures)

All 6 Sarvam products have been exercised live against synthetic fixtures (real redacted bill benchmark `A–I` is initialized under [backend/BENCHMARK.md](backend/BENCHMARK.md) and awaiting reviewed inputs):

| Layer | Model | Observed Live Result | Latency |
| :--- | :--- | :--- | ---: |
| Visual Pre-Flight | `clef` | `is_quote=0.935`, `legible=0.984`, `printed=0.962`, `totals_visible=0.983` (`1,526` input tokens) | `682 ms` |
| Document Extraction | `sarvam-vision-v1` (`Extract`) | `4/4` synthetic garage rows, amounts & tight `bbox_norm` matched; `₹16,000` vs `₹15,600` (`₹400`) caught | `6,766 ms` |
| Structural Audit | `sarvam-prism` | Calibrated choice probabilities (`324` input tokens, `0` output tokens) | `247 ms` |
| Diagnostic Questions | `sarvam-105b` (`reasoning_effort="none"`) | Valid JSON, `0` wasted reasoning tokens (`96` total tokens) | `428 ms` |
| Speech-to-Text | `saaras:v4` (`codemix`) | `hi-IN` (`prob=1.0`), Hinglish keyterms transcribed accurately | `295 ms` |
| Text-to-Speech | `bulbul:v4-flash` | `hi-IN` (`71 KB` MP3) & `od-IN` (`62 KB` MP3, `ashis_or_customer`), zero `v3` fallback | `558–940 ms` |
| Translation | `mayura:v1` (`formal`, `fully-native`) | Exact rupee preservation (`₹18,880`, `₹400`) & native Odia script verified live | `661–1,411 ms` |
| Stage 2 Rehearsal | `Prism` + `105B` + `Bulbul v4` | Live EN & HI 2-turn loops (`live_meters=True`, `v4_audio=True`, `v3_fallback=False`) | Live OK |

### What We Caught & Fixed During Live Testing
- **`doc_ai.extract` `400 MODEL_INVALID`:** Passing `model="sarvam-vision"` fails; omitting `model` uses the valid default `sarvam-vision-v1`.
- **Table-wide `region_norm` vs row `bbox_norm`:** Live Extract returns coarse table-wide `region_norm` on `rate`/`amount` alongside tight row `bbox_norm` on `description`/`quantity`. Prioritizing `bbox_norm` keeps row proof crops locked onto each line.
- **Live `sarvam-prism` entropy `confidence` vs `probabilities[top]`:** Preferring calibrated class probabilities prevents vague rows from degrading to `"Uncertain 11%"`.
- **`mayura:v1` `modern-colloquial` vs `formal` + SOV order:** `modern-colloquial` left finance words (`bill`, `error`) in Latin script; switching to `formal` + `fully-native` with multiset (`Counter`) rupee matching and all 10 native rupee words handles SOV clause reordering cleanly.
- **`saaras:v4` live mishearing (`"Misc"` → `"misdoori"`):** Added editable multiline transcript confirmation in `RehearsalPanel` before sending turns.

## Quick Start (Windows PowerShell — `uv` & `npm.cmd`)

### 1. Backend
```powershell
cd backend
copy .env.example .env    # Optional: add SARVAM_API_KEY and set BHAAV_MODE=live for real API calls
uv sync --locked
uv run pytest -q
uv run python -m scripts.privacy_preflight
uv run python -m scripts.benchmark demo
uv run uvicorn app.main:app --port 8000
```
Runs out-of-the-box in **`BHAAV_MODE=fixture`** (`₹0` spend) with 3 synthetic samples (Garage Job Card, Move-Out Deposit Settlement, Home Painting *Kaccha* Estimate) plus Estimate-vs-Final Bill comparison.

### 2. Per-Product Live Smoke Test (requires `SARVAM_API_KEY` + `BHAAV_MODE=live` in `backend/.env`)
```powershell
cd backend
uv run python scripts/smoke_test.py --layer all
```

### 3. Frontend
```powershell
cd frontend
npm.cmd ci
npm.cmd run lint
npm.cmd run build
npm.cmd run dev
```
Open **`http://localhost:5173`**.

## Staging, Deployment & Benchmarking
- **Split-origin staging & rollout runbook:** See [STAGING.md](STAGING.md), [render.yaml](render.yaml) (fixture-first blueprint with `MAX_DAILY_PROVIDER_CALLS=0` and `/api/ready`), and [frontend/vercel.json](frontend/vercel.json) (enforces explicit HTTPS `VITE_API_BASE_URL` via [check-deploy.mjs](frontend/scripts/check-deploy.mjs)).
- **Offline privacy & real-bill benchmark harness:** See [backend/BENCHMARK.md](backend/BENCHMARK.md) and [backend/scripts/sanitize_png.py](backend/scripts/sanitize_png.py).

## Privacy, Spending Controls & Disclaimers
- **API keys & uploads:** Keys live only in gitignored `backend/.env` and never reach the browser. Redact personal identifiers before uploading; BHAAV does not persist user uploads to a database or disk cache. Note that Sarvam Document AI documentation reports an **8-day default retention window** (`retention_seconds: 691200`) for live jobs.
- **Spending & abuse guardrails:** Per-IP upload caps, per-IP concurrency limit (`2`), per-operation daily quotas (`extract`, `llm`, `tts`, `stt`, `translate`), server-wide `MAX_DAILY_LIVE_REQUESTS` & `MAX_DAILY_PROVIDER_CALLS`, `max_retries=0` on SDK calls, and explicit request deadlines. Process counters reset on restart — keep hosted deployments in `BHAAV_MODE=fixture` with `MAX_DAILY_PROVIDER_CALLS=0` until durable spend controls and a separate live budget are approved.
- **Informational only:** BHAAV does not provide legal, tax, or financial advice, and never predicts fair-market prices.
