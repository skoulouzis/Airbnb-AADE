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
    from .email import Email
else:
    from email import Email


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MXForwarder(Email):
    """Read stored emails and post notifications with the MX Forwarder API."""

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

    def send_notification(self, subject: str, text: str, *, to: str) -> None:
        """Store a message in the test inbox whose local part is ``to``.

        The API cannot send mail; only test inboxes accept messages this way.
        """
        addresses = self._get("/api/addresses").get("addresses", [])
        address = next(
            (a for a in addresses if a.get("kind") == "test" and a.get("local_part") == to), None
        )
        if address is None:
            raise ValueError(f"No MX Forwarder test inbox named '{to}'.")

        response = requests.post(
            f"{self.BASE_URL}/api/addresses/{address['id']}/messages",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"from": "workflow@airbnb-aade.invalid", "subject": subject, "text": text},
            timeout=30,
        )
        if response.status_code != 202:
            raise RuntimeError(
                f"MX Forwarder notification failed with status code {response.status_code}: {response.text}"
            )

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
