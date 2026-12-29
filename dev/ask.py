"""Asks the local service a question as somebody in a group."""

import json
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def main() -> None:
    group, question = sys.argv[1:]
    with urlopen(f"http://127.0.0.1:9000/token?{urlencode({'group': group})}") as response:
        token = response.read().decode()
    request = Request(
        "http://127.0.0.1:8000/search",
        json.dumps({"question": question}).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urlopen(request) as response:
        for passage in json.load(response)["passages"]:
            print(f"{passage['heading']}\n    {passage['url']}")


if __name__ == "__main__":
    main()
