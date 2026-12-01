"""Bounded, read-only STAC JSON requests with safe error reporting."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import sleep
from urllib.parse import urljoin, urlsplit

import requests

from landwatch.errors import AccessBlocked, InvalidData, QuotaExceeded

TIMEOUT = (10, 30)
MAX_RETRIES = 3
MAX_PAGES = 4
MAX_RETRY_DELAY = 30


class StacCatalog:
    def __init__(self, endpoint: str, session: requests.Session):
        self.endpoint = endpoint.rstrip("/")
        self.session = session

    def _url(self, href: str) -> str:
        url = urljoin(f"{self.endpoint}/", href)
        parsed = urlsplit(url)
        expected = urlsplit(self.endpoint)
        if (
            parsed.scheme != "https" or parsed.netloc != expected.netloc
            or not parsed.path.startswith(expected.path + "/") or parsed.fragment
        ):
            raise InvalidData("STAC link falls outside the configured catalogue")
        return url

    def json(self, method: str, href: str, body: dict | None = None) -> dict:
        url = self._url(href)
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self.session.request(
                    method, url, json=body, timeout=TIMEOUT, allow_redirects=False,
                )
            except requests.exceptions.ProxyError:
                raise AccessBlocked("Catalogue rejected by the environment's HTTP proxy") from None
            except requests.RequestException:
                if attempt == MAX_RETRIES:
                    raise AccessBlocked("Catalogue connection failed after retries") from None
                sleep(2**attempt)
                continue
            if response.status_code in {401, 403}:
                raise AccessBlocked(f"Catalogue returned HTTP {response.status_code}")
            if response.status_code == 429:
                delay = retry_delay(response.headers.get("Retry-After"), attempt)
                if attempt == MAX_RETRIES or delay > MAX_RETRY_DELAY:
                    raise QuotaExceeded("Catalogue quota reached (HTTP 429)")
                sleep(delay)
                continue
            if response.status_code in {500, 502, 503, 504} and attempt < MAX_RETRIES:
                sleep(2**attempt)
                continue
            if not 200 <= response.status_code < 300:
                raise AccessBlocked(f"Catalogue returned HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError:
                raise InvalidData("Catalogue returned invalid JSON") from None
            if not isinstance(payload, dict):
                raise InvalidData("Catalogue JSON must be an object")
            return payload
        raise AssertionError("Retry loop exhausted")

    def search(self, collection: str, bounds: tuple, date_range: str):
        method, href = "POST", "search"
        body = {
            "collections": [collection], "bbox": list(bounds), "datetime": date_range,
            "limit": 50,
        }
        for _ in range(MAX_PAGES):
            page = self.json(method, href, body)
            features = page.get("features")
            if not isinstance(features, list) or not all(isinstance(item, dict) for item in features):
                raise InvalidData("Catalogue response has invalid STAC items")
            yield from features
            links = page.get("links", [])
            if not isinstance(links, list) or not all(isinstance(link, dict) for link in links):
                raise InvalidData("Catalogue response has invalid pagination links")
            link = next((link for link in links if link.get("rel") == "next"), None)
            if link is None:
                return
            next_href, next_method = link.get("href"), link.get("method", "GET")
            if not isinstance(next_href, str) or not isinstance(next_method, str):
                raise InvalidData("Catalogue response has an invalid next link")
            href = urljoin(self._url(href), next_href)
            method = next_method.upper()
            if method not in {"GET", "POST"}:
                raise InvalidData("Unsupported STAC pagination method")
            if method == "POST":
                fields = link.get("body", {})
                if not isinstance(fields, dict):
                    raise InvalidData("Catalogue response has an invalid pagination body")
                body = (body or {}) | fields if link.get("merge") else fields
            else:
                body = None
        raise QuotaExceeded("Catalogue search exceeded four pages. Use a shorter date range.")


def retry_delay(header: str | None, attempt: int) -> float:
    if header:
        try:
            return max(0, int(header))
        except ValueError:
            try:
                date = parsedate_to_datetime(header)
                return max(0, (date - datetime.now(UTC)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return 2**attempt
