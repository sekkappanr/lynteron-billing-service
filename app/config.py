from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "billing-service"
    SERVICE_VERSION: str = "0.1.0"
    LOG_LEVEL: str = "INFO"
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/lynteron_db"
    DB_SCHEMA: str = "billing"
    JWT_SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    RABBITMQ_URL: str = "amqp://guest:guest@rabbitmq:5672/"
    REDIS_URL: str = "redis://redis:6379/11"
    ROSTER_SERVICE_URL: str = "http://roster-service:8000"

    model_config = {"env_prefix": "BILLING_"}


settings = Settings()
