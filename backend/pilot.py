import csv
import io
import time
from datetime import date
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import func, insert, select, update

from backend import db, pilot_schemas as schemas

SETTING_UNITS = {"temperature_c": "°C", "screw_rpm": "rpm", "pressure_bar": "bar"}


def scoped(table, user):
    return table.c.factory_id == user["factory_id"]


def get_record(conn, table, user, record_id):
    row = conn.execute(select(table).where(scoped(table, user), table.c.id == record_id)).mappings().first()
    if row is None:
        raise HTTPException(404, "Record not found in this factory")
    return row


def lock_factory(conn, user):
    # Serialize pilot writes on both databases, including aggregate lot-capacity checks.
    conn.execute(update(db.factories).where(db.factories.c.id == user["factory_id"]).values(name=db.factories.c.name))


def save(conn, table, user, **fields):
    values = dict(id=str(uuid4()), factory_id=user["factory_id"], created_by=user["id"], created_at=time.time(), **fields)
    conn.execute(insert(table).values(**values))
    return values


def latest_review(conn, user, batch_id):
    return conn.execute(select(db.quality_reviews).where(scoped(db.quality_reviews, user),
        db.quality_reviews.c.batch_id == batch_id).order_by(db.quality_reviews.c.created_at.desc(),
        db.quality_reviews.c.id.desc()).limit(1)).mappings().first()


def add_allocation(conn, user, data):
    lot = get_record(conn, db.material_intake, user, data.intake_id)
    batch = get_record(conn, db.batches, user, data.batch_id)
    if lot["received_on"] > batch["produced_on"]:
        raise HTTPException(422, "Lot was received after batch production")
    table = db.lot_allocations
    filters = (scoped(table, user), table.c.intake_id == data.intake_id)
    if conn.execute(select(table.c.id).where(*filters, table.c.batch_id == data.batch_id)).first():
        raise HTTPException(409, "This lot is already allocated to the batch")
    used = conn.execute(select(func.sum(table.c.mass_kg)).where(*filters)).scalar_one() or 0
    if used + data.mass_kg - lot["mass_kg"] > 1e-8:
        raise HTTPException(409, "Allocated mass exceeds received lot mass")
    return save(conn, table, user, **data.model_dump())


def shift_metrics(row, batches):
    total = sum(b["total_kg"] for b in batches)
    reject = sum(b["rejected_kg"] for b in batches)
    availability = row["run_minutes"] / row["planned_minutes"]
    rate = row["ideal_kg_per_hour"]
    ideal = rate * row["run_minutes"] / 60 if rate else None
    performance = total / ideal if total and ideal else None
    quality = (total - reject) / total if total and all(b["quality_verified"] for b in batches) else None
    oee = (availability * performance * quality
           if row["output_complete"] and performance is not None and performance <= 1 and quality is not None else None)
    def pct(number):
        return round(number * 100, 3) if number is not None else None

    return {**dict(row), "batch_codes": [b["code"] for b in batches], "produced_kg": round(total, 3),
        "rejected_kg": round(reject, 3), "lost_minutes": row["planned_minutes"] - row["run_minutes"],
        "availability_pct": pct(availability), "performance_pct": pct(performance), "quality_pct": pct(quality),
        "oee_pct": pct(oee), "oee_note": "Check ideal throughput: performance exceeds 100%." if performance is not None and performance > 1 else
        "Requires confirmed complete, linked and verified output, run time, and ideal throughput." if oee is None else None}


