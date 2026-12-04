import os
from pathlib import Path

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Float, ForeignKey, Integer, JSON, MetaData,
    String, Table, UniqueConstraint, create_engine, event,
)

metadata = MetaData()
factories = Table("factories", metadata,
    Column("id", String(36), primary_key=True),
    Column("name", String(120), nullable=False),
)
users = Table("users", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("password_hash", String(256), nullable=False),
)
sessions = Table("sessions", metadata,
    Column("id_hash", String(64), primary_key=True),
    Column("user_id", ForeignKey("users.id"), nullable=False),
    Column("csrf_hash", String(64), nullable=False),
    Column("expires_at", Float, nullable=False),
)
machines = Table("machines", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("name", String(120), nullable=False),
    Column("manufacturer", String(120), nullable=False, default="Unknown"),
    Column("model", String(120), nullable=False, default="Unknown"),
    Column("machine_type", String(40), nullable=False, default="extruder"),
    Column("temperature_min", Float, nullable=False),
    Column("temperature_max", Float, nullable=False),
    Column("rpm_max", Float, nullable=False),
    Column("pressure_max", Float, nullable=False),
    UniqueConstraint("factory_id", "name"),
    CheckConstraint("temperature_min < temperature_max"),
    CheckConstraint("rpm_max > 0 AND pressure_max > 0"),
)
batches = Table("batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("machine_id", ForeignKey("machines.id"), nullable=False, index=True),
    Column("operator_id", ForeignKey("users.id"), nullable=False),
    Column("code", String(80), nullable=False),
    Column("produced_on", String(10), nullable=False, index=True),
    Column("phase", String(10), nullable=False),
    Column("polymer", String(10), nullable=False),
    Column("purity_pct", Float, nullable=False),
    Column("moisture_pct", Float, nullable=False),
    Column("temperature_c", Float, nullable=False),
    Column("screw_rpm", Float, nullable=False),
    Column("pressure_bar", Float, nullable=False),
    Column("total_kg", Float, nullable=False),
    Column("rejected_kg", Float, nullable=False),
    Column("quality_verified", Boolean, nullable=False, default=False),
    Column("quality_verified_by", ForeignKey("users.id")),
    Column("quality_verified_at", Float),
    UniqueConstraint("factory_id", "code"),
    CheckConstraint("total_kg > 0 AND rejected_kg >= 0 AND rejected_kg <= total_kg"),
    CheckConstraint("purity_pct >= 0 AND purity_pct <= 100 AND moisture_pct >= 0 AND moisture_pct <= 100"),
    CheckConstraint("phase IN ('baseline', 'pilot')"),
)
model_runs = Table("model_runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("machine_id", ForeignKey("machines.id"), nullable=False),
    Column("polymer", String(10), nullable=False),
    Column("model_version", String(80), nullable=False),
    Column("training_count", Integer, nullable=False),
    Column("holdout_count", Integer, nullable=False),
    Column("evaluation", JSON, nullable=False),
    Column("created_by", ForeignKey("users.id"), nullable=False),
    Column("created_at", Float, nullable=False),
)
recommendations = Table("recommendations", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("machine_id", ForeignKey("machines.id"), nullable=False),
    Column("requested_by", ForeignKey("users.id"), nullable=False),
    Column("polymer", String(10), nullable=False),
    Column("purity_pct", Float, nullable=False),
    Column("moisture_pct", Float, nullable=False),
    Column("model_version", String(80), nullable=False),
    Column("model_run_id", ForeignKey("model_runs.id"), nullable=False),
    Column("training_count", Integer, nullable=False),
    Column("evaluation", JSON, nullable=False),
    Column("temperature_c", Float, nullable=False),
    Column("screw_rpm", Float, nullable=False),
    Column("pressure_bar", Float, nullable=False),
    Column("created_at", Float, nullable=False),
    Column("approved_by", ForeignKey("users.id")),
    Column("approved_at", Float),
)

