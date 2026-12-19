"""
Run the whole app on your laptop (no AWS needed) for testing and demos:
    python local_server.py
then open http://localhost:8000
It serves frontend/index.html and routes API calls to the SAME lambda_function.py that runs on AWS.
Data is kept in memory and is lost when you stop the server.
"""
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["LOCAL"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "backend"))
import lambda_function as lf


class Handler(BaseHTTPRequestHandler):
    def _lambda(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else None
        event = {"requestContext": {"http": {"method": self.command}},
                 "rawPath": self.path.split("?")[0],
                 "headers": {k: v for k, v in self.headers.items()}, "body": body}
        res = lf.lambda_handler(event)
        data = res["body"].encode()
        self.send_response(res["statusCode"])
        for k, v in res["headers"].items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "frontend", "index.html"), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self._lambda()

    do_POST = do_PUT = do_OPTIONS = _lambda

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Secret Santa, Sorted running at http://localhost:{port}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("", port), Handler).serve_forever()
