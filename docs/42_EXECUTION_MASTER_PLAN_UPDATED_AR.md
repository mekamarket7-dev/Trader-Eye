# Trader Eye — الخطة التنفيذية المتبقية والمحدثة

**تاريخ المراجعة:** 26 ديسمبر 2026 — تحديث تنفيذ Provider Gateway والتحقق CI #434  
**المستودع:** `mekamarket7-dev/Trader-Eye`  
**فرع التطوير:** `main` فقط  
**وضع التداول:** READ_ONLY؛ لا إرسال أوامر، ولا DEMO execution قبل بوابة مستقلة، ولا LIVE دون موافقة منفصلة.  
**الإنفاق:** لا نشر مدفوع ولا تفعيل موارد مدفوعة دون موافقة صريحة.

> هذه الخطة تفصل بين وجود الكود، واجتياز الاختبارات، والتأهيل التشغيلي لدى الوسيط. لا تعتبر وجود ملف أو نجاح CI دليلًا على تشغيل Windows/MT5 أو ربحية استراتيجية.

## 1. خط الأساس الموثق الآن

- توجد بوابات CI وSecurity وPackage Check، واختبار إعادة بناء PostgreSQL فارغة مع تحقق RLS والعزل.
- في تشغيل CI رقم 341 على الالتزام `8e48bc58c832fa60b475364e89f482417835211a`: نجح Security وPackage Check، ونجح empty PostgreSQL migration rebuild، لكن Quality gates فشل في Ruff formatting لملف `cost_model.py`.
- عولج تنسيق Ruff في التزام لاحق `08fd4fa679fcf8661fbbec4229c8c72c1d3b1160`. تشغيل CI/Security/Package Check رقم 342 بدأ على هذا الالتزام؛ لا تُسجل نتيجته نجاحًا قبل اكتماله.
- توجد بوابة جودة اقتباسات وبيانات رموز، وبوابة جودة سلسلة OHLC، وتقييم مخاطر حتمي، وتكوين تقييم المخاطر مع التكلفة عبر `assess_trade_with_cost_gate`.
- يوجد Backtest OHLC وWalk-Forward بفترات زمنية منفصلة وقيود منع look-ahead، وسجل تجارب append-only. لا توجد حتى الآن نتيجة WFO/OOS موثقة على بيانات JustMarkets حقيقية.
- Windows Agent/MT5 adapter موجودان، لكن لم يُثبت تشغيلهما على جهاز المالك أو تأهيل حساب وسيط حقيقي.
- Supabase لديه 14 migration مطبقة بحسب آخر توثيق في `docs/21_PHASE_STATUS.md`، لكن لا يوجد حتى الآن Agent LOGIN/Mapping تشغيلي موثق أو authenticated Cloud Core write/read smoke test.
- Cloud Core Docker build موجود، لكن لا يوجد نشر تشغيلي مصرح به. مشروع Railway المنفصل غير منشور ولا يجوز تفعيل أي مورد مدفوع دون موافقة.

## 2. ترتيب الإغلاق التنفيذي

### المرحلة A — إغلاق CI وإثبات خط أساس الكود
**الحالة: CLOSED — اجتازت معايير الإغلاق على SHA الكود `c23c5ea82c7382a3a80de0da27cc1f258a3d5800`**

الأدلة:
1. CI #344، run `51997416440`: `success`؛ Quality gates وEmpty PostgreSQL migration rebuild كلاهما `success`.
2. Quality gates: changed-file formatting، Ruff lint، Mypy، unit/integration tests، distribution build، وCloud Core container build كلها مكتملة بنجاح.
3. Empty PostgreSQL migration rebuild: تطبيق جميع migrations، schema/RLS/least-privilege verification، واختبار عزل principalين مكتمل بنجاح.
4. Package Check #344، run `51997416452`: `success`؛ بناء wheel/source archive والتحقق من محتويات التوزيعات.
5. Security #344، run `51997416979`: `success`؛ repository-history secret scan وdependency audit.
6. تم تحديث `docs/21_PHASE_STATUS.md` لإضافة سجل الإغلاق والأدلة.

