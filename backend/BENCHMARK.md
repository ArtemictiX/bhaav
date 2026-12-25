# Offline benchmark and privacy checks

Run from `backend`. No command here sends a document, calls a model, or needs an API key.

```powershell
uv run python -m scripts.privacy_preflight
uv run python -m scripts.benchmark demo
uv run python -m scripts.benchmark init
uv run python -m scripts.benchmark check
uv run python -m scripts.benchmark score
```

The preflight exercises synthetic identifiers, extraction schema, cache isolation and ignore rules. The demo checks the three existing synthetic ledgers against numeric controls. Neither measures OCR. Run init once. It creates an empty private manifest and refuses to overwrite it. Check rejects incomplete inputs. Score requires paired observations for every slot, including failures.

## Intake

Use only the ignored `fixtures/raw/benchmark/` directory. Keep the original documents, identifying filenames and consent records outside this repository. Reserve one additional unseen document separately for the demo. Never place a private input under bundled samples or in public screenshots.

| Document | Printed | Handwritten | Screenshot |
|---|---|---|---|
| Garage | A | B | C |
| Deposit settlement | D | E | F |
| Contractor | G | H | I |

Include a clean arithmetic control, an ambiguous row, a genuine arithmetic error and a split-tax case. These nine cases are a pilot. Report counts and avoid population accuracy claims.

1. Obtain permission covering the intended use. Before intake, permanently remove names, phone numbers, identifiers, addresses, signatures, bank and payment details, plates, QR codes, unique references and screen notifications. Replace identifying pixels with opaque blocks. Do not blur. Preserve amounts, tax labels, row order and legibility.
2. Export flattened RGB PNGs named A.png through I.png. No alpha, ancillary chunks, metadata or trailing bytes. Limit each file to 8 MiB and 16 megapixels. Inspect the final pixels at full resolution. Automated checks cannot certify visual redaction or consent. Reject uncertain inputs.
3. In `manifest.json`, set consent and visually_redacted to true only after review. Copy the lowercase SHA256 of the reviewed bytes into reviewed_sha256. For example, from the backend directory use `(Get-FileHash -Algorithm SHA256 fixtures/raw/benchmark/A.png).Hash.ToLowerInvariant()`.
4. Independently transcribe the printed figures before extraction. Have another reviewer confirm them and the expected math findings. Preserve errors. Mark ambiguous_rows with one-based row numbers. Use null for absent or unreadable fields. Do not infer a taxable base.
5. Run check and freeze the manifest. Any byte change invalidates earlier pairings. Approval for paid processing remains separate. Use the same reviewed bytes for each mode.

## Numeric answer key

Example gold for the independent tax regression, using synthetic figures only.

```json
{
  "rows": [["1", "100", "100", true]],
  "taxes": [["100", "9", "10"], ["100", "9", "11"]],
  "subtotal": "100",
  "discount": null,
  "total": "121",
  "flags": ["TAX_RATE_MISMATCH:1", "TAX_RATE_MISMATCH:2"]
}
```

Rows contain quantity, rate, amount and readability in source order. Taxes contain printed taxable base, rate percent and amount. Use decimal strings without currency symbols. Flags use math-engine codes and one-based source positions, e.g. `DUPLICATE_ROW:3,4`, `TAX_RATE_MISMATCH:2` for the second tax, or `SUBTOTAL_MISMATCH`. Do not put names, descriptions or raw responses in records.

## Recording and comparing runs

After separate live authorization, collect one basic and one advanced observation per case. Alternate which mode runs first. Keep the same model, input and timeout policy. Use the original unedited extraction. Track fallback and retry behavior separately. Keep fixture and cached responses out of the live results.

Write A.basic.json and A.advanced.json through I.advanced.json beside the manifest. Use the Run schema in `scripts/benchmark.py`. Each record needs mode, manifest_sha256 from check, image_sha256 from the reviewed slot, elapsed_ms including retries, cost_inr, corrections, abstentions, failure and observed. Use null for unknown cost or counts. Count a correction once per field edited and an abstention once per row explicitly deferred to review. A successful record has failure null and observed in the gold shape. Generate it in memory with `Reading.from_quote(quote).model_dump(mode="json")`. A failed record has observed null and failure set to timeout, provider, unreadable, invalid_response or budget. Never save raw API error strings.

Score prints aggregate results overall and by medium. Exact rows compare numeric fields and readability by position, including missing and extra rows. They do not grade text transcription. Compare exact_totals against printed_totals. Examine exact_tax_tables, exact_summary, false and missed math flags, corrections, abstentions, median latency and cost together. Check reported counts before interpreting a zero. A missing cost makes the group cost unknown. Failures remain in the denominators. Compare matched positions and errors manually on ambiguous rows. Rule advice and message quality require separate human review.

Prioritize fewer missed financial errors and false warnings, then lower correction burden, latency and cost. If handwriting fails, demonstrate manual recovery and disclose the limitation. Never describe a flagged amount as confirmed savings.
