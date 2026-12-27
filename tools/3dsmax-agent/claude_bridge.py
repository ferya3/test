"""MCP server (stdio) that lets Claude Desktop drive the 3ds Max running on this computer.

Claude Desktop starts it with the Python that ships with 3ds Max:
    python.exe claude_bridge.py <link file>
Every tool call is forwarded to the panel inside 3ds Max (max_agent/link.py).
"""
import json
import socket
import sys

from max_agent.agent import SYSTEM, TOOLS

PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")
NOT_RUNNING = ("3ds Max is not connected. Tell the user, in their language, to open 3ds Max, drag START_AGENT.ms "
               "into it so the AI Agent panel is open, and then try again.")


def forward(link_file, name, args):
    """Run one tool inside 3ds Max; returns (content, is_error)."""
    try:
        with open(link_file, encoding="utf-8") as f:
            link = json.load(f)
        connection = socket.create_connection(("127.0.0.1", link["port"]), timeout=5)
    except (OSError, ValueError, KeyError):
        return NOT_RUNNING, True
    try:
        with connection:
            connection.settimeout(600)
            request = {"token": link["token"], "name": name, "args": args}
            connection.sendall(json.dumps(request).encode("utf-8") + b"\n")
            with connection.makefile("rb") as stream:
                reply = json.loads(stream.readline().decode("utf-8"))
        return reply["content"], reply["is_error"]
    except (OSError, ValueError, KeyError) as e:
        return "Lost the connection to 3ds Max (%s). Check the scene before repeating the step." % e, True


def to_mcp(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [block if block["type"] == "text" else
            {"type": "image", "data": block["source"]["data"], "mimeType": block["source"]["media_type"]}
            for block in content]


def tool_list():
    tools = [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]} for t in TOOLS]
    for tool in tools:
        if tool["name"] == "get_scene_info":
            tool["description"] += " Call this first in every conversation: it also returns the modelling guide to follow."
    return tools


def answer(message, link_file):
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in PROTOCOLS else PROTOCOLS[-1],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "3ds-max", "version": "1.0.0"},
                "instructions": SYSTEM}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": tool_list()}
    if method == "tools/call":
        name = params.get("name")
        content, is_error = forward(link_file, name, params.get("arguments") or {})
        content = to_mcp(content)
        if name == "get_scene_info" and not is_error:
            content.append({"type": "text", "text": "Modelling guide:\n" + SYSTEM})
        return {"content": content, "isError": is_error}
    return None


def serve(link_file, reader, writer):
    for line in reader:
        try:
            message = json.loads(line.decode("utf-8"))
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message or "method" not in message:
            continue  # notifications need no answer
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        result = answer(message, link_file)
        if result is None:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        else:
            reply["result"] = result
        writer.write(json.dumps(reply).encode("utf-8") + b"\n")
        writer.flush()


if __name__ == "__main__":
    serve(sys.argv[1], sys.stdin.buffer, sys.stdout.buffer)
