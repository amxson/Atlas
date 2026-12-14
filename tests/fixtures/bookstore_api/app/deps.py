"""Dependency helpers for the bookstore fixture."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException


def get_db():
    """Yield a simulated database handle."""
    session = open_session()
    try:
        yield session
    finally:
        session.close()


def require_api_key(x_api_key: str = Header(default="")):
    """Reject empty API keys."""
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing API key")
    return x_api_key


DbDep = Annotated[object, Depends(get_db)]
