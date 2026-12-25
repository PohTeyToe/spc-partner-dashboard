from pathlib import Path

import pytest
from flask_migrate import downgrade, upgrade
from passlib.hash import bcrypt

from spc_api import create_app
from spc_api.extensions import db
from spc_api.models import Deal, Merchant, User


def setup_app_and_seed():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        }
    )
    with app.app_context():
        db.create_all()
        merchant = Merchant(name="Demo Merchant")
        db.session.add(merchant)
        db.session.commit()
        user = User(
            email="demo@merchant.com",
            password_hash=bcrypt.hash("Password123!"),
            merchant_id=merchant.id,
        )
        db.session.add(user)
        db.session.commit()
        deals = [
            Deal(title="Deal A", description="First", merchant_id=merchant.id),
            Deal(title="Deal B", description="Second", merchant_id=merchant.id),
        ]
        db.session.add_all(deals)
        db.session.commit()
    return app


def login_get_token(client):
    resp = client.post(
        "/auth/login",
        json={"email": "demo@merchant.com", "password": "Password123!"},
    )
    assert resp.status_code == 200
    return resp.get_json()["access_token"]


def test_requires_auth():
    app = setup_app_and_seed()
    with app.test_client() as client:
        resp = client.get("/deals")
        assert resp.status_code == 401


def test_list_deals():
    app = setup_app_and_seed()
    with app.test_client() as client:
        token = login_get_token(client)
        resp = client.get("/deals", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.get_json()
        assert "items" in data and isinstance(data["items"], list)
        assert data["total"] >= 2

        # pagination and search
        resp = client.get(
            "/deals?per_page=1&page=1&q=Deal%20A",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["per_page"] == 1
        assert any("Deal A" in item["title"] for item in data["items"]) or data["total"] >= 1


def test_crud_cycle():
    app = setup_app_and_seed()
    with app.test_client() as client:
        token = login_get_token(client)
        headers = {"Authorization": f"Bearer {token}"}

        # create
        create_resp = client.post(
            "/deals",
            json={"title": "New Deal", "description": "X"},
            headers=headers,
        )
        assert create_resp.status_code == 201, create_resp.get_json()
        deal_id = create_resp.get_json()["id"]

        # get
        get_resp = client.get(f"/deals/{deal_id}", headers=headers)
        assert get_resp.status_code == 200
        assert get_resp.get_json()["title"] == "New Deal"

        # update
        patch_resp = client.patch(f"/deals/{deal_id}", json={"title": "Updated"}, headers=headers)
        assert patch_resp.status_code == 200
        assert patch_resp.get_json()["title"] == "Updated"

        # delete
        del_resp = client.delete(f"/deals/{deal_id}", headers=headers)
        assert del_resp.status_code == 204

        # confirm 404
        get_resp = client.get(f"/deals/{deal_id}", headers=headers)
        assert get_resp.status_code == 404


def test_update_title_and_active_together():
    app = setup_app_and_seed()
    with app.test_client() as client:
        headers = {"Authorization": f"Bearer {login_get_token(client)}"}
        deal = client.get("/deals", headers=headers).get_json()["items"][0]
        assert deal["active"] is True

        # the mobile edit screen always sends both fields
        url = f"/deals/{deal['id']}"
        resp = client.patch(url, json={"title": "Renamed", "active": False}, headers=headers)
        assert resp.status_code == 200, resp.get_json()

        saved = client.get(url, headers=headers).get_json()
        assert saved["title"] == "Renamed"
        assert saved["active"] is False

        # a title-only update leaves active alone
        client.patch(url, json={"title": "Again"}, headers=headers)
        assert client.get(url, headers=headers).get_json()["active"] is False


def test_active_filter():
    app = setup_app_and_seed()
    with app.test_client() as client:
        headers = {"Authorization": f"Bearer {login_get_token(client)}"}
        resp = client.post("/deals", json={"title": "Paused", "active": False}, headers=headers)
        assert resp.status_code == 201, resp.get_json()

        def titles(query):
            items = client.get(f"/deals{query}", headers=headers).get_json()["items"]
            return {item["title"] for item in items}

        assert titles("") == {"Deal A", "Deal B", "Paused"}
        assert titles("?active=true") == {"Deal A", "Deal B"}
        assert titles("?active=false") == {"Paused"}


@pytest.mark.parametrize("value", ["false", "true", None, 2, []])
def test_active_must_be_a_boolean(value):
    app = setup_app_and_seed()
    with app.test_client() as client:
        headers = {"Authorization": f"Bearer {login_get_token(client)}"}
        deal = client.get("/deals", headers=headers).get_json()["items"][0]
        payload = {"title": "X", "active": value}

        for resp in (
            client.post("/deals", json=payload, headers=headers),
            client.patch(f"/deals/{deal['id']}", json=payload, headers=headers),
        ):
            assert resp.status_code == 400
            # "Unknown field." would mean the schema does not know active at all
            assert "Unknown field." not in resp.get_json()["active"]


def test_search_treats_wildcards_as_text():
    app = setup_app_and_seed()
    with app.test_client() as client:
        headers = {"Authorization": f"Bearer {login_get_token(client)}"}
        for title in ("10% off", "Over $50", "a_b"):
            client.post("/deals", json={"title": title}, headers=headers)

        def titles(q):
            resp = client.get("/deals", query_string={"q": q}, headers=headers)
            return {item["title"] for item in resp.get_json()["items"]}

        assert titles("50%") == set()
        assert titles("0%") == {"10% off"}
        assert titles("_") == {"a_b"}
        assert titles("OFF") == {"10% off"}


def test_active_migration_keeps_existing_deals(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'm.db'}"})
    migrations = str(Path(__file__).resolve().parents[1] / "migrations")
    stamp = "'2025-01-01 00:00:00.000000'"
    with app.app_context():
        upgrade(migrations, "1f46919a36cc")
        db.session.execute(
            db.text(f"INSERT INTO merchants VALUES (1, 'Demo Merchant', {stamp}, {stamp})")
        )
        db.session.execute(
            db.text(f"INSERT INTO deals VALUES (1, 'Old deal', NULL, 1, {stamp}, {stamp})")
        )
        db.session.commit()

        upgrade(migrations)
        deal = db.session.get(Deal, 1)
        assert (deal.title, deal.active) == ("Old deal", True)
        db.session.remove()

        downgrade(migrations, "1f46919a36cc")
        assert "active" not in {c["name"] for c in db.inspect(db.engine).get_columns("deals")}
        assert db.session.scalar(db.text("SELECT title FROM deals")) == "Old deal"
