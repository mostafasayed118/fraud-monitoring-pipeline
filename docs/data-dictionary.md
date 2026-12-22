# قاموس بيانات Fraud Monitoring

## قواعد عامة

- `step` في PaySim يمثل دلو ساعة محاكاة، لا لحظة دقيقة. `event_time` هو بداية الدلو: وقت بداية محاكاة ثابت عند منتصف ليل UTC موثق في إعدادات المشروع، زائد `step - 1` ساعة. لا يدعى ترتيب داخل الساعة، ووقتا الوصول والمعالجة منفصلان عنه.
- اليوم يحسب كالتالي: `day = floor((step - 1) / 24) + 1`.
- ساعة اليوم تحسب كالتالي: `hour_of_day = mod(step - 1, 24)`.
- لا يوجد معرف معاملة في PaySim. `transaction_key` مفتاح بديل يعرّف سجلا في نسخة مصدر ثابتة واحدة، لا معاملة أعمال عبر نسخ مستقلة: SHA-256 للنص `paysim|<بصمة CSV المستخرج>|<رقم الصف>` بترميز UTF-8، ورقم الصف يبدأ من 1 لصفوف البيانات دون سطر العنوان. ملف مصدر جديد يعني إعادة بناء كاملة موثقة، لا دمج هوية.
- أعمدة الأرصدة تحفظ في Bronze للتوثيق والمطابقة فقط، ولا تنتقل إلى خصائص القواعد أو النموذج.
- `isFraud` هدف تقييم فقط، ولا يستخدم في درجة الخطورة التشغيلية.
- `isFlaggedFraud` لا يستخدم خاصية أو قاعدة.

## أعمدة المصدر PaySim

| العمود | النوع | المعنى | الاستخدام |
|---|---|---|---|
| `step` | integer | ساعة المحاكاة، من 1 إلى 743 | وقت الحدث والتقسيم الزمني |
| `type` | text | CASH_IN أو CASH_OUT أو DEBIT أو PAYMENT أو TRANSFER | بعد نوع المعاملة وإشارة خطورة |
| `amount` | numeric | مبلغ المعاملة بوحدة المحاكاة | مبلغ الحقيقة وإشارة المبلغ |
| `nameOrig` | text | حساب المرسل | مفتاح حساب المرسل |
| `oldbalanceOrg` | numeric | رصيد المرسل قبل المعاملة | Bronze فقط، ممنوع في التنبؤ |
| `newbalanceOrig` | numeric | رصيد المرسل بعد المعاملة | Bronze فقط، ممنوع في التنبؤ |
| `nameDest` | text | حساب المستقبل | مفتاح حساب المستقبل وتاريخ المستقبل |
| `oldbalanceDest` | numeric | رصيد المستقبل قبل المعاملة | Bronze فقط، ممنوع في التنبؤ |
| `newbalanceDest` | numeric | رصيد المستقبل بعد المعاملة | Bronze فقط، ممنوع في التنبؤ |
| `isFraud` | integer | 1 للاحتيال و0 لغيره | تقييم وتدريب فقط |
| `isFlaggedFraud` | integer | علم قاعدة المحاكاة | توثيق فقط، ممنوع في التنبؤ |

## Bronze

### `bronze.raw_transactions`

الحبة: صف واحد كما وصل من مصدر PaySim.

| العمود | النوع | القاعدة |
|---|---|---|
| `ingest_id` | text | معرف كل وصول، فريد |
| `batch_id` | text | معرف دفعة الجلب الحتمي |
| `delivery_seq` | integer | تسلسل إعادة التسليم داخل الدفعة |
| `source_system` | text | قيمة ثابتة `paysim` |
| `source_file_sha256` | text | بصمة ملف المصدر |
| `source_row_number` | bigint | رقم الصف داخل ملف المصدر |
| `ingested_at` | timestamptz | وقت وصول الصف إلى Bronze |
| أعمدة PaySim الأحد عشر | كما في المصدر | تحفظ بلا تعديل |

