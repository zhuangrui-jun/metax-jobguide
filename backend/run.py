from __future__ import annotations

import uvicorn

from backend.settings import get_app_config


def main() -> None:
    server = get_app_config()["server"]
    uvicorn.run(
        "backend.main:app",
        host=server["host"],
        port=int(server["port"]),
        reload=False,
    )


if __name__ == "__main__":
    main()
