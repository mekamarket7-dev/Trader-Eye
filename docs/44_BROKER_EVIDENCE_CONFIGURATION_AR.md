# Trader Eye — Broker Evidence Registry Configuration (Arabic)

## الغرض

هذا الملف يشرح إعداد سجل أدلة الوسيط المحلي الذي يستهلكه Windows Agent. الملف لا يحتوي على أسعار أو عمولات أو ساعات جلسات افتراضية. يجب إدخال القيم من مصادر الوسيط الفعلية فقط، ومراجعتها قبل التشغيل.

## متغيرات التشغيل

يجب ضبط المتغيرين معًا:

- `TRADER_EYE_BROKER_EVIDENCE_FILE`: المسار المحلي لملف JSON.
- `TRADER_EYE_BROKER_EVIDENCE_SHA256`: بصمة SHA-256 الكاملة للملف بعد اعتماده.

إذا تم ضبط أحدهما دون الآخر، يرفض Windows Agent بدء التشغيل. إذا لم يتم ضبطهما، تستمر المراقبة READ_ONLY، لكن تقييم المرشحين يظل محظورًا بسبب غياب سجل أدلة الوسيط.

لحساب البصمة في PowerShell بعد اعتماد الملف:

```powershell
(Get-FileHash .\runtime\broker-evidence.json -Algorithm SHA256).Hash.ToLower()
```

ضع ناتج البصمة في متغير البيئة، ولا تضع الملف المحلي داخل Git. احفظه بصلاحيات Windows مقيدة.

## بنية JSON المطلوبة

الجذر يحتوي بالضبط على:

- `broker_server`: اسم خادم MT5 كما يظهر حرفيًا في حساب الوسيط.
- `cost_profiles`: قائمة ملفات تكلفة، ملف واحد لكل رمز تداول.
- `session_calendar`: تقويم جلسات خادم الوسيط.

كل عنصر في `cost_profiles` يحتوي:

| الحقل | النوع | المعنى |
|---|---|---|
| broker_server | string | خادم الوسيط المطابق للجذر |
| symbol | string | الرمز الدقيق بحروف كبيرة، بما في ذلك لاحقة الوسيط إن وجدت |
| account_currency | string | عملة الحساب |
| profile_version | string | إصدار المعايرة |
| calibrated_at_utc | ISO-8601 UTC | وقت المعايرة |
| expires_at_utc | ISO-8601 UTC | نهاية صلاحية المعايرة |
| source_ids | string[] | معرفات وثائق/مصادر الوسيط |
| source_sha256 | lowercase SHA-256 | بصمة المصدر الأصلي |
| terms | object | حدود وتكاليف التنفيذ المعايرة |

حقول `terms`:

| الحقل | النوع | ملاحظة |
|---|---|---|
| commission_currency | string | يجب أن تطابق عملة الحساب؛ لا يوجد تحويل عملات تلقائي |
| swap_currency | string | يجب أن تطابق عملة الحساب |
| commission_per_lot_round_turn | decimal string | عمولة الدورة الكاملة لكل لوت |
| slippage_points_per_side | decimal string | تقدير الانزلاق لكل جانب |
| swap_cost_total | decimal string | تقدير تكلفة السواب الكلية المعتمدة لسيناريو الاحتفاظ المستخدم في المعايرة |
| estimated_latency_ms | integer | زمن التنفيذ المقاس |
| max_latency_ms | integer | الحد الأعلى المقبول |
| max_quote_age_ms | integer | أقصى عمر مسموح للعرض السعري |
| minimum_net_reward_to_risk | decimal string | الحد الأدنى للعائد/المخاطرة بعد التكاليف |

كل عنصر في `session_calendar` يحتوي:

- `broker_server`, `calendar_version`
- `valid_from_utc`, `expires_at_utc`
- `source_ids`, `source_sha256`
- `weekly_windows`: عناصر `weekday` من 0 إلى 6، و`start_minute_utc` و`end_minute_utc` ضمن اليوم نفسه. يجب تقسيم الجلسة العابرة لمنتصف الليل إلى نافذتين.
- `holidays_utc`: تواريخ ISO مثل YYYY-MM-DD.

