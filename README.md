<div dir="rtl">

<div align="center">

# 🅿️ SmartPark Enterprise

### نظام إدارة مواقف السيارات

تطبيق ويب يوحّد إدارة أماكن الوقوف وجلسات المركبات ورسومها ومدفوعاتها،<br>
مع صلاحيات بحسب الدور، وبوابة للعملاء، وواجهة عربية وإنجليزية.

[![Python](https://img.shields.io/badge/Python-3.12%2B-142B45?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-6.1-244766?style=for-the-badge&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![SQLite](https://img.shields.io/badge/SQLite-Database-159C9A?style=for-the-badge&logo=sqlite&logoColor=white)](https://sqlite.org/)
[![Bootstrap](https://img.shields.io/badge/Bootstrap-5.3.3-244766?style=for-the-badge&logo=bootstrap&logoColor=white)](https://getbootstrap.com/)
[![Chart.js](https://img.shields.io/badge/Chart.js-4.4.3-159C9A?style=for-the-badge&logo=chartdotjs&logoColor=white)](https://www.chartjs.org/)

</div>

---

## 📌 فكرة المشروع

تعتمد إدارة كثير من المواقف على المعاينة والسجلات اليدوية، فتصعب معرفة الأماكن المتاحة، وتقع الأخطاء في حساب الأجرة، ويضعف توثيق التحصيل واستخراج التقارير.

**SmartPark Enterprise** مشروع جامعي في مقرر هندسة البرمجيات، يعالج ذلك بنظام ويب مركزي يغطي رحلة الوقوف من الحجز أو الدخول حتى إصدار الفاتورة.

### 🎯 الأهداف

- تنظيم بيانات المواقف والعملاء والمركبات في قاعدة بيانات واحدة.
- ضبط دخول المركبات وخروجها، ومنع الإشغال المزدوج للمكان.
- احتساب الرسوم على الخادم وفق قواعد تسعير موحّدة.
- توثيق الدفعات والعمليات الحساسة، ودعم المتابعة بالتقارير.

### ✨ الوظائف

| المجال | ما يقدمه النظام |
|:--|:--|
| **المواقف** | مواقف ومستويات ومناطق وأماكن، وحالة صيانة، وخريطة ملونة للأماكن |
| **العملاء** | سجلات العملاء والمركبات مع رقم لوحة فريد |
| **الجلسات** | تسجيل الدخول والخروج، ومتابعة الجلسات الحالية والسابقة |
| **المالية** | قواعد تسعير، ودفع **نقدي**، وفواتير، وسعر صرف الليرة السورية مقابل الدولار |
| **الحجوزات** | إنشاء وتعديل وإلغاء، ومنع التداخل، وتحويل الحجز إلى جلسة |
| **المتابعة** | لوحة تحكم، و11 تقريراً مع تصدير CSV، وسجل تدقيق |
| **بوابة العملاء** | تسجيل ذاتي، وتصفح المواقف، والحجز، وعرض الجلسات والفواتير |
| **الأدوار** | مدير النظام، والمدير، ومشغّل الموقف، وأمين الصندوق، والعميل |
| **الواجهة** | العربية (RTL) والإنجليزية (LTR)، والوضعان الفاتح والداكن |

---

## 🛠️ التقنيات المستخدمة

| الطبقة | التقنية | الإصدار | الاستخدام |
|:--|:--|:--|:--|
| اللغة | [Python](https://www.python.org/) | 3.12 أو أحدث | منطق الخادم |
| إطار العمل | [Django](https://www.djangoproject.com/) | 6.1 | ORM والقوالب والمصادقة والترجمة |
| قاعدة البيانات | [SQLite](https://sqlite.org/) | المضمّنة مع Python | تخزين البيانات |
| الواجهة | HTML وCSS وJavaScript | — | قوالب Django وتفاعل الصفحات |
| التنسيق | [Bootstrap](https://getbootstrap.com/) (LTR وRTL) | 5.3.3 | واجهة متجاوبة |
| الأيقونات | [Bootstrap Icons](https://icons.getbootstrap.com/) | 1.11.3 | أيقونات الواجهة |
| الرسوم البيانية | [Chart.js](https://www.chartjs.org/) | 4.4.3 | لوحة التحكم |
| الخطوط | Cairo وInter | — | خطوط محلية |
| الاختبارات | Django Test Framework | مع Django | اختبارات آلية |
| الإنتاج (Linux) | [Gunicorn](https://github.com/benoitc/gunicorn) | <code dir="ltr">&gt;=23.0,&lt;24</code> | خادم WSGI |
| اختياري | [django-redis](https://github.com/jazzband/django-redis) | <code dir="ltr">&gt;=5.4,&lt;5.6</code> | ذاكرة مؤقتة مشتركة عبر Redis |

> مكتبات الواجهة وخطوطها محفوظة داخل `static/vendor`، فلا يحتاج النظام إلى شبكات توزيع خارجية (CDN).

---

## 👤 أعضاء الفريق

**عبدالملك معرتمصريني**

---

## ⚙️ متطلبات التشغيل

- **Python 3.12 أو أحدث** مع `pip` و`venv`.
- **Git** لاستنساخ المستودع.
- متصفح ويب حديث.

لا يتطلب التشغيل المحلي خادم قاعدة بيانات أو Redis أو Node.js.

---

## 🚀 التثبيت والتشغيل

### 1. استنساخ المستودع

استبدل `<REPOSITORY_URL>` برابط المستودع:

<div dir="ltr">

```bash
git clone <REPOSITORY_URL> smartpark
cd smartpark
```

</div>

### 2. إنشاء البيئة الافتراضية وتفعيلها

**Windows (PowerShell)**

<div dir="ltr">

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
```

</div>

في موجه الأوامر (CMD) استخدم `venv\Scripts\activate.bat` للتفعيل.

**Linux / macOS**

<div dir="ltr">

```bash
python3 -m venv venv
source venv/bin/activate
```

</div>

### 3. تثبيت المتطلبات

<div dir="ltr">

```bash
python -m pip install -r requirements.txt
```

</div>

### 4. متغيرات البيئة (اختيارية للتطوير المحلي)

يعمل المشروع محلياً بقيم التطوير الافتراضية. ولتخصيصها انسخ ملف المثال، ويقرؤه المشروع تلقائياً:

<div dir="ltr">

```bash
# Linux / macOS
cp .env.example .env

# Windows
copy .env.example .env
```

</div>

| المتغير | الغرض |
|:--|:--|
| `DJANGO_SECRET_KEY` | مفتاح سري خاص بك، وهو إلزامي عند إيقاف وضع التطوير |
| `DJANGO_DEBUG` | `1` للتطوير و`0` للإنتاج |
| `DJANGO_ALLOWED_HOSTS` | أسماء المضيف المسموحة |
| `SMARTPARK_TIME_ZONE` | المنطقة الزمنية، مثل `Asia/Damascus` |
| `DJANGO_REDIS_URL` | اختياري، لاستخدام Redis |

لتوليد مفتاح سري:

<div dir="ltr">

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

</div>

> 🔒 لا ترفع ملف <code dir="ltr">.env</code> إلى المستودع.

### 5. تجهيز قاعدة البيانات والأدوار

<div dir="ltr">

```bash
python manage.py migrate
python manage.py setup_roles
```

</div>

### 6. إنشاء المستخدم الإداري

<div dir="ltr">

```bash
python manage.py createsuperuser
```

</div>

### 7. تشغيل خادم التطوير

<div dir="ltr">

```bash
python manage.py runserver
```

</div>

| الواجهة | الرابط المحلي |
|:--|:--|
| لوحة الموظفين | <span dir="ltr"><a href="http://127.0.0.1:8000/">http://127.0.0.1:8000/</a></span> |
| بوابة العملاء | <span dir="ltr"><a href="http://127.0.0.1:8000/portal/">http://127.0.0.1:8000/portal/</a></span> |
| تسجيل عميل جديد | <span dir="ltr"><a href="http://127.0.0.1:8000/portal/register/">http://127.0.0.1:8000/portal/register/</a></span> |

**قبل تسجيل أول دخول لمركبة:** أضف موقفاً ومستوى ومنطقة وأماكن وقاعدة تسعير، ثم سجّل العميل ومركبته.

> ⚠️ الأمر `runserver` مخصص للتطوير، وليس للنشر الفعلي.

### بيانات تجريبية (اختياري)

<div dir="ltr">

```bash
python manage.py seed_demo
```

</div>

ينشئ هذا الأمر بيانات وحسابات تجريبية للتجربة المحلية فقط. لا تستخدمه في أي بيئة متاحة للآخرين. ويشغّله أيضاً سكربتا البدء السريع `start_windows.bat` و`start_mac_linux.sh`.

</div>
