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
    ai_temperature: float = 0.8
    ai_max_tokens: int | None = None
    ai_critic_enabled: bool = True
    ai_critic_model: str | None = None
    ai_critic_timeout: int = 30
    ai_embedding_model: str = "text-embedding-3-small"
    embedding_provider: str = "api"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "reference_texts"
    reference_search_top_k: int = 5
    reference_search_chunk_limit: int = 30
    reference_max_refs: int = 3
    reference_min_score: float = 0.4
    reference_full_texts_max: int = 3
    reference_text_max_chars: int = 2500
    reference_block_limit: int = 8000
    track_scene_required: bool = False


settings = Settings()
