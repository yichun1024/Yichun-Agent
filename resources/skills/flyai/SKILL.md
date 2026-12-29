---
name: flyai
description: 备用机票/火车票搜索渠道，凭证通过 FLYAI_API_KEY 注入
---

# flyai

使用 `flyai` 命令进行机票与火车票比价搜索。

## 常用命令
- `flyai search-flight --from 北京 --to 成都 --date 2027-02-01`
- `flyai search-train --from 上海 --to 杭州 --date 2027-02-01`

## 约束
- 仅用于比价与查询，不直接下单。
- 结果需要与 tuniu-cli 结果按价格与时间归一化后比较。
