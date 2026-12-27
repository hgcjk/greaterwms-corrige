"""
docs/learning/issues/ 里 17 条问题的回归测试，每个测试对应一条问题单。

运行：python manage.py test regression_tests
用的是临时测试数据库，不会碰 db.sqlite3。
"""
import io
import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from unittest import mock

import pandas as pd
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from asn.models import AsnDetailModel, AsnListModel
from binset.models import ListModel as BinSet
from cyclecount.models import CyclecountModeDayModel, ManualCyclecountModeModel, QTYRecorder
from dn.models import DnDetailModel, DnListModel, PickingListModel
from goods.models import ListModel as Goods
from goodsunit.models import ListModel as GoodsUnit
from staff.models import ListModel as Staff
from stock.models import StockBinModel, StockListModel
from userprofile.models import Users
from utils.draft_cleaner import clean_expired_drafts

GOODS = 'A00001'
CUSTOMER = 'Customer Name-1'
SUPPLIER = 'Supplier Name-1'


class Warehouse:
    """一个账号（一个仓库）的接口操作"""

    def __init__(self, test, name):
        self.test = test
        self.name = name
        reply = test.client.post('/register/', json.dumps({'name': name, 'password1': 'pw12345', 'password2': 'pw12345'}),
                                 content_type='application/json').json()
        self.openid = reply['data']['openid']
        self.token = reply['data']['token']
        self.operator = str(reply['data']['user_id'])

    def call(self, method, url, data=None):
        reply = getattr(self.test.client, method)(url, data if method == 'get' else json.dumps(data or {}),
                                                  content_type='application/json', HTTP_TOKEN=self.token,
                                                  HTTP_OPERATOR=self.operator)
        return reply.json()

    def ok(self, method, url, data=None):
        reply = self.call(method, url, data)
        if isinstance(reply, dict):
            self.test.assertLess(reply.get('status_code', 200), 400, reply)
        return reply

    # ---- 入库 ----
    def new_sorted_asn(self, qty, goods=GOODS):
        code = self.ok('post', '/asn/list/', {'creater': self.name})['asn_code']
        self.ok('post', '/asn/detail/', {'asn_code': code, 'supplier': SUPPLIER, 'goods_code': [goods],
                                         'goods_qty': [qty], 'creater': self.name})
        head = AsnListModel.objects.get(openid=self.openid, asn_code=code)
        self.ok('post', '/asn/preload/%s/' % head.id)
        self.ok('post', '/asn/presort/%s/' % head.id)
        self.ok('post', '/asn/sorted/%s/' % head.id, {
            'asn_code': code, 'supplier': SUPPLIER, 'creater': self.name,
            'goodsData': [{'goods_code': goods, 'goods_actual_qty': qty}]})
        return AsnDetailModel.objects.get(openid=self.openid, asn_code=code)

    def put_away(self, detail, bin_name, qty):
        self.ok('post', '/asn/movetobin/%s/' % detail.id, {
            'asn_code': detail.asn_code, 'goods_code': detail.goods_code, 'bin_name': bin_name, 'qty': qty})

    def receive(self, qty, bin_name='A010101', goods=GOODS):
        self.put_away(self.new_sorted_asn(qty, goods), bin_name, qty)

    # ---- 出库 ----
    def new_dn(self, lines, confirm=True):
        code = self.ok('post', '/dn/list/', {'creater': self.name})['dn_code']
        self.ok('post', '/dn/detail/', {'dn_code': code, 'customer': CUSTOMER, 'goods_code': list(lines),
                                        'goods_qty': list(lines.values()), 'creater': self.name})
        head = DnListModel.objects.get(openid=self.openid, dn_code=code, is_delete=False)
        if confirm:
            self.ok('post', '/dn/neworder/%s/' % head.id)
        return head

    def release(self, head):
        return self.ok('put', '/dn/orderrelease/%s/' % head.id)

    def picks(self, head):
        return list(PickingListModel.objects.filter(openid=self.openid, dn_code=head.dn_code).order_by('id'))

    def pick(self, head, quantities):
        rows = [{'goods_code': p.goods_code, 't_code': p.t_code, 'bin_name': p.bin_name, 'pick_qty': q}
                for p, q in zip(self.picks(head), quantities)]
        return self.ok('post', '/dn/picked/%s/' % head.id, {
            'dn_code': head.dn_code, 'customer': CUSTOMER, 'creater': self.name, 'goodsData': rows})

    def pda_pick(self, head, pick, qty):
        return self.ok('put', '/dn/picked/%s/' % head.id, {
            'dn_code': head.dn_code, 'customer': CUSTOMER, 'creater': self.name,
            'goodsData': [{'goods_code': pick.goods_code, 't_code': pick.t_code, 'bin_name': pick.bin_name,
                           'pick_qty': pick.pick_qty, 'picked_qty': qty}]})

    def dispatch(self, head):
        self.ok('post', '/dn/dispatch/%s/' % head.id, {'dn_code': head.dn_code, 'driver': 'Driver Name-1'})

    # ---- 库存 ----
    def move(self, source, target, qty, goods=GOODS):
        row = StockBinModel.objects.filter(openid=self.openid, bin_name=source, goods_code=goods, goods_qty__gt=0).first()
        self.ok('post', '/stock/bin/%s/' % row.id, {'bin_name': source, 'move_to_bin': target,
                                                    'goods_code': goods, 'move_qty': qty})

    def stock(self, goods=GOODS):
        return StockListModel.objects.get(openid=self.openid, goods_code=goods)

    def check_ledger(self, goods=GOODS):
        """账本恒等式：在库 = 可接单 + 已接单 + 待拣 + 质检 + 锁货 + 破损；库位合计 = 在库"""
        s = self.stock(goods)
        self.test.assertEqual(s.onhand_stock, s.can_order_stock + s.ordered_stock + s.pick_stock + s.inspect_stock
                              + s.hold_stock + s.damage_stock)
        self.test.assertEqual(s.goods_qty, s.asn_stock + s.pre_load_stock + s.pre_sort_stock + s.sorted_stock
                              + s.onhand_stock + s.picked_stock)
        bins = StockBinModel.objects.filter(openid=self.openid, goods_code=goods)
        self.test.assertEqual(s.onhand_stock, sum(b.goods_qty for b in bins))
        self.test.assertEqual(s.pick_stock, sum(b.pick_qty for b in bins))


class IssueTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 注册会在 media/ 下建文件夹，这里换到临时目录
        cls.base = tempfile.mkdtemp()
        os.makedirs(os.path.join(cls.base, 'media'))
        cls.override = override_settings(BASE_DIR=cls.base)
        cls.override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.override.disable()
        shutil.rmtree(cls.base, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.a = Warehouse(self, 'alpha')

    # 001
    def test_001_release_reports_result(self):
        self.a.receive(15)
        full = self.a.release(self.a.new_dn({GOODS: 5}))['release_result'][0]
        self.assertEqual((full['result'], full['back_order_dn_code']), ('all', ''))
        part = self.a.release(self.a.new_dn({GOODS: 20}))['release_result'][0]
        self.assertEqual(part['result'], 'partial')
        self.assertEqual(part['lines'], [{'goods_code': GOODS, 'need_qty': 20, 'picked_qty': 10, 'back_order_qty': 10}])
        back = DnListModel.objects.get(dn_code=part['back_order_dn_code'], is_delete=False)
        self.assertEqual(self.a.release(back)['release_result'][0]['result'], 'none')
        whole = self.a.new_dn({GOODS: 3})
        self.assertEqual(self.a.release(whole)['release_result'][0]['result'], 'none_to_backorder')
        self.assertTrue(DnListModel.objects.get(id=whole.id).is_delete)
        # 批量入口也逐单返回
        self.a.new_dn({GOODS: 1})
        reply = self.a.ok('post', '/dn/orderrelease/')
        self.assertEqual(len(reply['release_result']), 3)
        self.a.check_ledger()

    def test_001_mixed_back_order_line_not_stuck(self):
        head = self.a.new_dn({GOODS: 5, 'A00002': 5})
        back = DnListModel.objects.get(dn_code=self.a.release(head)['release_result'][0]['back_order_dn_code'])
        self.a.receive(5)
        result = self.a.release(back)['release_result'][0]
        self.assertEqual(result['result'], 'partial')
        # 仍然无货的那一行转到新的欠货单，不会卡在旧单里
        self.assertFalse(DnDetailModel.objects.filter(dn_code=back.dn_code, dn_status=2, is_delete=False).exists())
        waiting = DnDetailModel.objects.get(dn_code=result['back_order_dn_code'], is_delete=False)
        self.assertEqual((waiting.goods_code, waiting.goods_qty), ('A00002', 5))
        self.assertEqual(self.a.stock('A00002').back_order_stock, 5)
        self.a.check_ledger()

    # 002
    def test_002_public_warehouse_list_has_no_openid(self):
        body = self.client.get('/warehouse/multiple/?max_page=30')
        self.assertNotIn('openid', body.content.decode())
        self.assertNotIn(self.a.openid, body.content.decode())
        self.assertEqual(body.json()['results'][0]['warehouse_name'], 'Center Warehouse')

    # 003
    def test_003_upload_keeps_other_accounts(self):
        b = Warehouse(self, 'bravo')
        before = GoodsUnit.objects.filter(openid=b.openid).count()
        self.assertGreater(before, 0)
        from goods.files import en_data_header
        numbers = ('goods_weight', 'goods_w', 'goods_d', 'goods_h', 'unit_volume', 'goods_cost', 'goods_price')
        values = {title: 1 if key in numbers else 'X-' + key for key, title in en_data_header().items()}
        buffer = io.BytesIO()
        pd.DataFrame([values]).to_excel(buffer, index=False)
        self.client.post('/uploadfile/goodslistfile/', {'file': SimpleUploadedFile('g.xlsx', buffer.getvalue())},
                         HTTP_TOKEN=self.a.token, HTTP_OPERATOR=self.a.operator, HTTP_LANGUAGE='en-US')
        self.assertFalse(GoodsUnit.objects.filter(openid=self.a.openid, goods_unit='Box').exists(), '上传没有真正执行')
        self.assertEqual(GoodsUnit.objects.filter(openid=b.openid).count(), before)

    # 004
    def test_004_moved_old_stock_goes_first(self):
        self.a.receive(10, 'A010101')
        self.a.receive(10, 'A010102')
        old = StockBinModel.objects.filter(openid=self.a.openid, bin_name='A010101')
        old.update(create_time=datetime.now() - timedelta(days=5))
        self.a.move('A010101', 'A010103', 10)
        head = self.a.new_dn({GOODS: 10})
        self.a.release(head)
        self.assertEqual([p.bin_name for p in self.a.picks(head)], ['A010103'])

    # 006
    def test_006_login_after_admin_staff_renamed(self):
        Staff.objects.filter(id=self.a.operator).update(staff_name='renamed')
        reply = self.client.post('/login/', json.dumps({'name': 'alpha', 'password': 'pw12345'}),
                                 content_type='application/json').json()
        self.assertEqual(str(reply['data']['user_id']), self.a.operator)

    # 007（后端部分：出错时一定带 status_code，前端靠它判断）
    def test_007_errors_carry_status_code(self):
        reply = self.a.call('post', '/goodsunit/', {'goods_unit': '<script>', 'creater': 'alpha'})
        self.assertGreaterEqual(reply['status_code'], 400)
        self.assertNotEqual(reply['detail'], 'success')

    # 008
    def test_008_normal_words_accepted(self):
        for word in ('Description', 'Manuscript', 'Selected', 'Preselect'):
            self.a.ok('post', '/goodsunit/', {'goods_unit': word, 'creater': 'alpha'})
        for bad in ('<script>alert(1)</script>', '< SCRIPT src=x>', '</script>'):
            self.assertIn('status_code', self.a.call('post', '/goodsunit/', {'goods_unit': bad, 'creater': 'alpha'}))

    # 009
    def test_009_goods_tag_only_reads_own_asn(self):
        b = Warehouse(self, 'bravo')
        mine, other = self.a.new_sorted_asn(7), b.new_sorted_asn(9)
        self.assertEqual(mine.asn_code, other.asn_code)
        for warehouse, qty in ((self.a, 7), (b, 9)):
            bar_code = Goods.objects.get(openid=warehouse.openid, goods_code=GOODS).bar_code
            reply = warehouse.ok('get', '/goods/goodstag/%s/' % bar_code, {'asn_code': mine.asn_code})
            self.assertEqual(reply['goods_actual_qty'], qty)

    # 010
    def test_010_back_order_total_accumulates(self):
        self.a.receive(10)
        self.a.release(self.a.new_dn({GOODS: 20}))
        self.assertEqual(self.a.stock().back_order_stock, 10)
        self.a.receive(3, 'A010102')
        self.a.release(self.a.new_dn({GOODS: 8}))
        self.assertEqual(self.a.stock().back_order_stock, 15)
        self.a.check_ledger()

    def test_010_can_order_right_after_move_and_back_order(self):
        self.a.receive(10)
        head = self.a.new_dn({GOODS: 10})
        self.a.move('A010101', 'B030101', 5)
        self.a.release(head)
        self.a.move('B030101', 'A010102', 5)
        back = DnListModel.objects.filter(openid=self.a.openid, back_order_label=True).first()
        self.a.release(back)
        self.assertEqual(self.a.stock().can_order_stock, 0)
        self.a.check_ledger()

    def test_010_oversold_then_restocked(self):
        head = self.a.new_dn({GOODS: 5})
        self.a.release(head)
        self.a.receive(5)
        self.assertEqual(self.a.stock().can_order_stock, 0)
        back = DnListModel.objects.get(openid=self.a.openid, back_order_label=True)
        self.a.release(back)
        s = self.a.stock()
        self.assertEqual((s.can_order_stock, s.ordered_stock, s.back_order_stock, s.pick_stock), (0, 0, 0, 5))
        self.a.check_ledger()

    def test_010_dispatch_keeps_pending_orders(self):
        self.a.receive(5)
        first = self.a.new_dn({GOODS: 5})
        self.a.release(first)
        self.a.new_dn({GOODS: 4})
        self.a.pick(first, [5])
        self.a.dispatch(first)
        self.assertEqual(self.a.stock().ordered_stock, 4)
        self.a.check_ledger()

    # 011
    def test_011_web_short_pick_two_bins(self):
        for quantities in ([3, 5], [5, 3]):
            with self.subTest(quantities):
                StockListModel.objects.all().delete()
                StockBinModel.objects.all().delete()
                self.a.receive(5, 'A010101')
                self.a.receive(5, 'A010102')
                head = self.a.new_dn({GOODS: 10})
                self.a.release(head)
                reply = self.a.pick(head, quantities)
                s = self.a.stock()
                self.assertEqual((s.pick_stock, s.picked_stock, s.onhand_stock, s.can_order_stock), (0, 8, 2, 2))
                self.assertEqual([x['short_qty'] for x in reply['short_pick']], [2])
                self.a.check_ledger()

    def test_011_pda_short_pick(self):
        self.a.receive(10)
        head = self.a.new_dn({GOODS: 10})
        self.a.release(head)
        self.a.pda_pick(head, self.a.picks(head)[0], 8)
        s = self.a.stock()
        self.assertEqual((s.onhand_stock, s.picked_stock, s.can_order_stock, s.pick_stock), (2, 8, 2, 0))
        self.a.check_ledger()

    def test_011_pda_multi_goods_all_dispatched(self):
        self.a.receive(5)
        self.a.receive(5, 'A010102', 'A00002')
        head = self.a.new_dn({GOODS: 5, 'A00002': 5})
        self.a.release(head)
        for pick in self.a.picks(head):
            self.a.pda_pick(head, pick, 5)
        self.a.dispatch(head)
        details = DnDetailModel.objects.filter(dn_code=head.dn_code, is_delete=False)
        self.assertEqual([(d.dn_status, d.intransit_qty) for d in details], [(5, 5), (5, 5)])

    # 012
    def test_012_cyclecount_line(self):
        detail = self.a.new_sorted_asn(20)
        self.a.put_away(detail, 'A010101', 5)
        self.a.put_away(detail, 'A010101', 5)
        self.a.put_away(detail, 'A010102', 4)
        rows = CyclecountModeDayModel.objects.filter(openid=self.a.openid)
        self.assertEqual({r.bin_name: r.goods_qty for r in rows}, {'A010101': 10, 'A010102': 4})
        self.assertTrue(all(r.t_code for r in rows))
        CyclecountModeDayModel.objects.update(create_time=datetime.now() - timedelta(days=2))
        self.a.put_away(detail, 'A010101', 6)   # 刚好上完；新的一天，账面数要含原有的 10 件
        today = CyclecountModeDayModel.objects.get(create_time__gte=datetime.now().date())
        self.assertEqual(today.goods_qty, 16)

    def test_012_submit_lines_without_t_code(self):
        for name in ('A010101', 'A010102'):
            CyclecountModeDayModel.objects.create(openid=self.a.openid, bin_name=name, goods_code=GOODS, goods_qty=5,
                                                  creater='alpha', t_code='')
        rows = self.a.ok('get', '/cyclecount/')
        for row, counted in zip(rows, (5, 3)):
            row['physical_inventory'] = counted
        self.a.ok('post', '/cyclecount/', rows)
        saved = [CyclecountModeDayModel.objects.get(id=r['id']) for r in rows]
        self.assertEqual([(r.physical_inventory, r.difference) for r in saved], [(5, 0), (3, -2)])

    # 013
    def test_013_manual_count_isolated_and_grouped(self):
        b = Warehouse(self, 'bravo')
        self.a.receive(30)
        self.a.receive(10)
        b.receive(8)
        self.assertEqual([r['goods_qty'] for r in b.ok('get', '/cyclecount/getgoodscyclecount/', {'goods_code': GOODS})], [8])
        self.assertEqual([r['goods_qty'] for r in self.a.ok('get', '/cyclecount/getgoodscyclecount/', {'goods_code': GOODS})], [40])
        self.assertEqual(ManualCyclecountModeModel.objects.filter(openid=b.openid).count(), 1)

    def test_013_no_hidden_super_account(self):
        b = Warehouse(self, 'bravo')
        self.a.receive(5)
        self.a.ok('get', '/cyclecount/getgoodscyclecount/', {'goods_code': GOODS})
        Users.objects.filter(openid=b.openid).update(vip=9)
        self.assertEqual(b.ok('get', '/cyclecount/manualcyclecount/'), [])

    # 014
    def test_014_move_all(self):
        self.a.receive(5, 'B030101')
        self.a.move('B030101', 'A010103', 5)
        self.assertTrue(BinSet.objects.get(openid=self.a.openid, bin_name='B030101').empty_label)
        self.assertFalse(BinSet.objects.get(openid=self.a.openid, bin_name='A010103').empty_label)
        moves = QTYRecorder.objects.filter(openid=self.a.openid, mode_code='MOVE').order_by('id')
        self.assertEqual([(m.bin_name, m.goods_qty) for m in moves], [('B030101', -5), ('A010103', 5)])
        self.assertEqual(CyclecountModeDayModel.objects.get(bin_name='B030101').goods_qty, 0)
        self.a.check_ledger()

    def test_014_batch_move(self):
        self.a.receive(5, 'A010101')
        row = StockBinModel.objects.get(openid=self.a.openid)
        for qty, empty in ((2, False), (3, True)):
            self.a.ok('put', '/stock/bin/', [{'bin_name': 'A010101', 'move_to_bin': 'A010102', 'goods_code': GOODS,
                                              't_code': row.t_code, 'move_qty': qty}])
            self.assertEqual(BinSet.objects.get(openid=self.a.openid, bin_name='A010101').empty_label, empty)
        self.assertEqual(QTYRecorder.objects.filter(mode_code='MOVE').count(), 4)

    # 015
    def test_015_only_old_drafts_cleaned(self):
        for model, url in ((AsnListModel, '/asn/list/'), (DnListModel, '/dn/list/')):
            with self.subTest(url):
                old = self.a.ok('post', url, {'creater': 'alpha'})['id']
                new = self.a.ok('post', url, {'creater': 'alpha'})['id']
                # 固定"现在"为月中，避免测试结果受运行日期影响
                now = datetime(2026, 12, 15, 12, 0)
                model.objects.filter(id=old).update(create_time=now - timedelta(days=2))
                model.objects.filter(id=new).update(create_time=now - timedelta(hours=2))
                with mock.patch('django.utils.timezone.now', return_value=now):
                    # 第二轮（issues/021）：查询只查不删，清理由 clean_drafts 命令或新建单据时完成
                    # 这里直接调函数：模拟的"现在"早于令牌签发时间，不影响清理逻辑
                    self.a.ok('get', url)
                    self.assertEqual(model.objects.count(), 2)
                    clean_expired_drafts(openid=self.a.openid)
                self.assertEqual(list(model.objects.values_list('id', flat=True)), [new])

    # 016
    def test_016_negative_can_order_keeps_one_row(self):
        self.a.receive(5)
        StockListModel.objects.update(can_order_stock=-1)
        head = self.a.new_dn({GOODS: 2}, confirm=False)
        self.assertEqual(StockListModel.objects.filter(openid=self.a.openid, goods_code=GOODS).count(), 1)
        self.a.ok('put', '/dn/detail/', {'dn_code': head.dn_code, 'customer': CUSTOMER, 'goods_code': [GOODS],
                                         'goods_qty': [3], 'creater': 'alpha'})
        self.assertEqual(self.a.stock().dn_stock, 3)

    # 017
    def test_017_codes_never_repeat(self):
        self.a.receive(1)
        for _ in range(8):
            self.a.new_dn({GOODS: 1}, confirm=False)
        self.a.release(self.a.new_dn({GOODS: 5}))      # 第 9 张，拆出欠货单
        for _ in range(3):
            self.a.new_dn({GOODS: 1}, confirm=False)
        codes = list(DnListModel.objects.filter(openid=self.a.openid).values_list('dn_code', flat=True))
        self.assertEqual(len(codes), 13)
        self.assertEqual(len(set(codes)), 13, codes)
        today = datetime.now().strftime('%Y%m%d')
        self.assertTrue(all(c.startswith('DN' + today) and len(c) == 14 for c in codes), codes)

    def test_017_custom_code_rejected_when_used(self):
        self.a.ok('post', '/dn/list/?custom_dn=MY-1', {'creater': 'alpha'})
        self.assertIn('status_code', self.a.call('post', '/dn/list/?custom_dn=MY-1', {'creater': 'alpha'}))

    # 完整流程：对应 02-ui-walkthrough.md 的入库 100、出库 60
    def test_full_flow(self):
        self.a.receive(100)
        head = self.a.new_dn({GOODS: 60})
        self.a.check_ledger()
        self.a.release(head)
        self.a.check_ledger()
        self.a.pick(head, [60])
        self.a.check_ledger()
        self.a.dispatch(head)
        self.a.ok('post', '/dn/pod/%s/' % head.id, {'dn_code': head.dn_code, 'customer': CUSTOMER, 'goodsData': [
            {'goods_code': GOODS, 'intransit_qty': 60, 'delivery_damage_qty': 0}]})
        s = self.a.stock()
        self.assertEqual((s.goods_qty, s.onhand_stock, s.can_order_stock), (40, 40, 40))
        self.assertEqual(DnListModel.objects.get(id=head.id).dn_status, 6)
        self.a.check_ledger()
