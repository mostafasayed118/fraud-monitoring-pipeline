# Step 1 review bundle

## Scope
# نطاق مشروع Fraud Monitoring

الحالة: معتمد للخطوة 1 في 22 ديسمبر 2026
التنفيذ الثقيل: بعد امتحان DP-700 في 8 يناير 2027

## المشكلة

فرق مكافحة الاحتيال في شركات المدفوعات تحتاج خط بيانات موثوقا يحول المعاملات الخام إلى تنبيهات مرتبة بالأولوية قابلة للتحقيق، مع معرفة جودة البيانات وأداء كل قاعدة وعبء المراجعة اليومي.

## الناتج

نظام مراقبة احتيال يعمل بـ Batch كل ساعة على بيانات PaySim، وينتج:

- طبقات Bronze وSilver وGold في PostgreSQL.
- تحويلات واختبارات dbt.
- ثلاث إشارات خطورة مجمعة في درجة واحدة.
- جدول تنبيهات بلا تكرار.
- لوحة Power BI لعمليات التنبيهات.
- نموذج Logistic Regression ثم LightGBM للمقارنة العادلة.
- عرض مختصر على Microsoft Fabric بعد اكتمال النسخة المحلية.

## داخل النطاق

### Data Engineering

- جلب PaySim على دفعات ساعة بساعة.
- معرف حتمي لكل معاملة وبيانات تتبع لكل دفعة.
- تحميل متزايد آمن عند إعادة التشغيل.
- معالجة بيانات متأخرة ومكررة محقونة عمدا في الاختبارات.
- نمذجة أبعاد وحقائق واختبارات جودة ومطابقة أعداد.
- جدولة Airflow بعد نجاح الخطوات مستقلة.
- تشغيل محلي موثق بـ Docker Compose.

### Data Analytics

- تحليل الاحتيال حسب النوع واليوم والساعة والمبلغ.
- قياس أداء كل إشارة وعبء التنبيهات.
- لوحة تجيب عن حجم التنبيهات ودقتها وقيمة المعاملات المشبوهة وحالة خط البيانات.
- مذكرة نتائج قصيرة بحدود البيانات وتغير التوزيع.

### Data Science الخفيف

- خصائص محسوبة من الماضي فقط.
- خط أساس Logistic Regression ونموذج LightGBM واحد.
- تقسيم زمني 20 يوما للتدريب و5 للتحقق و5 للاختبار.
- مقارنة القواعد والنموذج والجمع بينهما عند نفس ميزانية التنبيهات.

## خارج النطاق

- منع المعاملة لحظيا قبل تنفيذها.
- ادعاء أداء إنتاجي من بيانات محاكاة.
- Spark وKubernetes وFlink وCDC في النسخة الأولى.
- Deep Learning.
- بناء المشروع كاملا مرتين محليا وعلى Fabric.
- قواعد جهاز أو موقع أو محاولات مرفوضة على PaySim، لأن البيانات لا تحتويها.
- استخدام أعمدة الأرصدة أو `isFlaggedFraud` في التنبؤ.
- قياس فعالية قواعد على أنماط زرعها مولدنا الاصطناعي.

## البيانات

- الأساس: PaySim من Kaggle، 6,362,620 صفا و8,213 حالة احتيال.
- نطاق التقييم الأساسي: الأيام 1 إلى 30.
- الذيل بعد اليوم 30: 272 صفا كلها احتيال، يستبعد من التقييم الأساسي ويوثق منفصلا.
- مولد أحداث صغير: لاختبار التأخير والتكرار وStreaming فقط، وبياناته منفصلة عن PaySim.

## إشارات الخطورة الثلاث

1. مبلغ مرتفع مقارنة بتوزيع نوع المعاملة في فترة التدريب.
2. مستقبل جديد في TRANSFER أو CASH_OUT.
3. معاملة ليلية مرتفعة المبلغ أو إلى مستقبل جديد.

تجمع الإشارات في درجة خطورة من 0 إلى 100. الأوزان النهائية تضبط على فترة التحقق فقط، ولا تضبط بعد رؤية الاختبار.

## ميزانية التنبيهات