معيار الإغلاق متحقق: CI + Security + Package Check كلها `success` على SHA كود واحد، وإعادة بناء PostgreSQL الفارغة وعزل principals ناجحان ضمن تشغيل CI نفسه.

حدود الإثبات: لا يثبت هذا إعداد Branch protection (لم تتوفر صلاحية قراءة إعداداته)، ولا تشغيل Cloud Core أو Supabase runtime إنتاجي، ولا تأهيل Windows/MT5 أو بيانات وسيط أو WFO/OOS. تظل بيئة التداول `READ_ONLY`.

### المرحلة B — مسار قرار التداول الموحد
**الحالة: IN_PROGRESS — طبقة القرار مرتبطة بـWindows Agent؛ التأهيل التشغيلي ومصادر الأدلة غير مكتملة**

**ما تم تنفيذه في الكود:**
1. وحدة `decision_pipeline.py` تربط Market Data Quality وOHLC Series Quality ثم Scenario Evidence وMTF وEvent Risk ثم Risk Authority وCost Gate، وتصدر قرارًا واحدًا من `WAIT` أو `SAFE_HOLD` أو `REJECT` أو `ELIGIBLE_FOR_DEMO_REVIEW`.
2. `ReadOnlyAgentRuntime.evaluate_trade_candidate` يحدث snapshot الحساب والـquote ومواصفات الرمز من broker، يعيد تحميل السياسة الموقعة، يستخدم AccountRiskState حديثًا، ويتحقق من أن الشموع مطابقة للتاريخ المحفوظ محليًا قبل استدعاء pipeline.
3. Runtime يحقن broker hypothetical-margin calculator وSQLite decision-trace store. لا يأخذ الحساب أو quote أو symbol specification أو risk state أو الحجم المعتمد من مخرجات AI.
4. `TradeProposal` يحمل target price صريحًا مع تحقق اتجاهي؛ والـpipeline يعيد اشتقاق spread وtick metadata وquote age والعملة من snapshot/spec، ويستخدم حجم Risk Authority المعتمد في حساب التكلفة.
5. Runtime يقبل cost profile من registry موثوق عبر `cost_profiles` فقط، ويتجاهل `request.cost_inputs` القادمة مع candidate. **لا يوجد حاليًا أي cost profile معاير محمّل في `main.py`؛ لذلك يتوقف المسار عمدًا عند `BROKER_CALIBRATED_COST_PROFILE_UNAVAILABLE` ولا يصدر أهلية مراجعة Demo.**
6. SQLite trace append-only يستخدم WAL/FULL، idempotent decision ID، منع UPDATE/DELETE، وسلسلة تحقق مرتبطة بالحساب وdecision ID. فشل التسجيل أو سلامة السجل يمنع الأهلية.
7. الـtrace يحفظ input fingerprint، تقارير جودة السوق والشموع، risk/cost evidence الكامل، reason codes، policy/code/model versions، وdecision ID.
8. `apps/windows-agent/src/trader_eye_agent/providers.py` يقدم ProviderGateway موحدًا لعقود AI evidence وscheduled events: تأهيل محلي، provider/source identity binding، UTC/freshness checks، duplicate rejection، bounded retries/backoff، elapsed-timeout rejection، وحالات READY/UNQUALIFIED/STALE/INVALID/UNAVAILABLE.
9. `ReadOnlyAgentRuntime.evaluate_with_providers` يجمع نتائج المزودين المؤهلين ويربطها بمسار scenario/MTF/event/decision الموحد؛ أسباب فشل المزود تُحفظ ضمن limitations في scenario trace، ومصدر الأحداث غير المتاح ينتج UNKNOWN ولا يسمح بتأهيل القرار. لا يوجد order API أو صلاحية تنفيذ.

**التحقق الآلي على الكود:**
- CI #434 على code SHA `3c9aae29ec5fc6c05b83a937d015387e89c61577`: 371 اختبارًا ناجحًا، Ruff formatting/lint وMypy ناجحة، بناء distributions وصورة Cloud Core ناجح.
- Empty PostgreSQL rebuild نجح على التشغيل نفسه، مع schema/RLS/least-privilege والتحقق من عزل database principals.
- Security secret scan وdependency audit وPackage Check #434 نجحت على SHA نفسه.

