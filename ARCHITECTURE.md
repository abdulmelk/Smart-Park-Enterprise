# الهندسة المعمارية

Modular Monolith: تطبيق Django واحد بوحدات تحت `apps/`.

| الوحدة | المسؤولية |
|---|---|
| `core` | AuditLog، الأدوار والصلاحيات، views/قوالب عامة (قوائم/نماذج)، لوحة التحكم |
| `accounts` | المستخدمون والأدوار |
| `parking` | المواقف/المستويات/المناطق/الأماكن وخدمة حالات الأماكن |
| `customers` | العملاء **والسيارات** (دُمجتا لترابطهما) |
| `pricing` | قواعد التسعير و`calculate_fee` |
| `parksessions` | جلسات الإيقاف (تجنّبًا لتعارض `django.contrib.sessions`) |
| `payments` | الدفعات والفواتير و`pay_and_close` |
| `reservations` | الحجوزات ومنع التداخل |
| `reports` | 7 تقارير + CSV |

**الطبقات:** `urls → views (صلاحيات + نماذج + رسائل) → services (منطق الأعمال والمعاملات) → models (قيود DB)`. القوالب وJavaScript بلا منطق أعمال (JS: تأكيد، مؤشر تحميل، مخططات).

**الخروج والدفع:** (1) المشغّل `request_exit` يثبّت `exit_time` و`calculated_fee` ويضع الجلسة `pending_payment`. (2) الأمين `pay_and_close` داخل `transaction.atomic` وقفل صف: تحقق المبلغ ← Payment ← Invoice ← إغلاق الجلسة ← تحرير المكان ← AuditLog؛ أي فشل يتراجع كله (مُختبر بحقن فشل).

**الأمان:** Django Auth/Permissions (Groups)، تحقق صلاحيات الخادم (`PermMixin`: غير مسجل ← دخول، بلا صلاحية ← 403)، CSRF، هروب القوالب، `Decimal` للمبالغ، سجلات مالية بلا حذف (`NoDeleteModel`)، دفعات/فواتير غير قابلة للتعديل، AuditLog للإلحاق فقط.

---
## إضافات المرحلة 6
- `core/dashboard.py`: بيانات اللوحة (فترات، موقف، سلاسل يومية/شهرية، إشغال).
- `parking/services.py`: `build_parking_map` و`space_detail` (JSON للوحة الجانبية).
- `pricing/services.py`: `compute_breakdown` مصدر واحد للرسوم و`breakdown_for_session`.
- `reservations/services.py`: `update_reservation`، `expire_overdue`، `convert_to_session` (يستدعي `register_entry(..., reservation=)`).
- `reports/services.py`: 11 تقريرًا مجمّعة (`Report`/`GROUPS`)، `reports/views.py`: مسار واحد للعرض والطباعة وCSV.
- `core/models.py`: `ImmutableQuerySet`/`ImmutableModel`. `core/ui.py`: `join_html` (يحفظ أمان HTML عند الدمج).
- واجهة: `static/js/{dashboard,parking_map,entry}.js`، نافذة تأكيد منسّقة في `app.js` (`data-confirm`)، مسارات خاصة (breadcrumbs) تلقائية.
- `tools/`: أدوات الترجمة (`missing_translations.py`, `add_translations.py`, `compile_messages.py`).
