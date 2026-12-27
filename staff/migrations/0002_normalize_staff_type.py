from django.db import migrations
from utils.roles import ALIASES


def normalize(apps, schema_editor):
    """旧版界面可能把角色存成中文或拼错的英文，权限判断会认不出来，这里统一成标准代码"""
    Staff = apps.get_model('staff', 'ListModel')
    for label, code in ALIASES.items():
        Staff.objects.filter(staff_type=label).update(staff_type=code)


class Migration(migrations.Migration):

    dependencies = [('staff', '0001_initial')]

    operations = [migrations.RunPython(normalize, migrations.RunPython.noop)]