**ما يمنع إغلاق المرحلة B:**
- لا يوجد cost-profile registry معاير من بيانات JustMarkets، ولا broker session calendar مؤهل. commission/swap/slippage/latency/session inputs لا تُفترض صحيحة.
- أصبحت عقود المزودين وربطها بمسار `ReadOnlyAgentRuntime` منفذة ومختبرة؛ لكن لم يتم بعد بناء adapters حقيقية لمزودي AI/المدارس التحليلية أو مصادر الأخبار، ولم يتم تأهيل أي feed أو نموذج فعلي. كما أن بيانات MTF لا تزال تُمرر من منسق خارجي ولا يوجد provider routing تشغيلي متكامل لها.
- لا يوجد happy-path qualification على Windows/MT5 الفعلي، ولا crash/reconnect/replay/timeout drills.
- لا توجد بيانات وسيط حقيقية أو WFO/OOS؛ هذه بوابات لاحقة مستقلة.
- لا يوجد order-send/modify/close. أقصى نتيجة هي مراجعة Demo فقط، ولا تتحول تلقائيًا إلى تنفيذ.

**معيار الإغلاق:** تشغيل adapters حقيقية مؤهلة للأدلة والأخبار وMTF، تحميل cost profiles وsession calendar معايرين، تشغيل رحلة candidate كاملة من broker quote حتى trace في Windows/MT5، واختبارات adversarial/replay/recovery ناجحة. تبقى البيئة READ_ONLY.

### المرحلة C — تأهيل Market Data والتكاليف لدى الوسيط
**الحالة: NOT STARTED تشغيليًا؛ التنفيذ البرمجي جزئي**

1. استخراج metadata الحقيقية لكل رمز من JustMarkets: symbol exact name/suffix، digits، point، tick size، loss/profit tick values، contract size، volume min/max/step، trade mode، stops/freeze levels، swap mode/long/short/triple day، commission schedule، account currency.
2. توثيق quote/tick source timestamps ومقارنة capture age وsource age.
3. التقاط bid/ask/ticks وclosed OHLC من MT5؛ عدم اعتبار Tick Volume دليلًا على centralized order flow أو delta.
4. تحديد session calendar والعطلات وفجوات السوق لكل رمز، دون تخمين weekend gaps.
5. قياس spread distribution والعمولة والسواب والانزلاق والlatency من Demo fills لاحقًا.
6. التحقق من تحويل العملات. لا يُسمح بالتحويل إلا بسعر conversion موثوق ومؤرخ وحداثته معلومة؛ خلاف ذلك SAFE_HOLD.
7. اعتماد profile منفصل لكل فئة أصول: FX، XAU/XAG، WTI/Brent عند توفرها.

معيار الإغلاق: broker evidence مؤرخ ومخزن مع fingerprint، واختبارات replay تثبت block عند نقص أو قدم أو تغير المواصفات. لا تعتمد قيمًا افتراضية عامة.

### المرحلة D — Strategy Lab: Walk-Forward وOut-of-Sample حقيقي
**الحالة: NOT STARTED على بيانات وسيط حقيقية**

1. توفير history من MT5/JustMarkets مع المصدر والرمز والفريم والمنطقة الزمنية ووقت التصدير وبيانات المواصفات.
2. فحص البيانات: missing/duplicate/out-of-order bars، جلسات، spread/volume، gaps، تغيرات symbol specs.
3. تثبيت dataset fingerprint ونسخة strategy/config/code.
4. فصل زمني صارم: training ثم validation ثم untouched OOS؛ لا تعديل بعد رؤية OOS.
5. Walk-forward expanding/rolling windows مع fold-local fit وtest windows منفصلة.
6. تضمين السبريد والعمولة والسواب والانزلاق والlatency والقيود التنفيذية الواقعية، واختبار stress costs.
7. تقارير لكل رمز وفريم وregime: net expectancy، profit factor، drawdown، tail loss، trade count، exposure، turnover، costs، stability، confidence intervals.
8. استخدام block/bootstrap أو resampling يحافظ على الترابط الزمني والأنظمة السوقية؛ IID bootstrap الحالي لا يكفي وحده.
9. فحص multiple testing/selection bias/overfit، وتجميد الاستراتيجية قبل OOS النهائي.
10. النتيجة لا تتجاوز `ELIGIBLE_FOR_DEMO_REVIEW`؛ لا توجد ترقية تلقائية.

