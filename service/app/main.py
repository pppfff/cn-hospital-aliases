"""FastAPI application entrypoint."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from cn_hospital_aliases import Registry

from .api import router as api_router
from .pages import router as pages_router

APP_DIR = Path(__file__).resolve().parent


def create_app(registry: Registry | None = None) -> FastAPI:
    app = FastAPI(
        title="中国医院别名数据库 (cn-hospital-aliases)",
        description="基于 NMPA/CFDI 药物临床试验机构备案的医院名称与别名标准化服务",
        docs_url="/docs",
        redoc_url=None,
    )
    data_path = os.environ.get("CNH_DATA_FILE", "").strip()
    if registry is not None:
        app.state.registry = registry
    elif data_path:
        app.state.registry = Registry.from_file(data_path)
    else:
        app.state.registry = Registry.load_default()

    app.state.templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
    app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
    app.include_router(api_router)
    app.include_router(pages_router)
    return app


app = create_app()
