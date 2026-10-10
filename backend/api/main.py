from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.modules import router as modules_router
from backend.api.screenings import router as screenings_router
from backend.database.repository import initialize_database

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    initialize_database()
    yield


app = FastAPI(
    title="VYOMIX Screening API",
    version="1.0.0",
    description="Component-aware screening API with pluggable Module A and Module B engines.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(screenings_router)
app.include_router(modules_router)


@app.get("/")
def health() -> dict[str, str]:
    return {"service": "VYOMIX Screening API", "status": "ready"}
