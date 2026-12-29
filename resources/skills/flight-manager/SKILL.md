---
name: flight-manager
description: 机票搜索与预订助手（备用机票渠道），凭证通过 FLIGHT_API_KEY 注入
---

# flight-manager

使用 `flight-manager` 命令查询与预订机票，作为 tuniu-cli 的备用渠道。

## 常用命令
- `flight-manager search --from 北京 --to 深圳 --date 2027-02-01`
- `flight-manager book --flight-no CZ3101 --passenger "张三"`

## 约束
- 优先使用 tuniu-cli；仅当用户指定或 tuniu-cli 不可用时使用本技能。
- 下单前复述关键信息并获得确认。
