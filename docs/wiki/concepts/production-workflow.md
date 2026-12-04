# Production Workflow

> MVP ثبت داده، داشبورد اپراتور و پایش نرخ رد برای کارخانه‌های مستقل.

## قرارداد داده و جریان

- هر ثبت‌نام کارخانه‌ی مستقل می‌سازد؛ عضویت تیمی/نقش مدیر هنوز وجود ندارد. نشست ۱۲ساعته، رمز scrypt، کوکی Secure/HttpOnly و CSRF در نوشتن اجباری‌اند. تمام queryهای عملیاتی با factory_id حساب محدود می‌شوند.
- دستگاه: نام، سازنده، مدل، machine_type در extruder/pelletizer/washer و حدود دما، سرعت و فشار که کاربر از مشخصات تأییدشده وارد می‌کند.
- بچ: code یکتا در کارخانه، produced_on، phase=baseline/pilot، machine_id/operator_id، polymer=PE/PP/PET/PS/PVC/ABS، purity_pct، moisture_pct، temperature_c، screw_rpm، pressure_bar، total_kg و rejected_kg.
- تاریخ آینده، مقادیر غیرمتناهی، rejected_kg بیشتر از کل و تنظیمات خارج از حدود دستگاه رد می‌شوند. تأیید کیفیت جداگانه با quality_verified_by/at ثبت می‌شود؛ ورود CSV خودکار تأیید نمی‌شود.
- CSV: UTF-8، هدر دقیق مطابق Batch، حداکثر ۵۰۰ ردیف/۱MB؛ تراکنش همه یا هیچ. قالب از داشبورد دریافت می‌شود.
- KPI: sum(rejected_kg)/sum(total_kg)*100، جدا برای خط مبنا/پایلوت. آرایه‌ی daily همین محاسبه‌ی وزن‌دار را به تفکیک تاریخ و مرحله به UI جدول روند می‌دهد. بدون داده مقدار null است، نه صفر. هدف واقعاً کمتر از ۵٪ و کاهش به واحد درصد است. start/end/machine_id روی KPI و تاریخچه یکسان‌اند؛ KPI کل نتایج را حساب می‌کند، نه فقط ۲۰۰ ردیف تاریخچه.
- داشبورد فارسی `/dashboard/`: ثبت حساب/دستگاه/بچ، ورود CSV، تأیید دستی کیفیت، فیلتر عملکرد و [[entities/extruder-parameter-predictor]] با تأیید اپراتور. `/api/feedback` وضعیت داده‌ی verified/pending و مدل‌ران‌ها را برای audit/retraining نشان می‌دهد. هیچ داده‌ی demo seed نمی‌شود.

## ذخیره‌سازی و استقرار

SQLAlchemy schema برای PostgreSQL+psycopg و SQLite توسعه. `python -m backend.db` فقط schema اولیه را idempotent می‌سازد؛ تغییرات آینده به migration نیاز دارند. `DATABASE_URL` در تنظیمات استقرار نگه‌داری می‌شود، نه گیت. `python -m backend` برنامه‌ی API و static را هم‌مبدأ سرو می‌کند. production به HTTPS، Host حفظ‌شده و forwarding scheme از loopback مورد اعتماد نیاز دارد. `--allow-http` فقط توسعه‌ی ایزوله است.

فایل SQLite و دیتابیس‌های تست از گیت مستثنا هستند. `tests/run_postgres.py` یک cluster موقت socket-only با دسترسی مالک می‌سازد، تست‌ها را روی PostgreSQL 17 واقعی و SQLite اجرا و dump/restore داده‌ی آزمایشی را با شمارش بچ‌ها بررسی می‌کند؛ در پایان cluster متوقف و حذف می‌شود. `/ready` اتصال و تمام جدول‌های schema را چک می‌کند و در نقص دیتابیس بدون افشای جزئیات ۵۰۳ می‌دهد؛ `/health` فقط liveness است. مرورگر، استقرار و فرایند دائمی ایجاد نشده‌اند.

### بسته‌بندی Docker

`Dockerfile` دو مرحله‌ای با کاربر غیرroot، `HEALTHCHECK` روی `/health` و `ENTRYPOINT` (`docker/entrypoint.sh`) که schema را با retry می‌سازد. `docker-compose.yml` سرویس‌های `app` و `db` (PostgreSQL 17) را با healthcheck و volume پایدار بالا می‌آورد؛ پورت فقط روی loopback منتشر می‌شود و کانتینر app با `read_only`، `cap_drop: ALL` و `no-new-privileges` اجرا می‌شود. `requirements.txt` فقط runtime است و `requirements-dev.txt` ابزار تست را دارد. متغیرهای `GRANOVO_HOST/PORT/ALLOW_HTTP/FORWARDED_ALLOW_IPS` در `backend/__main__.py` خوانده می‌شوند. `tests/test_packaging.py` سازگاری این فایل‌ها را بدون Docker بررسی می‌کند؛ build واقعی ایمیج در این محیط اجرا نشده و باید روی سرور/CI انجام شود.

