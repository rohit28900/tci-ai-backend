from fastapi import APIRouter, Request

from ..schemas.errors import ErrorResponse
from ..schemas.health import Health
from ..services.readiness import check_database


router = APIRouter(prefix="/api/v1/health", tags=["health"])


@router.get("/live")
def liveness() -> Health:
    return Health()


@router.get("/ready", responses={503: {"model": ErrorResponse}})
async def readiness(request: Request) -> Health:
    await check_database(request.app.state.engine)
    return Health()
