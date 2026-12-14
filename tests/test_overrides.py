import pytest

from realestate.db.models import Listing, Property, Renovation
from realestate.services.properties import (
    clear_override,
    effective_value,
    has_override,
    set_override,
)


@pytest.fixture
def prop(db_session):
    p = Property(
        renovation=Renovation.PARTIAL,
        area_m2=50,
        listings=[Listing(portal="otodom", portal_id="1", url="u", price=600_000)],
    )
    db_session.add(p)
    db_session.commit()
    return p


def test_override_wins_over_scanned_value(db_session, prop):
    set_override(db_session, prop, "renovation", "full")
    db_session.commit()
    assert effective_value(prop, "renovation") == "full"
    assert prop.renovation is Renovation.PARTIAL  # wartość ze skanu nietknięta


def test_override_survives_scanner_update(db_session, prop):
    set_override(db_session, prop, "renovation", "full")
    prop.renovation = Renovation.READY  # np. ponowna analiza LLM
    db_session.commit()
    assert effective_value(prop, "renovation") == "full"


def test_clear_override_restores_value(db_session, prop):
    set_override(db_session, prop, "area_m2", 52.5)
    set_override(db_session, prop, "area_m2", 53.0)  # aktualizacja, nie duplikat
    assert len(prop.overrides) == 1
    clear_override(db_session, prop, "area_m2")
    db_session.commit()
    assert not has_override(prop, "area_m2")
    assert effective_value(prop, "area_m2") == 50


def test_price_override_and_default(db_session, prop):
    assert effective_value(prop, "price") == 600_000
    set_override(db_session, prop, "price", 580_000)
    assert effective_value(prop, "price") == 580_000


def test_override_persists_in_db(db_session, prop):
    set_override(db_session, prop, "furnished", False)
    db_session.commit()
    db_session.expire_all()
    reloaded = db_session.get(Property, prop.id)
    assert effective_value(reloaded, "furnished") is False


def test_unknown_field_rejected(db_session, prop):
    with pytest.raises(ValueError):
        set_override(db_session, prop, "status", "rejected")
