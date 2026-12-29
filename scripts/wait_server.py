"""Wait for the local HTTPS service using the configured CA and server name."""
import argparse
import http.client
import json
import socket
import ssl
import time
from pathlib import Path


def check(host, port, ca, timeout):
    context = ssl.create_default_context(cafile=str(ca))
    deadline = time.monotonic() + timeout
    last_error = "timeout"
    while time.monotonic() < deadline:
        try:
            for path in ("/health", "/api/v1/devices"):
                with socket.create_connection(("127.0.0.1", port), timeout=2) as raw:
                    with context.wrap_socket(raw, server_hostname=host) as connection:
                        request = f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n"
                        connection.sendall(request.encode("ascii"))
                        response = http.client.HTTPResponse(connection)
                        response.begin()
                        if response.status != 200:
                            raise ValueError(f"{path} returned HTTP {response.status}")
                        body = json.loads(response.read(65536))
                        if path == "/health" and body != {"status": "ok"}:
                            raise ValueError("Unexpected health response")
                        if path == "/api/v1/devices" and not isinstance(body, list):
                            raise ValueError("Unexpected devices response")
            return
        except (OSError, ValueError, http.client.HTTPException) as exc:
            last_error = str(exc)
        time.sleep(1)
    raise RuntimeError(f"HTTPS health check failed: {last_error}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--ca", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    try:
        check(args.host, args.port, args.ca, args.timeout)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print("Server HTTPS is ready.")


if __name__ == "__main__":
    main()
