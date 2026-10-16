"""Exercise the platform against a disposable LOCAL MySQL database, never real records.

Uses configured DB_USER/DB_PASSWORD; requires CREATE DATABASE on localhost.
The random database is removed in finally, including on assertion failure.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4
import json
import io
import tempfile
import mysql.connector
from fastapi.testclient import TestClient
from app.config import settings
from app import database


def main(serve=False):
    if settings.db_host not in {"localhost","127.0.0.1","::1"}:
        raise SystemExit("Integration checks require a local MySQL host; remote databases are refused.")
    name="lpg_test_"+uuid4().hex[:12]
    assert name.startswith("lpg_test_") and name.replace("_","").isalnum()
    connection=mysql.connector.connect(host=settings.db_host,port=settings.db_port,user=settings.db_user,password=settings.db_password,autocommit=True)
    cursor=connection.cursor()
    original_name=settings.db_name
    original_uploads=settings.private_upload_dir
    test_uploads=tempfile.TemporaryDirectory(prefix="lpg_integration_")
    try:
        settings.private_upload_dir=test_uploads.name
        cursor.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        settings.db_name=name
        settings.payment_mode="sandbox"
        database._pool=None
        from app.migrations import run
        applied=run()
        assert not run(),"Reapplying migrations must be a no-op"
        from app.auth.service import hash_password,create_access_token,create_consumer_token,create_agent_token
        from app.main import app
        from app.payments.service import debit_wallet,get_wallet
        q=database.execute_query
        agency=q("INSERT INTO agencies(agency_name,address,region) VALUES ('Integration agency','Test address','Test')",fetch=False)
        other_agency=q("INSERT INTO agencies(agency_name,address,region) VALUES ('Other agency','Other address','Test')",fetch=False)
        password=hash_password("Integration!Pass893")
        admin_id=q("INSERT INTO admins(username,password_hash,full_name,email,role) VALUES ('integration_admin',%s,'Integration Operator','admin@example.invalid','superadmin')",(password,),fetch=False)
        scoped_id=q("INSERT INTO admins(username,password_hash,full_name,email,role,agency_id) VALUES ('scoped_admin',%s,'Scoped Operator','scoped@example.invalid','agency_admin',%s)",(password,other_agency),fetch=False)
        consumer=q("INSERT INTO consumers(full_name,address,phone,password_hash,consumer_type,cylinder_quota,agency_id,kyc_status) VALUES ('Integration Consumer','Test address','9000000001',%s,'domestic',2,%s,'verified')",(password,agency),fetch=False)
        another=q("INSERT INTO consumers(full_name,address,phone,password_hash,consumer_type,cylinder_quota,agency_id,kyc_status) VALUES ('Other Consumer','Other address','9000000002',%s,'domestic',2,%s,'verified')",(password,other_agency),fetch=False)
        def auth(token):return {"Authorization":"Bearer "+token}
        root=auth(create_access_token({"sub":str(admin_id)}));own=auth(create_consumer_token(consumer));outsider=auth(create_consumer_token(another));scoped=auth(create_access_token({"sub":str(scoped_id)}))
        passed=[]
        with TestClient(app) as client:
            def call(method,path,headers=None,status=200,body=None):
                response=client.request(method,path,headers=headers,json=body)
                assert response.status_code==status,(method,path,response.status_code,response.text)
                return response.json()
            call("GET","/health");call("GET","/bookings/",status=401)
            login=client.get("/login?role=consumer")
            assert login.status_code==200 and 'id="login-form"' in login.text
            assert "Book via WhatsApp" not in login.text
            assert client.post("/documents/",headers={"Content-Length":"5242881"},content=b"").status_code==413
            assert client.post("/documents/",headers={"Transfer-Encoding":"chunked"},content=iter([b"test"])).status_code==411
            registered=call("POST","/auth/consumer/register",body={"full_name":"New Integration Consumer","phone":"9000000004","email":"integration@example.invalid","address":"Test service address","password":"Integration!Pass893","consumer_type":"domestic","agency_id":agency})
            fresh=auth(registered["access_token"])
            kyc=call("POST","/consumers/kyc/submit",fresh,body={"doc_type":"test_identity","doc_num":"TEST-ONLY-1234"})
            assert kyc["kyc_status"]=="pending","Submitting identity must not approve it"
            call("PATCH",f"/admin/consumers/{registered['consumer_id']}/kyc",root,body={"status":"verified"})
            passed.append("consumer registration and reviewed KYC")
            from PIL import Image
            photo=io.BytesIO()
            Image.new("RGB",(8,8),"white").save(photo,format="PNG")
            document=client.post("/documents/",headers=own,files={"file":("test-photo.png",photo.getvalue(),"image/png")},data={"document_type":"identity_photo"})
            assert document.status_code==201,document.text
            document_id=document.json()["document_id"]
            for allowed in (own,root):
                response=client.get(f"/documents/{document_id}/file",headers=allowed)
                assert response.status_code==200 and response.headers.get("cache-control")=="no-store"
            assert client.get(f"/documents/{document_id}/file",headers=outsider).status_code==403
            assert client.get(f"/documents/{document_id}/file",headers=scoped).status_code==403
            assert client.get("/documents/",headers=own).json()[0]["document_id"]==document_id
            passed.append("private document upload, download and scope")
            register=call("POST","/auth/agent/register",body={"full_name":"Integration Driver","phone":"9000000003","agency_id":agency,"password":"Integration!Pass893"})
            agent_id=register["agent_id"];driver=auth(create_agent_token(agent_id))
            call("GET","/agent/bookings",driver,status=403)
            call("PATCH",f"/admin/delivery-agents/{agent_id}/approval",root,body={"approval_status":"approved"})
            call("PATCH","/agent/availability",driver,body={"available":True})
            call("POST","/supply/",root,status=201,body={"agency_id":agency,"cylinders_received":10,"supply_date":date.today().isoformat(),"supplier_name":"Integration only"})
            payment=call("POST","/payments/orders",own,status=201,body={"purpose":"wallet","amount_paise":300000,"idempotency_key":"integration-topup-001"})
            order=payment["order_id"]
            call("POST",f"/payments/sandbox/orders/{order}/capture",own)
            call("POST",f"/payments/sandbox/orders/{order}/capture",own)
            wallet=call("GET","/consumers/wallet/me",own)
            assert wallet["balance_paise"]==300000,"Repeated settlement credited twice"
            passed.append("idempotent sandbox settlement")
            booking=call("POST","/bookings/",own,status=201,body={"cylinders_requested":1,"payment_method":"wallet","booking_date":date.today().isoformat(),"idempotency_key":"integration-booking-001"})
            bid=booking["booking_id"]
            replay=call("POST","/bookings/",own,status=201,body={"cylinders_requested":1,"payment_method":"wallet","booking_date":date.today().isoformat(),"idempotency_key":"integration-booking-001"})
            assert replay["booking_id"]==bid
            call("GET",f"/bookings/{bid}",outsider,status=403)
            call("POST",f"/allocation/run/{agency}",scoped,status=403)
            call("POST",f"/allocation/run/{agency}",root)
            passed.extend(["atomic booking/invoice/wallet","booking replay","owner and agency isolation","allocation"])
            before=q("SELECT COALESCE(SUM(cylinders_available),0) n FROM supply_stock")[0]["n"]
            call("POST","/allocation/simulate",body={"available_stock":8,"crisis_mode":False,"bookings":[{"booking_id":1,"consumer_name":"Domestic","consumer_type":"domestic","cylinders_requested":5,"booking_date":date.today().isoformat(),"waiting_days":0},{"booking_id":2,"consumer_name":"Commercial","consumer_type":"commercial","cylinders_requested":6,"booking_date":date.today().isoformat(),"waiting_days":1}]})
            assert q("SELECT COALESCE(SUM(cylinders_available),0) n FROM supply_stock")[0]["n"]==before
            passed.append("simulation isolation")
            assignment=call("POST",f"/admin/bookings/{bid}/assign?agent_id={agent_id}",root)
            aid=assignment["assignment_id"]
            call("PATCH",f"/agent/bookings/{bid}/status",driver,body={"status":"agent_accepted"})
            call("PATCH",f"/agent/bookings/{bid}/status",driver,status=409,body={"status":"out_for_delivery"})
            call("POST",f"/consumer/bookings/{bid}/agent-approval",own,body={"approved":True})
            call("PATCH",f"/agent/bookings/{bid}/status",driver,body={"status":"out_for_delivery"})
            proof=call("POST",f"/consumer/bookings/{bid}/verification",own)
            call("POST",f"/agent/bookings/{bid}/complete",driver,status=422,body={"assignment_id":aid,"method":"otp","code":"invalid"})
            call("POST",f"/agent/bookings/{bid}/complete",driver,body={"assignment_id":aid,"method":"otp","code":proof["otp"]})
            call("POST",f"/agent/bookings/{bid}/complete",driver,status=409,body={"assignment_id":aid,"method":"otp","code":proof["otp"]})
            passed.extend(["agent approval gating","consumer approval gating","OTP confirmation and replay rejection"])
            proof_audit=call("GET",f"/operations/bookings/{bid}/delivery-proof",root)
            assert proof_audit["confirmations"][0]["used_at"]
            assert "otp_hash" not in proof_audit["confirmations"][0]
            call("GET",f"/operations/bookings/{bid}/delivery-proof",scoped,status=403)
            call("GET","/operations/overview",root)
            call("GET","/operations/verifications",root)
            call("GET","/payments/admin",root)
            call("GET","/notifications",own)
            invoice=call("GET","/invoices/my",own)[0]
            pdf=client.get(f"/invoices/{invoice['invoice_id']}/pdf",headers=own)
            assert pdf.status_code==200 and pdf.content.startswith(b"%PDF")
            assert client.get(f"/invoices/{invoice['invoice_id']}/pdf",headers=outsider).status_code==403
            ticket=call("POST","/support/tickets",own,status=201,body={"category":"billing","booking_id":bid,"subject":"Integration support","description":"Test-only invoice question","priority":"medium"})
            call("PATCH",f"/support/tickets/{ticket['ticket_id']}",root,body={"status":"resolved","message":"Verified in isolated integration test."})
            passed.extend(["private invoice PDF","support resolution"])
            recharge=call("POST","/payments/orders",fresh,status=201,body={"purpose":"wallet","amount_paise":150000,"idempotency_key":"integration-topup-fresh"})
            call("POST",f"/payments/sandbox/orders/{recharge['order_id']}/capture",fresh)
            cancel=call("POST","/bookings/",fresh,status=201,body={"cylinders_requested":1,"payment_method":"wallet","idempotency_key":"integration-cancel-001"})
            for _ in range(2):
                call("POST",f"/bookings/{cancel['booking_id']}/cancel",fresh,body={"reason":"Test cancellation refund"})
            assert call("GET","/consumers/wallet/me",fresh)["balance_paise"]==150000
            passed.append("cancellation refund without duplicate credit")
            passed.append("operational read models and notifications")
            # Two competing withdrawals can never consume more than the current balance.
            available=get_wallet(consumer)["balance_paise"]
            amount=(available*3)//4
            def debit(i):
                try:
                    debit_wallet(consumer,amount,"integration-race-"+str(i))
                    return True
                except ValueError:
                    return False
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes=list(pool.map(debit,[1,2]))
            assert sum(outcomes)==1 and get_wallet(consumer)["balance_paise"]==available-amount
            passed.append("concurrent wallet double-spend prevention")
        print(json.dumps({"database":name,"migrations":applied,"passed":passed},indent=2),flush=True)
        if serve:
            import uvicorn
            print("Disposable preview: http://127.0.0.1:8051")
            print("Admin: integration_admin | Consumer phone: 9000000001 | Agent phone: 9000000003")
            print("Test-only password: Integration!Pass893")
            print("Ctrl+C stops the preview and removes its disposable database.")
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=8051,log_level="warning"))
            import threading
            timer=threading.Timer(1200,lambda:setattr(server,"should_exit",True))
            timer.daemon=True
            timer.start()
            try:
                server.run()
            finally:
                timer.cancel()
    finally:
        database._pool=None
        settings.db_name=original_name
        settings.private_upload_dir=original_uploads
        cursor.execute(f"DROP DATABASE IF EXISTS `{name}`")
        cursor.close();connection.close()
        test_uploads.cleanup()
        print("Removed disposable database and private test photos: "+name,flush=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve",action="store_true",help="Keep a disposable localhost preview open after successful checks.")
    main(parser.parse_args().serve)
