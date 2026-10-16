from unittest.mock import patch
from app.core import events


def test_opted_out_consumer_does_not_receive_in_app_notification():
    with patch.object(events,"execute_query",return_value=[{"in_app":False}]) as query:
        events.notify("consumer",7,"Booking","Updated",3)
    query.assert_called_once()


def test_missing_preference_keeps_in_app_notifications_enabled():
    with patch.object(events,"execute_query",side_effect=[[],1]) as query:
        events.notify("consumer",7,"Booking","Updated",3)
    assert query.call_count==2
    assert query.call_args.args[1]==("consumer",7,"Booking","Updated",3)