def install(app, authenticated, connection, findings, generate_shadow):
    @app.get("/api/traceability")
    def traceability(batch_id: str | None = None, intake_id: str | None = None,
                     user=Depends(authenticated), conn=Depends(connection)):
        table = db.lot_allocations
        filters = [scoped(table, user), scoped(db.batches, user), scoped(db.material_intake, user)]
        if bool(batch_id) == bool(intake_id):
            raise HTTPException(422, "Select exactly one batch or intake lot")
        if batch_id:
            get_record(conn, db.batches, user, batch_id)
            filters.append(table.c.batch_id == batch_id)
        else:
            get_record(conn, db.material_intake, user, intake_id)
            filters.append(table.c.intake_id == intake_id)
        rows = conn.execute(select(table.c.intake_id, table.c.batch_id, table.c.mass_kg, db.batches.c.code,
            db.material_intake.c.supplier, db.material_intake.c.received_on, db.material_intake.c.polymer)
            .join(db.batches, table.c.batch_id == db.batches.c.id)
            .join(db.material_intake, table.c.intake_id == db.material_intake.c.id).where(*filters)
            .order_by(table.c.created_at, table.c.id)).mappings()
        return {"items": [dict(row) for row in rows]}

    @app.post("/api/traceability", status_code=201)
    def allocate(data: schemas.Allocation, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        return add_allocation(conn, user, data)

    @app.post("/api/traceability/import", status_code=201)
    async def import_allocations(request: Request, user=Depends(authenticated), conn=Depends(connection)):
        if request.headers.get("content-type", "").split(";")[0] != "text/csv":
            raise HTTPException(415, "Send UTF-8 CSV with content type text/csv")
        try:
            reader = csv.DictReader(io.StringIO((await request.body()).decode("utf-8-sig"), newline=""), strict=True)
            expected = set(schemas.Allocation.model_fields)
            if not reader.fieldnames or len(reader.fieldnames) != len(expected) or set(reader.fieldnames) != expected:
                raise HTTPException(422, "Use CSV columns intake_id,batch_id,mass_kg")
            lock_factory(conn, user)
            count = 0
            for count, row in enumerate(reader, 1):
                if count > 500:
                    raise HTTPException(422, "Maximum 500 rows per CSV")
                try:
                    add_allocation(conn, user, schemas.Allocation.model_validate(row))
                except (ValidationError, HTTPException):
                    raise HTTPException(422, f"Invalid allocation at CSV row {count + 1}; nothing imported") from None
            if not count:
                raise HTTPException(422, "CSV contains no rows")
        except (UnicodeError, csv.Error):
            raise HTTPException(422, "CSV must be correctly quoted UTF-8") from None
        return {"imported": count}

    @app.get("/api/quality/specs")
    def specs(user=Depends(authenticated), conn=Depends(connection)):
        table = db.quality_specs
        return [dict(row) for row in conn.execute(select(table).where(scoped(table, user))
            .order_by(table.c.polymer, table.c.grade, table.c.revision.desc()).limit(200)).mappings()]

    @app.post("/api/quality/specs", status_code=201)
    def create_spec(data: schemas.Grade, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        table = db.quality_specs
        fields = data.model_dump(include={"polymer", "grade", "revision"})
        if conn.execute(select(table.c.id).where(scoped(table, user), *(table.c[key] == value for key, value in fields.items()))).first():
            raise HTTPException(409, "Grade revision already exists")
        return save(conn, table, user, **fields, limits=data.model_dump(exclude=set(fields)))

    @app.get("/api/batches/{batch_id}/reviews")
    def reviews(batch_id: str, user=Depends(authenticated), conn=Depends(connection)):
        get_record(conn, db.batches, user, batch_id)
        table = db.quality_reviews
        return [dict(row) for row in conn.execute(select(table).where(scoped(table, user), table.c.batch_id == batch_id)
            .order_by(table.c.created_at.desc(), table.c.id.desc()).limit(100)).mappings()]

    @app.post("/api/batches/{batch_id}/reviews", status_code=201)
    def review(batch_id: str, data: schemas.Review, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        batch = get_record(conn, db.batches, user, batch_id)
        spec = get_record(conn, db.quality_specs, user, data.spec_id)
        if spec["polymer"] != batch["polymer"]:
            raise HTTPException(422, "Grade polymer must match batch polymer")
        last = latest_review(conn, user, batch_id)
        if (last and last["status"] == "release") or conn.execute(select(db.passports.c.batch_id).where(
                scoped(db.passports, user), db.passports.c.batch_id == batch_id)).first():
            raise HTTPException(409, "Released or published batches cannot be reviewed again")
        limits = spec["limits"]
        checks = {"moisture": data.moisture_pct <= limits["max_moisture_pct"],
                  "mfr": limits["min_mfr"] <= data.mfr <= limits["max_mfr"]}
        released = data.decision == "release"
        if released and not all(checks.values()):
            raise HTTPException(409, "Out-of-spec measurements cannot be released")
        report = {"grade": spec["grade"], "revision": spec["revision"], "limits": limits, "moisture_pct": data.moisture_pct,
                  "mfr_g_per_10_min": data.mfr, "checks": checks, "status": data.decision, "source": "factory-reported"}
        result = save(conn, db.quality_reviews, user, batch_id=batch_id, spec_id=data.spec_id,
                      status=data.decision, report={**report, "note": data.note})
        conn.execute(update(db.batches).where(scoped(db.batches, user), db.batches.c.id == batch_id).values(
            quality_verified=released, quality_verified_by=user["id"] if released else None,
            quality_verified_at=result["created_at"] if released else None))
        return result

    @app.post("/api/shifts", status_code=201)
    def create_shift(data: schemas.Shift, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        get_record(conn, db.machines, user, data.machine_id)
        table = db.production_shifts
        day = data.worked_on.isoformat()
        if conn.execute(select(table.c.id).where(scoped(table, user), table.c.machine_id == data.machine_id,
                table.c.worked_on == day, table.c.name == data.name)).first():
            raise HTTPException(409, "A shift already uses this name on this machine and day")
        planned = conn.execute(select(func.sum(table.c.planned_minutes)).where(scoped(table, user),
            table.c.machine_id == data.machine_id, table.c.worked_on == day)).scalar_one() or 0
        if planned + data.planned_minutes > 1440:
            raise HTTPException(422, "Planned shift minutes exceed one machine-day")
        batches = [get_record(conn, db.batches, user, batch_id) for batch_id in data.batch_ids]
        if any(b["machine_id"] != data.machine_id or b["produced_on"] != day for b in batches):
            raise HTTPException(422, "Shift batches must match the machine and date")
        if data.batch_ids and conn.execute(select(db.shift_batches.c.id).where(scoped(db.shift_batches, user),
                db.shift_batches.c.batch_id.in_(data.batch_ids))).first():
            raise HTTPException(409, "A batch is already linked to a shift")
        row = save(conn, table, user, **data.model_dump(mode="json", exclude={"batch_ids"}))
        for batch in batches:
            save(conn, db.shift_batches, user, shift_id=row["id"], batch_id=batch["id"])
        return shift_metrics(row, batches)

    @app.get("/api/shifts")
    def shifts(machine_id: str | None = None, user=Depends(authenticated), conn=Depends(connection)):
        table = db.production_shifts
        filters = [scoped(table, user)]
        if machine_id:
            get_record(conn, db.machines, user, machine_id)
            filters.append(table.c.machine_id == machine_id)
        rows = conn.execute(select(table).where(*filters).order_by(table.c.worked_on.desc(), table.c.id).limit(100)).mappings().all()
        links = db.shift_batches
        batches = {}
        for row in conn.execute(select(links.c.shift_id, db.batches).join(db.batches, links.c.batch_id == db.batches.c.id)
                .where(scoped(links, user), scoped(db.batches, user), links.c.shift_id.in_([r["id"] for r in rows]))).mappings():
            batches.setdefault(row["shift_id"], []).append(row)
        return [shift_metrics(row, batches.get(row["id"], [])) for row in rows]

    @app.get("/api/alert-cases")
    def cases(user=Depends(authenticated), conn=Depends(connection)):
        table = db.alert_cases
        rows = conn.execute(select(table).where(scoped(table, user)).order_by(table.c.created_at.desc()).limit(100)).mappings().all()
        current = {}
        result = []
        for row in rows:
            machine = row["machine_id"]
            if machine not in current:
                current[machine] = findings(user, conn, machine)
            state = current[machine]
            matching = next((item for item in state["alerts"] if item["code"] == row["code"]), None)
            checkable = state["checkable"].get(row["code"], False)
            result.append({**dict(row), "condition": "active" if matching else "clear" if checkable else "unknown"})
        return result

    @app.post("/api/alert-cases", status_code=201)
    def open_case(data: schemas.AlertCase, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        if data.machine_id:
            get_record(conn, db.machines, user, data.machine_id)
        alert = next((item for item in findings(user, conn, data.machine_id)["alerts"] if item["code"] == data.code), None)
        if alert is None:
            raise HTTPException(409, "Only a currently detected condition can open a case")
        table = db.alert_cases
        scope = table.c.machine_id == data.machine_id
        if conn.execute(select(table.c.id).where(scoped(table, user), scope, table.c.code == data.code, table.c.resolved_at.is_(None))).first():
            raise HTTPException(409, "An open case already exists for this condition and scope")
        return save(conn, table, user, **data.model_dump(), original_metric=alert["metric"])

    @app.post("/api/alert-cases/{case_id}/resolve")
    def resolve_case(case_id: str, data: schemas.Resolution, user=Depends(authenticated), conn=Depends(connection)):
        table = db.alert_cases
        lock_factory(conn, user)
        get_record(conn, table, user, case_id)
        result = conn.execute(update(table).where(scoped(table, user), table.c.id == case_id, table.c.resolved_at.is_(None))
            .values(action=data.action, resolved_by=user["id"], resolved_at=time.time()))
        if not result.rowcount:
            raise HTTPException(409, "Case is already resolved")
        return {"status": "resolved"}

    app.post("/api/shadow", status_code=201)(generate_shadow)

    @app.post("/api/shadow/{recommendation_id}/outcome", status_code=201)
    def outcome(recommendation_id: str, data: schemas.Outcome, user=Depends(authenticated), conn=Depends(connection)):
        lock_factory(conn, user)
        rec = get_record(conn, db.recommendations, user, recommendation_id)
        batch = get_record(conn, db.batches, user, data.batch_id)
        if not rec["evaluation"].get("shadow_on") or batch["phase"] != "pilot" or batch["produced_on"] <= rec["evaluation"]["shadow_on"]:
            raise HTTPException(422, "Select a pilot batch produced after the shadow estimate date")
        if not batch["quality_verified"] or any(batch[key] != rec[key] for key in ("machine_id", "polymer", "purity_pct", "moisture_pct")):
            raise HTTPException(422, "Outcome must be quality-verified and match the estimate's material and machine")
        table = db.shadow_outcomes
        if conn.execute(select(table.c.id).where(scoped(table, user),
                (table.c.batch_id == data.batch_id) | (table.c.recommendation_id == recommendation_id))).first():
            raise HTTPException(409, "Batch or estimate already has an outcome link")
        return save(conn, table, user, recommendation_id=recommendation_id, batch_id=data.batch_id)

    @app.get("/api/shadow")
    def shadow(machine_id: str, polymer: schemas.Polymer, user=Depends(authenticated), conn=Depends(connection)):
        get_record(conn, db.machines, user, machine_id)
        recs, links, batches = db.recommendations, db.shadow_outcomes, db.batches
        linked = select(links.c.batch_id).where(scoped(links, user), links.c.recommendation_id == recs.c.id).scalar_subquery()
        records = conn.execute(select(recs, linked.label("batch_id")).where(scoped(recs, user), recs.c.machine_id == machine_id,
            recs.c.polymer == polymer, recs.c.evaluation["shadow_on"].as_string().is_not(None))
            .order_by(recs.c.created_at.desc()).limit(100)).mappings().all()
        pairs = []
        estimates = []
        for rec in records:
            entry = {"id": rec["id"], "shadow_on": rec["evaluation"]["shadow_on"], "model_version": rec["model_version"],
                     "holdout_mae": rec["evaluation"]["holdout_mae"], "outcome": None}
            if rec["batch_id"]:
                batch = get_record(conn, batches, user, rec["batch_id"])
                entry["outcome"] = {"code": batch["code"], "verified": batch["quality_verified"],
                    "reject_pct": round(batch["rejected_kg"] / batch["total_kg"] * 100, 3),
                    "actual_settings": {key: batch[key] for key in SETTING_UNITS},
                    "absolute_setting_difference": {key: round(abs(batch[key] - rec[key]), 3) for key in SETTING_UNITS}}
                if batch["quality_verified"]:
                    pairs.append((entry["shadow_on"], batch))
                entry["estimated_settings"] = {key: rec[key] for key in SETTING_UNITS}
            estimates.append(entry)
        def summary(count, total, rejected):
            return {"count": count, "total_kg": round(total, 3), "reject_pct": round(rejected / total * 100, 3) if total else None}

        cutoff = min((day for day, _ in pairs), default=None)
        baseline = (0, 0, 0)
        if cutoff:
            baseline = conn.execute(select(func.count(), func.coalesce(func.sum(batches.c.total_kg), 0),
                func.coalesce(func.sum(batches.c.rejected_kg), 0)).where(scoped(batches, user), batches.c.machine_id == machine_id,
                batches.c.polymer == polymer, batches.c.phase == "baseline", batches.c.produced_on < cutoff,
                batches.c.quality_verified.is_(True))).one()
        return {"estimates": estimates, "setting_units": SETTING_UNITS, "baseline_before": cutoff, "baseline": summary(*baseline),
                "shadow": summary(len(pairs), sum(b["total_kg"] for _, b in pairs), sum(b["rejected_kg"] for _, b in pairs)),
                "notice": "Descriptive comparison of up to 100 recent shadow estimates. Suggestions did not control equipment; reject rates do not establish effectiveness."}
