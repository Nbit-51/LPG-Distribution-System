import asyncio
import json
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from app.core.access import principal
from app.core.events import broker
from app.database import execute_query

router=APIRouter(tags=["Notifications"])


@router.get("/notifications")
def notifications(limit:int=Query(50,ge=1,le=200),user=Depends(principal)):
    return execute_query("SELECT * FROM notifications WHERE recipient_type=%s AND recipient_id=%s ORDER BY notification_id DESC LIMIT %s",(user["kind"],user["id"],limit))


@router.patch("/notifications/{notification_id}/read")
def mark_read(notification_id:int,user=Depends(principal)):
    execute_query("UPDATE notifications SET is_read=TRUE WHERE notification_id=%s AND recipient_type=%s AND recipient_id=%s",(notification_id,user["kind"],user["id"]),fetch=False)
    return {"message":"Notification marked read."}


@router.get("/events/stream")
async def event_stream(request: Request, user=Depends(principal)):
    channels = [(user["kind"], user["id"])]
    if user["kind"] == "admin":
        if user.get("role") == "superadmin":
            channels.append(("global_admin", 0))
        elif user.get("agency_id") is not None:
            channels.append(("agency", int(user["agency_id"])))
    try:
        queue, entry = broker.subscribe(channels)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))

    async def stream():
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: update\ndata: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(channels, entry)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
