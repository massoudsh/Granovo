# Competitive Parity Features

> پنج قابلیت اقتباس‌شده از رقبای بین‌المللی و ایرانی، و مرزهای صادقانه‌ی هرکدام.

## منشأ

تحلیل کامل در `outputs/granovo-competitor-analysis.md`. رقبا: EREMA PredictOn، TOMRA/PolyPerception،
Cirplus، Recyda، EverestLabs Navigator؛ و در ایران Bazmand، GAIN، Pakdoon، پلتفرم دانشگاه شریف،
Iran Recycling System.

## قابلیت‌ها

1. **نگهداشت پیشگیرانه** — `downtime_events` (`downtime`/`maintenance`/`quality_drift`) و
   `/api/availability` با بازه‌ی ۱–۳۶۵ روز. دسترس‌پذیری = (پنجره − توقف) / پنجره؛ MTBF = پنجره‌ی
   سالم / تعداد رویداد. **OEE نیست**: ساعت تولید برنامه‌ریزی‌شده و کیفیت خروجی مدل نمی‌شود.
2. **کتاب قیمت و هزینه‌ی ضایعات** — `polymer_prices` یکتا per (factory, polymer)؛
   `/api/value-report` = mass × price. **ارزها هرگز جمع نمی‌شوند** و گزارش per-currency است.
   مبنای فاکتور یا نرخ بازار نیست.
3. **گذرنامه‌ی کیفیت** — `passports` با `snapshot` و `content_hash` (SHA-256). صدور فقط برای بچ
   `quality_verified` و idempotent per batch. صفحه‌ی عمومی `/public/passports/{token}` بدون نشست،
   هش را دوباره حساب می‌کند و در صورت تغییر `status: tampered` می‌دهد. فقط code/date/polymer/
   purity/moisture/mass/verified منتشر می‌شود — بدون factory_id، operator_id یا ایمیل.
   **گواهی قانونی، آزمایشگاهی یا محتوای بازیافتی نیست.**
4. **امتیاز آمادگی راه‌اندازی** — `/api/readiness` با هفت آیتم (دستگاه، بچ، baseline، ۸ بچ تأییدشده،
   کتاب قیمت، توقف، گذرنامه). فقط کامل‌بودن داده را می‌سنجد، نه کیفیت محصول یا موفقیت پایلوت.
5. **اطمینان پیشنهاد** — `predict()` افزون بر settings، `confidence` (high/medium/low) و
   `expected_range` (min/max تنظیمات سه همسایه‌ی نزدیک) برمی‌گرداند؛ gate داده و تأیید اپراتور
   بدون تغییر باقی است و هیچ کنترل ماشینی اضافه نشده.

## دور دوم — عملیات و پایداری

منشأ: Greyparrot (هشدار drift)، Recycleye (بازدهی)، Infor Plastics ERP (توازن مواد)،
IBM Envizi/ISO 14001 (انرژی و کربن)، TYC ISO 14067؛ و در ایران فراشتاب کیان آریا (خروجی گزارش)،
تپش، زیما، پلتفرم شهرداری مشهد، بازماند.

6. **توازن جرم** — `material_intake` + `/api/mass-balance`: ورودی، تولید، سالم، مردود، افت فرآیند،
   بازدهی. افت = ورودی − خروجی و **می‌تواند منفی باشد** (ثبت ناقص ورودی).
7. **شدت انرژی** — `energy_readings` یکتا per (factory, machine, day) + `/api/energy-report`:
   kWh/kg تولید و kWh/kg سالم. زیرسنجی هر بچ نیست و مصرف بی‌کاری را جدا نمی‌کند.
8. **تخمین کربن** — `factory_settings.carbon_factor_kg_per_kg` + `/api/carbon-report`:
   جرم سالم × ضریب کاربر. Granovo ضریب را تأیید نمی‌کند؛ اظهارنامه‌ی ISO 14067 نیست.
9. **هشدارهای drift** — `/api/alerts`: `above_target` (high)، `reject_drift` (medium، +۲۵٪ نسبت به
   دو هفته‌ی قبل)، `low_availability` (medium، زیر ۹۰٪)، `mass_imbalance` (medium، بیش از ۱۰٪)،
   `no_recent_batches` و `insufficient_verified` (low). مرتب‌شده بر اساس شدت.
10. **خروجی دوره** — `/api/export?format=json|csv`: خلاصه‌ی خوداظهاری؛ سلول‌هایی که با
    `= + - @ tab CR` شروع شوند با `'` خنثی می‌شوند (جلوگیری از فرمول اکسل).

**OEE عمداً ارائه نمی‌شود:** ساعت تولید برنامه‌ریزی‌شده و زیرسنجی انرژی هر بچ وجود ندارد.

## قراردادها و edge cases

- مسیرهای `PUT /api/prices` و `POST /api/downtime` مانند بقیه‌ی نوشتن‌ها CSRF و same-origin لازم دارند؛ تست‌ها این را پوشش می‌دهند.
- `minutes` بین ۱ و ۲۰۱۶۰ (دو هفته) و `started_on` نمی‌تواند در آینده باشد.
- توقف قدیمی‌تر از پنجره در دسترس‌پذیری حساب نمی‌شود و `mtbf_minutes` بدون رویداد `null` است.
- توقف بیشتر از پنجره در سقف پنجره بریده می‌شود تا دسترس‌پذیری منفی نشود.
- گذرنامه فقط پس از تأیید کیفیت صادر می‌شود؛ تغییر snapshot در DB باعث `tampered` می‌شود.
- `/public/` تنها مسیری است که `Access-Control-Allow-Origin: *` می‌گیرد.

## منابع کد

- `backend/db.py` — جدول‌های `downtime_events`، `polymer_prices`، `passports`
- `backend/app.py` — `/api/downtime`، `/api/availability`، `/api/prices`، `/api/value-report`،
  `/api/batches/{id}/passport`، `/api/passports`، `/public/passports/{token}`، `/api/readiness`
- `backend/predictor.py` — `confidence` و `expected_range`
- `landing/dashboard/dashboard.js` — `renderReadiness`، `renderValue`، `renderAvailability`، `renderPassports`
- `tests/test_workflow.py` — تست‌های downtime/prices/passport/readiness
- `tests/dashboard.test.cjs` — تست‌های رندر UI

## دور سوم: گردش‌کار کارخانه

پنج بهبود بین‌المللی در [[concepts/production-workflow]] و [[entities/feedback-loop]] مستند شده‌اند: ردیابی محموله تا بچ، آزادسازی کیفیت بر اساس گرید، عملکرد شیفت و OEE مشروط، پرونده‌ی اقدام اصلاحی هشدار، و اعتبارسنجی توصیفی توصیه‌ها در حالت سایه. این قابلیت‌ها بدون اتصال به PLC یا صدور گواهی مستقل کار می‌کنند.
