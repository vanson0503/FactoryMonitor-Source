"""Read the SFC time response used by Time_Set.py."""
import json
import re
from datetime import datetime
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def valid_endpoint(value):
    try:
        url = urlsplit(value)
        return url.scheme in ('http', 'https') and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def fetch_sfc_time(url, dut_id):
    if not valid_endpoint(url):
        raise ValueError('Địa chỉ SFC không hợp lệ')
    body = json.dumps({'data_type': 'GET_SFC_TIME', 'dut_id': dut_id, 'data': {}}).encode()
    request = Request(url, data=body, headers={'Content-Type': 'application/json'}, method='POST')
    with urlopen(request, timeout=10) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Phản hồi SFC quá lớn')
    data = json.loads(raw)
    if isinstance(data, str):
        data = json.loads(data)
    value = data['data']['TIME']
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?', value):
        raise ValueError('Định dạng thời gian SFC không hợp lệ')
    datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value
