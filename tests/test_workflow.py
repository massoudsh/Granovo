import csv
import io
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, select
from sqlalchemy.schema import CreateSchema
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from backend import db
from backend.app import create_app


@pytest.fixture
def setup(tmp_path, database_backend, request):
    if database_backend == "postgresql":
        socket = request.config.getoption("--postgres-socket")
        if not socket or not Path(socket).resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            pytest.fail("PostgreSQL integration tests require an isolated socket inside the project")
        engine = db.make_engine(URL.create("postgresql+psycopg", database="postgres", query={"host": socket}))
        schema = "test_" + uuid4().hex
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema))
        engine = engine.execution_options(schema_translate_map={None: schema})
    else:
        engine = db.make_engine("sqlite:///" + str(tmp_path / "test.db"))
    db.metadata.create_all(engine)
    app = create_app(engine)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            yield client, app, engine
    finally:
        engine.dispose()


def account(client, email="operator@example.com"):
    response = client.post("/api/register", json={"factory_name": "Factory", "email": email, "password": "test-only-password-123"})
    assert response.status_code == 201
    client.headers["X-CSRF-Token"] = response.json()["csrf"]
    return response


def machine(client):
    response = client.post("/api/machines", json={"name": "Extruder 1", "temperature_min": 150, "temperature_max": 300, "rpm_max": 400, "pressure_max": 200})
    assert response.status_code == 201
    return response.json()["id"]


def batch(machine_id, code="B1", **changes):
    return {"machine_id": machine_id, "code": code, "produced_on": "2025-01-01", "phase": "baseline", "polymer": "PP",
        "purity_pct": 95, "moisture_pct": 1, "temperature_c": 200, "screw_rpm": 150,
        "pressure_bar": 80, "total_kg": 100, "rejected_kg": 20, **changes}


def add(client, data):
    response = client.post("/api/batches", json=data)
    assert response.status_code == 201, response.text
    return response.json()


