# Trader Eye — إعداد مزودي التحليل والأخبار (Windows / READ_ONLY)

## ما أصبح موجودًا في الكود

- `DeterministicSchoolProvider`: مدارس Price Action، Trend/Momentum، Bollinger Volatility Breakout، Fibonacci Retracement، SMC Liquidity Sweep، وRange Mean Reversion. تعتمد على شموع MT5 المغلقة فقط، وتنتج `AgentEvidence` مع evidence IDs وinvalidation levels وlimitations. لا تدّعي احتمالات معايرة أو ربحية.
- `OllamaEvidenceProvider`: تكامل HTTP فعلي مع Ollama المحلي عبر `/api/chat`، مع JSON output contract وفحص اتجاه مستوى الإبطال. أي نتيجة غير صالحة تتحول إلى ABSTAIN.
- `FinnhubEconomicCalendarProvider`: تكامل اقتصادي عبر Finnhub `calendar/economic`. يربط country/currency بالرموز المطلوبة، يحفظ توقيت الحدث UTC، ويحوّل التأثير غير المعروف إلى HIGH احترازيًا.
- `build_analysis_provider_bundle`: يركب المزودين داخل Windows Agent، ويمررهم إلى `ReadOnlyAgentRuntime`.
- `evaluate_configured_candidate`: نقطة التشغيل الموحدة التي تجمع المدارس، مصدر الأحداث، وأدلة MTF قبل قرار النظام. لا يوجد إرسال أو تعديل أو إغلاق أوامر.

## Ollama المحلي

لا يحتاج إلى API key خارجي، لكنه يحتاج تشغيل Ollama وتثبيت نموذج محلي مناسب على جهاز Windows. لا يتم تنزيل نموذج أو تشغيل خدمة تلقائيًا من التطبيق.

متغيرات البيئة الاختيارية:

- `TRADER_EYE_OLLAMA_MODEL`: اسم النموذج المثبت محليًا.
- `TRADER_EYE_OLLAMA_URL`: افتراضيًا `http://127.0.0.1:11434/`.
- `TRADER_EYE_OLLAMA_SCHOOL`: اسم المدرسة التحليلية للمراجعة اللغوية.
- `TRADER_EYE_OLLAMA_QUALIFIED=true`: لا تضبطه إلا بعد اختبار النموذج والإصدار ومخرجات JSON محليًا.

الاتصال عبر HTTP مسموح فقط إلى localhost/127.0.0.1؛ أي endpoint بعيد يجب أن يستخدم HTTPS. مخرجات LLM استشارية فقط، ولا تتحكم في المخاطر أو الحجم أو الحساب أو تنفيذ الأوامر. لا يتم اعتبار عدة مخرجات من النموذج نفسه مصادر مستقلة.

## Finnhub Economic Calendar

المزود اختياري ويحتاج رمز API من حساب يملكه المشغل. راجع شروط الترخيص والاستخدام والحدود الحالية بنفسك قبل تأهيله؛ لا يفترض المشروع أن الخطة مجانية أو أن استخدامها التجاري مسموح.

احفظ الرمز في Windows Credential Manager بدل وضعه في Git أو المحادثة:

```powershell
python -m trader_eye_agent.secret_store set finnhub-economic-calendar
```

بعد التحقق من صلاحية الحساب، مصدر البيانات، شروط الاستخدام، المنطقة الزمنية، واختبار الاستجابة:

```powershell
$env:TRADER_EYE_FINNHUB_QUALIFIED = "true"
```

من دون الرمز أو علامة التأهيل، يعيد مزود الأحداث حالة UNQUALIFIED؛ وتصبح Event Risk = UNKNOWN، وبالتالي لا يمكن أن يتأهل المرشح. لا يتم إخفاء الأحداث ذات الدولة غير المعروفة؛ يتم تطبيقها احترازيًا على كل الرموز المطلوبة. التأثير غير المعروف يتحول إلى HIGH.

## مدارس التحليل وقيود الاستقلال

المدارس الحتمية الأربع هي خوارزميات مستقلة في طريقة التحليل، لكنها تستخدم نفس OHLC broker feed؛ لذلك لا تمثل أربع مصادر سوق مستقلة. تحفظ كل مدرسة قيد مصدر OHLC المشترك. لا يوجد استخدام لـTick Volume بوصفه centralized volume أو footprint أو delta.

