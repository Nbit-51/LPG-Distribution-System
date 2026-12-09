import asyncio
from collections import defaultdict
import json
import threading
import time
from app.database import execute_query


class EventBroker:
    """In-process scoped pub/sub for SSE notifications without holding DB connections."""

    MAX_SUBSCRIBERS = 200
    QUEUE_SIZE = 50

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers = defaultdict(set)  # channel -> set[(loop, queue)]

    def subscribe(self, channels):
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue(maxsize=self.QUEUE_SIZE)
        entry = (loop, queue)
        with self._lock:
            total = sum(len(entries) for entries in self._subscribers.values())
            if total >= self.MAX_SUBSCRIBERS:
                raise RuntimeError("Too many active event streams.")
            for channel in channels:
                self._subscribers[channel].add(entry)
        return queue, entry

    def unsubscribe(self, channels, entry):
        with self._lock:
            for channel in channels:
                bucket = self._subscribers.get(channel)
                if bucket:
                    bucket.discard(entry)
                    if not bucket:
                        del self._subscribers[channel]

    def publish(self, channels, payload):
        with self._lock:
            targets = []
            for channel in channels:
                targets.extend(self._subscribers.get(channel, ()))
        if not targets:
            return
        seen = set()
        for loop, queue in targets:
            if id(queue) in seen:
                continue
            seen.add(id(queue))
            try:
                loop.call_soon_threadsafe(self._enqueue, queue, payload)
            except RuntimeError:
                pass

    @staticmethod
    def _enqueue(queue, payload):
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass


broker = EventBroker()


def publish_event(channels, payload):
    try:
        broker.publish(channels, {**payload, "ts": int(time.time())})
    except Exception:
        pass


def audit(actor, action, entity, entity_id, metadata=None):
    event_id = execute_query(
        "INSERT INTO platform_events (actor_type, actor_id, action, entity_type, entity_id, metadata) VALUES (%s,%s,%s,%s,%s,%s)",
        (actor.get("kind", "system"), actor.get("id"), action, entity, str(entity_id), json.dumps(metadata or {}, default=str)), fetch=False,
    )
    channels = [("global_admin", 0)]
    if actor and actor.get("agency_id"):
        channels.append(("agency", int(actor["agency_id"])))
    if entity == "agency" and str(entity_id).isdigit():
        channels.append(("agency", int(entity_id)))
    publish_event(channels, {"type": "audit", "action": action, "entity_type": entity, "entity_id": str(entity_id)})
    return event_id


def notify(kind, recipient_id, title, message, booking_id=None):
    if kind == "consumer":
        preferences = execute_query("SELECT in_app FROM consumer_preferences WHERE consumer_id=%s", (recipient_id,))
        if preferences and not preferences[0]["in_app"]:
            return
    execute_query(
        "INSERT INTO notifications (recipient_type,recipient_id,title,message,booking_id) VALUES (%s,%s,%s,%s,%s)",
        (kind, recipient_id, title, message, booking_id), fetch=False,
    )
    publish_event([(kind, recipient_id)], {"type": "notification", "title": title, "message": message, "booking_id": booking_id})
