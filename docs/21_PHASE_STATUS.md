# Phase Status and Evidence

آخر تحديث: 2026-12-27  
الفرع المعتمد: `main` فقط  
آخر commit اجتاز بوابات CI/Package/Security: `d72f59fb0c3e5940eca86dbccebee139432fadaf` — 387 اختبارًا ناجحًا

## الترتيب التنفيذي المعتمد

| الترتيب | المسار | الحالة الحالية | ما يمنع الإغلاق |
|---:|---|---|---|
| 1 | Account Risk Ledger | IN_PROGRESS — حساب حتمي، risk-day/HWM دائم، signed-policy binding، pre-trade sizing، MT5 hypothetical margin calculation، سقف إجمالي للمخاطر المفتوحة وسقف تركّز مستقل لكل symbol محسوبان ديناميكيًا من Equity | تأهيل broker tick/margin semantics على حساب فعلي، حدود concentration/correlation، buffers للتكاليف والفجوات والانزلاق، واختبار دورة حساب مستمرة على بيانات وسيط موثوقة |
| 2 | Cloud Core ↔ Supabase | IN_PROGRESS — كل ما سبق، إضافة إلى Cloud OHLC batch-sync service وaccount-scoped idempotent `market_bars` repository وHMAC/sequence replay protection؛ 14 migrations مطبقة على Supabase، بما فيها Migration 14 لعزل الحسابات حسب database principal | provision دور LOGIN منفصل لكل Agent وربطه في `agent_principals`؛ تشغيل Cloud Core باستخدام خريطة URLs منفصلة، نشر API في مشروع Railway مستقل لـTrader Eye خلف TLS ingress، ثم authenticated DEMO write/read + replay smoke test |
| 3 | Broker Reconciliation | IN_PROGRESS — مطابقة intents/orders/deals/positions، MT5 position identifier، التحقق من symbol وopening/in-out deal origin، tags حتمية account-scoped بـmagic/comment لاستعادة SUBMISSION_UNKNOWN، وتخزين تاريخ الوسيط محليًا بصورة durable | توصيل tag في MT5 submission adapter، تأهيل احتفاظ الوسيط بالـmagic/comment، تأهيل "All History" فعليًا، ومصالحة تشغيلية على حساب Demo |
| 4 | Windows Agent continuity/recovery | IN_PROGRESS — supervised foreground loop كل 15 ثانية، bounded backoff، SQLite WAL journal مع تحقق hash-chain عند startup فقط، risk-day store، durable broker-history store، sequence store، stale-history fail-closed بعد 60 ثانية، Task Scheduler bootstrap، وWindows Credential Manager adapter | تنفيذ Task Scheduler على جهاز Windows، sleep-resume/crash/reboot drills، وتأكيد Credential Manager وMT5 فعليًا |
| 5 | Risk Authority gates | IN_PROGRESS — Ed25519 policy verification، offline signer، Windows policy installer، policy version binding، AccountRiskState، broker-calculated hypothetical margin، وfail-closed assessment | policy issuer/approval/distribution المركزي، تثبيت سياسة kill-switch على Windows في تمرين فعلي، تشغيل دورة كاملة على MT5، واستكمال حدود المحفظة والتأهيل التشغيلي |
| 6 | Demo Execution | NOT STARTED — لا يوجد order send/modify/close | لا يبدأ قبل إغلاق P0 في المسارات 1–5 واجتياز demo-only acceptance وموافقة المالك |
| 7 | Market Intelligence ومدارس التحليل | IN_PROGRESS — Market Data Quality Gate، regime engine، ست مدارس OHLC حتمية regime-aware، SMC sweeps، no-lookahead pivots، closed-bar MTF evidence، وsource-backed scenario synthesis | Historical/tick replay، معالجة فجوات الجلسات ببيانات وسيط مؤهلة، WFO/OOS حقيقي، وتقييم مستقل للأداء قبل Demo |
| 8 | Multi-AI Orchestration | IN_PROGRESS — ست مدارس حتمية (Price Action/Trend Momentum/Bollinger Breakout/Fibonacci/SMC Sweep/Range Mean Reversion) مع regime fit، Ollama adapter محلي استشاري، Finnhub Economic Calendar adapter، Credential Manager، retries/freshness/source binding، MTF من SQLite broker bars، وربط evidence JSON في audit trace | يلزم تشغيل Ollama/Finnhub فعليًا على Windows وتأهيل النموذج/feed والترخيص والـdigest؛ Finnhub الحالي تقويم أحداث وليس headlines؛ لا تُحتسب مخرجات LLM كاستقلال تحليلي؛ WFO/OOS غير منفذ |
| 9 | Strategy Lab والتعلم المنضبط | IN_PROGRESS — deterministic OHLC backtest، next-bar entry، adverse-gap/stop-first handling، explicit costs، disjoint fold-local walk-forward، promotion gate إلى Demo Review فقط، IID trade bootstrap، immutable experiment registry | بناء استراتيجيات فعلية، tick-level replay، real OOS/walk-forward runs، broker cost calibration، robust block-bootstrap، وتقييم Demo مستقل |
| 10 | المساعد الشخصي والصوت والمكالمات | NOT STARTED | command authorization، text/voice، مزود اتصالات مؤهل لمصر، نوافذ اتصال وخصوصية |
| 11 | لوحة التحكم والتشغيل الإنتاجي | NOT STARTED | dashboard، alerts، audit، signed installer/update، rollback، backups، runbooks وoperational acceptance |

