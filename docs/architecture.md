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
    F --> S[Unified fact_scores]
    S --> T[Alert selection by budget]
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
- Streaming اختياري على أحداث المولد فقط، والمولد خارج الخطوات 2 إلى 5.
- الدرجة كل ساعة والقائمة المرتبة تنشر عند إغلاق اليوم. الميزانية مرشح اختيار لا جزء من هوية التنبيه.
- التسجيل مقصور على TRANSFER وCASH_OUT، والدرجة مستمرة بمكوّن مبلغ مئوي حتى لا يقرر كسر التعادل وحده أعلى 100.
- Bronze إلحاقي يستقبل المكرر والمتأخر، وإزالة التكرار في Silver، وإعادة الحساب من خطوة المتأخر فصاعدا.
- v1 القابلة للنشر تنتهي عند الخطوة 4، وما بعدها ممتد قابل للحذف دون فشل v1.

## نموذج العلاقات

```mermaid
erDiagram
    DIM_ACCOUNT ||--o{ FACT_TRANSACTIONS : origin
    DIM_ACCOUNT ||--o{ FACT_TRANSACTIONS : destination
    DIM_TIME ||--o{ FACT_TRANSACTIONS : occurs_at
    DIM_TRANSACTION_TYPE ||--o{ FACT_TRANSACTIONS : classified_as
    FACT_TRANSACTIONS ||--|| FEAT_DESTINATION_HISTORY : has_features
    FACT_TRANSACTIONS ||--o{ FACT_ALERTS : raises
    FACT_TRANSACTIONS ||--o{ FACT_MODEL_SCORES : scored_by
    DIM_TIME ||--o{ AGG_FRAUD_HOURLY : summarized_by_hour
```

## حدود الثقة والتسريب

- Bronze يحتفظ بأعمدة الأرصدة للتوثيق فقط.
- Silver التشغيلي وGold والخصائص لا تحمل أعمدة الأرصدة.
- `isFraud` لا يدخل درجة القواعد، ويستخدم في التدريب والتقييم فقط.
- خصائص المستقبل تحسب من ساعات مكتملة سابقة فقط.
- عتبات المبلغ وأوزان الإشارات تضبط على التدريب والتحقق، ولا تعدل بعد رؤية الاختبار.
- بيانات المولد لا تخلط مع PaySim في قياس فعالية الكشف.
- قائمة خصائص مسموحة صريحة، ونماذج تقييم منفصلة التبعيات عن نماذج الدرجة، ولا أعمدة مشتقة من التسميات في أبعاد Gold.
