"""One image, several entrypoints: `ledger-entrypoint {api|worker|migrate|admin|cli|demo} [args...]`."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _alembic_ini() -> str:
    # In the image the repo root is /app; locally it is the checkout root.
    for base in (Path.cwd(), Path(__file__).resolve().parents[2]):
        if (base / "alembic.ini").exists():
            return str(base / "alembic.ini")
    raise SystemExit("alembic.ini not found")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args.pop(0) if args else "api"
    if cmd == "api":
        import uvicorn

        uvicorn.run(
            "ledger.api.app:create_app",
            factory=True,
            host=os.environ.get("LEDGER_HOST", "0.0.0.0"),  # noqa: S104 - container interface
            port=int(os.environ.get("LEDGER_PORT", "8080")),
        )
        return 0
    if cmd == "worker":
        from ledger.worker import main as worker_main

        return worker_main(args)
    if cmd == "migrate":
        from alembic.config import main as alembic_main

        alembic_main(argv=["-c", _alembic_ini(), "upgrade", "head"])
        return 0
    if cmd == "admin":
        from ledger.admin import main as admin_main

        return admin_main(args)
    if cmd == "cli":
        from ledger.cli import main as cli_main

        return cli_main(args)
    if cmd == "demo":
        from ledger.demo import main as demo_main

        return demo_main(args)
    print(
        f"unknown entrypoint {cmd!r}; expected api | worker | migrate | admin | cli | demo", file=sys.stderr
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