## أدلة GitHub الحالية

- المستودع: `mekamarket7-dev/Trader-Eye`
- الفرع: `main`
- آخر commit اجتاز جميع البوابات: `d72f59fb0c3e5940eca86dbccebee139432fadaf`
- GitHub CI #512 على SHA `d72f59fb0c3e5940eca86dbccebee139432fadaf`: Ruff formatting/lint وMypy نجحت، و387 اختبارًا ناجحًا، وبناء التوزيعات وصورة Cloud Core ناجحان.
- Package Check #512: success، وSecurity #512: success على SHA نفسه. Empty PostgreSQL migration rebuild وRLS/least-privilege/account isolation: success.
- Security: success، بما يشمل dependency audit وsecret scan.
- لا يعني نجاح CI أن MT5 أو Windows أو Supabase runtime قد تم تشغيلهم فعليًا.

## Account Risk Ledger وRisk Authority

- يحسب ledger: daily net PnL بعد فصل cash flows، daily loss، drawdown من cash-flow-adjusted high-water mark، margin utilization، stop risk للمراكز المفتوحة مجمّعًا حسب الرمز، remaining daily capacity، remaining drawdown capacity، وremaining total-open-risk capacity. حجم الصفقة الجديدة يخضع كذلك إلى remaining per-symbol concentration capacity؛ إذا كانت سعة الرمز أقل من الميزانية العامة، يقوم pre-trade assessor بتقليص الحجم إلى السعة المتبقية بدل رفض الصفقة بالكامل، مع منع تجاوز السقف.
- يقرأ Windows Agent `trade_tick_value_loss` من MT5 لحساب stop-loss risk. غياب القيمة ينتج صفرًا ويمنع التقييم بدل الرجوع إلى قيمة عامة غير مؤكدة.
- `SQLiteRiskDayStateStore` يحفظ UTC risk-day anchor وcash-flow-adjusted high-water mark في SQLite WAL، ويستخدم hash لحساب الحساب بدل تخزين المفتاح الأصلي.
- أول anchor وأي rollover يجب أن يحدثا ضمن 30 ثانية بعد منتصف الليل UTC. يفشل النظام إذا بدأ منتصف اليوم أو فاتت نافذة rollover. فجوة sampling تتجاوز 60 ثانية تجعل HWM غير صالح ويظل النظام SAFE_HOLD حتى إعادة تأهيل مستقلة.
- Windows Agent يتحقق من سياسة Ed25519 عبر `LocalPolicyCache` عند توفير `TRADER_EYE_POLICY_VERIFY_KEY_B64` وملف صالح؛ private key لا يصل إلى Windows. أداة الإصدار offline هي `scripts/sign_risk_policy.py` وتقرأ private key من secret environment للجهة المصدرة فقط؛ installer هو `python -m trader_eye_agent.policy_install`. السياسة مرتبطة بالحساب، لها expiry، وترفض تغيير policy identity أو account binding أو rollback/تكرار version.
- runtime يحول MT5 deals إلى ledger categories، يحسب `AccountRiskState` ويربطه بـ `policy_id` و`policy_version`. غياب policy أو history أو day anchor أو freshness يؤدي إلى SAFE_HOLD.
- السياسة الموقعة تتضمن `max_total_open_risk_fraction` و`max_symbol_open_risk_fraction`، ويشترط الترتيب الرياضي: per-trade risk ≤ symbol cap ≤ total-open cap ≤ daily-loss limit. pre-trade assessment يتحقق من تطابق remaining open-risk capacity مع Equity وopen-position risk، ولا يقبل ميزانية تتجاوز أي capacity. لا يقبل أرقام daily loss/drawdown/open positions أو margin assumptions من proposal؛ يأخذ قياسات الحساب من AccountRiskState ويحسب الحجم من remaining risk budget. يطلب MT5 `order_calc_margin` للكمية النهائية بالضبط، ويرفض نتيجة margin غير صالحة أو غير متاحة، ويشترط بقاء الهامش المتوقع دون حد السياسة.
- SAFE_HOLD يعرض `null` للقياسات غير المتاحة بدل الإيحاء بأن المخاطر صفر، بينما new-trade budget يساوي صفرًا.
- الاختبارات المتخصصة: 29 لـ Account Risk Ledger، 9 لـ risk-day state، 31 لـ policy/pre-trade assessment، 4 لـ offline kill-switch issuance/resume guard، 18 لـ Broker Reconciliation، و2 لـ Windows Credential Manager secret validation.
- تم نشر migration رقم 12. أضيف `remaining_open_risk_capacity` إلى `account_risk_states` مع قيد non-negative، ويخزن Cloud Core القيمة ويشترط ألا تتجاوز READY new-trade budget هذه السعة. ما زال يلزم qualification فعلي لـ `trade_tick_value_loss` و`order_calc_margin` على حساب الوسيط ولكل فئة أصول/عملة، حدود concentration/correlation قابلة للتدقيق، احتياطيات commission/swap/slippage/gap، واختبار دورة حساب كاملة على حساب محدد. تكلفة commission/swap لا تخصم مرة ثانية من PnL لأنها داخلة بالفعل في Equity.

