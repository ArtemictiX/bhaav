from __future__ import annotations

import json
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _rpc(method: str, params: dict | None = None, req_id: int | None = 1):
    payload: dict = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        payload["id"] = req_id
    if params is not None:
        payload["params"] = params
    return client.post("/api/mcp", json=payload)


def test_cowork_discovery_and_unchanged_total_walkthrough():
    tools = {t["name"]: t["inputSchema"]["properties"] for t in _rpc("tools/list").json()["result"]["tools"]}
    compare = tools["bhaav_compare_bills"]
    for bill in (compare["estimate"], compare["final_bill"], tools["bhaav_audit_quote"]["quote"]):
        fields = bill["properties"]
        assert fields["line_items"]["items"]["required"] == ["id"]
        assert fields["line_items"]["items"]["properties"]["amount"]["type"] == "string"
        assert fields["tax_lines"]["items"]["required"] == ["label"]
        assert "gstin" not in fields and fields["gstin_present"]["type"] == "boolean"
    estimate = {"line_items": [{"id": "a", "description": "Wiring", "amount": "2000"}], "total_stated": "2000"}
    final = {"line_items": [{"id": "a", "description": "Wiring", "amount": "1700"},
                            {"id": "b", "description": "Visit fee", "amount": "300"}], "total_stated": "2000"}
    result = _rpc("tools/call", {"name": "bhaav_compare_bills",
                                 "arguments": {"estimate": estimate, "final_bill": final}}).json()["result"]
    data = json.loads(result["content"][0]["text"])
    assert data["total_delta"] == "0.00" and data["scope_rows"] == [2]
    assert data["billing_question"] and not data["has_conflict"]


def test_streamable_http_listener_receives_405_and_can_discover_by_post():
    headers = {"Accept": "application/json, text/event-stream"}
    listener = client.get("/api/mcp", headers=headers)
    assert listener.status_code == 405 and listener.headers["allow"] == "POST"
    reply = client.post("/api/mcp", headers=headers,
                        json={"jsonrpc": "2.0", "method": "tools/list", "id": 12})
    assert reply.status_code == 200 and len(reply.json()["result"]["tools"]) == 3


def test_mcp_info_initialize_and_read_only_tool_annotations():
    info = client.get("/api/mcp")
    assert info.status_code == 200
    body = info.json()
    assert body["readOnly"] is True
    assert body["auth"] == "none"
    assert set(body["tools"]) == {"bhaav_audit_quote", "bhaav_compare_bills", "bhaav_billing_phrases"}

    init = _rpc("initialize", {"protocolVersion": "2025-03-26", "clientInfo": {"name": "cowork", "version": "1.0"}})
    assert init.status_code == 200
    res = init.json()["result"]
    assert res["serverInfo"]["name"] == "bhaav-mcp"
    assert "tools" in res["capabilities"]

    notif = _rpc("notifications/initialized", req_id=None)
    assert notif.status_code == 202

    tools_res = _rpc("tools/list").json()["result"]["tools"]
    assert len(tools_res) == 3
    for tool in tools_res:
        ann = tool["annotations"]
        assert ann["readOnlyHint"] is True
        assert ann["destructiveHint"] is False
        assert ann["openWorldHint"] is False


def test_mcp_audit_quote_tool_catches_subtotal_error_and_drops_raw_gstin():
    quote = {
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Clutch overhaul", "amount": "8500"},
            {"id": "r2", "description": "Labour", "amount": "3200"},
            {"id": "r3", "description": "Misc consumables", "amount": "2400"},
            {"id": "r4", "description": "Clutch fitting", "amount": "1500"},
        ],
        "subtotal_stated": "16000",
        "tax_lines": [{"label": "GST", "rate_percent": "18", "amount": "2880"}],
        "total_stated": "18880",
        "gstin": "29ABCDE1234F1Z5",
        "gstin_present": False,
    }
    resp = _rpc("tools/call", {"name": "bhaav_audit_quote", "arguments": {"quote": quote}})
    assert resp.status_code == 200
    result = resp.json()["result"]
    assert result["isError"] is False
    data = result["structuredContent"]
    assert data["math_status"] == "issues"
    assert data["math_discrepancy_total"] == "400.00"
    assert "₹18,880" in data["verdict_en"]
    assert "29ABCDE1234F1Z5" not in json.dumps(result)


def test_mcp_compare_and_phrases_tools_and_error_guards():
    est = {
        "vendor_type": "electrician",
        "line_items": [{"id": "e1", "description": "Wiring materials", "amount": "2000"}],
        "total_stated": "2000",
    }
    fin = {
        "vendor_type": "electrician",
        "line_items": [
            {"id": "f1", "description": "Wiring materials", "amount": "1700"},
            {"id": "f2", "description": "Visit fee", "amount": "300"},
        ],
        "total_stated": "2000",
    }
    cmp_res = _rpc("tools/call", {"name": "bhaav_compare_bills", "arguments": {"estimate": est, "final_bill": fin}})
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.json()["result"]["structuredContent"]
    assert cmp_data["total_delta"] == "0.00"
    assert cmp_data["scope_rows"] == [2]

    phr = _rpc("tools/call", {"name": "bhaav_billing_phrases", "arguments": {"sector": "hospital", "language": "Hinglish"}})
    assert phr.status_code == 200
    phr_data = phr.json()["result"]["structuredContent"]
    assert phr_data["sector"] == "hospital"
    assert len(phr_data["lines"]) >= 4

    # Unknown tool & oversized payload fail cleanly
    unknown = _rpc("tools/call", {"name": "nope", "arguments": {}})
    assert unknown.json()["error"]["code"] == -32602

    oversized = client.post("/api/mcp", content=b"x" * 70000, headers={"Content-Type": "application/json"})
    assert oversized.status_code == 413

    def _chunks():
        for _ in range(10):
            yield b"a" * 8000

    chunked_oversized = client.post("/api/mcp", content=_chunks(), headers={"Content-Type": "application/json"})
    assert chunked_oversized.status_code == 413

    bad_cl = client.post("/api/mcp", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": "abc"})
    assert bad_cl.status_code == 400
