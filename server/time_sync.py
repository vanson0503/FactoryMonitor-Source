"""Persistent time alignment requests for all registered workstations."""
import configparser
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .database import Device
from shared.time_sync import valid_endpoint


class TimeResult(BaseModel):
    status: str = Field(pattern='^(success|failed)$')
    detail: str = Field(default='', max_length=500)


def install_time_sync(app, settings, db, admin, agent):
    config_path = Path(__file__).with_name('time_sync.ini')

    def config():
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(config_path, encoding='utf-8')
        url = parser.get('SFC', 'url', fallback='').strip()
        dut = parser.get('SFC', 'dut_id', fallback='').strip()
        return url, dut

    def store():
        conn = sqlite3.connect(Path(settings.data_dir) / 'time-sync.sqlite', timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, device INTEGER, status TEXT, detail TEXT, created REAL, updated REAL)')
        conn.execute("UPDATE jobs SET status='failed',detail='Hết thời gian phản hồi' WHERE status='running' AND updated < ?", (time.time()-120,))
        conn.commit()
        return conn

    def clear(device_id):
        with closing(store()) as c, c:
            c.execute('DELETE FROM jobs WHERE device=?', (device_id,))
    app.state.clear_device_time_sync = clear

    @app.get('/api/v1/time-sync')
    def status(account=Depends(admin), d=Depends(db)):
        url, dut = config()
        with closing(store()) as c:
            rows = [dict(row) for row in c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 500')]
        return {'configured': bool(valid_endpoint(url) and dut), 'jobs': rows}

    @app.post('/api/v1/time-sync')
    def queue(account=Depends(admin), d=Depends(db)):
        url, dut = config()
        if not valid_endpoint(url) or not dut:
            raise HTTPException(409, 'Cấu hình URL và dut_id trong server/time_sync.ini trước')
        ids = list(d.scalars(select(Device.id).where(Device.revoked == False)))
        with closing(store()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            count = 0
            for device in ids:
                if c.execute("SELECT 1 FROM jobs WHERE device=? AND status IN ('queued','running')", (device,)).fetchone():
                    continue
                now = time.time()
                c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)', (str(uuid4()), device, 'queued', '', now, now))
                count += 1
        return {'queued': count}

    @app.post('/api/v1/agents/time-sync/claim')
    def claim(device=Depends(agent)):
        with closing(store()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute("SELECT id FROM jobs WHERE device=? AND status='queued' ORDER BY created LIMIT 1", (device.id,)).fetchone()
            if not row:
                return None
            c.execute("UPDATE jobs SET status='running',updated=? WHERE id=?", (time.time(), row['id']))
        url, dut = config()
        return {'id': row['id'], 'url': url, 'dut_id': dut}

    @app.post('/api/v1/agents/time-sync/{job}/result')
    def result(job: str, body: TimeResult, device=Depends(agent)):
        with closing(store()) as c, c:
            result = c.execute("UPDATE jobs SET status=?,detail=?,updated=? WHERE id=? AND device=? AND status='running'",
                               (body.status, body.detail, time.time(), job, device.id))
            if not result.rowcount:
                raise HTTPException(404, 'Không tìm thấy lệnh đặt giờ')
        return {'ok': True}
