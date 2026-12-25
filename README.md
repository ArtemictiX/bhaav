# BHAAV (भाव) — Structural Quote & Estimate Auditor

> **Track:** Resolution 03 · Save More Money (Sarvam AI Year-End Hackathon, Dec 25–30, 2026)  
> **One-liner:** *Don't track ₹20 chai — stop losing ₹15,000 on one opaque Indian quote or kaccha estimate.*

## Why BHAAV?
Indians rarely lose serious money forgetting to log small daily spends — they lose **₹5,000–₹1,00,000+** in single moments of information asymmetry: car garage job cards, Bengaluru/metro move-out deposit deductions, and *kaccha* painting/contractor estimates.

BHAAV **never guesses fake "fair market prices"** and **never lets an LLM do arithmetic**. Instead, it:
1. Checks photo legibility synchronously with **`clef`** before waiting on OCR.
2. Extracts line items with **`Sarvam Vision` (`Extract`)** into a side-by-side **editable ledger** with an explicit **`"Could not read this line"`** state.
3. Audits row math, subtotals, GST rates, duplicates, and double-GST in **deterministic Python `Decimal` code** — plus an **India Consumer & Billing Rule Pack** (GSTIN presence, ASC optional add-ons, Sec. 108 Transfer of Property Act move-out wear & tear, Consumer Protection Act 2019 itemized-bill rights).
4. Runs a **single batched `Sarvam Prism` call** (shared state billed once, with `105B` fallback + explicit abstention) to flag vague lump sums, overlaps, and rows that **cannot be judged fairly without spec**.
5. Generates **polite Hindi/English diagnostic questions** (`Sarvam 105B`), **copy-ready WhatsApp replies** (English / Hindi / Hinglish), an **Estimate vs. Final Bill diff**, and a **row-locked Spoken Pushback Rehearsal** (`Saaras v4` + `Sarvam Prism` turn steering + `Sarvam 105B Conversations` + `Bulbul v4 Flash`).

## Architecture
```text
Photo / PDF Upload
   │
   ├─► clef (POST /v2/systemone, visual pre-flight: legible / cropped / style)
   ├─► Sarvam Vision Extract (structured JSON -> side-by-side editable ledger + unreadable row)
   ├─► Deterministic Math Engine + India Rule Pack (zero LLM arithmetic; statutory notes)
   ├─► Sarvam Prism (1 batched call -> amber/red flags + grey abstention; 105B fallback adapter)
   ├─► Sarvam 105B (<=3 polite Hindi/English questions) + Copy-Ready WhatsApp Replies
   └─► Stage 2 Rehearsal (locked to 1 flagged row):
         User speaks (Saaras v4) ─► Prism turn meters (Anchor / Politeness / Spec)
                                 ─► 105B Conversations ─► Native-script check ─► Bulbul v4 Flash
```

## Sarvam Products Used (5 Official Products)
| Official Product | Model(s) | Load-Bearing Role | Source File |
| :--- | :--- | :--- | :--- |
| **Document AI** | `sarvam-vision` (`Extract`, `basic`/`advanced`) | Structured extraction of line items, taxes, totals & terms | [extract.py](backend/app/sarvam/extract.py) |
| **Sarvam Prism** *(incl. visual `clef`)* | `clef`, `sarvam-prism` (`POST /v2/systemone`) | Photo pre-flight, batched structural/omission audit, abstention gate & rehearsal turn steering | [preflight.py](backend/app/sarvam/preflight.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Sarvam 105B** | `sarvam-105b`, `sarvam-105b-conversations` | Polite diagnostic questions (`reasoning_effort="none"`), Prism fallback adapter & vendor persona | [questions.py](backend/app/sarvam/questions.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Saaras** | `saaras:v4` (`codemix`, keyterm prompting) | Push-to-talk spoken rehearsal turns (≤30s REST) | [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Bulbul** | `bulbul:v4-flash` (`bulbul:v3` fallback) | Expressive Indian vendor voice replies with native-script guard & preprocessing | [rehearse.py](backend/app/sarvam/rehearse.py) |

## Quick Start (Windows PowerShell — uses `uv` and `npm.cmd`)

### 1. Backend
```powershell
cd backend
copy .env.example .env    # Add your Indus SARVAM_API_KEY and set BHAAV_MODE=live for real API calls
uv sync
uv run pytest -v
uv run uvicorn app.main:app --port 8000
```
*(Runs out-of-the-box in `BHAAV_MODE=fixture` with 3 preloaded synthetic Indian samples — Garage Job Card, Bengaluru Move-Out Deposit, and Home Painting Estimate — plus Estimate vs. Final Bill compare.)*

### 2. Per-Product Live Smoke Test (once `backend/.env` has your key)
```powershell
cd backend
uv run python scripts/smoke_test.py --layer all
```

### 3. Frontend
```powershell
cd frontend
npm.cmd install
npm.cmd run build
npm.cmd run dev
```
Open **`http://localhost:5173`**.

## Privacy, Security & Disclaimers
- **API Keys:** Stored only in gitignored `backend/.env`; never shipped to the browser or committed.
- **Uploads and retention** — Redact identifying details before uploading. Live mode sends documents, relevant text and rehearsal audio to Sarvam for processing; note that Sarvam's Document AI API documentation reports an **8-day default retention window** (`retention_seconds: 691200`) for processed jobs. The web framework may temporarily spool uploads to disk. BHAAV itself writes only verified bundled demo preflight and extraction results to its local disk cache. Review any legacy cache before deployment.
- **Live limits** — Per IP per server process, uploads and transcriptions share a daily quota (default 10), guarded by a server-wide daily live request cap (`MAX_DAILY_LIVE_REQUESTS`, default 200) and optional `TRUSTED_PROXY_IPS` for safe `X-Forwarded-For` handling behind reverse proxies. Counters reset on restart.
- **Informational Only:** BHAAV does not provide legal, tax, or financial advice, and never guesses fair market prices.