## Cloud Core وSupabase

- Supabase project: `sbgrzhvgahyxrsbthrid`، الحالة `ACTIVE_HEALTHY`، المنطقة `eu-west-1`.
- يوجد 14 ملف migration في `main` وسجل Supabase يؤكد تطبيقها جميعًا، وآخرها `20261225015257_enforce_database_principal_account_isolation`، واسم الملف في GitHub تمت مواءمته مع رقم النسخة المسجلة في Supabase. توجد 17 جدولًا في schema خاص `trader_eye`، وRLS مفعّل على الجداول الـ17. Migration 14 أنشأت `agent_principals` واستبدلت سياسات Backend الواسعة بسياسات مربوطة بهوية PostgreSQL `session_user`. أدوار `trader_eye_backend` و`trader_eye_runtime` ما زالت NOLOGIN؛ لم يتم provision لأي Agent LOGIN أو إضافة mapping، ولا توجد بيانات تشغيلية. Supabase Health Advisor نظيف؛ Security Advisor يعرض 5 معلومات `rls_enabled_no_policy` على جداول مغلقة بلا سياسات (agent_principals, analysis_runs, execution_events, execution_intents, system_events)، ولا توجد صلاحيات Backend عليها، لذلك هي fail-closed وليست دليلًا على تعرض خارجي.
- schema غير مكشوف عبر PostgREST. `anon` و`authenticated` لا يملكان schema usage.
- مجموعة `trader_eye_backend` هي NOLOGIN، ليست superuser، لا تتجاوز RLS، ولا تملك DELETE أو DDL أو صلاحية تنفيذ أوامر وسيط. تم التحقق من column grants مباشرة: يسمح بتحديث حقول الحالة المصرح بها فقط ويرفض تحديث account login وposition stop وorder ticket وagent identity؛ ولا يوجد table-wide UPDATE.
- Cloud Core code يستخدم direct PostgreSQL TLS عبر `TRADER_EYE_AGENT_DATABASE_URLS_JSON`، مع URL مستقل لكل Agent ID، وليس service-role API key أو shared DB login. HMAC ingress يربط كل Agent بـ broker login/server/currency ويتحقق من timestamp window وbody signature وmonotonic request sequence. `create_app_from_environment` يرفض أي اختلاف بين مفاتيح HMAC وخريطة URLs. readiness يفحص لكل Agent أن `current_user = session_user` وأن `current_agent_id()` و`current_agent_account_id()` يطابقان principal المخصص، وأن role يرث `trader_eye_backend` مع SET ROLE disabled، إضافة إلى grants المحدودة وRLS على كل الجداول.
- Windows sender يوقّع body نفسه، يرفض redirect، ويحتفظ بالsequence في SQLite WAL.
- في قاعدة الإنتاج الحالية `trader_eye_runtime` ما زال NOLOGIN وعضوًا في `trader_eye_backend`؛ migration 14 ستلغي العضوية وتبقيه NOLOGIN. الكود الجديد لا يستخدم هذا الدور ويشترط LOGIN مستقلًا لكل Agent. لم يتم provision لأدوار Agent أو URLs في secret manager، لذلك لا يوجد authenticated write/read smoke test.
- Cloud Core API غير منشور بعد خلف TLS ingress مع network restrictions/rate limits/monitoring. يوجد Dockerfile وCompose deployment template مع mounted secret files وCI image-build ناجح. Migration 13 الخاصة بـaccount-scoped OHLC مطبقة على الإنتاج؛ migration 14 لعزل الحسابات موجودة في `main` ولم تُطبق بعد على الإنتاج. لا يوجد authenticated runtime write/read.

