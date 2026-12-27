from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count
from binset.models import ListModel as binset
from cyclecount.models import CyclecountModeDayModel
from stock.models import StockBinModel, StockListModel
from utils.md5 import Md5


class Command(BaseCommand):
    help = '修正旧版本留下的错误数据（issues/010、012、014）。默认只列出问题，加 --apply 才会写入。'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='真正写入数据库')

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options['apply']
        found = 0

        for row in StockListModel.objects.all():
            right = row.onhand_stock - row.ordered_stock - row.pick_stock - row.inspect_stock \
                    - row.hold_stock - row.damage_stock
            if row.can_order_stock != right:
                found += 1
                self.stdout.write('010 %s 可被下单数量 %s -> %s' % (row.goods_code, row.can_order_stock, right))
                if apply:
                    row.can_order_stock = right
                    row.save()

        for line in CyclecountModeDayModel.objects.filter(t_code=''):
            found += 1
            self.stdout.write('012 盘点行 id=%s 库位 %s 缺少编号，补上' % (line.id, line.bin_name))
            if apply:
                # 用 update 而不是 save，避免刷新 update_time 让旧盘点行重新出现在今天的清单里
                CyclecountModeDayModel.objects.filter(id=line.id).update(t_code=Md5.md5(line.bin_name))

        for bin_line in binset.objects.filter(is_delete=False):
            empty = not StockBinModel.objects.filter(openid=bin_line.openid, bin_name=bin_line.bin_name,
                                                     goods_qty__gt=0).exists()
            if bin_line.empty_label != empty:
                found += 1
                self.stdout.write('014 库位 %s 空库位标记 %s -> %s' % (bin_line.bin_name, bin_line.empty_label, empty))
                if apply:
                    bin_line.empty_label = empty
                    bin_line.save()

        for dup in StockListModel.objects.order_by().values('openid', 'goods_code').annotate(n=Count('id')).filter(n__gt=1):
            found += 1
            self.stdout.write('016 商品 %s 有 %s 行总账，需要人工核对后合并' % (dup['goods_code'], dup['n']))

        self.stdout.write('共 %s 处，%s' % (found, '已写入' if apply else '未写入（加 --apply 才会修改）'))
