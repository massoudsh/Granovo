"use strict";

const pilotPanel = $("pilot-panel");
const pilotContent = $("pilot-content");
const pilotPolymers = ["PE", "PP", "PET", "PS", "PVC", "ABS"].map((p) => [p, p]);
const pilotAlertNames = { above_target: "رد بالاتر از هدف", reject_drift: "افزایش نرخ رد", low_availability: "دسترس‌پذیری پایین", mass_imbalance: "عدم توازن جرم", no_recent_batches: "بدون تولید اخیر", insufficient_verified: "داده‌ی تأییدشده ناکافی" };
const pilotPct = (value) => value == null ? "—" : `${format.format(value)}٪`;

function resetPilot() {
  pilotPanel.open = false;
  pilotContent.replaceChildren();
}

function pilotForm(parent, title, button, fields, task) {
  const form = element("form", undefined, "fields");
  form.append(element("h3", title));
  for (const [name, caption, type, choices, optional = false] of fields) {
    const label = element("label", caption);
    const input = element(choices ? "select" : "input");
    input.name = name;
    if (choices) {
      if (type !== "multi") {
        const placeholder = element("option", optional ? "همه / بدون انتخاب" : "انتخاب کنید");
        placeholder.value = "";
        input.append(placeholder);
      } else input.multiple = true;
      for (const [value, text] of choices) {
        const option = element("option", text);
        option.value = value;
        input.append(option);
      }
    } else {
      input.type = type;
      if (type === "number") input.step = "any";
      if (type === "date") input.value = localDate;
      if (type === "file") input.accept = ".csv,text/csv";
    }
    input.required = !optional;
    label.append(input);
    form.append(label);
  }
  const submit = element("button", button, "btn btn-primary");
  submit.type = "submit";
  const output = element("ul");
  output.setAttribute("aria-live", "polite");
  form.append(submit, output);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    const values = new FormData(form);
    const data = Object.fromEntries(fields.map(([name, , type]) => [name, type === "multi" ? values.getAll(name) :
      type === "number" ? (values.get(name) === "" ? null : Number(values.get(name))) : values.get(name)]));
    try {
      const lines = await task(data);
      output.replaceChildren(...lines.map((text) => element("li", text)));
    } catch (error) {
      output.replaceChildren(element("li", error.message));
    } finally { submit.disabled = false; }
  });
  parent.append(form);
}

