from abc import ABC, abstractmethod
from typing import Any


class EmailReader(ABC):
    """Interface for reading messages from an email account."""

    @abstractmethod
    def list_messages(self, *, query: str, max_results: int) -> list[dict[str, Any]]:
        """List messages using provider-specific query syntax."""

    @abstractmethod
    def get_message(self, message_id: str, /) -> dict[str, Any]:
        """Retrieve a message by its provider-specific ID."""