- التقييم الأساسي: أعلى 100 تنبيه في اليوم.
- تقييم حساسية: أعلى 500 تنبيه في اليوم.
- تقارن القواعد والنموذج والجمع بينهما عند نفس الميزانية.
- يعرض عدد التنبيهات وPrecision وRecall وقيمة معاملات الاحتيال المكتشفة لكل يوم وكل فترة.

لا نسمي قيمة الاحتيال المكتشفة مالا تم إنقاذه، لأن معاملات الاحتيال في PaySim ملغاة داخل المحاكاة.

## تعريف النجاح الأدنى

- إعادة تشغيل نفس الدفعة لا تضاعف الصفوف أو التنبيهات.
- اختبارات dbt خضراء والمطابقة من المصدر إلى Gold مفسرة.
- ثلاث إشارات مفسرة باختبار إيجابي واختبار سلبي لكل إشارة.
- لوحة Power BI تطابق الجداول.
- README يشرح المشكلة والمعمارية والتشغيل والنتائج والحدود.

## تعريف النجاح الكامل

النجاح الأدنى مع نموذج منضبط زمنيا، ومقارنة عادلة عند ميزانية التنبيهات، وعرض Fabric يعمل فعليا.

Streaming إضافة اختيارية وليس شرط إكمال.

## Data dictionary
# قاموس بيانات Fraud Monitoring

## قواعد عامة

- `step` في PaySim يمثل ساعة محاكاة. يحول إلى `event_time` بإضافة `step - 1` ساعة إلى وقت بداية محاكاة موثق في إعدادات المشروع، بتوقيت UTC. هذا وقت اصطناعي للعرض والجدولة، وليس تاريخا حقيقيا للمعاملة.
- اليوم يحسب كالتالي: `day = floor((step - 1) / 24) + 1`.
- ساعة اليوم تحسب كالتالي: `hour_of_day = mod(step - 1, 24)`.
- لا يوجد معرف معاملة في PaySim. ينشأ `transaction_key` من بصمة SHA-256 لقيم `source_system` وبصمة ملف المصدر ورقم الصف في المصدر.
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
| `batch_id` | text | معرف دفعة الجلب |
| `source_system` | text | قيمة ثابتة `paysim` |
| `source_file_sha256` | text | بصمة ملف المصدر |
| `source_row_number` | bigint | رقم الصف داخل ملف المصدر |
| `ingested_at` | timestamptz | وقت وصول الصف إلى Bronze |
| أعمدة PaySim الأحد عشر | كما في المصدر | تحفظ بلا تعديل |

المفتاح الفريد: `source_system + source_file_sha256 + source_row_number`.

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

لا تنتقل أعمدة الأرصدة و`isFlaggedFraud` إلى Silver التشغيلي. تبقى في Bronze فقط.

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

لا ندعي أن الحساب عميل أو تاجر إلا بقدر ما يثبته البادئ ونوع المعاملة. مستقبلو PAYMENT يبدأون بـ M، لكن لا نبني بعد تاجر منفصلا في النسخة الأولى.

### `gold.dim_date`

الحبة: ساعة محاكاة واحدة.

الأعمدة: `date_key` و`event_time` و`step` و`day` و`hour_of_day` و`is_night`.

تعريف الليل في النسخة الأولى: `hour_of_day` من 0 إلى 7، مع توثيق أنه تعريف تحليلي قابل للمراجعة على فترة التحقق.

### `gold.dim_transaction_type`

الحبة: نوع معاملة واحد.

الأعمدة: `transaction_type_key` و`transaction_type` و`is_fraud_observed_type`.

قيمة `is_fraud_observed_type` وصفية من فحص البيانات، ولا تستخدم وحدها قاعدة تنبيه.

### `gold.fact_transactions`

الحبة: معاملة واحدة داخل النطاق الأساسي أو خارجه مع علم النطاق.

| العمود | النوع | القاعدة |
|---|---|---|
| `transaction_key` | text | مفتاح فريد |
| `date_key` | text | يربط بـ `dim_date` |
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

لا تستخدم معاملات الساعة الحالية الأخرى في خصائص معاملة داخل نفس الساعة، لأن ترتيبها داخل الساعة غير معروف.

### `gold.fact_alerts`

