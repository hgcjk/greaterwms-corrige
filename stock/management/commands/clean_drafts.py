from django.core.management.base import BaseCommand
from utils.draft_cleaner import clean_expired_drafts


class Command(BaseCommand):
    help = '清理超过 24 小时未填写往来方且无明细的 ASN / DN 空草稿单及对应条码'

    def add_arguments(self, parser):
        parser.add_argument('--openid', type=str, default=None, help='仅清理指定仓库 openid')
        parser.add_argument('--hours', type=int, default=24, help='过期小时数（默认 24）')

    def handle(self, *args, **options):
        res = clean_expired_drafts(openid=options['openid'], hours=options['hours'])
        self.stdout.write(f"已清理空草稿单：ASN {res['asn_cleaned']} 张，DN {res['dn_cleaned']} 张")
