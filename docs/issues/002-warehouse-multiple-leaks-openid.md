# 002 仓库下拉框接口泄露所有仓库的 openid

- 发现时间：2026-12-20，修订《功能总览》核实“多仓切换”时
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待改）
- 涉及文件：`warehouse/views.py:131-150`（`MultipleViewSet`）、`templates/src/layouts/MainLayout.vue`（`warehouseOptionsGet`、`warehouseChange`）

## 现象
顶部导航栏的仓库下拉框会列出服务器上所有账号的仓库，点击即可切换。

## 原因（已核实）
- `MultipleViewSet` 设置了 `authentication_classes = []`、`permission_classes = []`，不需要登录即可访问 `GET /warehouse/multiple/`。
- `get_queryset` 返回 `ListModel.objects.filter(is_delete=False)`，即**所有账号**的仓库，返回字段里包含 `openid`。
- 本系统的 `openid` 就是请求头 `token`，拿到它就能以该仓库身份调用全部接口（见地图第 0 节）。

## 修改方向（待阶段 4 细化）
1. 接口只返回 `warehouse_name` 等展示字段，不返回 `openid`；切换仓库改为“选择仓库后输入该仓库管理员账号密码登录”，由登录接口返回 openid。
2. 或者干脆按“一个服务器只服务一个公司”的部署方式，关闭跨账号列表。
3. 长期：把 openid 与登录 token 分离（真正的会话 token / JWT）。

## 验证
未登录状态下请求 `/warehouse/multiple/`，返回中不应再出现任何 openid。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
不带登录信息请求 `/warehouse/multiple/`，返回里有 openid。前端还会在只有一个仓库时自动把它存进浏览器。

## 解决方案
- `warehouse/serializers.py:23` 新增 `WarehousePublicSerializer`，只含 `id` 和 `warehouse_name`；`warehouse/views.py:156` 使用它，并去掉了这个接口的筛选功能。
- `templates/src/layouts/MainLayout.vue:1006`：不再从这个接口取 openid；登录后用 `warehouse/` 显示自己的仓库名。
- `MainLayout.vue:1031`：切换仓库改为清掉当前登录，用目标仓库的管理员账号重新登录。
- **使用上的变化**：员工第一次在新设备上登录，要手动填 openid（管理员在“查看我的 openid”里可以看到），所以登录框里的 openid 改为可编辑。

## 验证
`test_002_*`。浏览器实测：新访客的浏览器里 openid 为空；切换仓库后 openid 被清空并弹出密码登录框。

## 没有处理的部分
openid 仍然等于登录凭证，而且长期不变。把它换成会过期的 token 是更大的改造，这次没做。

> **2026-12-27 17:25（巴黎时间） 更新**：上面"没有处理的部分"已在 [018](018-openid-as-token.md) 处理。
