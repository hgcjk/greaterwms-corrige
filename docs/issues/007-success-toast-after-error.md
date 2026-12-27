# 007 后端报错时前端仍弹"成功"提示（推断，待实测）

- 发现时间：2026-12-20（写第 3 讲时读源码发现）
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待实测）
- 涉及文件：`utils/my_exceptions.py:13`、`templates/src/boot/axios_request.js:72-112`、各页面的 `.then` 成功提示（例：`templates/src/pages/goods/goodsunit.vue:338-346`）

## 推断的现象
在商品单位页新建一个后端会拒绝的单位（例如 "Description"，会被 data_validate 拒绝；或第 2 页已存在的同名单位），界面先弹红框显示错误原因，紧接着又弹绿色 "Success Create"。

## 原因（源码推断）
1. 后端出错时 HTTP 状态码也是 200（`my_exceptions.py:13`）。
2. 响应拦截器看到 `detail` 不等于 'success' 时弹红框，但之后仍 `return response.data`（`axios_request.js:72-112`），没有把它变成失败。
3. 页面的 `.then` 照样执行，弹出成功提示；`.catch` 只在网络错误时触发。

## 验证步骤
1. 商品单位页新建 "Description"，观察是否红框 + 绿框同时出现。
2. 数据库或刷新后的列表里不应出现 Description。

## 修改方向
拦截器在弹红框后 `return Promise.reject(response.data)`，让页面走 `.catch`；或后端 my_exceptions 保留原状态码。注意 issues/001 的 `detail: 'success'` 约定，改动时要一并考虑。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
**已实测，推断成立**：原版界面新建商品单位 “Description”，绿色 Success Create 和红色报错同时出现。

## 解决方案
- `templates/src/boot/axios_request.js:20` 新增 `getBusinessError()`，三个拦截器（`:102`、`:370`、`:514`）遇到业务错误就转成失败，页面走 `.catch`，只弹红框。
- 字段校验错误（只有 `status_code`、没有 `detail`）以前完全没有提示，现在也会显示。
- `:35`：没写 `.catch` 的请求由统一的监听弹出错误。
- 后端的 HTTP 200 约定没改，因为 PDA 端依赖它。

## 验证
`test_007_*`（后端约定）。浏览器实测：提交 `<script>` 只有红框，弹窗保留、不丢已填内容；提交 Description 只有绿框。

## 没有处理的部分
PDA 端（`app/`）自己处理返回值，这次没有改。

> **2026-12-27 17:25（巴黎时间） 更新**：上面"没有处理的部分"已在 [027](027-pda-errors-i18n.md) 处理。
