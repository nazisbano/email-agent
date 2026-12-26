from functools import lru_cache
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

load_dotenv()  # LLM SDKs read keys from os.environ


class Settings(BaseSettings):
    api_key: str
    database_url: str
    llm_models: str = "google_genai:gemini-3.5-flash-lite"
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    ms_client_id: str = ""
    ms_tenant: str = "consumers"
    ms_refresh_token: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
