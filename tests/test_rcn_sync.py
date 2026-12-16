"""RCN-01, RCN-02: synchronizacja z WFS (nagrane strony), import GeoPackage, nowe rekordy."""

from __future__ import annotations

import re
import sqlite3
import struct
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from realestate.db.models import GeoPrecision, Market, RcnTransaction
from realestate.geo import GeocodeBudgetExceeded, GeoResult
from realestate.services import rcn
from realestate.services.rcn_gpkg import parse_point, read_records

FIX = Path(__file__).parent / "fixtures" / "rcn"
TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 10, 0)


# odpowiedź RESULTTYPE=hits (jak z serwera, bez schematów)
HITS = ('<?xml version="1.0" encoding="UTF-8"?><wfs:FeatureCollection '
        'xmlns:wfs="http://www.opengis.net/wfs/2.0" numberMatched="{}" numberReturned="0">'
        "</wfs:FeatureCollection>")  # fmt: skip


def pages() -> dict[int, bytes]:
    return {0: (FIX / "lokale_page1.xml").read_bytes(), 3: (FIX / "lokale_page2.xml").read_bytes()}


class Server:
    """Podstawiony WFS: strona wg STARTINDEX, opcjonalnie błędy przed odpowiedzią."""

    def __init__(self, content: dict[int, bytes], fail_first: int = 0, hits: int | None = None):
        self.content = content
        self.hits = hits
        self.fail_first = fail_first
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.fail_first:
            self.fail_first -= 1
            return httpx.Response(503, text="busy")
        if request.url.params.get("RESULTTYPE") == "hits":
            total = self.hits if self.hits is not None else 3 * len(self.content)
            return httpx.Response(200, content=HITS.format(total).encode())
        start = int(request.url.params["STARTINDEX"])
        return httpx.Response(200, content=self.content[start])


class FakeGeocoder:
    def __init__(self, result: GeoResult | None = None, budget: int = 100):
        self.result = result or GeoResult(52.2, 21.0, GeoPrecision.BUILDING)
        self.budget = budget
        self.requests = 0
        self.queries: list[tuple] = []

    def geocode(self, session, *, street, building_no=None, city=None, **_):
        if self.requests >= self.budget:
            raise GeocodeBudgetExceeded("limit")
        self.requests += 1
        self.queries.append((street, building_no, city))
        return self.result


@pytest.fixture
def rcfg(cfg):
    cfg.rcn.page_size = 3
    cfg.scan.delay_s = (0, 0)
    return cfg


def client_for(cfg, server: Server) -> rcn.WfsClient:
    return rcn.WfsClient(cfg, transport=httpx.MockTransport(server), sleep=lambda s: None)


def test_parse_helpers():
    assert rcn.parse_share("1/2") == 0.5 and rcn.parse_share("1/1") == 1
    assert rcn.parse_share("315/900") == pytest.approx(0.35) and rcn.parse_share("") is None
    assert rcn.parse_address("MSC:Warszawa;UL:ulica Geodezyjna;NR_PORZ:60A") == (
        "Warszawa", "Geodezyjna", "60A")  # fmt: skip
    assert rcn.parse_address("MSC:Warszawa;UL:Aleja Lotników;NR_PORZ:15")[1] == "Aleja Lotników"
    assert rcn.parse_address(None) == (None, None, None)
    assert rcn.record_id("PL.PZGiK.5346.RCN", "abc", "146505_8.0715_LOK", "1") == (
        "5346:abc:146505_8.0715_LOK")  # fmt: skip
    assert rcn.record_id("PL.PZGiK.5346.RCN", "abc", None, "77") == "5346:abc:gid77"
    assert rcn.months_ago(date(2026, 12, 31), 10) == date(2026, 2, 28)
    assert rcn.months_ago(date(2026, 12, 16), 24) == date(2024, 12, 16)


