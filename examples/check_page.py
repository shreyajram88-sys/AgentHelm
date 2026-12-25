"""Check a running copy of the public page: python -m examples.check_page http://127.0.0.1:8090

Uses only the standard library. It ends by reaching the visitor limit, so wait a minute afterwards.
"""

import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

DOI = "10.5555/demo-paper"


def ask(url: str, body: dict | None = None) -> tuple[int, str]:
    data = json.dumps(body).encode() if body else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=20) as reply:
            return reply.status, reply.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def check(base: str) -> bool:
    def run(draft: str) -> dict:
        return json.loads(ask(f"{base}/demo/run", {"draft": draft})[1])

    results = {
        "The page loads": "Try to get a mistake published" in ask(f"{base}/")[1],
        "Its script and styles load": all(
            ask(f"{base}/static/{name}")[0] == 200
            for name in ("app.js", "common.js", "workspace.css")
        ),
        "It uses no live model": json.loads(ask(f"{base}/health")[1])["mode"] == "mock",
        "A correct draft is published": run(f"Checks reduced errors by 41.5% ({DOI}).")[
            "first_draft_published"
        ],
        "A fake citation is caught": not run("Checks reduced errors (10.9999/fake).")[
            "first_draft_published"
        ],
        "The task API is not served": ask(f"{base}/tasks", {"task": "x"})[0] == 404,
        "Visitors are limited": any(
            ask(f"{base}/demo/run", {"draft": "Hello."})[0] == 429 for _ in range(130)
        ),
    }
    for name, passed in results.items():
        print(f"{'ok  ' if passed else 'FAIL'}  {name}")
    return all(results.values())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(0 if check(sys.argv[1].rstrip("/")) else 1)
