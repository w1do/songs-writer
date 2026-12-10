from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://postgres:postgres@postgres:5432/songbuilder"
    admin_email: str = ""
    admin_password: str = ""
    session_secret: str = ""
    cookie_secure: bool = False
    ai_api_key: str = ""
    ai_base_url: str = "https://polza.ai/api/v1"
    ai_model: str = "claude-haiku-5.5"
    ai_audio_model: str = "google/gemini-2.5-flash"
    ai_timeout_seconds: float = 60.0
    ai_audio_timeout_seconds: float = 180.0
    ai_embedding_model: str = "text-embedding-3-small"
    embedding_provider: str = "api"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "reference_texts"
    reference_search_top_k: int = 5


settings = Settings()
