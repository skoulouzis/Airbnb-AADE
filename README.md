# Airbnb Email Reservation Extractor

This project parses email messages from Airbnb and extracts:

- guest name
- reservation check-in and check-out dates
- paid amount
- currency

The reservation importer reads MX Forwarder or Gmail emails and saves parsed
reservations into a TinyDB database.

## Quick start (all scripts)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

Run any script from the repository root:

- Reservation import (MX Forwarder/Gmail): `python main.py ...`
- AADE short-term letting declaration: `python run_aade_declaration.py`
- AADE climate resilience declaration: `python run_climate_resilience_tax_declaration.py`
- MX Forwarder message reader: `python -m srevices.mx_forwarder_reader ...`

## Run the demo

```bash
python main.py --month 5 --year 2025
```

By default, extracted reservations are stored in `reservations_db.json` inside the `reservations` TinyDB table.

## Parse your own emails

Create a JSON file containing either:

- a list of email objects, or
- an object with an `emails` key that contains the list

Each email object can include keys like:

- `from`
- `subject`
- `body`
- `text`
- `date`
- `received_at`

Example:

```json
[
  {
    "from": "Airbnb <no-reply@airbnb.com>",
    "subject": "Reservation confirmed",
    "body": "Check-in: June 10, 2026\nCheck-out: June 15, 2026\nTotal paid: $1,245.67\nGuest: Jane Doe"
  }
]
```

Airbnb cancellation emails with the subject `Canceled: Reservation` are also included when downloading from Gmail.

Then run:

```bash
python main.py emails.json
```

## Import from Gmail

Create Google OAuth client credentials with Gmail API access, then run:

```bash
python main.py --source gmail --credentials credentials.json --token gmail-token.json --year 2026 --month 12
```

The first run opens a browser for sign-in and saves the OAuth token. Use a
different token file from the MX Forwarder API key file. The importer supports
direct and forwarded confirmations and cancellations; `--query` accepts Gmail
search syntax. The selected month uses UTC boundaries, and `--max-results`
limits candidates downloaded before local subject and sender checks.

## Read MX Forwarder emails

Create an API key in the MX Forwarder dashboard and either set it in your
environment or save it in `token.json` as `{"api_key": "your_api_key"}`. Do not
commit real credentials. The reader loads the configured `token_path` (default
`token.json`) and falls back to `MX_FORWARDER_API_KEY` if that file is missing.

The MX Forwarder reader is a Python API, not a standalone command-line program.
To import Airbnb reservations, use the project importer:

```bash
export MX_FORWARDER_API_KEY="your_api_key"
python main.py --year 2026 --month 12 --max-results 100
```

To retrieve raw MX Forwarder messages from Python, use `MXForwarder`
directly. The key is sent as a Bearer token, and the reader follows API
pagination up to `max_results`:

```python
from srevices.mx_forwarder_reader import MXForwarder

reader = MXForwarder()  # Reads token.json, or MX_FORWARDER_API_KEY if missing.
messages = reader.list_messages(
    max_results=20,
    address_id="your_address_id",
    query="reservation",
    from_="sender@example.com",
    after="2026-01-01T00:00:00Z",
    unread=True,
    include_bodies=False,
)
message = reader.get_message("your_email_id")
```

List filters can be combined: `address_id`, `tag`, `tag_prefix`, `to`,
`from_`, `subject`, `after`, `before`, `has_attachments`, `unread`, and
`kind` (`"test"` or `"forward"`). Times are ISO-8601 or epoch milliseconds.
Tags and tag prefixes must match `^[a-z0-9._-]{1,64}$`. Recipient matching
includes the envelope and the first 4 KB of To/Cc addresses; sender matching
includes the From address and envelope sender. Subject matching ignores ASCII
case.

`query` searches the subject, sender, recipient and the first 1 KB of the
plain-text body (or whitespace-collapsed HTML text if no text part exists).
Up to four words may end in `*`, each with at least three preceding characters.
Invalid queries, tags and times are reported by the API. Set `include_bodies`
to `False` to omit bodies and headers, returning snippets while retaining codes
and links. The `cursor` option accepts an API cursor, including legacy
received-at cursors.

It reads only the authenticated account's stored messages, not sub-account
messages; configure the address to retain email content
and note that the service's plan retention limits apply. The MX Forwarder search
syntax differs from Gmail's.

To import direct or forwarded Airbnb confirmations and cancellations:

```bash
python main.py --token token.json --year 2026 --month 12 --max-results 100
```

The month filters when MX Forwarder received the message, in UTC, not the
original message date or stay dates. The importer searches subjects containing
`Reservation` and checks the outer sender or a forwarded `From:` line for an
Airbnb address. `--query` adds an MX Forwarder full-text filter; searches only
cover the first 1 KB of the body. `--max-results` limits candidates downloaded
before the local confirmation/cancellation and sender checks.

## Add an email account type

Both `GmailReader` and `MXForwarder` implement the `Email` abstract class in
`srevices.email_reader`. New account types can subclass it and implement
`list_messages(query=..., max_results=...)`, `get_message(id)` and
`send_notification(subject, text, to=...)`. Query syntax, extra filters, default
limits, message fields, and recipients are provider-specific.
`MXForwarder` takes a test inbox's local part as `to`; `GmailReader` is read-only
and raises `NotImplementedError`.

## Monthly workflow

Import reservations with `main.py`, then preview a month and run it:

