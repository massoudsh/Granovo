# Competitive analysis and adopted features

> Reviewed 2026-11-24. Purpose: identify what mature recycling and production-analytics
> products do well, and adopt only what Granovo can implement honestly without factory
> data, lab access, or a payments partner.

## Rivals reviewed

### International

| Product | What it is | Strength worth copying |
|---|---|---|
| **EREOMA PredictOn** ([source](https://www.erema.com/en/public-relations-news/new-intelligent-assistance-systems-for-more-uptime--3260)) | Assistance systems on recycling extruders (Drive, Plastification Unit) that watch the plasticising unit and flag drift before breakdown | Predictive-maintenance framing: uptime and availability, not only quality |
| **TOMRA Waste Analyzer / PolyPerception** ([source](https://www.tomra.com/waste-metal-recycling/products/digital-solutions/waste-analyzer)) | Camera-based end-to-end material tracking across a sorting line | Material-flow accounting: where mass is lost, by stream |
| **Cirplus** ([source](https://netzerocompare.com/software/cirplus)) | Recyclate marketplace with DIN SPEC 91446 grading and CIRPASS digital product passports | Standardised, verifiable batch documentation a buyer can check |
| **Recyda** ([source](https://recyda.com/)) | Packaging compliance and recyclability assessment, EPR reporting | Compliance framing and portfolio-level scores |
| **EverestLabs Navigator** ([source](https://everestlabs.ai/news/everestlabs-launches-first-ever-agentic-ai-platform-for-materials-processing-recovery-and-recycling-facilities)) | Multi-agent AI platform for MRFs | Guided onboarding and staged rollout of AI features |

### Iranian

| Product | What it is | Strength worth copying |
|---|---|---|
| **Bazmand** ([source](https://linkedin.com/company/146608305)) | Smart dry-waste collection linked to municipal service | Sit-to-collector supply chain, instant pricing and payment |
| **GAIN / businessscrap** ([source](https://businessscrap.com/who-we-are)) | AI/BI aggregator connecting households, collectors, and recyclers | Aggregation and supply matching across many small sources |
| **Pakdoon Clean Waste** ([source](https://cleanwaste.pakdoon.com/en)) | Waste-management and recycling services group | Operational service layers |
| **Sharif waste-management platform** ([source](https://www.tehrantimes.com/news/437172/Tech-solutions-for-waste-management-in-Iran)) | Municipal solid-waste platform, six web apps | Multi-tenant administration and reporting |
| **Iran Recycling System proposal** ([source](https://github.com/IranAzadAbad/ideas/discussions/15)) | Bilingual standards-based recycling map for citizens and centres | Bilingual, locally adapted standards |

Sector context: Iran generates about four million tonnes of plastic waste yearly
([Tehran Chamber](https://otaghiranonline.ir/news/70013/)), and the industry body for recyclers
is the [Iran Recycling Industries Federation](https://irfederation.ir/faq).

## The five features adopted

Chosen because they are the intersection of "every strong rival has this" and "Granovo can build
it truthfully today, without fabricated data".

### 1. Predictive maintenance and availability — from EREMA PredictOn

Rivals sell uptime, not just quality. Granovo now records downtime, maintenance, and quality-drift
events per machine and reports calendar-window availability and MTBF.

- `POST /api/downtime`, `GET /api/downtime`, `GET /api/availability`
- Honest scope: calendar availability, **not** OEE. It assumes a machine could run the entire
  window and does not model planned production hours or output quality.
- Guards: minutes must be 1–20160, dates cannot be in the future, machines are factory-scoped.

### 2. Recyclate price book and rejection-cost reporting — from Cirplus and Bazmand pricing

Both a marketplace and a collection service make the money legible. Granovo now keeps a
factory-owned price book and reports the cost of rejected mass.

- `PUT /api/prices`, `GET /api/prices`, `GET /api/value-report`
- Values are `your price × recorded mass` — not invoices, not market quotes.
- Currencies are reported per currency and **never summed together**, so an IRR and a USD figure
  cannot be silently added.

### 3. Digital quality passport — from Cirplus CIRPASS and R-Cycle

Buyers need to check a claim. Granovo issues a token-addressed passport for a quality-verified
batch, minted from an immutable snapshot plus a SHA-256 content hash.

- `POST /api/batches/{id}/passport`, `GET /api/passports`, `GET /public/passports/{token}`
- Public page shows the snapshot and recomputes the hash, so a tampered record reports
  `status: "tampered"` instead of appearing valid.
- Only `code`, date, polymer, purity, moisture, masses, and verification status are published —
  no factory ID, operator ID, or email.
- Explicitly **not** a legal, laboratory, or recycled-content certificate.

### 4. Onboarding readiness scorecard — from EverestLabs rollout and Sharif admin platform

Mature products guide setup instead of leaving an empty dashboard. A seven-item scorecard shows
what is still missing before a pilot.

- `GET /api/readiness`
- Tracks machine limits, batches, baseline data, eight verified batches, price book, downtime
  logs, and first passport.
- Describes data completeness only — never claims product quality or pilot success.

### 5. Confidence and expected range on recommendations — from EREMA assistance-system UX

Every rival that shows a prediction also shows how much to trust it. Recommendations now carry a
confidence level and the min–max range of the nearest historical neighbours.

- `predict()` returns `confidence` (`high`/`medium`/`low`) and `expected_range`.
- Still gated by at least eight verified sub-5% batches, range checks, and explicit operator
  approval. No machine control is added.

## Deliberately not adopted

- **Automatic extruder/PLC control (EREOMA):** requires certified safety engineering and real
  hardware validation. Out of scope for a pre-pilot product.
- **Camera/spectral polymer identification (TOMRA):** needs hardware and labelled images.
- **Marketplace settlement (Cirplus, Bazmand):** needs a payments and compliance partner.
- **Recycled-content certification (Cirplus, R-Cycle):** a legal attestation, not a software
  feature; shipping it would be misrepresentation.

## Verification

- 34 backend tests on SQLite, 56 on SQLite + PostgreSQL 17 (including backup restore)
- 13 browser-free dashboard tests
- New coverage: downtime validation and isolation, currency separation, passport tamper
  detection, readiness progression, cross-origin and CSRF rejection on the new routes

---

# Round 2 — operations and sustainability

> Reviewed 2026-12-01. A second pass over different products, focused on what round one did not
> cover: material balance, energy, emissions, drift alerting, and exportable reporting.

## Rivals reviewed

### International

| Product | What it is | Strength worth copying |
|---|---|---|
| **Greyparrot** ([source](https://www.greyparrot.ai)) | AI waste analytics over conveyor belts | Live OEE framing, **alerts when a score moves**, and attribution of a change to a specific line or shift |
| **Recycleye** ([source](https://www.cbinsights.com/company/recycleye)) | AI sorting robots plus analytics | Yield and purity as the headline commercial numbers |
| **Infor Plastics ERP** ([source](https://www.infor.com/en-au/industries/industrial-manufacturing/plastics-manufacturing)) | ERP for plastics manufacturers | Expected vs actual yield, scrap/purge/regrind captured in production reporting |
| **IBM Envizi / ISO 14001 tooling** ([comparison](https://gitnux.org/best/plastic-recycling-software), [ISO 14001 waste](https://wastemission.com/blog/iso-14001-waste-compliance)) | Sustainability and compliance suites | Built-in carbon saving report, energy tracking, audit-ready records |
| **TYC ISO 14067 carbon footprint** ([source](https://www.tyc-tw.com/en/faq_iso14067)) | Material-level carbon accounting | Quantifying emissions at the material level rather than only recycled-content percentages |

### Iranian

| Product | What it is | Strength worth copying |
|---|---|---|
| **فراشتاب کیان آریا** ([source](https://www.irib-news.ir/fa/news/3213283/)) | Smart waste management for large industrial, commercial and medical sites; proposes corrections and exports Office files | Corrective suggestions plus **exportable reporting** |
| **تپش** ([source](https://nabzefanavari.ir/fa/news/15931/)) | Urban waste management platform | Operational dashboards for managers |
| **زیما (Zima)** ([source](https://nabzefanavari.ir/fa/news/15931/)) | Online household and industrial waste collection | Industrial-waste collection coordination |
| **Mashhad municipality platform** ([source](https://newgas.ir/blog/waste-management)) | Smart monitoring of waste status | Municipal-level monitoring and cost reduction |
| **بازماند (Bazmand)** ([source](https://myket.ir/app/com.cyropolis.bazmand.citizen)) | Six integrated waste apps | Multi-role product family rather than one screen |

## The five features adopted in round two

### 1. Material intake and mass balance — from Infor and Greyparrot

Infor reports expected vs actual yield; Greyparrot sells visibility into where material goes.
Granovo now logs supplier intake lots and compares them with recorded output.

- `POST /api/intake`, `GET /api/intake`, `GET /api/mass-balance`
- Reports intake, produced, good, rejected, process loss, yield %, and reject %.
- Process loss is `intake − output` and **can be negative** when intake is under-recorded;
  the API says so instead of hiding it.

### 2. Energy intensity — from IBM Envizi and the ISO 14001 tooling

Energy is the missing half of the sustainability story. Granovo now stores one meter reading per
machine per day and reports kWh per kg.

- `POST /api/energy` (upsert per machine/day), `GET /api/energy-report?window_days=`
- Reports kWh, reading count, kWh/kg produced and kWh/kg good output.
- Not submetered per batch and does not separate idle draw; stated in the response.

### 3. Carbon estimate — from TYC ISO 14067 and Envizi carbon reporting

- `PUT /api/settings/carbon`, `GET /api/settings`, `GET /api/carbon-report`
- Avoided CO₂e = good mass × a factor **the factory enters**. Granovo does not supply or verify
  the factor, and the response says this is not an ISO 14067 declaration.

### 4. Drift alerts — from Greyparrot "when the score moves"

Greyparrot's differentiator is telling you that something changed. Granovo now computes alerts
instead of waiting for someone to read a chart.

- `GET /api/alerts` returns severity-ranked findings:
  - `above_target` (high) — 14-day reject rate at or above 5%
  - `reject_drift` (medium) — 14-day reject rate more than 25% above the prior two weeks
  - `low_availability` (medium) — 30-day calendar availability below 90%
  - `mass_imbalance` (medium) — intake exceeds output by more than 10% over 30 days
  - `no_recent_batches` (low) — drift detection is blind
  - `insufficient_verified` (low) — fewer than eight verified batches

### 5. Period compliance export — from Recyda, Envizi, and فراشتاب

Every compliance tool ends in a file someone can attach to a report.

- `GET /api/export?format=json|csv&start=&end=`
- Summary: factory, period, batch counts, produced/rejected/good kg, reject %.
- CSV cells that begin with `=`, `+`, `-`, `@`, tab or CR are prefixed with `'` to prevent
  spreadsheet formula injection — covered by a test that registers a factory named `=SUM(A1)`.
- Labeled a self-reported summary, not an audited statement.

## Still deliberately not adopted

- **Live OEE** — Granovo lacks planned production hours and per-batch energy submetering, so it
  reports availability and energy intensity separately instead of claiming OEE.
- **Conveyor camera analytics (Greyparrot, Recycleye)** — needs installed hardware.
- **Certified carbon accounting (ISO 14067)** — requires verified factors and an accredited process.