معيار الإغلاق: تقارير reproducible على dataset وسيط حقيقي، نتائج OOS غير مستخدمة في التطوير، وتقييم مستقل. لا نضع هدف win-rate مصطنعًا ولا نعد بنسبة ربح.

### المرحلة E — Windows Agent وMT5 Qualification
**الحالة: NOT STARTED على جهاز المالك**

1. تشغيل نسخة موقعة/موثوقة من Windows Agent في READ_ONLY.
2. إعداد MT5 Demo محليًا؛ التحقق من server/account currency/permissions دون إرسال أوامر.
3. اختبار symbol discovery والمطابقة الدقيقة للرموز المستهدفة: EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD, NZDUSD, EURGBP, GBPJPY, EURJPY, AUDJPY, XAUUSD, XAGUSD، وWTI/Brent فقط إذا كشفهما الوسيط.
4. تأهيل quotes/history/specifications ومقارنة outputs مع MT5 terminal.
5. اختبار Credential Manager وHMAC/sequence وSQLite WAL/hash-chain وTask Scheduler.
6. crash/reboot/sleep-resume/network outage/terminal disconnected/reconnect/clock skew/disk full.
7. التحقق من عدم وجود order-send/modify/close capability في READ_ONLY.
8. إثبات safe recovery وreconciliation قبل أي مرحلة DEMO execution.

معيار الإغلاق: تقرير تشغيل من جهاز Windows الفعلي مع logs sanitized، لا أسرار أو كلمات مرور.

### المرحلة F — Cloud Core وSupabase Runtime
**الحالة: PARTIAL — قاعدة البيانات ومخطط العزل منفذان؛ runtime onboarding غير مكتمل**

1. إعادة التحقق من كل migrations على PostgreSQL فارغ.
2. provision منفصل لكل Agent LOGIN وmapping إلى account؛ عدم استخدام shared login.
3. تخزين HMAC/DB credentials خارج Git وفي secret store محمي.
4. TLS ingress وnetwork restrictions وrate limits وhealth/readiness.
5. نشر Cloud Core فقط بعد موافقة صريحة على الوجهة والتكلفة.
6. authenticated read/write/snapshot/OHLC smoke test من Windows Agent.
7. replay/sequence/idempotency tests عبر runtime الحقيقي.
8. عزل Agent A/B وunmapped principal واختبار فقدان credential.
9. backup/restore وrollback واختبار فقد الاتصال.

معيار الإغلاق: authenticated Demo runtime smoke test وعزل متبادل حقيقي. نجاح SQL rebuild وحده لا يغلق هذه المرحلة.

### المرحلة G — Demo Execution Qualification
**الحالة: NOT STARTED — لا يوجد order send/modify/close مؤهل**

1. تنفيذ دورة order كاملة على Demo فقط بعد إغلاق المراحل السابقة وموافقة المالك.
2. Proposal → Risk → Cost → Intent → idempotency → submit → broker ack → reconcile.
3. اختبار partial fill/reject/requote/timeout/unknown submission/duplicate delivery.
4. `SUBMISSION_UNKNOWN` أو `EXECUTION_UNKNOWN` لا يعاد إرساله قبل broker reconciliation.
5. اختبار stop/target/position management والحدود اليومية وkill switch.
6. مطابقة دفتر النظام مع orders/deals/positions في MT5.
7. لا Live trading في هذه المرحلة.

معيار الإغلاق: دورة Demo كاملة ومستمرة مع سجل أدلة وعمليات استعادة ناجحة.

### المرحلة H — Multi-Agent AI والتحليل المتقدم
**الحالة: PARTIAL**

