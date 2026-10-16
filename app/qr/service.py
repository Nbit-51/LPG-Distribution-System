import base64
import io
import json

import qrcode
from fastapi import HTTPException

from app.delivery import service as delivery


def _render_qr(payload):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(json.dumps(payload))
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def generate_qr(booking_id, actor):
    verification = delivery.issue_verification(booking_id, actor)
    payload = {"booking_id": booking_id, "assignment_id": verification["assignment_id"], "token": verification["qr_token"]}
    png = _render_qr(payload)
    return {"booking_id": booking_id, "assignment_id": verification["assignment_id"],
            "token": verification["qr_token"], "qr_payload": payload, "expires_at": verification["expires_at"],
            "png_b64": base64.b64encode(png).decode(), "qr_image_b64": base64.b64encode(png).decode(), "png_bytes": png}


def get_qr(booking_id, actor):
    return generate_qr(booking_id, actor)


def process_scan(token, action, actor):
    delivery.require_approved(actor)
    if action != "mark_delivered":
        raise HTTPException(409, "Open assigned delivery details directly. QR tokens are single-use delivery confirmations.")
    result = delivery.complete_qr(token, actor)
    return {**result, "valid": True, "scan_result": "valid", "message": "Delivery confirmed with the consumer's QR token."}
