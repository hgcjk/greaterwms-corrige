# 003 初始化上传商品时清空所有账号的商品字典

- 发现时间：2026-12-20（Gemini 审阅项目地图时指出，已核实）
- 状态：**已修复**，2026-12-27 16:23（巴黎时间）（原状态：待改）
- 涉及文件：`uploadfile/views.py:61-69`（`GoodlistfileViewSet.post`）

## 现象
任何一个账号在“上传中心 → 初始化上传”导入商品表，其他账号的商品单位、类别、品牌、颜色、形状、规格、产地下拉选项会全部消失。

## 原因（已核实）
`uploadfile/views.py:62-68` 执行 `goodsunit.objects.all().delete()` 等 7 句，没有加 `filter(openid=...)`。同一段里删商品（`self.get_queryset().delete()`）和删条码（`scanner.objects.filter(openid=..., mode='GOODS')`）是按 openid 过滤的，只有这 7 句漏了。

## 修改方向
把 7 句都改成 `xxx.objects.filter(openid=self.request.auth.openid).delete()`。

## 验证
注册两个账号 A、B；在 A 初始化上传商品后，B 的商品字典数量不变。

---

# 修正版（2026-12-27 16:23（巴黎时间））

> 上面是修改前的原始记录，行号对应原版源码；下面的行号对应修改后的源码。

## 修改前实测
账号 A 上传商品后，账号 B 的商品单位从 4 个变成 0 个。

## 解决方案
- `uploadfile/views.py:62-68`：7 句删除都改成只删当前账号的数据（`filter(openid=...)`）。

## 验证
`test_003_*`：两个账号，真实上传一个 xlsx。