1. ربط provider-neutral gateway بـCloud orchestration مع budgets وfallback آمن.
2. وكلاء regime/technical/liquidity/macro/news/counter-analysis/risk/performance.
3. كل مخرج يحمل evidence/counter-evidence/invalidation/source/freshness/version/confidence semantics.
4. منع hallucinated data أو مزج بيانات حسابات مختلفة.
5. تقييم agreement/calibration/abstention وlatency/cost؛ عدم استخدام confidence كاحتمال ربح دون calibration.
6. كل تعارض جوهري أو غياب بيانات ينتج WAIT؛ AI advisory only.

### المرحلة I — Windows Live Copilot
**الحالة: NOT STARTED**

- نافذة/overlay منفصلة مع loopback authentication، consent، privacy، kill switch، typed read-only market context.
- اختبار التقاط الشاشة والخصوصية والكمون وعدم تسريب أسرار.
- لا صلاحية تنفيذ أوامر تداول.

### المرحلة J — Android
**الحالة: NOT STARTED**

- Kotlin/Compose، auth/session، market watch، alerts، read-only analysis، voice/chat حسب الأولوية.
- MediaProjection foreground service عند الحاجة وبموافقة واضحة؛ Accessibility ضيق ومبرر.
- اختبارات أجهزة حقيقية، battery/background/network/permission/RTL.

### المرحلة K — Dashboard & SRE
**الحالة: NOT STARTED**

- واجهات الحسابات والمراكز والمخاطر والتحليل والقرارات والتجارب.
- decision trace explorer وaudit logs.
- OpenTelemetry/metrics/alerts، backups/restore، incident/runbooks، release rollback.
- لا تفعيل خدمات مدفوعة دون اعتماد.

### المرحلة L — Production Readiness & Live Gate
**الحالة: BLOCKED حتى اكتمال Demo والتأهيل**

- Red Team شامل، penetration/config review، dependency/license review، recovery/DR، capacity/latency، operational ownership.
- عينة Demo كافية ومتنوعة؛ لا تعتمد على عدد أيام ثابت وحده.
- اعتماد مستقل لكل رمز/استراتيجية/حساب/بيئة.
- موافقة Live صريحة منفصلة بعد شرح المخاطر وحدود النظام.
- لا يوجد auto-promotion من Demo إلى Live.

## 3. ترتيب التنفيذ الفوري

1. **مكتمل:** إغلاق CI/Security/Package Check على SHA موحد مع empty PostgreSQL rebuild وعزل principals.
2. إكمال مسار القرار الموحد وربط data quality + analysis + risk + cost + audit trace.
3. بناء اختبارات adversarial/no-lookahead/replay للقرار.
4. إكمال session calendar وbroker symbol/cost evidence contracts.
5. بناء importer/validator لملفات MT5 التاريخية مع dataset fingerprint.
6. توسيع WFO/OOS إلى تقارير broker-data حقيقية وblock resampling.
7. حزمة Windows qualification read-only ثم تنفيذها على جهاز المالك.
8. Cloud Core authenticated runtime onboarding بعد موافقة نشر/تكلفة.
9. Demo execution qualification بعد إغلاق gates فقط.
10. Copilot/Android/Dashboard بالتوازي فقط بعد تثبيت عقود القرار والبيانات والأمان، لا على حساب P0.

## 4. الأدوات والحوكمة

- تفضيل Python/PostgreSQL/DuckDB/Polars/NumPy/SciPy/pytest/Ruff/Mypy/OpenTelemetry وAndroidX/Kotlin حسب الحاجة.
- التحقق من الترخيص قبل دمج أي مكتبة تجارية؛ تجنب GPL/AGPL/Commons Clause دون مراجعة قانونية.
- عدم افتراض مجانية غير محدودة لأي SaaS أو market-data/API/CI/GPU.
- لا secrets في Git أو المحادثة.
- لا production migration دون empty DB rebuild وrollback plan وموافقة صريحة.
- لا إعادة إرسال لأوامر unknown state قبل reconciliation.
- لا live order capability في READ_ONLY.
- لا اعتبار نتيجة backtest ضمانًا للربح أو نسبة نجاح.

## 5. تعريف الإكمال النهائي