- Price Action: confirmed swings وBOS/CHOCH؛ لا يعيد رسم pivot قبل تأكيده.
- Trend/Momentum: EMA وMACD histogram وRSI.
- Volatility Breakout: إغلاق خارج Bollinger envelope.
- Fibonacci: impulse من swing مؤكد مع retracement داخل نطاق 38.2%–61.8%.\n- SMC Liquidity Sweep: sweep لقمة/قاع مؤكد ثم إغلاق يعيد السعر داخل المستوى؛ ليس footprint أو order-flow.\n- Range Mean Reversion: extreme خارج Bollinger مع RSI متطرف؛ لا يُسمح به إلا في regime = RANGING.

كل مدرسة تتوقف/تمتنع عند غياب الدليل أو مستوى إبطال صحيح. لا يُسمح للـLLM بتصنيع invalidation أو تحويل نتيجة غير صالحة إلى إشارة.

## MTF من بيانات الوسيط

يقرأ runtime السلاسل المحفوظة في SQLite والمقيدة بالحساب والرمز والفريم. الفريمات تأتي من `TRADER_EYE_BAR_TIMEFRAMES`، والافتراضي الحالي `M5,M15,H1`. يتطلب بناء كل تقرير 35 شمعة مغلقة على الأقل. الاتجاه مشتق من EMA/MACD/RSI، ثم يمر عبر `evaluate_multi_timeframe`؛ لا توجد majority voting. فريم مفقود أو قديم أو متعارض أو محايد يمنع التأهيل.

## حالة الاختبار وحدود التشغيل

اختبارات CI تستخدم fake HTTP responses وOHLC fixtures؛ وهي تثبت عقد التكامل والتحقق، ولا تثبت أن Ollama أو Finnhub يعملان على حسابات المشغل أو أن شروط Finnhub تمت مراجعتها. يلزم smoke test على Windows قبل ضبط flags إلى true.

الـWindows Agent يبقى READ_ONLY. لا يتم إنشاء TradeProposal تلقائيًا من النص أو من LLM. استدعاء `evaluate_configured_candidate` لا يرسل أوامر، ويظل قرار `ELIGIBLE_FOR_DEMO_REVIEW` مراجعة فقط، وليس إذن تنفيذ.

## اختبار Windows/MT5 الفعلي

بعد تثبيت المشروع على جهاز Windows وفتح حساب JustMarkets Demo في MT5:

```powershell
python -m pip install -e ".[mt5,windows-secrets]"
python scripts/qualify_mt5_readonly.py --symbols "EURUSD,GBPUSD,USDJPY" --timeframes "M5,M15,H1" --days 30
```

السكربت يختبر اتصال terminal، تطابق server/account currency، مواصفات الرمز، quote، تاريخ الشموع المغلقة، ثم shutdown/reinitialize والتحقق من ثبات هوية الحساب. لا يرسل أوامر تداول ولا يتضمن login في التقرير.

نجاح هذا السكربت يثبت اتصالًا وقراءة وإعادة تهيئة محلية فقط. لا يثبت استعادة terminal crash أو network outage أو Windows sleep/resume؛ هذه تمارين يدوية على جهاز المشغل وتُوثق نتائجها منفصلة. لا أستطيع تشغيلها بدلًا من الجهاز الفعلي من بيئة GitHub.

## حدود التغطية الحالية — لا تُعامل كمدارس منفذة

النسخة الحالية تحتوي على المدارس الست المذكورة فقط. لا تدّعي تنفيذ Wyckoff أو Elliott Wave أو TPO/Profile أو Footprint/Delta؛ هذه تحتاج قواعد مستقلة وبيانات مناسبة، وخصوصًا لا يمكن اشتقاق TPO أو order-flow delta من OHLC وtick volume وحدهما.

Finnhub adapter الحالي هو Economic Calendar للأحداث المجدولة، وليس خدمة headlines/breaking-news أو تحليل مفاجآت اقتصادية. توقيت الحدث المرسل UTC، بينما حداثة الـfeed في البوابة تقاس بوقت الجلب المحلي؛ يجب مراجعة مصدر التحديث والترخيص قبل إعلان qualification.

Ollama يسجل اسم النموذج المهيأ في `model_version`، ولا يثبت digest غير قابل للتغيير تلقائيًا. يجب تثبيت model tag/digest ومراجعة النموذج على Windows قبل ضبط `TRADER_EYE_OLLAMA_QUALIFIED=true`. وحتى بعد ذلك لا يدخل LLM في quorum المستقل؛ دوره استشاري ومدقق فقط.
