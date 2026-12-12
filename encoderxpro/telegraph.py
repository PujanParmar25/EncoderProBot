"""
Telegraph Publisher with Verification & Graceful Fallback
Tries api.graph.org and api.telegra.ph, verifies the published page is live (not 404),
and falls back cleanly to formatted Telegram text + HTML attachment when unavailable.
"""

import logging
import aiohttp

logger = logging.getLogger("ENCODERXPRO")

TELEGRAPH_ENDPOINTS = ("https://api.graph.org", "https://api.telegra.ph")


async def _verify_page_live(session: aiohttp.ClientSession, url: str) -> bool:
    try:
        async with session.get(url, allow_redirects=True) as resp:
            if resp.status != 200:
                return False
            body = await resp.text(errors="ignore")
            if "Page does not exist" in body or "<title>404" in body:
                return False
            return True
    except Exception:
        return False


async def publish_mediainfo_telegraph(title: str, mediainfo_text: str) -> str | None:
    """
    Publish MediaInfo text to Telegraph (graph.org or telegra.ph).
    Verifies the resulting page is actually reachable (HTTP 200) before returning the URL.
    Returns None if unreachable, blocked, or 404.
    """
    clean_title = title.replace("—", "-").strip()[:120] or "MediaInfo"
    content_nodes = [
        {"tag": "h3", "children": [clean_title]},
        {"tag": "pre", "children": [mediainfo_text[:32000]]},
    ]

    timeout = aiohttp.ClientTimeout(total=15)
    headers = {"User-Agent": "ENCODERXPRO/2.0"}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        for endpoint in TELEGRAPH_ENDPOINTS:
            try:
                async with session.post(
                    f"{endpoint}/createAccount",
                    json={"short_name": "ENCODERXPRO", "author_name": "ENCODERXPRO"},
                ) as acc_resp:
                    acc_json = await acc_resp.json(content_type=None)
                    token = (acc_json.get("result") or {}).get("access_token")
                    if not token:
                        continue

                async with session.post(
                    f"{endpoint}/createPage",
                    json={
                        "access_token": token,
                        "title": clean_title,
                        "author_name": "ENCODERXPRO",
                        "content": content_nodes,
                        "return_content": False,
                    },
                ) as page_resp:
                    page_json = await page_resp.json(content_type=None)
                    url = (page_json.get("result") or {}).get("url")
                    if url and await _verify_page_live(session, url):
                        return url
                    if url:
                        logger.warning(f"Telegraph page returned 404/unreachable on {url}, trying fallback.")
            except Exception as e:
                logger.warning(f"Telegraph publish failed on {endpoint}: {e}")

    return None
