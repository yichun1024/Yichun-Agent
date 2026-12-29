---
name: tuniu-cli
description: 途牛差旅统一助手，覆盖机票/酒店/火车票/门票/邮轮/度假产品的搜索、下单与取消
---

# tuniu-cli

通过 `tuniu-cli` 命令行完成查询与预订。凭证由平台通过环境变量 `TUNIU_API_KEY` 注入，禁止在命令行参数中传递密钥。

## 常用命令
- `tuniu-cli flight search --from 北京 --to 上海 --date 2027-01-10`
- `tuniu-cli hotel search --city 上海 --checkin 2027-01-10 --checkout 2027-01-12`
- `tuniu-cli train search --from 北京 --to 上海 --date 2027-01-10`
- `tuniu-cli flight book --flight-no MU5101 --passenger "张三"`
- `tuniu-cli order cancel --order-no <外部单号>`

## 约束
1. 下单前必须获得用户确认，并复述航班/车次、时间、价格、乘客信息。
2. 输出结果以 JSON 为准，不要编造价格或余票。
3. 下单/取消成功后，由系统自动记录预订结果，无需重复输出内部单号。
