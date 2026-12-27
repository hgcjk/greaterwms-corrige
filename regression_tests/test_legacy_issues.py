"""
遗留问题（阶段 4 第二轮）复现与回归测试。
遵循“先写能复现问题的测试，确认失败后再改源码，不删除或改弱现有 test_issues.py”的原则。
"""
import asyncio
import json
import os
import shutil
import tempfile
from datetime import timedelta

from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from asn.models import AsnDetailModel, AsnListModel
from dn.models import DnDetailModel, DnListModel
from regression_tests.test_issues import CUSTOMER, GOODS, SUPPLIER, Warehouse
from staff.models import ListModel as Staff
from userprofile.models import Users
from utils.websocket import websocket_application


class LegacySecurityTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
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
        self.a = Warehouse(self, 'sec_alpha')

    def test_legacy_02_openid_not_permanent_and_session_token_expires(self):
        """
        复现问题：openid 是永久登录凭证。
        期望：
        1. 老账号（超过注册引导窗口或已注销后）直接拿裸 openid 请求接口必须被拒绝；
        2. 管理员登录 /login/ 与员工验证码登录 /login/staff/ 返回带过期时间的会话 token；
        3. 会话 token 过期或调用 /login/logout/ 注销后立即失效。
        """
        # 模拟账号注册已超过 2 天（历史账号）
        Users.objects.filter(openid=self.a.openid).update(
            create_time=timezone.now() - timedelta(days=2)
        )
        raw_reply = self.client.get(
            '/goods/',
            HTTP_TOKEN=self.a.openid,
            HTTP_OPERATOR=self.a.operator,
        ).json()
        self.assertGreaterEqual(
            raw_reply.get('status_code', 200),
            400,
            '历史账号直接使用裸 openid 仍能免登录通过认证！',
        )

        # 管理员通过密码登录获取会话 token
        login_res = self.client.post(
            '/login/',
            json.dumps({'name': 'sec_alpha', 'password': 'pw12345'}),
            content_type='application/json',
        ).json()
        self.assertEqual(login_res['code'], '200')
        token = login_res['data'].get('token')
        self.assertTrue(token and token != self.a.openid, '登录接口未返回独立于 openid 的会话 token')

        ok_res = self.client.get(
            '/goods/',
            HTTP_TOKEN=token,
            HTTP_OPERATOR=self.a.operator,
        ).json()
        self.assertIn('results', ok_res)

        # 员工通过 openid + 姓名 + 验证码换取独立会话 token
        Staff.objects.create(
            openid=self.a.openid,
            staff_name='picker_bob',
            staff_type='Outbound',
            check_code=2468,
        )
        staff_login = self.client.post(
            '/login/staff/',
            json.dumps({'openid': self.a.openid, 'staff_name': 'picker_bob', 'check_code': 2468}),
            content_type='application/json',
        )
        self.assertEqual(staff_login.status_code, 200)
        staff_token = staff_login.json()['data']['token']
        staff_id = str(staff_login.json()['data']['user_id'])
        self.assertNotEqual(staff_token, self.a.openid)

        # 注销后该员工 token 立即失效
        self.client.post('/login/logout/', HTTP_TOKEN=staff_token, HTTP_OPERATOR=staff_id)
        after_logout = self.client.get(
            '/dn/list/',
            HTTP_TOKEN=staff_token,
            HTTP_OPERATOR=staff_id,
        ).json()
        self.assertGreaterEqual(after_logout.get('status_code', 200), 400)

        # 令牌过期后管理员 token 也失效
        from userprofile.models import SessionToken
        SessionToken.objects.filter(token_key=token).update(
            expires_at=timezone.now() - timedelta(seconds=5)
        )
        expired_res = self.client.get(
            '/goods/',
            HTTP_TOKEN=token,
            HTTP_OPERATOR=self.a.operator,
        ).json()
        self.assertGreaterEqual(expired_res.get('status_code', 200), 400)

    def test_legacy_07_customer_and_supplier_cannot_read_others_or_write(self):
        """
        复现问题：后端权限恒为 True，Customer / Supplier 去掉前端过滤参数即可看到别人的单据，还能写数据和改 operator 头越权。
        """
        # 建两张不同客户的出库单，两张不同供应商的入库单
        dn1 = self.a.new_dn({GOODS: 5}, confirm=False)
        code2 = self.a.ok('post', '/dn/list/', {'creater': self.a.name})['dn_code']
        self.a.ok('post', '/dn/detail/', {
            'dn_code': code2,
            'customer': 'Customer Name-2',
            'goods_code': [GOODS],
            'goods_qty': [8],
            'creater': self.a.name,
        })

        asn1 = self.a.new_sorted_asn(6)
        asn_code2 = self.a.ok('post', '/asn/list/', {'creater': self.a.name})['asn_code']
        self.a.ok('post', '/asn/detail/', {
            'asn_code': asn_code2,
            'supplier': 'Supplier Name-2',
            'goods_code': [GOODS],
            'goods_qty': [9],
            'creater': self.a.name,
        })

        cust_staff = Staff.objects.create(
            openid=self.a.openid,
            staff_name=CUSTOMER,
            staff_type='Customer',
            check_code=1357,
        )
        supp_staff = Staff.objects.create(
            openid=self.a.openid,
            staff_name=SUPPLIER,
            staff_type='Supplier',
            check_code=2468,
        )

        # Customer 登录获取绑定自身身份的会话 token
        cust_login = self.client.post(
            '/login/staff/',
            json.dumps({'openid': self.a.openid, 'staff_name': CUSTOMER, 'check_code': 1357}),
            content_type='application/json',
        ).json()
        cust_token = cust_login['data']['token']

        # 1) Customer 不传 ?customer= 或故意传别人的 customer，也只能看到自己的 DN
        dn_list_res = self.client.get(
            '/dn/list/',
            HTTP_TOKEN=cust_token,
            HTTP_OPERATOR=str(cust_staff.id),
        ).json()
        self.assertEqual([r['dn_code'] for r in dn_list_res['results']], [dn1.dn_code])

        spoof_query_res = self.client.get(
            '/dn/list/?customer=Customer+Name-2',
            HTTP_TOKEN=cust_token,
            HTTP_OPERATOR=str(cust_staff.id),
        ).json()
        self.assertEqual(spoof_query_res['results'], [])

        # 2) Customer 不能写单据、不能读库存/入库单、不能伪造 HTTP_OPERATOR 为管理员
        write_res = self.client.post(
            '/dn/list/',
            json.dumps({'creater': CUSTOMER}),
            content_type='application/json',
            HTTP_TOKEN=cust_token,
            HTTP_OPERATOR=str(cust_staff.id),
        ).json()
        self.assertGreaterEqual(write_res.get('status_code', 200), 400)

        stock_res = self.client.get(
            '/stock/list/',
            HTTP_TOKEN=cust_token,
            HTTP_OPERATOR=str(cust_staff.id),
        ).json()
        self.assertGreaterEqual(stock_res.get('status_code', 200), 400)

        spoof_header_res = self.client.get(
            '/stock/list/',
            HTTP_TOKEN=cust_token,
            HTTP_OPERATOR=self.a.operator,
        ).json()
        self.assertGreaterEqual(spoof_header_res.get('status_code', 200), 400)

        # 3) Supplier 只能只读自己的 ASN，不能看别人 ASN 或 DN
        supp_login = self.client.post(
            '/login/staff/',
            json.dumps({'openid': self.a.openid, 'staff_name': SUPPLIER, 'check_code': 2468}),
            content_type='application/json',
        ).json()
        supp_token = supp_login['data']['token']

        asn_list_res = self.client.get(
            '/asn/list/',
            HTTP_TOKEN=supp_token,
            HTTP_OPERATOR=str(supp_staff.id),
        ).json()
        self.assertEqual([r['asn_code'] for r in asn_list_res['results']], [asn1.asn_code])


class LegacyWebSocketTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = tempfile.mkdtemp()
        os.makedirs(os.path.join(cls.base, 'media'))
        cls.override = override_settings(BASE_DIR=cls.base)
        cls.override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.override.disable()
        shutil.rmtree(cls.base, ignore_errors=True)
        super().tearDownClass()

    def test_legacy_08_websocket_rejects_unauthenticated_and_accepts_valid_token(self):
        """
        复现问题：WebSocket 连接不验证身份，仅凭 URL 里的 openid + sender 即可冒充任意员工，且含单引号消息无法生成合法 JSON。
        """
        wh = Warehouse(self, 'ws_alpha')
        Users.objects.filter(openid=wh.openid).update(
            create_time=timezone.now() - timedelta(days=2)
        )
        bob = Staff.objects.create(
            openid=wh.openid,
            staff_name='Bob',
            staff_type='Inbound',
            check_code=1111,
        )

        # 1) 未带有效会话 token 的连接必须被拒绝（不能返回 websocket.accept）
        sent_unauth = []
        events_unauth = [{'type': 'websocket.connect'}, {'type': 'websocket.disconnect'}]

        async def run_unauth():
            idx = 0

            async def receive():
                nonlocal idx
                ev = events_unauth[min(idx, len(events_unauth) - 1)]
                idx += 1
                return ev

            async def send(msg):
                sent_unauth.append(msg)

            scope = {
                'type': 'websocket',
                'query_string': f'openid={wh.openid}&sender=ws_alpha'.encode(),
                'headers': [],
            }
            await websocket_application(scope, receive, send)

        asyncio.run(run_unauth())
        self.assertNotIn({'type': 'websocket.accept'}, sent_unauth, '未认证 WebSocket 连接竟然被接受了！')

        # 2) 使用有效登录 token 连接，可正常转发含单引号的合法 JSON 消息，且禁止伪造他人 sender
        admin_token = self.client.post(
            '/login/',
            json.dumps({'name': 'ws_alpha', 'password': 'pw12345'}),
            content_type='application/json',
        ).json()['data']['token']
        bob_token = self.client.post(
            '/login/staff/',
            json.dumps({'openid': wh.openid, 'staff_name': 'Bob', 'check_code': 1111}),
            content_type='application/json',
        ).json()['data']['token']

        bob_inbox = []

        async def run_valid_chat():
            # Bob 先连上并挂起等待消息，随后断开
            bob_disconnect = asyncio.Event()
            bob_connected = asyncio.Event()
            bob_step = 0

            async def bob_receive():
                nonlocal bob_step
                if bob_step == 0:
                    bob_step += 1
                    return {'type': 'websocket.connect'}
                await bob_disconnect.wait()
                return {'type': 'websocket.disconnect'}

            async def bob_send(msg):
                bob_inbox.append(msg)
                if msg.get('type') == 'websocket.accept':
                    bob_connected.set()

            bob_scope = {
                'type': 'websocket',
                'query_string': f'token={bob_token}&sender=Bob'.encode(),
                'headers': [],
            }
            bob_task = asyncio.create_task(websocket_application(bob_scope, bob_receive, bob_send))
            await asyncio.wait_for(bob_connected.wait(), timeout=3)

            # Admin 连上并发一条含单引号的消息给 Bob
            admin_events = [
                {'type': 'websocket.connect'},
                {'type': 'websocket.receive', 'text': "don't forget pallet #3"},
                {'type': 'websocket.disconnect'},
            ]
            a_idx = 0

            async def admin_receive():
                nonlocal a_idx
                ev = admin_events[a_idx]
                a_idx += 1
                return ev

            async def admin_send(msg):
                pass

            admin_scope = {
                'type': 'websocket',
                'query_string': f'token={admin_token}&sender=ws_alpha&receiver=Bob'.encode(),
                'headers': [],
            }
            await websocket_application(admin_scope, admin_receive, admin_send)
            bob_disconnect.set()
            await asyncio.wait_for(bob_task, timeout=3)

        asyncio.run(run_valid_chat())
        ws_msgs = [m for m in bob_inbox if m.get('type') == 'websocket.send']
        self.assertEqual(len(ws_msgs), 1)
        parsed = json.loads(ws_msgs[0]['text'])
        self.assertEqual(parsed['sender'], 'ws_alpha')
        self.assertEqual(parsed['receiver'], 'Bob')
        self.assertEqual(parsed['detail'], "don't forget pallet #3")
