import pytest

from realestate.fetch import detect_block

NORMAL = (
    '<html><script id="__NEXT_DATA__">{}</script>'
    '<script src="/cdn-cgi/challenge-platform/x.js"></script></html>'
)


@pytest.mark.parametrize(
    ("status", "html", "reason"),
    [
        (403, "<html>forbidden</html>", "http-403"),
        (429, "", "http-429"),
        (503, "<html><head><title>Just a moment...</title></head></html>", "cloudflare-challenge"),
        (200, '<form id="challenge-form" action="/?__cf_chl_f_tk=1">', "cloudflare-challenge"),
        (200, "<title>Attention Required! | Cloudflare</title>", "cloudflare-block"),
        (200, '<iframe src="https://geo.captcha-delivery.com/captcha/?x"></iframe>', "captcha"),
        (200, '<div class="cf-turnstile"></div>', "captcha"),
        (200, "<h1>Request blocked</h1>", "blocked"),
    ],
)
def test_block_pages_detected(status, html, reason):
    assert detect_block(status, html, "__NEXT_DATA__") == reason


def test_normal_page_not_blocked():
    assert detect_block(200, NORMAL, "__NEXT_DATA__") is None
    assert detect_block(200, "<html>ok</html>") is None


def test_403_blocked_even_with_data():
    assert detect_block(403, NORMAL, "__NEXT_DATA__") == "http-403"
