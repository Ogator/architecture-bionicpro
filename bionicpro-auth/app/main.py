from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.routes import router as auth_router


app = FastAPI(
    title="BionicPRO Auth Service",
    description="Сервис аутентификации с безопасным управлением токенами и сессиями",
    version="1.0.0"
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,  # Важно для cookie
    allow_methods=["*"],
    allow_headers=["*"],
)

# Подключаем роуты
app.include_router(auth_router)


@app.get("/")
async def root():
    """
    Root endpoint.
    """
    return {
        "service": "BionicPRO Auth Service",
        "version": "1.0.0",
        "status": "running"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
