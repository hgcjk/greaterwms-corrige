from dateutil.relativedelta import relativedelta
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from asn.models import AsnDetailModel, AsnListModel
from dn.models import DnDetailModel, DnListModel
from scanner.models import ListModel as Scanner


@transaction.atomic
def clean_expired_drafts(openid=None, hours=24):
    """
    清理超过指定时长（默认 24 小时）、仍处于状态 1 且无供应商/客户、无有效明细的空草稿单，
    并同步清理对应的 scanner 条码记录。不再放在 GET 查询或导出接口中触发。
    """
    cutoff = timezone.now() - relativedelta(hours=hours)
    asn_filter = Q(asn_status=1, is_delete=False, supplier='', create_time__lte=cutoff)
    dn_filter = Q(dn_status=1, is_delete=False, customer='', create_time__lte=cutoff)
    if openid:
        asn_filter &= Q(openid=openid)
        dn_filter &= Q(openid=openid)

    cleaned_asn = 0
    for draft in AsnListModel.objects.filter(asn_filter):
        if not AsnDetailModel.objects.filter(openid=draft.openid, asn_code=draft.asn_code, is_delete=False).exists():
            Scanner.objects.filter(openid=draft.openid, mode='ASN', code=draft.asn_code).delete()
            draft.delete()
            cleaned_asn += 1

    cleaned_dn = 0
    for draft in DnListModel.objects.filter(dn_filter):
        if not DnDetailModel.objects.filter(openid=draft.openid, dn_code=draft.dn_code, is_delete=False).exists():
            Scanner.objects.filter(openid=draft.openid, mode='DN', code=draft.dn_code).delete()
            draft.delete()
            cleaned_dn += 1

    return {'asn_cleaned': cleaned_asn, 'dn_cleaned': cleaned_dn}
