import pytest
from sqlalchemy.exc import IntegrityError

from realestate.db.models import Listing, Property, PropertyStatus
from realestate.services.properties import current_price


def _listing(portal_id: str, price: float, active: bool = True, portal: str = "otodom") -> Listing:
    return Listing(
        portal=portal, portal_id=portal_id, url=f"https://x/{portal_id}", price=price, active=active
    )


def test_property_with_many_listings_uses_lowest_active_price(db_session):
    prop = Property(title="M2 Mokotów")
    prop.listings += [
        _listing("A", 600_000),
        _listing("B", 590_000, portal="olx"),
        _listing("C", 550_000, active=False),
    ]
    db_session.add(prop)
    db_session.commit()

    assert len(prop.listings) == 3
    assert current_price(prop) == 590_000
    assert prop.status is PropertyStatus.NEW


def test_no_active_listing_gives_no_price(db_session):
    prop = Property(listings=[_listing("A", 600_000, active=False)])
    db_session.add(prop)
    db_session.commit()
    assert current_price(prop) is None


def test_duplicate_portal_id_rejected(db_session):
    db_session.add(Property(listings=[_listing("DUP", 1)]))
    db_session.commit()
    db_session.add(Property(listings=[_listing("DUP", 2)]))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_invalid_enum_value_rejected_by_db(db_session):
    from sqlalchemy import text

    db_session.add(Property())
    db_session.commit()
    with pytest.raises(IntegrityError):
        db_session.execute(text("UPDATE property SET renovation = 'bogus'"))


def test_foreign_keys_enforced(db_session):
    db_session.add(Listing(property_id=9999, portal="otodom", portal_id="X", url="u"))
    with pytest.raises(IntegrityError):
        db_session.commit()