## Broker Reconciliation وWindows Agent

- `reconcile_broker_state` يطابق local intents مع active/historical orders وdeals وopen positions. يتطلب deal افتتاح/INOUT بنفس symbol، ويستبعد non-trading cost rows. tag حتمي account-scoped يستخدم magic/comment؛ عند وجود دليل لـSUBMISSION_UNKNOWN يطلب guarded state advance ولا ينفذه تلقائيًا.
- الربط يعتمد على broker order ticket ثم MT5 `position_id` مع `position_identifier`؛ لا يفترض أن position ticket هو position identifier.
- local intents تحفظ `created_at_utc` بشكل immutable. قواعد البيانات القديمة تستعيده من أول `PREPARED` event؛ السجلات التي لا يمكن إثبات وقت إنشائها تبقى unverified وتمنع full-history completeness.
- unmatched/manual activity، duplicate tickets، unknown deal types، unresolved submissions، contradicted rejected intents، missing position identifiers أو incomplete evidence تؤدي إلى SAFE_HOLD. العثور على دليل لـSUBMISSION_UNKNOWN لا يغيّر state تلقائيًا؛ يتطلب guarded transition.
- full-history opt-in يستخدم `TRADER_EYE_HISTORY_START_UTC` و`TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true` بعد أن يتحقق المشغل يدويًا من "All History" وأقدم سجل في MT5. هذا operator attestation وليس إثباتًا آليًا من الوسيط.
- يعيد Windows Agent طلب history على فاصل افتراضي 60 ثانية، ويحفظ كل refresh ناجح في `SQLiteBrokerHistoryStore` مع idempotent immutable deals وhistorical-order observations. أي تعارض deal يوقف التاريخ ويؤدي إلى SAFE_HOLD. cache أقدم من 60 ثانية لا يعتبر complete/fresh؛ الحساب والمراكز والأوامر والquotes تتحدث كل 15 ثانية.
- supervisor يعمل في foreground، يعيد المحاولة بـbounded exponential backoff، ويحافظ على journal المحلي إذا فشل Cloud sync. توجد الآن أداة Task Scheduler وقراءة HMAC من Windows Credential Manager عبر keyring؛ لم تُنفذ بعد على Windows ولم تُجرَ crash/reboot/sleep-resume drills.
- لا يوجد حتى الآن تنفيذ broker order send/modify/close.

## Market Data Quality Gate — implementation evidence

- أضيفت الوحدة `packages/risk-engine/src/trader_eye_risk/market_data_quality.py` للتحقق الحتمي من وجود quote/spec لكل رمز مطلوب، تطابق هوية الرمز، حداثة وقت الالتقاط ووقت tick المصدر بصورة مستقلة، حداثة مواصفات الرمز، وقياس spread بوحدات `point` الفعلية.
- عند تحميل سياسة موقعة، يطبق الحد `max_spread_points` من السياسة نفسها؛ لا توجد قيمة spread عامة أو تحويل pip مفترض.
- يدمج Windows Agent التقرير في كل snapshot ويضيف حدث `MARKET_DATA_QUALITY` إلى السجل المحلي. أي تقرير REJECTED يحول AccountRiskState إلى SAFE_HOLD قبل السماح بحالة READY.
- الاختبارات الجديدة: `tests/unit/test_market_data_quality.py` واختبارات runtime integration التي تتحقق من ظهور التقرير في snapshot وسجل الأحداث.
- هذا gate لا يثبت جودة feed الوسيط فعليًا. أضيفت لاحقًا مدارس Fibonacci وSMC/Liquidity وTPO وElliott/Wyckoff، وMTF وevent-risk وcost gates. ما زال Tick-level feed وVolume/Order Flow الحقيقيان غير متاحين ويحتاجان مصدرًا مؤهلًا.

## Analysis, AI Gateway and Strategy Lab — implementation evidence 2026-12-24

