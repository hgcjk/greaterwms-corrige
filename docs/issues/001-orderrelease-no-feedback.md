# 001 生成拣货单后没有任何提示，欠货时操作员会误以为全部分配成功

- 发现时间：2026-12-20，做 `02-ui-walkthrough.md` 进阶实验 2 时
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待改（计划在项目阶段 4 动手））
- 涉及文件：`dn/views.py`（后端）、`templates/src/pages/outbound/dn.vue`（前端）
- 讨论来源：发现问题，Claude 和 Gemini 各提了方案，本文是对照源码核实后的合并版

---

## 1. 现象

A00003 现有 20 件，其中 5 件在破损库位。新建 20 件的发货单 → 确认订单 → 点“生成拣货单”：
- 界面上**什么提示都没有**（成功、警告都没有）。
- 实际上系统只分配了 15 件，另外 5 件被拆成了一张新的欠货单。操作员不去“欠货订单”页签看，就会以为 20 件都安排好了。

## 2. 原因（已核实）

1. **后端返回 `{"detail": "success"}`**：单张释放 `dn/views.py:1514`，批量释放 `create` 在 `dn/views.py:1070` 同样如此。
2. **前端只在“没有 detail”时才弹成功**：`dn.vue` 的 `orderreleaseDataSubmit()`（约 1499 行）和批量的 `orderreleaseAllData()`（约 1477 行）里都写的是 `if (!res.detail) { notify('Success Release DN Code') }`。后端每次都带 `detail`，所以这个成功提示**永远不会出现**。
3. **全局拦截器会自动弹红框**：`templates/src/boot/axios_request.js:72-82`，`axiosInstanceAuth` 的响应拦截器里，只要返回里有 `detail` 且值 `!== 'success'`，就会先弹一个 1.5 秒的红色报错框。所以后端**不能**把欠货信息直接塞进 `detail`。
4. **后端完全没有把分配结果告诉前端**：哪件商品分了多少、欠多少、欠货单号是多少，都没有放进返回值。

## 3. 分配结果的几种情况（看 `DnOrderReleaseViewSet.update`，`dn/views.py:1077-1516`；批量 `create` 在 `:596-1070`，逻辑相同）

分配是**按明细行**进行的，每一行的可拣数量 `can_pick_qty = 现有 − 质检 − 锁货 − 破损 − 已分配`（`dn/views.py:1115`；批量入口在 `:667`）。最后按两个标记决定整单结果：`picking_list_label`（有没有分到货）和 `back_order_list_label`（有没有拆出欠货）。

| 情况 | 触发条件 | 源码位置 | 系统实际做了什么 | 应该给的提示 |
|---|---|---|---|---|
| A 全部分配 | 每行可拣 ≥ 需求 | `picking_list_label==1 且 back_order_list_label==0`（约 1490 行） | 原单进入“待拣货” | 绿色：已全部生成拣货单 |
| B 部分分配 | 至少一行可拣 > 0 但不够 | `picking_list_label==1 且 back_order_list_label==1`（约 1468-1489 行） | 原单该行数量改成已分配数，进入“待拣货”；缺口拆出新欠货单（状态 2，`back_order_label=True`） | 橙色：哪件商品需要多少、分到多少、欠多少，欠货单号 |
| C 整单可拣为 0（原单不是欠货单） | 所有行 `can_pick_qty == 0` | `picking_list_label==0 且 back_order_list_label==1`，`dn/views.py:1511` 把原单 `is_delete=True` | **原单号从列表消失**，全部数量转到一张新单号的欠货单 | 橙色/红色：可分配为 0，未生成拣货单，原单 DNxxxx 已转为欠货单 DNyyyy |
| D 欠货单再次释放仍为 0 | 原单本身是欠货单，且可拣为 0 | `dn/views.py:1413-1414` 直接 `continue`；两个标记都是 0，什么都没改 | 单据保持“新发货单”，但仍返回 `success` | 橙色：当前仍无可用库存，未生成拣货单 |

**核实时额外发现的两点**（Gemini 方案里没提到，改之前要再确认）：
- **欠货单再次释放时如果只够一部分，会再拆出一张新的欠货单**（约 1186-1230 行，`back_order_label is True` 的分支也会 `back_order_list.append(...)`）。所以 B 情况对普通单和欠货单都可能发生。
- **多行单据可能“混合”**：例如欠货单有 2 行，第 1 行有货、第 2 行可拣为 0。第 2 行走 `continue` 被跳过，但第 1 行让 `picking_list_label=1`，整单被置为“待拣货”，第 2 行明细却仍停在状态 2。这可能是一个“明细卡住”的隐藏 bug，阶段 3 精读时用实验验证。
- 因此提示应该**按行列出结果**，而不是只给整单一个结论。

