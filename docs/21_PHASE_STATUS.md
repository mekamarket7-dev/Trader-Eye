# Phase Status and Evidence

آخر تحديث: 2026-12-24  
الفرع المعتمد: `main` فقط  
آخر إصدار اجتاز بوابات CI/Package/Security: `a178a60dcb794ffa59efbb04c35d99b0419fa883`

## الترتيب التنفيذي المعتمد

| الترتيب | المسار | الحالة الحالية | ما يمنع الإغلاق |
|---:|---|---|---|
| 1 | Account Risk Ledger | IN_PROGRESS — حساب حتمي لمخاطر الحساب، risk-day state دائم، cash-flow-adjusted HWM، ربط runtime بسياسة Ed25519، pre-trade assessment مرتبط بنفس policy version، وbroker-calculated hypothetical margin من MT5 | تأهيل tick value لكل وسيط/رمز/عملة، correlation/concentration، تكاليف/فجوات/انزلاق، وربط assessment بتدفق التنفيذ واختبار دورة فعلية مستمرة |
| 2 | Cloud Core ↔ Supabase | IN_PROGRESS — PostgreSQL adapter خاص، صلاحيات backend محدودة، RLS، HMAC account-bound ingress، sequence ضد replay، Windows HTTPS sender، وliveness/readiness probes تتحقق من least privilege | إنشاء runtime LOGIN role، حفظ الأسرار في Cloud Core، نشر API خلف TLS ingress، وإجراء write/read smoke test حقيقي |
| 3 | Broker Reconciliation | IN_PROGRESS — مطابقة intents/orders/deals/positions، MT5 position identifier، تقرير محلي durable، full-history opt-in مع cache، وimmutable intent creation timestamp مع legacy backfill | تأهيل "All History" فعليًا على حساب الوسيط، broker-side intent tag، ومصالحة تشغيلية على حساب حقيقي/تجريبي |
| 4 | Windows Agent continuity/recovery | IN_PROGRESS — supervised foreground loop كل 15 ثانية، bounded backoff، SQLite WAL journal، risk-day store، history cache، sequence store، Task Scheduler bootstrap، وWindows Credential Manager secret-store adapter | تنفيذ Task Scheduler على جهاز Windows، sleep-resume/crash drills، وتأكيد Credential Manager/MT5 فعليًا |
| 5 | Risk Authority gates | IN_PROGRESS — Ed25519 policy verification، offline signer utility، Windows policy installer، policy version binding، AccountRiskState، وassessment يرفض stale/mismatched/SAFE_HOLD state ويشترط MT5 hypothetical margin calculator | policy issuer API/approval/distribution، ربط assessor بتدفق التنفيذ، تشغيل دورة policy→ledger→assessment على MT5 فعلي، kill-switch operator workflow، واستكمال حدود المحفظة |
| 6 | Demo Execution | NOT STARTED — لا يوجد order send/modify/close | لا يبدأ قبل إغلاق P0 في المسارات 1–5 واجتياز demo-only acceptance وموافقة المالك |
| 7 | Market Intelligence ومدارس التحليل | NOT STARTED | بيانات سوق موثقة، quality/replay، regime engine، مدارس تحليل قابلة للقياس، no-lookahead |
| 8 | Multi-AI Orchestration | NOT STARTED | typed agent protocol، model gateway، timeout/fallback/cost governor، prompt-injection defenses وabstention |
| 9 | Strategy Lab والتعلم المنضبط | NOT STARTED | backtest/OOS/walk-forward، cost/slippage، experiment registry، promotion/rollback |
| 10 | المساعد الشخصي والصوت والمكالمات | NOT STARTED | command authorization، text/voice، مزود اتصالات مؤهل لمصر، نوافذ اتصال وخصوصية |
| 11 | لوحة التحكم والتشغيل الإنتاجي | NOT STARTED | dashboard، alerts، audit، signed installer/update، rollback، backups، runbooks وoperational acceptance |

## أدلة GitHub الحالية

- المستودع: `mekamarket7-dev/Trader-Eye`
- الفرع: `main`
- آخر commit اجتاز جميع البوابات: `0ddf0754a832a6b9c1461e7c07654b8fc3649292`
- GitHub CI: Ruff passed، mypy بلا أخطاء في 35 ملف مصدر، و159 اختبارًا ناجحًا.
- Package Check: success.
- Security: success، بما يشمل dependency audit وsecret scan.
- لا يعني نجاح CI أن MT5 أو Windows أو Supabase runtime قد تم تشغيلهم فعليًا.

## Account Risk Ledger وRisk Authority

