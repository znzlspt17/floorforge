"""API key 의존성."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status

from app.core.config import settings


def require_api_key(x_api_key: str = Header(default="", alias="X-API-Key")) -> None:
    # placeholder: 데모이므로 빈 키도 허용 가능하도록 토글
    if not settings.api_key or settings.api_key.startswith("CHANGE_ME"):
        return  # 개발 모드
    if x_api_key != settings.api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid api key")


ApiKeyDep = Depends(require_api_key)
