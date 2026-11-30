from gpubot.robots import Robots

TXT = """
User-agent: *
Disallow: /*?*
Allow: /*?pn=
Disallow: /koszyk/
Disallow: /szukaj$
User-agent: badbot
Disallow: /
"""


def test_wildcards_and_longest_match():
    r = Robots(TXT)
    assert r.allowed("https://x.pl/Karta-graficzna")
    assert not r.allowed("https://x.pl/Karta-graficzna?sort=price")
    assert r.allowed("https://x.pl/Karta-graficzna?pn=2")  # dłuższy Allow wygrywa
    assert not r.allowed("https://x.pl/koszyk/abc")
    assert not r.allowed("https://x.pl/szukaj")
    assert r.allowed("https://x.pl/szukaj/rtx")  # '$' kotwiczy koniec


def test_specific_agent_group():
    assert not Robots(TXT, user_agent="badbot/1.0").allowed("https://x.pl/")


def test_missing_robots_allows():
    assert Robots(None).allowed("https://x.pl/cokolwiek")
