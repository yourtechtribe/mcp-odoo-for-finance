import os
import subprocess
import sys

import anyio
import pytest

from tests import fake_odoo
from tests.helpers import payload, run_session


@pytest.fixture(scope="module")
def odoo():
    url, fake, server = fake_odoo.start()
    yield url, fake
    server.shutdown()


@pytest.fixture
def env(odoo):
    return {"ODOO_URL": odoo[0], "ODOO_DB": "lab", "ODOO_USERNAME": "reader", "ODOO_PASSWORD": fake_odoo.PASSWORD}


def call(env, tool, **arguments):
    result, _ = run_session(env, lambda s: s.call_tool(tool, arguments))
    return payload(result)


def test_default_start_is_stdio(env):
    result, _ = run_session(env, lambda s: s.list_tools())
    assert "reconcile_invoices_and_payments" in {t.name for t in result.tools}


def test_default_http_host_is_loopback(env):
    clean = {k: v for k, v in {**os.environ, **env}.items() if k not in ("HOST",)}
    out = subprocess.run(
        [sys.executable, "-c", "from mcp_odoo_public.config import config; print(config.server.host)"],
        env=clean, capture_output=True, text=True, timeout=20, check=True)
    assert out.stdout.strip() == "127.0.0.1"


def test_exposing_to_the_network_is_refused_without_opt_in(env):
    out = subprocess.run(
        [sys.executable, "-m", "mcp_odoo_public", "--transport", "sse", "--host", "0.0.0.0", "--port", "0"],
        env={**os.environ, **env}, capture_output=True, text=True, timeout=20)
    assert out.returncode != 0
    assert "ODOO_MCP_ALLOW_REMOTE" in out.stderr


def test_write_methods_are_refused_before_reaching_odoo(odoo, env, monkeypatch):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    from mcp_odoo_public.odoo.client import OdooClient

    client = OdooClient(url=env["ODOO_URL"], database="lab", username="reader", password=fake_odoo.PASSWORD)
    for method in ("write", "create", "unlink", "action_post", "js_assign_outstanding_line"):
        with pytest.raises(Exception, match="read-only"):
            anyio.run(client.execute_kw, "account.move", method, [[1]])
        assert ("account.move", method) not in odoo[1].calls


def test_password_never_reaches_the_logs(env):
    result, stderr = run_session(env, lambda s: s.call_tool("odoo_version", {}))
    assert "18.0-fake" in result.content[0].text
    assert fake_odoo.PASSWORD not in stderr


def test_pending_bills_leave_out_drafts(env):
    bills = call(env, "list_vendor_bills", pending=True)
    bills = bills if isinstance(bills, list) else [bills]
    assert [b["name"] for b in bills] == ["BILL/2026/0001"]


def test_invoice_details_returns_product_lines(env):
    invoice = call(env, "get_invoice_details", invoice_id=1)
    assert [line["name"] for line in invoice["lines"]] == ["Paper"]


def test_reconciliation_uses_what_odoo_actually_matched(env):
    report = call(env, "reconcile_invoices_and_payments")
    report = report if isinstance(report, list) else [report]
    bill = next(r for r in report if r["name"] == "BILL/2026/0001")
    assert [p["name"] for p in bill["payments"]] == ["PAY/0001"]
    assert bill["total_paid"] == 50.0
    assert bill["outstanding"] == 71.0
    assert bill["is_reconciled"] is False


def test_payments_of_one_invoice(env):
    payments = call(env, "list_payments", invoice_id=1)
    payments = payments if isinstance(payments, list) else [payments]
    assert [p["name"] for p in payments] == ["PAY/0001"]


def test_suppliers_with_tags(env):
    suppliers = call(env, "list_suppliers")
    suppliers = suppliers if isinstance(suppliers, list) else [suppliers]
    assert suppliers[0]["categories"] == [{"id": 3, "name": "Office"}]


def test_partners_resource(env):
    result, _ = run_session(env, lambda s: s.read_resource("resource://partners"))
    assert "Acme Supplies" in result.contents[0].text
    assert "Error" not in result.contents[0].text
