from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """
    Настройки приложения bionicpro-auth
    """
    # Keycloak Configuration
    keycloak_server_url: str = "http://keycloak:8080"
    keycloak_realm: str = "reports-realm"
    keycloak_client_id: str = "reports-frontend"

    # Redis Configuration для хранения сессий и токенов
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None

    # Session Configuration
    session_secret_key: str = "your-secret-key-change-in-production"
    session_max_age: int = 3600  # 1 час
    access_token_max_age: int = 120  # 2 минуты (как требуется в задании)

    # CORS Configuration
    frontend_url: str = "http://localhost:3000"

    # Security
    secure_cookies: bool = False  # True в production с HTTPS

    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()