Bronze إلحاقي فقط، فيستطيع استقبال المكرر والمتأخر فعلا. المفتاح الفريد: `batch_id + source_row_number + delivery_seq`. إعادة تشغيل نفس الدفعة بنفس المعرف لا تدخل شيئا. إعادة تسليم في دفعة جديدة تدخل Bronze، وإزالة التكرار تحدث في Silver على `transaction_key`. نسب الدفعة لا يكتب فوقه بصمت: `batch_id` في الصف هو دفعة أول وصول، وكل وصول لاحق صف جديد بمعرفه.

### `bronze.pipeline_batches`

الحبة: دفعة جلب واحدة. الأعمدة: `batch_id` الحتمي و`source_system` و`source_file_sha256` و`step` و`status` و`rows_received` و`rows_inserted` و`rows_rejected` و`amount_total` و`started_at` و`completed_at` و`error_message`. سلوك إعادة المحاولة: نفس `batch_id` يعني نفس الدفعة ولا إدخال مكرر.

البيانات المتأخرة: يعاد حساب الخصائص والتنبيهات من خطوة الصف المتأخر فصاعدا، وتحدث التنبيهات بـ upsert مع `updated_at`، ولا تكرر أبدا.

### `bronze.raw_events`

الحبة: حدث واحد من مولد الأحداث الاصطناعي.

يحمل `event_id` و`event_time` و`ingested_at` و`payload` بصيغة JSONB. يبقى منفصلا عن PaySim، ولا تستخدم أنماطه لقياس فعالية كشف الاحتيال.

## Silver

### `silver.stg_transactions`

الحبة: معاملة PaySim واحدة نظيفة.

| العمود | النوع | القاعدة |
|---|---|---|
| `transaction_key` | text | مفتاح حتمي فريد |
| `batch_id` | text | آخر دفعة جلبت الصف |
| `source_record_id` | text | بصمة الملف ورقم الصف |
| `event_time` | timestamptz | وقت محاكاة مشتق من `step` |
| `processing_time` | timestamptz | وقت معالجة الصف في Silver |
| `step` | integer | ساعة المحاكاة |
| `day` | integer | يوم المحاكاة |
| `hour_of_day` | integer | من 0 إلى 23 |
| `transaction_type` | text | نوع موحد |
| `amount` | numeric | أكبر من أو يساوي صفر |
| `origin_account_id` | text | من `nameOrig` |
| `destination_account_id` | text | من `nameDest` |
| `is_fraud_label` | boolean | هدف تقييم فقط |
| `is_in_core_scope` | boolean | صحيح للأيام 1 إلى 30 |

لا تنتقل أعمدة الأرصدة و`isFlaggedFraud` إلى Silver التشغيلي. تبقى في Bronze فقط. `is_fraud_label` للتقييم والتدريب فقط: نماذج التقييم منفصلة التبعيات في dbt عن نماذج الدرجة التشغيلية، وقائمة الخصائص المسموحة صريحة، فلا يعتمد المنع على انضباط المطور.

## Gold

### `gold.dim_account`

الحبة: حساب واحد. يستخدم في دور المرسل والمستقبل.

| العمود | النوع | القاعدة |
|---|---|---|
| `account_key` | text | مفتاح بديل ثابت |
| `account_id` | text | معرف الحساب من المصدر |
| `account_prefix` | text | أول حرف، C أو M |
| `first_seen_step` | integer | أول ظهور في البيانات |
| `last_seen_step` | integer | آخر ظهور في البيانات |

لا ندعي أن الحساب عميل أو تاجر إلا بقدر ما يثبته البادئ ونوع المعاملة. مستقبلو PAYMENT يبدأون بـ M، لكن لا نبني بعد تاجر منفصلا في النسخة الأولى. `first_seen_step` و`last_seen_step` وصفية فقط محسوبة على كامل البيانات وتحمل معلومة مستقبلية، ممنوع استخدامها في خصائص لحظة التقييم؛ حالة المستقبل الجديد تشتق من القطع التاريخي وحده.

### `gold.dim_time`

الحبة: ساعة محاكاة واحدة.

الأعمدة: `date_key` و`event_time` و`step` و`day` و`hour_of_day` و`is_night`.

تعريف الليل في النسخة الأولى: `hour_of_day` من 0 إلى 7، مع توثيق أنه تعريف تحليلي قابل للمراجعة على فترة التحقق.

### `gold.dim_transaction_type`

