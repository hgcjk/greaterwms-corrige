from datetime import date, datetime
from rest_framework.exceptions import APIException


def parse_expiry_date(value):
    if value in (None, ''):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if not raw or raw.lower() in ('none', 'null', 'nan'):
        return None
    for fmt in ('%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(raw[:10], fmt).date()
        except ValueError:
            continue
    raise APIException({"detail": f"Invalid Expiry Date '{raw}', Expected YYYY-MM-DD"})