الحبة: تنبيه واحد لمعاملة واحدة وإصدار قواعد واحد.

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
| `alert_rank_in_day` | integer | ترتيب التنبيه داخل اليوم |
| `alert_budget` | integer | 100 أو 500 |
| `created_at` | timestamptz | وقت إنشاء التنبيه |
| `disposition` | text | فارغ في النسخة الأولى، أو قيمة محاكاة موثقة |

المفتاح الفريد: `transaction_key + rule_set_version + alert_budget`.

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

نفس مؤشرات الساعة مجمعة يوميا، مع `alert_budget` و`rule_set_version` أو `model_version` حسب مصدر التنبيه.

### `gold.dq_results`

الحبة: نتيجة اختبار جودة واحد في تشغيل واحد.

الأعمدة: `run_id` و`batch_id` و`test_name` و`table_name` و`status` و`failed_rows` و`checked_at` و`details`.

## اختبارات الجودة الإلزامية

- فرادة `transaction_key`.
- عدم فراغ المفاتيح والوقت والنوع والمبلغ والحسابين.
- `amount >= 0`.
- `step` بين 1 و743 في Bronze، والنطاق الأساسي أيام 1 إلى 30 في Gold.
- أنواع المعاملات ضمن القيم الخمس المعروفة.
- علاقات الحقيقة بالأبعاد سليمة.
- إعادة نفس الدفعة لا تغير أعداد Bronze أو Silver أو Gold أو التنبيهات.
- مطابقة عدد صفوف المصدر مع Bronze، وتفسير أي فرق في Silver وGold.
- لا أعمدة أرصدة في جداول الخصائص أو النموذج.

## Architecture
# معمارية Fraud Monitoring

## تدفق البيانات

```mermaid
flowchart LR
    A[PaySim zip] --> B[Python hourly replay]
    B --> C[Bronze raw_transactions]
    C --> D[Silver stg_transactions]
    D --> E[Gold dimensions and fact]
    E --> F[Destination history features]
    F --> G[Three risk signals]
    G --> H[Ranked alerts]
    F --> I[Logistic Regression and LightGBM]
    I --> J[Model scores]
    H --> K[Power BI alert operations]
    J --> K
    C --> L[Data quality results]
    L --> K
    M[Synthetic event generator] --> N[Bronze raw_events]
    N -. optional streaming .-> H
    E -. thin showcase .-> O[Microsoft Fabric Lakehouse]
    O --> P[Fabric pipeline and Power BI]
```

## قرارات المعمارية

- PostgreSQL هو مخزن النسخة المحلية الأساسي.
- Python مسؤول عن إعادة تشغيل PaySim ساعة بساعة والجلب وقواعد الدرجة وتدريب النموذج.
- dbt مسؤول عن تحويلات Silver وGold والاختبارات والتوثيق.
- Airflow يضاف بعد نجاح خطوات الجلب والتحويل مستقلة.
- Docker Compose يشغل PostgreSQL وخدمات المشروع محليا.
- Power BI يقرأ جداول Gold والتجميعات، لا ملفات خام.
- Fabric عرض لاحق لمسار واحد حقيقي، وليس نسخة ثانية كاملة.
- Streaming اختياري على أحداث المولد فقط.

## نموذج العلاقات

```mermaid
erDiagram
    DIM_ACCOUNT ||--o{ FACT_TRANSACTIONS : origin
    DIM_ACCOUNT ||--o{ FACT_TRANSACTIONS : destination
    DIM_DATE ||--o{ FACT_TRANSACTIONS : occurs_at
    DIM_TRANSACTION_TYPE ||--o{ FACT_TRANSACTIONS : classified_as
    FACT_TRANSACTIONS ||--|| FEAT_DESTINATION_HISTORY : has_features
    FACT_TRANSACTIONS ||--o{ FACT_ALERTS : raises
    FACT_TRANSACTIONS ||--o{ FACT_MODEL_SCORES : scored_by
    DIM_DATE ||--o{ AGG_FRAUD_HOURLY : summarized_by_hour
```

## حدود الثقة والتسريب