def test_unit_price_single_and_multi_unit_transactions():
    def rec(i, tran, lok=None, tran_price=None, area=50.0):
        return rcn.RcnRecord(
            id=str(i), teryt="1465", tran_key=tran, function="mieszkalna", deed_date=TODAY,
            version_id=None, transaction_type="wolnyRynek", market=None,
            price_gross=tran_price, nier_price=0, unit_price_gross=lok, area_m2=area,
            rooms=None, floor=None, share=1, address_raw=None, city=None, street=None,
            building_no=None, lat=None, lon=None,
        )  # fmt: skip

    recs = [rec(1, "a", lok=500_000), rec(2, "b", tran_price=600_000),
            rec(3, "c", tran_price=1_000_000), rec(4, "c", tran_price=1_000_000),
            rec(5, "d", lok=400_000, area=0)]  # fmt: skip
    rcn.assign_unit_prices(recs)
    assert [r.unit_price_m2 for r in recs] == [10_000, 12_000, None, None, None]


def test_parse_page_fields_and_coordinates():
    page = rcn.parse_page(pages()[0])
    assert page.returned == 3 and len(page.features) == 3
    r = rcn.record_from_props(*page.features[0])
    assert r.teryt == "1465" and r.function == "mieszkalna"
    assert r.id.startswith("5346:") and len(r.id) <= rcn.ID_MAX
    assert r.market is Market.PRIMARY and r.share == 1
    assert r.unit_price_gross == 1_600_000 and r.area_m2 > 0 and r.deed_date >= date(2024, 12, 16)
    assert (r.city, r.street, r.building_no) == ("Warszawa", "Ignacego Paderewskiego", "90G")
    assert 52.0 < r.lat < 52.4 and 20.8 < r.lon < 21.3  # Warszawa (EPSG:2180 → WGS84)


def test_exception_report_is_error():
    xml = (b'<?xml version="1.0"?><ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1">'
           b"<ows:Exception><ows:ExceptionText>zle</ows:ExceptionText></ows:Exception>"
           b"</ows:ExceptionReport>")  # fmt: skip
    with pytest.raises(rcn.RcnError, match="zle"):
        rcn.parse_page(xml)


def test_sync_two_pages_filter_and_geocoding(session, rcfg):
    server = Server(pages())
    geo = FakeGeocoder()
    res = rcn.sync(session, rcfg, client_for(rcfg, server), geocoder=geo, teryt=["1465"],
                   now=NOW, today=TODAY)  # fmt: skip
    assert server.calls[0].url.params["RESULTTYPE"] == "hits"
    page_calls = server.calls[1:]
    assert [int(c.url.params["STARTINDEX"]) for c in page_calls] == [0, 3]
    params = page_calls[0].url.params
    assert params["SORTBY"] == "gid ASC" and params["COUNT"] == "3"
    assert "<fes:Literal>1465</fes:Literal>" in params["FILTER"]
    assert "<fes:Literal>2024-12-16</fes:Literal>" in params["FILTER"]
    assert res.fetched == 5 and res.added == 5 and res.updated == 0 and not res.errors
    assert res.without_location == 1 and res.geocoded == 1 and res.geocode_requests == 1
    assert geo.queries == [("Dywizjonu AK „Jeleń”", "5", "Warszawa")]
    rows = session.scalars(select(RcnTransaction)).all()
    assert len(rows) == 5
    assert all(t.unit_price_m2 and t.first_fetched_at == NOW for t in rows)
    geocoded = [t for t in rows if t.lat == 52.2]
    assert len(geocoded) == 1 and geocoded[0].geo_precision is GeoPrecision.BUILDING
    assert all(rcn.is_new(t, rcn.last_sync_at(session)) for t in rows)


def test_retry_after_server_error(session, rcfg):
    server = Server(pages(), fail_first=1)
    res = rcn.sync(session, rcfg, client_for(rcfg, server), teryt=["1465"], now=NOW, today=TODAY)
    assert res.added == 5 and len(server.calls) == 4 and not res.errors


def test_short_page_in_the_middle_does_not_stop_paging(session, rcfg):
    """Serwer bywa zwraca mniej niż COUNT w środku — koniec wyznacza liczba z `hits`."""
    content = {0: pages()[3], 3: pages()[0]}  # 2 rekordy, potem 3
    server = Server(content, hits=6)
    res = rcn.sync(session, rcfg, client_for(rcfg, server), teryt=["1465"], now=NOW, today=TODAY)
    assert res.fetched == 5 and res.added == 5


