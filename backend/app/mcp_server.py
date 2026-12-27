"""Read-only, zero-auth MCP (JSON-RPC 2.0) connector for Sarvam Cowork and MCP clients.

100% deterministic: zero paid API calls, zero database/storage, zero PII retention.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from app.diff_engine import compare_quotes
from app.india_rules import audit_india_rules
from app.math_engine import audit_math, audit_totals, build_verdict_text
from app.sarvam.decisions import map_decisions_to_flags
from app.sarvam.samvaad_prompts import Scenario, phrases
from app.schemas import CompareRequest, Quote
from app.sectors import resolve_sector
from app.whatsapp import build_whatsapp_composer

router = APIRouter()

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "bhaav-mcp", "version": "1.0.0"}
MAX_MCP_BYTES = 65536

READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

def _bill_input(description: str) -> dict[str, Any]:
    """Self-contained schema for clients that cannot resolve nested model references."""
    number = {"type": "string", "description": "Exact decimal digits, e.g. 1700.50. Omit unknown values."}
    return {
        "type": "object",
        "description": description + " INR only. Exclude personal details and raw identifiers.",
        "properties": {
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string", "description": "Unique local row label such as r1."},
                        "description": {"type": "string"},
                        "quantity": number, "rate": number, "amount": number,
                        "unit": {"type": "string"}, "readable": {"type": "boolean"},
                    },
                },
            },
            "subtotal_stated": number, "total_stated": number, "discount": number,
            "gstin_present": {"type": "boolean", "description": "Presence only. Never send a GSTIN."},
            "tax_lines": {
                "type": "array",
                "items": {
                    "type": "object", "required": ["label"],
                    "properties": {"label": {"type": "string"}, "rate_percent": number,
                                   "taxable_base": number, "amount": number},
                },
            },
        },
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "bhaav_audit_quote",
        "title": "Audit Indian INR Quote or Bill",
        "description": (
            "Deterministically audits an Indian INR estimate, settlement, or bill using Python Decimal math "
            "(qty x rate, subtotals, taxes, deduplicated credits/discounts, negative-amount review holds, "
            "and India GST/sector checks). Returns structured findings, an honest verdict, and polite "
            "English/Hindi/Hinglish WhatsApp verification drafts. Read-only, stateless, never invents market prices."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["quote"],
            "properties": {
                "quote": _bill_input("Use the printed amounts. Never correct a total before checking it."),
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "bhaav_compare_bills",
        "title": "Compare Estimate vs Final Bill",
        "description": (
            "Deterministically compares an INR estimate against a final bill to flag price increases, "
            "newly added charges, offset fees hidden behind an unchanged total, quantity increases, "
            "and ledger conflicts. Read-only and stateless."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["estimate", "final_bill"],
            "properties": {
                "estimate": _bill_input("Original estimate before service."),
                "final_bill": _bill_input("Final bill. Include new fees even if the total is unchanged."),
                "extra_limit": {
                    "type": "string",
                    "description": "Optional extra INR tolerance threshold (e.g. '0' or '500').",
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "bhaav_billing_phrases",
        "title": "Get Polite Indian Billing Clarification Phrases",
        "description": (
            "Returns authored, billing-grounded clarification questions and billing-desk replies in "
            "English, Hindi, or Hinglish for any of 14 Indian billing categories (garage, landlord, "
            "contractor, hospital, import, export, electrician, electronics, home_service, pharmacy, "
            "lab, caterer, retail, general). Read-only and stateless."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["sector", "language"],
            "properties": {
                "sector": {
                    "type": "string",
                    "enum": [
                        "garage", "landlord", "contractor", "hospital", "import", "export",
                        "electrician", "electronics", "home_service", "pharmacy", "lab",
                        "caterer", "retail", "general",
                    ],
                    "description": "Indian billing category.",
                },
                "language": {
                    "type": "string",
                    "enum": ["English", "Hindi", "Hinglish"],
                    "description": "Language style for the returned phrases.",
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
]


def _rpc_result(req_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _rpc_error(req_id: Any, code: int, message: str, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


def _tool_ok(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "structuredContent": payload,
        "isError": False,
    }


def _tool_err(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    }


def _run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "bhaav_audit_quote":
        raw_quote = args.get("quote")
        if not isinstance(raw_quote, dict):
            return _tool_err("Provide a valid 'quote' object.")
        try:
            quote = Quote.model_validate(raw_quote)
        except ValidationError:
            return _tool_err("Invalid quote fields. Check line_items and INR numbers (do not include raw PII).")
        resolved, sector_note = resolve_sector(quote)
        math_findings, math_status = audit_math(resolved)
        row_flags, quote_flags = map_decisions_to_flags(resolved, math_findings, {})
        rule_findings = audit_india_rules(resolved, row_flags)
        totals = audit_totals(resolved, math_findings, row_flags)
        composer = build_whatsapp_composer(resolved, math_findings, rule_findings, row_flags, quote_flags)
        out = {
            "resolved_sector": resolved.vendor_type,
            "sector_note": sector_note,
            "math_status": math_status,
            "item_sum": str(totals["item_sum"]) if totals["item_sum"] is not None else None,
            "credit_total": str(totals["credit_total"]) if totals["credit_total"] is not None else None,
            "math_discrepancy_total": (
                str(totals["math_discrepancy_total"])
                if totals["math_discrepancy_total"] is not None
                else None
            ),
            "math_discrepancy_conflict": totals["math_discrepancy_conflict"],
            "verdict_en": build_verdict_text(resolved, math_findings, math_status, rule_findings, lang="en-IN"),
            "verdict_hi": build_verdict_text(resolved, math_findings, math_status, rule_findings, lang="hi-IN"),
            "math_findings": [f.model_dump(mode="json") for f in math_findings],
            "rule_findings": [r.model_dump(mode="json") for r in rule_findings],
            "whatsapp_drafts": composer.drafts(),
            "disclaimer": "Informational arithmetic and structure checks only. Not legal, tax, or clinical advice.",
        }
        return _tool_ok(out)

    if name == "bhaav_compare_bills":
        try:
            req = CompareRequest.model_validate(args)
        except ValidationError:
            return _tool_err("Provide valid 'estimate' and 'final_bill' Quote objects.")
        try:
            est, _ = resolve_sector(req.estimate)
            fin, _ = resolve_sector(req.final_bill)
            res = compare_quotes(est, fin, extra_limit=req.extra_limit)
        except ValueError as exc:
            return _tool_err(str(exc))
        return _tool_ok(res.model_dump(mode="json"))

    if name == "bhaav_billing_phrases":
        try:
            scene = Scenario(
                sector=args.get("sector"),  # type: ignore[arg-type]
                language=args.get("language"),  # type: ignore[arg-type]
                play="customer",
            )
        except ValidationError:
            return _tool_err("Provide a valid 'sector' (14 supported Indian categories) and 'language' (English, Hindi, or Hinglish).")
        return _tool_ok({"sector": scene.sector, "language": scene.language, **phrases(scene)})

    return _tool_err(f"Unknown tool: {name}")


@router.get("/api/mcp")
def mcp_info(request: Request) -> dict[str, Any]:
    # This stateless server supports JSON POSTs, not standalone SSE streams.
    # Never send the browser help payload to a streamable HTTP listener.
    if any(media.split(";", 1)[0].strip().lower() == "text/event-stream"
           for header in request.headers.getlist("accept") for media in header.split(",")):
        from fastapi import HTTPException
        raise HTTPException(405, "Use JSON-RPC POST for this connector.", headers={"Allow": "POST"})
    return {
        "name": SERVER_INFO["name"],
        "version": SERVER_INFO["version"],
        "protocolVersion": PROTOCOL_VERSION,
        "transport": "streamable-http",
        "auth": "none",
        "readOnly": True,
        "tools": [t["name"] for t in TOOLS],
        "privacy": "Stateless and read-only. Stores no accounts, quotes, or personal identifiers.",
    }


@router.post("/api/mcp")
async def mcp_endpoint(request: Request) -> Response:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_MCP_BYTES:
                return _rpc_error(None, -32600, "Payload exceeds 64 KiB limit.", status_code=413)
        except ValueError:
            return _rpc_error(None, -32600, "Invalid Content-Length header.", status_code=400)
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > MAX_MCP_BYTES:
            return _rpc_error(None, -32600, "Payload exceeds 64 KiB limit.", status_code=413)
        chunks.extend(chunk)
    body = bytes(chunks)
    try:
        msg = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _rpc_error(None, -32700, "Parse error: invalid JSON.", status_code=400)

    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_error(None, -32600, "Invalid JSON-RPC 2.0 request.", status_code=400)

    req_id = msg.get("id")
    method = msg["method"]
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "Invalid params: expected JSON object.")

    if method == "notifications/initialized":
        return Response(status_code=202)
    if method == "ping":
        return _rpc_result(req_id, {})
    if method == "initialize":
        return _rpc_result(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "BHAAV read-only deterministic Indian INR quote & bill auditor. "
                    "Never submit personal identifiers (names, phone numbers, raw GSTINs, patient IDs)."
                ),
            },
        )
    if method == "tools/list":
        return _rpc_result(req_id, {"tools": TOOLS})
    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not isinstance(tool_args, dict):
            return _rpc_error(req_id, -32602, "Invalid tools/call params.")
        if tool_name not in {t["name"] for t in TOOLS}:
            return _rpc_error(req_id, -32602, f"Unknown tool '{tool_name}'.")
        return _rpc_result(req_id, _run_tool(tool_name, tool_args))

    return _rpc_error(req_id, -32601, f"Method '{method}' not found.")
