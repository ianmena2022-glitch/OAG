from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    APP_NAME: str = "OGSA Auditorías"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # Database
    DATABASE_URL: str

    # Auth
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480  # 8 hours

    # Drive (Cloudflare R2, API compatible con S3)
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET: str = ""

    # Mails (casillas del hosting por SMTP/IMAP). La clave cifra las contraseñas
    # de las casillas guardadas en la base; si falta se deriva de JWT_SECRET_KEY.
    MAIL_SECRET_KEY: str = ""
    MAIL_POLL_MINUTES: int = 5   # cada cuánto se leen las casillas (0 = no leer)

    # Anthropic
    ANTHROPIC_API_KEY: str = ""
    CLAUDE_MODEL: str = "claude-opus-5-5"
    # Modelo barato para tareas de clasificación simple (agroquímico SI/NO,
    # justificaciones categóricas). Si la llamada con este modelo falla
    # (ej: nombre inválido o no disponible), automáticamente cae al CLAUDE_MODEL.
    CLAUDE_MODEL_CHEAP: str = "claude-sonnet-5-5"
    # Precio USD por millón de tokens del CLAUDE_MODEL (para estimar costos
    # del botón "Revisar con IA"). Opus 5.5: $4 in / $20 out.
    CLAUDE_PRICE_IN_PER_M: float = 4.0
    CLAUDE_PRICE_OUT_PER_M: float = 20.0

    # Proveedor de IA:
    #   "api"        → API de Anthropic con ANTHROPIC_API_KEY (producción).
    #   "claude_cli" → SOLO desarrollo local (requiere DEBUG=true): las
    #                  llamadas van a la CLI de Claude Code (`claude -p`) con
    #                  la sesión del plan de Claude de quien desarrolla.
    AI_PROVIDER: str = "api"
    CLAUDE_CLI_PATH: str = ""   # vacío = buscar `claude` automáticamente

    # Admin inicial: solo se usa para CREAR el primer admin si no existe
    # ninguno. Nunca se pisa la contraseña de un admin existente.
    ADMIN_EMAIL: str = "admin@ogsa.com"
    ADMIN_INITIAL_PASSWORD: str = ""

    # Files — usar /data en producción (Railway Volume) o /tmp en local
    UPLOAD_DIR: str = "/data/ogsa_uploads"
    MAX_FILE_SIZE_MB: int = 50

    # CORS
    FRONTEND_ORIGINS: str = "*"

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
