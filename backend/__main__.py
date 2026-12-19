import os
from pathlib import Path

import uvicorn


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    reload_enabled = os.environ.get("RELOAD", "0").lower() in ("1", "true", "yes")
    run_kwargs = {}
    if reload_enabled:
        run_kwargs["reload"] = True
        run_kwargs["reload_dirs"] = [str(Path(__file__).resolve().parent)]
    uvicorn.run(
        "backend.main:app",
        host=host,
        port=port,
        **run_kwargs,
    )


if __name__ == "__main__":
    main()
