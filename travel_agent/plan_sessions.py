"""Short-lived local Streamlit planning leases, never a cloud/session account store.

The browser owns an opaque cookie; the URL carries only a public resume marker.
No new planning thread is started by a lookup. All entries live in one process.
"""
from copy import deepcopy
from dataclasses import dataclass
import secrets
import threading
import time


@dataclass
class Entry:
    job:object
    payload:dict
    owner:str
    last_seen:float
    state:str="running"
    changed_at:float=0.0


class LocalPlanRegistry:
    GRACE=30
    RETAIN=900

    def __init__(self,*,clock=time.monotonic,watchdog=True):
        self.clock=clock;self.watchdog=watchdog
        self.lock=threading.RLock();self.entries={};self.thread=None

    def _sweep(self,now):
        for token,e in list(self.entries.items()):
            if e.state=="running":
                if e.job.finished.is_set():e.state="complete";e.changed_at=now
                elif now-e.last_seen>=self.GRACE:
                    e.job.cancelled.set();e.job=None;e.state="expired";e.changed_at=now
            elif now-e.changed_at>=self.RETAIN:
                self.entries.pop(token,None)

    def sweep(self):
        with self.lock:self._sweep(self.clock())

    def _loop(self):
        while True:
            time.sleep(3)
            with self.lock:
                self._sweep(self.clock())
                if not self.entries:self.thread=None;return

    def register(self,job,payload,owner):
        with self.lock:
            now=self.clock();self._sweep(now)
            token=secrets.token_urlsafe(24)
            self.entries[token]=Entry(job,deepcopy(payload),owner,now,changed_at=now)
            if self.watchdog and self.thread is None:
                self.thread=threading.Thread(target=self._loop,daemon=True,name="suifeng-local-job-lease");self.thread.start()
            return token

    def peek(self,token):
        with self.lock:
            self._sweep(self.clock());e=self.entries.get(token)
            return e.state if e else "missing"

    def resume(self,token,owner):
        with self.lock:
            now=self.clock();self._sweep(now);e=self.entries.get(token)
            if not e:return {"state":"missing"}
            if e.state in ("running","complete","claimed"):
                e.owner=owner;e.last_seen=now
                return {"state":e.state,"job":e.job,"payload":deepcopy(e.payload)}
            return {"state":e.state,"payload":deepcopy(e.payload)}

    def touch(self,token,owner,job):
        with self.lock:
            now=self.clock();self._sweep(now);e=self.entries.get(token)
            if not e or e.owner!=owner or e.job is not job or e.state not in ("running","complete","claimed"):return False
            e.last_seen=now;return True

    def claim(self,token,owner,job):
        with self.lock:
            now=self.clock();self._sweep(now);e=self.entries.get(token)
            if not e or e.owner!=owner or e.job is not job or e.state not in ("complete","claimed"):return False
            e.state="claimed";e.changed_at=now;return True

    def cancel(self,token,owner,job):
        with self.lock:
            now=self.clock();self._sweep(now);e=self.entries.get(token)
            if not e or e.owner!=owner or e.job is not job:return False
            job.cancelled.set();e.job=None;e.state="cancelled";e.changed_at=now;return True


registry=LocalPlanRegistry()
