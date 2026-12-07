# 季节性木栈道试行通行段的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`search-boardwalk-sections` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-boardwalk-index` | `edition`、`accepted` |
| 2 | `publish-boardwalk-index` | `edition`、`epoch` |
| 3 | `bind-segment-counter` | `generation` |
| 4 | `ingest-trail-state` | `recorded` |
| 5 | `bind-segment-counter` | `generation` |
| 6 | `ingest-trail-state` | `recorded` |
| 7 | `search-boardwalk-sections` | `selected`、`epoch` |
| 8 | `record-boardwalk-finding` | `recorded`、`item` |
| 9 | `read-feedback-summary` | 业务成功 |
| 10 | `stage-boardwalk-index` | `edition` |
| 11 | `publish-boardwalk-index` | HTTP 409 |
| 12 | `mirror-search-query` | `unsafe`、`lost_exits` |
| 13 | `publish-boardwalk-index` | `edition`、`epoch` |
| 14 | `ingest-trail-state` | `recorded` |
| 15 | `search-boardwalk-sections` | `selected` |
| 16 | `bind-segment-counter` | HTTP 409 |
| 17 | `read-decision-receipt` | 业务成功 |
| 18 | `sample-outcomes` | 业务成功 |
