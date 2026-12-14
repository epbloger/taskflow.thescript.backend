from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mysql_dsn: str = "mysql+aiomysql://analytics:analytics@localhost:3306/crm"
    redis_url: str = "redis://localhost:6379/0"
    php_api_url: str = "http://localhost:8080"
    jwt_algorithm: str = "RS256"
    jwt_public_key_path: str = ""
    jwt_public_key: str = ""
    jwt_secret: str = ""
    jwt_issuer: str = ""
    jwt_audience: str = ""
    analytics_redis_stream: str = "analytics:events"
    analytics_redis_group: str = "analytics-workers"
    analytics_redis_consumer: str = "analytics-worker-1"
    analytics_cache_ttl: int = 300
    log_level: str = "INFO"
    database_pool_size: int = 5
    database_max_overflow: int = 10
    request_timeout_seconds: float = 5.0


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