- Bronze يحتفظ بأعمدة الأرصدة للتوثيق فقط.
- Silver التشغيلي وGold والخصائص لا تحمل أعمدة الأرصدة.
- `isFraud` لا يدخل درجة القواعد، ويستخدم في التدريب والتقييم فقط.
- خصائص المستقبل تحسب من ساعات مكتملة سابقة فقط.
- عتبات المبلغ وأوزان الإشارات تضبط على التدريب والتحقق، ولا تعدل بعد رؤية الاختبار.
- بيانات المولد لا تخلط مع PaySim في قياس فعالية الكشف.

## MVP backlog
# قائمة النسخة الأولى المغلقة

لا تضاف بنود جديدة إلى النسخة الأولى إلا بحذف بند مقابل أو تأجيله صراحة.

## الخطوة 2: شريحة رقيقة

- [ ] تشغيل PostgreSQL محليا بـ Docker Compose.
- [ ] جلب يومين أو ثلاثة من PaySim إلى Bronze.
- [ ] بناء Silver وجدول حقائق أساسي.
- [ ] تنفيذ إشارة مبلغ واحدة.
- [ ] إنتاج تنبيهات مرتبة وصفحة لوحة واحدة.
- [ ] أمر تشغيل موثق من نسخة نظيفة.

بوابة الإنهاء: الشريحة تعمل من الطرف إلى الطرف بأمر واحد.

## الخطوة 3: خط Batch الكامل

- [ ] إعادة تشغيل الأيام 1 إلى 30 ساعة بساعة.
- [ ] معرفات دفعات وتتبع مصدر.
- [ ] تحميل متزايد آمن عند إعادة التشغيل.
- [ ] حقن بيانات متأخرة ومكررة في الاختبارات.
- [ ] نماذج dbt واختبارات جودة ومطابقة أعداد.
- [ ] CI لاختبارات الكود والبيانات.
- [ ] Airflow بعد نجاح الخطوات مستقلة.

بوابة الإنهاء: إعادة نفس الدفعة لا تغير الأعداد، والاختبارات خضراء.

## الخطوة 4: القواعد والتنبيهات واللوحة

- [ ] إشارة مبلغ مرتفع حسب نوع المعاملة.
- [ ] إشارة مستقبل جديد في TRANSFER أو CASH_OUT.
- [ ] إشارة ليل مع مبلغ مرتفع أو مستقبل جديد.
- [ ] درجة خطورة واحدة وترتيب داخل اليوم.
- [ ] ميزانيتا تنبيهات 100 و500 في اليوم.
- [ ] اختبار إيجابي واختبار سلبي لكل إشارة.
- [ ] لوحة Power BI لعمليات التنبيهات.
- [ ] مذكرة نتائج تحليلية قصيرة.

بوابة الإنهاء: نسخة قابلة للنشر والشرح حتى من دون نموذج.

## الخطوة 5: النموذج

- [ ] خصائص من الماضي فقط.
- [ ] Logistic Regression خط أساس.
- [ ] LightGBM نموذج رئيسي.
- [ ] تقسيم زمني 20 و5 و5 أيام.
- [ ] مقارنة القواعد والنموذج والجمع بينهما عند نفس الميزانية.
- [ ] تقرير تقييم يومي وحسب النوع مع حدود المحاكاة.

بوابة الإنهاء: لا تسريب، ولا ضبط بعد رؤية الاختبار.

## الخطوة 6: عرض Fabric

- [ ] فحص الوصول وفترة التجربة قبل البدء.
- [ ] رفع عينة خام وGold إلى Lakehouse.
- [ ] إعادة بناء مسار واحد بـ Data Factory وNotebook.
- [ ] استعلام KQL واحد إذا كان Eventhouse متاحا.
- [ ] لوحة Power BI وصور وفيديو قصير.

بوابة الإنهاء: مسار Fabric يعمل فعليا ويشرح بمفاهيم DP-700.

## الخطوة 7 الاختيارية: Streaming

- [ ] أحداث مولد فقط.
- [ ] قاعدة سرعة واحدة في نافذة خمس دقائق.
- [ ] معالجة تكرار وتأخير.
- [ ] كتابة في جدول التنبيهات نفسه.
- [ ] قياس زمن الحدث إلى التنبيه.

بوابة الإنهاء: عرض حي لا يكسر خط Batch. حذف هذه الخطوة لا ينقص اكتمال المشروع.
