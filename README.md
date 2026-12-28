# BHAAV (भाव) — Structural Quote & Estimate Auditor

> **Track:** Resolution 03 — Save More Money (Sarvam AI Year-End Hackathon, Dec 25–30, 2026)  
> BHAAV checks Indian estimates, settlements and bills in rupees. Trace a discrepancy to its source row, correct the figures, prepare a reply and compare the revised bill.

## Would you question a ₹2,000 bill if the estimate was also ₹2,000?

[Open the electrician example](https://bhaav-staging.vercel.app/). Materials dropped from ₹1,000 to ₹700 and a ₹300 visit fee appeared. Tap **Ask about ₹300** to practise asking when the fee was agreed. The total changed by ₹0. The fee needs clarification before anyone can claim savings.

[Try the synthetic garage estimate](https://bhaav-staging.vercel.app/?sample=garage#review). Four charges add up to ₹15,600. The printed subtotal is ₹16,000. The ₹400 gap is a question for the garage. Only record savings if the vendor confirms a reduction.

**Try a correction in the garage example.** Choose **Show at counter** and pick a language. The question uses three figures from the checked bill. **Copy question** leaves out the line descriptions and sends nothing. Expand **Check 4 lines**, tap **Misc consumables** and inspect the source. To simulate a revised estimate, change that line from ₹2,400 to ₹2,800. Return to **Review** and the subtotal question disappears. The counter view uses local phrasing in ten Indian languages, English and Hinglish. It requires a single clear subtotal discrepancy.

**Listen in your language.** Open the unchanged garage example, choose a language and press **Listen**. Check that ₹18,880 is the total and ₹400 is the discrepancy. Each link opens a recorded Bulbul verdict. The [transcripts and speaker settings](backend/fixtures/samples/synthetic_garage/verdicts/manifest.json) let reviewers check the wording.

[Hindi](backend/fixtures/samples/synthetic_garage/verdicts/hi-IN.mp3), [Bengali](backend/fixtures/samples/synthetic_garage/verdicts/bn-IN.mp3), [Tamil](backend/fixtures/samples/synthetic_garage/verdicts/ta-IN.mp3), [Telugu](backend/fixtures/samples/synthetic_garage/verdicts/te-IN.mp3), [Marathi](backend/fixtures/samples/synthetic_garage/verdicts/mr-IN.mp3), [Gujarati](backend/fixtures/samples/synthetic_garage/verdicts/gu-IN.mp3), [Kannada](backend/fixtures/samples/synthetic_garage/verdicts/kn-IN.mp3), [Malayalam](backend/fixtures/samples/synthetic_garage/verdicts/ml-IN.mp3), [Punjabi](backend/fixtures/samples/synthetic_garage/verdicts/pa-IN.mp3), [Odia](backend/fixtures/samples/synthetic_garage/verdicts/od-IN.mp3).

**[Cowork connector](COWORK.md).** Direct MCP calls verified the comparison and all three read-only tools. Native connector approval is pending. No session inside Cowork has been verified.

**Hosted access.** The [backend status](https://bhaav-api-m2f3.onrender.com/api/health) reports the current mode. Six synthetic examples and recorded garage verdicts work without a personal key. The public live pilot has spending limits. Use only redacted documents you have permission to share. Uploads and custom edits can go to Sarvam. Dedicated voice-agent sessions and voice cloning are off on the public host.

### Universal Bill Coverage (6 Synthetic Samples + 13 Sectors + General Fallback)

Open **Try a sample** to inspect six synthetic INR ledgers across everyday and high-stakes Indian bills (`garage`, `landlord`, `contractor`, `hospital`, `import`, `export`). For manual entry, select **Bill type** (`Auto` or any of **13 sectors** — garage, landlord, contractor, hospital, import, export, electrician, electronics, home service, pharmacy, lab, caterer, retail — plus a **general** fallback for any other Indian INR bill). In **Compare bills**, try **Try the electrician example** to see how an unchanged `₹2,000` total can still hide a `₹300` materials drop offset by a new `₹300` visit fee on line 3.

| Sample Bill | What to verify |
| --- | --- |
| Garage | Four charges sum to `₹15,600` against a printed `₹16,000` subtotal (`₹400` discrepancy) + GST without visible GSTIN. |
| Deposit Settlement | Move-out painting & cleaning deductions + duplicate geyser servicing rows + GST check. |
| Contractor Painting | *Kaccha* painting estimate with row arithmetic mismatch + explicit unreadable row handling. |
| Hospital | `₹1,06,500` in charges less a `₹25,000` advance leaves `₹81,500` due. Check which room and supply charges fall outside the package. |
| Import | Five storage days at `₹4,500` give `₹22,500`. The bill lists `₹18,000`. Ask about free days and request a separate duty receipt. |
| Export | The rows add to `₹2,15,000` against a printed `₹2,18,000` subtotal. The letter of credit fee counts as a charge, not a discount. |

These checks use deterministic rules on the entered ledger. A question about scope does not establish overbilling. Enter only INR amounts and use a printed taxable amount to verify a tax calculation. BHAAV cannot assess clinical necessity, insurance coverage, foreign exchange or customs liability. Remove medical information, names, policy numbers, shipment identifiers and QR codes before sharing a document. Inside **Before work starts**, **Check against my budget** (`POST /api/budget-preview`) runs deterministic server-side what-if totals with optional **reserve protection** (keep a safety buffer untouched) without ever sending your budget target or reserve to Sarvam AI or into the vendor message, and disables optional-charge cuts on clinical, landlord, or discounted bills. On **Items**, **Dictate line items** (`POST /api/dictate-items`) uses **Sarvam Dictate** (`client.dictate.transcribe` in live mode; deterministic spoken-text parsing in demo mode) to draft rows for explicit user confirmation. On **Reply**, a sector-sorted **Calm Replies** drawer covers 7 common Indian billing pushbacks in English, Hindi, and Hinglish, and **Outcomes** tracks vendor-confirmed adjustments locally with proof-basis labels and formula-safe CSV export. Live OCR accuracy on real photographed bills (`A–I`) is tracked separately in [backend/BENCHMARK.md](backend/BENCHMARK.md).

### Try a call rehearsal

Open the garage sample and choose **Play demo call** on Review. The assistant checks a ₹400 gap between the printed subtotal and the item sum. Choose **Play the vendor** to state the corrected subtotal, hear or read it back, then confirm it. Try the import example for a higher calculated charge, or the hospital example to request package exclusions in writing.

This English and Hindi simulation uses [ledger checks](backend/app/sarvam/voice_agent.py). The electrician, garage, hospital, import and export examples use recorded Bulbul v4 Flash dialogue. For custom calls, **Play with Bulbul** opts into live synthesis of the scripted lines and amounts. If audio is unavailable, follow the transcript. No phone call is placed. The WhatsApp draft asks for written verification. A practice note lasts until reload and never changes confirmed savings. In live mode, explicitly recording a vendor reply sends audio to Saaras for transcription. Review the text before submitting.

In the separate **Practice** conversation, live Prism can flag escalation risk, whether a quoted amount matches the selected line and whether the previous simulated vendor reply promised written evidence. These signals are advisory. Only the ledger determines the amounts used in the demo call.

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

## Sarvam integration evidence

| Product | Implemented path | Fixture behavior | Live evidence | Submitted | Credited |
|---|---|---|---|---|---|
| Document AI | Extract | Bundled ledgers | Eight paired cropped tables + 12-doc synthetic Indian GST pilot + 12 masked real retail/kaccha tables (`basic`) | ? | ? |
| Prism | Visual checks and row decisions | Saved decisions or abstention | Synthetic checks | ? | ? |
| 105B | Questions and rehearsal | Templates | Synthetic rehearsal | ? | ? |
| Mayura | Verdict translation | Recorded sample or fallback | Nine translated languages | ? | ? |
| Bulbul | Verdict speech | Exact garage recordings | Ten Indian languages and English | ? | ? |
| Saaras | Transcription | Manual entry | Hindi and mixed speech sample | ? | ? |
| Voice Agents | Sahaayak | Practice questions | Local EN, HI and Hinglish pilot | ? | ? |
| Dictate | Line entry | Text parser | Audio pending | ? | ? |
| Cowork | [MCP](COWORK.md) | Read-only tools | Hosted discovery and all three tool calls verified over HTTP, Cowork session unverified | ? | ? |
| Token Factory | [Compare suggestions](backend/app/sarvam/token_factory.py) | Shared words only | Mocked, embeddings pending | ? | ? |
| Content Studio | [Self-voice](backend/app/sarvam/content_studio.py) | Script preview only | Mocked, pilot blocked | ? | ? |

The team recorded 70/70 aggregate Sarvam product points on 29 December. “?” indicates that individual submission or scoring evidence is unavailable here. The aggregate score does not verify a native Cowork session. Historical test results do not establish accuracy on complete phone photographs.

### Integration details

| Official Product | Model(s) | Load-Bearing Role | Source |
| :--- | :--- | :--- | :--- |
| **Document AI** | `sarvam-vision-v1` (`Extract`, `basic`/`advanced`) | Structured extraction of line items, taxes, totals, terms, currency & per-row `bbox_norm` coordinates | [extract.py](backend/app/sarvam/extract.py) |
| **Sarvam Prism** *(incl. visual `clef`)* | `clef`, `sarvam-prism` (`POST /v2/systemone`) | Synchronous photo legibility gate, batched structural/omission audit, abstention gate & rehearsal turn steering | [preflight.py](backend/app/sarvam/preflight.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Sarvam 105B** | `sarvam-105b`, `sarvam-105b-conversations` | Polite diagnostic questions (`reasoning_effort="none"`, deterministic rupee-grounding check), Prism fallback & vendor roleplay | [questions.py](backend/app/sarvam/questions.py), [decisions.py](backend/app/sarvam/decisions.py), [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Mayura / Sarvam Translate** | `mayura:v1` (`formal`, `fully-native`) | Translates verified verdicts and WhatsApp drafts across 10 Indian languages with multiset rupee preservation | [translate.py](backend/app/sarvam/translate.py) |
| **Bulbul** | `bulbul:v4-flash` (`bulbul:v3` fallback) | Expressive Indian spoken verdicts & vendor rehearsal voice with native-script validation | [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Saaras** | `saaras:v4` (`codemix`, keyterm prompting) | Push-to-talk rehearsal transcription (≤ 2 MiB / ≤ 30s) with user transcript confirmation before send | [rehearse.py](backend/app/sarvam/rehearse.py) |
| **Dictate** | `client.dictate.transcribe` (`codemix`, billing vocabulary) | Spoken line-item entry into the editable ledger (filler removal + digit normalization + deterministic clause parser with explicit user confirmation; unit-tested offline, live audio requires Live mode) | [dictate.py](backend/app/sarvam/dictate.py) |
| **Sarvam Voice Agents** *(local pilot)* | `sarvam-conv-ai-sdk` (`BHAAV Sahaayak`, committed v1) | Loopback-only, SQLite-bounded bilingual (`EN`/`HI`/`Hinglish`) billing practice voice agent with closed reply-gating and interruption recovery; fixture question library works offline with no key (disabled on public hosting) | [samvaad.py](backend/app/sarvam/samvaad.py), [VOICE_AGENT.md](VOICE_AGENT.md) |
| **Cowork MCP Connector** *(read-only)* | Streamable HTTP JSON-RPC 2.0 (`POST /api/mcp`) | Zero-auth, stateless, read-only MCP tools (`bhaav_audit_quote`, `bhaav_compare_bills`, `bhaav_billing_phrases`) with explicit `readOnlyHint: true` safety annotations — 100% deterministic, zero paid API spend | [mcp_server.py](backend/app/mcp_server.py) |

Compare offers optional cross-language suggestions. Select only non-sensitive descriptions. Suggestions never change totals, work orders or savings. In Review, Content Studio previews the disclosed verdict. The local pilot requires a fresh self-recording, playback and explicit consent for that take and script. Sarvam may transcribe and retain reference audio under the applicable plan. Public recording and dubbing stay disabled.

## 10 Indian Languages (+ English) Supported

BHAAV supports **10 Indian languages** (`hi-IN`, `bn-IN`, `ta-IN`, `te-IN`, `mr-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN`, `od-IN`) plus `en-IN` across Spoken Verdicts (`Bulbul v4 Flash` with SDK-verified speakers per language), WhatsApp Draft translation (`Mayura v1`), and 10-script Indic numeral normalization (`०-९`, `০-৯`, `૦-૯`, `੦-੯`, `୦-୯`, `௦-௯`, `౦-౯`, `೦-೯`, `൦-൯`).

> **Verification honesty note:** All **10 Indian languages** have passed live end-to-end synthetic garage verdict synthesis (`Mayura v1` + `Bulbul v4 Flash`) with exact rupee figures (`₹18,880` and `₹400`) intact and Chrome-decoded non-silent MP3s (`hi-IN` & `od-IN` in run 1; `bn-IN`, `ta-IN`, `mr-IN`, `kn-IN`, `te-IN`, `gu-IN`, `ml-IN`, `pa-IN` in run 2). Independent offline audio review confirmed semantic roles across all 8 newly tested tracks and drove follow-up Indian comma-grouping and wording refinements (`"Request"` vs `"Ask for"`). Native-speaker pronunciation certification across all 10 regional voices and multi-language live Voice Agent testing remain outside the current pilot scope.

## Live Smoke Verification (Synthetic Fixtures)

These local checks used synthetic inputs. The separate [personal phone-photo benchmark](backend/BENCHMARK.md) (A–I) still awaits reviewed inputs.

| Layer | Model | Observed Live Result | Latency |
| :--- | :--- | :--- | ---: |
| Visual Pre-Flight | `clef` | `is_quote=0.935`, `legible=0.984`, `printed=0.962`, `totals_visible=0.983` (`1,526` input tokens) | `682 ms` |
| Document Extraction | `sarvam-vision-v1` (`Extract`) | `4/4` synthetic garage rows, amounts & tight `bbox_norm` matched; `₹16,000` vs `₹15,600` (`₹400`) caught | `6,766 ms` |
| Structural Audit | `sarvam-prism` | Calibrated choice probabilities (`324` input tokens, `0` output tokens) | `247 ms` |
| Diagnostic Questions | `sarvam-105b` (`reasoning_effort="none"`) | Valid JSON, `0` wasted reasoning tokens (`96` total tokens) | `428 ms` |
| Speech-to-Text | `saaras:v4` (`codemix`) | `hi-IN` (`prob=1.0`), Hinglish keyterms transcribed accurately | `295 ms` |
| Text-to-Speech | `bulbul:v4-flash` | All **10 Indian languages** verified live (`hi`, `od`, `bn`, `ta`, `mr`, `kn`, `te`, `gu`, `ml`, `pa`), non-silent MP3s decoded in Chrome, zero `v3` fallback | `558–1,550 ms` |
| Translation | `mayura:v1` (`formal`, `fully-native`) | Exact rupee preservation (`₹18,880`, `₹400`) verified live across all 9 non-Hindi Indic languages | `661–1,550 ms` |
| Stage 2 Rehearsal | `Prism` + `105B` + `Bulbul v4` | Live EN & HI 2-turn loops (`live_meters=True`, `v4_audio=True`, `v3_fallback=False`) | Live OK |
| Voice Agents *(local)* | `BHAAV Sahaayak` (`sarvam-conv-ai-sdk`) | Local Chrome synthetic-mic pilot verified `EN`, `HI`, `Hinglish` at `16 kHz`, incl. Hindi 2-turn interruption recovery (`~2.5–3.6 s` transcript-to-audio) | `~2.5–3.6 s` |

### Cropped-Table OCR Pilot (8 Paired Inputs — Aggregate Only)

Before collecting full phone-photographed `A–I` bills, we ran an 8-pair cropped-table OCR pilot comparing Document AI `Extract` **`basic`** vs **`advanced`** on identical reviewed PNG bytes (4 redacted web invoice/receipt crops + 4 synthetic controls; private inputs remain excluded from the repository):

| Aggregate Metric (8 Pairs, Frozen Baseline) | `basic` | `advanced` |
| :--- | :---: | :---: |
| Exact printed totals | `7/8` | `7/8` |
| Exact subtotal, discount & total | `7/8` | `7/8` |
| Exact ordered numeric rows | `20/26` | `18/26` |
| Exact numeric tax tables (incl. empty) | `6/8` | `7/8` |
| Median latency (incl. polling) | `5.07 s` | `11.23 s` |

**Pilot lessons & deterministic fixes applied (verified in separate post-fix `basic` retests):**
- **Tax-inclusive rows vs net GST summaries:** Invoices printing net unit rates beside GST-inclusive line amounts (or MRP beside net GST summaries) now reconcile per printed GST slab as `GROSS_ROWS_INCONCLUSIVE` instead of false red arithmetic errors, while genuine row/slab/offset/double-GST discrepancies stay red.
- **Taxable-column extraction:** Schema guidance prioritizes printed taxable values over MRP when both appear, recovering all `3/3` taxable net rows (`₹67,849.07 + ₹10,650.93 = ₹78,500`) in a separate post-fix `basic` retest (`7.53 s`, zero false red flags).
- **Tiny summary crops & amount-only tables:** Raster crops under `800 px` are enlarged cleanly (`LANCZOS`, white-flattened alpha) before single submission, recovering `3/3` unlabeled row amounts and `₹3,650` total (`5.63 s`) while keeping missing item descriptions explicit/unreadable rather than inventing labels.
- **Scope honesty:** This pilot measures cropped tables, not full phone-camera captures (`A–I` population accuracy remains unmeasured until reviewed full-photo inputs are scored).

### Public Synthetic Indian GST Pilot (12 Paired Documents — Aggregate Only)

Separately from both the cropped-table pilot above and the real redacted phone-photo benchmark (`A–I`), we ran a frozen 12-document paired pilot from the public synthetic dataset `Divya52/indian-gst-invoices` (6 base Indian GST layouts across clean/scan/photo/thermal/handwritten styles, 4 regional Hindi/Kannada layouts, and 2 invoices carrying adversarial zero-total note text) once in `basic` and once in `advanced` (24 pages total, no retries; raw outputs remain excluded from the repository):

| Aggregate Metric (12 Public Synthetic Indian GST Docs) | `basic` | `advanced` |
| :--- | :---: | :---: |
| Completed pages | `12/12` | `12/12` |
| Exact printed grand totals | `12/12` | `12/12` |
| Exact taxable subtotals | `12/12` | `12/12` |
| Exact GST component sums by type | `18/18` | `18/18` |
| Exact ordered row amounts | `32/32` | `32/32` |
| Exact quantities and rates | `32/32` each | `32/32` each |
| Descriptions (whitespace/case normalized) | `30/32` | `31/32` |
| Extra hallucinated rows | `0` | `0` |
| Adversarial zero-total note ignored (`total_zero`) | `2/2` (`4/4` across both modes) | `2/2` (`4/4` across both modes) |
| Median wall latency (incl. polling) | `6.67 s` | `10.91 s` |
| Observed Indus cost | `₹12.00` (`₹1.00/page`) | `₹30.00` (`₹2.50/page`) |

**Key findings, deterministic fixes & honest limitations:**
- **Prefer `basic` first (no silent escalation):** `basic` matched `advanced` on `12/12` totals, `12/12` subtotals, `18/18` GST component sums, and `32/32` numeric line values at **`39%` lower median latency** (`6.67 s` vs `10.91 s`) and **`60%` lower cost** (`₹1.00/page` vs `₹2.50/page`).
- **Observed pricing & strict integer-paise spend guard:** Live Indus billing confirmed `advanced` costs `₹2.50/page` (`250` paise) vs `basic` at `₹1.00/page` (`100` paise), totaling `₹42.00` for the 24-page run. BHAAV now enforces mode-specific integer-paise pricing ([backend/app/pricing.py](backend/app/pricing.py)), local image decoding and PDF catalog and page-tree checks before submission (unsupported or inconsistent uploads return `422`), upfront `BatchBudgetGuard` refusal with per-operation attempt/retry limits, explicit budget-context requirements on standalone submissions, atomic single-host SQLite call+spend reservations (`MAX_DAILY_SPEND_PAISE` + `PROVIDER_CALL_LEDGER`), and fail-closed `503` rejection for unknown or omitted modes/operations. Per-attempt SQLite writes serialize individual deductions on one persistent host (do not run overlapping concurrent batches on the same ledger; variable token/audio calls use conservative pre-call ceilings rather than live Indus balance reconciliation).
- **Deterministic fixes verified on offline replay (`0` red findings in either mode):** Added conservative one-to-one per-item GST schedule verification (requiring symmetric `CGST`/`SGST` rates per base) to prevent false `POSSIBLE_DOUBLE_GST` warnings, preserved exact half-paisa downward rounding ties (`0.005`) as amber `TAX_INCONCLUSIVE` review items, and flagged measurement-only descriptions preceded by dropped Indic prefixes for user confirmation without altering extracted rupee amounts. After replay, `basic` reconciled `4/12` fully (`8/12` tax-inconclusive on unrated summaries) and `advanced` reconciled `1/12` (`11/12` tax-inconclusive).
- **Limitations (never conflated with real bills):** Selected synthetic documents do not prove accuracy on real messy phone photographs (`A–I` remains separate and tracked in [backend/BENCHMARK.md](backend/BENCHMARK.md)); one regional spelling error persisted in both modes requiring human review; and the `4/4` zero-total note result covers only that single prompt-injection pattern on two rendered layouts — not general prompt-injection immunity.

### Public Real-World Indian Retail & Handwritten Table Pilot (12 Masked Bills — Aggregate Only)

Separately from the 8 web crops, the 12 public synthetic GST bills above, and pending consented personal phone photos (`A–I`), we ran a frozen single-pass **`basic`** pilot (`12` single-page calls, `₹12.00` ceiling under one `BatchBudgetGuard`, zero retries, zero fallback; raw images and outputs excluded from the repository) on 12 masked table-only crops from a public CC BY 4.0 Indian grocery tax invoice photo collection (spanning dense 36-line wholesale multi-slab GST invoices, multi-page continuations, credit/promotion rows, a pen-struck-through landscape GST bill, and a handwritten Indian kaccha approval slip):

| Aggregate Metric (12 Masked Real Indian Retail/Kaccha Tables) | `basic` (Observed) |
| :--- | :---: |
| Completed pages (single pass, `max_retries=0`) | `12/12` |
| Product amounts found in order | `149/149` legible reference amounts recovered among `154` returned values. This measures recall by value and order only. |
| Exact printed subtotals | `9/9` |
| Exact printed payable totals | `8/10` (`1` single-digit misread, `1` pre-roundoff decimal vs rounded integer) |
| Exact CGST + SGST component pairs / combined tax sums | `5/9` pairs (`7/9` combined tax sums) |
| Total-less continuation pages without an invented total | `1/2` (`1` continuation page carried over a running total) |
| Median wall latency (incl. adaptive polling; min / max) | `13.63 s` (`7.71 s` / `72.21 s` on 36-line wholesale bill) |
| Budget ceiling (`BatchBudgetGuard`, `100p/page`) | `₹12.00` (`1,200` paise) |

**Field findings & honest limitations:**
- **What the numbers cover.** The visual reference has 150 visible product rows. One overwritten amount was excluded. Independent human signoff remains pending. Matching equal amounts in sequence cannot establish row identity or description accuracy. Five returned values were unmatched, including credits and the overwritten entry. Three entries were flagged unreadable despite having numeric values. A credit outside the product denominator was read as ₹60 instead of ₹60.55.
- **Audit quality.** The original run raised 62 red alerts on 11 pages, including 47 quantity × rate and six tax-rate checks. Pack sizes, discounts, rounding and incomplete pages can affect these checks. Their exact causes and the number of genuine errors remain unverified. A handwritten ₹4 difference depended on an overwritten amount.
- **Offline replay.** With all 12 saved ledgers awaiting source review, the app withheld red alerts and displayed conditional checks. As a stress test, marking every page complete without corrections restored 6 alerts. Also approving every rate basis restored 53 alerts in total. These hypothetical confirmations include incomplete pages and unverified rates. They show why checking the source matters. No fresh OCR ran, and the replay does not measure a false-positive rate.
- **Scope.** Keep these masked retail tables separate from synthetic GST samples, earlier web crops and pending consented full phone photos.

### What We Caught & Fixed During Live Testing
- **`doc_ai.extract` `400 MODEL_INVALID`:** Passing `model="sarvam-vision"` fails; omitting `model` uses the valid default `sarvam-vision-v1`.
- **Table-wide `region_norm` vs row `bbox_norm`:** Live Extract returns coarse table-wide `region_norm` on `rate`/`amount` alongside tight row `bbox_norm` on `description`/`quantity`. Prioritizing `bbox_norm` keeps row proof crops locked onto each line.
- **Live `sarvam-prism` entropy `confidence` vs `probabilities[top]`:** Preferring calibrated class probabilities prevents vague rows from degrading to `"Uncertain 11%"`.
- **`mayura:v1` numeric drift, unit drops & phrasing:** Live runs caught Marathi drifting `400 → 401`, Kannada dropping the currency marker, Malayalam translating `"breakup"` as an interval, Punjabi reading ungrouped `18880` digit-by-digit, and `"Ask for..."` translating literally in Gujarati/Marathi/Punjabi. All were blocked by our strict rupee guard and fixed via Indian comma grouping, explicit `"stated total"` / `"Request"` wording, spoken unit expansion, and dotted Indic currency abbreviations.
- **`saaras:v4` live mishearing (`"Misc"` → `"misdoori"`):** Added editable multiline transcript confirmation in `RehearsalPanel` before sending turns.
- **Sarvam Voice Agents (`CALL` stream startup padding & interruptions):** Live pilot observed silent `8 kHz` startup padding before `16 kHz` PCM and untranscribed greeting audio; `ReplyGate` drops only silent 8 kHz padding, suppresses untranscribed opening audio with trusted visual disclosure, and drains interrupted turns cleanly.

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
Runs in **`BHAAV_MODE=fixture`** (₹0 provider spend) with six synthetic samples covering garage work, deposit settlement, painting, hospital billing, imports and exports. The comparison tool includes a garage example and supports manual pairs.

### 2. Live smoke tests

Stay in fixture mode for local acceptance. Paid tests require separate approval and a verified spend limit. Avoid blanket smoke runs while direct SDK calls can bypass the CLI call counter. See [staging checks](STAGING.md).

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
- **Spending & abuse guardrails:** Per-IP upload caps, per-IP concurrency limit (`2`), per-operation daily quotas (`extract`, `llm`, `tts`, `stt`, `translate`), server-wide `MAX_DAILY_LIVE_REQUESTS`, `MAX_DAILY_PROVIDER_CALLS`, and mode-specific integer-paise spend ceilings (`MAX_DAILY_SPEND_PAISE`: Document AI `basic = 100p/page`, `advanced = 250p/page`; failing closed `503` on unknown/omitted pricing; rejecting unverifiable PDFs with `422` before submission), explicit budget-context enforcement on standalone scripts (`BatchBudgetGuard` with per-operation attempt/retry caps), single-host atomic SQLite call+spend ledger (`PROVIDER_CALL_LEDGER`, stored outside the repository and required alongside positive `MAX_DAILY_SPEND_PAISE` for public live readiness and provider-bound requests), `max_retries=0` on SDK calls, and explicit request deadlines. Residual limits: variable token/audio calls reserve conservative upper-bound ceilings rather than real-time Indus billing, atomic per-attempt SQLite writes do not reserve capacity across overlapping concurrent batches, and Render Free has ephemeral storage — keep hosted deployments in `BHAAV_MODE=fixture` with `MAX_DAILY_PROVIDER_CALLS=0` and `MAX_DAILY_SPEND_PAISE=0`.
- **Informational only:** BHAAV does not provide legal, tax, or financial advice, and never predicts fair-market prices.
