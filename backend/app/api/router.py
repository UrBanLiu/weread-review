"""Aggregate all API routers."""
from __future__ import annotations

from fastapi import APIRouter

from app.api import analysis, books, data, health, sync

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(sync.router)
api_router.include_router(books.router)
api_router.include_router(data.router)
api_router.include_router(analysis.router)
