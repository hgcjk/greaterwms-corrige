# 问题单

学习过程中发现的问题记在这里。**17 条已于 2026-12-27 16:23（巴黎时间） 修改**；011 第 3 点见 022。每条问题单末尾有“修正版”一节：修改前实测、解决方案、验证。

每条问题单包含：现象、原因（带源码行号）、修改方案、避坑点、验证步骤。所有结论都要能在源码里找到行号。

| 编号 | 标题 | 涉及文件 | 状态 | 修复时间 |
|---|---|---|---|---|
| [001](001-orderrelease-no-feedback.md) | 生成拣货单后界面没有任何提示，欠货时操作员会误以为全部分配成功 | `dn/views.py`、`templates/src/pages/outbound/dn.vue` | 已修复 | 2026-12-27 16:23 |
| [002](002-warehouse-multiple-leaks-openid.md) | 仓库下拉框接口不需要登录，会把所有仓库的 openid（访问钥匙）返回给任何人 | `warehouse/views.py`、`templates/src/layouts/MainLayout.vue` | 已修复 | 2026-12-27 16:23 |
| [003](003-upload-init-deletes-all-tenants.md) | 初始化上传商品时清空了所有账号的 7 个商品字典 | `uploadfile/views.py` | 已修复 | 2026-12-27 16:23 |
| [004](004-fifo-by-id-after-move.md) | 出库分配库位按记录 id 排序，移过库的老货反而排到后面（伪先进先出） | `dn/views.py`、`stock/views.py` | 已修复 | 2026-12-27 16:23 |
| [005](005-staff-checkcode-no-nine.md) | 新增员工的随机验证码永远不含 9，且可能不足 4 位 | `templates/src/pages/staff/stafflist.vue` | 已修复 | 2026-12-27 16:23 |
| [006](006-rename-admin-staff-breaks-login.md) | 管理员员工改名后管理员可能无法登录（推断，待实测） | `userlogin/views.py`、`staff/` | 已修复 | 2026-12-27 16:23 |
| [007](007-success-toast-after-error.md) | 后端报错时前端仍弹"成功"提示（推断，待实测） | `utils/my_exceptions.py`、`axios_request.js`、各页面 | 已修复 | 2026-12-27 16:23 |
| [008](008-data-validate-false-positive.md) | data_validate 会误拒含 select / script 的正常文字 | `utils/datasolve.py` | 已修复 | 2026-12-27 16:23 |
| [009](009-goods-tag-cross-tenant.md) | 商品标签接口查入库明细没按 openid 过滤，可能读到别的仓库数据（目前无前端调用） | `goods/views.py` | 已修复 | 2026-12-27 16:23 |
| [010](010-back-order-stock-overwrite.md) | 生成拣货单时欠货总数被覆盖；欠货单补扣可接单在特定顺序下算错 | `dn/views.py`、`stock/views.py` | 已修复 | 2026-12-27 16:23 |
| [011](011-partial-pick-stock-mismatch.md) | 少拣时待拣数算错；PDA 少拣会让货凭空消失（推断） | `dn/views.py`、`app/src/pages/dn/PickingList.vue` | 已修复（第 3 点见 022） | 2026-12-27 16:23 |
| [012](012-cyclecount-tcode-and-double-count.md) | 动态盘点行缺 t_code、重复计数、账面只记本次，提交会串行 | `asn/views.py`、`cyclecount/views.py` | 已修复 | 2026-12-27 16:23 |
| [013](013-manual-cyclecount-cross-tenant.md) | 手动盘点跨仓库删除和读取任务，同库位多批只剩一批 | `cyclecount/views.py` | 已修复 | 2026-12-27 16:23 |
| [014](014-stock-move-side-effects.md) | 移库后源库位不标空，不写流水、不更新盘点清单 | `stock/views.py` | 已修复 | 2026-12-27 16:23 |
| [015](015-relativedelta-day-deletes-drafts.md) | 查列表 / 下载时按错误日期真删除空草稿单（`day=1` 应为 `days=1`） | `asn/views.py`、`dn/views.py` | 已修复 | 2026-12-27 16:23 |
| [016](016-dn-detail-duplicate-stocklist.md) | 可接单为负时保存出库明细会建出重复总账行（推断） | `dn/views.py` | 已修复 | 2026-12-27 16:23 |
| [017](017-back-order-code-collision.md) | 欠货单号规则不同，流水号到 9 后跨日期并导致重号 | `dn/views.py` | 已修复 | 2026-12-27 16:23 |
| [018](018-openid-as-token.md) | openid 等于永久登录凭证 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [019](019-permissions.md) | 后端权限恒为通过 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [020](020-websocket-auth.md) | WebSocket 不验证身份 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [021](021-draft-cleanup.md) | 空草稿清理放在查询接口里 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [022](022-short-pick-back-order.md) | 少拣是否自动补欠货单 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [023](023-batch-expiry.md) | 没有批次和效期 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [024](024-role-labels.md) | 中文界面改管理员名字后无法登录（新发现） | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [025](025-transactions.md) | 库存变更没有事务 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [026](026-cyclecount-difference.md) | 盘点差异算错、已完成的盘点被改写 | 见问题单 | 已修复 | 2026-12-27 17:25 |
| [027](027-pda-errors-i18n.md) | PDA 报错仍提示成功；新提示缺其他语言 | 见问题单 | 已修复 | 2026-12-27 17:25 |

---

## 修正记录（2026-12-27 16:23（巴黎时间））

**谁做的**：代码修改和自动测试由 Claude（AI）在我的要求下完成。

**测试结果**：`regression_tests/` 共 27 个测试。原版有 25 个不通过，修改后全部通过；另外 2 个（完整入库 100 / 出库 60 流程、错误码约定）改前改后都通过。运行：

```
python manage.py test regression_tests
```

### 升级旧数据库的两条命令

升级旧数据库时，在项目根目录执行：

```
python manage.py migrate
python manage.py repair_stock --apply
```

- 第一条加上单号唯一约束。
- 第二条修正旧数据。去掉 `--apply` 只列出问题，不写入。

### 修改时额外发现并修复的 3 个问题
1. 欠货单部分行有货时，无货的行会卡住（记在 001）。
2. 还有未发货订单时，库存总账行会被删掉（记在 010）。
3. PDA 逐行拣多种商品，发货时漏掉先拣完的商品（记在 011）。

### 行号
各问题单上半部分的行号对应原版源码，即本仓库的第一个提交。

---

## 第二轮修正记录（2026-12-27 17:25（巴黎时间））

**谁做的**：Gemini 写了 018～023、025～027 的初版；Claude 审查后补上缺失的数据库迁移、修正漏洞和误改、发现并修复 024，并完成测试。

**测试**：`regression_tests/` 现有 53 个测试，全部通过。
- 第一轮的 27 个都保留。因为 018 改了登录方式，测试改用登录令牌；`test_015_*` 按 021 的决定调整。
- 新测试在第一轮的代码上跑过：018、021、023～027 的问题都能复现；019、022 依赖新接口，旧代码上没有对应功能可跑。

**数据库**：新增 5 个迁移，执行 `python manage.py migrate` 即可。

**已知限制**：各问题单末尾的"限制和没做的部分"。