def csv_data(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode()


def test_auth_session_logout_and_password_storage(setup):
    client, _, engine = setup
    assert client.get("/api/batches").status_code == 401
    response = account(client)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    with engine.connect() as conn:
        stored = conn.execute(select(db.users.c.password_hash)).scalar_one()
        assert stored != "test-only-password-123" and len(stored.split(":")) == 2
    assert client.get("/api/session").json()["factory_name"] == "Factory"
    assert client.post("/api/logout").status_code == 403
    client.headers["X-CSRF-Token"] = client.get("/api/session").json()["csrf"]
    assert client.post("/api/logout").status_code == 200
    assert client.get("/api/session").status_code == 401
    assert client.post("/api/login", json={"email": "operator@example.com", "password": "wrong-password-123"}).status_code == 401
    assert client.post("/api/login", json={"email": "OPERATOR@example.com", "password": "test-only-password-123"}).status_code == 200


def test_validation_redacts_password_and_rate_limit(setup):
    client, _, _ = setup
    response = client.post("/api/register", json={"email": "bad", "password": "private-value", "factory_name": "F"})
    assert response.status_code == 422
    assert "private-value" not in response.text
    for _ in range(10):
        assert client.post("/api/login", json={"email": "missing@example.com", "password": "bad-password-123"}).status_code == 401
    assert client.post("/api/login", json={"email": "missing@example.com", "password": "bad-password-123"}).status_code == 429


def test_csrf_origin_expiry_and_duplicate_account(setup):
    client, _, engine = setup
    account(client)
    assert client.post("/api/register", json={"factory_name": "Other", "email": "operator@example.com", "password": "test-only-password-123"}).status_code == 409
    with engine.connect() as conn:
        assert len(conn.execute(select(db.factories)).all()) == 1
    assert client.post("/api/machines", headers={"Origin": "https://other.example"}, json={}).status_code == 403
    client.headers["X-CSRF-Token"] = "incorrect"
    assert client.post("/api/machines", json={"name": "X", "temperature_min": 100, "temperature_max": 200, "rpm_max": 200, "pressure_max": 100}).status_code == 403
    with engine.begin() as conn:
        conn.execute(db.sessions.update().values(expires_at=0))
    assert client.get("/api/session").status_code == 401


def test_factory_isolation(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    original = add(client, batch(machine_id))
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/machines").json() == []
        assert other.get("/api/batches").json()["items"] == []
        assert other.get("/api/kpis").json()["baseline"]["count"] == 0
        assert other.post("/api/batches", json=batch(machine_id)).status_code == 404
        assert other.patch(f'/api/batches/{original["id"]}/quality', json={"quality_verified": True}).status_code == 404
        assert other.post("/api/recommendations", json={"machine_id": machine_id, "polymer": "PP", "purity_pct": 95, "moisture_pct": 1}).status_code == 404


def test_batches_limits_duplicates_and_quality(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    for changes in [{"rejected_kg": 101}, {"total_kg": 0}, {"purity_pct": 101}, {"moisture_pct": -1}, {"screw_rpm": 401}, {"temperature_c": 301}, {"pressure_bar": 201}, {"produced_on": (date.today() + timedelta(days=1)).isoformat()}]:
        assert client.post("/api/batches", json=batch(machine_id, **changes)).status_code == 422
    result = add(client, batch(machine_id))
    assert result["quality_verified"] is False
    assert client.post("/api/batches", json=batch(machine_id)).status_code == 409
    assert client.patch(f'/api/batches/{result["id"]}/quality', json={"quality_verified": True}).status_code == 200
    assert client.get("/api/batches").json()["items"][0]["quality_verified"] is True
    assert client.post("/api/machines", json={"name": "bad", "temperature_min": 300, "temperature_max": 100, "rpm_max": 10, "pressure_max": 10}).status_code == 422


def test_csv_atomicity_invalid_duplicate_and_limits(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    rows = [batch(machine_id, "CSV1"), batch(machine_id, "CSV2", total_kg=0)]
    assert client.post("/api/batches/import", content=csv_data(rows), headers={"Content-Type": "text/csv"}).status_code == 422
    assert client.get("/api/batches").json()["total"] == 0
    rows[1]["total_kg"] = 100
    assert client.post("/api/batches/import", content=csv_data(rows), headers={"Content-Type": "text/csv"}).json()["imported"] == 2
    rows[0]["code"] = "new-before-duplicate"
    assert client.post("/api/batches/import", content=csv_data(rows), headers={"Content-Type": "text/csv"}).status_code == 409
    assert client.get("/api/batches").json()["total"] == 2
    assert client.post("/api/batches/import", content=b"bad,headers\nx,y", headers={"Content-Type": "text/csv"}).status_code == 422
    assert client.post("/api/batches/import", content=b"\xff", headers={"Content-Type": "text/csv"}).status_code == 422
    assert client.post("/api/batches/import", content=b"x" * 1048577, headers={"Content-Type": "text/csv"}).status_code == 413
    assert client.post("/api/batches/import", content=csv_data([batch(machine_id, str(i)) for i in range(501)]), headers={"Content-Type": "text/csv"}).status_code == 422
    assert client.post("/api/batches/import", content=b"text").status_code == 415


def test_weighted_kpis_empty_filters_and_target(setup):
    client, _, _ = setup
    account(client)
    assert client.get("/api/kpis").json()["pilot_below_target"] is None
    machine_id = machine(client)
    add(client, batch(machine_id, "base-small", total_kg=100, rejected_kg=50))
    add(client, batch(machine_id, "base-large", total_kg=900, rejected_kg=90))
    add(client, batch(machine_id, "pilot", phase="pilot", total_kg=1000, rejected_kg=49, produced_on="2025-02-01"))
    result = client.get("/api/kpis").json()
    assert result["baseline"]["reject_pct"] == 14
    assert result["pilot"]["reject_pct"] == 4.9
    assert result["reduction_percentage_points"] == 9.1
    assert result["pilot_below_target"] is True
    assert len(result["daily"]) == 2
    assert result["daily"][0] == {"produced_on": "2025-01-01", "phase": "baseline", "count": 2,
        "total_kg": 1000, "rejected_kg": 140, "reject_pct": 14}
    filtered = client.get("/api/kpis?start=2025-02-01").json()
    assert filtered["baseline"]["count"] == 0
    assert len(filtered["daily"]) == 1
    assert filtered["daily"][0]["phase"] == "pilot"
    assert client.get("/api/kpis?start=2025-02-01").json()["baseline"]["count"] == 0
    assert client.get("/api/batches?end=2025-01-01").json()["total"] == 2
    assert client.get("/api/kpis?start=2025-02-02&end=2025-01-01").status_code == 422
    assert client.get("/api/kpis?start=invalid").status_code == 422
    assert client.get("/api/kpis?machine_id=unknown").json()["baseline"]["count"] == 0


def test_recommendations_data_gate_approval_and_isolation(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    material = {"machine_id": machine_id, "polymer": "PP", "purity_pct": 95, "moisture_pct": 1}
    assert client.post("/api/recommendations", json=material).status_code == 409
    for i in range(8):
        row = add(client, batch(machine_id, f"train-{i}", rejected_kg=2, temperature_c=200 + i, screw_rpm=150 + i, purity_pct=92 + i))
        assert client.patch(f'/api/batches/{row["id"]}/quality', json={"quality_verified": True}).status_code == 200
    response = client.post("/api/recommendations", json=material)
    assert response.status_code == 201, response.text
    rec = response.json()
    assert rec["status"] == "pending_approval" and rec["approved_at"] is None
    assert rec["training_count"] == 8 and rec["evaluation"]["holdout_count"] == 2
    assert rec["model_run_id"]
    feedback = client.get("/api/feedback").json()
    assert feedback["verified"]["count"] == 8 and feedback["pending"]["count"] == 0
    assert feedback["retraining"] == "ready"
    assert len(feedback["model_runs"]) == 1
    assert 200 <= rec["temperature_c"] <= 207
    assert rec["evaluation"]["holdout_mae"]["temperature_c"] >= 0
    assert client.post("/api/recommendations", json={**material, "purity_pct": 20}).status_code == 409
    assert client.post("/api/recommendations", json={**material, "polymer": "PET"}).status_code == 409
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/recommendations").json() == []
        assert other.post(f'/api/recommendations/{rec["id"]}/approve').status_code == 409
    assert client.post(f'/api/recommendations/{rec["id"]}/approve').json() == {"status": "approved", "machine_control": False}
    assert client.post(f'/api/recommendations/{rec["id"]}/approve').status_code == 409
    assert client.get("/api/recommendations").json()[0]["approved_by"] is not None


def test_readiness_rejects_missing_schema_without_exposing_database_details(tmp_path):
    engine = db.make_engine("sqlite:///" + str(tmp_path / "uninitialized.db"))
    try:
        with TestClient(create_app(engine), base_url="https://testserver") as client:
            response = client.get("/ready")
            assert response.status_code == 503
            assert response.json() == {"status": "not_ready"}
            assert "uninitialized.db" not in response.text
            assert client.get("/health").status_code == 200
    finally:
        engine.dispose()


def test_schema_compiles_for_postgresql():
    for table in db.metadata.sorted_tables:
        assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=postgresql.dialect()))


def test_static_security_and_health(setup):
    client, _, _ = setup
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Request-ID"]
    assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    assert client.get("/dashboard/").status_code == 200
    assert client.get("/dashboard/dashboard.js").status_code == 200
    assert client.get("/dashboard/dashboard.css").status_code == 200
    assert client.get("/api/session").headers["Cache-Control"] == "no-store"


def test_streamed_request_size_limit(setup):
    client, _, _ = setup
    def chunks():
        for _ in range(17):
            yield b"x" * 65536
    assert client.post("/api/register", content=chunks(), headers={"Content-Type": "application/json"}).status_code == 413


def test_persistence_across_app_instances(setup):
    client, _, engine = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id))
    db.metadata.create_all(engine)
    with TestClient(create_app(engine), base_url="https://testserver") as restarted:
        response = restarted.post("/api/login", json={"email": "operator@example.com", "password": "test-only-password-123"})
        assert response.status_code == 200
        assert restarted.get("/api/batches").json()["total"] == 1


def test_recommendation_requires_verified_good_results_and_rejects_stale_approval(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    material = {"machine_id": machine_id, "polymer": "PP", "purity_pct": 95, "moisture_pct": 1}
    records = [add(client, batch(machine_id, str(i), rejected_kg=1)) for i in range(8)]
    assert client.post("/api/recommendations", json=material).status_code == 409
    for record in records:
        assert client.patch(f'/api/batches/{record["id"]}/quality', json={"quality_verified": True}).status_code == 200
    rec = client.post("/api/recommendations", json=material).json()
    again = client.post("/api/recommendations", json=material).json()
    assert rec["model_version"] == again["model_version"]
    assert client.patch(f'/api/batches/{records[0]["id"]}/quality', json={"quality_verified": False}).status_code == 200
    assert client.post(f'/api/recommendations/{rec["id"]}/approve').status_code == 409
    assert client.post("/api/recommendations", json=material).status_code == 409
    bad = add(client, batch(machine_id, "high-reject", rejected_kg=25))
    client.patch(f'/api/batches/{bad["id"]}/quality', json={"quality_verified": True})
    assert client.post("/api/recommendations", json=material).status_code == 409
    assert client.get("/api/recommendations").json()[0]["evaluation"]["holdout_count"] == 2


@pytest.mark.parametrize("rejected,expected", [(5, False), (4.9999, True), (5.0001, False)])
def test_target_boundary_without_rounding_error(setup, rejected, expected):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, phase="pilot", rejected_kg=rejected))
    assert client.get("/api/kpis").json()["pilot_below_target"] is expected


