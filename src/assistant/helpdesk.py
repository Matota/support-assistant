"""The few Freshdesk calls that are needed. None of them can write to a customer."""

from dataclasses import dataclass
from typing import Any

import httpx2


@dataclass(frozen=True)
class Ticket:
    id: int
    subject: str
    text: str
    customer: str = ""


class HelpdeskError(Exception):
    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TicketGone(HelpdeskError):
    pass


class NotePublic(HelpdeskError):
    """The helpdesk did not confirm that the note is private."""


class Freshdesk:
    def __init__(self, url: str, api_key: str) -> None:
        # Freshdesk takes the key as the user name, with any password.
        self._http = httpx2.Client(base_url=url, auth=(api_key, "X"), timeout=10)

    def ticket(self, id: int) -> Ticket:
        found = self._call("GET", f"/api/v2/tickets/{id}", params={"include": "requester"}).json()
        customer = (found.get("requester") or {}).get("name") or ""
        return Ticket(id, found.get("subject") or "", found.get("description_text") or "", customer)

    def find_private_note(self, ticket_id: int, mark: str) -> int | None:
        """The note that holds this mark, if an earlier try has written it."""
        page = 1
        while True:
            path = f"/api/v2/tickets/{ticket_id}/conversations"
            notes = self._call("GET", path, params={"page": page, "per_page": 100}).json()
            for note in notes:
                # A customer could write the mark too, but not in a private note.
                if note.get("private") and not note.get("incoming") and mark in (note.get("body_text") or ""):
                    return int(note["id"])
            if len(notes) < 100:
                return None
            page += 1

    def add_private_note(self, ticket_id: int, html: str) -> int:
        note = self._call("POST", f"/api/v2/tickets/{ticket_id}/notes", json={"body": html, "private": True}).json()
        if note.get("private") is not True:
            raise NotePublic(f"note {note.get('id')} may be visible to the customer")
        return int(note["id"])

    def _call(self, method: str, path: str, **options: Any) -> httpx2.Response:
        try:
            response = self._http.request(method, path, **options)
        except httpx2.HTTPError as error:
            raise HelpdeskError(f"Freshdesk does not answer: {type(error).__name__}") from error
        if response.status_code == 404:
            raise TicketGone("the ticket does not exist any more")
        if not response.is_success:
            wait = response.headers.get("Retry-After", "")
            # The body is left out of the message, because it can hold ticket text.
            raise HelpdeskError(f"Freshdesk answered {response.status_code}", int(wait) if wait.isdigit() else None)
        return response
