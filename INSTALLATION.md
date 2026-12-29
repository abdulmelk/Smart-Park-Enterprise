# دليل التثبيت

**للمستخدم غير التقني:** بعد تثبيت Python، انقر مرتين على `start_windows.bat` (ويندوز) أو شغّل `start_mac_linux.sh` (ماك/لينكس).

**المتطلبات:** Python 3.12+ (تم التحقق على Python 3.12.10) و pip، وDjango 6.1.x (يُثبَّت تلقائيًا من requirements.txt). لا حاجة إلى Node أو الإنترنت وقت التشغيل.

1. `python3 -m venv venv` ثم التفعيل (`source venv/bin/activate` أو `venv\Scripts\activate`).
2. `pip install -r requirements.txt`
3. (اختياري) انسخ `.env.example` إلى `.env`. بدونه يعمل الوضع التطويري.
4. `python manage.py migrate` — ينشئ `db.sqlite3` ومجموعات الأدوار تلقائيًا.
5. `python manage.py seed_demo` — بيانات العرض والحسابات.

**التحقق من التثبيت:**

```bash
python manage.py check
python manage.py test apps
```

النتائج المتوقعة:
- `System check identified no issues.`
- جميع الاختبارات ناجحة.

6. `python manage.py runserver`

| المتغير | الافتراضي | الوصف |
|---|---|---|
| `DJANGO_SECRET_KEY` | مفتاح تطوير غير آمن | يُرفض الإقلاع في الإنتاج (`DEBUG=0`) ما لم يُستبدل |
| `DJANGO_DEBUG` | `1` | التطوير فقط؛ اضبط `0` في الإنتاج |
| `DJANGO_ALLOWED_HOSTS` | localhost | قائمة مفصولة بفواصل |
| `DJANGO_SECURE_SSL_REDIRECT` | `0` | ‏UI 5.1: فعّله مع وسيط HTTPS يمرّر `X-Forwarded-Proto`؛ يضبط `SECURE_PROXY_SSL_HEADER` معه تلقائيًا لتفادي حلقة التحويل |
| `DJANGO_HSTS_SECONDS` | `0` | ‏UI 5.1: ‏>0 يرسل Strict-Transport-Security (مثلًا 31536000) |
| `DJANGO_HSTS_SUBDOMAINS` / `DJANGO_HSTS_PRELOAD` | `0` | فقط عند جاهزية كل النطاقات الفرعية للـ HTTPS |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | فارغ | ‏UI 5.1: أصول (مع المخطط) مسموح لها بنماذج POST عابرة للنطاق |
| `DJANGO_ADMINS` | فارغ | ‏UI 5.2: ‏`Name <email>, …` يستقبل بريد أخطاء 500 (يتطلب SMTP) |
| `DJANGO_EMAIL_*` | Console | ‏UI 5.2: backend وSMTP؛ الإنتاج يستخدم smtp مع TLS |
| `DJANGO_LOG_LEVEL` | INFO | ‏UI 5.2: مفصّلية السجل (‏`logs/smartpark.log` دوّار 5MB×5) |
| `DJANGO_CACHE_LOCATION` | `.cache/` داخل المشروع | ‏UI 5.3: مجلد الكاش المشترك بين عمليات Gunicorn (‏FileBasedCache بلا خدمات خارجية — افتراضي التطوير) |
| `DJANGO_REDIS_URL` | فارغ | ‏UI 5.3: ‏`redis://…` يفعّل django-redis (‏RedisCache مع KEY_PREFIX) — الموصى به للإنتاج؛ ‏`manage.py check` يرفض الإقلاع ما لم يستجب الخادم (‏smartpark.E001) |
| `DJANGO_CACHE_BACKEND` | FileBasedCache | ‏UI 5.3: مسار backend بديل للحالات الخاصة (‏Redis عبر `DJANGO_REDIS_URL`) |
| `DJANGO_LOG_FILE` | `1` | ‏UI 5.3: `0` يوقف ملف السجل ويكتفي بـ stdout/stderr — الموصى به مع عمال Gunicorn متعددين |

**تشغيل الإنتاج (Linux):** ‏`pip install gunicorn` (بانتظار موافقة لإضافته إلى requirements)، ثم `DJANGO_DEBUG=0 DJANGO_LOG_FILE=0 gunicorn -c deploy/gunicorn.conf.py config.wsgi:application` خلف nginx. ويندوز يبقى على `runserver` للتطوير.
| `SMARTPARK_TIME_ZONE` | Asia/Damascus | منطقة الحسابات اليومية |

**قبل النشر:** ‏`DJANGO_DEBUG=0` + مفتاح سري قوي + `ALLOWED_HOSTS` بدقة + HTTPS (وسيط يفرض المخطط أو `DJANGO_SECURE_SSL_REDIRECT=1`) + **عدم** تشغيل `seed_demo` في الإنتاج (يُرفض تلقائيًا مع `DEBUG=0` ويتطلب `--force` صريحًا) + مراجعة `KNOWN_ISSUES.md`.

