from fastapi import APIRouter
from pydantic import BaseModel
from app.core.config import settings

router = APIRouter(tags=['system'])


class HealthResponse(BaseModel):
    status: str
    env: str
    version: str
    db_path: str


@router.get('/health', response_model=HealthResponse)
async def health():
    return HealthResponse(
        status='ok',
        env=settings.app_env,
        version='0.1.0',
        db_path=str(settings.db_path),
    )
