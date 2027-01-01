"""Suppliers, customers and partner resources."""
from typing import Any, Dict, List, Optional

from ..odoo.client import OdooClient
from .matching import ref

FIELDS = ["name", "vat", "email", "phone", "street", "city", "zip", "country_id", "category_id"]
DETAIL_FIELDS = ["name", "email", "phone", "street", "city", "zip", "country_id", "child_ids", "is_company"]


def markdown(partner: Dict[str, Any], contacts: List[Dict[str, Any]], heading: str = "#") -> str:
    text = f"{heading} {partner['name']}\n\n**{'Company' if partner['is_company'] else 'Individual'}**\n\n"
    for label, field in (("Email", "email"), ("Phone", "phone")):
        if partner[field]:
            text += f"- {label}: {partner[field]}\n"
    address = [partner[f] for f in ("street", "city", "zip") if partner[f]]
    if partner["country_id"]:
        address.append(partner["country_id"][1])
    if address:
        text += f"- Address: {', '.join(address)}\n"
    if contacts:
        text += "\n**Contacts:**\n"
        for contact in contacts:
            text += f"- {contact['name']}" + (f" ({contact['function']})" if contact["function"] else "") + "\n"
    return text


def register(mcp, client: OdooClient) -> None:

    async def ranked(rank_field: str, name: Optional[str], limit: int) -> List[Dict[str, Any]]:
        domain = [(rank_field, ">=", 1)]
        if name:
            domain.append(("name", "ilike", name))
        rows = await client.search_read("res.partner", domain, FIELDS + [rank_field], limit=limit)
        tag_ids = sorted({tag for row in rows for tag in row["category_id"]})
        tags = {t["id"]: t["name"] for t in await client.read("res.partner.category", tag_ids, ["name"])}
        return [{
            "id": row["id"],
            "name": row["name"],
            "vat": row["vat"] or "",
            "email": row["email"] or "",
            "phone": row["phone"] or "",
            rank_field: row[rank_field],
            "address": {"street": row["street"] or "", "city": row["city"] or "", "zip": row["zip"] or "",
                        "country": (ref(row["country_id"]) or {}).get("name", "")},
            "categories": [{"id": tag, "name": tags[tag]} for tag in row["category_id"]],
        } for row in rows]

    async def contacts_of(partner: Dict[str, Any]) -> List[Dict[str, Any]]:
        return await client.read("res.partner", partner["child_ids"] or [], ["name", "function"])

    @mcp.tool()
    async def list_suppliers(name: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """List suppliers, optionally filtered by part of the name."""
        return await ranked("supplier_rank", name, limit)

    @mcp.tool()
    async def list_customers(name: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """List customers, optionally filtered by part of the name."""
        return await ranked("customer_rank", name, limit)

    @mcp.resource("resource://partners")
    async def partners_resource() -> str:
        """Companies (first 100)."""
        rows = await client.search_read("res.partner", [("is_company", "=", True)], DETAIL_FIELDS, limit=100)
        parts = [markdown(row, await contacts_of(row), "##") for row in rows]
        return "# Partners\n\n" + "\n".join(parts) if parts else "No partners found."

    @mcp.resource("resource://partners/{partner_id}")
    async def partner_detail(partner_id: str) -> str:
        """One partner by ID."""
        rows = await client.search_read("res.partner", [("id", "=", int(partner_id))], DETAIL_FIELDS)
        if not rows:
            return f"Partner with ID {partner_id} not found."
        return markdown(rows[0], await contacts_of(rows[0]))
