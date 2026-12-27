import datetime
import json
import os
import urllib.parse

import django
from asgiref.sync import sync_to_async

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'greaterwms.settings')
django.setup()

from rest_framework.exceptions import APIException
from staff.models import ListModel as staff
from utils.auth import resolve_token_identity

CONNECTIONS = {}
CONECTINGS = CONNECTIONS


def _extract_ws_params(scope):
    query_string = scope.get('query_string', b'').decode('utf-8', errors='ignore')
    qs = urllib.parse.parse_qs(query_string)
    headers = {
        k.decode('latin1').lower(): v.decode('latin1')
        for k, v in (scope.get('headers') or [])
    }
    token = qs.get('token', [''])[0] or headers.get('token', '')
    sender = qs.get('sender', [''])[0]
    receiver = qs.get('receiver', [''])[0]
    operator = qs.get('operator', [''])[0] or headers.get('operator', '')
    return token, sender, receiver, operator


@sync_to_async
def _authenticate_ws(token, requested_sender, raw_operator):
    if not token:
        return None
    try:
        user, operator_staff, _ = resolve_token_identity(
            token,
            raw_operator_id=raw_operator or None,
        )
    except APIException:
        return None
    if operator_staff is None or operator_staff.is_lock or operator_staff.is_delete:
        return None
    if requested_sender and requested_sender != operator_staff.staff_name:
        return None
    return user.openid, operator_staff.staff_name


@sync_to_async
def _receiver_exists(openid, receiver_name):
    if not receiver_name:
        return False
    return staff.objects.filter(
        openid=openid,
        staff_name=receiver_name,
        is_delete=False,
        is_lock=False,
    ).exists()


async def websocket_application(scope, receive, send):
    conn_key = None
    authenticated = None
    try:
        while True:
            event = await receive()
            event_type = event.get('type')
            if event_type == 'websocket.connect':
                token, requested_sender, _, raw_operator = _extract_ws_params(scope)
                authenticated = await _authenticate_ws(token, requested_sender, raw_operator)
                if authenticated is None:
                    await send({'type': 'websocket.close', 'code': 4401})
                    return
                openid, sender_name = authenticated
                conn_key = f'{sender_name}-{openid}'
                await send({'type': 'websocket.accept'})
                CONNECTIONS[conn_key] = send
            elif event_type == 'websocket.receive':
                if authenticated is None:
                    await send({'type': 'websocket.close', 'code': 4401})
                    return
                openid, sender_name = authenticated
                _, _, query_receiver, _ = _extract_ws_params(scope)
                raw_text = str(event.get('text', ''))
                receiver_name = query_receiver
                detail_text = raw_text
                try:
                    parsed_msg = json.loads(raw_text)
                    if isinstance(parsed_msg, dict) and 'receiver' in parsed_msg:
                        receiver_name = str(parsed_msg.get('receiver') or receiver_name)
                        detail_text = str(parsed_msg.get('detail', ''))
                except (ValueError, TypeError):
                    pass

                if not await _receiver_exists(openid, receiver_name):
                    await send({
                        'type': 'websocket.send',
                        'text': json.dumps(
                            {"detail": "Can Not Send Message To Who Not Yours", "status_code": 400},
                            ensure_ascii=False,
                        ),
                    })
                    continue

                now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                payload = {
                    "sender": sender_name,
                    "receiver": receiver_name,
                    "detail": detail_text,
                    "create_time": now_str,
                    "update_time": now_str,
                }
                receiver_key = f'{receiver_name}-{openid}'
                target_send = CONNECTIONS.get(receiver_key)
                if target_send is not None:
                    await target_send({
                        'type': 'websocket.send',
                        'text': json.dumps(payload, ensure_ascii=False),
                    })
            elif event_type == 'websocket.disconnect':
                break
    finally:
        if conn_key and CONNECTIONS.get(conn_key) is send:
            CONNECTIONS.pop(conn_key, None)
