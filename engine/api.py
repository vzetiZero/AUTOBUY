"""FastAPI app — chỉ lắp ráp: container → router → middleware → run.

Toàn bộ nghiệp vụ nằm ở engine/services, endpoint ở engine/controllers.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .container import build_container
from .controllers import build_routers

container = build_container()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    container.bootstrap()
    try:
        yield
    finally:
        container.monitor.stop()
        container.tasks.stop_all()
        container.tasks.stop_hold()


app = FastAPI(title="AUTO BUY API", version="1.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "app://local", "*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in build_routers(container):
    app.include_router(router)


@app.get("/api/logs")
def get_logs(after: int = 0, task_id: str | None = None, limit: int = 2000) -> dict[str, Any]:
    """Giữ ở đây vì đọc trực tiếp LogBuffer (không phải nghiệp vụ)."""
    logs = container.logs
    if after:
        return {"lines": logs.since(after, task_id), "seq": logs.seq}
    return {"lines": logs.tail(task_id, limit), "seq": logs.seq}


@app.delete("/api/logs")
def clear_logs(task_id: str | None = None) -> dict[str, Any]:
    return {"ok": True, "cleared": container.logs.clear(task_id)}


def run(host: str = "127.0.0.1", port: int = 8790, log_level: str = "warning") -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level=log_level)


if __name__ == "__main__":
    run()
