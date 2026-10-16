from fastapi import APIRouter, Depends, Query
from app.core.access import principal
from app.database import execute_query

router=APIRouter(tags=["Notifications"])


@router.get("/notifications")
def notifications(limit:int=Query(50,ge=1,le=200),user=Depends(principal)):
    return execute_query("SELECT * FROM notifications WHERE recipient_type=%s AND recipient_id=%s ORDER BY notification_id DESC LIMIT %s",(user["kind"],user["id"],limit))


@router.patch("/notifications/{notification_id}/read")
def mark_read(notification_id:int,user=Depends(principal)):
    execute_query("UPDATE notifications SET is_read=TRUE WHERE notification_id=%s AND recipient_type=%s AND recipient_id=%s",(notification_id,user["kind"],user["id"]),fetch=False)
    return {"message":"Notification marked read."}
