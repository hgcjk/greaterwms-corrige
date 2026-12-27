from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException
from stock.models import StockBinModel
from utils.md5 import Md5
from .models import CyclecountModeDayModel


def sync_day_line(openid, bin_name, goods_code, creater='', create=True):
    """
    让当天【尚未完成盘点（cyclecount_status=0）】的动态盘点行账面数等于该库位该商品的实际库存合计。
    已完成盘点（cyclecount_status=1）的历史快照严禁被后续拣货、上架或移库改写！
    """
    qty = StockBinModel.objects.filter(
        openid=openid,
        bin_name=bin_name,
        goods_code=goods_code,
    ).aggregate(sum=Sum('goods_qty'))['sum'] or 0
    lines = CyclecountModeDayModel.objects.filter(
        openid=openid,
        bin_name=bin_name,
        goods_code=goods_code,
        cyclecount_status=0,
        create_time__gte=timezone.now().date(),
    )
    if lines.exists():
        lines.update(goods_qty=qty)
    elif create:
        CyclecountModeDayModel.objects.create(
            openid=openid,
            bin_name=bin_name,
            goods_code=goods_code,
            goods_qty=qty,
            creater=creater,
            t_code=Md5.md5(bin_name),
        )


def locate_line(queryset, line):
    """
    找到盘点结果对应的那一行：优先用 id；没有 id 时用非空的 t_code（issues/012）。
    空 t_code 会命中多行，所以直接拒绝。
    """
    if line.get('id'):
        found = queryset.filter(id=line['id']).first()
    elif line.get('t_code'):
        found = queryset.filter(t_code=line['t_code']).first()
    else:
        found = None
    if found is None:
        raise APIException({"detail": "Cycle Count Line Does Not Exists"})
    return found
