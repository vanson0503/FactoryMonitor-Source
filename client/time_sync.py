"""Apply the same SFC time as Time_Set.py from the privileged Linux agent."""
import shutil
import subprocess
from shared.time_sync import fetch_sfc_time


def sync_time(url, dut_id):
    value = fetch_sfc_time(url, dut_id)
    subprocess.run(['date', '--set', value], check=True, capture_output=True, text=True, timeout=15)
    hwclock = shutil.which('hwclock')
    if hwclock:
        try:
            subprocess.run([hwclock, '--systohc'], check=True, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return 'Đã đặt giờ hệ thống; không ghi được đồng hồ phần cứng.'
    return 'Đã đặt giờ hệ thống theo SFC.'


def handle_time_sync(client):
    response = client.post('/api/v1/agents/time-sync/claim')
    response.raise_for_status()
    job = response.json()
    if not job:
        return
    try:
        detail = sync_time(job['url'], job['dut_id'])
        status = 'success'
    except Exception as exc:
        detail, status = str(exc)[:500], 'failed'
    client.post(f"/api/v1/agents/time-sync/{job['id']}/result",
                json={'status': status, 'detail': detail}).raise_for_status()