**قاعدة بيانات جديدة:** احذف `db.sqlite3` ثم `migrate` و`seed_demo`. `python manage.py setup_roles` يعيد ضبط صلاحيات الأدوار.
**مسار القاعدة:** `<المشروع>/db.sqlite3` (خارج Git).

**العملات:** الليرة السورية (أساسية) والدولار الأمريكي. سعر الصرف يُدخل يدويًا من صفحة «أسعار الصرف» (البيانات التجريبية تضع سعرًا تجريبيًا 13,000 فقط).
**اللغة:** عربي/English من زر التبديل أعلى الصفحة (الافتراضي عربي).
**تعديل الترجمة (للمطورين):** حرّر `locale/en/LC_MESSAGES/django.po` ثم `pip install polib` و`python tools/compile_messages.py` (ملف `.mo` المترجم موجود جاهزًا، ولا حاجة لأدوات gettext).

## النسخ الاحتياطي والاستعادة (UI 5.4)

الأداة `tools/db_backup.py` تستخدم إعداد قاعدة Django الحالية تلقائياً:

```bash
# إنشاء نسخة احتياطية والتحقق منها
python tools/db_backup.py backup

# استعادة SQLite إلى ملف اختبار منفصل (لا يستبدل ملفاً موجوداً)
python tools/db_backup.py restore --backup backups/<backup-file>.sqlite3 --target /safe/test/restore.sqlite3

# PostgreSQL: أنشئ قاعدة فارغة مسبقاً، ثم استعد إليها بعد تأكيد الاسم حرفياً
python tools/db_backup.py restore --backup backups/<backup-file>.dump --target-db smartpark_restore_test --confirm-target smartpark_restore_test
```

- المسار الافتراضي `backups/` ويمكن تغييره عبر `SMARTPARK_BACKUP_DIR`؛ يوصى أن يكون خارج مجلد التطبيق وعلى قرص/خادم نسخ احتياطي مستقل، مع صلاحيات وصول مقيدة.
- `SMARTPARK_BACKUP_RETENTION_DAYS` يحدد مدة الاحتفاظ بالأيام (الافتراضي 30). لا تحذف الأداة إلا الملفات المطابقة لنمط نسخ SmartPark المعروف، وتحذف ملف checksum الموافق معها.
- SQLite يُنسخ عبر واجهة `sqlite3.Connection.backup()` للحصول على لقطة متسقة حتى مع قاعدة تعمل، ثم ينفذ `PRAGMA integrity_check`.
- PostgreSQL يتطلب توفر `pg_dump` و`pg_restore` على PATH. النسخة بصيغة custom، ويُتحقق من بنية الأرشيف. كلمة المرور تمرر عبر متغير بيئة العملية `PGPASSWORD` ولا تضاف إلى سطر الأوامر أو السجل.
- لكل نسخة ملف manifest يتضمن SHA-256 والحجم والمحرك ووقت UTC؛ تحقق الاستعادة من checksum قبل البدء.
- استعادة SQLite تتطلب مسار هدف صريحاً، وترفض استبدال ملف موجود إلا مع `--overwrite`. لا تستخدم هذا الخيار على قاعدة الإنتاج.
- استعادة PostgreSQL تتطلب قاعدة هدف فارغة أنشأها المسؤول مسبقاً وتأكيد اسمها مرتين. الأداة لا تنفذ DROP ولا `--clean` ولا تنشئ قاعدة تلقائياً. لا تستعد فوق قاعدة الإنتاج.
- النسخ تحتوي بيانات عملاء وفواتير؛ احمِ المجلد بصلاحيات نظام الملفات، والتشفير أثناء النقل والتخزين، ولا ترفع النسخ إلى Git أو تشاركها.

### الجدولة والمراقبة

على Linux، جدْول `python /path/to/project/tools/db_backup.py backup` يومياً عبر cron أو systemd timer، تحت مستخدم خدمة مخصص. وجّه stdout/stderr إلى سجل النظام وراقب رمز الخروج غير الصفري، ووجود أحدث نسخة وملف manifest، وحجم النسخة. أرسل تنبيهاً عند الفشل أو غياب نسخة أحدث من 24–26 ساعة. على Windows استخدم Task Scheduler بنفس الأمر داخل بيئة Python الافتراضية، مع تفعيل سجل المهمة والتنبيه عند Last Run Result غير صفري. اختبر الاستعادة دورياً على قاعدة منفصلة؛ نجاح النسخ وحده لا يثبت قابلية الاستعادة.

اختبار أداة النسخ المعزول (لا يستخدم قاعدة المشروع): `python -m unittest tools.test_db_backup`.


### Local demo defaults

- Default timezone: `Asia/Damascus` (override with `SMARTPARK_TIME_ZONE`).
- Demo parking locations: Aleppo and Damascus, Syria.
- The accounting base currency is the Syrian pound (SYP); amounts are displayed in SYP with a USD equivalent when an exchange rate is configured. No third currency is used.
- The exchange rate inserted by `seed_demo` is illustrative only; update it from the Exchange Rates page before any real-world demonstration involving monetary accuracy.
