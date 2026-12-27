"""
第二轮遗留问题的回归测试，编号对应 docs/learning/issues/018～027。
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from asn.models import AsnListModel
from binset.models import ListModel as BinSet
from cyclecount.models import CyclecountModeDayModel, ManualCyclecountModeModel
from dn.models import DnDetailModel, DnListModel
from regression_tests.test_issues import CUSTOMER, GOODS, IssueTests, Warehouse
from scanner.models import ListModel as Scanner
from staff.models import ListModel as Staff
from stock.models import StockBinModel, StockListModel

ROOT = Path(__file__).resolve().parent.parent


class Phase2Tests(IssueTests):
    """复用 IssueTests 的临时目录和账号准备；不重复运行它的测试"""

    def staff(self, role, name='worker', code=2468):
        row = Staff.objects.create(openid=self.a.openid, staff_name=name, staff_type=role, check_code=code)
        return row, self.staff_login(name, code)['data']['token']

    def staff_login(self, name, code):
        return self.client.post('/login/staff/', json.dumps({'openid': self.a.openid, 'staff_name': name,
                                'check_code': code}), content_type='application/json').json()

    def password_login(self):
        return self.client.post('/login/', json.dumps({'name': 'alpha', 'password': 'pw12345'}),
                                content_type='application/json').json()

    def as_staff(self, token, method, url, data=None):
        body = data if method == 'get' else json.dumps(data or {})
        return getattr(self.client, method)(url, body, content_type='application/json', HTTP_TOKEN=token).json()

    def assertDenied(self, reply):
        self.assertGreaterEqual(reply.get('status_code', 200), 400, reply)

    # 018 openid 不是登录凭证
    def test_018_openid_rejected_right_after_register(self):
        reply = self.client.get('/goods/', HTTP_TOKEN=self.a.openid, HTTP_OPERATOR=self.a.operator).json()
        self.assertDenied(reply)
        self.assertEqual(reply['error_code'], 'token_invalid')

    def test_018_bad_operator_header(self):
        reply = self.client.get('/goods/', HTTP_TOKEN=self.a.token, HTTP_OPERATOR='null').json()
        self.assertIn('results', reply)
        self.assertDenied(self.client.get('/goods/', HTTP_TOKEN=self.a.token, HTTP_OPERATOR='abc').json())

    def test_018_printed_barcodes_do_not_expire_with_login(self):
        from django.conf import settings
        self.assertGreater(settings.JWT_TIME, 60 * 60 * 24 * 365)
        self.assertLessEqual(settings.SESSION_TOKEN_TTL_SECONDS, 60 * 60 * 24)

    # 019 权限
    def test_019_check_codes_hidden(self):
        _, worker = self.staff('Inbound')
        rows = self.as_staff(worker, 'get', '/staff/', {'max_page': 200})['results']
        self.assertTrue(rows)
        self.assertTrue(all(r['check_code'] is None for r in rows))
        _, manager = self.staff('Manager', 'boss', 1357)
        rows = self.as_staff(manager, 'get', '/staff/', {'max_page': 200})['results']
        self.assertEqual({r['staff_type'] for r in rows if r['check_code'] is None}, {'Admin'})
        self.assertIsNotNone(self.a.ok('get', '/staff/%s/' % self.a.operator)['check_code'])

    def test_019_admin_needs_password_and_can_not_be_locked_out(self):
        code = Staff.objects.get(id=self.a.operator).check_code
        for value in (code, 1, 1, 1, 1):
            self.assertDenied(self.staff_login('alpha', value))
        self.assertFalse(Staff.objects.get(id=self.a.operator).is_lock)
        Staff.objects.filter(id=self.a.operator).update(is_lock=True)
        token = self.password_login()['data']['token']
        self.assertIn('results', self.as_staff(token, 'get', '/goods/'))

    def test_019_worker_locked_after_three_wrong_codes(self):
        self.staff('Inbound')
        for _ in range(3):
            self.assertDenied(self.staff_login('worker', 1))
        self.assertDenied(self.staff_login('worker', 2468))

    def test_019_manager_can_not_become_admin(self):
        row, token = self.staff('Manager')
        self.assertDenied(self.as_staff(token, 'put', '/staff/%s/' % row.id, {'staff_name': 'worker', 'staff_type': 'Admin'}))
        self.assertDenied(self.as_staff(token, 'post', '/staff/', {'staff_name': 'x', 'staff_type': '管理员', 'check_code': 1234}))
        self.assertDenied(self.as_staff(token, 'delete', '/staff/%s/' % self.a.operator))
        self.assertEqual(Staff.objects.filter(openid=self.a.openid, staff_type='Admin', is_delete=False).count(), 1)

    def test_019_unknown_role_denied(self):
        row, token = self.staff('Inbound')
        Staff.objects.filter(id=row.id).update(staff_type='随便写的')
        self.assertDenied(self.as_staff(token, 'get', '/stock/list/'))

    # 020 WebSocket 见 test_legacy_issues.py

    # 021 草稿清理
    def test_021_clean_drafts(self):
        from django.core.management import call_command
        from django.utils import timezone
        old = self.a.ok('post', '/asn/list/', {'creater': 'alpha'})
        AsnListModel.objects.filter(id=old['id']).update(create_time=timezone.now() - timedelta(days=2))
        self.a.ok('get', '/asn/list/')
        self.a.ok('get', '/asn/list/')
        self.assertEqual(AsnListModel.objects.count(), 1)
        call_command('clean_drafts', stdout=mock.Mock())
        self.assertEqual(AsnListModel.objects.count(), 0)
        self.assertFalse(Scanner.objects.filter(mode='ASN', code=old['asn_code']).exists())

    # 022 少拣补欠货单
    def test_022_short_pick_back_order_is_optional(self):
        self.a.receive(10)
        head = self.a.new_dn({GOODS: 10})
        self.a.release(head)
        self.assertEqual(self.a.pick(head, [8])['back_order_dn_code'], '')
        self.assertEqual(DnListModel.objects.filter(back_order_label=True).count(), 0)

    def test_022_short_pick_creates_back_order(self):
        self.a.receive(10)
        CyclecountModeDayModel.objects.all().delete()
        head = self.a.new_dn({GOODS: 10})
        self.a.release(head)
        pick = self.a.picks(head)[0]
        reply = self.a.ok('post', '/dn/picked/%s/' % head.id, {
            'dn_code': head.dn_code, 'customer': CUSTOMER, 'create_back_order': True,
            'goodsData': [{'goods_code': GOODS, 't_code': pick.t_code, 'pick_qty': 8}]})
        back = DnDetailModel.objects.get(dn_code=reply['back_order_dn_code'])
        self.assertEqual((back.goods_qty, back.dn_status, back.back_order_label), (2, 2, True))
        s = self.a.stock()
        self.assertEqual((s.can_order_stock, s.ordered_stock, s.back_order_stock), (0, 2, 2))
        self.a.check_ledger()
        line = CyclecountModeDayModel.objects.get()
        self.assertEqual((line.bin_name, line.cyclecount_status, line.goods_qty, line.difference), ('A010101', 0, 2, 0))

    def test_022_pda_partial_submit_keeps_order_open(self):
        self.a.receive(5)
        self.a.receive(5, 'A010102', 'A00002')
        head = self.a.new_dn({GOODS: 5, 'A00002': 5})
        self.a.release(head)
        first, second = self.a.picks(head)
        body = {'dn_code': head.dn_code, 'customer': CUSTOMER, 'create_back_order': True}
        self.a.ok('put', '/dn/picked/%s/' % head.id, dict(body, goodsData=[
            {'goods_code': first.goods_code, 't_code': first.t_code, 'pick_qty': 5, 'picked_qty': 3}]))
        self.assertEqual(DnListModel.objects.get(id=head.id).dn_status, 3)
        self.a.ok('put', '/dn/picked/%s/' % head.id, dict(body, goodsData=[
            {'goods_code': second.goods_code, 't_code': second.t_code, 'pick_qty': 5, 'picked_qty': 5}]))
        self.assertEqual(DnListModel.objects.get(id=head.id).dn_status, 4)
        self.a.check_ledger(first.goods_code)
        self.a.check_ledger(second.goods_code)

    # 023 批次效期
    def receive_batch(self, qty, bin_name, batch, expiry):
        detail = self.a.new_sorted_asn(qty)
        self.a.ok('post', '/asn/movetobin/%s/' % detail.id, {
            'asn_code': detail.asn_code, 'goods_code': GOODS, 'bin_name': bin_name, 'qty': qty,
            'batch_no': batch, 'expiry_date': str(expiry) if expiry else ''})

    def test_023_first_expired_first_out(self):
        today = date.today()
        self.receive_batch(4, 'A010101', '', None)
        self.receive_batch(4, 'A010102', 'LATE', today + timedelta(days=200))
        self.receive_batch(4, 'A010103', 'SOON', today + timedelta(days=30))
        self.a.move('A010103', 'A010101', 4)            # 移库要带着批次走
        moved = StockBinModel.objects.get(batch_no='SOON')
        self.assertEqual((moved.bin_name, moved.expiry_date), ('A010101', today + timedelta(days=30)))
        head = self.a.new_dn({GOODS: 10})
        self.a.release(head)
        self.assertEqual([(p.batch_no, p.pick_qty) for p in self.a.picks(head)], [('SOON', 4), ('LATE', 4), ('', 2)])
        self.a.check_ledger()

    def test_023_expired_stock_not_picked(self):
        self.receive_batch(5, 'A010101', 'OLD', date.today() - timedelta(days=1))
        self.receive_batch(5, 'A010102', 'TODAY', date.today())
        result = self.a.release(self.a.new_dn({GOODS: 8}))['release_result'][0]
        self.assertEqual(result['lines'][0]['picked_qty'], 5)
        self.a.check_ledger()

    def test_023_bad_date_rejected(self):
        detail = self.a.new_sorted_asn(1)
        self.assertDenied(self.a.call('post', '/asn/movetobin/%s/' % detail.id, {
            'asn_code': detail.asn_code, 'goods_code': GOODS, 'bin_name': 'A010101', 'qty': 1, 'expiry_date': '31/12/2027'}))

    # 024 角色存成中文
    def test_024_chinese_role_labels_saved_as_codes(self):
        self.a.ok('put', '/staff/%s/' % self.a.operator, {'staff_name': 'alpha2', 'staff_type': '管理员'})
        self.assertEqual(Staff.objects.get(id=self.a.operator).staff_type, 'Admin')
        self.assertEqual(self.password_login()['code'], '200')
        row, _ = self.staff('StockControl')
        self.a.ok('put', '/staff/%s/' % row.id, {'staff_name': 'worker', 'staff_type': '库存管理'})
        self.assertEqual(Staff.objects.get(id=row.id).staff_type, 'StockControl')

    def test_024_old_labels_fixed_by_migration(self):
        from importlib import import_module
        from django.apps import apps
        row, _ = self.staff('Inbound')
        for label, code in (('库存管理', 'StockControl'), ('Inbount', 'Inbound')):
            Staff.objects.filter(id=row.id).update(staff_type=label)
            import_module('staff.migrations.0002_normalize_staff_type').normalize(apps, None)
            self.assertEqual(Staff.objects.get(id=row.id).staff_type, code)

    def test_024_last_admin_protected(self):
        self.assertDenied(self.a.call('put', '/staff/%s/' % self.a.operator, {'staff_name': 'alpha', 'staff_type': 'Inbound'}))
        self.assertDenied(self.a.call('delete', '/staff/%s/' % self.a.operator))

    # 025 事务
    def test_025_failure_rolls_everything_back(self):
        self.a.receive(10)
        head = self.a.new_dn({GOODS: 10})
        before = StockListModel.objects.values().get()
        with mock.patch('dn.views.PickingListModel.objects.bulk_create', side_effect=RuntimeError('断电')):
            with self.assertRaises(RuntimeError):
                self.a.release(head)
        self.assertEqual(StockListModel.objects.values().get(), before)
        self.assertEqual(StockBinModel.objects.get().pick_qty, 0)
        self.assertEqual(DnListModel.objects.get(id=head.id).dn_status, 2)

    def test_025_move_rolls_back(self):
        self.a.receive(10)
        with mock.patch('stock.views.StockBinViewSet.after_move', side_effect=RuntimeError('断电')):
            with self.assertRaises(RuntimeError):
                self.a.move('A010101', 'B030101', 4)
        self.assertEqual([(b.bin_name, b.goods_qty) for b in StockBinModel.objects.all()], [('A010101', 10)])
        self.assertTrue(BinSet.objects.get(openid=self.a.openid, bin_name='B030101').empty_label)
        self.a.check_ledger()

    # 026 盘点
    def test_026_difference_uses_accumulated_count(self):
        for model, url in ((CyclecountModeDayModel, '/cyclecount/'),):
            line = model.objects.create(openid=self.a.openid, bin_name='A010101', goods_code=GOODS, goods_qty=10,
                                        physical_inventory=6, creater='alpha', t_code='T1')
            self.a.ok('put', url, [{'id': line.id, 't_code': 'T1', 'physical_inventory': 4, 'goods_qty': 10}])
            line.refresh_from_db()
            self.assertEqual((line.physical_inventory, line.difference), (10, 0))

    def test_026_finished_count_not_rewritten(self):
        self.a.receive(10)
        CyclecountModeDayModel.objects.update(physical_inventory=10, difference=0, cyclecount_status=1)
        head = self.a.new_dn({GOODS: 4})
        self.a.release(head)
        self.a.pick(head, [4])
        line = CyclecountModeDayModel.objects.get()
        self.assertEqual((line.goods_qty, line.physical_inventory, line.difference), (10, 10, 0))

    # 027 多语言
    def test_027_all_languages_have_new_keys(self):
        keys = ('release_all', 'release_partial', 'release_none_to_backorder', 'release_none', 'release_line', 'release_empty',
                'short_pick', 'short_pick_backorder', 'create_back_order_toggle', 'release_known', 'batch_no', 'expiry_date')
        files = sorted((ROOT / 'templates/src/i18n').glob('*/index.js'))
        self.assertEqual(len(files), 11)
        for path in files:
            text = path.read_text(encoding='utf8')
            for key in keys:
                self.assertEqual(len(re.findall(r'(?m)^\s+%s:' % key, text)), 1, '%s 缺少或重复 %s' % (path.parent.name, key))
            line = re.search(r'(?m)^\s+release_line: (.*)$', text).group(1)
            self.assertTrue(all(slot in line for slot in ('{need}', '{picked}', '{back}')), path)


for _name in [n for n in dir(IssueTests) if n.startswith('test_')]:
    setattr(Phase2Tests, _name, None)
del IssueTests
