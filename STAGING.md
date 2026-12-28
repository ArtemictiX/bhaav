# BHAAV staging

## Public pilot on 29 December 2026

We tested the [web app](https://bhaav-staging.vercel.app/) at frontend commit `e29a300` against Render backend `1520778`. The [health check](https://bhaav-api-m2f3.onrender.com/api/health) reported `mode=live`, `key_configured=true` and `bundled_samples=true`. [Readiness](https://bhaav-api-m2f3.onrender.com/api/ready) returned HTTP 200. Dedicated voice-agent sessions and live voice cloning are disabled on this host.

The electrician example and recorded garage verdicts work without a provider call. Custom document processing and optional live tools can consume credits. Before judging, confirm the external spend ledger will remain active throughout review. Health and readiness alone cannot establish future ledger availability.

## Activating a new host or recovering from fixture mode

- Release the backend and frontend together, backend first, while still in fixture mode. Check that health reports `bundled_samples=true`. Verify readiness and the external ledger separately before changing mode. On Render, live mode requires HTTPS origins and an external ledger even if a local ledger path exists.
- With HTTPS origins required, opening or editing a bundled example uses saved data and local rules. Exact garage verdicts use the bundled recordings. The browser requests `sample_only=true` for these verdicts so an edit cannot fall through to paid speech. Opening Practice requests text only. Playing live speech, sending replies, running other optional live tools and editing your own document can use credits.
- Ask before sending each document, including resubmissions and Compare. Public live multipart uploads to `/api/preflight`, `/api/extract` and `/api/analyze` require `confirmation=redacted-v1` before provider processing. This field records a client assertion only. The server can receive bytes before rejecting a request. The app replaces filenames but cannot remove identifying pixels or embedded metadata. Use redacted, metadata-free files only.
- To rehearse offline, use a keyless fixture backend at `127.0.0.1:18754` with both daily limits zero, HTTPS origins required and a valid HTTPS test origin. Build with an empty API base and run `node scripts/test-prelive.mjs` from the frontend with Playwright Core and Chrome available. The test simulates a delayed live health response and intercepts document uploads. No physical-device or live-provider timing can be inferred.

### Evidence still needed

- Only with separate approval, use the Dictate smoke script with `--layer dictate --dictate-lines <own.wav> --i-confirm-own-voice --max-calls 1 --max-paise 59`. Record “Wiring 1700 and visit fee 300” in a mono 16 kHz PCM16 WAV up to 25 seconds. The check strips container metadata and requires both priced lines. A successful transcription alone does not prove item extraction.
- An optional private judge pilot remains a design only. Isolate the host and credentials. Exchange a single-use expiring invitation by POST for a Secure, HttpOnly session. Permit one confirmed, redacted, single-page Basic scan per session. Before submission, reserve all enabled stages atomically by unique attempt ID under shared daily and lifetime limits. Deny retries, unrelated paid routes and unknown pricing. Keep anonymous reservations briefly and exclude bodies from logs. Test race, replay, restart, expiry, outage and revocation handling before activation.

## Release evidence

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

## Isolated fixture acceptance checks

On a separate test instance, keep `BHAAV_MODE=fixture`, `MAX_DAILY_PROVIDER_CALLS=0`, `MAX_DAILY_SPEND_PAISE=0`, `CONTENT_STUDIO_ENABLED=false` and provider keys absent. Check `/api/health` for `dictate_available`, `token_factory_available`, `content_studio_available` and `content_studio_live=false`. Missing flags hide new controls. A positive reserve must be acknowledged in the budget response. Never retry without the requested reserve.

Verify the Compare demo explains shared words and leaves arithmetic unchanged. Review must show a script with no recording controls. A direct family-voice request must return 503 before reading audio. Use [COWORK.md](COWORK.md) for connector checks. Hold live pilots until per-submission accounting, decoded audio validation and exact script consent pass independent review.

Start with the six synthetic samples (`garage`, `landlord`, `contractor`, `hospital`, `import`, `export`). Deployment and paid verification are separate decisions. Keep the API key absent throughout fixture staging.

## Before connecting hosts

1. From `backend/`, run `uv lock --check`, `uv run pytest -v`, `uv run python -m scripts.privacy_preflight` and `uv run python -m scripts.benchmark demo` in fixture mode. The demo checks saved ledgers. It does not measure OCR accuracy.
2. From `frontend/`, use Node 24 or newer and run `npm ci`, `node scripts/test-staging.mjs`, `npm run lint` and `npm run build`. On Windows use `npm.cmd`.
3. Confirm the deployment source includes both lockfiles, the sample assets, `frontend/scripts/check-deploy.mjs` and both hosting manifests. Exclude local env files, raw fixtures, caches and private documents. Check existing host settings and automatic deployments before linking or updating any project.

## Fixture staging after approval

1. Reserve a stable Vercel staging hostname for the frontend. Use a separate staging project or a stable preview alias. Keep production traffic unchanged.
   - *First-time split-origin tip:* Because Render validates `CORS_ORIGINS` on boot (`REQUIRE_HTTPS_ORIGINS=true`) and Vercel validates `VITE_API_BASE_URL` at build time, deploy Render first using your expected Vercel HTTPS hostname (e.g. `https://bhaav-staging.vercel.app`) to get the real Render URL, then deploy Vercel with `VITE_API_BASE_URL` set to that Render URL, and if Vercel’s assigned URL differs, update `CORS_ORIGINS` on Render and trigger one manual redeploy.
2. On Render use the repository-root [blueprint](render.yaml), service root `backend`, one instance, one worker and manual deploys. Supply `CORS_ORIGINS` as the exact HTTPS frontend origin, for example `https://example.vercel.app`. Separate additional approved origins with commas. Avoid wildcard previews. For an existing service check this setting manually because [Render skips sync:false on updates](https://render.com/docs/blueprint-spec).
3. Confirm `BHAAV_MODE=fixture`, `MAX_DAILY_PROVIDER_CALLS=0`, `MAX_DAILY_SPEND_PAISE=0`, `REQUIRE_HTTPS_ORIGINS=true` and no `SARVAM_API_KEY`. Require HTTP 200 from `/api/ready`, then verify `/api/health` reports fixture mode and `key_configured=false`. Neither probe contacts Sarvam. Public live readiness (`REQUIRE_HTTPS_ORIGINS=true`, `BHAAV_MODE=live`) rejects missing/zero `MAX_DAILY_SPEND_PAISE` or missing/invalid `PROVIDER_CALL_LEDGER` with HTTP `503`.
4. In Vercel select root `frontend` and apply [vercel.json](frontend/vercel.json). Set the staging environment's public `VITE_API_BASE_URL` to the actual Render HTTPS origin without `/api`. Build again after each change. No secrets belong in a Vite bundle. The browser sends API requests directly to Render.
5. **Backend-first parity check (before announcing six-sample + universal expansion):** Deploy the backend on Render first (ensuring `app/sectors.py`, `app/sarvam/voice_agent.py`, `app/sarvam/samvaad*.py`, and all 30 files across `fixtures/samples/synthetic_{garage,landlord,contractor,hospital,import,export}/` are included). Confirm `/api/ready` returns HTTP 200, `/api/health` reports `mode="fixture"`, `key_configured=false`, `call_practice=true`, `sahaayak=true`, `universal_bills=true`, `budget_preview=true`, `samvaad_available=false`, and `/api/samples` returns all **6** synthetic samples. Then deploy the frontend (which feature-gates new UI actions on those health flags) and test on mobile and desktop including a cold load, JSON POST preflight, `/?sample=garage#review` (`₹400` discrepancy), hospital/import/export samples, Compare → electrician example, Call Practice, and Sahaayak fixture questions (no live voice button exposed on hosted staging). Verify that the browser contacts only the intended hosts.

## Limits and live gate

| Operation | Browser timeout | Server allowance for starting provider calls |
| --- | ---: | ---: |
| Startup reads | 90 s | No provider |
| Analysis and extraction | 240 s | 220 s |
| Re-audit, rehearsal, translation and speech | 35 s | 28 s |
| Comparison | 15 s | No provider |

[Render free services can take about a minute to wake](https://render.com/docs/free). Warm the service with a readiness check before a demo. Each SDK call uses up to 20 seconds of I/O timeout, shortened by the remaining allowance. There are no automatic SDK retries. A timeout cannot cancel a job already submitted. Check usage before repeating an upload.

The live route limit counts accepted requests. Operation limits reserve each relevant category together. The provider limit counts individual HTTP-triggered submissions, including explicit retries and fallbacks, excluding status and result reads, alongside mode-specific integer-paise spend caps (`MAX_DAILY_SPEND_PAISE`: Document AI `basic = 100p/page`, `advanced = 250p/page`; failing closed `503` on unknown or omitted pricing). Uploaded images must decode as the declared type and contain one frame of at most 25 megapixels. The server checks the PDF catalog and page tree before extraction. Encrypted files, object streams, incremental revisions, inconsistent trees and documents over 20 pages return `422`. Export supported page images if needed. Standalone scripts require an explicit budget context (`BatchBudgetGuard` with explicit `--max-calls` and `--max-paise`) and fail closed otherwise. The rehearsal plan reserves capacity in its local plan for up to 32 attempts and 1,912 paise at current rates, including four Prism retries. These estimates grant no spending permission. The persistent ledger records each attempt as it occurs. In-memory counters reset on restart or server date change and are independent across instances.

For an approved single-host pilot, set `MAX_DAILY_SPEND_PAISE` to a positive integer and `PROVIDER_CALL_LEDGER` to an absolute SQLite file path outside this repository on an existing private persistent volume. Use the same path and timezone across local workers. The ledger atomically reserves both daily call attempts (`provider_days`) and integer-paise spend (`provider_spend_days`) inside one `BEGIN IMMEDIATE` transaction before each provider submission and rolls back both if either limit trips. Failed attempts consume the allowance. A busy or inaccessible ledger blocks submissions with `503`. Per-attempt SQLite writes serialize single deductions but do not reserve capacity across overlapping concurrent batches; variable token/audio calls reserve conservative upper-bound ceilings rather than real-time Indus billing. The per-IP and operation limits remain in memory. Losing the file loses the counters. Render Free and multi-instance deployments need an external durable ledger. If that ledger becomes unavailable, suspend paid processing and follow the rollback steps below.

The estimate budget preview uses deterministic server arithmetic. Check `budget_preview` in health before offering the UI. The target stays out of provider requests and the copyable vendor message. A preview leaves taxes unchanged and never records savings. Test a conflicting estimate, duplicate selections, and an edit while a preview is pending.

### External spending ledger for a free web host

On a new host, keep fixture mode until the external ledger passes the restart test. The optional Upstash REST adapter applies to HTTP provider submissions. Keep separate voice-agent and cloning features off. A local CLI batch uses its own budget and does not share the external ceiling.

1. Use a private Redis database with eviction disabled. Initialise once in its console with `SET bhaav:provider:v1 00000000:0:0:0 NX`. Never reset an existing allowance. The value records UTC date, daily calls, daily paise and lifetime paise. A missing key blocks spending.
2. Set `SPEND_STORE_URL` (the HTTPS REST endpoint), `SPEND_STORE_TOKEN` (write token), `MAX_DAILY_PROVIDER_CALLS`, `MAX_DAILY_SPEND_PAISE` and `MAX_LIFETIME_SPEND_PAISE` in the backend environment only. Leave `PROVIDER_CALL_LEDGER` unset. Never put credentials in client builds, logs or public config.
3. On an isolated test ledger, verify concurrent attempts at a one-call ceiling, deny a second reservation after restarting the process, and verify missing state and timeouts block submissions. No provider calls are needed for these tests. Readiness validates configuration only. Each submission requires a positive atomic reservation. If an unclaimed temporary database expires, paid routes stop.
4. Only after verification, enable the approved limits and live provider key on the backend. Monitor provider charges independently. To disable, restore fixture mode, zero both daily caps and remove the provider key.

Confirm proxy addresses before setting `TRUSTED_PROXY_IPS`. With no trusted proxies, clients behind a shared proxy can share a quota. CORS is a browser policy and provides no spending guarantee. Use only reviewed, redacted documents for the [benchmark](backend/BENCHMARK.md).

If checks fail, stop promotion. Restore the last verified fixture deployment, remove the provider key, set the provider limit to zero and recheck both probes. Verify the active version directly if a failed rollout leaves an older service running.

## Controlled language retest

Run language retests locally with an approved budget. Leave the hosted configuration unchanged. All 10 Indian languages (`hi-IN`, `od-IN`, `bn-IN`, `ta-IN`, `mr-IN`, `kn-IN`, `te-IN`, `gu-IN`, `ml-IN`, `pa-IN`) have passed local live synthetic garage verdict synthesis (`Mayura v1` + `Bulbul v4 Flash`, Chrome-decoded non-silent MP3s, exact `₹18,880` and `₹400` preserved). For any future retest after wording changes (e.g., validating Indian comma grouping in Punjabi or `"Request"` phrasing in Gujarati/Marathi/Punjabi), agree on a rupee ceiling first and record starting credits. From `backend/`, run `uv run pytest -v tests/test_translate_languages.py tests/test_staging.py` offline first.

1. After authorization, use an isolated local backend and the bundled garage `extract.json` as the quote. Use only `POST /api/verdict/speak`. Set the process limit to two provider submissions per language (`Mayura` + `Bulbul v4 Flash`) so a third `v3` fallback submission is blocked. Keep a cumulative spend log across restarts.
2. Check the native script and listen to the audio. `₹18,880` must remain the total and `₹400` the discrepancy. Matching amounts alone cannot detect reversed roles or literal phrasing calques. Require the requested language, a live translation, primary `v4 Flash` telemetry and playable audio. Stop on fallback, changed meaning, missing billing evidence or insufficient remaining budget.
3. Record model, latency, observed credit change and verdict for each language. Reconcile credits before expanding to additional bills or native-listener sign-off. The standalone translation smoke test covers Bengali only and bypasses the server's HTTP limits.

## Real-World Benchmark & Optional Share Intake Notes
- Public real-world retail/kaccha table benchmark (`12` masked crops, `basic` only, `₹12.00` ceiling under one `BatchBudgetGuard`, zero retries) is kept strictly separate from synthetic pilots and pending personal `A–I` bills; raw inputs/outputs stay gitignored locally.
- For OCR uploads, verify that Review asks for the original before showing a difference. A continuation page must stay unconfirmed. Check that Compare and planning wait, that the spoken verdict and reply avoid speculative deltas, and that edits clear confirmation. Confirming amounts alone must leave uncertain pack rates for review. Manual and synthetic controls should still show genuine discrepancies immediately.
- Opt-in PWA share intake (`VITE_SHARE_TARGET=true`) remains **disabled by default** on staging builds until physical Android share-sheet and hosting-origin POST privacy checks are signed off.
