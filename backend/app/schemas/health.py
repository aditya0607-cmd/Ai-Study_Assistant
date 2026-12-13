from pydantic import BaseModel


class ModelConfig(BaseModel):
    main: str
    fast: str
    fallback: str
    embedding: str


class HealthResponse(BaseModel):
    status: str
    version: str
    database: str
    key_configured: bool
    models: ModelConfig