- التحليل: Fibonacci، SMC/Liquidity، TPO، Elliott وWyckoff مع أدلة قابلة للفحص وقيود صريحة؛ لا يتم الادعاء بوجود centralized volume أو footprint/delta عند غياب Bid/Ask volume.
- MTF لا يستخدم majority vote؛ التضارب/القدم/نقص الإطارات يؤدي إلى WAIT. News/Event gate يشترط feed مؤهلًا وحداثة وتطابق symbol؛ unknown يوقف الدخول. Scalping cost gate يرفض نقص spread/commission/slippage/swap/latency/quote/session/news inputs أو mismatch العملة.
- AgentEvidence يوحّد agent/school/version/regime/source quality/freshness/evidence/counter-evidence/invalidation/limitations. Scenario synthesizer يطلب مصدرين مستقلين على الأقل ويرفض إعادة عدّ source ID مشترك.
- Model gateway يدعم OpenAI-compatible HTTPS JSON mode، secret env/file، منع redirects، response/request limits، provider fallback وSQLite spend reservations. لم يتم ضبط أي provider endpoint أو API key، ولم يتم ربطه بعد بمسار orchestration تشغيلي.
- Strategy Lab: backtest OHLC يدخل عند الشمعة التالية، ويعالج gaps وsame-bar stop/target بصورة محافظة، ويخصم التكاليف المهيأة. Walk-forward ينشئ strategy instance لكل fold ويمنع تداخل test windows. Monte Carlo هو IID trade bootstrap فقط. Experiment registry append-only ويكشف تعديل السجل بالـhash. هذه أدوات تنفيذية وليست نتائج أداء؛ لم تُشغل بعد على dataset وسيط حقيقي أو strategy مؤهلة.
- CI على `147e10234d54f8cab4469e6c57c24631171e9103`: 292 passed، Ruff/mypy/build/Cloud Core image/Package Check/Security جميعها success.

## الحالة الفعلية والقيود

- لم يتم تشغيل MetaTrader 5 على Windows فعلي للمشروع من خلال هذه الجلسة؛ لا توجد بيانات وسيط حقيقية مؤكدة.
- لم يتم إجراء authenticated Supabase write/read من Cloud Core runtime.
- لم يتم provision لسياسة مخاطر موقعة؛ إذا لم توجد سياسة صالحة، يعرض runtime SAFE_HOLD. كما أن Windows Credential Manager وMT5 لم يتم اختبارهُما على جهاز المالك.
- لا تُفعّل `TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true` إلا بعد تحقق يدوي من تاريخ الحساب بالكامل.
- لا يوجد Demo أو Live execution. لا توجد صلاحية للتداول الحقيقي، ولا يتم الانتقال إلى Live تلقائيًا.
- كل المستندات والخطط تصف التصميم؛ الإثبات هو الاختبار أو التشغيل الفعلي فقط.


## تحقق تنفيذي سابق — 2026-12-24 (SHA تاريخي)

- على SHA `ddb6d87ebf275e65300a73190b9a19e125568926`: CI وPackage Check وSecurity جميعها `success`.
- سجل CI يثبت `248 passed`، وRuff بلا مخالفات، وmypy بلا أخطاء، وبناء التوزيعات وصورة Cloud Core ناجحان.
- Supabase project `sbgrzhvgahyxrsbthrid` حالته `ACTIVE_HEALTHY`. فحص مباشر بعد Migration 14 أظهر 17 جدولًا وRLS enabled على 17. يوجد 28 policy. Security Advisor يعرض خمس INFO لجداول fail-closed بلا سياسات؛ Health Advisor نظيف. لا توجد بيانات تشغيلية أو Agent principals بعد.
- الدوران `trader_eye_backend` و`trader_eye_runtime` ما زالا `NOLOGIN`; هذا مقصود حتى يتم provision آمن لكلمة مرور/secret خارج المحادثة. لذلك لم ينفذ authenticated Cloud Core write/read أو replay smoke test.
- لا يمكن إغلاق Account Risk Ledger qualification دون MT5 terminal وحساب وسيط فعلي لتأكيد loss-side tick value وmargin semantics، واختبار cost/gap/correlation model على خصائص العقود الحقيقية. لا يتم تخمين هذه القيم أو تحويلها إلى defaults.


## OHLC Replay and deterministic analysis — implementation evidence