الحبة: نوع معاملة واحد.

الأعمدة: `transaction_type_key` و`transaction_type` فقط. لا عمود مشتق من التسميات في البعد التشغيلي؛ ملاحظة أن الاحتيال ظهر في نوعين تبقى في توثيق الاستكشاف.

### `gold.fact_transactions`

الحبة: معاملة واحدة داخل النطاق الأساسي أو خارجه مع علم النطاق.

| العمود | النوع | القاعدة |
|---|---|---|
| `transaction_key` | text | مفتاح فريد |
| `date_key` | text | يربط بـ `dim_time` |
| `origin_account_key` | text | يربط بـ `dim_account` |
| `destination_account_key` | text | يربط بـ `dim_account` |
| `transaction_type_key` | text | يربط بـ `dim_transaction_type` |
| `amount` | numeric | مبلغ المعاملة |
| `is_fraud_label` | boolean | تقييم فقط |
| `is_in_core_scope` | boolean | الأيام 1 إلى 30 |

### `gold.feat_destination_history`

الحبة: معاملة واحدة، وخصائص مستقبلها محسوبة من ساعات مكتملة سابقة فقط.

| العمود | النوع | القاعدة |
|---|---|---|
| `transaction_key` | text | مفتاح فريد |
| `destination_prior_rows` | integer | معاملات سابقة للمستقبل قبل الساعة الحالية |
| `destination_prior_amount` | numeric | مجموع مبالغ سابقة للمستقبل |
| `destination_prior_24h_rows` | integer | معاملات المستقبل في آخر 24 ساعة مكتملة |
| `destination_prior_24h_amount` | numeric | مجموع آخر 24 ساعة مكتملة |
| `destination_first_seen` | boolean | صحيح إذا كان `destination_prior_rows = 0` |
| `amount_percentile_by_type_train` | numeric | موقع المبلغ داخل توزيع نوعه في التدريب |
| `is_night` | boolean | ساعة اليوم من 0 إلى 7 |

لا تستخدم معاملات الساعة الحالية الأخرى في خصائص معاملة داخل نفس الساعة، لأن ترتيبها داخل الساعة غير معروف. التعريفات الدقيقة: الصفوف السابقة هي `step` أصغر قطعا من الحالي، ونافذة 24 ساعة هي الخطوات من `s-24` إلى `s-1`، ويحسب تاريخ المستقبل من كل أنواع المعاملات الواصلة إليه. غياب التاريخ يعني صفرا للعدد والمجموع. `amount_percentile_by_type_train` مئوي تجريبي من توزيع التدريب وحده ويعاد استخدامه للتحقق والاختبار دون إعادة ملاءمة، وغيابه يعالج بسياسة موثقة لا بقيمة مخترعة.

قائمة الخصائص المسموحة للنموذج: المبلغ ونوع المعاملة وعلم الليل وخصائص تاريخ المستقبل السابقة فقط. ممنوع: المعرفات و`step` و`day` والأرصدة والتسميات وتواريخ `dim_account`. جداول مرجعية موثقة بالإصدار تحمل عتبات المبلغ المجمدة من أيام 1 إلى 20 وأوزان القواعد، وتبنى العتبات مرة واحدة حتى لشريحة الخطوة 2.

### `gold.fact_alerts`

الحبة: درجة تنبيه واحدة لمعاملة واحدة واستراتيجية تسجيل واحدة وإصدار واحد. الدرجة تحسب كل ساعة، وقائمة التنبيهات المرتبة تنشر عند إغلاق اليوم، لأن أعلى 100 يتغير كل ساعة.

| العمود | النوع | القاعدة |
|---|---|---|
| `alert_key` | text | مفتاح فريد |
| `transaction_key` | text | المعاملة المنبه عليها |
| `rule_set_version` | text | إصدار مجموعة الإشارات |
| `risk_score` | numeric | من 0 إلى 100 |
| `risk_band` | text | low أو medium أو high أو critical |
| `signal_amount` | boolean | إشارة المبلغ |
| `signal_first_seen_destination` | boolean | إشارة مستقبل جديد |
| `signal_night` | boolean | إشارة الليل |
| `scoring_strategy` | text | rules أو model أو combined |
| `created_at` | timestamptz | وقت إنشاء التنبيه |
| `updated_at` | timestamptz | وقت آخر تحديث بسبب بيانات متأخرة |
| `disposition` | text | فارغ في النسخة الأولى، أو قيمة محاكاة موثقة |