```bash
python run_workflow.py --year 2026 --month 5 --section G2 --size 95 \
  --businesses 1 --rooms 1 --beds 4 --used-rooms 1 --dry-run
```

Remove `--dry-run` to open the browser. The workflow:

1. Saves an AADE short-term letting **draft** for each non-canceled reservation
   that checks out in the month, using the host payout as the total rent.
   Saved reservations are marked in TinyDB and skipped next time
   (`--redeclare` overrides this).
2. Adds up the nights that fall in the month, splitting stays that cross two
   months, and **temporarily saves** them as daily uses in the climate
   resilience tax form.

Nothing is finally submitted. Credentials and `property_id` come from
`aade_credentials_secret.json`. Use `--skip-aade` or `--skip-climate` to run one step.

Every run except `--dry-run` ends by posting a `SUCCESS` or `FAILURE` message to
the MX Forwarder test inbox `hub-pzq68` (`--notify-inbox`), using the API key in
`mx-forwarder_credentials_secret.json` (`--mx-token`). MX Forwarder stores it
without emailing anyone, and deletes it after the plan's test retention.
The message lists the reservation IDs and dates that succeeded, failed, or were
not attempted. A failed stay declaration does not stop the remaining ones.

## Run tests

```bash
python -m unittest discover -s tests
```

## AADE declaration automation

To open the climate resilience tax declaration for November 2026:

```bash
python run_climate_resilience_tax_declaration.py --month 11 --action submit
```

The runner clicks the period's `Υποβολή` action and keeps the browser open
until you press Enter. `--action submit` opens the form without saving or
finalizing it.

To also fill one section of the form, choose it with `--section` and pass values:

```bash
python run_climate_resilience_tax_declaration.py --month 11 --action submit \
  --section G2 --size 95 --businesses 1 --rooms 1 --beds 4 --used-rooms 1 \
  --daily-uses 10 --free-daily-uses 0
```

| `--section` | Form section | Daily uses also need |
|---|---|---|
| `A` | Α. Ξενοδοχεία (page 1) | `--stars 1-2\|3\|4\|5` |
| `B` | Β. Ενοικιαζόμενα δωμάτια | |
| `G1` | Γ.1 Δωμάτια - διαμερίσματα | |
| `G2` | Γ.2 Μονοκατοικίες | `--size <m²>` |
| `D` | Δ. Βίλες | |
| `E` | Ε. Τουριστικές κατοικίες | `--size <m²>` |

A size above 80 m² uses the "> 80" row; otherwise the "< 80" row.
The page calculates taxable days and amounts.

Use `--action temporary_save` instead of `--action submit` to click
`Πρ. Αποθήκευση` after filling. Review the resulting page for confirmation;
this does not finalize the declaration.

Credentials are read from
`aade_credentials_secret.json` by default; use `--credentials-file` to choose
another file. Run the script with `--help` for all options. Passing a password
on the command line can expose it to other users and shell history.

The project includes `srevices/aade_declaration.py` to automate TAXISnet short-term letting declarations.

Use the helper runner (credentials from environment variables):

```bash
AADE_USERNAME="your_username" \
AADE_PASSWORD="your_password" \
AADE_PROPERTY_ID="0000" \
AADE_SCREENSHOTS=true \
AADE_SCREENSHOTS_DIR="aade_screenshots" \
python run_aade_declaration.py
```

To perform a real submit, add `AADE_SUBMIT=true`.

Screenshots are saved for each key step (page open, login submit, redirect, form open, fill, submit) so you can verify the automation flow.

`run_aade_declaration.py` currently uses a built-in `declaration_data` payload; update it in that file before running if you want to submit different values.

You can also store credentials/config in a JSON file (default path: `aade_credentials_secret.json`):

```json
{
  "username": "your_taxisnet_username",
  "password": "your_taxisnet_password",
  "property_id": "163037",
  "headless": false,
  "submit": false,
  "screenshots": true,
  "screenshots_dir": "aade_screenshots",
  "declaration": {
    "arrival_date":   "21/05/2026",
    "departure_date": "26/05/2026",
    "total_rent":     "350.00",
    "payment_method": "3",
    "platform":       "1",
    "tenant_tin":     "",
    "is_foreigner":   true,
    "passport_id":    "AB123456",
    "notes":          ""
  }
}
```

`payment_method` values: `1` Domestic account · `2` Foreign account · `3` Cash · `4` Other  
`platform` values: `1` Airbnb · `2` Booking.com · `3` Clickstay · `4` HomeAway · `5` Homestay · `6` Luxury Retreats · `7` Only-apartments · `8` TripAdvisor · `9` Other

To use a different JSON path:

```bash
AADE_CREDENTIALS_FILE="/path/to/aade_credentials.json" python run_aade_declaration.py
```

## AADE climate resilience declaration automation

The project also includes `srevices/climate_resilience_tax_declaration.py` and a runner:

```bash
AADE_USERNAME="your_username" \
AADE_PASSWORD="your_password" \
python run_climate_resilience_tax_declaration.py
```

That prints the obligations summary. To take action for a specific period:

```bash
AADE_USERNAME="your_username" \
AADE_PASSWORD="your_password" \
CLIMATE_PERIOD_HINT="02/2026" \
CLIMATE_ACTION="submit" \
python run_climate_resilience_tax_declaration.py
```

Use `CLIMATE_ACTION="edit"` to open edit mode instead of submit.