- أضيف OHLCBar بعقد زمني UTC وOHLC validation ووقت capture ومصدر broker وحقول tick/real volume كما أبلغ بها MT5.
- يدعم MT5 adapter قراءة الشموع المغلقة فقط عبر copy_rates_range؛ يتم استبعاد الشمعة الجارية. فشل API (None) لا يتحول إلى تاريخ فارغ.
- SQLiteOHLCBarStore يخزن البيانات محليًا بـWAL/FULL، بمفتاح account+symbol+timeframe+open time. إعادة قراءة آخر شمعة تتجاهل اختلاف capture timestamp فقط، بينما أي تغيير فعلي في OHLC/spread/volume يُعامل كتعارض immutable.
- replay_bars يرفض التكرار والترتيب غير الصحيح والفواصل الزمنية غير المتوافقة، ويعرض الفجوات كـUNCLASSIFIED_SESSION_GAP لعدم وجود broker session calendar.
- price_action.py لا يؤكد swing إلا بعد إغلاق آخر شمعة في نافذة التأكيد؛ التقارير تستخدم close-time وليس open-time لتجنب look-ahead.
- technical.py ينتج RSI/MACD/ATR/Bollinger/Stochastic. regime.py يستخدم Wilder ADX وATR/efficiency/breakout metrics. عتبات regime لا تُفعل افتراضيًا؛ يلزم ضبط per-series عبر TRADER_EYE_REGIME_THRESHOLDS_JSON.
- Windows Agent يدمج OHLC ingestion والتحليل في snapshot وسجل محلي. أضيف Cloud OHLC batch sender وaccount-scoped repository وmigration رقم 13؛ migration مطبقة على الإنتاج، لكن Cloud Core لم ينشر بعد، لذلك لا يوجد authenticated cloud ingestion proof.
- أحدث CI موثق على SHA 1bb56bf4003c88fe084645e4e9d30dde06703163: 292 passed. هذه اختبارات deterministic fixtures وليست تأهيلًا لوسيط حقيقي.


## تنفيذ 2026-12-25 — Red Team remediation

- `main` HEAD: `99881dfac4b559bfb316bc09892ce97bbb74b45b` (تحديث توثيق ومواءمة اسم Migration؛ آخر كود اجتاز CI على `147e10234d54f8cab4469e6c57c24631171e9103`).
- CI: `292 passed`; Ruff, Mypy, distributions and Cloud Core image build all succeeded. Empty PostgreSQL 17 rebuild, 17-table RLS/grant verification, and two-Agent plus unmapped-principal isolation tests succeeded.
- Security and Package Check also succeeded on the same HEAD.
- Migration 14 is applied to production. `trader_eye_backend` and `trader_eye_runtime` remain NOLOGIN; runtime is no longer a member of backend. No per-Agent LOGIN principal or `agent_principals` mapping has been provisioned, and no runtime credential or broker account has been configured.
- Database connection isolation is a partial mitigation, not full Cloud Core host-compromise containment; per-Agent process/secret isolation remains open.
- No Cloud Core deployment, authenticated production write/read, Windows Agent/MT5 qualification, or Demo trading acceptance has been completed.


## Production migration 14 follow-up (2026-12-25)

- Supabase migration history confirms version `20261225015257` (`enforce_database_principal_account_isolation`) is applied.
- Live catalog query confirms 17/17 tables in `trader_eye` have RLS enabled; `agent_principals` exists and is empty.
- `trader_eye_backend` and `trader_eye_runtime` are both NOLOGIN, non-superuser, and non-BYPASSRLS. No per-Agent LOGIN role exists yet.
- The only Railway project currently visible is `energetic-clarity`, containing `MY-TWIN-PRO`; it is a MyTwin deployment and is not to be repurposed for Trader Eye. A dedicated Trader Eye Railway project/service is still required.
- CI, Security, and Package Check were all successful on code commit `147e10234d54f8cab4469e6c57c24631171e9103` (292 tests). Later documentation-only commits have not triggered workflow runs.

- Main HEAD بعد مواءمة اسم Migration: `99881dfac4b559bfb316bc09892ce97bbb74b45b`. التغيير الأخير لا يغيّر SQL المطبق؛ يعالج تطابق اسم ملف migration مع version المسجل في قاعدة الإنتاج. لم تُشغّل بوابات CI على هذا التغيير الوثائقي/الاسمي وحده؛ آخر كود اجتازها هو `147e10234d54f8cab4469e6c57c24631171e9103`.


## Current verified baseline — 2026-12-25 (post-commit refresh)

