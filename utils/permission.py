from rest_framework.exceptions import APIException
from staff.models import ListModel as Staff
from utils.roles import MANAGER_ROLES, OPERATION_ROLES

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')

CUSTOMER_ALLOWED_PREFIXES = (
    '/dn/list/',
    '/dn/detail/',
    '/dn/filelist/',
    '/dn/filedetail/',
    '/dn/viewprint/',
    '/warehouse/',
)

SUPPLIER_ALLOWED_PREFIXES = (
    '/asn/list/',
    '/asn/detail/',
    '/asn/filelist/',
    '/asn/filedetail/',
    '/asn/viewprint/',
    '/warehouse/',
)

INIT_UPLOAD_PREFIXES = (
    '/uploadfile/goodslistfile/',
    '/uploadfile/supplierfile/',
    '/uploadfile/customerfile/',
    '/uploadfile/capitalfile/',
    '/uploadfile/freightfile/',
)


def get_request_operator(request):
    operator = getattr(request, 'operator_staff', None)
    if operator is not None:
        return operator
    auth_user = getattr(request, 'auth', None)
    if auth_user is None:
        return None
    raw_op = request.META.get('HTTP_OPERATOR')
    if raw_op not in (None, ''):
        try:
            return Staff.objects.filter(
                openid=auth_user.openid,
                id=int(raw_op),
                is_delete=False,
                is_lock=False,
            ).first()
        except (TypeError, ValueError):
            return None
    return None


def _is_own_staff_detail(path, staff_id):
    return path == f'/staff/{staff_id}/'


class Normalpermission(object):
    def has_permission(self, request, view):
        if getattr(request, 'auth', None) is None:
            return True

        path = request.path
        operator = get_request_operator(request)
        if operator is None or operator.is_lock or operator.is_delete:
            raise APIException({"detail": "Valid Operator Identity Required"})

        role = operator.staff_type

        if role == 'Customer':
            if request.method not in SAFE_METHODS:
                raise APIException({"detail": "Permission Denied: Customer Role Is Read-Only"})
            if _is_own_staff_detail(path, operator.id) or any(path.startswith(p) for p in CUSTOMER_ALLOWED_PREFIXES):
                return True
            raise APIException({"detail": "Permission Denied For Customer Role"})

        if role == 'Supplier':
            if request.method not in SAFE_METHODS:
                raise APIException({"detail": "Permission Denied: Supplier Role Is Read-Only"})
            if _is_own_staff_detail(path, operator.id) or any(path.startswith(p) for p in SUPPLIER_ALLOWED_PREFIXES):
                return True
            raise APIException({"detail": "Permission Denied For Supplier Role"})

        # 认不出的角色一律拒绝，不能默认放行
        if role not in MANAGER_ROLES + OPERATION_ROLES:
            raise APIException({"detail": "Permission Denied: Unknown Role"})

        if path.startswith('/staff/') and request.method not in SAFE_METHODS:
            if role not in MANAGER_ROLES:
                raise APIException({"detail": "Permission Denied: Manager Or Admin Required"})

        if any(path.startswith(p) for p in INIT_UPLOAD_PREFIXES) and request.method not in SAFE_METHODS:
            if role not in MANAGER_ROLES:
                raise APIException({"detail": "Permission Denied: Manager Or Admin Required For Initialize Upload"})

        return True

    def has_object_permission(self, request, view, obj=None):
        if getattr(request, 'auth', None) is None or obj is None:
            return True
        operator = get_request_operator(request)
        if operator is None:
            raise APIException({"detail": "Valid Operator Identity Required"})
        if operator.staff_type == 'Customer' and hasattr(obj, 'customer'):
            if obj.customer != operator.staff_name:
                raise APIException({"detail": "Permission Denied: Cannot Access Other Customer Order"})
        if operator.staff_type == 'Supplier' and hasattr(obj, 'supplier'):
            if obj.supplier != operator.staff_name:
                raise APIException({"detail": "Permission Denied: Cannot Access Other Supplier ASN"})
        return True