def test_unavailable_county_reported_other_continue(session, rcfg):
    rcfg.scan.max_retries = 0
    server = Server(pages(), fail_first=1)
    res = rcn.sync(session, rcfg, client_for(rcfg, server), teryt=["1405", "1465"],
                   now=NOW, today=TODAY)  # fmt: skip
    assert len(res.errors) == 1 and "1405" in res.errors[0] and res.added == 5


def _with_extra_record(xml: bytes) -> bytes:
    """Strona 2 z dodatkowym rekordem (kopia pierwszego z innym ID transakcji)."""
    s = xml.decode()
    member = re.search(r"<wfs:member>.*?</wfs:member>", s, re.S).group(0)
    extra = re.sub(r"<ms:TRAN_LOKALNY_ID_IIP>[^<]*", "<ms:TRAN_LOKALNY_ID_IIP>nowy-1", member)
    s = s.replace("</wfs:FeatureCollection>", extra + "\n</wfs:FeatureCollection>")
    return s.replace('numberReturned="2"', 'numberReturned="3"').encode()


def test_second_sync_marks_only_new_record(session, rcfg):
    rcn.sync(session, rcfg, client_for(rcfg, Server(pages())), teryt=["1465"], now=NOW,
             today=TODAY)  # fmt: skip
    later = datetime(2027, 1, 16, 10, 0)
    content = pages()
    content[3] = _with_extra_record(content[3])
    content[6] = content[3].replace(b'numberReturned="3"', b'numberReturned="0"').split(
        b"<wfs:member>")[0] + b"</wfs:FeatureCollection>"  # fmt: skip
    res = rcn.sync(session, rcfg, client_for(rcfg, Server(content)), teryt=["1465"], now=later,
                   today=TODAY)  # fmt: skip
    assert res.added == 1 and res.updated == 5
    rows = session.scalars(select(RcnTransaction)).all()
    assert len(rows) == 6  # aktualizacja, nie duplikaty
    last = rcn.last_sync_at(session)
    assert last == later
    new = [t for t in rows if rcn.is_new(t, last)]
    assert [t.id.split(":")[1] for t in new] == ["nowy-1"]


# --- GeoPackage ------------------------------------------------------------------------


def _raw_features(xml: bytes) -> list[tuple[dict, tuple[float, float] | None]]:
    """Atrybuty i surowy punkt (wschód, północ) z nagranej strony GML."""
    ns = rcn.NS
    out = []
    for feat in ET.fromstring(xml).iterfind("wfs:member/ms:lokale", ns):
        props, xy = {}, None
        for ch in feat:
            name = ch.tag.rsplit("}", 1)[-1]
            if name == "GEOMETRIA":
                n, e = (float(v) for v in ch.find(".//gml:pos", ns).text.split())
                xy = (e, n)
            elif name != "boundedBy":
                tp = ch.find(".//gml:timePosition", ns)
                props[name] = (tp.text if tp is not None else ch.text) or None
        out.append((props, xy))
    return out


def _gpkg_point(x: float, y: float) -> bytes:
    header = b"GP" + bytes([0, 0b00000001]) + struct.pack("<i", 2180)  # bez obwiedni, LE
    return header + struct.pack("<BIdd", 1, 1, x, y)


def build_gpkg(path: Path, features: list[tuple[dict, tuple[float, float] | None]]) -> None:
    con = sqlite3.connect(path)
    cols = list(features[0][0])
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT)")
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "srs_id INTEGER)")  # fmt: skip
    con.execute("INSERT INTO gpkg_contents VALUES ('lokale', 'features')")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('lokale', 'geom', 2180)")
    con.execute(f"CREATE TABLE lokale (fid INTEGER PRIMARY KEY, geom BLOB, "
                f"{', '.join(c + ' TEXT' for c in cols)})")  # fmt: skip
    for props, xy in features:
        blob = _gpkg_point(*xy) if xy else None
        con.execute(f"INSERT INTO lokale (geom, {', '.join(cols)}) VALUES "
                    f"(?, {', '.join('?' for _ in cols)})", [blob, *props.values()])  # fmt: skip
    con.commit()
    con.close()


