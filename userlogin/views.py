import json
from django.contrib import auth
from django.contrib.auth.models import User
from django.db import transaction
from django.http import JsonResponse
from staff.models import ListModel as staff
from userprofile.models import SessionToken, Users
from utils.fbmsg import FBMsg


def _client_ip(request):
    return request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR')


@transaction.atomic
def login(request, *args, **kwargs):
    post_data = json.loads(request.body.decode() or '{}')
    data = {
        "name": post_data.get('name'),
        "password": post_data.get('password'),
    }
    ip = _client_ip(request)
    if User.objects.filter(username=str(data['name'])).exists():
        user = auth.authenticate(username=str(data['name']), password=str(data['password']))
        if user is None:
            err_ret = FBMsg.err_ret()
            err_ret['data'] = data
            return JsonResponse(err_ret)
        auth.login(request, user)
        user_detail = Users.objects.filter(user_id=user.id).first()
        admin_staff = staff.objects.filter(openid=user_detail.openid, staff_type='Admin', is_delete=False)
        staff_detail = (
            admin_staff.filter(staff_name=str(user_detail.name)).first()
            or admin_staff.order_by('id').first()
        )
        if staff_detail is None:
            return JsonResponse({"code": "1012", "msg": "No Admin Staff In This Warehouse", "data": None, "ip": ip})
        if staff_detail.is_lock:
            # 密码正确就解锁：没有别人能替管理员解锁
            staff_detail.is_lock = False
            staff_detail.error_check_code_counter = 0
            staff_detail.save()
        session = SessionToken.issue(openid=user_detail.openid, staff_id=staff_detail.id)
        ret = FBMsg.ret()
        ret['ip'] = ip
        ret['data'] = {
            "name": data['name'],
            "openid": user_detail.openid,
            "user_id": staff_detail.id,
            "staff_type": staff_detail.staff_type,
            "token": session.token_key,
            "expires_at": session.expires_at.strftime('%Y-%m-%d %H:%M:%S'),
        }
        return JsonResponse(ret)
    err_ret = FBMsg.err_ret()
    err_ret['ip'] = ip
    err_ret['data'] = data
    return JsonResponse(err_ret)


@transaction.atomic
def staff_login(request, *args, **kwargs):
    if request.method != 'POST':
        return JsonResponse({"detail": "Method Not Allowed", "status_code": 405})
    post_data = json.loads(request.body.decode() or '{}')
    openid = str(post_data.get('openid') or '').strip()
    staff_name = str(post_data.get('staff_name') or '').strip()
    raw_code = post_data.get('check_code')
    ip = _client_ip(request)

    if not openid or not Users.objects.filter(openid__exact=openid, is_delete=False).exists():
        return JsonResponse({"code": "1013", "detail": "Warehouse Openid Does Not Exist", "status_code": 400, "ip": ip})

    staff_obj = staff.objects.filter(openid=openid, staff_name=staff_name, is_delete=False).first()
    if staff_obj is None:
        return JsonResponse({"code": "1014", "detail": "The user name does not exist", "status_code": 400, "ip": ip})
    if staff_obj.staff_type == 'Admin':
        # 4 位验证码太弱，不能换到管理员权限；也避免别人故意输错把管理员锁住
        return JsonResponse({"code": "1017", "detail": "Admin Must Login With Password", "status_code": 403, "ip": ip})
    if staff_obj.is_lock:
        return JsonResponse({"code": "1015", "detail": "The user has been locked. Please contact the administrator", "status_code": 403, "ip": ip})
    if staff_obj.error_check_code_counter >= 3:
        staff_obj.is_lock = True
        staff_obj.error_check_code_counter = 0
        staff_obj.save()
        return JsonResponse({"code": "1015", "detail": "The user has been locked. Please contact the administrator", "status_code": 403, "ip": ip})

    try:
        check_code = int(raw_code)
    except (TypeError, ValueError):
        check_code = None

    if check_code is None or staff_obj.check_code != check_code:
        staff_obj.error_check_code_counter = int(staff_obj.error_check_code_counter) + 1
        if staff_obj.error_check_code_counter >= 3:
            staff_obj.is_lock = True
            staff_obj.error_check_code_counter = 0
        staff_obj.save()
        return JsonResponse({"code": "1016", "detail": "The verification code is incorrect", "status_code": 400, "ip": ip})

    staff_obj.error_check_code_counter = 0
    staff_obj.save()
    session = SessionToken.issue(openid=openid, staff_id=staff_obj.id)
    ret = FBMsg.ret()
    ret['ip'] = ip
    ret['data'] = {
        "name": staff_obj.staff_name,
        "staff_name": staff_obj.staff_name,
        "staff_type": staff_obj.staff_type,
        "openid": openid,
        "user_id": staff_obj.id,
        "token": session.token_key,
        "expires_at": session.expires_at.strftime('%Y-%m-%d %H:%M:%S'),
    }
    return JsonResponse(ret)


@transaction.atomic
def logout_view(request, *args, **kwargs):
    token = request.META.get('HTTP_TOKEN', '')
    if token:
        session = SessionToken.objects.filter(token_key=str(token)).first()
        if session is not None:
            session.is_revoked = True
            session.save(update_fields=['is_revoked'])
    auth.logout(request)
    return JsonResponse({"code": "200", "detail": "success", "msg": "Success Logout"})
