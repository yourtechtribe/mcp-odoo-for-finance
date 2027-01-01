"""Read-only XML-RPC client for Odoo."""
import asyncio
import xmlrpc.client
from typing import Any, Dict, List, Optional

from .exceptions import OdooAuthenticationError, OdooConnectionError, OdooRequestError

# The only model methods this server can call. Anything else is refused here, before reaching Odoo.
READ_METHODS = frozenset({"search", "search_read", "search_count", "read", "fields_get"})


def _reason(error: Exception) -> str:
    """The last line of an Odoo fault, without the server traceback."""
    text = getattr(error, "faultString", None) or str(error)
    return text.strip().splitlines()[-1]


class OdooClient:
    def __init__(self, url: str, database: str, username: str, password: str):
        self.url = url
        self.database = database
        self.username = username
        self._password = password
        self.uid: Optional[int] = None
        self._fields: Dict[str, set] = {}

    def _proxy(self, endpoint: str) -> xmlrpc.client.ServerProxy:
        # One proxy per call: ServerProxy is not safe to share between threads.
        return xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/{endpoint}", allow_none=True)

    def _authenticate(self) -> int:
        try:
            uid = self._proxy("common").authenticate(self.database, self.username, self._password, {})
        except Exception as e:
            raise OdooConnectionError(f"Cannot connect to Odoo at {self.url}: {_reason(e)}") from None
        if not uid:
            raise OdooAuthenticationError(f"Odoo rejected the credentials of {self.username}")
        return uid

    async def server_version(self) -> str:
        try:
            info = await asyncio.to_thread(self._proxy("common").version)
        except Exception as e:
            raise OdooConnectionError(f"Cannot connect to Odoo at {self.url}: {_reason(e)}") from None
        return info.get("server_version", "unknown")

    async def execute_kw(self, model: str, method: str, args: List, kwargs: Optional[Dict[str, Any]] = None) -> Any:
        if method not in READ_METHODS:
            raise OdooRequestError(f"This server is read-only: {model}.{method} is not allowed")
        if self.uid is None:
            self.uid = await asyncio.to_thread(self._authenticate)
        try:
            return await asyncio.to_thread(
                lambda: self._proxy("object").execute_kw(
                    self.database, self.uid, self._password, model, method, args, kwargs or {}))
        except Exception as e:
            raise OdooRequestError(f"Odoo refused {method} on {model}: {_reason(e)}") from None

    async def search_read(self, model: str, domain: List, fields: List[str], limit: Optional[int] = None,
                          order: Optional[str] = None) -> List[Dict[str, Any]]:
        kwargs: Dict[str, Any] = {"fields": fields}
        if limit:
            kwargs["limit"] = limit
        if order:
            kwargs["order"] = order
        return await self.execute_kw(model, "search_read", [domain], kwargs)

    async def read(self, model: str, ids: List[int], fields: List[str]) -> List[Dict[str, Any]]:
        if not ids:
            return []
        return await self.execute_kw(model, "read", [ids], {"fields": fields})

    async def has_field(self, model: str, field: str) -> bool:
        """Odoo renames fields between versions, so optional ones are asked for first."""
        if model not in self._fields:
            self._fields[model] = set(await self.execute_kw(model, "fields_get", [], {"attributes": ["type"]}))
        return field in self._fields[model]
