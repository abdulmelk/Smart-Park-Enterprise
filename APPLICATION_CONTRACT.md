# عقد التطبيق (المسارات والصلاحيات)

لا توجد REST API في هذه النسخة (الواجهة قوالب Django). كل المسارات تتطلب تسجيل الدخول؛ التعديلات POST بحماية CSRF.

| المسار | الاسم | الصلاحية |
|---|---|---|
| `/` | dashboard | أي مستخدم مسجل |
| `/login/` `/logout/` (POST) | login/logout | عام |
| `/parking/facilities|levels|zones/` (+`new/`, `<id>/edit/`) | *_list/create/edit | manage_parking |
| `/parking/spaces/` | space_list | view_spaces (التعديل manage_parking) |
| `/customers/` `/customers/vehicles/` | customer_list, vehicle_list | view_customers (التعديل manage_customers) |
| `/pricing/` | pricing_* | manage_pricing |
| `/sessions/` `/sessions/history/` `/sessions/<id>/` | sessions_active, sessions_history, session_detail | view_sessions |
| `/sessions/entry/` | session_entry | register_entry |
| `/sessions/<id>/exit/` | session_exit | register_exit |
| `/payments/` | payment_list | process_payment |
| `/payments/pay/<id>/` | session_pay | process_payment |
| `/payments/invoices/` `/<id>/` | invoice_list, invoice_detail | view_invoices |
| `/reservations/` (+`new/`, `<id>/cancel/` POST) | reservation_* | manage_reservations |
| `/reports/` `/reports/<slug>/?export=csv` | reports_index, report | view_reports |
| `/currency/` (GET عرض/تحويل، POST تحديث السعر) | currency | أي مسجل للعرض؛ `manage_exchange_rate` للتحديث |
| `/i18n/setlang/` (POST) | set_language | عام |
| `/audit/` | audit_log | view_audit |
| `/users/` | user_* | manage_users |

الصلاحيات معرّفة على `core.AuditLog` وتُربط بالأدوار في `apps/core/roles.py`.

## مسارات المرحلة 6
| المسار | الاسم | الصلاحية |
|---|---|---|
| `/?period=&facility=&date_from=&date_to=` | dashboard (فلاتر) | مسجل (الإيرادات لـ view_reports/process_payment) |
| `/parking/map/` | parking_map | view_spaces |
| `/parking/spaces/<id>/info/` (JSON) | space_info | view_spaces |
| `/sessions/entry/?plate=&facility=&space=` | session_entry (بحث ثم POST تأكيد) | register_entry |
| `/sessions/?q=&status=&facility=` | sessions_active | view_sessions |
| `/reservations/?phase=&facility=&date=&q=` | reservation_list | manage_reservations |
| `/reservations/<id>/edit/` | reservation_edit | manage_reservations |
| `/reservations/<id>/convert/` (POST) | reservation_convert | register_entry |
| `/reports/` (مجمّعة) و`/reports/<slug>/?…&export=csv` | reports_index / report | view_reports |
التقارير (slug): daily-revenue, weekly-revenue, monthly-revenue, revenue-range, occupancy, current-vehicles, sessions-summary, sessions, payments-summary, payments, reservations.

## بوابة العملاء (UI 3–4)
كل المسارات تحت `/portal/` وتتطلب حسابًا مسجلًا (الدخول/التسجيل عامان مع throttling). لا صلاحيات موظفين داخل البوابة؛ العزل يتم عبر `customer_of(request.user)` (سجل العميل المرتبط بالحساب)، والملكية تُفرض داخل استعلامات البحث نفسها (IDOR ← 404).

| المسار | الاسم | ملاحظات |
|---|---|---|
| `/portal/` | portal_home | الملف + سياراتي (قراءة) |
| `/portal/register/` | portal_register | POST فقط فعليًا؛ 5 محاولات/10د لكل IP؛ إنشاء حساب+عميل+سيارة وتسجيل فوري |
| `/portal/login/` `/portal/logout/` (POST) | portal_login / portal_logout | الدخول: 5 فاشلة/10د لكل IP+مستخدم؛ `next` النسبي فقط؛ GET على الخروج ← 405 |
| `/portal/facilities/` و`/<id>/` | portal_facilities / portal_facility | تصفح عام: أعداد فقط (لا لوحات/أسماء/جلسات) + تقدير تكلفة بساعات مبيّنة القائمة |
| `/portal/reservations/` | portal_reservations | حجوزاتي مقسّمة قادمة/نشطة/سابقة |
| `/portal/reservations/new/` | portal_reservation_create | cascade خادمي (موقف←مستوى←مكان متاح)؛ تقدير بالنافذة الدقيقة؛ 10 حجوزات/10د لكل حساب؛ الإنشاء عبر `create_reservation` |
| `/portal/reservations/<id>/cancel/` (POST) | portal_reservation_cancel | ملكية في الاستعلام (غريب ← 404)؛ عبر `cancel_reservation` |
| `/portal/sessions/` | portal_sessions | جلساتي (قراءة، عبر سياراتي فقط) |
| `/portal/invoices/` | portal_invoices | فواتيري ومدفوعاتي (قراءة) |
| `/portal/profile/` | portal_profile | تعديل الاسم/الهاتف/البريد + إضافة سيارة (بلا حذف) |
| `/portal/password/` | portal_password | عبر PasswordChangeView؛ 5 محاولات/10د لكل حساب |
