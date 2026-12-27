"""
员工角色。权限判断全靠这几个英文代码，所以写库前必须统一（docs/learning/issues/024）。
"""
ADMIN = 'Admin'
MANAGER_ROLES = ('Admin', 'Manager', 'Supervisor')
OPERATION_ROLES = ('Inbound', 'Outbound', 'StockControl')
PORTAL_ROLES = ('Customer', 'Supplier')
ALL_ROLES = MANAGER_ROLES + OPERATION_ROLES + PORTAL_ROLES

# 中文界面会把角色显示成中文；旧版前端保存时可能把中文原样发回来
ALIASES = {
    '管理员': 'Admin', '经理': 'Manager', '主管': 'Supervisor',
    '收货组': 'Inbound', '发货组': 'Outbound', '库存管理': 'StockControl', '库存控制': 'StockControl',
    '客户': 'Customer', '供应商': 'Supplier',
    'Inbount': 'Inbound',   # 旧版英文界面下拉框的拼写错误
}


def normalize_role(value):
    """返回标准角色代码；认不出来时返回 None，由调用方拒绝"""
    text = str(value or '').strip()
    text = ALIASES.get(text, text)
    return text if text in ALL_ROLES else None
