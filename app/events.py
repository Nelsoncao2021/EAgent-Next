"""Tiny publish/subscribe hub used to push backend events to the UI (SSE)."""
import queue
import threading


class EventHub:
    def __init__(self):
        self._lock = threading.Lock()
        self._clients = []

    def subscribe(self):
        q = queue.Queue(maxsize=1000)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def publish(self, event, data):
        payload = (event, data)
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(payload)
            except Exception:
                pass

    def client_count(self):
        with self._lock:
            return len(self._clients)
