from abc import ABC, abstractmethod
from typing import Any


class Email(ABC):
    """Interface for reading messages and sending notifications with an email account."""

    @abstractmethod
    def list_messages(self, *, query: str, max_results: int) -> list[dict[str, Any]]:
        """List messages using provider-specific query syntax."""

    @abstractmethod
    def get_message(self, message_id: str, /) -> dict[str, Any]:
        """Retrieve a message by its provider-specific ID."""

    @abstractmethod
    def send_notification(self, subject: str, text: str, *, to: str) -> None:
        """Send a notification to a provider-specific recipient."""
