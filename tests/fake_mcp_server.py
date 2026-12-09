"""A tiny real MCP server over stdio (JSON-RPC lines) for tests: tools `add` and `fail`."""
import json
import sys

TOOLS = [{"name": "add", "description": "Add two numbers", "inputSchema": {"type": "object", "properties": {"a": {}, "b": {}}, "required": ["a", "b"]}},
         {"name": "fail", "description": "Always errors", "inputSchema": {"type": "object", "properties": {}}}]

print("starting fake server (log line on stdout must be ignored)", flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    mid, m = msg.get("id"), msg.get("method")
    if mid is None:
        continue
    if m == "initialize":
        res = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}
    elif m == "tools/list":
        res = {"tools": TOOLS}
    elif m == "tools/call":
        a = msg["params"]["arguments"]
        if msg["params"]["name"] == "add":
            res = {"content": [{"type": "text", "text": str(a["a"] + a["b"])}]}
        else:
            res = {"content": [{"type": "text", "text": "boom"}], "isError": True}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no such method"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}), flush=True)
