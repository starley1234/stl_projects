"""Uvicorn entrypoint that reads host/port from the unified config (APP_*).

    python -m ai_gel.server              # APP_HOST / APP_PORT from .env
    python -m ai_gel.server --port 9000  # one-off override

Equivalent to ``uvicorn ai_gel.api.main:app`` but container/host friendly.
"""
from __future__ import annotations

import argparse


def main() -> None:
    from ai_gel import config
    defaults = config.app()

    p = argparse.ArgumentParser(description="Run the AI-GEL API server (uvicorn).")
    p.add_argument("--host", default=defaults["host"], help="bind host (APP_HOST)")
    p.add_argument("--port", type=int, default=defaults["port"], help="bind port (APP_PORT)")
    p.add_argument("--reload", action="store_true", help="auto-reload on code changes (dev)")
    p.add_argument("--workers", type=int, default=1)
    args = p.parse_args()

    import uvicorn
    uvicorn.run("ai_gel.api.main:app", host=args.host, port=args.port,
                reload=args.reload, workers=1 if args.reload else args.workers)


if __name__ == "__main__":
    main()
