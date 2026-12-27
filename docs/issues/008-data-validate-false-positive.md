# 008 data_validate 会误拒含 select / script 的正常文字

- 发现时间：2026-12-20（写第 3 讲时读源码发现）
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待改）
- 涉及文件：`utils/datasolve.py:5-13`（以及同文件里同样写法的其他校验函数），被几乎所有 serializers 引用

## 现象
任何字段内容只要**包含** "script" 或 "select"（不分大小写），保存时都会报 "Bad Data can‘not be store"。例如 Description、Manuscript、Selected、Preselect。

## 原因（已核实）
`re.findall(r'script', str(data), re.IGNORECASE)` 和 `re.findall(r'select', ...)` 只要找到子串就拒绝，没有判断是不是真正的攻击。

## 修改方向
- SQL 注入：Django ORM 已经参数化处理，不需要这条黑名单。
- 网页脚本注入：应在前端显示时转义（Vue 的 `{{ }}` 默认就会转义），而不是在入库时按子串拒绝。
- 如果仍想保留，至少改为匹配 `<script` 这样的完整标记。

## 验证
新建商品单位 "Description" 能成功保存，界面正常显示。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
“Description” 被拒绝。

## 解决方案
- `utils/datasolve.py:5` 新增 `has_script_tag()`，只拦 `<script` 标签；去掉对 select 的拦截。5 个校验函数都改用它。

## 验证
`test_008_*`：4 个正常单词能保存，3 种 script 标签写法仍被拒绝。
