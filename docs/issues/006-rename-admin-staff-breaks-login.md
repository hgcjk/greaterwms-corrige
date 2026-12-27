# 006 管理员员工改名后，管理员账号可能无法登录（推断，待实测）

- 发现时间：2026-12-20（写第 2 讲时读源码发现）
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待实测）
- 涉及文件：`userlogin/views.py:26`、`staff/serializers.py`（`StaffUpdateSerializer`）、`templates/src/pages/staff/stafflist.vue`

## 推断的现象
在"员工"页面把类型为"管理员"的那一行改名（例如 test01 → test01a），之后用 test01 + 密码登录，接口报 500 错误，界面登录失败。

## 原因（源码推断）
- 登录时用"员工名 = 账号名"找管理员员工：`staff.objects.filter(openid=..., staff_name=str(user_detail.name)).first().id`（`userlogin/views.py:26`）。
- 员工修改接口允许改 `staff_name`（`StaffUpdateSerializer`），前端没有对 Admin 行禁用编辑。
- 改名后 `.first()` 返回 `None`，`None.id` 抛 AttributeError。

## 验证步骤（实测前不要下结论）
1. 注册一个测试账号 t2。
2. 员工页面把 t2 那一行（管理员）改名为 t2x。
3. 退出，用 t2 + 密码登录，看是否失败；后端日志是否有 `'NoneType' object has no attribute 'id'`。
4. 测完把员工名改回 t2。

## 修改方向
登录时用 `staff_type='Admin'` + openid 找管理员，而不是靠名字；或禁止修改 Admin 行的名字。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
**已实测，推断成立**：员工改名后登录报 `'NoneType' object has no attribute 'id'`。

## 解决方案
- `userlogin/views.py:26-27`：按“管理员类型 + 本仓库”找；有同名的优先，否则取最早的管理员。一个管理员都没有时返回提示，不再报 500。
- `MainLayout.vue:1000`：登录后用员工 id 查类型，不再用名字查（否则改名后这里也会出错）。

## 验证
`test_006_*`（登录接口）。
