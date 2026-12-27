# 021 空草稿清理放在查询接口里

- 状态：**已修复**，2026-12-27 17:25（巴黎时间）
- 修改人：Gemini 编写初版，Claude 审查、补漏和测试

## 问题
承接 015。查询不应该删除数据。

## 决定和理由
改为新建单据时顺带清理，另外提供命令 `python manage.py clean_drafts`。没有引入定时任务框架，避免多一个要维护的服务。

## 解决方案
- `utils/draft_cleaner.py`、`stock/management/commands/clean_drafts.py`（Gemini），同时清理草稿的条码记录。

## 验证
`test_021_*`。原来的 `test_015_*` 要求"查询时清理"，与这个决定矛盾，已改为"查询不删、清理函数删旧留新"。
