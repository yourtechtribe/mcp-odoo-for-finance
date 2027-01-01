"""Read-only accounting tools: invoices, vendor bills, payments, reconciliation and journal entries."""
from typing import Any, Dict, List, Optional

from ..odoo.client import OdooClient
from .matching import PAYMENT_FIELDS, format_payment, matches_for_invoices, ref

INVOICE_FIELDS = ["name", "move_type", "state", "payment_state", "amount_total", "amount_residual",
                  "invoice_date", "invoice_date_due", "partner_id", "currency_id"]
INVOICE_TYPES = ["in_invoice", "out_invoice"]
PAYMENT_STATES = {"not_paid": "Not Paid", "in_payment": "In Payment", "paid": "Paid", "partial": "Partially Paid",
                  "reversed": "Reversed", "blocked": "Blocked", "invoicing_legacy": "Legacy"}
LINE_FIELDS = ["name", "account_id", "partner_id", "debit", "credit", "balance", "matching_number"]


def format_invoice(invoice: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": invoice["id"],
        "name": invoice["name"],
        "type": "vendor_bill" if invoice["move_type"] == "in_invoice" else "customer_invoice"
        if invoice["move_type"] == "out_invoice" else invoice["move_type"],
        "amount_total": invoice["amount_total"],
        "amount_residual": invoice["amount_residual"],
        "date": invoice["invoice_date"],
        "due_date": invoice["invoice_date_due"],
        "state": invoice["state"],
        "payment_state": invoice["payment_state"],
        "payment_state_display": PAYMENT_STATES.get(invoice["payment_state"], invoice["payment_state"]),
        "partner": ref(invoice["partner_id"]),
        "currency": (ref(invoice["currency_id"]) or {}).get("name", ""),
    }


def date_domain(field: str, date_from: Optional[str], date_to: Optional[str]) -> list:
    domain = []
    if date_from:
        domain.append((field, ">=", date_from))
    if date_to:
        domain.append((field, "<=", date_to))
    return domain