def test_gpkg_point_parser():
    assert parse_point(_gpkg_point(637000.5, 487000.25)) == (637000.5, 487000.25)
    assert parse_point(None) is None and parse_point(b"xx") is None


def test_gpkg_import_gives_same_records_as_wfs(session, rcfg, tmp_path):
    wfs = []
    for content in pages().values():
        wfs += [rcn.record_from_props(*f) for f in rcn.parse_page(content).features]
    gpkg = tmp_path / "rcn.gpkg"
    build_gpkg(gpkg, [f for c in pages().values() for f in _raw_features(c)])
    from_file = list(read_records(gpkg))
    assert len(from_file) == len(wfs) == 5
    for a, b in zip(wfs, from_file, strict=True):
        assert (a.lat is None) == (b.lat is None)
        if a.lat is not None:
            assert a.lat == pytest.approx(b.lat, abs=1e-9) and a.lon == pytest.approx(b.lon)
        a.lat = a.lon = b.lat = b.lon = None
        assert a == b

    res = rcn.import_file(session, rcfg, gpkg, teryt=["1465"], now=NOW, today=TODAY)
    assert res.source == "file" and res.added == 5
    assert len(session.scalars(select(RcnTransaction)).all()) == 5


def test_gpkg_import_filters_other_counties(session, rcfg, tmp_path):
    feats = [f for c in pages().values() for f in _raw_features(c)]
    feats[0][0]["TERYT"] = "1001"
    feats[1][0]["LOK_FUNKCJA"] = "uzytkowa"
    gpkg = tmp_path / "rcn.gpkg"
    build_gpkg(gpkg, feats)
    res = rcn.import_file(session, rcfg, gpkg, teryt=["1465"], now=NOW, today=TODAY)
    assert res.added == 3 and res.skipped == 2


def test_gpkg_errors(rcfg, tmp_path):
    with pytest.raises(rcn.RcnError, match="Brak pliku"):
        list(read_records(tmp_path / "nie-ma.gpkg"))
    bad = tmp_path / "x.gpkg"
    bad.write_bytes(b"to nie sqlite" * 100)
    with pytest.raises(rcn.RcnError):
        list(read_records(bad))


# --- CLI ------------------------------------------------------------------------------


def test_cli_rcn_sync_file_records_job_and_recalcs(tmp_path):
    """`rcn-sync --file`: przebieg w job_run, przeliczenie wszystkich (CALC-08)."""
    from typer.testing import CliRunner

    from realestate.cli import EXIT_CONFIG, app
    from realestate.config import load_config
    from realestate.db.models import JobKind, JobRun, JobState
    from realestate.db.session import engine_for, session_factory

    from .conftest import write_config

    path = write_config(tmp_path, {"rcn.months": 600, "rcn.sync_months": 600})
    gpkg = tmp_path / "rcn.gpkg"
    build_gpkg(gpkg, [f for c in pages().values() for f in _raw_features(c)])
    runner = CliRunner()
    args = ["--config", str(path), "rcn-sync", "--file", str(gpkg), "--teryt", "1465",
            "--no-geocode"]  # fmt: skip
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    assert "nowe 5" in r.output and "Przeliczone" in r.output
    engine = engine_for(load_config(path))
    with session_factory(engine)() as s:
        run = s.scalars(select(JobRun)).one()
        assert run.kind is JobKind.RCN_SYNC and run.state is JobState.SUCCEEDED
        assert run.summary["rcn"]["added"] == 5 and "recalc" in run.summary
        assert len(s.scalars(select(RcnTransaction)).all()) == 5
    engine.dispose()
    assert runner.invoke(app, ["--config", str(path), "rcn-sync", "--teryt", "14x"]).exit_code == (
        EXIT_CONFIG)  # fmt: skip
    missing = ["--config", str(path), "rcn-sync", "--file", str(tmp_path / "x.gpkg")]
    assert runner.invoke(app, missing).exit_code == EXIT_CONFIG
