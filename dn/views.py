from dateutil.relativedelta import relativedelta
from rest_framework import viewsets
from .models import DnListModel, DnDetailModel, PickingListModel
from . import serializers
from .page import MyPageNumberPaginationDNList
from utils.page import MyPageNumberPagination
from utils.datasolve import sumOfList, transportation_calculate
from rest_framework.filters import OrderingFilter
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.response import Response
from .filter import DnListFilter, DnDetailFilter, DnPickingListFilter
from rest_framework.exceptions import APIException
from customer.models import ListModel as customer
from warehouse.models import ListModel as warehouse
from binset.models import ListModel as binset
from goods.models import ListModel as goods
from payment.models import TransportationFeeListModel as transportation
from stock.models import StockListModel as stocklist
from stock.models import StockBinModel as stockbin
from driver.models import ListModel as driverlist
from driver.models import DispatchListModel as driverdispatch
from scanner.models import ListModel as scanner
from cyclecount.models import QTYRecorder as qtychangerecorder
from cyclecount.models import CyclecountModeDayModel as cyclecount
from django.db import transaction
from django.db.models import F, Q, Sum
from utils.md5 import Md5
from utils.order_code import next_order_code
from utils.draft_cleaner import clean_expired_drafts
from cyclecount.services import sync_day_line
from .serializers import FileListRenderSerializer, FileDetailRenderSerializer
from django.http import StreamingHttpResponse
from django.utils import timezone
from .files import FileListRenderCN, FileListRenderEN, FileDetailRenderCN, FileDetailRenderEN
from rest_framework.settings import api_settings
from staff.models import ListModel as staff


def _scope_customer_qs(request, qs):
    op = getattr(request, 'operator_staff', None)
    if op is not None and op.staff_type == 'Customer':
        return qs.filter(customer=op.staff_name)
    return qs


def _resolve_operator_name(request):
    op = getattr(request, 'operator_staff', None)
    if op is not None:
        return op.staff_name
    st = staff.objects.filter(openid=request.auth.openid, id=request.META.get('HTTP_OPERATOR')).first()
    return st.staff_name if st else ''


def _is_truthy_flag(val):
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    return str(val).strip().lower() in ('1', 'true', 'yes', 'on')


def _create_short_pick_backorder(openid, qs, short_pick, staff_name):
    """
    When create_back_order=True on partial pick:
    1. Open an unconfirmed CyclecountModeDayModel line on each short-picked bin for physical verification.
    2. Split the unpicked quantities into a new status-2 back-order DN (back_order_label=True) and
       reserve ordered_stock / back_order_stock instead of returning them to can_order_stock.
    """
    if not short_pick:
        return ''
    cur_date = timezone.now().date()
    short_by_goods = {}
    for item in short_pick:
        b_name = item['bin_name']
        g_code = item['goods_code']
        s_qty = int(item['short_qty'])
        if s_qty <= 0:
            continue
        short_by_goods[g_code] = short_by_goods.get(g_code, 0) + s_qty
        if not cyclecount.objects.filter(
            openid=openid,
            bin_name=b_name,
            goods_code=g_code,
            cyclecount_status=0,
            create_time__gte=cur_date,
        ).exists():
            bin_total = stockbin.objects.filter(
                openid=openid, bin_name=b_name, goods_code=g_code
            ).aggregate(sum=Sum('goods_qty'))['sum'] or 0
            cyclecount.objects.create(
                openid=openid,
                bin_name=b_name,
                goods_code=g_code,
                goods_qty=bin_total,
                physical_inventory=0,
                difference=0,
                creater=str(staff_name),
                t_code=Md5.md5(f'{openid}:{b_name}:{g_code}:{cur_date}:shortpick'),
            )
    if not short_by_goods:
        return ''
    back_order_dn_code = next_order_code(DnListModel, 'dn_code', 'DN', openid)
    bar_code = Md5.md5(back_order_dn_code)
    back_details = []
    back_weights = []
    back_volumes = []
    back_costs = []
    for g_code, s_qty in short_by_goods.items():
        stk = stocklist.objects.select_for_update().filter(openid=openid, goods_code=g_code).first()
        if stk:
            stk.can_order_stock -= s_qty
            stk.ordered_stock += s_qty
            stk.back_order_stock += s_qty
            stk.save()
        g_obj = goods.objects.filter(openid=openid, goods_code=g_code, is_delete=False).first()
        g_desc = g_obj.goods_desc if g_obj else ''
        w = round((g_obj.goods_weight * s_qty) / 1000, 4) if g_obj else 0
        vol = round(g_obj.unit_volume * s_qty, 4) if g_obj else 0
        cost = round(g_obj.goods_price * s_qty, 2) if g_obj else 0
        orig_detail = DnDetailModel.objects.select_for_update().filter(
            openid=openid, dn_code=qs.dn_code, goods_code=g_code, is_delete=False
        ).first()
        if orig_detail:
            orig_detail.goods_qty = max(orig_detail.goods_qty - s_qty, orig_detail.picked_qty)
            orig_detail.goods_weight = max(round(orig_detail.goods_weight - w, 4), 0)
            orig_detail.goods_volume = max(round(orig_detail.goods_volume - vol, 4), 0)
            orig_detail.goods_cost = max(round(orig_detail.goods_cost - cost, 2), 0)
            orig_detail.save()
        back_details.append(DnDetailModel(
            dn_code=back_order_dn_code,
            dn_status=2,
            customer=qs.customer,
            goods_code=g_code,
            goods_desc=g_desc,
            goods_qty=s_qty,
            goods_weight=w,
            goods_volume=vol,
            goods_cost=cost,
            creater=str(staff_name),
            back_order_label=True,
            openid=openid,
        ))
        back_weights.append(w)
        back_volumes.append(vol)
        back_costs.append(cost)
    bo_weight = sumOfList(back_weights, len(back_weights))
    bo_volume = sumOfList(back_volumes, len(back_volumes))
    bo_cost = sumOfList(back_costs, len(back_costs))
    qs.total_weight = max(round(qs.total_weight - bo_weight, 4), 0)
    qs.total_volume = max(round(qs.total_volume - bo_volume, 4), 0)
    qs.total_cost = max(round(qs.total_cost - bo_cost, 2), 0)
    # 只存合计：PDA 逐行提交时 qs.dn_status 已在内存里改成 4，但整单可能还没拣完
    qs.save(update_fields=['total_weight', 'total_volume', 'total_cost', 'update_time'])
    DnListModel.objects.create(
        openid=openid,
        dn_code=back_order_dn_code,
        dn_status=2,
        total_weight=bo_weight,
        total_volume=bo_volume,
        total_cost=bo_cost,
        customer=qs.customer,
        creater=str(staff_name),
        bar_code=bar_code,
        back_order_label=True,
        transportation_fee=qs.transportation_fee,
    )
    DnDetailModel.objects.bulk_create(back_details, batch_size=100)
    scanner.objects.create(openid=openid, mode="DN", code=back_order_dn_code, bar_code=bar_code)
    return back_order_dn_code

class DnListViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Response a data list（get）

        list:
            Response a data list（all）

        create:
            Create a data line（post）

        delete:
            Delete a data line（delete)

    """
    pagination_class = MyPageNumberPaginationDNList
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                qs = DnListModel.objects.filter(
                    Q(openid=self.request.auth.openid, is_delete=False) & ~Q(customer=''))
            else:
                qs = DnListModel.objects.filter(
                    Q(openid=self.request.auth.openid, id=id, is_delete=False) & ~Q(customer=''))
            return _scope_customer_qs(self.request, qs)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['list', 'retrieve', 'destroy']:
            return serializers.DNListGetSerializer
        elif self.action in ['create']:
            return serializers.DNListPostSerializer
        elif self.action in ['update']:
            return serializers.DNListUpdateSerializer
        elif self.action in ['partial_update']:
            return serializers.DNListPartialUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        clean_expired_drafts(openid=self.request.auth.openid)
        data = self.request.data.copy() if hasattr(self.request.data, 'copy') else dict(self.request.data)
        data['openid'] = self.request.auth.openid
        custom_dn = self.request.GET.get('custom_dn', '')
        if custom_dn:
            if DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=custom_dn, is_delete=False).exists():
                raise APIException({"detail": "DN Code Already Exists"})
            data['dn_code'] = custom_dn
        else:
            data['dn_code'] = next_order_code(DnListModel, 'dn_code', 'DN', self.request.auth.openid)
        data['bar_code'] = Md5.md5(str(data['dn_code']))
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        scanner.objects.create(openid=self.request.auth.openid, mode="DN", code=data['dn_code'],
                               bar_code=data['bar_code'])
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=200, headers=headers)

    @transaction.atomic
    def destroy(self, request, pk):
        qs = self.get_object()
        if qs.openid != self.request.auth.openid:
            raise APIException({"detail": "Cannot delete data which not yours"})
        else:
            if qs.dn_status == 1:
                qs.is_delete = True
                dn_detail_list = DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=qs.dn_code,
                                              dn_status=1, is_delete=False)
                for i in range(len(dn_detail_list)):
                    goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                                goods_code=str(dn_detail_list[i].goods_code)).first()
                    goods_qty_change.dn_stock = goods_qty_change.dn_stock - int(dn_detail_list[i].goods_qty)
                    goods_qty_change.save()
                dn_detail_list.update(is_delete=True)
                qs.save()
                return Response({"detail": "success"}, status=200)
            else:
                raise APIException({"detail": "This order has Confirmed or Deliveried"})

class DnDetailViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Response a data list（get）

        list:
            Response a data list（all）

        create:
            Create a data line（post）

        update:
            Update a data（put：update）
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnDetailFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                qs = DnDetailModel.objects.filter(openid=self.request.auth.openid, is_delete=False)
            else:
                qs = DnDetailModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
            return _scope_customer_qs(self.request, qs)
        else:
            return DnDetailModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['list', 'retrieve', 'destroy']:
            return serializers.DNDetailGetSerializer
        elif self.action in ['create']:
            return serializers.DNDetailPostSerializer
        elif self.action in ['update']:
            return serializers.DNDetailUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        data = self.request.data
        if DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code']), is_delete=False).exists():
            if customer.objects.filter(openid=self.request.auth.openid, customer_name=str(data['customer']), is_delete=False).exists():
                staff_name = staff.objects.filter(openid=self.request.auth.openid,
                                                  id=self.request.META.get('HTTP_OPERATOR')).first().staff_name
                for i in range(len(data['goods_code'])):
                    if goods.objects.filter(openid=self.request.auth.openid,
                                            goods_code=str(data['goods_code'][i]),
                                            is_delete=False).exists():
                        check_data = {
                            'openid': self.request.auth.openid,
                            'dn_code': str(data['dn_code']),
                            'customer': str(data['customer']),
                            'goods_code': str(data['goods_code'][i]),
                            'goods_qty': int(data['goods_qty'][i]),
                            'creater': str(staff_name)
                        }
                        serializer = self.get_serializer(data=check_data)
                        serializer.is_valid(raise_exception=True)
                    else:
                        raise APIException({"detail": str(data['goods_code'][i]) + " does not exists"})
                post_data_list = []
                weight_list = []
                volume_list = []
                cost_list = []
                for j in range(len(data['goods_code'])):
                    goods_detail = goods.objects.filter(openid=self.request.auth.openid,
                                                        goods_code=str(data['goods_code'][j]),
                                                        is_delete=False).first()
                    goods_weight = round(goods_detail.goods_weight * int(data['goods_qty'][j]) / 1000, 4)
                    goods_volume = round(goods_detail.unit_volume * int(data['goods_qty'][j]), 4)
                    goods_cost = round(goods_detail.goods_price * int(data['goods_qty'][j]), 2)
                    if stocklist.objects.filter(openid=self.request.auth.openid, goods_code=str(data['goods_code'][j])).exists():
                        goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                                    goods_code=str(data['goods_code'][j])).first()
                        goods_qty_change.dn_stock = goods_qty_change.dn_stock + int(data['goods_qty'][j])
                        goods_qty_change.save()
                    else:
                        stocklist.objects.create(openid=self.request.auth.openid,
                                                 goods_code=str(data['goods_code'][j]),
                                                 goods_desc=goods_detail.goods_desc,
                                                 dn_stock=int(data['goods_qty'][j]))
                    post_data = DnDetailModel(openid=self.request.auth.openid,
                                              dn_code=str(data['dn_code']),
                                              customer=str(data['customer']),
                                              goods_code=str(data['goods_code'][j]),
                                              goods_desc=str(goods_detail.goods_desc),
                                              goods_qty=int(data['goods_qty'][j]),
                                              goods_weight=goods_weight,
                                              goods_volume=goods_volume,
                                              goods_cost=goods_cost,
                                              creater=str(staff_name))
                    weight_list.append(goods_weight)
                    volume_list.append(goods_volume)
                    cost_list.append(goods_cost)
                    post_data_list.append(post_data)
                total_weight = sumOfList(weight_list, len(weight_list))
                total_volume = sumOfList(volume_list, len(volume_list))
                total_cost = sumOfList(cost_list, len(cost_list))
                customer_city = customer.objects.filter(openid=self.request.auth.openid,
                                                        customer_name=str(data['customer']),
                                                        is_delete=False).first().customer_city
                warehouse_city = warehouse.objects.filter(openid=self.request.auth.openid).first().warehouse_city
                transportation_fee = transportation.objects.filter(
                    Q(openid=self.request.auth.openid, send_city__icontains=warehouse_city, receiver_city__icontains=customer_city,
                      is_delete=False) | Q(openid='init_data', send_city__icontains=warehouse_city, receiver_city__icontains=customer_city,
                                           is_delete=False))
                transportation_res = {
                    "detail": []
                }
                if len(transportation_fee) >= 1:
                    transportation_list = []
                    for k in range(len(transportation_fee)):
                        transportation_cost = transportation_calculate(total_weight,
                                                                       total_volume,
                                                                       transportation_fee[k].weight_fee,
                                                                       transportation_fee[k].volume_fee,
                                                                       transportation_fee[k].min_payment)
                        transportation_detail = {
                            "transportation_supplier": transportation_fee[k].transportation_supplier,
                            "transportation_cost": transportation_cost
                        }
                        transportation_list.append(transportation_detail)
                    transportation_res['detail'] = transportation_list
                DnDetailModel.objects.bulk_create(post_data_list, batch_size=100)
                check_data = DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=data['dn_code'], is_delete=False)
                for k in range(len(check_data)):
                    res_check_data = check_data.filter(goods_code=check_data[k].goods_code)
                    if res_check_data.count() > 1:
                        combine_qty = []
                        conbine_weight = []
                        conbine_volume = []
                        conbine_cost = []
                        for z in range(len(res_check_data)):
                            combine_qty.append(res_check_data[z].goods_qty)
                            conbine_weight.append(res_check_data[z].goods_weight)
                            conbine_volume.append(res_check_data[z].goods_volume)
                            conbine_cost.append(res_check_data[z].goods_cost)
                            res_check_data[z].delete()
                        DnDetailModel.objects.create(openid=self.request.auth.openid,
                                                     dn_code=str(data['dn_code']),
                                                     customer=str(data['customer']),
                                                     goods_code=str(check_data[k].goods_code),
                                                     goods_desc=str(check_data[k].goods_desc),
                                                     goods_qty=sumOfList(combine_qty, len(combine_qty)),
                                                     goods_weight=sumOfList(conbine_weight, len(conbine_weight)),
                                                     goods_volume=sumOfList(conbine_volume, len(conbine_volume)),
                                                     goods_cost=sumOfList(conbine_cost, len(conbine_cost)),
                                                     creater=str(staff_name))
                DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code'])).update(
                    customer=str(data['customer']), total_weight=total_weight, total_volume=total_volume,
                    total_cost=total_cost, transportation_fee=transportation_res)
                return Response({"detail": "success"}, status=200)
            else:
                raise APIException({"detail": "customer does not exists"})
        else:
            raise APIException({"detail": "DN Code does not exists"})

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        data = self.request.data
        if DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code']),
                                       dn_status=1, is_delete=False).exists():
            if customer.objects.filter(openid=self.request.auth.openid, customer_name=str(data['customer']),
                                       is_delete=False).exists():
                staff_name = staff.objects.filter(openid=self.request.auth.openid,
                                                  id=self.request.META.get('HTTP_OPERATOR')).first().staff_name
                for i in range(len(data['goods_code'])):
                    check_data = {
                        'openid': self.request.auth.openid,
                        'dn_code': str(data['dn_code']),
                        'customer': str(data['customer']),
                        'goods_code': str(data['goods_code'][i]),
                        'goods_qty': int(data['goods_qty'][i]),
                        'creater': str(staff_name)
                    }
                    serializer = self.get_serializer(data=check_data)
                    serializer.is_valid(raise_exception=True)
                dn_detail_list = DnDetailModel.objects.filter(openid=self.request.auth.openid,
                                              dn_code=str(data['dn_code']), is_delete=False)
                for v in range(len(dn_detail_list)):
                    goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                                goods_code=str(dn_detail_list[v].goods_code)).first()
                    goods_qty_change.dn_stock = goods_qty_change.dn_stock - dn_detail_list[v].goods_qty
                    if goods_qty_change.dn_stock < 0:
                        goods_qty_change.dn_stock = 0
                    goods_qty_change.save()
                    dn_detail_list[v].is_delete = True
                    dn_detail_list[v].save()
                post_data_list = []
                weight_list = []
                volume_list = []
                cost_list = []
                for j in range(len(data['goods_code'])):
                    goods_detail = goods.objects.filter(openid=self.request.auth.openid,
                                                        goods_code=str(data['goods_code'][j]),
                                                        is_delete=False).first()
                    goods_weight = round(goods_detail.goods_weight * int(data['goods_qty'][j]) / 1000, 4)
                    goods_volume = round(goods_detail.unit_volume * int(data['goods_qty'][j]), 4)
                    goods_cost = round(goods_detail.goods_price * int(data['goods_qty'][j]), 2)
                    if stocklist.objects.filter(openid=self.request.auth.openid, goods_code=str(data['goods_code'][j])).exists():
                        goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                                    goods_code=str(data['goods_code'][j])).first()
                        goods_qty_change.dn_stock = goods_qty_change.dn_stock + int(data['goods_qty'][j])
                        goods_qty_change.save()
                    else:
                        stocklist.objects.create(openid=self.request.auth.openid,
                                                 goods_code=str(data['goods_code'][j]),
                                                 goods_desc=goods_detail.goods_desc,
                                                 dn_stock=int(data['goods_qty'][j]))
                    post_data = DnDetailModel(openid=self.request.auth.openid,
                                              dn_code=str(data['dn_code']),
                                              customer=str(data['customer']),
                                              goods_code=str(data['goods_code'][j]),
                                              goods_desc=str(goods_detail.goods_desc),
                                              goods_qty=int(data['goods_qty'][j]),
                                              goods_weight=goods_weight,
                                              goods_volume=goods_volume,
                                              goods_cost=goods_cost,
                                              creater=str(staff_name))
                    weight_list.append(goods_weight)
                    volume_list.append(goods_volume)
                    cost_list.append(goods_cost)
                    post_data_list.append(post_data)
                total_weight = sumOfList(weight_list, len(weight_list))
                total_volume = sumOfList(volume_list, len(volume_list))
                total_cost = sumOfList(cost_list, len(cost_list))
                customer_city = customer.objects.filter(openid=self.request.auth.openid,
                                                        customer_name=str(data['customer']),
                                                        is_delete=False).first().customer_city
                warehouse_city = warehouse.objects.filter(openid=self.request.auth.openid).first().warehouse_city
                transportation_fee = transportation.objects.filter(
                    Q(openid=self.request.auth.openid, send_city__icontains=warehouse_city,
                      receiver_city__icontains=customer_city,
                      is_delete=False) | Q(openid='init_data', send_city__icontains=warehouse_city,
                                           receiver_city__icontains=customer_city,
                                           is_delete=False))
                transportation_res = {
                    "detail": []
                }
                if len(transportation_fee) >= 1:
                    transportation_list = []
                    for k in range(len(transportation_fee)):
                        transportation_cost = transportation_calculate(total_weight,
                                                                       total_volume,
                                                                       transportation_fee[k].weight_fee,
                                                                       transportation_fee[k].volume_fee,
                                                                       transportation_fee[k].min_payment)
                        transportation_detail = {
                            "transportation_supplier": transportation_fee[k].transportation_supplier,
                            "transportation_cost": transportation_cost
                        }
                        transportation_list.append(transportation_detail)
                    transportation_res['detail'] = transportation_list
                DnDetailModel.objects.bulk_create(post_data_list, batch_size=100)
                check_data = DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=data['dn_code'], is_delete=False)
                for k in range(len(check_data)):
                    res_check_data = check_data.filter(goods_code=check_data[k].goods_code)
                    if res_check_data.count() > 1:
                        combine_qty = []
                        conbine_weight = []
                        conbine_volume = []
                        conbine_cost = []
                        for z in range(len(res_check_data)):
                            combine_qty.append(res_check_data[z].goods_qty)
                            conbine_weight.append(res_check_data[z].goods_weight)
                            conbine_volume.append(res_check_data[z].goods_volume)
                            conbine_cost.append(res_check_data[z].goods_cost)
                            res_check_data[z].delete()
                        DnDetailModel.objects.create(openid=self.request.auth.openid,
                                                     dn_code=str(data['dn_code']),
                                                     customer=str(data['customer']),
                                                     goods_code=str(check_data[k].goods_code),
                                                     goods_desc=str(check_data[k].goods_desc),
                                                     goods_qty=sumOfList(combine_qty, len(combine_qty)),
                                                     goods_weight=sumOfList(conbine_weight, len(conbine_weight)),
                                                     goods_volume=sumOfList(conbine_volume, len(conbine_volume)),
                                                     goods_cost=sumOfList(conbine_cost, len(conbine_cost)),
                                                     creater=str(staff_name))
                DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code'])).update(
                    customer=str(data['customer']), total_weight=total_weight, total_volume=total_volume,
                    total_cost=total_cost, transportation_fee=transportation_res)
                return Response({"detail": "success"}, status=200)
            else:
                raise APIException({"detail": "Customer does not exists"})
        else:
            raise APIException({"detail": "DN Code has been Confirmed or does not exists"})

    @transaction.atomic
    def destroy(self, request, pk):
        qs = self.get_object()
        if qs.openid != self.request.auth.openid:
            raise APIException({"detail": "Cannot delete data which not yours"})
        else:
            if qs.dn_status == 2 and qs.back_order_label:
                qs.is_delete = True
                goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                            goods_code=str(qs.goods_code)).first()
                goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - int(qs.goods_qty)
                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - int(qs.goods_qty)
                goods_qty_change.save()
                qs.save()
                dn_detail_check = DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=qs.dn_code, is_delete=False).count()
                if dn_detail_check == 0:
                    dn_list = DnListModel.objects.filter(openid=self.request.auth.openid, dn_code=qs.dn_code, is_delete=False)
                    if dn_list.exists():
                        dn_list.update(is_delete=True)
                return Response({"detail": "success"}, status=200)
            else:
                raise APIException({"detail": "This order has Confirmed or Deliveried"})


class DnViewPrintViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Response a data list（get）
    """
    serializer_class = serializers.DNListGetSerializer
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                qs = DnListModel.objects.filter(openid=self.request.auth.openid, is_delete=False)
            else:
                qs = DnListModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
            return _scope_customer_qs(self.request, qs)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['retrieve']:
            return serializers.DNDetailGetSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    def retrieve(self, request, pk):
        qs = self.get_object()
        if qs.openid != self.request.auth.openid:
            raise APIException({"detail": "Cannot update data which not yours"})
        else:
            context = {}
            dn_detail_list = DnDetailModel.objects.filter(openid=self.request.auth.openid,
                                                          dn_code=qs.dn_code,
                                                          is_delete=False)
            dn_detail = serializers.DNDetailGetSerializer(dn_detail_list, many=True)
            customer_detail = customer.objects.filter(openid=self.request.auth.openid,
                                                            customer_name=qs.customer).first()
            warehouse_detail = warehouse.objects.filter(openid=self.request.auth.openid).first()
            context['dn_detail'] = dn_detail.data
            context['customer_detail'] = {
                "customer_name": customer_detail.customer_name,
                "customer_city": customer_detail.customer_city,
                "customer_address": customer_detail.customer_address,
                "customer_contact": customer_detail.customer_contact
            }
            context['warehouse_detail'] = {
                "warehouse_name": warehouse_detail.warehouse_name,
                "warehouse_city": warehouse_detail.warehouse_city,
                "warehouse_address": warehouse_detail.warehouse_address,
                "warehouse_contact": warehouse_detail.warehouse_contact
            }
        return Response(context, status=200)


class DnNewOrderViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Response a data list（get）
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                return DnListModel.objects.filter(openid=self.request.auth.openid, is_delete=False)
            else:
                return DnListModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['create']:
            return serializers.DNListPartialUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, pk):
        qs = DnListModel.objects.select_for_update().get(pk=self.get_object().pk)
        if qs.openid != self.request.auth.openid:
            raise APIException({"detail": "Cannot delete data which not yours"})
        else:
            if qs.dn_status == 1:
                dn_detail_list = DnDetailModel.objects.select_for_update().filter(openid=self.request.auth.openid, dn_code=qs.dn_code,
                                                              dn_status=1, is_delete=False)
                if dn_detail_list.exists():
                    qs.dn_status = 2
                    for i in range(len(dn_detail_list)):
                        if not stocklist.objects.filter(openid=self.request.auth.openid,
                                                    goods_code=str(dn_detail_list[i].goods_code)).exists():
                            goods_detail = goods.objects.filter(openid=self.request.auth.openid, goods_code=str(dn_detail_list[i].goods_code)).first()
                            stocklist.objects.create(openid=self.request.auth.openid,
                                                     goods_code=str(dn_detail_list[i].goods_code),
                                                     goods_desc=goods_detail.goods_desc,
                                                     supplier=goods_detail.goods_supplier)
                        goods_qty_change = stocklist.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                                    goods_code=str(
                                                                        dn_detail_list[i].goods_code)).first()
                        goods_qty_change.can_order_stock = goods_qty_change.can_order_stock - dn_detail_list[i].goods_qty
                        goods_qty_change.ordered_stock = goods_qty_change.ordered_stock + dn_detail_list[i].goods_qty
                        goods_qty_change.dn_stock = goods_qty_change.dn_stock - dn_detail_list[i].goods_qty
                        goods_qty_change.save()
                    dn_detail_list.update(dn_status=2)
                    qs.save()
                    serializer = self.get_serializer(qs, many=False)
                    headers = self.get_success_headers(serializer.data)
                    return Response(serializer.data, status=200, headers=headers)
                else:
                    raise APIException({"detail": "Please Enter The DN Detail"})
            else:
                raise APIException({"detail": "This DN Status Is Not Pre Order"})

class DnOrderReleaseViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Response a data list（get）
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                return DnListModel.objects.filter(openid=self.request.auth.openid, dn_status=2, is_delete=False).order_by('create_time')
            else:
                return DnListModel.objects.filter(openid=self.request.auth.openid, dn_status=2, id=id, is_delete=False)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['create', 'update']:
            return serializers.DNListUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        qs = list(self.get_queryset().select_for_update())
        staff_name = _resolve_operator_name(self.request)
        release_result = [self.release_order(order, staff_name) for order in qs]
        return Response({"detail": "success", "release_result": release_result}, status=200)

    @transaction.atomic
    def update(self, request, pk):
        qs = DnListModel.objects.select_for_update().get(pk=self.get_object().pk)
        if qs.dn_status == 2:
            staff_name = _resolve_operator_name(self.request)
            return Response({"detail": "success", "release_result": [self.release_order(qs, staff_name)]}, status=200)
        else:
            raise APIException({"detail": "This Order Does Not in Release Status"})

    @transaction.atomic
    def release_order(self, qs, staff_name):
        """
        给一张发货单分配库位（FEFO：先到期先出，自动排除已过期批次），返回分配结果。批量（create）和单张（update）共用。
        result: all 全部分配 / partial 部分分配 / none_to_backorder 整单转欠货 / none 欠货单仍然无货
        """
        today = timezone.now().date()
        dn_detail_list = list(DnDetailModel.objects.select_for_update().filter(
            openid=self.request.auth.openid,
            dn_code=qs.dn_code,
            dn_status=2,
            is_delete=False,
        ))
        picking_list = []
        picking_list_label = 0
        back_order_list = []
        back_order_list_label = 0
        waiting_list = []
        release_lines = []
        back_order_goods_weight_list = []
        back_order_goods_volume_list = []
        back_order_goods_cost_list = []
        back_order_dn_code = next_order_code(DnListModel, 'dn_code', 'DN', self.request.auth.openid)
        bar_code = Md5.md5(back_order_dn_code)
        total_weight = qs.total_weight
        total_volume = qs.total_volume
        total_cost = qs.total_cost
        for i in range(len(dn_detail_list)):
            goods_detail = goods.objects.filter(openid=self.request.auth.openid,
                                                goods_code=str(dn_detail_list[i].goods_code),
                                                is_delete=False).first()
            if stocklist.objects.filter(openid=self.request.auth.openid,
                                        goods_code=str(dn_detail_list[i].goods_code)).exists():
                pass
            else:
                stocklist.objects.create(openid=self.request.auth.openid,
                                         goods_code=str(goods_detail.goods_code),
                                         goods_desc=goods_detail.goods_desc,
                                         ordered_stock=int(dn_detail_list[i].goods_qty),
                                         can_order_stock=0 - int(dn_detail_list[i].goods_qty))
            goods_qty_change = stocklist.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                        goods_code=str(
                                                            dn_detail_list[i].goods_code)).first()
            goods_bin_stock_list = list(stockbin.objects.select_for_update().filter(
                openid=self.request.auth.openid,
                goods_code=str(dn_detail_list[i].goods_code),
                bin_property="Normal",
                goods_qty__gt=0,
            ).exclude(expiry_date__lt=today).order_by(F('expiry_date').asc(nulls_last=True), 'create_time', 'id'))
            release_lines.append({
                "goods_code": dn_detail_list[i].goods_code,
                "need_qty": dn_detail_list[i].goods_qty
            })
            can_pick_qty = sum(max(b.goods_qty - b.pick_qty, 0) for b in goods_bin_stock_list)
            if can_pick_qty > 0:
                if dn_detail_list[i].goods_qty > can_pick_qty:
                    if qs.back_order_label is False:
                        dn_pick_qty = dn_detail_list[i].pick_qty
                        for j in range(len(goods_bin_stock_list)):
                            bin_can_pick_qty = goods_bin_stock_list[j].goods_qty - \
                                               goods_bin_stock_list[j].pick_qty
                            if bin_can_pick_qty > 0:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[
                                                                       j].pick_qty + bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[
                                                                         j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_pick_qty = dn_pick_qty + bin_can_pick_qty
                                goods_qty_change.save()
                                goods_bin_stock_list[j].save()
                            elif bin_can_pick_qty == 0:
                                continue
                            else:
                                continue
                        dn_detail_list[i].pick_qty = dn_pick_qty
                        dn_back_order_qty = dn_detail_list[i].goods_qty - \
                                           dn_detail_list[i].pick_qty
                        goods_qty_change.back_order_stock = goods_qty_change.back_order_stock + dn_back_order_qty
                        dn_detail_list[i].goods_qty = dn_pick_qty
                        dn_detail_list[i].dn_status = 3
                        back_order_goods_volume = round(goods_detail.unit_volume * dn_back_order_qty, 4)
                        back_order_goods_weight = round(
                            (goods_detail.goods_weight * dn_back_order_qty) / 1000, 4)
                        back_order_goods_cost = round(goods_detail.goods_price * dn_back_order_qty, 2)
                        back_order_list.append(DnDetailModel(dn_code=back_order_dn_code,
                                                             dn_status=2,
                                                             customer=qs.customer,
                                                             goods_code=dn_detail_list[i].goods_code,
                                                             goods_desc=dn_detail_list[i].goods_desc,
                                                             goods_qty=dn_back_order_qty,
                                                             goods_weight=back_order_goods_weight,
                                                             goods_volume=back_order_goods_volume,
                                                             goods_cost=back_order_goods_cost,
                                                             creater=str(staff_name),
                                                             back_order_label=True,
                                                             openid=self.request.auth.openid,
                                                             create_time=dn_detail_list[i].create_time))
                        back_order_list_label = 1
                        total_weight = total_weight - back_order_goods_weight
                        total_volume = total_volume - back_order_goods_volume
                        total_cost = total_cost - back_order_goods_cost
                        dn_detail_list[i].goods_weight = dn_detail_list[i].goods_weight - \
                                                         back_order_goods_weight
                        dn_detail_list[i].goods_volume = dn_detail_list[i].goods_volume - \
                                                         back_order_goods_volume
                        dn_detail_list[i].goods_cost = dn_detail_list[i].goods_cost - \
                                                         back_order_goods_cost
                        back_order_goods_weight_list.append(back_order_goods_weight)
                        back_order_goods_volume_list.append(back_order_goods_volume)
                        back_order_goods_cost_list.append(back_order_goods_cost)
                        goods_qty_change.save()
                        dn_detail_list[i].save()
                    else:
                        dn_pick_qty = dn_detail_list[i].pick_qty
                        for j in range(len(goods_bin_stock_list)):
                            bin_can_pick_qty = goods_bin_stock_list[j].goods_qty - \
                                               goods_bin_stock_list[j].pick_qty
                            if bin_can_pick_qty > 0:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[
                                                                       j].pick_qty + bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - bin_can_pick_qty
                                goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[
                                                                         j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_pick_qty = dn_pick_qty + bin_can_pick_qty
                                goods_qty_change.save()
                                goods_bin_stock_list[j].save()
                            elif bin_can_pick_qty == 0:
                                continue
                            else:
                                continue
                        dn_detail_list[i].pick_qty = dn_pick_qty
                        dn_back_order_qty = dn_detail_list[i].goods_qty - \
                                            dn_detail_list[i].pick_qty
                        dn_detail_list[i].goods_qty = dn_pick_qty
                        dn_detail_list[i].dn_status = 3
                        back_order_goods_volume = round(goods_detail.unit_volume * dn_back_order_qty, 4)
                        back_order_goods_weight = round(
                            (goods_detail.goods_weight * dn_back_order_qty) / 1000, 4)
                        back_order_goods_cost = round(goods_detail.goods_price * dn_back_order_qty, 2)
                        back_order_list.append(DnDetailModel(dn_code=back_order_dn_code,
                                                             dn_status=2,
                                                             customer=qs.customer,
                                                             goods_code=dn_detail_list[i].goods_code,
                                                             goods_desc=dn_detail_list[i].goods_desc,
                                                             goods_qty=dn_back_order_qty,
                                                             goods_weight=back_order_goods_weight,
                                                             goods_volume=back_order_goods_volume,
                                                             goods_cost=back_order_goods_cost,
                                                             creater=str(staff_name),
                                                             back_order_label=True,
                                                             openid=self.request.auth.openid,
                                                             create_time=dn_detail_list[i].create_time))
                        back_order_list_label = 1
                        total_weight = total_weight - back_order_goods_weight
                        total_volume = total_volume - back_order_goods_volume
                        total_cost = total_cost - back_order_goods_cost
                        dn_detail_list[i].goods_weight = dn_detail_list[i].goods_weight - \
                                                         back_order_goods_weight
                        dn_detail_list[i].goods_volume = dn_detail_list[i].goods_volume - \
                                                         back_order_goods_volume
                        dn_detail_list[i].goods_cost = dn_detail_list[i].goods_cost - \
                                                         back_order_goods_cost
                        back_order_goods_weight_list.append(back_order_goods_weight)
                        back_order_goods_volume_list.append(back_order_goods_volume)
                        back_order_goods_cost_list.append(back_order_goods_cost)
                        dn_detail_list[i].save()
                elif dn_detail_list[i].goods_qty == can_pick_qty:
                    for j in range(len(goods_bin_stock_list)):
                        bin_can_pick_qty = goods_bin_stock_list[j].goods_qty - goods_bin_stock_list[j].pick_qty
                        if bin_can_pick_qty > 0:
                            dn_need_pick_qty = dn_detail_list[i].goods_qty - dn_detail_list[i].pick_qty
                            if dn_need_pick_qty > bin_can_pick_qty:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[
                                                                       j].pick_qty + bin_can_pick_qty
                                if qs.back_order_label is True:
                                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_detail_list[i].pick_qty = dn_detail_list[i].pick_qty + bin_can_pick_qty
                                goods_bin_stock_list[j].save()
                                goods_qty_change.save()
                            elif dn_need_pick_qty == bin_can_pick_qty:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[
                                                                       j].pick_qty + bin_can_pick_qty
                                if qs.back_order_label is True:
                                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_detail_list[i].pick_qty = dn_detail_list[i].pick_qty + bin_can_pick_qty
                                dn_detail_list[i].dn_status = 3
                                dn_detail_list[i].save()
                                goods_bin_stock_list[j].save()
                                goods_qty_change.save()
                                break
                            else:
                                break
                        elif bin_can_pick_qty == 0:
                            continue
                        else:
                            continue
                elif dn_detail_list[i].goods_qty < can_pick_qty:
                    for j in range(len(goods_bin_stock_list)):
                        bin_can_pick_qty = goods_bin_stock_list[j].goods_qty - \
                                           goods_bin_stock_list[j].pick_qty
                        if bin_can_pick_qty > 0:
                            dn_need_pick_qty = dn_detail_list[i].goods_qty - \
                                               dn_detail_list[i].pick_qty
                            if dn_need_pick_qty > bin_can_pick_qty:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[j].pick_qty + \
                                                                   bin_can_pick_qty
                                if qs.back_order_label is True:
                                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - \
                                                                 bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + \
                                                              bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_detail_list[i].pick_qty = dn_detail_list[i].pick_qty + \
                                                             bin_can_pick_qty
                                dn_detail_list[i].save()
                                goods_bin_stock_list[j].save()
                                goods_qty_change.save()
                            elif dn_need_pick_qty == bin_can_pick_qty:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[
                                                                       j].pick_qty + bin_can_pick_qty
                                if qs.back_order_label is True:
                                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - bin_can_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - bin_can_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + bin_can_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[j].goods_code,
                                                                     pick_qty=bin_can_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_detail_list[i].pick_qty = dn_detail_list[i].pick_qty + bin_can_pick_qty
                                dn_detail_list[i].dn_status = 3
                                dn_detail_list[i].save()
                                goods_bin_stock_list[j].save()
                                goods_qty_change.save()
                                break
                            elif dn_need_pick_qty < bin_can_pick_qty:
                                goods_bin_stock_list[j].pick_qty = goods_bin_stock_list[j].pick_qty + \
                                                                   dn_need_pick_qty
                                if qs.back_order_label is True:
                                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock - dn_need_pick_qty
                                goods_qty_change.ordered_stock = goods_qty_change.ordered_stock - \
                                                                 dn_need_pick_qty
                                goods_qty_change.pick_stock = goods_qty_change.pick_stock + \
                                                              dn_need_pick_qty
                                picking_list.append(PickingListModel(openid=self.request.auth.openid,
                                                                     dn_code=dn_detail_list[i].dn_code,
                                                                     bin_name=goods_bin_stock_list[j].bin_name,
                                                                     goods_code=goods_bin_stock_list[j].goods_code,
                                                                     pick_qty=dn_need_pick_qty,
                                                                     creater=str(staff_name),
                                                                     batch_no=goods_bin_stock_list[j].batch_no,
                                                                     expiry_date=goods_bin_stock_list[j].expiry_date,
                                                                     t_code=goods_bin_stock_list[j].t_code))
                                picking_list_label = 1
                                dn_detail_list[i].pick_qty = dn_detail_list[i].pick_qty + dn_need_pick_qty
                                dn_detail_list[i].dn_status = 3
                                dn_detail_list[i].save()
                                goods_bin_stock_list[j].save()
                                goods_qty_change.save()
                                break
                            else:
                                break
                        elif bin_can_pick_qty == 0:
                            continue
                        else:
                            continue
            elif can_pick_qty == 0:
                if qs.back_order_label is False:
                    goods_qty_change.back_order_stock = goods_qty_change.back_order_stock + dn_detail_list[i].goods_qty
                    back_order_goods_volume = round(goods_detail.unit_volume * dn_detail_list[i].goods_qty, 4)
                    back_order_goods_weight = round((goods_detail.goods_weight * dn_detail_list[i].goods_qty) / 1000, 4)
                    back_order_goods_cost = round(goods_detail.goods_price * dn_detail_list[i].goods_qty, 2)
                    back_order_list.append(DnDetailModel(dn_code=back_order_dn_code,
                                                         dn_status=2,
                                                         customer=qs.customer,
                                                         goods_code=dn_detail_list[i].goods_code,
                                                         goods_desc=dn_detail_list[i].goods_desc,
                                                         goods_qty=dn_detail_list[i].goods_qty,
                                                         goods_weight=back_order_goods_weight,
                                                         goods_volume=back_order_goods_volume,
                                                         goods_cost=back_order_goods_cost,
                                                         creater=str(staff_name),
                                                         back_order_label=True,
                                                         openid=self.request.auth.openid,
                                                         create_time=dn_detail_list[i].create_time))
                    back_order_list_label = 1
                    total_weight = total_weight - back_order_goods_weight
                    total_volume = total_volume - back_order_goods_volume
                    total_cost = total_cost - back_order_goods_cost
                    back_order_goods_weight_list.append(back_order_goods_weight)
                    back_order_goods_volume_list.append(back_order_goods_volume)
                    back_order_goods_cost_list.append(back_order_goods_cost)
                    dn_detail_list[i].is_delete = True
                    dn_detail_list[i].save()
                    goods_qty_change.save()
                else:
                    waiting_list.append((dn_detail_list[i], goods_detail))
            else:
                continue
        if picking_list_label == 1:
            # 欠货单里有的行分到了货、有的行仍然无货：无货的行转到新的欠货单，
            # 否则单头进入待拣货后，这些行会一直卡在状态 2。欠货数之前已记过，这里不再累加。
            for waiting_detail, goods_detail in waiting_list:
                back_order_goods_volume = round(goods_detail.unit_volume * waiting_detail.goods_qty, 4)
                back_order_goods_weight = round((goods_detail.goods_weight * waiting_detail.goods_qty) / 1000, 4)
                back_order_goods_cost = round(goods_detail.goods_price * waiting_detail.goods_qty, 2)
                back_order_list.append(DnDetailModel(dn_code=back_order_dn_code,
                                                     dn_status=2,
                                                     customer=qs.customer,
                                                     goods_code=waiting_detail.goods_code,
                                                     goods_desc=waiting_detail.goods_desc,
                                                     goods_qty=waiting_detail.goods_qty,
                                                     goods_weight=back_order_goods_weight,
                                                     goods_volume=back_order_goods_volume,
                                                     goods_cost=back_order_goods_cost,
                                                     creater=str(staff_name),
                                                     back_order_label=True,
                                                     openid=self.request.auth.openid,
                                                     create_time=waiting_detail.create_time))
                back_order_list_label = 1
                total_weight = total_weight - back_order_goods_weight
                total_volume = total_volume - back_order_goods_volume
                total_cost = total_cost - back_order_goods_cost
                back_order_goods_weight_list.append(back_order_goods_weight)
                back_order_goods_volume_list.append(back_order_goods_volume)
                back_order_goods_cost_list.append(back_order_goods_cost)
                waiting_detail.is_delete = True
                waiting_detail.save()
            if back_order_list_label == 1:
                back_order_total_volume = sumOfList(back_order_goods_volume_list,
                                                    len(back_order_goods_volume_list))
                back_order_total_weight = sumOfList(back_order_goods_weight_list,
                                                    len(back_order_goods_weight_list))
                back_order_total_cost = sumOfList(back_order_goods_cost_list,
                                                    len(back_order_goods_cost_list))
                customer_city = customer.objects.filter(openid=self.request.auth.openid,
                                                        customer_name=str(qs.customer),
                                                        is_delete=False).first().customer_city
                warehouse_city = warehouse.objects.filter(
                    openid=self.request.auth.openid).first().warehouse_city
                transportation_fee = transportation.objects.filter(
                    Q(openid=self.request.auth.openid, send_city__icontains=warehouse_city,
                      receiver_city__icontains=customer_city,
                      is_delete=False) | Q(openid='init_data', send_city__icontains=warehouse_city,
                                           receiver_city__icontains=customer_city,
                                           is_delete=False))
                transportation_res = {
                    "detail": []
                }
                transportation_back_order_res = {
                    "detail": []
                }
                if len(transportation_fee) >= 1:
                    transportation_list = []
                    transportation_back_order_list = []
                    for k in range(len(transportation_fee)):
                        transportation_cost = transportation_calculate(total_weight,
                                                                       total_volume,
                                                                       transportation_fee[k].weight_fee,
                                                                       transportation_fee[k].volume_fee,
                                                                       transportation_fee[k].min_payment)
                        transportation_back_order_cost = transportation_calculate(back_order_total_weight,
                                                                       back_order_total_volume,
                                                                       transportation_fee[k].weight_fee,
                                                                       transportation_fee[k].volume_fee,
                                                                       transportation_fee[k].min_payment)
                        transportation_detail = {
                            "transportation_supplier": transportation_fee[k].transportation_supplier,
                            "transportation_cost": transportation_cost
                        }
                        transportation_back_order_detail = {
                            "transportation_supplier": transportation_fee[k].transportation_supplier,
                            "transportation_cost": transportation_back_order_cost
                        }
                        transportation_list.append(transportation_detail)
                        transportation_back_order_list.append(transportation_back_order_detail)
                    transportation_res['detail'] = transportation_list
                    transportation_back_order_res['detail'] = transportation_back_order_list
                DnListModel.objects.create(openid=self.request.auth.openid,
                                           dn_code=back_order_dn_code,
                                           dn_status=2,
                                           total_weight=back_order_total_weight,
                                           total_volume=back_order_total_volume,
                                           total_cost=back_order_total_cost,
                                           customer=qs.customer,
                                           creater=str(staff_name),
                                           bar_code=bar_code,
                                           back_order_label=True,
                                           transportation_fee=transportation_back_order_res,
                                           create_time=qs.create_time)
                scanner.objects.create(openid=self.request.auth.openid, mode="DN", code=back_order_dn_code,
                                       bar_code=bar_code)
                PickingListModel.objects.bulk_create(picking_list, batch_size=100)
                DnDetailModel.objects.bulk_create(back_order_list, batch_size=100)
                qs.total_weight = total_weight
                qs.total_volume = total_volume
                qs.total_cost = total_cost
                qs.transportation_fee = transportation_res
                qs.dn_status = 3
                qs.save()
            elif back_order_list_label == 0:
                PickingListModel.objects.bulk_create(picking_list, batch_size=100)
                qs.dn_status = 3
                qs.save()
        elif picking_list_label == 0:
            if back_order_list_label == 1:
                DnDetailModel.objects.bulk_create(back_order_list, batch_size=100)
                DnListModel.objects.create(openid=self.request.auth.openid,
                                           dn_code=back_order_dn_code,
                                           dn_status=2,
                                           total_weight=qs.total_weight,
                                           total_volume=qs.total_volume,
                                           total_cost=qs.total_cost,
                                           customer=qs.customer,
                                           creater=str(staff_name),
                                           bar_code=bar_code,
                                           back_order_label=True,
                                           transportation_fee=qs.transportation_fee,
                                           create_time=qs.create_time)
                scanner.objects.create(openid=self.request.auth.openid, mode="DN", code=back_order_dn_code,
                                       bar_code=bar_code)
                qs.is_delete = True
                qs.dn_status = 3
                qs.save()
        for line in release_lines:
            line['picked_qty'] = sum(pick.pick_qty for pick in picking_list if pick.goods_code == line['goods_code'])
            line['back_order_qty'] = line['need_qty'] - line['picked_qty']
        if picking_list_label == 1:
            result = 'partial' if back_order_list_label == 1 else 'all'
        else:
            result = 'none_to_backorder' if back_order_list_label == 1 else 'none'
        return {
            "dn_code": qs.dn_code,
            "result": result,
            "back_order_dn_code": back_order_dn_code if back_order_list_label == 1 else '',
            "lines": release_lines
        }

class DnPickingListViewSet(viewsets.ModelViewSet):
    """
        retrieve:
            Picklist for pk
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            return DnListModel.objects.filter(openid=self.request.auth.openid, id=id)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['retrieve']:
            return serializers.DNListGetSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    def retrieve(self, request, pk):
        qs = self.get_object()
        if qs.dn_status < 3:
            raise APIException({"detail": "No Picking List Been Created"})
        else:
            picking_qs = PickingListModel.objects.filter(openid=self.request.auth.openid, dn_code=qs.dn_code)
            serializer = serializers.DNPickingListGetSerializer(picking_qs, many=True)
            return Response(serializer.data, status=200)

class DnPickingListFilterViewSet(viewsets.ModelViewSet):
    """
        list:
            Picklist for Filter
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnPickingListFilter

    def get_queryset(self):
        if self.request.user:
            return PickingListModel.objects.filter(openid=self.request.auth.openid)
        else:
            return PickingListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['list']:
            return serializers.DNPickingCheckGetSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

class DnPickedViewSet(viewsets.ModelViewSet):
    """
        create:
            Finish Picked
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                return DnListModel.objects.filter(openid=self.request.auth.openid, is_delete=False)
            else:
                return DnListModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['create', 'update']:
            return serializers.DNListUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, pk):
        delete_data = stockbin.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                   goods_qty=0,
                                                   pick_qty=0,
                                                   picked_qty=0)
        if delete_data.exists():
            for i in delete_data:
                i.delete()
        qs = DnListModel.objects.select_for_update().get(pk=self.get_object().pk)
        if qs.dn_status != 3:
            raise APIException({"detail": "This dn Status Not Pre Pick"})
        else:
            data = self.request.data
            for i in range(len(data['goodsData'])):
                pick_qty_change = PickingListModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                                  dn_code=str(data['dn_code']),
                                                                  picking_status=0,
                                                                  t_code=str(data['goodsData'][i].get('t_code'))).first()
                if not pick_qty_change:
                    raise APIException({"detail": "Picking List Item Not Found"})
                if int(data['goodsData'][i].get('pick_qty')) < 0:
                    raise APIException({"detail": str(data['goodsData'][i].get('goods_code')) + " Picked Qty Must >= 0"})
                else:
                    if int(data['goodsData'][i].get('pick_qty')) > pick_qty_change.pick_qty:
                        raise APIException({"detail": str(data['goodsData'][i].get('goods_code')) + " Picked Qty Must Less Than Pick Qty"})
                    else:
                        continue
            qs.dn_status = 4
            short_pick = []
            staff_name = _resolve_operator_name(self.request)
            for j in range(len(data['goodsData'])):
                goods_qty_change = stocklist.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                            goods_code=str(data['goodsData'][j].get('goods_code'))).first()
                dn_detail = DnDetailModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                         dn_code=str(data['dn_code']),
                                                         customer=str(data['customer']),
                                                         goods_code=str(data['goodsData'][j].get('goods_code'))).first()
                bin_qty_change = stockbin.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                         t_code=str(data['goodsData'][j].get('t_code'))).first()
                pick_qty_change = PickingListModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                                  dn_code=str(data['dn_code']),
                                                                  picking_status=0,
                                                                  t_code=str(data['goodsData'][j].get('t_code'))).first()
                qtychangerecorder.objects.create(openid=self.request.auth.openid,
                                                 mode_code=dn_detail.dn_code,
                                                 bin_name=bin_qty_change.bin_name,
                                                 goods_code=bin_qty_change.goods_code,
                                                 goods_desc=bin_qty_change.goods_desc,
                                                 goods_qty=0 - int(data['goodsData'][j].get('pick_qty')),
                                                 store_code=bin_qty_change.t_code,
                                                 creater=str(staff_name)
                                                 )
                if int(data['goodsData'][j].get('pick_qty')) == pick_qty_change.pick_qty:
                    goods_qty_change.onhand_stock = goods_qty_change.onhand_stock - int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.pick_stock = goods_qty_change.pick_stock - int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.picked_stock = goods_qty_change.picked_stock + int(data['goodsData'][j].get('pick_qty'))
                    pick_qty_change.picked_qty = int(data['goodsData'][j].get('pick_qty'))
                    pick_qty_change.picking_status = 1
                    bin_qty_change.goods_qty = bin_qty_change.goods_qty - int(data['goodsData'][j].get('pick_qty'))
                    bin_qty_change.pick_qty = bin_qty_change.pick_qty - int(data['goodsData'][j].get('pick_qty'))
                    bin_qty_change.picked_qty = bin_qty_change.picked_qty + int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.save()
                    pick_qty_change.save()
                    bin_qty_change.save()
                elif int(data['goodsData'][j].get('pick_qty')) < pick_qty_change.pick_qty:
                    short_pick.append({
                        "bin_name": pick_qty_change.bin_name,
                        "goods_code": pick_qty_change.goods_code,
                        "short_qty": pick_qty_change.pick_qty - int(data['goodsData'][j].get('pick_qty'))
                    })
                    goods_qty_change.onhand_stock = goods_qty_change.onhand_stock - int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.pick_stock = goods_qty_change.pick_stock - pick_qty_change.pick_qty
                    goods_qty_change.picked_stock = goods_qty_change.picked_stock + int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.can_order_stock = goods_qty_change.can_order_stock + (int(pick_qty_change.pick_qty) - int(
                        data['goodsData'][j].get('pick_qty')))
                    pick_qty_change.picked_qty = int(data['goodsData'][j].get('pick_qty'))
                    pick_qty_change.picking_status = 1
                    bin_qty_change.goods_qty = bin_qty_change.goods_qty - int(data['goodsData'][j].get('pick_qty'))
                    bin_qty_change.pick_qty = bin_qty_change.pick_qty - pick_qty_change.pick_qty
                    bin_qty_change.picked_qty = bin_qty_change.picked_qty + int(data['goodsData'][j].get('pick_qty'))
                    goods_qty_change.save()
                    pick_qty_change.save()
                    bin_qty_change.save()
                sync_day_line(self.request.auth.openid, bin_qty_change.bin_name, bin_qty_change.goods_code, create=False)
                dn_detail.picked_qty = dn_detail.picked_qty + int(data['goodsData'][j].get('pick_qty'))
                if dn_detail.dn_status == 3:
                    dn_detail.dn_status = 4
                if dn_detail.pick_qty > 0:
                    dn_detail.pick_qty = 0
                dn_detail.save()
            if DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code']), dn_status=3).exists() is False:
                qs.save()
            back_order_dn_code = ''
            if short_pick and _is_truthy_flag(data.get('create_back_order', False)):
                back_order_dn_code = _create_short_pick_backorder(
                    self.request.auth.openid, qs, short_pick, staff_name
                )
            return Response({
                "Detail": "success",
                "short_pick": short_pick,
                "back_order_dn_code": back_order_dn_code,
            }, status=200)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        delete_data = stockbin.objects.select_for_update().filter(openid=self.request.auth.openid,
                                              goods_qty=0,
                                              pick_qty=0,
                                              picked_qty=0)
        if delete_data.exists():
            for i in delete_data:
                i.delete()
        data = self.request.data
        qs = self.get_queryset().select_for_update().filter(dn_code=data['dn_code']).first()
        if not qs or qs.dn_status != 3:
            raise APIException({"detail": "This dn Status Not Pre Pick"})
        else:
            for i in range(len(data['goodsData'])):
                pick_qty_change = PickingListModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                                  dn_code=str(data['dn_code']),
                                                                  picking_status=0,
                                                                  t_code=str(
                                                                      data['goodsData'][i].get('t_code'))).first()
                if not pick_qty_change:
                    raise APIException({"detail": "Picking List Item Not Found"})
                if int(data['goodsData'][i].get('picked_qty')) < 0:
                    raise APIException(
                        {"detail": str(data['goodsData'][i].get('goods_code')) + " Picked Qty Must >= 0"})
                else:
                    if int(data['goodsData'][i].get('picked_qty')) > pick_qty_change.pick_qty:
                        raise APIException(
                            {"detail": str(
                                data['goodsData'][i].get('goods_code')) + " Picked Qty Must Less Than Pick Qty"})
                    else:
                        continue
            qs.dn_status = 4
            short_pick = []
            staff_name = _resolve_operator_name(self.request)
            for j in range(len(data['goodsData'])):
                goods_qty_change = stocklist.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                            goods_code=str(
                                                                data['goodsData'][j].get('goods_code'))).first()
                dn_detail = DnDetailModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                         dn_code=str(data['dn_code']),
                                                         customer=str(data['customer']),
                                                         goods_code=str(data['goodsData'][j].get('goods_code'))).first()
                bin_qty_change = stockbin.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                         t_code=str(data['goodsData'][j].get('t_code'))).first()
                pick_qty_change = PickingListModel.objects.select_for_update().filter(openid=self.request.auth.openid,
                                                                  dn_code=str(data['dn_code']),
                                                                  picking_status=0,
                                                                  t_code=str(
                                                                      data['goodsData'][j].get('t_code'))).first()
                qtychangerecorder.objects.create(openid=self.request.auth.openid,
                                                 mode_code=dn_detail.dn_code,
                                                 bin_name=bin_qty_change.bin_name,
                                                 goods_code=bin_qty_change.goods_code,
                                                 goods_desc=bin_qty_change.goods_desc,
                                                 goods_qty=0 - int(data['goodsData'][j].get('picked_qty')),
                                                 store_code=bin_qty_change.t_code,
                                                 creater=str(staff_name)
                                                 )
                if int(data['goodsData'][j].get('picked_qty')) == pick_qty_change.pick_qty:
                    goods_qty_change.onhand_stock = goods_qty_change.onhand_stock - int(
                        data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.pick_stock = goods_qty_change.pick_stock - int(
                        data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.picked_stock = goods_qty_change.picked_stock + int(
                        data['goodsData'][j].get('picked_qty'))
                    pick_qty_change.picked_qty = int(data['goodsData'][j].get('picked_qty'))
                    pick_qty_change.picking_status = 1
                    bin_qty_change.goods_qty = bin_qty_change.goods_qty - int(data['goodsData'][j].get('picked_qty'))
                    bin_qty_change.pick_qty = bin_qty_change.pick_qty - int(data['goodsData'][j].get('picked_qty'))
                    bin_qty_change.picked_qty = bin_qty_change.picked_qty + int(data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.save()
                    pick_qty_change.save()
                    bin_qty_change.save()
                elif int(data['goodsData'][j].get('picked_qty')) < pick_qty_change.pick_qty:
                    short_pick.append({
                        "bin_name": pick_qty_change.bin_name,
                        "goods_code": pick_qty_change.goods_code,
                        "short_qty": pick_qty_change.pick_qty - int(data['goodsData'][j].get('picked_qty'))
                    })
                    goods_qty_change.onhand_stock = goods_qty_change.onhand_stock - int(
                        data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.pick_stock = goods_qty_change.pick_stock - pick_qty_change.pick_qty
                    goods_qty_change.picked_stock = goods_qty_change.picked_stock + int(
                        data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.can_order_stock = goods_qty_change.can_order_stock + (
                                int(pick_qty_change.pick_qty) - int(
                            data['goodsData'][j].get('picked_qty')))
                    pick_qty_change.picked_qty = int(data['goodsData'][j].get('picked_qty'))
                    pick_qty_change.picking_status = 1
                    bin_qty_change.goods_qty = bin_qty_change.goods_qty - int(data['goodsData'][j].get('picked_qty'))
                    bin_qty_change.pick_qty = bin_qty_change.pick_qty - pick_qty_change.pick_qty
                    bin_qty_change.picked_qty = bin_qty_change.picked_qty + int(data['goodsData'][j].get('picked_qty'))
                    goods_qty_change.save()
                    pick_qty_change.save()
                    bin_qty_change.save()
                sync_day_line(self.request.auth.openid, bin_qty_change.bin_name, bin_qty_change.goods_code, create=False)
                dn_detail.picked_qty = dn_detail.picked_qty + int(data['goodsData'][j].get('picked_qty'))
                if dn_detail.pick_qty > 0:
                    dn_detail.pick_qty = 0
                if PickingListModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code']), picking_status=0).exists():
                    dn_detail.save()
                else:
                    dn_detail.save()
                    # PDA 逐行提交：最后一行拣完时，整张单的明细一起变成"已拣货"，
                    # 否则先拣完的商品停在状态 3，发货时会被漏掉
                    DnDetailModel.objects.filter(openid=self.request.auth.openid, dn_code=str(data['dn_code']),
                                                 dn_status=3, is_delete=False).update(dn_status=4)
                    qs.save()
            back_order_dn_code = ''
            if short_pick and _is_truthy_flag(data.get('create_back_order', False)):
                back_order_dn_code = _create_short_pick_backorder(
                    self.request.auth.openid, qs, short_pick, staff_name
                )
            return Response({
                "Detail": "success",
                "short_pick": short_pick,
                "back_order_dn_code": back_order_dn_code,
            }, status=200)

class DnDispatchViewSet(viewsets.ModelViewSet):
    """
        create:
            Confirm Dispatch
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            return DnListModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['create']:
            return serializers.DNListUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, pk):
        qs = DnListModel.objects.select_for_update().get(pk=self.get_object().pk)
        if qs.dn_status != 4:
            raise APIException({"detail": "This DN Status Not Picked"})
        else:
            qs.dn_status = 5
            data = self.request.data
            staff_name = staff.objects.filter(openid=self.request.auth.openid,
                                              id=self.request.META.get('HTTP_OPERATOR')).first().staff_name
            if driverlist.objects.filter(openid=self.request.auth.openid,
                                         driver_name=str(data['driver']),
                                         is_delete=False).exists():
                driver = driverlist.objects.filter(openid=self.request.auth.openid,
                                                   driver_name=str(data['driver']),
                                                   is_delete=False).first()
                dn_detail = DnDetailModel.objects.filter(openid=self.request.auth.openid,
                                                         dn_code=str(data['dn_code']),
                                                         dn_status=4, customer=qs.customer,
                                                         )
                pick_qty_change = PickingListModel.objects.filter(openid=self.request.auth.openid,
                                                                  dn_code=str(data['dn_code']))
                for i in range(len(dn_detail)):
                    goods_qty_change = stocklist.objects.filter(openid=self.request.auth.openid,
                                                                goods_code=dn_detail[i].goods_code).first()
                    goods_qty_change.goods_qty = goods_qty_change.goods_qty - dn_detail[i].picked_qty
                    goods_qty_change.picked_stock = goods_qty_change.picked_stock - dn_detail[i].picked_qty
                    dn_detail[i].dn_status = 5
                    dn_detail[i].intransit_qty = dn_detail[i].picked_qty
                    dn_detail[i].save()
                    goods_qty_change.save()
                    if goods_qty_change.is_blank():
                        goods_qty_change.delete()
                for j in range(len(pick_qty_change)):
                    bin_qty_change = stockbin.objects.filter(openid=self.request.auth.openid,
                                                             goods_code=pick_qty_change[j].goods_code,
                                                             bin_name=pick_qty_change[j].bin_name,
                                                             t_code=pick_qty_change[j].t_code).first()
                    bin_qty_change.picked_qty = bin_qty_change.picked_qty - pick_qty_change[j].picked_qty
                    bin_qty_change.save()
                    bin_stock_check = stockbin.objects.filter(openid=self.request.auth.openid,
                                                              goods_code=pick_qty_change[j].goods_code,
                                                              bin_name=pick_qty_change[j].bin_name,
                                                              t_code=pick_qty_change[j].t_code).first()
                    if bin_stock_check.goods_qty == 0 and bin_stock_check.pick_qty == 0 and bin_stock_check.picked_qty == 0:
                        bin_stock_check.delete()
                        if stockbin.objects.filter(openid=self.request.auth.openid,
                                                   bin_name=bin_stock_check.bin_name,
                                                   goods_qty__gt=0).exists() is False:
                            binset.objects.filter(openid=self.request.auth.openid,
                                                  bin_name=pick_qty_change[j].bin_name).update(empty_label=True)
                driverdispatch.objects.create(openid=self.request.auth.openid,
                                              driver_name=driver.driver_name,
                                              dn_code=str(data['dn_code']),
                                              contact=driver.contact,
                                              creater=str(staff_name))
                qs.save()
                return Response({"detail": "success"}, status=200)
            else:
                raise APIException({"detail": "Driver Does Not Exists"})

class DnPODViewSet(viewsets.ModelViewSet):
    """
        create:
            Confirm Dispatch
    """
    pagination_class = MyPageNumberPagination
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            return DnListModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['create']:
            return serializers.DNListUpdateSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    @transaction.atomic
    def create(self, request, pk):
        qs = DnListModel.objects.select_for_update().get(pk=self.get_object().pk)
        if qs.dn_status != 5:
            raise APIException({"detail": "This DN Status Not Intran-Sit"})
        else:
            qs.dn_status = 6
            data = self.request.data
            for i in range(len(data['goodsData'])):
                delivery_damage_qty = data['goodsData'][i].get('delivery_damage_qty')
                delivery_actual_qty = data['goodsData'][i].get('intransit_qty')
                if delivery_actual_qty < 0:
                    raise APIException({"detail": "Delivery Actual QTY Must >= 0"})
                else:
                    if delivery_damage_qty < 0:
                        raise APIException({"detail": "Delivery Damage QTY Must >= 0"})
            dn_detail = DnDetailModel.objects.filter(openid=self.request.auth.openid,
                                                     dn_code=str(data['dn_code']),
                                                     dn_status=5, customer=qs.customer,
                                                     )
            for j in range(len(data['goodsData'])):
                delivery_damage_qty = data['goodsData'][j].get('delivery_damage_qty')
                delivery_actual_qty = data['goodsData'][j].get('intransit_qty')
                goods_code = data['goodsData'][j].get('goods_code')
                if delivery_damage_qty > 0:
                    goods_detail = dn_detail.filter(goods_code=goods_code).first()
                    if delivery_actual_qty > goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.delivery_more_qty = delivery_actual_qty - goods_detail.intransit_qty
                        goods_detail.delivery_damage_qty = delivery_damage_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    elif delivery_actual_qty < goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.delivery_shortage_qty = goods_detail.intransit_qty - delivery_actual_qty
                        goods_detail.delivery_damage_qty = delivery_damage_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    elif delivery_actual_qty == goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.delivery_damage_qty = delivery_damage_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    else:
                        continue
                    goods_detail.save()
                elif delivery_damage_qty == 0:
                    goods_detail = dn_detail.filter(goods_code=goods_code).first()
                    if delivery_actual_qty > goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.delivery_more_qty = delivery_actual_qty - goods_detail.intransit_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    elif delivery_actual_qty < goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.delivery_shortage_qty = goods_detail.intransit_qty - delivery_actual_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    elif delivery_actual_qty == goods_detail.intransit_qty:
                        goods_detail.delivery_actual_qty = delivery_actual_qty
                        goods_detail.intransit_qty = 0
                        goods_detail.dn_status = 6
                    else:
                        continue
                    goods_detail.save()
            qs.save()
            return Response({"detail": "success"}, status=200)

class FileListDownloadView(viewsets.ModelViewSet):
    renderer_classes = (FileListRenderCN, ) + tuple(api_settings.DEFAULT_RENDERER_CLASSES)
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnListFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                qs = DnListModel.objects.filter(
                    Q(openid=self.request.auth.openid, is_delete=False) & ~Q(customer=''))
            else:
                qs = DnListModel.objects.filter(
                    Q(openid=self.request.auth.openid, id=id, is_delete=False) & ~Q(customer=''))
            return _scope_customer_qs(self.request, qs)
        else:
            return DnListModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['list']:
            return serializers.FileListRenderSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    def get_lang(self, data):
        lang = self.request.META.get('HTTP_LANGUAGE')
        if lang:
            if lang == 'zh-hans':
                return FileListRenderCN().render(data)
            else:
                return FileListRenderEN().render(data)
        else:
            return FileListRenderEN().render(data)

    def list(self, request, *args, **kwargs):
        from datetime import datetime
        dt = datetime.now()
        data = (
            FileListRenderSerializer(instance).data
            for instance in self.filter_queryset(self.get_queryset())
        )
        renderer = self.get_lang(data)
        response = StreamingHttpResponse(
            renderer,
            content_type="text/csv"
        )
        response['Content-Disposition'] = "attachment; filename='dnlist_{}.csv'".format(str(dt.strftime('%Y%m%d%H%M%S%f')))
        return response

class FileDetailDownloadView(viewsets.ModelViewSet):
    renderer_classes = (FileDetailRenderCN, ) + tuple(api_settings.DEFAULT_RENDERER_CLASSES)
    filter_backends = [DjangoFilterBackend, OrderingFilter, ]
    ordering_fields = ['id', "create_time", "update_time", ]
    filter_class = DnDetailFilter

    def get_project(self):
        try:
            id = self.kwargs.get('pk')
            return id
        except:
            return None

    def get_queryset(self):
        id = self.get_project()
        if self.request.user:
            if id is None:
                qs = DnDetailModel.objects.filter(openid=self.request.auth.openid, is_delete=False)
            else:
                qs = DnDetailModel.objects.filter(openid=self.request.auth.openid, id=id, is_delete=False)
            return _scope_customer_qs(self.request, qs)
        else:
            return DnDetailModel.objects.none()

    def get_serializer_class(self):
        if self.action in ['list']:
            return serializers.FileDetailRenderSerializer
        else:
            return self.http_method_not_allowed(request=self.request)

    def get_lang(self, data):
        lang = self.request.META.get('HTTP_LANGUAGE')
        if lang:
            if lang == 'zh-hans':
                return FileDetailRenderCN().render(data)
            else:
                return FileDetailRenderEN().render(data)
        else:
            return FileDetailRenderEN().render(data)

    def list(self, request, *args, **kwargs):
        from datetime import datetime
        dt = datetime.now()
        data = (
            FileDetailRenderSerializer(instance).data
            for instance in self.filter_queryset(self.get_queryset())
        )
        renderer = self.get_lang(data)
        response = StreamingHttpResponse(
            renderer,
            content_type="text/csv"
        )
        response['Content-Disposition'] = "attachment; filename='dndetail_{}.csv'".format(str(dt.strftime('%Y%m%d%H%M%S%f')))
        return response
