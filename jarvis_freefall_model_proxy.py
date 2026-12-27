"""Share the local model between Freefall turns and other JARVIS requests."""
from contextlib import contextmanager, suppress
import hmac
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import secrets
import socket
import threading
from types import SimpleNamespace


@contextmanager
def shared_freefall_model(api,cancel):
    key=secrets.token_urlsafe(24)
    closing=threading.Event()

    class Cancellation:
        def is_set(self):return cancel.is_set() or closing.is_set()

    stopped=Cancellation()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass

        def reject(self,status):
            # Windows can reset a connection if a small request body remains
            # unread when the error response is sent.
            self.close_connection=True
            try:
                length=int(self.headers.get('Content-Length','0'))
                if 0<length<=4096:
                    self.connection.settimeout(.25)
                    self.rfile.read(length)
                self.send_response(status)
                self.send_header('Content-Length','0')
                self.send_header('Connection','close')
                self.end_headers()
            except (OSError,ValueError):pass

        def do_POST(self):
            if (self.path!='/v1/chat/completions' or not hmac.compare_digest(
                    self.headers.get('Authorization',''),'Bearer '+key)):
                self.reject(403);return
            try:length=int(self.headers.get('Content-Length','0'))
            except ValueError:length=0
            if not 0<length<=32*1024*1024:self.reject(413);return
            body=self.rfile.read(length)
            sent=False
            try:
                # Release the model between planning turns so another task can run.
                with api.external_inference(cancel=stopped):
                    conn=http.client.HTTPConnection('127.0.0.1',api.port,timeout=10)
                    done=threading.Event()
                    upstream=[None]
                    def watch():
                        while not done.wait(.1):
                            if stopped.is_set():
                                sock=upstream[0] or conn.sock
                                if sock:
                                    try:sock.shutdown(socket.SHUT_RDWR)
                                    except OSError:pass
                                return
                    threading.Thread(target=watch,daemon=True).start()
                    try:
                        conn.connect()
                        if stopped.is_set():raise InterruptedError('Stopped')
                        conn.sock.settimeout(None)
                        with suppress(OSError):
                            conn.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                        upstream[0]=conn.sock
                        conn.request('POST','/v1/chat/completions',body,headers={
                            'Authorization':'Bearer '+api.key,'Content-Type':'application/json'})
                        response=conn.getresponse()
                        self.send_response(response.status)
                        self.send_header('Content-Type',response.getheader('Content-Type','application/json'))
                        self.send_header('Connection','close');self.end_headers();sent=True
                        while not stopped.is_set():
                            chunk=response.read1(16384)
                            if not chunk:break
                            self.wfile.write(chunk);self.wfile.flush()
                    finally:
                        done.set();conn.close()
            except (OSError,ValueError,http.client.HTTPException,InterruptedError):
                if not sent:
                    try:self.send_error(503,'Local model request stopped')
                    except OSError:pass
            finally:self.close_connection=True

    class Server(ThreadingHTTPServer):
        daemon_threads=True
        block_on_close=False

    server=Server(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=lambda:server.serve_forever(poll_interval=.1),daemon=True)
    thread.start()
    try:yield SimpleNamespace(port=server.server_port,key=key,profile=api.profile)
    finally:
        closing.set()
        server.shutdown();server.server_close();thread.join(timeout=1)