- GitHub `main` HEAD: `933bd61e05f65ecba8d149c938bb1dfea52b2f87`. CI, Security, and Package Check workflow run 286 all completed successfully on this exact SHA.
- CI job log confirms Ruff formatting/lint, mypy, distribution build, Cloud Core container build, and `292 passed` pytest tests. The separate Empty PostgreSQL migration rebuild job completed successfully: all 14 migrations were applied to a disposable PostgreSQL 17 database, schema/RLS/least-privilege checks passed, and the two-principal account-isolation script passed.
- Production Supabase migration history reports all 14 migrations, ending at `20261225015257`. Catalog inspection reports 17/17 tables with RLS enabled. `agent_principals` has zero rows. `trader_eye_backend` and `trader_eye_runtime` are both NOLOGIN, NOSUPERUSER, NOBYPASSRLS; runtime is not a member of backend.
- Five Security Advisor INFO findings remain: `agent_principals`, `analysis_runs`, `execution_events`, `execution_intents`, and `system_events` have RLS enabled with no policies. These are closed-by-default tables; retain the posture unless a reviewed access requirement proves otherwise. Health Advisor returned no findings.
- No production Agent LOGIN/mapping, Cloud Core deployment, authenticated production write/read/replay smoke test, Windows device qualification, or MT5 broker qualification has been demonstrated. Do not treat the CI isolation test as a production runtime test.
- Branch-protection status could not be read through the connected GitHub integration (HTTP 403); therefore this report makes no claim that `main` is protected. Verify in repository Settings with an account that has administration visibility.
- This refresh supersedes earlier status statements in this document that said CI had not run on `933bd61` or that migration 14 was not applied. Earlier entries remain as dated history, not current state.


## Agent onboarding implementation — 2026-12-25

- Added `scripts/provision_agent_principal.py`: operator-run per-Agent PostgreSQL LOGIN provisioning with deterministic role naming, account-binding row in `agent_principals`, explicit least-privilege role attributes, dedicated database URL, and random 384-bit HMAC key. It refuses conflicting Agent/account mappings and refuses overwriting an existing local secret bundle.
- Added `tests/unit/test_agent_provisioning.py` for identity validation, role-name derivation, TLS/pooler rejection, and safe URL construction. Latest CI at `bbd96280198251a4adf3fc97e4546728cfd079be`: 302 tests passed; Ruff, Mypy, package build, Cloud Core Docker build, empty PostgreSQL rebuild, 17-table/28-policy verification, and agent-a/agent-b/unmapped-principal isolation all passed. Security and Package Check also succeeded on this exact SHA.
- Added `docs/36_AGENT_PROVISIONING.md` with operator steps and acceptance gates. Generated secrets are written locally under `.secrets/`, now gitignored; no credentials are stored in the repository.
- Created separate Railway project `trader-eye-cloud-core` and empty `cloud-core` service, with Dockerfile and readiness configuration. GitHub source is staged on `main`; no deployment, compute instance, or secret variables have been activated. Staged patch ID: `47c7a40b-3d2a-4fba-8a73-009cf6ccccc7` (confirm the exact current patch in Railway before activation).
- Not yet run: real Supabase Agent LOGIN provisioning, Railway sealed-variable configuration, first Cloud Core deployment, authenticated production snapshot/bar ingestion, Windows Credential Manager setup, and Demo MT5 smoke tests. User is preparing the Demo account independently.
- MT5 remains READ_ONLY; no live or Demo order-send capability was enabled.


## Current verified baseline — 2026-12-26 (Stage A closure)

- GitHub `main` code baseline: `c23c5ea82c7382a3a80de0da27cc1f258a3d5800`.
- CI workflow run #344 (`51997416440`) completed successfully on this SHA. Both jobs passed: Quality gates (changed-file formatting, Ruff lint, Mypy, unit/integration tests, distributions, Cloud Core container build) and Empty PostgreSQL migration rebuild (all migrations, schema/RLS/least-privilege verification, and two-principal account isolation).
- Package Check workflow run #344 (`51997416452`) completed successfully: wheel/source archive build and distribution-content verification.
- Security workflow run #344 (`51997416979`) completed successfully: repository-history secret scan and installed dependency audit.
- All three required workflows completed with conclusion `success` on the same code SHA. Stage A acceptance criteria are met for the verified code baseline.
- This evidence does not establish branch-protection configuration; repository settings access previously returned HTTP 403. It also does not establish production Supabase runtime onboarding, Windows/MT5 qualification, broker-data WFO/OOS, Demo execution, or profitability.
- Trading remains READ_ONLY. No production migration, Cloud Core deployment, paid resource, or order execution was initiated.


## Unified decision pipeline — implementation baseline 2026-12-26

