"""Use one macOS network interface for the lab's Kubernetes API only."""
import ipaddress
import json
import os
from pathlib import Path
import select
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit


def load_credential(config):
    # Use one short-lived YC credential for all kubectl/Helm children of this run.
    user = config["users"][0]
    plugin = user["user"].get("exec", {})
    command = plugin.get("command", "")
    args = plugin.get("args", [])
    if (Path(command).name != "yc" or args[:2] not in
            (["k8s", "create-token"], ["managed-kubernetes", "create-token"]) or plugin.get("env")):
        return
    for attempt in range(3):
        result = subprocess.run([command, *args], capture_output=True, text=True)
        if result.returncode == 0:
            token = json.loads(result.stdout)["status"]["token"]
            if not token:
                sys.exit("Empty credential from yc")
            user["user"] = {"token": token}
            return
        if attempt == 2 or not any(msg in result.stderr for msg in
                                   ("DeadlineExceeded", "Unavailable", "timeout", "connection reset")):
            sys.exit(result.stderr)
        print("Таймаут yc. Повторяю запрос токена.", file=sys.stderr)
        time.sleep(2 * (attempt + 1))


def main():
    if sys.platform != "darwin" or len(sys.argv) < 2:
        sys.exit("Run this helper on macOS with a command")
    interface = socket.if_nametoindex(os.environ["LAB5_INTERFACE"])
    config = json.loads(subprocess.check_output(
        ["kubectl", "config", "view", "--minify", "--raw", "-o", "json"]
    ))
    if config["current-context"] != "yc-rsoi-lab5":
        sys.exit("Expected context yc-rsoi-lab5")
    cluster = config["clusters"][0]["cluster"]
    endpoint = urlsplit(cluster["server"])
    host = ipaddress.IPv4Address(endpoint.hostname)
    if (endpoint.scheme != "https" or (endpoint.port or 443) != 443 or not host.is_global
            or not cluster.get("certificate-authority-data") or cluster.get("insecure-skip-tls-verify")):
        sys.exit("Expected an external Kubernetes endpoint with a trusted cluster CA")
    load_credential(config)

    class Relay(socketserver.BaseRequestHandler):
        def handle(self):
            # Forward TLS bytes unchanged. The client verifies the original API IP.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as api:
                api.setsockopt(socket.IPPROTO_IP, getattr(socket, "IP_BOUND_IF", 25), interface)
                try:
                    api.settimeout(12)
                    api.connect((str(host), 443))
                    api.settimeout(None)
                    while True:
                        for src in select.select([api, self.request], [], [])[0]:
                            data = src.recv(65536)
                            if not data:
                                return
                            (self.request if src is api else api).sendall(data)
                except OSError as exc:
                    print(f"Kubernetes connection: {exc}", file=sys.stderr)

    with tempfile.TemporaryDirectory() as tmp, socketserver.ThreadingTCPServer(("127.0.0.1", 0), Relay) as relay:
        relay.daemon_threads = True
        cluster["tls-server-name"] = str(host)
        cluster["server"] = f"https://127.0.0.1:{relay.server_address[1]}"
        path = Path(tmp) / "config"
        path.touch(mode=0o600)
        path.write_text(json.dumps(config))
        env = dict(os.environ, KUBECONFIG=str(path), LAB5_KUBECONFIG=str(path))
        env.pop("LAB5_INTERFACE")
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        try:
            return subprocess.call(sys.argv[1:], env=env)
        except KeyboardInterrupt:
            return 130
        finally:
            relay.shutdown()


if __name__ == "__main__":
    sys.exit(main())
