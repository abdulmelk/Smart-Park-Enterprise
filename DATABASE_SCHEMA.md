# مخطط قاعدة البيانات

| الجدول | الحقول الأهم | القيود |
|---|---|---|
| ParkingFacility | name, code, address, description, is_active, created/updated_at | `code` فريد |
| ParkingLevel | parking_facility, name, level_number | فريد (facility, level_number) |
| ParkingZone | parking_level, name, code | فريد (level, code) |
| ParkingSpace | parking_zone, space_number, space_type, status, is_active | فريد (zone, space_number)؛ الحالات available/occupied/reserved/maintenance |
| Customer | full_name, phone, email, notes | — |
| Vehicle | customer (PROTECT), plate_number, vehicle_type, color | `plate_number` فريد ومُوحَّد |
| PricingRule | parking_facility, hourly_rate, daily_rate, grace_period_minutes, minimum_fee, is_active | قاعدة فعّالة واحدة لكل موقف (شرطي)، القيم ≥ 0 |
| ParkingSession | vehicle, parking_space, entry/exit_time, status, created_by, closed_by, applied_* (لقطة التسعير), calculated_fee | جلسة مفتوحة واحدة لكل سيارة ولكل مكان (شرطي)، exit ≥ entry، لا حذف |
| Payment | parking_session, amount (SYP), amount_usd, exchange_rate (لقطة), payment_method, status, paid_at, created_by, reference_number | دفعة مكتملة واحدة لكل جلسة (شرطي)، amount ≥ 0، مرجع فريد، لا حذف، المكتملة لا تُعدَّل |
| Invoice | invoice_number, payment (1:1), customer, total_amount (SYP), total_usd, exchange_rate (لقطة), issue_date | رقم فريد، لا حذف ولا تعديل |
| ExchangeRate | rate (ليرة لكل 1 دولار), note, created_by, created_at | rate > 0، غير قابل للتعديل/الحذف |
| Reservation | customer, vehicle, parking_space, start/end_time, status, created_by | end > start (CHECK)، عدم التداخل في الخدمة |
| AuditLog | user, action, entity_type, entity_id, details, created_at | إلحاق فقط |

المبالغ كلها `DecimalField`. علاقات الأموال والجلسات `PROTECT`.

---
## تغييرات المرحلة 6
لا جداول جديدة. تغييران في الـ migrations (لا يمسّان البيانات):
| Migration | التغيير |
|---|---|
| `core.0003_alter_auditlog_action` | إضافة قيم العمليات: SPACE_STATUS، RES_UPDATE، RES_CONVERT، EXPORT |
| `reservations.0002_alter_reservation_status` | إضافة الحالة `expired` (المنتهي) |
- `Reservation.status` المخزَّن: active (مؤكد)، completed، cancelled، expired. «قادم/نشط» تُحسبان من الوقت (`Reservation.phase()`).
- **حماية السجلات:** `AuditLog` و`Payment` و`Invoice` و`ExchangeRate` تمنع `QuerySet.delete()` و`QuerySet.update()` و`bulk_update` (فئة `ImmutableQuerySet`)، إضافة إلى منع save()/delete() على مستوى السجل.
- **سياسة الاحتفاظ بسجل التدقيق (UI 5.2):** السجل إلحاق فقط داخل التطبيق ولا تُحذف سجلاته برمجيًا بأي طريق. الأرشفة تتم خارجيًا مع نسخ قاعدة البيانات الاحتياطية الدورية. أي تقصير عمر لاحق (نمو الحجم) يكون عبر مسؤول قاعدة البيانات فقط، بقرار موثق، وبعد تصدير مؤرشف — لا حذف آلي من التطبيق.
- جُرِّب ترحيل قاعدة بيانات المرحلة السابقة (40 مكانًا، 8 جلسات، 5 دفعات/فواتير…) فبقيت كل الصفوف مطابقة.