المفتاح الفريد: `transaction_key + scoring_strategy + rule_set_version`. الميزانية معامل تقييم لا هوية تنبيه، فالمعاملة نفسها قد تدخل أعلى 100 وأعلى 500 معا.

### `gold.fact_alert_selection`

الحبة: معاملة مختارة في تشغيل تقييم واحد وميزانية واحدة. الأعمدة: `evaluation_run_id` و`transaction_key` و`scoring_strategy` و`strategy_version` و`alert_budget` و`rank_in_day` و`simulation_day` و`is_selected`. المفتاح الفريد: `evaluation_run_id + transaction_key + scoring_strategy + alert_budget`. كسر التعادل حتمي: الدرجة تنازليا ثم المبلغ تنازليا ثم `transaction_key` تصاعديا.

### `gold.fact_scores`

الحبة: درجة واحدة لمعاملة ومسجل وإصدار، لكل المسجلين: قواعد ونموذج وجمع. هذا هو عقد المقارنة الموحد، ودرجات النموذج التفصيلية تبقى في `fact_model_scores`. الجمع معرف كمتوسط الرتب المئوية اليومية.

لا نخترع إغلاق محلل. إذا أضيفت قرارات مراجعة محاكاة، يوثق مصدرها في اسم العمود والتوثيق.

### `gold.fact_model_scores`

الحبة: درجة نموذج واحدة لمعاملة واحدة وإصدار نموذج واحد.

الأعمدة: `transaction_key` و`model_name` و`model_version` و`score` و`score_rank_in_day` و`scored_at` و`training_period` و`feature_set_version`.

المفتاح الفريد: `transaction_key + model_name + model_version`.

### `gold.agg_fraud_hourly`

الحبة: ساعة محاكاة واحدة.

الأعمدة: `date_key` و`transactions` و`fraud_labels` و`fraud_rate` و`alerts` و`alert_precision` و`alert_recall` و`flagged_amount` و`fraud_amount_caught`.

### `gold.agg_fraud_daily`

الحبة: يوم محاكاة واحد.

الحبة الحقيقية: يوم × مسجل × ميزانية. نفس مؤشرات الساعة مجمعة يوميا مع `scoring_strategy` و`strategy_version` و`alert_budget`. التجميع الساعي عرض view لا جدول مخزن.

### `gold.dq_results`

الحبة: نتيجة اختبار جودة واحد في تشغيل واحد.

الأعمدة: `run_id` و`batch_id` و`test_name` و`table_name` و`status` و`failed_rows` و`checked_at` و`details`.

## اختبارات الجودة الإلزامية

- فرادة `transaction_key`.
- عدم فراغ المفاتيح والوقت والنوع والمبلغ والحسابين.
- `amount >= 0`.
- `step` بين 1 و743 في Bronze وGold، والتقييم الأساسي يرشح أيام 1 إلى 30.
- أنواع المعاملات ضمن القيم الخمس المعروفة.
- علاقات الحقيقة بالأبعاد سليمة.
- إعادة نفس الدفعة لا تغير أعداد Bronze أو Silver أو Gold أو التنبيهات.
- مطابقة عدد صفوف المصدر مع Bronze، وتفسير أي فرق في Silver وGold.
- لا أعمدة أرصدة في جداول الخصائص أو النموذج، ومدخلات النموذج ضمن قائمة الخصائص المسموحة فقط.
- التسميات صالحة، وعضوية الحسابات في البعد سليمة، ونسب الدفعات صالح.
- حذف صفوف الخطوة `s` فصاعدا لا يغير خصائص الخطوة `s`.
- التسليم المكرر والمتأخر يتصرف كما هو موثق.
- مجاميع المبالغ تطابق، لا أعداد الصفوف فقط.
- إعادة التشغيل تعطي مفاتيح ودرجات مطابقة.
- Gold يحتفظ بكل الصفوف مع `is_in_core_scope`، وكل تقييم يرشح عليه.
