from __future__ import annotations

import argparse
import json
import os
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
import requests

if __package__:
    from .email_reader import EmailReader
else:
    from email_reader import EmailReader


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MXForwarderReader(EmailReader):
    """Read stored emails from the MX Forwarder API."""

    BASE_URL = "https://mx-forwarder.com"

    def __init__(self, api_key: str | None = None, token_path='token.json'):
        self.api_key = api_key
        self.token_path = token_path
        self.service = self._authenticate()
        self._opener = build_opener(_NoRedirect())

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

        url = f"{self.BASE_URL}{path}"
        response = requests.get(url, headers=headers, params=params)
        if response.status_code != 200:
            raise RuntimeError(f"MX Forwarder API request failed with status code {response.status_code}: {response.text}")
        try:
            data = response.json()
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Failed to parse MX Forwarder API response as JSON: {e}")
        return data


    def list_messages(
        self, max_results: int = 100, *, query: str | None = None,
        address_id: str | None = None,
        tag: str | None = None, tag_prefix: str | None = None,
        to: str | None = None, from_: str | None = None,
        subject: str | None = None, after: str | None = None,
        before: str | None = None, has_attachments: bool | None = None,
        unread: bool | None = None, kind: Literal["test", "forward"] | None = None,
        include_bodies: bool = True, cursor: str | None = None,
    ) -> list[dict]:
        if max_results < 1:
            raise ValueError("max_results must be at least 1")
        messages = []
        seen_cursors = {cursor} if cursor else set()
        filters = {
            "q": query, "address_id": address_id, "tag": tag,
            "tag_prefix": tag_prefix, "to": to, "from": from_,
            "subject": subject, "after": after, "before": before,
            "kind": kind,
        }
        filters = {key: value for key, value in filters.items() if value is not None}
        for key, value in (("has_attachments", has_attachments), ("unread", unread)):
            if value is not None:
                filters[key] = str(value).lower()
        while len(messages) < max_results:
            params = {
                **filters,
                "limit": min(100, max_results - len(messages)),
                "include_bodies": str(include_bodies).lower(),
            }
            if cursor is not None:
                params["cursor"] = cursor
            data = self._get("/api/emails", params)
            emails = data.get("emails")
            if not isinstance(emails, list) or not all(isinstance(email, dict) for email in emails):
                raise ValueError("Invalid MX Forwarder API response: expected an emails list")
            messages.extend(emails[:max_results - len(messages)])
            cursor = data.get("next_cursor")
            if cursor is None:
                break
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise ValueError("Invalid MX Forwarder API response: invalid pagination cursor")
            seen_cursors.add(cursor)
        return messages

    def get_message(self, message_id: str) -> dict:
        if not message_id:
            raise ValueError("message_id must not be empty")
        data = self._get(f"/api/emails/{quote(message_id, safe='')}")
        email = data.get("email")
        if not isinstance(email, dict):
            raise ValueError("Invalid MX Forwarder API response: expected an email object")
        return email

    def _authenticate(self):
        api_key = self.api_key
        if api_key is None:
            try:
                with open(self.token_path, encoding="utf-8") as token_file:
                    token_data = json.load(token_file)
            except FileNotFoundError:
                api_key = os.environ.get("MX_FORWARDER_API_KEY", "")
            else:
                if not isinstance(token_data, dict):
                    raise ValueError("Invalid MX Forwarder token file: expected a JSON object")
                api_key = token_data.get("api_key")

        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("Set MX_FORWARDER_API_KEY to your MX Forwarder API key")
        self.api_key = api_key
        return api_key


def main() -> None:
    parser = argparse.ArgumentParser(description="Read stored emails from MX Forwarder.")
    parser.add_argument("--email-id", help="Retrieve one email by ID.")
    parser.add_argument("--address-id", help="Only list emails for this address ID.")
    parser.add_argument("--query", help="MX Forwarder full-text search query.")
    parser.add_argument("--tag", help="Only emails with this tag.")
    parser.add_argument("--tag-prefix", help="Only emails with tags starting with this prefix.")
    parser.add_argument("--to", help="Filter by recipient.")
    parser.add_argument("--from", dest="from_", help="Filter by sender.")
    parser.add_argument("--subject", help="Filter by subject substring.")
    parser.add_argument("--after", help="Received after this ISO-8601 time or epoch milliseconds.")
    parser.add_argument("--before", help="Received before this ISO-8601 time or epoch milliseconds.")
    parser.add_argument("--has-attachments", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--unread", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--kind", choices=("test", "forward"))
    parser.add_argument("--include-bodies", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--cursor", help="Start from an API pagination cursor.")
    parser.add_argument("--max-results", type=int, default=100, help="Maximum emails to list (default: 100).")
    args = parser.parse_args()
    filters = {
        "query": args.query, "address_id": args.address_id,
        "tag": args.tag, "tag_prefix": args.tag_prefix, "to": args.to,
        "from_": args.from_, "subject": args.subject, "after": args.after,
        "before": args.before, "has_attachments": args.has_attachments,
        "unread": args.unread, "kind": args.kind, "cursor": args.cursor,
        "include_bodies": args.include_bodies,
    }
    try:
        reader = MXForwarderReader()
        if args.email_id:
            if any(value is not None for value in filters.values()) or args.max_results != 100:
                parser.error("--email-id cannot be combined with list filters")
            result = reader.get_message(args.email_id)
        else:
            result = reader.list_messages(
                args.max_results, **{key: value for key, value in filters.items() if value is not None}
            )
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
