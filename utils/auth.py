from django.utils import timezone
from rest_framework.exceptions import APIException
from staff.models import ListModel as Staff
from userprofile.models import SessionToken, Users


def token_error(message):
    """令牌类错误带上 error_code，前端据此回到登录框，而不是只弹一次提示"""
    return APIException({"detail": message, "error_code": "token_invalid"})


def resolve_token_identity(token_str, raw_operator_id=None):
    """
    校验会话令牌，返回 (user, operator_staff, session)。

    只认登录接口签发的 st_ 令牌。openid 是仓库编号，仓库里的人都知道它，不能当登录凭证（issues/018）。
    """
    if not token_str:
        raise token_error("Please Add Token To Your Request Headers")
    session = SessionToken.objects.filter(token_key=str(token_str).strip()).first()
    if session is None:
        raise token_error("Session Token Is Invalid, Please Login Again")
    if not session.is_valid():
        raise token_error("Session Token Expired Or Revoked, Please Login Again")
    user = Users.objects.filter(openid__exact=session.openid, is_delete=False).first()
    if user is None:
        raise token_error("User Does Not Exists")
    bound_staff = Staff.objects.filter(openid=user.openid, id=session.staff_id, is_delete=False).first()
    if bound_staff is None or bound_staff.is_lock:
        raise token_error("The user has been locked or does not exist")

    raw = '' if raw_operator_id is None else str(raw_operator_id).strip()
    if raw in ('', 'null', 'undefined') or raw == str(bound_staff.id):
        return user, bound_staff, session
    # 只有管理员可以代替别的员工操作
    if bound_staff.staff_type != 'Admin':
        raise APIException({"detail": "Operator Header Does Not Match Authenticated Session"})
    target = Staff.objects.filter(openid=user.openid, id=int(raw), is_delete=False,
                                  is_lock=False).first() if raw.isdigit() else None
    if target is None:
        raise APIException({"detail": "Invalid Operator"})
    return user, target, session


class Authtication(object):
    def authenticate(self, request):
        if request.path in ['/api/docs/', '/api/debug/', '/api/']:
            return (False, None)
        user, operator_staff, session = resolve_token_identity(request.META.get('HTTP_TOKEN'),
                                                               request.META.get('HTTP_OPERATOR'))
        request.session_token = session
        request.operator_staff = operator_staff
        request.META['HTTP_OPERATOR'] = str(operator_staff.id)
        return (True, user)

    def authenticate_header(self, request):
        pass
