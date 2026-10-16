"""Consumer frontend safety contracts and optional isolated Playwright workflows.

Run browser checks with RUN_FRONTEND_BROWSER_TESTS=1 and Playwright available to
Node (or PLAYWRIGHT_NODE_MODULE pointing at the installed package). All API
responses are intercepted fixtures: these tests never connect to a database.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "static" / "consumer.html"
JS = ROOT / "static" / "js" / "consumer-portal.js"
CSS = ROOT / "static" / "css" / "consumer-portal.css"


class Markup(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.ids = []
        self.elements = []
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.elements.append((tag, attributes))
        if "id" in attributes:
            self.ids.append(attributes["id"])


class ConsumerFrontendContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = Markup(HTML.read_text(encoding="utf-8"))
        cls.script = JS.read_text(encoding="utf-8")
        cls.css = CSS.read_text(encoding="utf-8")

    def test_unique_ids_and_complete_dom_references(self):
        self.assertEqual(len(self.markup.ids), len(set(self.markup.ids)))
        references = set(re.findall(r"\$\('([^']+)'\)", self.script))
        self.assertFalse(references - set(self.markup.ids), references - set(self.markup.ids))

    def test_no_inline_events_or_dynamic_html_sinks(self):
        for _, attributes in self.markup.elements:
            self.assertFalse(any(key.startswith("on") for key in attributes))
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(unsafe, self.script)
        scripts = [attrs for tag, attrs in self.markup.elements if tag == "script"]
        self.assertTrue(scripts)
        self.assertTrue(all(attrs.get("src", "").startswith("/static/") for attrs in scripts))

    def test_accessible_tabs_and_dialogs_are_labelled(self):
        ids = set(self.markup.ids)
        tabs = [attrs for _, attrs in self.markup.elements if attrs.get("role") == "tab"]
        self.assertEqual(len(tabs), 6)
        for tab in tabs:
            self.assertIn(tab["aria-controls"], ids)
        for tag, attrs in self.markup.elements:
            if tag == "dialog":
                self.assertIn(attrs.get("aria-labelledby"), ids)
            if tag == "button":
                self.assertIn(attrs.get("type"), ("button", "submit"))

    def test_authentication_and_private_download_contract(self):
        self.assertIn("lpg_consumer_token", self.script)
        self.assertIn("window.location.replace('/login')", self.script)
        self.assertIn("headers.set('Authorization'", self.script)
        self.assertIn("{ blob: true }", self.script)
        self.assertIn("URL.revokeObjectURL", self.script)
        for tag, attrs in self.markup.elements:
            if tag == "a":
                self.assertNotIn("/invoices/", attrs.get("href", ""))

    def test_gateway_and_booking_contracts(self):
        for path in ("/payments/orders", "/payments/verify", "/payments/config", "/consumers/portal/book", "/consumers/portal/quote?", "/consumers/wallet/me"):
            self.assertIn(path, self.script)
        self.assertIn("https://checkout.razorpay.com/v1/checkout.js", self.script)
        self.assertIn("keyId.startsWith('rzp_test_')", self.script)
        self.assertIn("real_money_enabled !== false", self.script)
        self.assertIn("idempotency_key", self.script)
        self.assertIn("/bookings/?page=1&page_size=1", self.script)
        self.assertNotIn("/wallet/verify-payment", self.script)
        self.assertNotIn("order_demo_", self.script)

    def test_styles_scoped_and_motion_safe(self):
        for line in self.css.splitlines():
            if line.strip() and not line.startswith("@"):
                self.assertTrue(line.startswith(".consumer-root"), line)
        self.assertIn("prefers-reduced-motion:reduce", self.css)
        self.assertNotRegex(self.css, r"font-size\s*:[^;}]*vw")

    def test_private_photo_and_password_recovery_contracts(self):
        self.assertIn("!(options.body instanceof FormData)", self.script)
        self.assertIn("body.append('file', file)", self.script)
        self.assertIn("body.append('document_type'", self.script)
        self.assertIn("file.size > 4 * 1024 * 1024", self.script)
        self.assertIn("['image/jpeg', 'image/png']", self.script)
        self.assertIn("/documents/", self.script)
        self.assertIn("URL.revokeObjectURL(state.documentUrl)", self.script)
        self.assertIn("{ account: email, kind: 'consumer' }", self.script)
        self.assertNotIn("kyc_doc_num", self.script)

    def test_script_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is not installed")
        result = subprocess.run([node, "--check", str(JS)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(os.environ.get("RUN_FRONTEND_BROWSER_TESTS") == "1", "Opt-in isolated Playwright workflow")
    def test_isolated_browser_workflows(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node is required for browser checks")
        result = subprocess.run([node, "-e", BROWSER_TEST], cwd=ROOT, capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(report["api_authorization_failures"], 0)
        self.assertGreaterEqual(report["assertions"], 20)


BROWSER_TEST = r"""
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_NODE_MODULE || 'playwright');
(async () => {
  const browser = await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHANNEL ? {channel:process.env.PLAYWRIGHT_CHANNEL} : {})});
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  await context.addInitScript(() => {
    localStorage.setItem('lpg_consumer_token','fixture-token');
    window.__revokedBlobs=0; const revoke=URL.revokeObjectURL.bind(URL);
    URL.revokeObjectURL=(value)=>{window.__revokedBlobs++;revoke(value)};
  });
  const page = await context.newPage();
  const errors = []; const requests = []; let unauthorized = 0; let assertions = 0;
  const check = (condition,message) => { assert.ok(condition,message); assertions++; };
  page.on('pageerror',error=>errors.push(error.message));
  const longName = 'Navaneeth '+ 'Longfamilyname '.repeat(7)+'<img src=x onerror="window.__xss=1">';
  const bookings = Array.from({length:100},(_,index)=>({booking_id:100-index,booking_reference:'BK-'+(100-index),cylinders_requested:1,booking_date:'2026-10-16',created_at:'2026-10-16T10:00:00Z',status:'allocated',delivery_status:'agent_accepted',payment_method:'razorpay',payment_status:'pending',total_paise:105300,service_address:'12 Station Road, Bengaluru'}));
  let deliveryState = 'agent_accepted'; let approval = 'pending'; let balance = 100000; let newBooking = null; let captureCount = 0; let orderCount=0; let notificationRead=false; let documentUploads=0;
  const photo=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jxUYAAAAASUVORK5CYII=','base64');
  await page.route('**/*', async route => {
    const req = route.request(); const u = new URL(req.url()); const p = u.pathname; const method = req.method();
    const fulfill = body => route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
    if(u.hostname !== '127.0.0.1'){ await route.abort(); return; }
    if(p==='/consumer-portal') return route.fulfill({status:200,contentType:'text/html',body:fs.readFileSync('static/consumer.html','utf8')});
    if(p.startsWith('/static/')) { const file=path.join(process.cwd(),p.slice(1)); return route.fulfill({status:200,contentType:p.endsWith('.js')?'text/javascript':p.endsWith('.css')?'text/css':'image/png',body:fs.readFileSync(file)}); }
    if(p==='/favicon.ico') return route.fulfill({status:204,body:''});
    if(req.headers().authorization!=='Bearer fixture-token') unauthorized++;
    const body=(req.headers()['content-type']||'').includes('application/json')?req.postDataJSON():null; requests.push({p,method,body});
    if(p==='/documents/'&&method==='GET')return fulfill([{document_id:1,document_type:'identity_photo',review_status:'submitted',mime_type:'image/png',size_bytes:photo.length,created_at:'2026-10-16T10:00:00Z',original_name:'123456789012.png',kyc_doc_num:'123456789012'}]);
    if(p==='/documents/'&&method==='POST'){documentUploads++;check((req.headers()['content-type']||'').includes('multipart/form-data; boundary='),'browser sets multipart boundary');check(req.postData().includes('name="file"')&&req.postData().includes('name="document_type"')&&req.postData().includes('identity_photo'),'file and supported document type are multipart fields');return fulfill({document_id:1});}
    if(p==='/documents/1/file')return route.fulfill({status:200,contentType:'image/png',body:photo});
    if(p==='/consumers/portal/me') return fulfill({consumer:{consumer_id:7,full_name:longName,phone:'9000000000',email:'consumer@example.test',consumer_type:'domestic',kyc_status:'verified',is_active:true},agency:{agency_id:9,agency_name:'Central LPG Agency With A Long Registered Name',address:'Station Road, Bengaluru',contact_number:'9000000001'},eligibility:{eligible:true,reasons:[]},stock:{available:21,allocation_required:true},wallet:{balance_paise:balance},preferences:{in_app:true,email:false,sms:false,refill_reminders:true}});
    if(p==='/bookings/' && method==='GET'){const n=Number(u.searchParams.get('page')||1),s=Number(u.searchParams.get('page_size')||10);return fulfill({results:bookings.slice((n-1)*s,n*s),page:n,total:100,page_size:s});}
    if(p==='/consumers/wallet/me')return fulfill({balance_paise:balance,total:1,transactions:[{reference:'WLT-fixture',amount_paise:100000,direction:'credit',status:'posted',category:'test_credit',created_at:'2026-10-16T10:00:00Z'}]});
    if(p==='/payments/config')return fulfill({mode:'sandbox',sandbox:true,real_money_enabled:false,currency:'INR',key_id:null});
    if(p==='/invoices/my')return fulfill([{invoice_id:1,invoice_number:'INV-100',booking_id:100,issued_at:'2026-10-16T10:00:00Z',total_paise:105300,payment_status:'pending'}]);
    if(p==='/payments/my')return fulfill({results:[],refunds:[{reference:'REF-99',booking_id:99,amount_paise:105300,status:'processed'}],total:0});
    if(p==='/notifications')return fulfill({results:[{notification_id:1,title:'Agent assigned',message:'Review your delivery agent',booking_id:100,is_read:notificationRead,created_at:'2026-10-16T10:00:00Z'}]});
    if(p==='/notifications/1/read'){notificationRead=true;return fulfill({message:'Read'});}
    if(p==='/consumers/portal/addresses')return fulfill({results:[{address_id:1,label:'Home',address_line:'12 Station Road',city:'Bengaluru',postal_code:'560001',is_default:true}]});
    if(p==='/consumers/portal/quote'){const n=Number(u.searchParams.get('quantity'));return fulfill({unit_price_paise:85000,subtotal_paise:n*85000,cgst_paise:n*7650,sgst_paise:n*7650,delivery_fee_paise:5000,total_paise:n*100300+5000,currency:'INR',sandbox:true});}
    if(p==='/consumers/portal/book'){newBooking={...bookings[0],booking_id:101,booking_reference:'BK-101',status:'pending',delivery_status:'pending'};return fulfill(newBooking);}
    if(p==='/payments/orders'){orderCount++;return fulfill({order_id:'sandbox-'+orderCount,amount_paise:body.amount_paise||105300,mode:'sandbox',sandbox:true,currency:'INR'});}
    if(p.match(/^\/payments\/sandbox\/orders\/[^/]+\/capture$/)){captureCount++;balance+=100000;return fulfill({status:'captured'});}
    if(p.match(/^\/bookings\/\d+$/))return fulfill(p.endsWith('/101')?newBooking:bookings.find(b=>String(b.booking_id)===p.split('/').pop()));
    if(p.endsWith('/timeline'))return fulfill({results:[{status:'created',description:'Booking requested',created_at:'2026-10-16T10:00:00Z'}]});
    if(p.endsWith('/agent-approval')){check(body.approved===true,'approval uses boolean');deliveryState='consumer_approved';approval='approved';return fulfill({state:deliveryState});}
    if(p.endsWith('/delivery'))return fulfill({booking_id:100,assignment_id:5,state:deliveryState,agent:{name:'Approved Agent',phone:'9000000002',approval_status:'approved'},consumer_approval:approval,approval_deadline:'2099-10-17T10:00:00Z',events:[{to_state:'assigned',created_at:'2026-10-16T10:00:00Z'}]});
    if(p.endsWith('/verification'))return fulfill({booking_id:100,assignment_id:5,otp:'666111',expires_at:new Date(Date.now()+600000).toISOString()});
    if(p==='/invoices/1/pdf')return route.fulfill({status:200,contentType:'application/pdf',body:'%PDF-1.4 fixture'});
    if(p==='/support/tickets')return fulfill([]);
    if(p==='/auth/password-reset/request'){check(body.account==='consumer@example.test','reset account contract');return fulfill({message:'If registered, a reset token has been sent.'});}
    return route.fulfill({status:404,contentType:'application/json',body:JSON.stringify({detail:'Fixture endpoint unavailable'})});
  });
  await page.goto('http://127.0.0.1:37931/consumer-portal');
  await page.locator('#welcome').filter({hasText:'Navaneeth'}).waitFor();
  check((await page.locator('#header-name').textContent()).includes('<img'),'names rendered as literal text');
  check(await page.evaluate(()=>!window.__xss),'no DOM XSS');
  check(await page.locator('img').count()===1,'name did not inject image');
  await page.getByRole('tab',{name:'Bookings',exact:true}).click();
  await page.locator('.cp-booking-item').first().waitFor();
  check(await page.locator('.cp-booking-item').count()===10,'bookings paginated to ten');
  await page.locator('#booking-next').click(); await page.locator('#booking-page').filter({hasText:'Page 2'}).waitFor();
  check((await page.locator('.cp-booking-item').first().textContent()).includes('BK-90'),'second page uses server page');
  check((await page.locator('#booking-total').textContent()).includes('100'),'total is not first-page count');
  await page.locator('#booking-prev').click(); await page.locator('#booking-page').filter({hasText:'Page 1'}).waitFor();
  await page.getByRole('button',{name:'Details',exact:true}).first().click();
  await page.getByRole('button',{name:'Approve agent',exact:true}).waitFor();
  check(await page.getByRole('button',{name:'Get delivery verification code',exact:true}).count()===0,'OTP unavailable before dispatch');
  await page.getByRole('button',{name:'Approve agent',exact:true}).click(); await page.locator('#action-submit').click();
  await page.locator('#action-dialog').waitFor({state:'hidden'});
  check(requests.some(r=>r.p.endsWith('/agent-approval')&&r.body.approved),'approval goes to server');
  await page.getByRole('button',{name:'Close booking details',exact:true}).click(); deliveryState='out_for_delivery';
  await page.getByRole('button',{name:'Details',exact:true}).first().click();
  await page.getByRole('button',{name:'Get delivery verification code',exact:true}).click(); await page.locator('.cp-otp').waitFor();
  check(await page.locator('.cp-otp').textContent()==='666111','server OTP shown');
  check(!await page.evaluate(()=>JSON.stringify(localStorage).includes('666111')),'OTP not persisted');
  await page.getByRole('button',{name:'Close booking details',exact:true}).click();
  check(await page.locator('.cp-otp').count()===0,'OTP removed on close');
  await page.getByRole('tab',{name:'Wallet & receipts',exact:true}).click();
  await page.locator('#topup-open').click(); await page.locator('#topup-form button[type=submit]').click();
  await page.locator('#payment-dialog').waitFor({state:'visible'});
  check(balance===100000,'order creation alone does not credit');
  await page.locator('#sandbox-capture').click(); await page.locator('#payment-dialog').waitFor({state:'hidden'});
  check(captureCount===1,'sandbox capture requested once');
  await page.locator('#topup-open').click(); await page.locator('#topup-form button[type=submit]').click();
  await page.locator('#payment-dialog').waitFor({state:'visible'});
  const topups=requests.filter(r=>r.p==='/payments/orders');
  check(topups[0].body.idempotency_key!==topups[1].body.idempotency_key,'intentional second topup gets new key');
  await page.getByRole('button',{name:'Close sandbox payment',exact:true}).click();
  await page.getByRole('tab',{name:/Updates/}).click(); await page.getByRole('button',{name:'Mark read',exact:true}).click();
  await page.locator('#unread-count').waitFor({state:'hidden'}); check(notificationRead,'notification read persisted');
  await page.getByRole('tab',{name:'Account',exact:true}).click(); await page.locator('#password-reset').click();
  await page.locator('#password-status').filter({hasText:'reset token'}).waitFor();
  await page.locator('#document-list').getByRole('button',{name:'View privately',exact:true}).waitFor();
  check(!(await page.locator('#document-list').textContent()).includes('123456789012'),'raw identity data and source filenames not listed');
  await page.locator('#document-form input[type=file]').setInputFiles({name:'identity.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF fixture')});
  await page.locator('#document-form button[type=submit]').click(); await page.locator('#document-status').filter({hasText:'Choose a JPEG or PNG'}).waitFor();
  check(documentUploads===0,'PDF rejected without upload');
  await page.locator('#document-form input[type=file]').setInputFiles({name:'large.png',mimeType:'image/png',buffer:Buffer.alloc(4*1024*1024+1)});
  await page.locator('#document-form button[type=submit]').click(); await page.locator('#document-status').filter({hasText:'4 MiB'}).waitFor();
  check(documentUploads===0,'oversized photo rejected without upload');
  await page.locator('#document-form input[type=file]').setInputFiles({name:'identity.png',mimeType:'image/png',buffer:photo});
  await page.locator('#document-form button[type=submit]').click(); await page.locator('#document-status').filter({hasText:'uploaded privately'}).waitFor();
  check(documentUploads===1,'valid PNG uploaded once');
  check((await page.locator('#kyc-description').textContent()).includes('Verified'),'upload does not rewrite KYC state');
  await page.locator('#document-list').getByRole('button',{name:'View privately',exact:true}).click(); await page.locator('.cp-private-photo').waitFor();
  check((await page.locator('.cp-private-photo').getAttribute('src')).startsWith('blob:'),'private image uses authenticated blob');
  await page.getByRole('button',{name:'Close private photo',exact:true}).click();
  check(await page.evaluate(()=>window.__revokedBlobs)>0,'private photo blob revoked on close');
  await page.getByRole('tab',{name:'Overview',exact:true}).click();
  await page.getByRole('button',{name:'Book a refill',exact:true}).first().click();
  await page.locator('#book-submit:not([disabled])').waitFor();
  check(await page.locator('#book-date').getAttribute('max')===await page.locator('#book-date').getAttribute('min'),'unsupported future scheduling unavailable');
  await page.locator('#book-submit').click(); await page.locator('#payment-dialog').waitFor({state:'visible'});
  const bookingRequest=requests.find(r=>r.p==='/consumers/portal/book');
  check(bookingRequest.body.quantity===1 && bookingRequest.body.address_id===1,'booking uses typed fields');
  check(!('consumer_id' in bookingRequest.body)&&!('agency_id' in bookingRequest.body),'identity derived server side');
  const bookingPayment=requests.filter(r=>r.p==='/payments/orders').at(-1);
  check(bookingPayment.body.booking_id===101&&!('amount_paise' in bookingPayment.body),'booking amount not supplied by browser');
  await page.getByRole('button',{name:'Close sandbox payment',exact:true}).click();
  const screenshots=process.env.FRONTEND_SCREENSHOT_DIR||fs.mkdtempSync(path.join(os.tmpdir(),'lpg-consumer-'));
  fs.mkdirSync(screenshots,{recursive:true});
  await page.screenshot({path:path.join(screenshots,'consumer-desktop.png'),fullPage:true});
  for(const width of [390,320,768]){
    await page.setViewportSize({width,height:900});
    for(const name of ['Overview','Bookings','Wallet & receipts','Account']){
      await page.getByRole('tab',{name,exact:true}).click();
      check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`no horizontal page overflow ${width} ${name}`);
    }
  }
  await page.setViewportSize({width:390,height:844}); await page.getByRole('tab',{name:'Overview',exact:true}).click();
  await page.screenshot({path:path.join(screenshots,'consumer-mobile.png'),fullPage:true});
  check(errors.length===0,'no page errors: '+errors.join('; ')); check(unauthorized===0,'all API calls authenticated');
  await browser.close(); console.log(JSON.stringify({assertions,api_authorization_failures:unauthorized,screenshots}));
})().catch(error=>{console.error(error);process.exit(1)});
"""


if __name__ == "__main__":
    unittest.main()
