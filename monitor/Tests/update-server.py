"""Loopback-only TLS fixture for the Windows updater smoke test."""
import http.server
import os
from pathlib import Path
import ssl
import sys

os.chdir(sys.argv[1])
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), http.server.SimpleHTTPRequestHandler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain('tls.pem', 'tls.key')
server.socket = context.wrap_socket(server.socket, server_side=True)
Path('port').write_text(str(server.server_port))
server.serve_forever()
