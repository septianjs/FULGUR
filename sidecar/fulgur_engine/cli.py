"""CLI entrypoint untuk Python Sidecar `engine.exe`."""

from __future__ import annotations

import argparse
import json
import sys

from .server import FulgurHttpServer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fulgur Python Sidecar Engine")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port HTTP (0 untuk otomatis)")
    args = parser.parse_args(argv)

    server = FulgurHttpServer((args.host, args.port))
    bound_port = server.server_address[1]

    # Sinyal JSON ke Tauri parent process bahwa sidecar siap menerima request
    print(json.dumps({"event": "ready", "host": args.host, "port": bound_port}), flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