## محدودیت‌ها

این MVP جایگزین مصاحبه/پایلوت واقعی، آزمایش کیفیت، مدل صنعتی یا کنترل PLC نیست. ترکیب چندجزئی، تصویر/طیف، نقش‌های تیمی، بازیابی رمز و limiter مشترک هنوز وجود ندارند. قبل از production، اتصال سرور پروژه، HTTPS، پشتیبان‌گیری واقعی، بازبینی امنیت و تست بصری لازم‌اند. #14 با روند کیفیت پیش رفته ولی بخش انرژی/فروش آن انجام نشده است. جزئیات مسیرها، CSV، راه‌اندازی و موانع هر issue در `outputs/granovo-technical-foundation.md` است.

## منابع کد

- `backend/db.py:38` — schema بچ‌ها؛ `backend/db.py:62` — پیشنهادها
- `backend/app.py:36` — app factory و کنترل‌های امنیتی؛ `backend/app.py:74` — احراز هویت/CSRF
- `backend/app.py:166` — حدود دستگاه؛ `backend/app.py:213` — CSV اتمیک؛ `backend/app.py:245` — KPI وزن‌دار
- `backend/schemas.py:45` — قرارداد ورودی بچ
- `landing/dashboard/dashboard.js:104` — کارت KPI/روند روزانه؛ `landing/dashboard/dashboard.js:172` — ورود به workspace
- `backend/app.py:309` — readiness اتصال و schema؛ `tests/run_postgres.py:1` — cluster ایزوله و بازیابی backup
- `tests/test_workflow.py:1` و `tests/dashboard.test.cjs:1` — آزمون‌های backend و UI بدون مرورگر
- `Dockerfile:1`، `docker-compose.yml:1`، `docker/entrypoint.sh:1` — بسته‌بندی و راه‌اندازی کانتینر
- `tests/test_packaging.py:1` — بررسی سازگاری Docker/compose/requirements

## گردش‌کار پایلوت کارخانه

- `/api/traceability`: تخصیص چند محموله به یک بچ و تقسیم یک محموله میان چند بچ؛ ردیابی دوطرفه با شناسه‌ی ورودی یا بچ. تاریخ دریافت بعد از تولید رد می‌شود. مجموع تخصیص از وزن محموله بیشتر نمی‌شود. CSV با هدر `intake_id,batch_id,mass_kg` حداکثر ۵۰۰ ردیف است و خطا کل فایل را برمی‌گرداند.
- `/api/quality/specs` و `/api/batches/{id}/reviews`: گرید نسخه‌دار و غیرقابل‌ویرایش؛ حد رطوبت و شاخص جریان مذاب با دما/بار آزمون مشخص، تصمیم توقف یا آزادسازی و تاریخچه. برای پلیمر دارای گرید، صدور گذرنامه به بازبینی موفق نیاز دارد؛ یادداشت داخلی در گذرنامه نمی‌آید. گذرنامه‌های قبلی دست‌نخورده‌اند. آزادسازی نهایی است و نقش مستقل بازبین هنوز تعریف نشده است.
- `/api/shifts`: زمان برنامه‌ریزی‌شده و واقعی، علت توقف، نرخ ایده‌آل و بچ‌های یکتای همان دستگاه و روز. OEE فقط با تأیید کامل بودن خروجی، بچ‌های تأییدشده و نرخ سازگار منتشر می‌شود. شیفت از اطلاعات دستی ساخته می‌شود، نه پایش زنده.
- `/api/alerts?machine_id=` و `/api/alert-cases`: تخصیص مسئول به هشدار فعال کارخانه یا دستگاه، ثبت اقدام و بستن پرونده. بسته بودن پرونده به‌معنی رفع هشدار نیست؛ وضعیت فعلی فعال/رفع‌شده/نامعلوم جداگانه محاسبه می‌شود.
- `backend/db.py` جدول‌های جدید و افزایشی دارد؛ قبل از سرو نسخه‌ی جدید روی نصب موجود `python -m backend.db` را اجرا کنید. `backend/pilot.py` APIها و `landing/dashboard/pilot.js` رابط پایلوت را پیاده می‌کنند. [[entities/feedback-loop]] جریان ارزیابی حالت سایه را توضیح می‌دهد.
