"""Local-only FastAPI server package (isolated outside pure domain core)."""

from yanyun_optimizer.web.app import create_app

__all__ = ["create_app"]