## حدود الثقة

- لا تضع بيانات entry/stop/target/volume/quote/spread داخل ملف المعايرة. Runtime يأخذها من المرشح الحالي ومصدر الوسيط الحي.
- لا تضبط حالة الجلسة أو حالة حظر الأخبار داخل ملف التكلفة. التقويم يحدد الجلسة، وتقرير الأخبار المؤهل يحدد حالة الحدث.
- لا تعتبر وجود source ID أو hash دليلًا على صحة القيمة نفسها؛ يجب مراجعة المستند الأصلي ومصدره قبل اعتماد المعايرة.
- التقويم يجب أن يراعي توقيت خادم الوسيط والتوقيت الصيفي والعطلات، وأن يكون محدود الصلاحية. لا تستنتج الجلسات من أيام الأسبوع وحدها.
- `swap_cost_total` يعتمد على سيناريو الاحتفاظ الذي تمت معايرته. لا تستخدمه إذا كان أفق الاحتفاظ الفعلي مختلفًا؛ دعم نموذج سواب ديناميكي حسب الاتجاه والمدة ويوم التبييت ما زال بند تأهيل مطلوبًا.
- إذا انتهت الصلاحية أو فشل hash أو حدث اختلاف خادم/رمز/عملة، يتوقف مسار المرشح fail-closed.

## حالة التأهيل

العقد البرمجي والتحميل مثبتان في CI، لكن لا يوجد حاليًا ملف معايرة حقيقي معتمد لـ JustMarkets ولا تقويم جلسات موثق محمّل. لذلك لا تعني هذه الوثيقة أن مرحلة B مؤهلة تشغيليًا.


## جمع أدلة JustMarkets الخام من MT5

أضيف سكربت محلي للقراءة فقط:

```powershell
python scripts/collect_justmarkets_evidence.py --symbols "EURUSD,GBPUSD,USDJPY" --days 90 --output runtime/justmarkets-raw-evidence.json
```

- يجب أن تكون منصة MT5 مفتوحة ومسجلة الدخول على `JustMarkets-Demo` وعملة الحساب USD.
- مرر أسماء الرموز كما تظهر حرفيًا في نافذة Market Watch، بما في ذلك suffix إن وجد.
- يجمع السكربت مواصفات الرمز، tick values، swap long/short/mode، quotes، عينة عمولات/سواب من deals التاريخية، ومقارنات أولية بين أسعار order history وdeal fills، واستجابات جلسات MT5 الخام.
- لا يصدّر رقم الحساب أو بيانات اعتماد أو أرقام tickets، ولا يستدعي `order_send` أو `order_modify` أو `order_close`. عدم وجود history لا يمنع جمع مواصفات الرمز والجلسات؛ يسجل عينة تاريخية صفرية.
- الملف الناتج يتضمن `report_sha256` وsource ID، لكنه **دليل خام غير مؤهل** وليس `broker-evidence.json`. لا يستخدم مباشرة في runtime.
- زمن قراءة quote ليس execution latency. فروق order/deal أسعار تاريخية مجرد مرشحات slippage تحتاج مراجعة semantics والربط وحجم العينة؛ لا تعتبر معايرة. جلسات MT5 الخام لم تُحوّل إلى UTC/DST؛ لذلك لا يجوز تحويلها إلى session calendar قبل توثيق timezone والخادم والتوقيت الصيفي والعطلات.
- عمولات deals التاريخية ومبالغ swap المشاهدة ليست بديلًا عن جدول التعرفة ولا نموذج swap حسب الاتجاه والمدة ويوم rollover.

بعد جمع الملف يجب مراجعة المصدر، حجم العينة، عملة الحساب، العمولات الفعلية، slippage من fills مقارنةً بالأسعار المطلوبة، latency من قياس مؤهل، وجلسات الوسيط/العطلات. لا تُنشأ قيم افتراضية للحقول الناقصة. يظل registry غير محمّل ويظل تقييم المرشح محظورًا حتى إتمام هذه المراجعة.
