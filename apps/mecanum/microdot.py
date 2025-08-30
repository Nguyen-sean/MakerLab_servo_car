# microdot.py
# A simple, synchronous web framework for MicroPython.
# This version contains fixes for response and error handling.

import gc
try:
    import ujson as json
except ImportError:
    import json
try:
    import ure as re
except ImportError:
    import re
try:
    import usocket as socket
except ImportError:
    import socket
try:
    import uerrno as errno
except ImportError:
    import errno

class Request:
    def __init__(self, client_addr, method, path, query_string, headers, body=None, app=None):
        self.client_addr = client_addr
        self.method = method
        self.path = path
        self.query_string = query_string
        self.headers = headers
        self.body = body
        self.app = app

    @property
    def json(self):
        if self.headers.get('Content-Type') == 'application/json':
            return json.loads(self.body)
        return None

    @classmethod
    def from_stream(cls, stream, max_body_length, app):
        line = stream.readline()
        if not line or line == b'\r\n':
            return None
        try:
            method, url, _ = line.decode().split()
            path, query_string = url, ''
            if '?' in url:
                path, query_string = url.split('?', 1)
        except ValueError:
            return 400, 'Bad Request'

        headers = {}
        while True:
            line = stream.readline()
            if not line or line == b'\r\n':
                break
            try:
                k, v = line.decode().split(':', 1)
                headers[k.strip()] = v.strip()
            except ValueError:
                pass

        body = b''
        if 'Content-Length' in headers:
            length = int(headers['Content-Length'])
            if length > max_body_length:
                return 413, 'Payload Too Large'
            body = stream.read(length)

        return cls(None, method, path, query_string, headers, body, app)


class Response:
    def __init__(self, body='', status_code=200, headers=None):
        self.body = body
        self.status_code = status_code
        self.headers = headers or {}

    def write(self, stream):
        reason = _http_status_codes.get(self.status_code, 'Unknown')
        stream.write(b'HTTP/1.0 %d %s\r\n' % (self.status_code, reason))

        # Không chèn Content-Type/Length cho 101 (Switching Protocols)
        if self.status_code != 101:
            if 'Content-Type' not in self.headers:
                self.headers['Content-Type'] = 'text/html'
            if 'Content-Length' not in self.headers:
                if isinstance(self.body, str):
                    self.headers['Content-Length'] = len(self.body.encode())
                else:
                    self.headers['Content-Length'] = len(self.body)

        for k, v in self.headers.items():
            stream.write(b'%s: %s\r\n' % (k.encode(), str(v).encode()))
        stream.write(b'\r\n')

        if self.status_code != 101 and self.body:
            if isinstance(self.body, str):
                stream.write(self.body.encode())
            else:
                stream.write(self.body)


class Microdot:
    def __init__(self):
        self.url_map = []
        self.error_handlers = {}
        self.max_body_length = 16 * 1024

    def route(self, rule, methods=None):
        def decorator(f):
            self.url_map.append(((methods or ['GET']), rule, f, False))
            return f
        return decorator

    def websocket(self, rule):
        def decorator(f):
            self.url_map.append((['GET'], rule, f, True))
            return f
        return decorator

    def errorhandler(self, status_code):
        def decorator(f):
            self.error_handlers[status_code] = f
            return f
        return decorator

    def _find_route(self, method, url):
        for methods, route_url, f, is_websocket in self.url_map:
            if method in methods and route_url == url:
                return f, {}, is_websocket
        return None, {}, False

    def _handle_request(self, req):
        res_data = None
        try:
            route, args, is_websocket = self._find_route(req.method, req.path)
            if not route:
                res_data = self.error_handlers.get(404, lambda r: ('Not Found', 404))(req)
            elif is_websocket:
                res_data = self.error_handlers.get(400, lambda r: ('Bad Request', 400))(req)
            else:
                res_data = route(req, **args)
        except Exception as e:
            print(f"Error handling request: {e}")
            handler = self.error_handlers.get(500, lambda r, ex: ('Internal Server Error', 500))
            res_data = handler(req, e)

        if isinstance(res_data, Response):
            return res_data
        if isinstance(res_data, tuple):
            return Response(*res_data)
        return Response(res_data)

    def _handle_websocket(self, req, stream):
        route, _, is_websocket = self._find_route(req.method, req.path)
        if not route or not is_websocket:
            Response('Not Found', 404).write(stream)
            return
        
        ws_key = req.headers.get('Sec-WebSocket-Key')
        if not ws_key:
            Response('Bad Request', 400).write(stream)
            return
        
        try:
            import uhashlib, ubinascii
            hash = uhashlib.sha1(ws_key.encode() + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
            ws_accept = ubinascii.b2a_base64(hash.digest())[:-1].decode()
        except (ImportError, AttributeError):
            Response('Server Error', 500).write(stream)
            return

        # Handshake WS 101
        Response(status_code=101, headers={
            'Upgrade': 'websocket',
            'Connection': 'Upgrade',
            'Sec-WebSocket-Accept': ws_accept
        }).write(stream)

        # Quan trọng: bỏ timeout để không ngắt WS giữa chừng
        try:
            stream.settimeout(None)
        except:
            pass

        from websocket import WebSocket
        ws = WebSocket(stream)
        try:
            route(req, ws)
        except Exception as e:
            print(f"Websocket handler error: {e}")

    def run(self, host='0.0.0.0', port=5000, debug=False):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(socket.getaddrinfo(host, port)[0][-1])
        s.listen(5)
        while True:
            try:
                client_s, client_addr = s.accept()
                client_s.settimeout(2.0)  # sẽ hủy cho WS sau handshake
                req = Request.from_stream(client_s, self.max_body_length, self)
                
                if isinstance(req, tuple):
                    res = Response(status_code=req[0], body=req[1])
                    res.write(client_s)
                elif req:
                    req.client_addr = client_addr
                    if req.headers.get('Upgrade', '').lower() == 'websocket':
                        self._handle_websocket(req, client_s)
                        continue
                    else:
                        res = self._handle_request(req)
                        res.write(client_s)
                
                client_s.close()
                gc.collect()
            except KeyboardInterrupt:
                break
            except OSError as e:
                try:
                    if e.errno != errno.EAGAIN:
                        print(f"Server error: {e}")
                    client_s.close()
                except:
                    pass
        s.close()

_http_status_codes = {
    101: 'Switching Protocols', 200: 'OK', 400: 'Bad Request', 404: 'Not Found', 500: 'Internal Server Error'}
