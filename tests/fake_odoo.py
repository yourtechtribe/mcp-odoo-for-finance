"""A tiny in-memory Odoo speaking XML-RPC, strict about field names like the real one."""
import fnmatch
import threading
from xmlrpc.client import Fault
from xmlrpc.server import SimpleXMLRPCDispatcher, SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

PASSWORD = "invented-secret-9f3a"

FIELDS = {
    "account.move": ["name", "move_type", "state", "payment_state", "amount_total", "amount_residual",
                     "invoice_date", "invoice_date_due", "date", "ref", "narration", "invoice_origin",
                     "partner_id", "currency_id", "journal_id"],
    "account.move.line": ["name", "move_id", "display_type", "quantity", "price_unit", "price_subtotal",
                          "price_total", "product_id", "account_id", "tax_ids", "partner_id", "debit",
                          "credit", "balance", "matching_number", "date", "journal_id", "ref",
                          "account_type", "matched_debit_ids", "matched_credit_ids", "full_reconcile_id"],
    "account.partial.reconcile": ["debit_move_id", "credit_move_id", "amount", "max_date"],
    "account.payment": ["name", "amount", "date", "state", "payment_type", "partner_id", "journal_id",
                        "currency_id", "payment_method_id", "move_id", "reconciled_invoice_ids"],
    "account.account": ["code", "name"],
    "res.partner": ["name", "vat", "email", "phone", "street", "city", "zip", "country_id", "category_id",
                    "supplier_rank", "customer_rank", "is_company", "child_ids", "function"],
    "res.partner.category": ["name"],
}
# Computed and not stored in real Odoo: a domain on them cannot be searched.
UNSEARCHABLE = {("account.payment", "reconciled_invoice_ids")}

EUR = [1, "EUR"]
ACME = [10, "Acme Supplies (invented)"]
DATA = {
    "account.move": [
        {"id": 1, "name": "BILL/2026/0001", "move_type": "in_invoice", "state": "posted",
         "payment_state": "partial", "amount_total": 121.0, "amount_residual": 71.0,
         "invoice_date": "2026-03-01", "date": "2026-03-01", "partner_id": ACME, "currency_id": EUR},
        {"id": 2, "name": "BILL/2026/0002", "move_type": "in_invoice", "state": "draft",
         "payment_state": "not_paid", "amount_total": 50.0, "amount_residual": 50.0,
         "invoice_date": "2026-03-02", "date": "2026-03-02", "partner_id": ACME, "currency_id": EUR},
    ],
    "account.move.line": [
        {"id": 100, "move_id": [1, "BILL/2026/0001"], "display_type": "product", "name": "Paper",
         "quantity": 1.0, "price_unit": 100.0, "price_subtotal": 100.0, "price_total": 121.0},
        {"id": 101, "move_id": [1, "BILL/2026/0001"], "display_type": "payment_term", "name": "Payable",
         "account_type": "liability_payable", "matched_debit_ids": [500], "matched_credit_ids": []},
        {"id": 200, "move_id": [3, "PBNK/2026/0001"], "display_type": "product", "name": "Bank out",
         "account_type": "liability_payable", "matched_debit_ids": [], "matched_credit_ids": [500]},
    ],
    "account.partial.reconcile": [
        {"id": 500, "debit_move_id": [200, "x"], "credit_move_id": [101, "y"], "amount": 50.0, "max_date": "2026-03-10"},
    ],
    "account.payment": [
        {"id": 7, "name": "PAY/0001", "amount": 50.0, "date": "2026-03-10", "state": "paid",
         "payment_type": "outbound", "partner_id": ACME, "move_id": [3, "PBNK/2026/0001"],
         "reconciled_invoice_ids": [1]},
        {"id": 8, "name": "PAY/0002", "amount": 999.0, "date": "2026-03-11", "state": "paid",
         "payment_type": "outbound", "partner_id": ACME, "move_id": [4, "PBNK/2026/0002"],
         "reconciled_invoice_ids": []},
    ],
    "res.partner": [
        {"id": 10, "name": "Acme Supplies (invented)", "supplier_rank": 1, "customer_rank": 0,
         "is_company": True, "category_id": [3], "child_ids": []},
    ],
    "res.partner.category": [{"id": 3, "name": "Office"}],
    "account.account": [{"id": 40, "code": "400000", "name": "Suppliers"}],
}


def _value(record, field):
    value = record.get(field, False)
    return value[0] if isinstance(value, list) and len(value) == 2 and isinstance(value[1], str) else value


def _matches(model, record, domain):
    for field, op, wanted in domain:
        if field != "id" and field not in FIELDS[model]:
            raise Fault(1, f"ValueError: Invalid field {model}.{field} in leaf")
        if (model, field) in UNSEARCHABLE:
            raise Fault(1, f"ValueError: Non-stored field {model}.{field} cannot be searched")
        value = _value(record, field)
        if op == "=":
            ok = value == wanted
        elif op == "!=":
            ok = value != wanted
        elif op == "in":
            ok = value in wanted
        elif op in (">=", "<="):
            ok = bool(value) and (value >= wanted if op == ">=" else value <= wanted)
        elif op == "=like":
            ok = fnmatch.fnmatch(str(value), wanted.replace("%", "*"))
        elif op in ("like", "ilike"):
            ok = wanted.lower() in str(value).lower()
        else:
            raise Fault(1, f"unsupported operator {op}")
        if not ok:
            return False
    return True


class FakeOdoo:
    def __init__(self):
        self.calls = []

    def version(self):
        return {"server_version": "18.0-fake"}

    def authenticate(self, db, user, password, _env):
        return 2 if password == PASSWORD else False

    def execute_kw(self, db, uid, password, model, method, args, kwargs=None):
        kwargs = kwargs or {}
        self.calls.append((model, method))
        if method == "fields_get":
            return {name: {"type": "char"} for name in FIELDS.get(model, [])}
        if model not in DATA:
            raise Fault(1, f"KeyError: {model}")
        rows = DATA[model]
        if method in ("search", "search_read", "search_count"):
            rows = [r for r in rows if _matches(model, r, args[0] if args else [])]
            rows = rows[: kwargs.get("limit") or len(rows)]
            if method == "search":
                return [r["id"] for r in rows]
            if method == "search_count":
                return len(rows)
        elif method == "read":
            ids = args[0] if isinstance(args[0], list) else [args[0]]
            rows = [r for r in rows if r["id"] in ids]
        else:
            raise Fault(1, f"WRITE EXECUTED {model}.{method}")
        fields = kwargs.get("fields") or FIELDS[model]
        for name in fields:
            if name != "id" and name not in FIELDS[model]:
                raise Fault(1, f"ValueError: Invalid field '{name}' on model '{model}'")
        return [{"id": r["id"], **{f: r.get(f, False) for f in fields}} for r in rows]


class _Handler(SimpleXMLRPCRequestHandler):
    rpc_paths = ("/xmlrpc/2/common", "/xmlrpc/2/object")

    def log_message(self, *args):
        pass


def start():
    """Serve a FakeOdoo on a free localhost port. Returns (url, fake, server)."""
    server = SimpleXMLRPCServer(("127.0.0.1", 0), requestHandler=_Handler, allow_none=True, logRequests=False)
    fake = FakeOdoo()
    server.register_instance(fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", fake, server
