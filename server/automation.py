import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, Field


class Step(BaseModel):
    op: Literal["open", "close", "wait"]
    app: str = Field(min_length=1, max_length=1024)
    title: str = Field(default="", max_length=160)

    def valid_app(self):
        return self.app.startswith("/") or bool(re.fullmatch(r"MAIN_APP|UPDATE_APP|APP_[A-Z0-9_]{1,48}", self.app))


class Task(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    action: Literal["restart", "update"] | None = None
    steps: list[Step] | None = Field(default=None,min_length=1,max_length=32)


class Targets(BaseModel):
    devices: list[int] = Field(min_length=1, max_length=500)


class Progress(BaseModel):
    state: Literal["closing", "opening", "waiting", "success", "failed"]
    detail: str = Field(default="", max_length=300)


def install_automation(app, settings, db, admin, remote_device, get_device):
    def store():
        path = Path(settings.data_dir) / "automation.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,name TEXT,action TEXT);
            CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,task INTEGER,device INTEGER,
                state TEXT,detail TEXT DEFAULT '',updated REAL);
            CREATE UNIQUE INDEX IF NOT EXISTS busy_device ON runs(device)
                WHERE state NOT IN ('success','failed');
        """)
        conn.execute("UPDATE runs SET state='failed',detail='Hết thời gian chờ máy trạm' WHERE state NOT IN ('success','failed') AND updated < ?", (time.time()-300,))
        conn.commit()
        return conn

    def desktop(authorization: str = Header(default=""), d=Depends(db)):
        device = remote_device(d, authorization)
        if not device:
            raise HTTPException(401)
        return device.id

    def clear_device_runs(device_id):
        path = Path(settings.data_dir) / "automation.sqlite"
        if path.is_file():
            with closing(store()) as c, c:
                c.execute("DELETE FROM runs WHERE device=?", (device_id,))

    app.state.clear_device_automation = clear_device_runs

    @app.get("/api/v1/automation")
    def overview(account=Depends(admin)):
        with closing(store()) as c:
            return dict(tasks=[dict(r) for r in c.execute("SELECT * FROM tasks ORDER BY id")],
                        runs=[dict(r) for r in c.execute("SELECT runs.*,tasks.name FROM runs JOIN tasks ON tasks.id=runs.task ORDER BY runs.id DESC LIMIT 200")])

    def serialize_task(body):
        if (body.action is None) == (body.steps is None) or (body.steps and body.steps[-1].op == "open"):
            raise HTTPException(422,"Bước cuối cần đóng ứng dụng hoặc chờ cửa sổ")
        if body.steps and any(not step.valid_app() or "\x00" in step.app for step in body.steps):
            raise HTTPException(422, "Nhập đường dẫn tuyệt đối đến file ứng dụng")
        action = json.dumps([s.model_dump() for s in body.steps]) if body.steps else body.action
        if not body.name.strip():
            raise HTTPException(422)
        return action

    @app.post("/api/v1/automation")
    def create(body: Task, account=Depends(admin)):
        action = serialize_task(body)
        with closing(store()) as c, c:
            return {"id": c.execute("INSERT INTO tasks(name,action) VALUES(?,?)",(body.name.strip(),action)).lastrowid}

    @app.put("/api/v1/automation/{task}")
    def update(task: int, body: Task, account=Depends(admin)):
        action = serialize_task(body)
        with closing(store()) as c, c:
            result = c.execute("UPDATE tasks SET name=?,action=? WHERE id=?", (body.name.strip(), action, task))
            if not result.rowcount:
                raise HTTPException(404)
        return {"id": task}

    @app.post("/api/v1/automation/{task}/run")
    def run(task: int, body: Targets, account=Depends(admin), d=Depends(db)):
        with closing(store()) as c, c:
            if not c.execute("SELECT id FROM tasks WHERE id=?", (task,)).fetchone():
                raise HTTPException(404)
            for device in set(body.devices):
                get_device(d, device)
                try:
                    c.execute("INSERT INTO runs(task,device,state,updated) VALUES(?,?,'queued',?)",(task,device,time.time()))
                except sqlite3.IntegrityError:
                    raise HTTPException(409, "Máy đang có tác vụ")
        return {"ok": True}

    @app.post("/api/v1/agents/automation/claim")
    def claim(device=Depends(desktop)):
        with closing(store()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT runs.id,tasks.action FROM runs JOIN tasks ON tasks.id=runs.task WHERE device=? AND state='queued'",(device,)).fetchone()
            if row:
                c.execute("UPDATE runs SET state='running',updated=? WHERE id=?",(time.time(),row["id"]))
            if row and row["action"].startswith("["):
                return {"id":row["id"], "action":json.loads(row["action"])}
            return dict(row) if row else None

    @app.post("/api/v1/agents/automation/{job}/progress")
    def progress(job: int, body: Progress, device=Depends(desktop)):
        with closing(store()) as c, c:
            updated = c.execute("UPDATE runs SET state=?,detail=?,updated=? WHERE id=? AND device=? AND state NOT IN ('queued','success','failed')",
                                (body.state,body.detail,time.time(),job,device))
            if not updated.rowcount:
                raise HTTPException(409)
        return {"ok": True}
