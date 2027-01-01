"""Configuration from environment variables, optionally loaded from a .env in the working directory."""
import os
from typing import Optional

from dotenv import find_dotenv, load_dotenv
from pydantic import BaseModel, Field, field_validator

load_dotenv(find_dotenv(usecwd=True))

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


class OdooConfig(BaseModel):
    url: str = Field(default_factory=lambda: os.environ.get("ODOO_URL", ""))
    database: str = Field(default_factory=lambda: os.environ.get("ODOO_DB", ""))
    username: str = Field(default_factory=lambda: os.environ.get("ODOO_USERNAME", ""))
    password: str = Field(default_factory=lambda: os.environ.get("ODOO_PASSWORD", ""), repr=False)
    # An Odoo API key works in place of the password over XML-RPC and is preferred.
    api_key: Optional[str] = Field(default_factory=lambda: os.environ.get("ODOO_API_KEY") or None, repr=False)

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        if value and not value.startswith(("http://", "https://")):
            value = "https://" + value
        return value.rstrip("/")

    @property
    def secret(self) -> str:
        return self.api_key or self.password

    def missing(self) -> list:
        required = {"ODOO_URL": self.url, "ODOO_DB": self.database, "ODOO_USERNAME": self.username,
                    "ODOO_PASSWORD or ODOO_API_KEY": self.secret}
        return [name for name, value in required.items() if not value]


class ServerConfig(BaseModel):
    host: str = Field(default_factory=lambda: os.environ.get("HOST", "127.0.0.1"))
    port: int = Field(default_factory=lambda: int(os.environ.get("PORT", "8080")))
    # Explicit opt-in to listen on a non-loopback address. The server has no authentication of its own.
    allow_remote: bool = Field(
        default_factory=lambda: os.environ.get("ODOO_MCP_ALLOW_REMOTE", "").lower() == "true")


class Config:
    def __init__(self):
        self.odoo = OdooConfig()
        self.server = ServerConfig()


config = Config()
