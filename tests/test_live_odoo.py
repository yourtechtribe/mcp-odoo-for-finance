"""Against a real Odoo from scripts/lab.sh, with invented data.

    scripts/lab.sh up 19 && ODOO_LAB_URL=http://127.0.0.1:8019 pytest tests/test_live_odoo.py

Skipped unless ODOO_LAB_URL is set. The data is created with a separate XML-RPC connection:
the server under test cannot write.
"""
import os
import uuid
import xmlrpc.client

import pytest

from tests.helpers import payload, run_session

URL = os.environ.get("ODOO_LAB_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set ODOO_LAB_URL to run against a lab Odoo")

ENV = {"ODOO_URL": URL or "", "ODOO_DB": "lab", "ODOO_USERNAME": "admin", "ODOO_PASSWORD": "admin"}


@pytest.fixture(scope="module")
def data():
    uid = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/common").authenticate("lab", "admin", "admin", {})
    models = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/object", allow_none=True)

    def odoo(model, method, *args, **kwargs):
        return models.execute_kw("lab", uid, "admin", model, method, list(args), kwargs)

    tag = uuid.uuid4().hex[:8]
    supplier = odoo("res.partner", "create", {"name": f"Invented Supplier {tag}", "is_company": True,
                                              "supplier_rank": 1})
    customer = odoo("res.partner", "create", {"name": f"Invented Customer {tag}", "is_company": True,
                                              "customer_rank": 1})

    def invoice(move_type, partner, amount, post=True):
        move = odoo("account.move", "create", {
            "move_type": move_type, "partner_id": partner, "invoice_date": "2026-03-01",
            "invoice_line_ids": [(0, 0, {"name": "Invented service", "quantity": 1, "price_unit": amount,
                                         "tax_ids": [(6, 0, [])]})]})
        if post:
            odoo("account.move", "action_post", [move])
        return move

    bank = odoo("account.journal", "search", [("type", "=", "bank")], limit=1)[0]

    def pay(move, amount):
        context = {"active_model": "account.move", "active_ids": [move]}
        wizard = odoo("account.payment.register", "create", {"amount": amount, "journal_id": bank}, context=context)
        odoo("account.payment.register", "action_create_payments", [wizard], context=context)

    partly = invoice("in_invoice", supplier, 300)
    pay(partly, 100)
    paid = invoice("out_invoice", customer, 500)
    pay(paid, 500)
    credited = invoice("out_invoice", customer, 80)
    refund = invoice("out_refund", customer, 80)
    lines = odoo("account.move.line", "search",
                 [("move_id", "in", [credited, refund]), ("account_type", "=", "asset_receivable")])
    try:
        odoo("account.move.line", "reconcile", lines)
    except xmlrpc.client.Fault as fault:  # reconcile returns None on some versions
        if "cannot marshal None" not in fault.faultString:
            raise
    return {"supplier": supplier, "customer": customer, "partly": partly, "paid": paid, "credited": credited,
            "draft": invoice("in_invoice", supplier, 50, post=False)}


def call(tool, **arguments):
    result, _ = run_session(ENV, lambda s: s.call_tool(tool, arguments), timeout=60)
    value = payload(result) if result.content else []
    return value


def as_list(value):
    return value if isinstance(value, list) else [value]


def test_pending_vendor_bills(data):
    bills = as_list(call("list_vendor_bills", partner_id=data["supplier"], pending=True))
    assert [(b["id"], b["amount_residual"]) for b in bills] == [(data["partly"], 200.0)]


def test_reconciliation_report(data):
    report = {r["id"]: r for r in as_list(call("reconcile_invoices_and_payments", limit=1000))}
    assert data["draft"] not in report

    partly = report[data["partly"]]
    assert [p["amount"] for p in partly["payments"]] == [100.0]
    assert partly["is_reconciled"] is False

    assert [p["amount"] for p in report[data["paid"]]["payments"]] == [500.0]

    credited = report[data["credited"]]
    assert credited["payments"] == []
    assert [e["matched_amount_company_currency"] for e in credited["other_entries"]] == [80.0]


def test_payments_and_details(data):
    assert [p["amount"] for p in as_list(call("list_payments", invoice_id=data["partly"]))] == [100.0]
    assert [line["name"] for line in call("get_invoice_details", invoice_id=data["partly"])["lines"]] == [
        "Invented service"]
    assert as_list(call("list_payments", partner_id=data["supplier"]))[0]["amount"] == 100.0


def test_partners_and_journal_entries(data):
    assert as_list(call("list_suppliers", name="Invented Supplier"))
    assert as_list(call("list_customers", name="Invented Customer"))
    entries = as_list(call("list_accounting_entries", limit=5))
    assert all(e["total_debit"] == e["total_credit"] for e in entries if e)
    receivable = as_list(call("find_entries_by_account", account_number="1", limit=5))
    assert receivable and receivable[0]["lines"]
    flow = call("trace_account_flow", from_account="1", to_account="2")
    assert set(flow) == {"from_account", "to_account", "direct_relations", "indirect_relations"}
    result, _ = run_session(ENV, lambda s: s.read_resource(f"resource://partners/{data['supplier']}"), timeout=60)
    assert "Invented Supplier" in result.contents[0].text
