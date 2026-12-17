import asyncio
import threading

import pytest

from server_async import ExamAsyncServer
from session import SessionManager
from tests.test_server_async import _MockStore


@pytest.mark.asyncio
async def test_session_persistence_lock_cannot_block_event_loop():
    sessions = SessionManager()
    token = sessions.create("already-logged-in").token
    locked = threading.Event()
    release = threading.Event()
    watchdog_expired = threading.Event()

    def slow_persistence():
        # SessionManager holds this mutex while committing another student's
        # durable session. A cache read must never acquire it on the event loop.
        with sessions._lock:
            locked.set()
            if not release.wait(3):
                watchdog_expired.set()

    class Writer:
        def write(self, data):
            pass

        async def drain(self):
            pass

    thread = threading.Thread(target=slow_persistence)
    thread.start()
    assert locked.wait(1)
    server = ExamAsyncServer(session_mgr=sessions, store=_MockStore())
    request = asyncio.create_task(server._dispatch(
        msg={"type": "HEARTBEAT", "session": token}, peer_ip="127.0.0.1",
        conn_id=1, bound_session=token, writer=Writer(),
    ))
    try:
        await asyncio.sleep(.03)
        assert not watchdog_expired.is_set(), "Session disk lock blocked unrelated event-loop work"
    finally:
        release.set()
        await asyncio.wait_for(request, 2)
        thread.join(1)
        sessions.close()