downtime_events = Table("downtime_events", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("machine_id", ForeignKey("machines.id"), nullable=False, index=True),
    Column("started_on", String(10), nullable=False, index=True),
    Column("minutes", Float, nullable=False),
    Column("kind", String(20), nullable=False),
    Column("note", String(500), nullable=False, default=""),
    Column("created_by", ForeignKey("users.id"), nullable=False),
    Column("created_at", Float, nullable=False),
    CheckConstraint("minutes > 0 AND minutes <= 20160"),
    CheckConstraint("kind IN ('downtime', 'maintenance', 'quality_drift')"),
)
polymer_prices = Table("polymer_prices", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("polymer", String(10), nullable=False),
    Column("price_per_kg", Float, nullable=False),
    Column("currency", String(3), nullable=False, default="IRR"),
    Column("updated_by", ForeignKey("users.id"), nullable=False),
    Column("updated_at", Float, nullable=False),
    UniqueConstraint("factory_id", "polymer"),
    CheckConstraint("price_per_kg > 0"),
)
passports = Table("passports", metadata,
    Column("token", String(64), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("batch_id", ForeignKey("batches.id"), nullable=False, unique=True),
    Column("content_hash", String(64), nullable=False),
    Column("snapshot", JSON, nullable=False),
    Column("issued_by", ForeignKey("users.id"), nullable=False),
    Column("issued_at", Float, nullable=False),
)

material_intake = Table("material_intake", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("received_on", String(10), nullable=False, index=True),
    Column("supplier", String(120), nullable=False, default=""),
    Column("polymer", String(10), nullable=False),
    Column("mass_kg", Float, nullable=False),
    Column("created_by", ForeignKey("users.id"), nullable=False),
    Column("created_at", Float, nullable=False),
    CheckConstraint("mass_kg > 0 AND mass_kg <= 10000000"),
)
energy_readings = Table("energy_readings", metadata,
    Column("id", String(36), primary_key=True),
    Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
    Column("machine_id", ForeignKey("machines.id"), nullable=False, index=True),
    Column("reading_on", String(10), nullable=False, index=True),
    Column("kwh", Float, nullable=False),
    Column("created_by", ForeignKey("users.id"), nullable=False),
    Column("created_at", Float, nullable=False),
    UniqueConstraint("factory_id", "machine_id", "reading_on"),
    CheckConstraint("kwh > 0 AND kwh <= 1000000"),
)
factory_settings = Table("factory_settings", metadata,
    Column("factory_id", ForeignKey("factories.id"), primary_key=True),
    Column("carbon_factor_kg_per_kg", Float),
    Column("updated_by", ForeignKey("users.id"), nullable=False),
    Column("updated_at", Float, nullable=False),
    CheckConstraint("carbon_factor_kg_per_kg IS NULL OR (carbon_factor_kg_per_kg > 0 AND carbon_factor_kg_per_kg <= 100)"),
)


# Additive pilot tables: existing installations can initialize without rewriting old rows.
def pilot_table(name, *columns):
    return Table(name, metadata,
        Column("id", String(36), primary_key=True),
        Column("factory_id", ForeignKey("factories.id"), nullable=False, index=True),
        Column("created_by", ForeignKey("users.id"), nullable=False),
        Column("created_at", Float, nullable=False), *columns)


lot_allocations = pilot_table("lot_allocations",
    Column("intake_id", ForeignKey("material_intake.id"), nullable=False, index=True),
    Column("batch_id", ForeignKey("batches.id"), nullable=False, index=True),
    Column("mass_kg", Float, nullable=False),
    CheckConstraint("mass_kg > 0"), UniqueConstraint("intake_id", "batch_id"))
quality_specs = pilot_table("quality_specs",
    Column("polymer", String(10), nullable=False), Column("grade", String(120), nullable=False),
    Column("revision", Integer, nullable=False), Column("limits", JSON, nullable=False),
    UniqueConstraint("factory_id", "polymer", "grade", "revision"))
quality_reviews = pilot_table("quality_reviews",
    Column("batch_id", ForeignKey("batches.id"), nullable=False, index=True),
    Column("spec_id", ForeignKey("quality_specs.id"), nullable=False),
    Column("status", String(10), nullable=False), Column("report", JSON, nullable=False))
production_shifts = pilot_table("production_shifts",
    Column("machine_id", ForeignKey("machines.id"), nullable=False),
    Column("worked_on", String(10), nullable=False), Column("name", String(120), nullable=False),
    Column("planned_minutes", Integer, nullable=False), Column("run_minutes", Integer, nullable=False),
    Column("ideal_kg_per_hour", Float), Column("downtime_reason", String(500), nullable=False),
    Column("output_complete", Boolean, nullable=False),
    UniqueConstraint("machine_id", "worked_on", "name"))
shift_batches = pilot_table("shift_batches",
    Column("shift_id", ForeignKey("production_shifts.id"), nullable=False, index=True),
    Column("batch_id", ForeignKey("batches.id"), nullable=False, unique=True))
alert_cases = pilot_table("alert_cases",
    Column("code", String(40), nullable=False), Column("machine_id", ForeignKey("machines.id")),
    Column("owner", String(120), nullable=False), Column("original_metric", Float),
    Column("action", String(500)), Column("resolved_by", ForeignKey("users.id")),
    Column("resolved_at", Float))
shadow_outcomes = pilot_table("shadow_outcomes",
    Column("recommendation_id", ForeignKey("recommendations.id"), nullable=False, unique=True),
    Column("batch_id", ForeignKey("batches.id"), nullable=False, unique=True))


def make_engine(url=None):
    data_dir = Path(os.environ.get("GRANOVO_DATA_DIR", Path(__file__).resolve().parents[1]))
    default = "sqlite:///" + str(data_dir / "granovo.db")
    engine = create_engine(url or os.environ.get("DATABASE_URL", default), hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine


if __name__ == "__main__":
    import sys

    from sqlalchemy.exc import SQLAlchemyError

    engine = make_engine()
    try:
        metadata.create_all(engine)
    except SQLAlchemyError as error:
        print(f"Schema initialization failed: {type(error).__name__}", file=sys.stderr)
        sys.exit(1)
    finally:
        engine.dispose()
    print("Initial schema ready. Existing tables were not changed.")
