from typing import List, Dict, Optional

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from cachetools import cached, TTLCache
from email.utils import parsedate_to_datetime
import os

if __package__:
    from .email_reader import Email
else:
    from email_reader import Email

# Create a TTL cache with a maximum size of 100 and a TTL of 3600 seconds (1 hour)
cache = TTLCache(maxsize=100, ttl=14400)

class GmailReader(Email):
    SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

    def __init__(self, credentials_path='credentials.json', token_path='token.json'):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.service = self._authenticate()


    def _authenticate(self):
        creds = None

        # ✅ Load existing token
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(
                self.token_path,
                self.SCOPES
            )

        # ✅ If expired, refresh silently
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())

        # ✅ If no valid creds → login once
        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(
                self.credentials_path,
                self.SCOPES
            )
            creds = flow.run_local_server(port=0)

            # Save for future reuse
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())

        return build('gmail', 'v1', credentials=creds)


    def _extract_date_from_message(self, message: Dict) -> Optional[str]:
        """Extract the date from message headers."""
        try:
            headers = message.get('payload', {}).get('headers', [])
            for header in headers:
                if header.get('name') == 'Date':
                    date_str = header.get('value', '')
                    # Parse the date string to a datetime object and convert back to ISO format
                    dt = parsedate_to_datetime(date_str)
                    return dt.isoformat()
            return None
        except Exception as e:
            print(f"Error extracting date: {e}")
            return None


    @cached(cache)
    def list_messages(self, query='subject:"Reservation confirmed"', max_results=10) -> List[Dict]:
        if max_results < 1:
            raise ValueError("max_results must be at least 1")
        message_data = []
        page_token = None
        seen_tokens = set()
        while len(message_data) < max_results:
            params = {
                'userId': 'me',
                'maxResults': min(500, max_results - len(message_data)),
                'q': query,
            }
            if page_token is not None:
                params['pageToken'] = page_token
            results = self.service.users().messages().list(**params).execute()
            for msg in results.get('messages', [])[:max_results - len(message_data)]:
                message_data.append(self.get_message(msg['id']))
            page_token = results.get('nextPageToken')
            if page_token is None:
                break
            if not isinstance(page_token, str) or not page_token or page_token in seen_tokens:
                raise ValueError("Invalid Gmail API response: invalid pagination token")
            seen_tokens.add(page_token)
        return message_data


    def send_notification(self, subject: str, text: str, *, to: str) -> None:
        raise NotImplementedError("GmailReader is read-only and cannot send notifications.")


    def get_message(self, msg_id: str) -> Dict:
        message = self.service.users().messages().get(
            userId='me',
            id=msg_id
        ).execute()
        # Add the extracted date to the message
        message['sent_date'] = self._extract_date_from_message(message)
        return message

