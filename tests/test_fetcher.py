import random

import httpx
import pytest

from realestate.config import Scan
from realestate.fetch import Fetcher, FetchError, NotFound, PortalBlocked

OK = '<html><script id="__NEXT_DATA__">{}</script></html>'
CAPTCHA = '<html><iframe src="https://geo.captcha-delivery.com/c"></iframe></html>'


class FakeBrowser:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []
        self.closed = False

    def get(self, url, expect=None):
        self.calls.append(url)
        return self.pages.get(url, (200, OK))

    def close(self):
        self.closed = True


def make(handler, *, browser=None, delay=(2, 5), retries=3):
    sleeps: list[float] = []
    browsers: list[str] = []

    def factory(portal):
        browsers.append(portal)
        return browser

    f = Fetcher(
        Scan(delay_s=delay, max_retries=retries),
        transport=httpx.MockTransport(handler),
        browser_factory=factory if browser is not None else None,
        sleep=sleeps.append,
        rng=random.Random(1),
    )
    return f, sleeps, browsers


def test_delay_between_requests_and_headers():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, text=OK)

    f, sleeps, _ = make(handler)
    for i in range(3):
        assert f.get(f"https://x.test/{i}", portal="otodom", expect="__NEXT_DATA__") == OK
    assert len(sleeps) == 2  # przed 2. i 3. zapytaniem, nie przed pierwszym
    assert all(2 <= s <= 5 for s in sleeps)
    assert "Chrome" in seen[0].headers["User-Agent"]
    assert seen[0].headers["Accept-Language"].startswith("pl")


def test_retry_on_503_with_backoff():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503 if len(calls) < 3 else 200, text=OK)

    f, sleeps, _ = make(handler, delay=(0, 0))
    assert f.get("https://x.test/", portal="otodom") == OK
    assert len(calls) == 3
    assert [s for s in sleeps if s > 0] == [2.0, 4.0]


def test_retries_exhausted():
    f, _, _ = make(lambda req: httpx.Response(500), retries=2)
    with pytest.raises(FetchError):
        f.get("https://x.test/", portal="otodom")


def test_timeout_retried():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("t", request=req)
        return httpx.Response(200, text=OK)

    f, _, _ = make(handler)
    assert f.get("https://x.test/", portal="otodom") == OK


def test_not_found():
    f, _, _ = make(lambda req: httpx.Response(404, text="nie ma"))
    with pytest.raises(NotFound):
        f.get("https://x.test/", portal="otodom", expect="__NEXT_DATA__")


def test_browser_used_only_after_block():
    browser = FakeBrowser({})
    hits = []

    def handler(req):
        hits.append(str(req.url))
        return httpx.Response(200, text=OK) if len(hits) == 1 else httpx.Response(403)

    f, _, browsers = make(handler, browser=browser)
    f.get("https://x.test/1", portal="otodom", expect="__NEXT_DATA__")
    assert browsers == []  # zwykłe HTTP wystarczyło
    assert f.get("https://x.test/2", portal="otodom", expect="__NEXT_DATA__") == OK
    assert browsers == ["otodom"] and browser.calls == ["https://x.test/2"]
    # kolejne strony portalu już przez przeglądarkę
    f.get("https://x.test/3", portal="otodom", expect="__NEXT_DATA__")
    assert browser.calls[-1] == "https://x.test/3" and len(hits) == 2
    f.close()
    assert browser.closed


def test_page_without_data_goes_to_browser():
    browser = FakeBrowser({})
    f, _, browsers = make(lambda req: httpx.Response(200, text="<html>js</html>"), browser=browser)
    assert f.get("https://x.test/", portal="otodom", expect="__NEXT_DATA__") == OK
    assert browsers == ["otodom"]


def test_block_in_browser_raises_portal_blocked():
    browser = FakeBrowser({"https://x.test/": (200, CAPTCHA)})
    f, _, _ = make(lambda req: httpx.Response(200, text=CAPTCHA), browser=browser)
    with pytest.raises(PortalBlocked) as e:
        f.get("https://x.test/", portal="otodom", expect="__NEXT_DATA__")
    assert e.value.portal == "otodom" and e.value.reason == "captcha"


def test_block_without_browser_raises():
    f, _, _ = make(lambda req: httpx.Response(429))
    with pytest.raises(PortalBlocked):
        f.get("https://x.test/", portal="otodom")
