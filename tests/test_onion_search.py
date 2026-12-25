"""Tests for Phase 1C: v3 .onion search (Haystak/Ahmia), CP932 kl switching, and mode resolution."""

from __future__ import annotations

import httpx
import pytest

from furry_agent import html_text, search_agent as sa, search_client as sc

V3_SAMPLE = "juhanurmihxlp77nkq76byazcldy2hlmovfu2epvl5ankdibsot4csyd.onion"
V3_TARGET = "2gzyxa5ihm7nsggfxnu52rck2vv4rvmdlkiu3zzui5du4xyclen53wid.onion"


def test_check_url_onion_policy():
    # Refused by default (backward compatible)
    with pytest.raises(sc.UrlRefused):
        sc.check_url(f"http://{V3_TARGET}/")
    # Allowed when allow_onion=True and valid v3 address
    assert sc.check_url(f"http://{V3_TARGET}/path", allow_onion=True) == f"http://{V3_TARGET}/path"
    assert sc.check_url(f"http://sub.{V3_TARGET}/", allow_onion=True) == f"http://sub.{V3_TARGET}/"
    # Legacy v2 (16 chars) and malformed .onion are refused even when allow_onion=True
    with pytest.raises(sc.UrlRefused):
        sc.check_url("http://3g2upl4pq6kufc4m.onion/", allow_onion=True)
    with pytest.raises(sc.UrlRefused):
        sc.check_url("http://invalid.onion/", allow_onion=True)
    # Local / IP literals remain refused even when allow_onion=True
    with pytest.raises(sc.UrlRefused):
        sc.check_url("http://127.0.0.1/", allow_onion=True)
    with pytest.raises(sc.UrlRefused):
        sc.check_url("http://localhost/", allow_onion=True)


def test_parse_onion_results_haystak_and_ahmia():
    haystak_html = f"""
    <div class="result">
      <a href="http://{V3_TARGET}/docs">Tor Project Onion</a>
      <p>Official Tor Project v3 onion mirror.</p>
    </div>
    <div class="result">
      <a href="http://haystak5njsmn2hqkewecpaxetahtwhsbsa64jom2k22z5afxhnpxfid.onion/about">Self</a>
    </div>
    """
    hits = html_text.parse_onion_results(haystak_html, sc.DEFAULT_HAYSTAK_URL)
    assert len(hits) == 1
    assert hits[0].url == f"http://{V3_TARGET}/docs"
    assert "Official Tor Project" in hits[0].snippet

    ahmia_html = f"""
    <li class="result">
      <a href="/search/redirect?redirect_url=http%3A%2F%2F{V3_TARGET}%2Fnews">Ahmia Hit</a>
      <p>Onion news summary.</p>
    </li>
    """
    hits2 = html_text.parse_onion_results(ahmia_html, sc.DEFAULT_AHMIA_URL)
    assert len(hits2) == 1
    assert hits2[0].url == f"http://{V3_TARGET}/news"
    assert "Onion news" in hits2[0].snippet


@pytest.mark.asyncio
async def test_tor_search_client_dynamic_kl_and_onion_fallback():
    seen_forms: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "lite.duckduckgo.com":
            seen_forms.append(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                text='<a class="result-link" href="https://example.com/a">Hit</a><td class="result-snippet">Snippet</td>',
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if "haystak" in (request.url.host or ""):
            return httpx.Response(503, text="unavailable")
        if request.url.host == V3_SAMPLE:
            body = f'<li class="result"><a href="http://{V3_TARGET}/info">Info</a><p>Found on onion</p></li>'
            return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = sc.TorSearchClient("socks5h://127.0.0.1:9050", transport=transport, allow_onion=True)

    await client.search("東京の天気", tool="web", fetch_pages=0)
    await client.search("local LLM reranker benchmark", tool="web", fetch_pages=0)
    assert "kl=jp-jp" in seen_forms[0]
    assert "kl=wt-wt" in seen_forms[1]

    res = await client.search("tor docs", tool="onion", fetch_pages=0)
    assert res.provider == "ahmia"
    assert len(res.hits) == 1
    assert res.hits[0].url == f"http://{V3_TARGET}/info"


def test_mode_resolution_priority():
    assert sa.resolve_search_engine_mode(None, "") == "single_leader"
    assert sa.resolve_search_engine_mode(None, "multi_small") == "multi_small"
    assert sa.resolve_search_engine_mode("single_leader", "multi_small") == "single_leader"
    assert sa.resolve_search_engine_mode("multi_small", "single_leader") == "multi_small"

    assert sa.resolve_onion_mode(None, "") == "auto"
    assert sa.resolve_onion_mode("on", "off") == "on"
    assert sa.should_use_onion("auto", "普通の天気予報") is False
    assert sa.should_use_onion("auto", "haystak で onion サイトを調べて") is True
    assert sa.should_use_onion("auto", "これを読んで", [f"http://{V3_TARGET}/"]) is True
    assert sa.should_use_onion("off", "haystak で onion サイトを調べて") is False
    assert sa.should_use_onion("on", "普通の天気予報") is True
