# BHAAV field notes for Sarvam

Draft for review, 27 December 2026. These observations come from earlier pilots. Use synthetic inputs for reproduction. The offline checks below require no provider calls.

## Document extraction

| Observation | Reproduction and workaround |
|---|---|
| Model selection | With the tested SDK, passing the display name `sarvam-vision` as the Extract model produced HTTP 400 (`MODEL_INVALID`). Omitting the optional model argument let the SDK choose its default. Keep the request-shape test when upgrading. |
| Source highlights | A line can have both a broad region and a tighter bounding box. Draw both over a portrait invoice and compare with the printed line. Prefer a valid tight box and preserve the full source when uncertain. |
| Regional descriptions | On two Kannada layouts, both modes misread one noun. Basic also returned only the product dimension on another line. Keep incomplete names editable and show the original crop. Correct amounts alone do not prove correct item identity. |
| Cost planning | The 12 paired single-page synthetic invoices cost ₹12 Basic and ₹30 Advanced. The original estimate applied the Basic rate to both modes. Check separate billing categories and count pages before scheduling any jobs. At these rates a ₹24 cap must reject the ₹42 plan before the first call. |

## Translation and speech

| Observation | Reproduction and workaround |
|---|---|
| Amount drift | Compare a synthetic garage discrepancy of ₹400 with the translated reply. A Marathi result changed 400 to 401. A Punjabi result omitted the amount. Block the reply and speech on disagreement, preserving repeated amounts even when sentence order changes. |
| Decimal ambiguity | A Tamil output separated decimal digits with whitespace, and a Punjabi voice clip read ungrouped five-digit totals digit-by-digit. Test an integral amount and one with nonzero paise, format Indian comma grouping for spoken totals, trim only redundant fractional zeros before translation, and withhold ambiguous values. |
| Dictate vocabulary | A request containing a list of vocabulary strings returned HTTP 400. The tested request used objects such as `[{"word":"labour"}]`. Validate the request shape separately from transcription accuracy. |
| Voice startup | A silent 8 kHz prefix preceded speech in a browser pilot. Replay synthetic silent padding followed by voiced frames. Ignore known startup padding and use the announced sample rate. Verify the first spoken syllable is preserved. |

## Offline regression checks

From the backend directory run `uv run --offline --extra voice pytest -q` with fixture mode and both provider caps at zero. Keep synthetic, cropped and full-photo results separate. These examples describe observed behavior and local mitigations, not service-wide failure rates.
