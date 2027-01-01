# MCP Odoo for Finance

A read-only [MCP](https://modelcontextprotocol.io) server that lets an AI agent answer accounting questions from your Odoo:

- Which vendor bills and customer invoices are still owed?
- What has been matched against each invoice: which payments, which credit notes or manual entries?
- Which entries touch account 572, and how does money flow from one account to another?

It only reads. It cannot create, change, post or reconcile anything: the Odoo client refuses every model method except `search`, `search_read`, `search_count`, `read` and `fields_get`, before the request leaves your machine.

## Install

Python 3.10 or newer.

```bash
git clone https://github.com/yourtechtribe/mcp-odoo-for-finance.git
cd mcp-odoo-for-finance
python3 -m venv .venv
.venv/bin/pip install .
```

## Configure

Environment variables, or a `.env` file in the directory you start the server from:

| Variable | |
|---|---|
| `ODOO_URL` | `https://your-odoo.example.com` |
| `ODOO_DB` | database name |
| `ODOO_USERNAME` | login |
| `ODOO_API_KEY` or `ODOO_PASSWORD` | an API key is preferred |

Use a dedicated Odoo user with read-only accounting access, so Odoo enforces the limit as well.

## Use

With an MCP client that starts local servers (stdio, the default):

```json
{
  "mcpServers": {
    "odoo": {
      "command": "/absolute/path/to/mcp-odoo-for-finance/.venv/bin/mcp-odoo",
      "env": {
        "ODOO_URL": "https://your-odoo.example.com",
        "ODOO_DB": "your_database",
        "ODOO_USERNAME": "reader@example.com",
        "ODOO_API_KEY": "..."
      }
    }
  }
}
```

Over HTTP: `mcp-odoo --transport streamable-http` (or `sse`) listens on `127.0.0.1:8080`.

**The server has no authentication.** Anyone who can reach the port can read your accounting. It refuses to listen on any other address unless you set `ODOO_MCP_ALLOW_REMOTE=true`; do that only behind a proxy or network that authenticates.

## Tools

| Tool | What it returns |
|---|---|
| `list_vendor_bills`, `list_customer_invoices` | invoices by partner and date; `pending=true` for posted ones still owed |
| `get_invoice_details` | one invoice with its lines |
| `list_payments` | payments, or those matched to one invoice |
| `reconcile_invoices_and_payments` | a report per posted invoice: matched payments, other matched entries, paid and outstanding |
| `list_accounting_entries` | miscellaneous journal entries |
| `find_entries_by_account` | entries touching an account code prefix |
| `trace_account_flow` | entries linking two account code prefixes, directly or through a partner |
| `list_suppliers`, `list_customers` | partners |
| `odoo_version` | connection check |

Resources: `resource://partners` and `resource://partners/{partner_id}`.

"Matched" comes from Odoo's own reconciliation records (`account.partial.reconcile`): the server does not guess by amount or date. `matched_amount_company_currency` is in the company currency.

## Tested with

Odoo Community 17, 18 and 19, with invented data from `scripts/lab.sh`. Other versions and Enterprise have not been tested.

## Develop

```bash
.venv/bin/pip install -e ".[test]"
.venv/bin/pytest                      # against an in-memory fake Odoo

scripts/lab.sh up 19                  # disposable real Odoo (podman; RUNTIME=docker for Docker)
ODOO_LAB_URL=http://127.0.0.1:8019 .venv/bin/pytest tests/test_live_odoo.py
scripts/lab.sh down 19
```

## License

MIT, see [LICENSE](LICENSE).

## Author

Albert Gil López · [LinkedIn](https://www.linkedin.com/in/albertgilopez/) · albert.gil@yourtechtribe.com
