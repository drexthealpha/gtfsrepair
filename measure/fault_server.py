"""Local upstream with fixed failures. Path prefix picks the case. Counts hits per case."""
import json, sys, time, threading, collections
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
HITS = collections.Counter()
MESSAGE = json.dumps({"id": "msg_x", "type": "message", "role": "assistant", "model": "m",
                      "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                      "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
OK = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                 "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}]}).encode()
class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def send(self, code, body=b'{"error":{"message":"fail","type":"x"}}', hdr=None):
        self.send_response(code)
        for k, v in (hdr or {}).items(): self.send_header(k, v)
        self.send_header('content-type', 'application/json'); self.send_header('content-length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get('content-length') or 0); self.rfile.read(n)
        case = self.path.strip('/').split('/')[0]; HITS[case] += 1; k = HITS[case]
        OK = MESSAGE if self.path.endswith('/v1/messages') else globals()['OK']
        if case == 'c503x2': return self.send(503) if k <= 2 else self.send(200, OK)
        if case == 'c400': return self.send(400)
        if case == 'c429ra2': return self.send(429, hdr={'retry-after': '2'}) if k == 1 else self.send(200, OK)
        if case == 'c429ra300': return self.send(429, hdr={'retry-after': '300'})
        if case == 'c500always': return self.send(500)
        if case == 'cbadjson': return self.send(200, b'{"id": "x", "choi')
        if case == 'cstall': time.sleep(100000)
        return self.send(404)
    def do_GET(self):
        if self.path == '/hits': return self.send(200, json.dumps(HITS).encode())
        return self.send(404)
if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
