"""Writes a ticket into the stand-in helpdesk, as a customer would."""

import json
import sys
from urllib.request import Request, urlopen


def main() -> None:
    subject, text = sys.argv[1:]
    body = json.dumps({"subject": subject, "text": text}).encode()
    with urlopen(Request("http://127.0.0.1:9000/new-ticket", body, {"Content-Type": "application/json"})) as response:
        print(
            f"Ticket {json.load(response)['ticket']} is there. The draft appears at http://localhost:8000 in a moment."
        )


if __name__ == "__main__":
    main()
