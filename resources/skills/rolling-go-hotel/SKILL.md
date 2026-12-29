---
name: rolling-go-hotel
description: 酒店搜索与预订渠道，多用户登录态隔离，凭证通过 RGH_TOKEN 注入
---

# rolling-go-hotel

使用 `rolling-go-hotel` 命令搜索和预订酒店。每次调用使用独立的用户工作目录，避免不同用户登录态互相污染。

## 常用命令
- `rolling-go-hotel search --city 上海 --checkin 2027-01-10 --checkout 2027-01-12`
- `rolling-go-hotel book --hotel-id H123 --room 大床房`

## 约束
- 不得与其它用户的会话共享 Cookie/Token 文件。
- 下单前确认入住人、房型、价格与取消政策。
