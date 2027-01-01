# BHAAV (भाव)

**The total didn’t change. The bill did.**

BHAAV helps you compare an estimate with the final bill, ask about a charge in your own language and check the revised receipt before you pay.

**[Try the electrician example](https://bhaav-staging.vercel.app/)** | [Check a garage estimate](https://bhaav-staging.vercel.app/?sample=garage#review) | [Run locally](#run-locally)

Both examples use synthetic bills. No sign-up, API key or upload needed. You can try them while the server wakes up. Editing a bill needs a connection to rerun the checks.

<a href="https://bhaav-staging.vercel.app/"><img src="docs/electrician.png" width="450" alt="Electrician estimate and final bill both total ₹2,000. Installation stays at ₹1,000. Materials fall from ₹1,000 to ₹700 and a new ₹300 visit fee appears."></a>

## How would you ask about the ₹300?

A visit fee can be perfectly reasonable. The question is whether you agreed to it. When one person quotes the work and someone else prepares the bill, a polite question can clear that up.

1. Tap **Ask about ₹300** and choose **Hinglish**.

   > Samaan ke ₹300 kam hue. Please check karenge, ₹300 visit fee kab decide hui thi?

2. Tap **Play demo call** to hear the conversation in English or Hindi. You can follow the transcript without a microphone.
3. Choose **Check the sample receipt**. In this example the electrician waives the fee, bringing the same work down to ₹1,700. The simulation never adds ₹300 to your savings.

For your own bill, you can copy a question into WhatsApp, ask for a revised bill in writing and track the outcome on your device. You decide what to send.

## Check the figures yourself

In the [garage example](https://bhaav-staging.vercel.app/?sample=garage#review), four charges add up to **₹15,600**. The printed subtotal is **₹16,000**. Use **Show at counter** to ask about the ₹400 difference.

Open **Check 4 lines** and select **Misc consumables** to see the original line. As a test, change ₹2,400 to ₹2,800 and return to **Review**. The ₹400 question disappears because the figures now agree. On your own bill, always check the source before changing a figure.

<details>
<summary>Listen to the garage verdict in 10 Indian languages and English</summary>

On the unchanged sample, choose a language and press **Listen**. The total is ₹18,880 including tax. The ₹400 difference is in the subtotal. These recordings let you check whether the spoken verdict keeps those amounts distinct.

[हिन्दी (Hindi)](backend/fixtures/samples/synthetic_garage/verdicts/hi-IN.mp3), [বাংলা (Bengali)](backend/fixtures/samples/synthetic_garage/verdicts/bn-IN.mp3), [தமிழ் (Tamil)](backend/fixtures/samples/synthetic_garage/verdicts/ta-IN.mp3), [తెలుగు (Telugu)](backend/fixtures/samples/synthetic_garage/verdicts/te-IN.mp3), [मराठी (Marathi)](backend/fixtures/samples/synthetic_garage/verdicts/mr-IN.mp3), [ગુજરાતી (Gujarati)](backend/fixtures/samples/synthetic_garage/verdicts/gu-IN.mp3), [ಕನ್ನಡ (Kannada)](backend/fixtures/samples/synthetic_garage/verdicts/kn-IN.mp3), [മലയാളം (Malayalam)](backend/fixtures/samples/synthetic_garage/verdicts/ml-IN.mp3), [ਪੰਜਾਬੀ (Punjabi)](backend/fixtures/samples/synthetic_garage/verdicts/pa-IN.mp3), [ଓଡ଼ିଆ (Odia)](backend/fixtures/samples/synthetic_garage/verdicts/od-IN.mp3), [English](backend/fixtures/samples/synthetic_garage/verdicts/en-IN.mp3).

[Transcripts and speaker settings](backend/fixtures/samples/synthetic_garage/verdicts/manifest.json)

</details>

## What BHAAV checks

- **What changed?** The [comparison engine](backend/app/diff_engine.py) checks individual charges even when the grand totals match.
- **Does the bill add up?** Python [Decimal calculations](backend/app/math_engine.py) check quantities, rates, subtotals and tax. The language model helps phrase questions. It never decides the arithmetic.
- **What needs a second look?** You can inspect the original line beside the editable bill. An unreadable line stays unresolved. BHAAV cannot tell you a fair local price or determine whether a fee was authorised.

[Explore six sample bills](EVIDENCE.md#what-to-try-in-the-app) covering a garage, a rental deposit, painting work, hospital charges, imports and exports. Manual entry supports 13 sectors and a general INR bill.

## How well does it read bills?

| Test set | Observed result |
| --- | --- |
| 12 masked Indian retail and handwritten tables | Basic recovered all 149 legible product amounts in order among 154 values returned. Only **8 of 10** printed payable totals matched exactly. |
| 8 cropped billing tables | Basic and Advanced each read **7 of 8** printed totals correctly. |
| 12 synthetic GST invoices | Both modes read **12 of 12** grand totals correctly and ignored misleading instructions in both stress cases. |

The first result is why BHAAV shows you the original line. Finding every readable amount can still leave you with the wrong total. These small tests do not establish accuracy on full phone photographs.

[Results, errors and fixes](EVIDENCE.md) | [Benchmark method](backend/BENCHMARK.md) | [Known issues](BUGS_AND_FINDINGS.md)

## Sarvam integration evidence

Sarvam reads documents, helps explain the figures and lets you practise the conversation. [Model settings and source files](EVIDENCE.md#integration-details) show where each product fits.

<details>
<summary>See all 11 integrations, offline fallbacks and live test coverage</summary>

| Product | Implemented path | Fixture behavior | Live evidence |
|---|---|---|---|
| Document AI | Extract | Bundled ledgers | Eight paired cropped tables + 12-doc synthetic Indian GST pilot + 12 masked real retail/kaccha tables (`basic`) |
| Prism | Visual checks and row decisions | Saved decisions or abstention | Synthetic checks |
| 105B | Questions and rehearsal | Templates | Synthetic rehearsal |
| Mayura | Verdict translation | Recorded sample or fallback | Nine translated languages |
| Bulbul | Verdict speech | Exact garage recordings | Ten Indian languages and English |
| Saaras | Transcription | Manual entry | Hindi and mixed speech sample |
| Voice Agents | Sahaayak | Practice questions | Local EN, HI and Hinglish pilot |
| Dictate | Line entry | Text parser | One synthetic Hindi clip preserved ₹18,880 and ₹400. Priced item entry remains unverified. |
| Cowork | [MCP](COWORK.md) | Read-only tools | Hosted discovery and all three tool calls verified over HTTP, Cowork session unverified |
| Token Factory | [Compare suggestions](backend/app/sarvam/token_factory.py) | Shared words only | One Hindi–English test matched both pairs with `embeddinggemma-2` |
| Content Studio | [Self-voice](backend/app/sarvam/content_studio.py) | Script preview only | Mocked only. Public cloning disabled. |

</details>

## Run locally

Start from a fresh checkout with Python 3.12, uv and Node.js. Use two PowerShell terminals at the repository root. Fixture mode uses bundled examples and requires no Sarvam key.

**Terminal 1 — API**

```powershell
cd backend
$env:BHAAV_MODE = "fixture"
$env:MAX_DAILY_PROVIDER_CALLS = "0"
$env:MAX_DAILY_SPEND_PAISE = "0"
uv sync --locked
uv run uvicorn app.main:app --port 8000
```

**Terminal 2 — web app**

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open [localhost:5173](http://localhost:5173). The development server forwards API requests to port 8000.

<details>
<summary>Run the offline checks</summary>

Stop each server with Ctrl+C. In the backend terminal, keep the fixture settings above.

```powershell
uv run pytest -q
uv run python -m scripts.privacy_preflight
uv run python -m scripts.benchmark demo
```

In the frontend terminal run

```powershell
npm.cmd run lint
npm.cmd run build
```

</details>

## Before using your own bill

Only upload documents you have permission to share. Remove names, phone numbers, addresses, medical details, identifiers and QR codes first. The [hosted service](https://bhaav-api-m2f3.onrender.com/api/health) has spending limits. Live processing can send documents, edits or recordings to Sarvam. Document AI jobs may be retained for up to eight days under the default settings.

API keys stay on the server. Dedicated voice-agent sessions and voice cloning are disabled on the public host. See [deployment and spending controls](STAGING.md), [voice setup](VOICE_AGENT.md) and the [read-only Cowork connector](COWORK.md).

BHAAV helps you check a bill. For legal, medical, tax or financial advice, consult a qualified professional.

---

Sarvam AI Year-End Hackathon 2026 | Track 03 — Save More Money
