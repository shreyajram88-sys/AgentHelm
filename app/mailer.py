"""Sends email through Brevo's web API, because free hosts often block ordinary email ports."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BREVO = "https://api.brevo.com/v3/smtp/email"
TIMEOUT_SECONDS = 15


class EmailNotSent(RuntimeError):
    """The email service did not take the email. Holds no address, key or text."""


class Mailer:
    def __init__(self, key: str, sender: str) -> None:
        self._key = key
        self._sender = sender

    def send(self, to: str, subject: str, text: str) -> None:
        body = {
            "sender": {"name": "AgentHelm", "email": self._sender},
            "to": [{"email": to}],
            "subject": subject,
            "textContent": text,
        }
        request = Request(
            BREVO,
            data=json.dumps(body).encode(),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "api-key": self._key,
            },
        )
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS):
                pass
        except HTTPError as exc:
            raise EmailNotSent(f"The email service answered {exc.code}.") from None
        except OSError:
            raise EmailNotSent("The email service could not be reached.") from None
