from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from currator.knowledge import needs_current_info, news_lookup


@pytest.mark.parametrize("query", [
    "If the price is 250 RWF each, how much do three cost?",
    "A book costs 1,200 RWF. What is the total price for 5 books?",
    "Niba ikiguzi ni 250 RWF kuri buri gitabo, ibitabo 3 ni angahe?",
    "What is 2026 divided by 2?",
    "If the price of a pen is 10, how much do four cost?",
    "What is the total price for 3 apples at 5 each?",
    "Who was president of Rwanda from 2000 to 2010?",
])
def test_math_with_provided_values_does_not_require_news(query):
    assert not needs_current_info(query)


@pytest.mark.parametrize("query", [
    "What is the price of 3 kg of coffee in Kigali?",
    "What is the current price if I have 2,000 RWF for 3 litres?",
    "Ikiguzi cy'ibitabo 3 i Kigali ni iki?",
    "Ni nde Perezida w'u Rwanda ubu?",
])
def test_current_questions_still_require_fresh_sources(query):
    assert needs_current_info(query)


@pytest.mark.asyncio
async def test_news_lookup_falls_back_to_recent_google_news_for_rwanda():
    def respond(request):
        if request.url.host == "api.gdeltproject.org":
            return httpx.Response(429)
        if request.url.host == "www.ktpress.rw":
            return httpx.Response(503)
        assert request.url.params["q"] == "rwanda when:7d"
        assert request.url.params["gl"] == "RW"
        published = format_datetime(datetime.now(timezone.utc) - timedelta(days=1))
        return httpx.Response(200, text=f"""
            <rss><channel><item>
              <title>Rwanda opens an exhibition</title>
              <link>https://news.google.com/rss/articles/example</link>
              <pubDate>{published}</pubDate>
            </item></channel></rss>
        """)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        evidence, sources = await news_lookup("Latest news in Rwanda", client)
    assert "Rwanda opens an exhibition" in evidence
    assert sources[0].url == "https://news.google.com/rss/articles/example"


@pytest.mark.asyncio
async def test_rwanda_headlines_use_publisher_feed_if_search_providers_fail():
    published = format_datetime(datetime.now(timezone.utc) - timedelta(hours=3))

    def handler(request):
        if request.url.host != "www.ktpress.rw":
            return httpx.Response(429)
        return httpx.Response(200, text=f"""
            <rss><channel><item>
              <title>Rwanda opens a new exhibit</title>
              <link>https://www.ktpress.rw/example/</link>
              <pubDate>{published}</pubDate>
            </item></channel></rss>
        """)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        evidence, sources = await news_lookup("Latest Rwanda headlines", client)
    assert "opens a new exhibit" in evidence
    assert sources[0].url == "https://www.ktpress.rw/example/"


@pytest.mark.asyncio
async def test_unverified_gdelt_dates_fall_back_to_recent_rss():
    now = datetime.now(timezone.utc)
    older = (now - timedelta(days=8)).strftime("%Y%m%dT%H%M%SZ")
    future = (now + timedelta(days=1)).strftime("%Y%m%dT%H%M%SZ")
    published = format_datetime(now - timedelta(hours=1))

    def respond(request):
        if request.url.host == "api.gdeltproject.org":
            articles = [
                {
                    "title": "Unverified headline",
                    "url": f"https://example.com/{i}",
                    "seendate": date,
                }
                for i, date in enumerate((older, None, "20261301T120000Z", future))
            ]
            del articles[1]["seendate"]
            return httpx.Response(200, json={"articles": articles})
        assert request.url.host == "news.google.com"
        return httpx.Response(200, text=f"""
            <rss><channel><item>
              <title>Recent RSS headline</title>
              <link>https://news.google.com/rss/articles/recent</link>
              <pubDate>{published}</pubDate>
            </item></channel></rss>
        """)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        evidence, sources = await news_lookup("Latest science news", client)
    assert evidence == f"Headline published {published}: Recent RSS headline"
    assert [source.url for source in sources] == ["https://news.google.com/rss/articles/recent"]


@pytest.mark.asyncio
async def test_gdelt_keeps_fresh_results_after_malformed_and_duplicate_entries():
    recent = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")
    valid = {"title": "Recently indexed", "url": "https://example.com/recent", "seendate": recent}

    def respond(request):
        if request.url.host != "api.gdeltproject.org":
            return httpx.Response(503)
        return httpx.Response(200, json={"articles": [
            None, {**valid, "url": "https://[invalid"}, valid, valid,
        ]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        evidence, sources = await news_lookup("Latest science news", client)
    assert evidence == f"Headline indexed {recent[:8]}: Recently indexed"
    assert [source.url for source in sources] == [valid["url"]]


@pytest.mark.asyncio
async def test_rss_skips_malformed_and_duplicate_links_before_counting_results():
    published = format_datetime(datetime.now(timezone.utc) - timedelta(hours=1))

    def item(url, date):
        return (f"<item><title>Science update</title><link>{url}</link>"
                f"<pubDate>{date}</pubDate></item>")

    first = "https://news.google.com/rss/articles/first"
    second = "https://news.google.com/rss/articles/second"
    items = item("https://[invalid", published) + item(second, "bad date")
    items += item(first, published) * 4 + item(second, published)

    def respond(request):
        if request.url.host != "news.google.com":
            return httpx.Response(503)
        return httpx.Response(200, text=f"<rss><channel>{items}</channel></rss>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        evidence, sources = await news_lookup("Latest science news", client)
    assert evidence.count("Science update") == 2
    assert [source.url for source in sources] == [first, second]

