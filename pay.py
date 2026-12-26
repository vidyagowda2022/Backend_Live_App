"""Pretend to be the payment company. Usage: python pay.py ORDER_ID AMOUNT"""
import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.request

order_id, amount = int(sys.argv[1]), float(sys.argv[2])
body = json.dumps({"id": f"evt_{time.time_ns()}", "type": "payment.succeeded",
                   "data": {"order_id": order_id, "amount": amount}}).encode()
t = str(int(time.time()))
sig = hmac.new(b"whsec_aiopen_r2_test", f"{t}.".encode() + body, hashlib.sha256).hexdigest()
req = urllib.request.Request("http://127.0.0.1:8000/api/payments/webhook", data=body,
                             headers={"X-Signature": f"t={t},v1={sig}"})
try:
    print(urllib.request.urlopen(req).read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode())
