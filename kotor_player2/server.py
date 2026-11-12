"""Loopback text interface. No game or Player2 endpoint is exposed to the LAN."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets


def make_server(controller,port=0):
    token=secrets.token_urlsafe(32)
    page=(Path(__file__).with_name('ui.html').read_text(encoding='utf-8')
          .replace('__SESSION_TOKEN__',token))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def valid_host(self):
            return self.headers.get('Host') in (
                '127.0.0.1:'+str(self.server.server_port),
                'localhost:'+str(self.server.server_port))

        def send(self,status,body,kind='application/json; charset=utf-8'):
            payload=body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'nonce-"+token+"'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self):
            supplied=self.headers.get('X-Companion-Token','')
            return self.valid_host() and secrets.compare_digest(supplied,token)

        def do_GET(self):
            if not self.valid_host():
                self.send(403,'{"error":"Invalid local host."}')
            elif self.path=='/':
                self.send(200,page,'text/html; charset=utf-8')
            elif self.path=='/state' and self.authorized():
                self.send(200,json.dumps(controller.snapshot()))
            else:
                self.send(404,'{"error":"Not found."}')

        def do_POST(self):
            if self.path!='/command' or not self.authorized():
                self.send(403,'{"error":"Local session token required."}')
                return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 1<=length<=16384:
                    raise ValueError('Request is empty or too large.')
                request=json.loads(self.rfile.read(length))
                if not isinstance(request,dict) or set(request)!={'action','payload'}:
                    raise ValueError('Invalid command envelope.')
                controller.submit(request['action'],request['payload'])
                self.send(202,'{"queued":true}')
            except (ValueError,TypeError,KeyError) as error:
                self.send(400,json.dumps(dict(error=str(error))))
            except __import__('queue').Full:
                self.send(429,'{"error":"Companion command queue is full."}')

    return ThreadingHTTPServer(('127.0.0.1',port),Handler)
