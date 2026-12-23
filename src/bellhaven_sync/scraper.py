"""Bellhaven website scraper.

Crawls the paginated /communities directory AND community links in home-page notices,
because one location (Bellhaven Meadows of Findlay) is linked only from the home page.
Only HTTP GET is used. A fixture directory can replace the network for tests.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .models import WebsiteLocation

DETAIL_RE = re.compile(r"^/communities/([a-z0-9-]+)/?$")
CITY_STATE_ZIP_RE = re.compile(r"^(.*?),\s*([A-Z]{2})\s+(\d{5})(?:-\d{4})?$")
MAX_PAGES = 50


class ScrapeError(RuntimeError):
    pass


class FixtureFetcher:
    """Serves saved HTML: home.html, communities_p{n}.html, <slug>.html."""

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def get(self, path: str) -> str:
        parsed = urlparse(path)
        p = parsed.path.rstrip("/") or "/"
        if p == "/":
            name = "home.html"
        elif p == "/communities":
            m = re.search(r"(?:^|&)page=(\d+)", parsed.query or "")
            name = f"communities_p{m.group(1) if m else 1}.html"
        else:
            m = DETAIL_RE.match(p)
            if not m:
                raise ScrapeError(f"No fixture for {path}")
            name = f"{m.group(1)}.html"
        f = self.dir / name
        if not f.exists():
            raise ScrapeError(f"Missing fixture {f}")
        return f.read_text(encoding="utf-8")

    def close(self) -> None:
        pass


class HttpFetcher:
    def __init__(self, base_url: str, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(
            timeout=30, follow_redirects=True, headers={"User-Agent": "bellhaven-sync/1.0"}
        )

    def get(self, path: str) -> str:
        r = self.client.get(urljoin(self.base_url + "/", path.lstrip("/")))
        r.raise_for_status()
        return r.text

    def close(self) -> None:
        self.client.close()


def _detail_links(scope) -> list[str]:
    slugs: list[str] = []
    for a in scope.find_all("a", href=True):
        m = DETAIL_RE.match(urlparse(a["href"]).path)
        if m and m.group(1) not in slugs:
            slugs.append(m.group(1))
    return slugs


def _next_page(soup: BeautifulSoup, current: int) -> int | None:
    pager = soup.find(class_="pager")
    if not pager:
        return None
    for a in pager.find_all("a", href=True):
        if "next" in a.get_text(" ", strip=True).lower():
            m = re.search(r"page=(\d+)", a["href"])
            if m and int(m.group(1)) > current:
                return int(m.group(1))
    return None


def parse_detail(slug: str, html: str, source_url: str, in_directory: bool) -> WebsiteLocation:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    if not h1:
        raise ScrapeError(f"No <h1> on detail page {slug}")
    lines: list[str] = []
    care: list[str] = []
    fields: dict[str, str] = {}
    dl = soup.find("dl", class_="detail") or soup.find("dl")
    if dl:
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if dd is None:
                continue
            label = dt.get_text(" ", strip=True).lower()
            if label == "address":
                lines = [t.strip() for t in dd.get_text("\n").split("\n") if t.strip()]
            elif label == "care offerings":
                badges = [b.get_text(" ", strip=True) for b in dd.find_all(class_="badge")]
                care = badges or [dd.get_text(" ", strip=True)]
            else:
                fields[label] = dd.get_text(" ", strip=True)
    street = lines[0] if lines else ""
    city = state = zip_ = ""
    if len(lines) > 1:
        m = CITY_STATE_ZIP_RE.match(lines[-1])
        if m:
            city, state, zip_ = m.group(1).strip(), m.group(2), m.group(3)
    if not (street and city and state and zip_):
        raise ScrapeError(f"Incomplete address on {slug}: {lines}")
    return WebsiteLocation(
        slug=slug,
        source_url=source_url,
        name=h1.get_text(" ", strip=True),
        address=street,
        city=city,
        state=state,
        zip=zip_,
        care_offerings=care,
        administrator=fields.get("administrator", ""),
        phone=fields.get("phone", ""),
        in_directory=in_directory,
    )


def scrape_locations(fetcher, base_url: str = "") -> list[WebsiteLocation]:
    """Return every community: directory pages in order, then home-page-only links."""
    home_slugs = _detail_links(BeautifulSoup(fetcher.get("/"), "html.parser"))

    directory: list[str] = []
    page: int | None = 1
    seen_pages: set[int] = set()
    while page and page not in seen_pages and len(seen_pages) < MAX_PAGES:
        seen_pages.add(page)
        soup = BeautifulSoup(fetcher.get("/communities" if page == 1 else f"/communities?page={page}"), "html.parser")
        grid = soup.select_one(".cardgrid") or soup
        before = len(directory)
        for s in _detail_links(grid):
            if s not in directory:
                directory.append(s)
        if len(directory) == before and page > 1:
            break  # pages past the last one repeat the last page
        page = _next_page(soup, page)

    notice_only = [s for s in home_slugs if s not in directory]
    out: list[WebsiteLocation] = []
    for slug in directory + notice_only:
        path = f"/communities/{slug}"
        source_url = (base_url.rstrip("/") + path) if base_url else path
        out.append(parse_detail(slug, fetcher.get(path), source_url, slug in directory))
    return out
