"""Which payments settle which invoice, as recorded by Odoo itself."""
from typing import Any, Dict, List

from ..odoo.client import OdooClient

PAYMENT_FIELDS = ["name", "amount", "date", "state", "payment_type", "partner_id", "journal_id", "currency_id"]
RECEIVABLE_PAYABLE = ("asset_receivable", "liability_payable")


def ref(value):
    """A many2one comes as [id, name] or False."""
    return {"id": value[0], "name": value[1]} if value else None


async def matches_for_invoices(client: OdooClient, invoice_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """For each invoice: its payments and every reconciliation entry that reduced what is owed.

    Reads account.partial.reconcile, so partial payments count for the matched amount only and credit
    notes or manual entries show up as what they are. Odoo 18+ can also link a payment to an invoice
    without a journal entry yet (`matched_payment_ids`); those are listed as pending bank matching.
    """
    result = {i: {"payments": [], "other_entries": []} for i in invoice_ids}
    if not invoice_ids:
        return result

    lines = await client.search_read(
        "account.move.line",
        [("move_id", "in", invoice_ids), ("account_type", "in", list(RECEIVABLE_PAYABLE))],
        ["move_id", "matched_debit_ids", "matched_credit_ids"])
    own_lines = {line["id"]: line["move_id"][0] for line in lines}
    partial_ids = sorted({p for line in lines for p in line["matched_debit_ids"] + line["matched_credit_ids"]})
    partials = await client.read("account.partial.reconcile", partial_ids,
                                 ["debit_move_id", "credit_move_id", "amount", "max_date"])

    # For each partial, the side that is not the invoice is the counterpart line.
    pairs = []
    for partial in partials:
        debit, credit = partial["debit_move_id"][0], partial["credit_move_id"][0]
        for own, other in ((debit, credit), (credit, debit)):
            if own in own_lines:
                pairs.append((own_lines[own], other, partial))
    counterpart = await client.read("account.move.line", sorted({other for _, other, _ in pairs}), ["move_id"])
    move_of_line = {line["id"]: line["move_id"] for line in counterpart}

    move_ids = sorted({m[0] for m in move_of_line.values()})
    payments = await client.search_read("account.payment", [("move_id", "in", move_ids)],
                                        PAYMENT_FIELDS + ["move_id"]) if move_ids else []
    payment_of_move = {p["move_id"][0]: p for p in payments}

    for invoice_id, other, partial in pairs:
        move = move_of_line[other]
        # partial.amount is in company currency.
        entry = {"matched_amount_company_currency": partial["amount"], "matched_on": partial["max_date"]}
        payment = payment_of_move.get(move[0])
        if payment:
            result[invoice_id]["payments"].append({**format_payment(payment), **entry})
        else:
            result[invoice_id]["other_entries"].append({"entry": ref(move), **entry})

    if await client.has_field("account.move", "matched_payment_ids"):
        moves = await client.read("account.move", invoice_ids, ["matched_payment_ids"])
        linked = sorted({p for m in moves for p in m["matched_payment_ids"]})
        by_id = {p["id"]: p for p in await client.read("account.payment", linked, PAYMENT_FIELDS)}
        for move in moves:
            seen = {p["id"] for p in result[move["id"]]["payments"]}
            for payment_id in move["matched_payment_ids"]:
                if payment_id not in seen and by_id[payment_id]["state"] not in ("draft", "canceled", "rejected"):
                    result[move["id"]]["payments"].append(
                        {**format_payment(by_id[payment_id]), "matched_amount_company_currency": None,
                         "matched_on": None, "pending_bank_matching": True})
    return result


def format_payment(payment: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": payment["id"],
        "name": payment["name"],
        "amount": payment["amount"],
        "date": payment["date"],
        "state": payment["state"],
        "payment_type": payment["payment_type"],
        "partner": ref(payment["partner_id"]),
        "journal": (ref(payment.get("journal_id")) or {}).get("name", ""),
        "currency": (ref(payment.get("currency_id")) or {}).get("name", ""),
    }
