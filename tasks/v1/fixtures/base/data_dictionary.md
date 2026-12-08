# 数据字典（云杉科技经营库）

| 表 | 字段 | 含义 |
|---|---|---|
| customers | customer_id / name / region / channel / segment / signup_date | 客户档案。region/channel 仅作参考，分析以订单字段为准 |
| products | product_id / name / category / list_price_cents | 产品与目录价（分） |
| orders | order_id / customer_id / order_date / amount_cents / discount_cents / status / region / channel | 订单主表；amount 为折后金额；status ∈ paid / refunded / partial_refund |
| order_items | order_id / product_id / qty / unit_price_cents | 订单明细（金额单位：分） |
| refunds | refund_id / order_id / refund_date / refund_cents / reason | 退款记录；refund_date 为退款发生日 |

补充说明：
- 订单金额 amount_cents 为折后金额（明细金额之和 − discount_cents）。
- 退款可能发生在下单次月，甚至 12 月初（属于 11 月订单的跨月退款）。
- 所有日期均为 TEXT，格式 `YYYY-MM-DD`，可直接用 `LIKE '2026-11%'` 或 `BETWEEN` 过滤。
