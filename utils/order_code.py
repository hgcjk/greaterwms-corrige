from django.utils import timezone

SERIAL_WIDTH = 4


def next_order_code(model, field, prefix, openid):
    """
    生成当天的下一个单号：前缀 + 8 位日期 + 4 位流水号，例如 DN202612270001。

    普通建单和欠货拆单必须都用这个函数（issues/017）。流水号取当天已有单号里的最大值 + 1，
    已删除的单也算在内，避免把用过的单号再发一次。旧格式（流水号不补零）也能识别。
    """
    head = prefix + timezone.now().strftime('%Y%m%d')
    codes = model.objects.filter(openid=openid, **{field + '__startswith': head}).values_list(field, flat=True)
    serials = [int(code[len(head):]) for code in codes if code[len(head):].isdigit()]
    return head + str(max(serials, default=0) + 1).zfill(SERIAL_WIDTH)
