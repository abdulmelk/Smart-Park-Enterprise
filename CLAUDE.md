# CLAUDE.md — سياق المشروع لمن يستأنف العمل

مشروع **SmartPark Enterprise** (Django، SQLite، Bootstrap RTL). ابدأ بقراءة `PROJECT_STATE.md` ثم `HANDOFF_LOG.md`.

## قواعد لا تُكسر
- منطق الأعمال في `services.py` فقط؛ الـ views رقيقة؛ لا منطق تسعير في القوالب/JS.
- المبالغ `Decimal` فقط، ولا حذف للسجلات المالية (`NoDeleteModel`).
- العمليات الحساسة داخل `transaction.atomic`، والتحقق في الخادم دائمًا.
- أي صلاحية جديدة: أضفها إلى `AuditLog.Meta.permissions` ثم `apps/core/roles.py`، وطبّق `permission_required` في الـ view.
- كل تعديل مالي/تشغيلي يمرّ بـ `audit(...)`.
- Migrations تُرفع إلى Git؛ `db.sqlite3` و`.env` لا.

- نص واجهة جديد: اكتبه بالعربية داخل `_()` (بايثون) أو `{% trans %}` (قوالب) وأضف ترجمته إلى `locale/en/LC_MESSAGES/django.po` ثم `python tools/compile_messages.py`. اختبار `tests_i18n` يفشل إن بقي عربي في الواجهة الإنجليزية.
- المبالغ تُعرض دائمًا عبر `ui.money()` / فلتر `|money` (الليرة + الدولار). لا تعرض رقمًا ماليًا خامًا.
- لا تستخدم `_` كاسم متغير مؤقت في ملفات تستورد `_` للترجمة.

## أوامر
`python manage.py test apps` · `python manage.py seed_demo` · `python manage.py setup_roles` · `python manage.py runserver`

## خريطة سريعة
`apps/core/views.py` (ListPage/FormPage العامة) · `apps/pricing/services.py` (التسعير) · `apps/parksessions/services.py` (الدخول/الخروج) · `apps/payments/services.py` (الدفع الذري) · `apps/reservations/services.py` · `apps/core/testing.py` (مصانع الاختبارات).

## قواعد المرحلة 6
- حساب الرسوم وتفصيلها: `pricing.services.compute_breakdown` فقط.
- لا تدمج HTML بـ `+`: استعمل `core.ui.join_html`/`format_html`. اختبار تسرب HTML يحمي من ذلك.
- السجلات المالية/التدقيق: ورّث `ImmutableModel` (أو استعمل `ImmutableQuerySet`) ولا تضف مسار حذف أو تعديل جماعي.
- أي عملية كتابة جديدة: أضفها إلى مصفوفات `tests_security.py` (أدوار، CSRF، تدقيق).
- التحويل من حجز إلى جلسة يمر دائمًا عبر `register_entry(reservation=...)`.
