# Connect BHAAV to Cowork

In [Sarvam Cowork](https://docs.sarvam.ai/changelog/2026/11/30), add a private connector, test the connection and attach it to your agent. Use the settings below. Then try this synthetic example in a new conversation.

> Use bhaav_compare_bills. My estimate was wiring ₹2,000. The final bill says wiring ₹1,700 and visit fee ₹300. Both totals are ₹2,000. Give each row a short local id and use decimal strings. What changed, and what should I ask before paying?

Expand the tool result. Look for `total_delta: "0.00"`, `scope_rows: [2]` and a question about approval. The new fee offsets the reduction. There is no verified saving. A conversational answer without a tool invocation does not demonstrate the connector.

On 28 December 2026 a direct HTTP check against the hosted endpoint initialized the protocol, discovered all three tools, reproduced that comparison, calculated the garage discrepancy of ₹400 and returned a Hinglish garage question. The connector was still under review at the last status check. A successful native Cowork session remains unverified.

Use a remote MCP connector with HTTP transport. Name it BHAAV, enter `https://bhaav-api-m2f3.onrender.com/api/mcp` and select no authentication. Leave headers and secrets empty. If your client requires OAuth or SSE, use a client that supports stateless JSON responses over HTTP POST. A browser GET returns service metadata only.

This is a public, read-only endpoint. Anyone with the URL can call it. Use synthetic data or reviewed, redacted structured amounts only. Exclude names, account numbers, GSTINs, addresses, health details, raw photos and voice. Your client may keep conversation history. Review the arguments before sending.

## Verify discovery

1. Connect and initialize with MCP protocol `2025-03-26`. The client sends `notifications/initialized`, then `tools/list`.
2. Confirm all three tools advertise `readOnlyHint: true`. They calculate or return phrases. They cannot send a message, change a bill or record savings.
3. Ask “Use bhaav_billing_phrases to suggest a polite garage question in Hinglish.” Check that the client actually invokes the tool.

| Tool | Arguments | Expected use |
|---|---|---|
| `bhaav_billing_phrases` | `sector`, `language` | English, Hindi or Hinglish prompts |
| `bhaav_audit_quote` | `quote` | Check item arithmetic against printed figures |
| `bhaav_compare_bills` | `estimate`, `final_bill`, optional `extra_limit` | Review changed lines even if totals agree |

Use decimal strings for rupees. Send one JSON-RPC 2.0 object per POST with `Content-Type: application/json`. Keep the whole request under 64 KiB. A minimal synthetic tool call follows.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"bhaav_billing_phrases","arguments":{"sector":"garage","language":"Hinglish"}}}
```

For local testing use `http://127.0.0.1:8000/api/mcp` with a local fixture server. A cloud client cannot reach loopback. If discovery fails, check the exact path, deployment version and cold start. For HTTP 413 reduce the payload. Inspect JSON-RPC errors and tool `isError` even when HTTP succeeds. A successful endpoint check alone leaves Cowork registration, submission and leaderboard credit unverified.