- Code SHA: `9775b2e9a9908d038dc4b431f48b24974a635efc`.
- CI #408: Quality gates success؛ Ruff formatting/lint، Mypy، `350 passed`، distributions، وCloud Core image build نجحت.
- Empty PostgreSQL migration rebuild: success؛ كل migrations أعيد تطبيقها، schema/RLS/least-privilege verification وعزل principals نجحت.
- Package Check #408: success. Security #408: success (secret scan + dependency audit).
- Added fail-closed `decision_pipeline.py`, broker-owned Windows runtime evaluation entry point, trusted injected cost-profile boundary, and append-only SQLite decision trace with account/decision-bound tamper-evident chain.
- Stage B remains IN_PROGRESS: no calibrated JustMarkets cost profiles or session calendar are configured; main does not load cost profiles, so runtime candidate evaluation is intentionally blocked. Full analysis/MTF/news orchestration and actual Windows/MT5 qualification are still open.
- No production migration, Cloud Core deployment, paid resource, Demo order, or Live order was activated. READ_ONLY remains mandatory.


## Stage B implementation refresh — 2026-12-26

- Current code SHA: `5a6ee9d872fbc1e93afaf820b90c563c2d086a97`.
- CI #423 (`52012273354`): success. Ruff changed-file formatting, Ruff lint, Mypy, `360 passed`, distributions, and Cloud Core container build all passed.
- Empty PostgreSQL migration rebuild passed. Package Check #423 and Security #423 also passed on the same SHA.
- Added a pinned local broker-evidence registry loader and Windows Agent environment wiring. The loader validates the full JSON file SHA-256, per-profile source IDs/hash, UTC validity windows, broker server, symbol, account currency, and calibrated cost terms.
- Refactored broker profiles to contain only cost terms; live entry/stop/target, volume, quote, spread, point/tick/tick-value data are assembled from the current candidate and broker snapshot. No fake JustMarkets profile values are committed.
- Added `ReadOnlyAgentRuntime.evaluate_analyzed_candidate`: local calibrated regime calculation, independent-school scenario synthesis, MTF alignment, qualified event-feed gate, model-version derivation, then the unified decision pipeline.
- Stage B remains IN_PROGRESS. Real broker calibration/session evidence is not loaded; AI/news provider adapters and actual Windows/MT5 qualification remain open. WFO/OOS cannot be claimed without real broker historical data.
- READ_ONLY remains enforced. No production migration, Cloud Core deployment, paid resource, Demo order, or Live order was activated.


- Follow-up verification on commit `93347c64c0ef9476bef72e3792f6a4c71fb74442`: CI #427 (`52012711193`), Package Check #427 (`52012711225`), and Security #427 (`52012711198`) all completed successfully. CI confirms `361 passed`, Ruff formatting/lint, Mypy, distribution build, Cloud Core image build, and empty PostgreSQL rebuild. Added a runtime test proving the analysis orchestrator refuses to evaluate without per-symbol/timeframe regime calibration.


## تحديث 2026-12-27 — إغلاق تكامل التحليل والـAudit داخل الكود

- تم بناء وربط Ollama وFinnhub Economic Calendar adapters، مع qualification افتراضي مغلق للمصادر الخارجية. Finnhub token يمكن تخزينه في Windows Credential Manager.
- أضيفت ست مدارس تحليل حتمية مع regime compatibility، ويظل LLM استشاريًا ولا يدخل في independent quorum.
- `evaluate_configured_candidate` يربط مزودي التحليل، تقويم الأحداث، MTF من bar store، والـunified decision pipeline. كل الفريمات المهيأة مطلوبة قبل التأهيل.
- `DecisionTrace.analysis_evidence_json` يحفظ scenario وMTF وevent reports داخل SQLite append-only hash chain، إضافة إلى market/bar/risk/cost evidence.
- أضيفت اختبارات adapter وrecovery وMTF، واختبار end-to-end ببيانات fixtures يثبت trace دائمًا قابلًا للتحقق. CI #512: 387 passed، وQuality/Package/Security/empty PostgreSQL rebuild كلها success.
- أضيفت أداتان محليتان: `scripts/collect_justmarkets_evidence.py` و`scripts/qualify_mt5_readonly.py`.

**لا تزال المرحلة B غير مغلقة تشغيليًا:** لم تُشغّل اختبارات Windows/MT5 على جهاز المستخدم، ولم تُجمع بيانات JustMarkets الحقيقية أو تُراجع، ولم يُحمّل cost profile أو session calendar مؤهل، ولم يتم live smoke test لـOllama/Finnhub أو WFO/OOS. يظل READ_ONLY ولا يوجد order execution.
