import json

from conftest import FIX
from bellhaven_sync.scraper import FixtureFetcher, _detail_links, scrape_locations
from bs4 import BeautifulSoup


def test_scraper_finds_all_35_locations(locations, ):
    assert len(locations) == 35
    assert len({l.slug for l in locations}) == 35


def test_directory_has_34_and_findlay_only_from_home_page(locations):
    pages = FIX / "site_pages"
    counts = [len(_detail_links(BeautifulSoup((pages / f"communities_p{i}.html").read_text(), "html.parser").select_one(".cardgrid")))
              for i in (1, 2, 3)]
    assert counts == [16, 16, 2]
    directory_only = [l for l in locations if l.in_directory]
    notice_only = [l for l in locations if not l.in_directory]
    assert len(directory_only) == 34
    assert [l.slug for l in notice_only] == ["bellhaven-meadows-of-findlay"]
    assert notice_only[0].name == "Bellhaven Meadows of Findlay"
    assert notice_only[0].address == "1800 N Blanchard St"


def test_scraped_fields_match_audited_snapshot(locations):
    expected = {w["slug"]: w for w in json.loads((FIX / "website_locations.json").read_text())}
    for loc in locations:
        e = expected[loc.slug]
        for k in ("name", "address", "city", "state", "zip", "care_offerings", "administrator", "phone", "in_directory"):
            assert getattr(loc, k) == e[k], (loc.slug, k)


def test_fixture_fetcher_serves_pages():
    f = FixtureFetcher(FIX / "site_pages")
    assert "New this year" in f.get("/")
    assert "Page 2 of 3" in f.get("/communities?page=2")