def register(mcp, client: OdooClient) -> None:

    async def invoices(move_type: str, partner_id, pending, date_from, date_to, limit):
        domain = [("move_type", "=", move_type)] + date_domain("invoice_date", date_from, date_to)
        if partner_id:
            domain.append(("partner_id", "=", partner_id))
        if pending:
            domain += [("state", "=", "posted"), ("payment_state", "in", ["not_paid", "partial"])]
        rows = await client.search_read("account.move", domain, INVOICE_FIELDS, limit=limit)
        return [format_invoice(row) for row in rows]

    async def with_lines(moves: List[Dict[str, Any]], lines: Optional[list] = None) -> List[Dict[str, Any]]:
        """Journal entries with all their lines, fetched in one query."""
        if lines is None:
            lines = await client.search_read(
                "account.move.line", [("move_id", "in", [m["id"] for m in moves])], LINE_FIELDS + ["move_id"]
            ) if moves else []
        result = []
        for move in moves:
            own = [line for line in lines if line["move_id"][0] == move["id"]]
            result.append({
                "id": move["id"],
                "name": move["name"],
                "date": move["date"],
                "reference": move["ref"] or "",
                "journal": (ref(move["journal_id"]) or {}).get("name", ""),
                "state": move["state"],
                "lines": own,
                "total_debit": round(sum(line["debit"] for line in own), 2),
                "total_credit": round(sum(line["credit"] for line in own), 2),
            })
        return result

    async def account_ids(number: str) -> List[int]:
        ids = await client.execute_kw("account.account", "search", [[("code", "=like", f"{number}%")]])
        if not ids:
            raise ValueError(f"No account code starts with {number}")
        return ids

    @mcp.tool()
    async def list_vendor_bills(partner_id: Optional[int] = None, pending: bool = False,
                                date_from: Optional[str] = None, date_to: Optional[str] = None,
                                limit: int = 100) -> List[Dict[str, Any]]:
        """List vendor bills. pending=True keeps posted bills still owed. Dates are YYYY-MM-DD."""
        return await invoices("in_invoice", partner_id, pending, date_from, date_to, limit)

    @mcp.tool()
    async def list_customer_invoices(partner_id: Optional[int] = None, pending: bool = False,
                                     date_from: Optional[str] = None, date_to: Optional[str] = None,
                                     limit: int = 100) -> List[Dict[str, Any]]:
        """List customer invoices. pending=True keeps posted invoices still owed. Dates are YYYY-MM-DD."""
        return await invoices("out_invoice", partner_id, pending, date_from, date_to, limit)

    @mcp.tool()
    async def get_invoice_details(invoice_id: int) -> Dict[str, Any]:
        """One invoice or vendor bill with its lines."""
        headers = await client.search_read("account.move", [("id", "=", invoice_id)],
                                           INVOICE_FIELDS + ["ref", "narration", "invoice_origin"])
        if not headers:
            raise ValueError(f"Invoice with ID {invoice_id} not found")
        lines = await client.search_read(
            "account.move.line", [("move_id", "=", invoice_id), ("display_type", "=", "product")],
            ["name", "quantity", "price_unit", "price_subtotal", "price_total", "product_id", "account_id", "tax_ids"])
        header = headers[0]
        return {**format_invoice(header), "reference": header["ref"] or "", "origin": header["invoice_origin"] or "",
                "lines": lines}

    @mcp.tool()
    async def list_payments(partner_id: Optional[int] = None, date_from: Optional[str] = None,
                            date_to: Optional[str] = None, limit: int = 100,
                            invoice_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """List payments, or the payments matched to one invoice (invoice_id). Dates are YYYY-MM-DD."""
        if invoice_id:
            return (await matches_for_invoices(client, [invoice_id]))[invoice_id]["payments"]
        domain = date_domain("date", date_from, date_to)
        if partner_id:
            domain.append(("partner_id", "=", partner_id))
        rows = await client.search_read("account.payment", domain, PAYMENT_FIELDS, limit=limit)
        return [format_payment(row) for row in rows]

    @mcp.tool()
    async def reconcile_invoices_and_payments(date_from: Optional[str] = None, date_to: Optional[str] = None,
                                              limit: int = 50) -> List[Dict[str, Any]]:
        """Report, for each posted invoice and bill, what Odoo has matched against it and what is still owed.

        It only reports: it never reconciles anything in Odoo. Dates are YYYY-MM-DD (invoice date).
        """
        domain = [("move_type", "in", INVOICE_TYPES), ("state", "=", "posted")]
        domain += date_domain("invoice_date", date_from, date_to)
        rows = await client.search_read("account.move", domain, INVOICE_FIELDS, limit=limit)
        matches = await matches_for_invoices(client, [row["id"] for row in rows])
        report = []
        for row in rows:
            data = format_invoice(row)
            data.update(matches[row["id"]])
            data["outstanding"] = row["amount_residual"]
            data["total_paid"] = round(row["amount_total"] - row["amount_residual"], 2)
            data["is_reconciled"] = row["payment_state"] == "paid"
            report.append(data)
        return report

    @mcp.tool()
    async def list_accounting_entries(date_from: Optional[str] = None, date_to: Optional[str] = None,
                                      limit: int = 100) -> List[Dict[str, Any]]:
        """Miscellaneous journal entries (not invoices) with their lines. Dates are YYYY-MM-DD."""
        domain = [("move_type", "=", "entry")] + date_domain("date", date_from, date_to)
        moves = await client.search_read("account.move", domain,
                                         ["name", "date", "ref", "journal_id", "state"], limit=limit)
        return await with_lines(moves)

    @mcp.tool()
    async def find_entries_by_account(account_number: str, date_from: Optional[str] = None,
                                      date_to: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Entries touching accounts whose code starts with account_number (e.g. "572", "400")."""
        domain = [("account_id", "in", await account_ids(account_number))] + date_domain("date", date_from, date_to)
        lines = await client.search_read("account.move.line", domain, ["move_id"], limit=limit)
        ids = sorted({line["move_id"][0] for line in lines})
        moves = await client.read("account.move", ids, ["name", "date", "ref", "journal_id", "state"])
        return await with_lines(moves)

    @mcp.tool()
    async def trace_account_flow(from_account: str, to_account: str, date_from: Optional[str] = None,
                                 date_to: Optional[str] = None, limit: int = 10) -> Dict[str, Any]:
        """Entries that move money between two account code prefixes (e.g. from "572" to "400").

        Direct relations have both accounts in one entry. Indirect ones share the partner.
        """
        source, target = await account_ids(from_account), await account_ids(to_account)
        period = date_domain("date", date_from, date_to)
        from_lines = await client.search_read("account.move.line", [("account_id", "in", source)] + period,
                                              ["move_id", "partner_id"], limit=100)
        from_moves = sorted({line["move_id"][0] for line in from_lines})
        to_lines = await client.search_read("account.move.line", [("account_id", "in", target)] + period,
                                            ["move_id", "partner_id"], limit=100)

        direct_ids = sorted({line["move_id"][0] for line in to_lines if line["move_id"][0] in from_moves})[:limit]
        partners = {}
        for line in from_lines:
            if line["partner_id"]:
                partners.setdefault(line["partner_id"][0], set()).add(line["move_id"][0])
        indirect = {}
        for line in to_lines:
            move_id = line["move_id"][0]
            if move_id not in from_moves and line["partner_id"] and line["partner_id"][0] in partners:
                indirect[move_id] = (line["partner_id"], sorted(partners[line["partner_id"][0]]))
        indirect_ids = sorted(indirect)[: max(limit - len(direct_ids), 0)]

        fields = ["name", "date", "ref", "journal_id", "state"]
        direct = await with_lines(await client.read("account.move", direct_ids, fields))
        related = await with_lines(await client.read("account.move", indirect_ids, fields))
        for move in related:
            partner, sources = indirect[move["id"]]
            move.update(partner=partner[1], related_from_moves=sources)
        return {"from_account": from_account, "to_account": to_account,
                "direct_relations": direct, "indirect_relations": related}