async function renderPilot() {
  const body = element("div");
  pilotContent.replaceChildren(body);
  const message = element("p", "در حال بارگیری…");
  body.append(message);
  try {
    const [production, intake, specs, cases] = await Promise.all([api("batches"), api("intake"), api("quality/specs"), api("alert-cases")]);
    if (!pilotContent.contains(body)) return;
    message.textContent = "برای دریافت فهرست به‌روز پس از ثبت داده، این بخش را ببندید و دوباره باز کنید.";
    const batches = production.items.map((row) => [row.id, `${row.code} · ${row.polymer} · ${row.produced_on}`]);
    const lots = intake.items.map((row) => [row.id, `${row.supplier || "بدون نام"} · ${row.received_on} · ${row.mass_kg} kg · ${row.id}`]);
    const machines = state.machines.map((row) => [row.id, row.name]);
    const grades = specs.map((row) => [row.id, `${row.polymer} · ${row.grade} · v${row.revision} · ${row.limits.test_temperature_c} °C / ${row.limits.test_load_kg} kg`]);
    const caseLabels = cases.filter((row) => !row.resolved_at).map((row) => [row.id, `${pilotAlertNames[row.code]} · ${row.owner}`]);
    const batch = ["batch_id", "بچ", "select", batches];
    const lot = ["intake_id", "محموله ورودی", "select", lots];
    const machine = ["machine_id", "دستگاه", "select", machines];
    const polymer = ["polymer", "پلیمر", "select", pilotPolymers];
    const post = (path, data) => api(path, { method: "POST", data });
    const saved = ["ثبت شد."];
    const units = (values, labels) => Object.entries(values).map(([key, value]) => `${format.format(value)} ${labels[key]}`).join(" · ");
    const section = (title) => {
      const details = element("details", undefined, "panel");
      details.append(element("summary", title));
      body.append(details);
      return details;
    };
    const trace = section("۱. ردیابی مواد ورودی و بچ خروجی");
    pilotForm(trace, "ثبت مصرف محموله", "ثبت", [lot, batch, ["mass_kg", "مصرف (kg)", "number"]], async (data) => {
      await post("traceability", data);
      return saved;
    });
    const template = element("a", "دریافت الگوی CSV تخصیص");
    template.href = "traceability-template.csv";
    template.download = "granovo-traceability.csv";
    trace.append(template);
    pilotForm(trace, "ورود CSV تخصیص (شناسه محموله، شناسه بچ، جرم)", "وارد کردن", [["file", "فایل UTF-8", "file"]], async ({file}) => {
      if (file.size > 1048576) throw new Error(errors[413]);
      const result = await api("traceability/import", { method: "POST", csv: file });
      return [`${result.imported} تخصیص ثبت شد.`];
    });
    for (const field of [batch, lot]) {
      pilotForm(trace, `ردیابی بر اساس ${field[1]}`, "نمایش", [field], async (data) => {
        const {items} = await api(`traceability?${new URLSearchParams(data)}`);
        return items.length ? items.map((row) => `${row.code} · ${row.supplier || "بدون نام"} · ${row.received_on} · ${row.mass_kg} kg · ${row.intake_id}`) : ["تخصیصی یافت نشد."];
      });
    }
    const quality = section("۲. مشخصات گرید و آزادسازی کیفیت");
    pilotForm(quality, "ثبت نسخه‌ی مشخصات گرید", "ثبت", [polymer, ["grade", "نام گرید", "text"], ["revision", "نسخه", "number"],
      ["max_moisture_pct", "حداکثر رطوبت (%)", "number"], ["min_mfr", "حداقل شاخص جریان مذاب (g/10 min)", "number"],
      ["max_mfr", "حداکثر شاخص جریان مذاب (g/10 min)", "number"], ["test_temperature_c", "دمای آزمون (°C)", "number"],
      ["test_load_kg", "بار آزمون (kg)", "number"]], async (data) => { await post("quality/specs", data); return saved; });
    pilotForm(quality, "بازبینی بچ", "ثبت تصمیم", [batch, ["spec_id", "گرید و شرایط آزمون", "select", grades], ["moisture_pct", "رطوبت اندازه‌گیری‌شده (%)", "number"],
      ["mfr", "شاخص جریان مذاب (g/10 min)", "number"], ["decision", "تصمیم", "select", [["hold", "توقف"], ["release", "آزادسازی"]]],
      ["note", "یادداشت داخلی", "text", null, true]], async ({batch_id, ...data}) => {
      await post(`batches/${batch_id}/reviews`, data);
      await refreshMetrics();
      return saved;
    });
    pilotForm(quality, "تاریخچه بازبینی", "نمایش", [batch], async ({batch_id}) => {
      const rows = await api(`batches/${batch_id}/reviews`);
      return rows.length ? rows.map(({report}) => `${report.grade} v${report.revision} · ${report.status === "release" ? "آزادشده" : "متوقف"} · ${report.moisture_pct}٪ · ${report.mfr_g_per_10_min} g/10 min · ${report.note || "—"}`) : ["بازبینی ثبت نشده است."];
    });
    const shift = section("۳. عملکرد شیفت");
    const shiftLine = (row) => `${row.worked_on} · ${machineName(row.machine_id)} · ${row.name}: دسترس‌پذیری ${pilotPct(row.availability_pct)}، عملکرد ${pilotPct(row.performance_pct)}، کیفیت ${pilotPct(row.quality_pct)}، OEE ${pilotPct(row.oee_pct)} · ${row.lost_minutes} دقیقه توقف · ${row.downtime_reason || "—"}${row.oee_note ? ` · ${row.oee_note}` : ""}`;
    pilotForm(shift, "ثبت شیفت و بچ‌های همان روز و دستگاه", "ثبت", [machine, ["worked_on", "روز شیفت", "date"], ["name", "نام شیفت", "text"],
      ["planned_minutes", "زمان برنامه‌ریزی‌شده (دقیقه)", "number"], ["run_minutes", "زمان واقعی کار (دقیقه)", "number"],
      ["ideal_kg_per_hour", "نرخ ایده‌آل (kg/h)", "number", null, true], ["downtime_reason", "علت توقف", "text", null, true],
      ["batch_ids", "بچ‌ها (امکان انتخاب چند مورد)", "multi", batches, true],
      ["output_complete", "آیا همه‌ی خروجی شیفت ثبت شده؟", "select", [["yes", "بله"], ["no", "خیر"]]]],
      async (data) => [shiftLine(await post("shifts", {...data, output_complete: data.output_complete === "yes"}))]);
    pilotForm(shift, "نتایج شیفت‌ها", "نمایش", [], async () => {
      const rows = await api("shifts");
      return rows.length ? rows.map(shiftLine) : ["شیفتی ثبت نشده است."];
    });
    const alerts = section("۴. پیگیری و رفع هشدار");
    const scope = ["machine_id", "دستگاه (خالی = کارخانه)", "select", machines, true];
    pilotForm(alerts, "هشدارهای فعال در محدوده", "نمایش", [scope], async ({machine_id}) => {
      const {alerts} = await api(machine_id ? `alerts?${new URLSearchParams({machine_id})}` : "alerts");
      return alerts.length ? alerts.map((row) => `${pilotAlertNames[row.code]}${row.metric == null ? "" : ` · ${row.metric}`}`) : ["هشداری فعال نیست."];
    });
    pilotForm(alerts, "ثبت پیگیری یک هشدار فعال", "ارجاع", [scope, ["code", "نوع هشدار", "select", Object.entries(pilotAlertNames)],
      ["owner", "مسئول پیگیری", "text"]], async (data) => { await post("alert-cases", {...data, machine_id: data.machine_id || null}); return saved; });
    pilotForm(alerts, "ثبت اقدام اصلاحی", "بستن پیگیری", [["id", "پرونده باز", "select", caseLabels], ["action", "شرح اقدام", "text"]],
      async ({id, action}) => { await post(`alert-cases/${id}/resolve`, {action}); return saved; });
    pilotForm(alerts, "وضعیت پرونده‌ها و شرایط فعلی", "نمایش", [], async () => {
      const rows = await api("alert-cases");
      return rows.length ? rows.map((row) => `${pilotAlertNames[row.code]} · ${row.machine_id ? machineName(row.machine_id) : "کارخانه"} · ${row.owner} · ${row.resolved_at ? "بسته" : "باز"} · ${ {active: "هنوز فعال", clear: "دیگر مشاهده نمی‌شود", unknown: "داده کافی نیست"}[row.condition]} · ${row.action || "—"}`) : ["پرونده‌ای ثبت نشده است."];
    });
    const shadow = section("۵. ارزیابی پیشنهاد در حالت سایه (بدون کنترل دستگاه)");
    pilotForm(shadow, "ثبت برآورد پیش از تولید", "ثبت برآورد", [machine, polymer, ["purity_pct", "خلوص (%)", "number"], ["moisture_pct", "رطوبت ورودی (%)", "number"]],
      async (data) => { const row = await post("shadow", data); return [`شناسه‌ی برآورد: ${row.id}`]; });
    pilotForm(shadow, "پیوند بچ پایلوت تأییدشده از روز بعد", "ثبت نتیجه", [["id", "شناسه‌ی برآورد", "text"], batch],
      async ({id, batch_id}) => { await post(`shadow/${encodeURIComponent(id)}/outcome`, {batch_id}); return saved; });
    pilotForm(shadow, "مقایسه با خط مبنا", "نمایش", [machine, polymer], async (data) => {
      const report = await api(`shadow?${new URLSearchParams(data)}`);
      return [`خط مبنا: ${report.baseline.count} بچ، رد ${pilotPct(report.baseline.reject_pct)} | حالت سایه: ${report.shadow.count} بچ، رد ${pilotPct(report.shadow.reject_pct)}. این مقایسه اثبات اثربخشی نیست.`,
        ...report.estimates.map((row) => `${row.shadow_on} · ${row.id} · خطای تاریخی: ${units(row.holdout_mae, report.setting_units)}${row.outcome ? ` · ${row.outcome.code} · رد ${pilotPct(row.outcome.reject_pct)} · برآورد: ${units(row.estimated_settings, report.setting_units)} · تنظیمات واقعی: ${units(row.outcome.actual_settings, report.setting_units)} · اختلاف: ${units(row.outcome.absolute_setting_difference, report.setting_units)}` : " · بدون نتیجه"}`)];
    });
  } catch (error) { message.textContent = error.message; }
}

pilotPanel.addEventListener("toggle", () => { if (pilotPanel.open) renderPilot(); });