def test_downtime_and_calendar_availability(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    assert client.post("/api/downtime", json={"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 120}).status_code == 201
    assert client.post("/api/downtime", json={"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 60, "kind": "maintenance"}).status_code == 201
    assert client.post("/api/downtime", json={"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 0}).status_code == 422
    assert client.post("/api/downtime", json={"machine_id": machine_id, "started_on": (date.today() + timedelta(days=1)).isoformat(), "minutes": 30}).status_code == 422
    assert client.post("/api/downtime", json={"machine_id": "unknown", "started_on": date.today().isoformat(), "minutes": 30}).status_code == 404
    listing = client.get("/api/downtime").json()["items"]
    assert len(listing) == 2
    report = client.get("/api/availability?window_days=30").json()
    entry = report["machines"][0]
    assert entry["events"] == 2 and entry["downtime_minutes"] == 180
    assert entry["minutes_by_kind"] == {"downtime": 120, "maintenance": 60}
    window = 30 * 24 * 60
    assert entry["availability_pct"] == round((window - 180) / window * 100, 3)
    assert entry["mtbf_minutes"] == round((window - 180) / 2, 1)
    assert client.get("/api/availability?window_days=0").status_code == 422
    assert client.get("/api/availability?window_days=400").status_code == 422


def test_availability_window_excludes_old_events_and_respects_isolation(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    client.post("/api/downtime", json={"machine_id": machine_id, "started_on": (date.today() - timedelta(days=60)).isoformat(), "minutes": 600})
    report = client.get("/api/availability?window_days=7").json()
    assert report["machines"][0]["downtime_minutes"] == 0
    assert report["machines"][0]["availability_pct"] == 100
    assert report["machines"][0]["mtbf_minutes"] is None
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/downtime").json()["items"] == []
        assert other.get("/api/availability").json()["machines"] == []
        assert other.post("/api/downtime", json={"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 10}).status_code == 404


def test_price_book_upsert_and_currency_safe_value_report(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, "pp-1", polymer="PP", total_kg=100, rejected_kg=20))
    add(client, batch(machine_id, "pet-1", polymer="PET", total_kg=50, rejected_kg=5))
    empty = client.get("/api/value-report").json()
    assert empty["unpriced_polymers"] == ["PET", "PP"]
    assert empty["by_currency"] == {}

    first = client.put("/api/prices", json={"polymer": "PP", "price_per_kg": 1000, "currency": "IRR"}).json()
    second = client.put("/api/prices", json={"polymer": "PP", "price_per_kg": 2000, "currency": "IRR"}).json()
    assert first["id"] == second["id"]
    assert len(client.get("/api/prices").json()) == 1
    client.put("/api/prices", json={"polymer": "PET", "price_per_kg": 0.5, "currency": "USD"})

    report = client.get("/api/value-report").json()
    pp = next(item for item in report["by_polymer"] if item["polymer"] == "PP")
    assert pp["rejection_cost"] == 40000 and pp["good_value"] == 160000
    pet = next(item for item in report["by_polymer"] if item["polymer"] == "PET")
    assert pet["rejection_cost"] == 2.5 and pet["currency"] == "USD"
    assert report["unpriced_polymers"] == []
    assert report["currency_count"] == 2
    assert report["by_currency"]["IRR"]["rejection_cost"] == 40000
    assert report["by_currency"]["USD"]["rejection_cost"] == 2.5


def test_quality_passport_requires_verification_and_detects_tampering(setup):
    client, _, engine = setup
    account(client)
    machine_id = machine(client)
    record = add(client, batch(machine_id))
    assert client.post(f'/api/batches/{record["id"]}/passport').status_code == 409
    client.patch(f'/api/batches/{record["id"]}/quality', json={"quality_verified": True})
    issued = client.post(f'/api/batches/{record["id"]}/passport')
    assert issued.status_code == 201, issued.text
    token = issued.json()["token"]
    again = client.post(f'/api/batches/{record["id"]}/passport').json()
    assert again["already_issued"] is True and again["token"] == token

    public = client.get(f"/public/passports/{token}")
    assert public.status_code == 200
    body = public.json()
    assert body["intact"] is True and body["status"] == "valid"
    assert body["passport"]["code"] == "B1" and body["passport"]["polymer"] == "PP"
    assert body["passport"]["quality_verified"] is True
    assert body["passport"]["reject_pct"] == 20
    assert "factory_id" not in body["passport"] and "operator_id" not in body["passport"]
    assert client.get(f"/public/passports/{token}").headers["Access-Control-Allow-Origin"] == "*"

    with engine.begin() as conn:
        conn.execute(db.passports.update().values(snapshot={**body["passport"], "rejected_kg": 1}))
    tampered = client.get(f"/public/passports/{token}").json()
    assert tampered["intact"] is False and tampered["status"] == "tampered"
    assert client.get("/public/passports/does-not-exist").status_code == 404
    assert len(client.get("/api/passports").json()) == 1


def test_passport_is_factory_scoped(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    record = add(client, batch(machine_id))
    client.patch(f'/api/batches/{record["id"]}/quality', json={"quality_verified": True})
    token = client.post(f'/api/batches/{record["id"]}/passport').json()["token"]
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.post(f'/api/batches/{record["id"]}/passport').status_code == 404
        assert other.get("/api/passports").json() == []
        assert other.get(f"/public/passports/{token}").status_code == 200


def test_readiness_scorecard_tracks_onboarding_progress(setup):
    client, _, _ = setup
    account(client)
    starts_empty = client.get("/api/readiness").json()
    assert starts_empty["score_pct"] == 0 and starts_empty["stage"] == "in-setup"
    assert len(starts_empty["items"]) == 7
    machine_id = machine(client)
    after_machine = client.get("/api/readiness").json()
    assert after_machine["score_pct"] > 0
    done = {item["key"]: item["done"] for item in after_machine["items"]}
    assert done["machine"] is True and done["batches"] is False
    add(client, batch(machine_id))
    done = {item["key"]: item["done"] for item in client.get("/api/readiness").json()["items"]}
    assert done["batches"] is True and done["baseline"] is True


def test_new_endpoints_reject_cross_origin_and_csrf(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    payload = {"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 30}
    good = client.headers["X-CSRF-Token"]
    assert client.post("/api/downtime", json=payload, headers={"Origin": "https://evil.example"}).status_code == 403
    client.headers["X-CSRF-Token"] = "wrong"
    assert client.post("/api/downtime", json=payload).status_code == 403
    assert client.put("/api/prices", json={"polymer": "PP", "price_per_kg": 1}).status_code == 403
    client.headers["X-CSRF-Token"] = good
    assert client.post("/api/downtime", json=payload).status_code == 201


def test_material_intake_and_mass_balance(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    assert client.post("/api/intake", json={"received_on": "2025-01-01", "polymer": "PP", "mass_kg": 1000, "supplier": "Lot A"}).status_code == 201
    assert client.post("/api/intake", json={"received_on": "2025-01-02", "polymer": "PE", "mass_kg": 500}).status_code == 201
    assert client.post("/api/intake", json={"received_on": "2025-01-02", "polymer": "PP", "mass_kg": 0}).status_code == 422
    assert client.post("/api/intake", json={"received_on": (date.today() + timedelta(days=1)).isoformat(), "polymer": "PP", "mass_kg": 10}).status_code == 422
    assert client.post("/api/intake", json={"received_on": "2025-01-02", "polymer": "XX", "mass_kg": 10}).status_code == 422
    add(client, batch(machine_id, "b1", total_kg=800, rejected_kg=40))
    listing = client.get("/api/intake").json()
    assert listing["total_kg"] == 1500 and len(listing["items"]) == 2
    assert client.get("/api/intake?polymer=PP").json()["total_kg"] == 1000
    report = client.get("/api/mass-balance").json()
    assert report["intake_kg"] == 1500
    assert report["produced_kg"] == 800 and report["rejected_kg"] == 40 and report["good_kg"] == 760
    assert report["process_loss_kg"] == 700
    assert report["yield_pct"] == round(760 / 1500 * 100, 3)
    assert report["reject_pct"] == 5
    empty = client.get("/api/mass-balance?start=2024-01-01&end=2024-01-31").json()
    assert empty["intake_kg"] == 0 and empty["yield_pct"] is None and empty["reject_pct"] is None


def test_mass_balance_can_report_negative_loss_when_intake_is_under_recorded(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, "b1", total_kg=900, rejected_kg=10))
    report = client.get("/api/mass-balance").json()
    assert report["intake_kg"] == 0
    assert report["process_loss_kg"] == -900
    assert report["yield_pct"] is None


def test_energy_upsert_and_intensity_report(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    day_one = (date.today() - timedelta(days=2)).isoformat()
    day_two = (date.today() - timedelta(days=1)).isoformat()
    first = client.post("/api/energy", json={"machine_id": machine_id, "reading_on": day_one, "kwh": 100})
    assert first.status_code == 201
    second = client.post("/api/energy", json={"machine_id": machine_id, "reading_on": day_one, "kwh": 150}).json()
    assert second["id"] == first.json()["id"]
    client.post("/api/energy", json={"machine_id": machine_id, "reading_on": day_two, "kwh": 50})
    assert client.post("/api/energy", json={"machine_id": machine_id, "reading_on": day_two, "kwh": 0}).status_code == 422
    assert client.post("/api/energy", json={"machine_id": "unknown", "reading_on": day_two, "kwh": 10}).status_code == 404
    add(client, batch(machine_id, "b1", produced_on=day_one, total_kg=100, rejected_kg=10))
    report = client.get("/api/energy-report?window_days=365").json()
    assert report["kwh"] == 200 and report["readings"] == 2
    assert report["kwh_per_kg"] == 2
    assert report["kwh_per_good_kg"] == round(200 / 90, 4)
    assert client.get("/api/energy-report?window_days=0").status_code == 422
    assert client.get("/api/energy-report?window_days=365&machine_id=unknown").status_code == 404


def test_carbon_estimate_requires_configured_factor(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, "b1", total_kg=1000, rejected_kg=100))
    unset = client.get("/api/carbon-report").json()
    assert unset["configured"] is False and unset["estimated_avoided_kg_co2e"] is None
    assert client.put("/api/settings/carbon", json={"carbon_factor_kg_per_kg": 2.5}).status_code == 200
    assert client.get("/api/settings").json()["carbon_factor_kg_per_kg"] == 2.5
    configured = client.get("/api/carbon-report").json()
    assert configured["configured"] is True
    assert configured["good_kg"] == 900
    assert configured["estimated_avoided_kg_co2e"] == 2250
    client.put("/api/settings/carbon", json={"carbon_factor_kg_per_kg": 1})
    assert client.get("/api/carbon-report").json()["estimated_avoided_kg_co2e"] == 900
    assert client.put("/api/settings/carbon", json={"carbon_factor_kg_per_kg": 0}).status_code == 422


def test_drift_alerts_raise_for_target_and_drift(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    blind = client.get("/api/alerts").json()
    assert any(item["code"] == "no_recent_batches" for item in blind["alerts"])
    assert any(item["code"] == "insufficient_verified" for item in blind["alerts"])

    recent = (date.today() - timedelta(days=3)).isoformat()
    add(client, batch(machine_id, "recent", produced_on=recent, total_kg=100, rejected_kg=20))
    above = client.get("/api/alerts").json()
    codes = [item["code"] for item in above["alerts"]]
    assert "above_target" in codes
    assert above["alerts"][0]["severity"] == "high"

    with TestClient(app, base_url="https://testserver") as fresh:
        account(fresh, "drift@example.com")
        mid = machine(fresh)
        prior = (date.today() - timedelta(days=20)).isoformat()
        add(fresh, batch(mid, "prior", produced_on=prior, total_kg=1000, rejected_kg=20))
        add(fresh, batch(mid, "now", produced_on=recent, total_kg=1000, rejected_kg=40))
        report = fresh.get("/api/alerts").json()
        assert any(item["code"] == "reject_drift" for item in report["alerts"])
        assert not any(item["code"] == "above_target" for item in report["alerts"])


def test_alerts_flag_low_availability_and_mass_imbalance(setup):
    client, _, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, "recent", produced_on=(date.today() - timedelta(days=2)).isoformat(), total_kg=100, rejected_kg=1))
    client.post("/api/downtime", json={"machine_id": machine_id, "started_on": date.today().isoformat(), "minutes": 5000})
    client.post("/api/intake", json={"received_on": date.today().isoformat(), "polymer": "PP", "mass_kg": 1000})
    codes = [item["code"] for item in client.get("/api/alerts").json()["alerts"]]
    assert "low_availability" in codes
    assert "mass_imbalance" in codes


def test_period_export_json_and_safe_csv(setup):
    client, app, _ = setup
    response = client.post("/api/register", json={"factory_name": "=SUM(A1)", "email": "export@example.com", "password": "test-only-password-123"})
    client.headers["X-CSRF-Token"] = response.json()["csrf"]
    machine_id = machine(client)
    add(client, batch(machine_id, "b1", total_kg=100, rejected_kg=10))
    client.patch(f'/api/batches/{client.get("/api/batches").json()["items"][0]["id"]}/quality', json={"quality_verified": True})

    summary = client.get("/api/export").json()["summary"]
    assert summary["batches"] == 1 and summary["verified_batches"] == 1
    assert summary["produced_kg"] == 100 and summary["rejected_kg"] == 10
    assert summary["good_kg"] == 90 and summary["reject_pct"] == 10
    assert summary["factory"] == "=SUM(A1)"

    csv_response = client.get("/api/export?format=csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_response.headers["content-disposition"]
    body = csv_response.text
    assert body.startswith("metric,value\n")
    assert "'=SUM(A1)" in body
    assert "reject_pct,10" in body
    assert client.get("/api/export?format=xml").status_code == 422


def test_new_operations_are_factory_scoped(setup):
    client, app, _ = setup
    account(client)
    machine_id = machine(client)
    add(client, batch(machine_id, "b1"))
    client.post("/api/intake", json={"received_on": "2025-01-01", "polymer": "PP", "mass_kg": 100})
    client.put("/api/settings/carbon", json={"carbon_factor_kg_per_kg": 2})
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/intake").json()["items"] == []
        assert other.get("/api/mass-balance").json()["intake_kg"] == 0
        assert other.get("/api/energy-report").json()["kwh"] == 0
        assert other.get("/api/settings").json()["carbon_factor_kg_per_kg"] is None
        assert other.get("/api/carbon-report").json()["configured"] is False
        assert other.get("/api/export").json()["summary"]["batches"] == 0
        assert other.post("/api/energy", json={"machine_id": machine_id, "reading_on": "2025-01-01", "kwh": 5}).status_code == 404



def test_traceability_split_blend_and_atomic_import(setup):
    client, app, _ = setup
    account(client)
    line = machine(client)
    a = add(client, batch(line, "A"))["id"]
    b = add(client, batch(line, "B"))["id"]
    def lot(supplier):
        return client.post("/api/intake", json={"received_on": "2025-01-01", "polymer": "PP",
            "mass_kg": 100, "supplier": supplier}).json()["id"]
    x, y = lot("Supplier A"), lot("Supplier B")
    assert client.post("/api/traceability", json={"intake_id": x, "batch_id": a, "mass_kg": 60}).status_code == 201
    headers = {"Content-Type": "text/csv"}
    csv_header = "intake_id,batch_id,mass_kg\n"
    assert client.post("/api/traceability/import", headers=headers,
        content=csv_header + f"{y},{a},40\n{x},{b},41\n").status_code == 422
    assert client.get("/api/traceability", params={"intake_id": y}).json() == {"items": []}
    assert client.post("/api/traceability/import", headers=headers,
        content=csv_header + f"{y},{a},40\n{x},{b},40\n").json() == {"imported": 2}
    assert {row["supplier"] for row in client.get("/api/traceability", params={"batch_id": a}).json()["items"]} == {"Supplier A", "Supplier B"}
    assert {row["code"] for row in client.get("/api/traceability", params={"intake_id": x}).json()["items"]} == {"A", "B"}
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/traceability", params={"intake_id": x}).status_code == 404
        assert other.post("/api/traceability", json={"intake_id": x, "batch_id": a, "mass_kg": 1}).status_code == 404


def test_grade_hold_release_and_passport_report(setup):
    client, _, _ = setup
    account(client)
    record = add(client, batch(machine(client)))["id"]
    base = f"/api/batches/{record}"
    grade = {"polymer": "PP", "grade": "PP-10", "revision": 1, "max_moisture_pct": 2, "min_mfr": 8,
             "max_mfr": 12, "test_temperature_c": 230, "test_load_kg": 2.16}
    spec = client.post("/api/quality/specs", json=grade)
    assert spec.status_code == 201
    assert client.post("/api/quality/specs", json=grade).status_code == 409
    assert client.patch(base + "/quality", json={"quality_verified": True}).status_code == 200
    assert client.post(base + "/passport").status_code == 409
    review = {"spec_id": spec.json()["id"], "moisture_pct": 1, "mfr": 15, "decision": "release", "note": "internal"}
    assert client.post(base + "/reviews", json=review).status_code == 409
    assert client.post(base + "/reviews", json={**review, "decision": "hold"}).status_code == 201
    assert client.patch(base + "/quality", json={"quality_verified": True}).status_code == 409
    assert client.post(base + "/passport").status_code == 409
    assert client.post(base + "/reviews", json={**review, "mfr": 10}).status_code == 201
    assert [r["status"] for r in client.get(base + "/reviews").json()] == ["release", "hold"]
    passport = client.post(base + "/passport")
    assert passport.status_code == 201
    public = client.get("/public/passports/" + passport.json()["token"]).json()
    assert public["intact"] and public["passport"]["quality_report"]["source"] == "factory-reported"
    assert public["passport"]["quality_report"]["mfr_g_per_10_min"] == 10
    assert "note" not in public["passport"]["quality_report"]


def test_shift_oee_needs_complete_verified_output_and_consistent_rate(setup):
    client, _, _ = setup
    account(client)
    line = machine(client)
    a = add(client, batch(line))["id"]
    shift = {"machine_id": line, "worked_on": "2025-01-01", "name": "Day", "planned_minutes": 120,
             "run_minutes": 60, "ideal_kg_per_hour": 125, "downtime_reason": "Maintenance",
             "output_complete": True, "batch_ids": [a]}
    assert client.post("/api/shifts", json=shift).json()["oee_pct"] is None
    assert client.patch(f"/api/batches/{a}/quality", json={"quality_verified": True}).status_code == 200
    row = client.get("/api/shifts", params={"machine_id": line}).json()[0]
    assert [row[k] for k in ("availability_pct", "performance_pct", "quality_pct", "oee_pct")] == [50, 80, 80, 32]
    assert client.post("/api/shifts", json={**shift, "name": "Other"}).status_code == 409
    b = add(client, batch(line, "OTHER"))["id"]
    client.patch(f"/api/batches/{b}/quality", json={"quality_verified": True})
    row = client.post("/api/shifts", json={**shift, "name": "Evening", "batch_ids": [b], "ideal_kg_per_hour": 80}).json()
    assert row["performance_pct"] == 125 and row["oee_pct"] is None


def test_alert_follow_up_separates_resolution_and_recovery(setup):
    client, app, _ = setup
    account(client)
    line = machine(client)
    today = date.today().isoformat()
    add(client, batch(line, "bad", produced_on=today, rejected_kg=10))
    info = {"code": "above_target", "machine_id": line, "owner": "Shift lead"}
    assert [r["code"] for r in client.get("/api/alerts", params={"machine_id": line}).json()["alerts"]][0] == "above_target"
    case = client.post("/api/alert-cases", json=info)
    assert case.status_code == 201 and case.json()["original_metric"] == 10
    assert client.post("/api/alert-cases", json=info).status_code == 409
    path = f"/api/alert-cases/{case.json()['id']}/resolve"
    with TestClient(app, base_url="https://testserver") as other:
        account(other, "other@example.com")
        assert other.get("/api/alert-cases").json() == []
        assert other.post(path, json={"action": "changed"}).status_code == 404
    assert client.post(path, json={"action": "Checked feed consistency"}).status_code == 200
    assert client.get("/api/alert-cases").json()[0]["condition"] == "active"
    add(client, batch(line, "good", produced_on=today, rejected_kg=0, total_kg=300))
    row = client.get("/api/alert-cases").json()[0]
    assert row["condition"] == "clear" and row["resolved_at"] and row["action"] == "Checked feed consistency"


def test_shadow_is_not_approvable_and_joins_verified_future_outcome(setup, monkeypatch):
    import backend.app as api_module

    client, _, _ = setup
    account(client)
    line = machine(client)
    yesterday = date.today() - timedelta(days=1)
    class PriorDate(date):
        @classmethod
        def today(cls):
            return yesterday

    for n in range(8):
        row = add(client, batch(line, f"T{n}", produced_on=(yesterday - timedelta(days=n+1)).isoformat(), rejected_kg=2))
        assert client.patch(f"/api/batches/{row['id']}/quality", json={"quality_verified": True}).status_code == 200
    monkeypatch.setattr(api_module, "date", PriorDate)
    material = {"machine_id": line, "polymer": "PP", "purity_pct": 95, "moisture_pct": 1}
    estimate = client.post("/api/shadow", json=material)
    assert estimate.status_code == 201 and estimate.json()["status"] == "shadow"
    rec = estimate.json()["id"]
    assert client.get("/api/recommendations").json() == []
    assert client.post(f"/api/recommendations/{rec}/approve").status_code == 409
    def link(row):
        return client.post(f"/api/shadow/{rec}/outcome", json={"batch_id": row["id"]})
    same_day = add(client, batch(line, "same", phase="pilot", produced_on=yesterday.isoformat()))
    assert link(same_day).status_code == 422
    actual = add(client, batch(line, "future", phase="pilot", produced_on=date.today().isoformat(), temperature_c=205, rejected_kg=3))
    assert link(actual).status_code == 422
    client.patch(f"/api/batches/{actual['id']}/quality", json={"quality_verified": True})
    assert link(actual).status_code == 201
    assert link(actual).status_code == 409
    report = client.get("/api/shadow", params={"machine_id": line, "polymer": "PP"}).json()
    assert (report["baseline"]["count"], report["baseline"]["reject_pct"], report["shadow"]["reject_pct"]) == (8, 2, 3)
    assert report["estimates"][0]["outcome"]["absolute_setting_difference"]["temperature_c"] == 5
    assert report["setting_units"]["temperature_c"] == "°C"
