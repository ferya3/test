"""Connects Claude Desktop to this 3ds Max: a local listener, and the Claude Desktop setting."""
import glob
import hmac
import json
import os
import queue
import secrets
import shutil
import socketserver
import threading

# Not under AppData: the Microsoft Store build of Claude sees a redirected AppData.
LINK_FILE = os.path.join(os.path.expanduser("~"), ".max_agent", "link.json")


class Link(object):
    """Accepts tool calls on localhost and queues them for the main thread."""

    def __init__(self, link_file=LINK_FILE):
        self.calls = queue.Queue()  # (name, args, reply queue)
        token = secrets.token_hex(32)
        calls = self.calls

        class Handler(socketserver.StreamRequestHandler):
            timeout = 600

            def handle(self):
                try:
                    request = json.loads(self.rfile.readline(1000000).decode("utf-8"))
                    allowed = hmac.compare_digest(str(request["token"]).encode("utf-8"), token.encode("ascii"))
                    name, args = request["name"], request["args"]
                except (ValueError, KeyError, TypeError):
                    return
                if not allowed:
                    return
                answer = queue.Queue()
                calls.put((name, args, answer))
                content, is_error = answer.get()
                self.wfile.write(json.dumps({"content": content, "is_error": is_error}).encode("utf-8") + b"\n")

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.link_file = link_file
        self.address = {"port": self.server.server_address[1], "token": token}
        self.announce()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def announce(self):
        """Make this 3ds Max the one Claude Desktop talks to; the last one to call this wins."""
        os.makedirs(os.path.dirname(self.link_file), exist_ok=True)
        with open(self.link_file, "w", encoding="utf-8") as f:
            json.dump(self.address, f)


def claude_folders():
    found = [os.path.join(os.environ.get("APPDATA", ""), "Claude")]
    found += glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages", "Claude_*",
                                    "LocalCache", "Roaming", "Claude"))
    return [f for f in found if os.path.isabs(f) and os.path.isdir(f)]


def register(folder, python, bridge, link_file=LINK_FILE):
    """Add this agent to one Claude Desktop config, keeping everything else in it.

    Raises ValueError if the existing file is not a JSON object; it is then left untouched.
    """
    path = os.path.join(folder, "claude_desktop_config.json")
    config = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        config = json.loads(text) if text.strip() else {}
        if not isinstance(config, dict) or not isinstance(config.get("mcpServers", {}), dict):
            raise ValueError("unexpected content in " + path)
        shutil.copyfile(path, path + ".max_agent_backup")
    config.setdefault("mcpServers", {})["3ds-max"] = {"command": python, "args": [bridge, link_file]}
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    os.replace(path + ".tmp", path)