- يحسب ledger: daily net PnL بعد فصل cash flows، daily loss، drawdown من cash-flow-adjusted high-water mark، margin utilization، stop risk للمراكز المفتوحة من executable liquidation quote، remaining daily capacity وdynamic new-trade budget.
- يقرأ Windows Agent `trade_tick_value_loss` من MT5 لحساب stop-loss risk. غياب القيمة ينتج صفرًا ويمنع التقييم بدل الرجوع إلى قيمة عامة غير مؤكدة.
- `SQLiteRiskDayStateStore` يحفظ UTC risk-day anchor وcash-flow-adjusted high-water mark في SQLite WAL، ويستخدم hash لحساب الحساب بدل تخزين المفتاح الأصلي.
- أول anchor وأي rollover يجب أن يحدثا ضمن 30 ثانية بعد منتصف الليل UTC. يفشل النظام إذا بدأ منتصف اليوم أو فاتت نافذة rollover. فجوة sampling تتجاوز 60 ثانية تجعل HWM غير صالح ويظل النظام SAFE_HOLD حتى إعادة تأهيل مستقلة.
- Windows Agent يتحقق من سياسة Ed25519 عبر `LocalPolicyCache` عند توفير `TRADER_EYE_POLICY_VERIFY_KEY_B64` وملف صالح؛ private key لا يصل إلى Windows. أداة الإصدار offline هي `scripts/sign_risk_policy.py` وتقرأ private key من secret environment للجهة المصدرة فقط؛ installer هو `python -m trader_eye_agent.policy_install`. السياسة مرتبطة بالحساب، لها expiry، وترفض تغيير policy identity أو account binding أو rollback/تكرار version.
- runtime يحول MT5 deals إلى ledger categories، يحسب `AccountRiskState` ويربطه بـ `policy_id` و`policy_version`. غياب policy أو history أو day anchor أو freshness يؤدي إلى SAFE_HOLD.
- pre-trade assessment لا يقبل أرقام daily loss/drawdown/open positions من proposal؛ يأخذها من AccountRiskState. كما يرفض ledger قديمًا أو مرتبطًا بإصدار سياسة مختلف، ويستخدم remaining risk budget ويحسب projected margin مع الهامش الحالي.
- SAFE_HOLD يعرض `null` للقياسات غير المتاحة بدل الإيحاء بأن المخاطر صفر، بينما new-trade budget يساوي صفرًا.
- الاختبارات المتخصصة: 21 لـ Account Risk Ledger، 9 لـ risk-day state، و19 لـ policy/pre-trade assessment.
- ما زال يلزم: margin estimate من MT5/الوسيط بدل إدخاله كحقل proposal، qualification للعملات والعقود، cross-asset correlation/concentration، تكاليف العمولة/السواب/الانزلاق والفجوات، واختبار فعلي على حساب محدد.

## Cloud Core وSupabase

- Supabase project: `sbgrzhvgahyxrsbthrid`، الحالة `ACTIVE_HEALTHY`، المنطقة `eu-west-1`.
- ثماني migrations منشورة، و15 جدولًا في schema خاص `trader_eye`; RLS enabled على جميع الجداول، والـ15 جدولًا حاليًا بلا بيانات تشغيلية.
- schema غير مكشوف عبر PostgREST. `anon` و`authenticated` لا يملكان schema usage.
- مجموعة `trader_eye_backend` هي NOLOGIN، ليست superuser، لا تتجاوز RLS، ولا تملك DELETE أو DDL أو صلاحية تنفيذ أوامر وسيط.
- Cloud Core يستخدم direct PostgreSQL TLS عبر `TRADER_EYE_DATABASE_URL` وليس service-role API key. HMAC ingress يربط كل agent بـ broker login/server/currency، ويتحقق من timestamp window وbody signature وmonotonic request sequence.
- Windows sender يوقّع body نفسه، يرفض redirect، ويحتفظ بالsequence في SQLite WAL.
- لم يُنشأ بعد `trader_eye_runtime` LOGIN role، ولم تُضبط database URL أو agent keys في runtime secret manager؛ لذلك لا يوجد authenticated write/read smoke test.
- Cloud Core API غير منشور بعد خلف TLS ingress مع network restrictions/rate limits/monitoring. يوجد Dockerfile مع CI image-build ناجح، لكن لا توجد عملية نشر أو runtime secrets بعد.

## Broker Reconciliation وWindows Agent

- `reconcile_broker_state` يطابق local intents مع active/historical orders وdeals وopen positions.
- الربط يعتمد على broker order ticket ثم MT5 `position_id` مع `position_identifier`؛ لا يفترض أن position ticket هو position identifier.
- local intents تحفظ `created_at_utc` بشكل immutable. قواعد البيانات القديمة تستعيده من أول `PREPARED` event؛ السجلات التي لا يمكن إثبات وقت إنشائها تبقى unverified وتمنع full-history completeness.
- unmatched/manual activity، duplicate tickets، unknown deal types، unresolved submissions، contradicted rejected intents، missing position identifiers أو incomplete evidence تؤدي إلى SAFE_HOLD. العثور على دليل لـSUBMISSION_UNKNOWN لا يغيّر state تلقائيًا؛ يتطلب guarded transition.
- full-history opt-in يستخدم `TRADER_EYE_HISTORY_START_UTC` و`TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true` بعد أن يتحقق المشغل يدويًا من "All History" وأقدم سجل في MT5. هذا operator attestation وليس إثباتًا آليًا من الوسيط.
- يعيد Windows Agent طلب history على فاصل افتراضي 60 ثانية ويخزن آخر نتيجة ناجحة في الذاكرة؛ الحساب والمراكز والأوامر والquotes تتحدث كل 15 ثانية.
- supervisor يعمل في foreground، يعيد المحاولة بـbounded exponential backoff، ويحافظ على journal المحلي إذا فشل Cloud sync. لم يتحول بعد إلى Windows Service ولم تُجرَ crash/reboot/sleep-resume drills.
- لا يوجد حتى الآن تنفيذ broker order send/modify/close.

## الحالة الفعلية والقيود

- لم يتم تشغيل MetaTrader 5 على Windows فعلي للمشروع من خلال هذه الجلسة؛ لا توجد بيانات وسيط حقيقية مؤكدة.
- لم يتم إجراء authenticated Supabase write/read من Cloud Core runtime.
- لم يتم provision لسياسة مخاطر موقعة؛ إذا لم توجد سياسة صالحة، يعرض runtime SAFE_HOLD.
- لا تُفعّل `TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true` إلا بعد تحقق يدوي من تاريخ الحساب بالكامل.
- لا يوجد Demo أو Live execution. لا توجد صلاحية للتداول الحقيقي، ولا يتم الانتقال إلى Live تلقائيًا.
- كل المستندات والخطط تصف التصميم؛ الإثبات هو الاختبار أو التشغيل الفعلي فقط.
