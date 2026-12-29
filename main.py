from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from srevices.gmai_reader import GmailReader
from srevices.gmail_airbnb_parser import AirbnbMailParser
from srevices.mx_forwarder_reader import MXForwarderReader
from srevices.reservation_store import ReservationStore


def default_credentials_path() -> Path:
    candidates = [Path("credentials.json"), Path("client_secret.json"), *sorted(Path.cwd().glob("client_secret_*.json"))]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return Path("credentials.json")


def build_reservation_mail_query(year: int, month: int, extra_query: str | None = None) -> dict:
    start = datetime(year, month, 1)
    end = datetime(year + (month // 12), (month % 12) + 1, 1)
    return {
        "subject": "Reservation",
        "after": (start - timedelta(microseconds=1)).isoformat(timespec="microseconds") + "Z",
        "before": end.isoformat() + "Z",
        "query": extra_query,
    }


def build_reservation_gmail_query(year: int, month: int, extra_query: str | None = None) -> str:
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = datetime(year + (month // 12), (month % 12) + 1, 1, tzinfo=timezone.utc)
    query = f"subject:reservation after:{int(start.timestamp())} before:{int(end.timestamp())}"
    if extra_query and extra_query.strip():
        query += f" ({extra_query.strip()})"
    return query


def is_reservation_message(message: dict) -> bool:
    subject = AirbnbMailParser.get_subject(message)
    if not isinstance(subject, str) or not re.search(
        r"reservation\s+confirmed|canceled:\s*reservation", subject, re.IGNORECASE
    ):
        return False
    sender = message.get("from_addr") or AirbnbMailParser.get_header(message, "from") or message.get("envelope_from") or ""
    body = AirbnbMailParser.get_body(message) or ""
    airbnb_address = r"[\w.+-]+@(?:[\w-]+\.)*airbnb\.com(?![\w.-])"
    return bool(
        (isinstance(sender, str) and re.search(airbnb_address, sender, re.IGNORECASE))
        or (isinstance(body, str) and re.search(rf"^From:[^\r\n]*{airbnb_address}", body, re.IGNORECASE | re.MULTILINE))
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract Airbnb reservation details from emails.")
    parser.add_argument(
        "--source", choices=("mx-forwarder", "gmail"), default="mx-forwarder",
        help="Email source (default: mx-forwarder).",
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="Optional path to a JSON file containing email objects.",
    )
    parser.add_argument(
        "--credentials",
        type=Path,
        default=default_credentials_path(),
        help="Path to the Google OAuth client secrets file.",
    )
    parser.add_argument(
        "--token",
        type=Path,
        default=Path("token.json"),
        help="Path to the MX Forwarder API key file or cached Gmail OAuth token.",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=100,
        help="Maximum number of Airbnb emails to download.",
    )
    parser.add_argument(
        "--query",
        default=None,
        help="Optional search terms in the selected source's query syntax.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path("reservations_db.json"),
        help="Path to the TinyDB JSON file used to store reservations.",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=datetime.now().year,
        help="Year to use for the received date range filter (UTC).",
    )
    parser.add_argument(
        "--month",
        type=int,
        default=datetime.now().month,
        choices=range(1, 13),
        help="Month to use for the received date range filter (UTC).",
    )
    return parser




def main() -> None:
    args = build_parser().parse_args()
    if args.source == "gmail":
        query = build_reservation_gmail_query(args.year, args.month, args.query)
        reader = GmailReader(credentials_path=str(args.credentials), token_path=str(args.token))
        messages = reader.list_messages(query=query, max_results=args.max_results)
    else:
        query = build_reservation_mail_query(args.year, args.month, args.query)
        reader = MXForwarderReader(token_path=str(args.token))
        messages = reader.list_messages(max_results=args.max_results, **query)
    messages = [message for message in messages if is_reservation_message(message)]



    parser = AirbnbMailParser(messages=messages)
    reservations = parser.get_reservations()

    store = ReservationStore(args.db_path, table_name="reservations")
    try:
        summary = store.save_many(reservations)
    finally:
        store.close()

    print(
        f"Saved {summary['saved']} reservations to {args.db_path} "
        f"({summary['inserted']} inserted, {summary['updated']} updated)."
    )
    for reservation in reservations:
        print(json.dumps(reservation, ensure_ascii=False))





if __name__ == "__main__":
    main()