## 4. 修改方案

### 4.1 后端 `dn/views.py`

- 单张 `update` 和批量 `create` 两个入口都改。
- 循环里每处理一行，就往一个列表里记一条结果：
  ```python
  release_detail.append({
      "dn_code": qs.dn_code,
      "goods_code": dn_detail_list[i].goods_code,
      "need_qty": 原需求数,
      "picked_qty": 本次分配数,
      "back_order_qty": 欠货数,
  })
  ```
- 整单结束时再记：`result`（`all` / `partial` / `none_to_backorder` / `none`）和 `back_order_dn_code`（有拆单时）。
- 返回值**保留** `"detail": "success"`，结果挂在新字段上：
  ```python
  return Response({"detail": "success", "release_result": [...]}, status=200)
  ```
- ⚠ **新字段不要叫 `results`**：拦截器看到 `response.data.results` 会当成分页数据处理，去读 `response.data.next` / `previous` 并对它们调用 `.toString()`（`axios_request.js:83-105`）。我们的返回里没有 `next`，`undefined !== null` 成立，`undefined.toString()` 会直接报错。用 `release_result` 这类名字最安全。

### 4.2 前端 `templates/src/pages/outbound/dn.vue`

- `orderreleaseDataSubmit()` 和 `orderreleaseAllData()` 的成功判断从 `if (!res.detail)` 改成读 `res.release_result`。
- 按情况弹提示：A 绿色；B、C、D 橙色（`color: 'warning'`），文字写清商品、需求、分配、欠货数和单号。
- 橙色提示停留时间加长：`timeout: 0`（不自动消失）+ 关闭按钮 `actions: [{ label: '知道了', color: 'white' }]`，或至少 `timeout: 6000`。默认是 2500 毫秒（`boot/notify_default.js`），来不及记单号。
- 文案建议同时加进 `templates/src/i18n/zh-hans/index.js` 和 `en-US`，不要写死中文。

### 4.3 打包与验证环境

- 前端改完需要重新打包（`quasar build`），产物替换 `templates/dist/spa/` 后，8008 端口才能看到效果。
- 上一级目录 `Dependencies_wms` 里的 `build_frontend.bat` 内置 Node.js 14，执行 `quasar.cmd build`（Gemini 读取、2026-12-20 确认）。改完前端后运行它重新打包即可。

## 5. 验证步骤（改完后做）

1. 备份 `db.sqlite3`。
2. 情况 A：库存足够的单，点生成拣货单 → 绿色提示。
3. 情况 B：复现 `02-ui-walkthrough.md` 进阶实验 2（A00003，15 良品 + 5 破损，发 20）→ 橙色提示里有“需要 20 / 分配 15 / 欠 5 / 欠货单号”。
4. 情况 C：对一个完全没有良品库存的商品下单 → 提示原单号和新欠货单号，确认原单从列表消失、欠货订单页出现新单。
5. 情况 D：对第 4 步生成的欠货单再点生成拣货单 → 橙色“仍无可用库存”，不能出现绿色。
6. “全部生成拣货单”按钮同时包含以上几种单据时，提示能逐单列出。
7. F12 里确认没有出现红色拦截器报错框。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
界面确实没有提示。另外确认了原单里推断的“混合”问题：欠货单有多行、只有部分行有货时，无货的行会卡在状态 2，没有任何单据再跟进它。

## 解决方案
- `dn/views.py:633` 新增 `release_order()`，单张和批量生成拣货单共用它（原来是两段几乎相同的代码，各约 450 行）。
- 返回值保留 `detail: success`，新增 `release_result`：每张单的结果（`all` / `partial` / `none_to_backorder` / `none`）、欠货单号、每行的需要 / 分配 / 欠货数。
- `dn/views.py:971`、`:977`：欠货单里仍然无货的行，转到新的欠货单，不再卡住。
- `templates/src/pages/outbound/dn.vue:1477` `showReleaseResult()`：全部分配弹绿色；其余弹橙色，写明商品、数量、欠货单号，点“知道了”才消失。
- 文案加在中文和英文；其他语言显示英文（`templates/src/boot/i18n.js`）。

## 验证
`test_001_*` 两个测试。浏览器实测：A00003 良品 15 + 破损 5，发 20，橙色提示“需要 20，分配 15，欠 5”和欠货单号，4.5 秒后仍在。