لا يعلن Trader Eye جاهزًا للإنتاج أو التداول إلا بعد وجود evidence لكل من:
- code quality/security/package gates على SHA واحد.
- decision pipeline end-to-end مع fail-closed/adversarial tests.
- broker-calibrated data and cost contracts.
- real broker-data WFO/OOS with reproducible reports.
- Windows/MT5 read-only qualification.
- authenticated Cloud runtime and account isolation.
- Demo full-cycle execution and reconciliation.
- observability, recovery, backup/restore, rollback.
- independent production/live approval.


---

## تحديث تنفيذ 2026-12-27 — Provider / MTF / Audit / Broker qualification

### ما نُفذ في الكود

1. ست مدارس تحليل حتمية مرتبطة بنظام السوق: Price Action، Trend Momentum، Bollinger Breakout، Fibonacci Retracement، SMC Liquidity Sweep، وRange Mean Reversion. المدارس لا تستخدم tick volume كـcentralized order flow، ولا تدّعي احتمالات أو ربحية معايرة.
2. Ollama adapter محلي عبر JSON contract. مخرجاته محفوظة كدليل استشاري ولا تدخل في independent school quorum أو Risk Authority.
3. Finnhub Economic Calendar adapter مع UTC event times، source IDs، impact mapping محافظ، retries، وqualification flag مغلق افتراضيًا. لا يغطي هذا adapter headlines أو breaking news.
4. Provider bundle يُنشأ في Windows Agent؛ ويُربط عبر `evaluate_configured_candidate` بمسار السيناريو وMTF وEvent Risk والقرار الموحد.
5. MTF يُشتق من SQLite broker bars المغلقة، وكل timeframe مهيأ مطلوب. أي frame ناقص أو غير صالح يمنع التأهيل.
6. `DecisionTrace.analysis_evidence_json` يحفظ scenario/MTF/event reports داخل append-only SQLite hash chain، إضافة إلى market/bar/risk/cost evidence.
7. أضيف `scripts/collect_justmarkets_evidence.py` لجمع مواصفات الرموز والعمولات/swap ومقارنات order/deal التاريخية والجلسات الخام دون تنفيذ أوامر.
8. أضيف `scripts/qualify_mt5_readonly.py` لاختبار الاتصال والبيانات وإعادة تهيئة terminal في وضع READ_ONLY.
9. اختبارات CI تتضمن provider retry/freshness/source validation، المدارس، MTF، Finnhub/Ollama adapters، reconnect/supervisor recovery، وend-to-end decision trace ببيانات fixtures.

### أدلة CI

- Code SHA: `d72f59fb0c3e5940eca86dbccebee139432fadaf`.
- CI #512: 387 tests passed، Ruff format/lint وMypy passed، distributions وCloud Core image built.
- Empty PostgreSQL migration rebuild وRLS/least-privilege/account isolation passed.
- Package Check وSecurity passed.

### ما يمنع إعلان إغلاق Stage B

- لم يُشغّل Ollama على جهاز Windows الفعلي، ولم يُثبت model digest أو smoke test.
- لم يُربط/يؤهل Finnhub على حساب المشغل، ولم تتم مراجعة الترخيص والحدود؛ fetch timestamp ليس بديلًا عن إثبات تحديث المصدر.
- لم تُجمع بيانات JustMarkets من MT5 Demo بعد؛ لا يوجد cost profile فعلي أو session calendar UTC/DST/holidays محمّل.
- order/deal price differences التاريخية مرشحات slippage فقط، وليست معايرة مؤكدة. Execution latency الحقيقي غير مثبت.
- لم يتم اختبار crash/network outage/sleep-resume على Windows. اختبار shutdown/reinitialize آليًا لا يثبت هذه الحالات.
- اختبار end-to-end في CI يستخدم fixtures؛ لا يثبت رحلة حقيقية من MT5 broker feed إلى trace على جهاز المستخدم.
- لم تُنفذ WFO/OOS ببيانات broker تاريخية مؤهلة.

**بوابة التشغيل:** يبقى النظام READ_ONLY. لا Demo orders ولا Live orders ولا نشر Cloud Core أو موارد مدفوعة ولا تطبيق production migration. لا تغلق Stage B إلا بعد استلام تقارير Windows/MT5، مراجعة بيانات JustMarkets، تأهيل providers، وإعادة تشغيل E2E على بيانات وسيط فعلية مع trace hash-chain صالح.
