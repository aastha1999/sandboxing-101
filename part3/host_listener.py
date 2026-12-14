"""Run in the Docker engine host's network namespace with no capabilities."""

import errno
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import struct
import sys


def ipv4_address(interface):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        try:
            # Linux SIOCGIFADDR takes an ifreq with a 16-byte interface name.
            address = fcntl.ioctl(connection, 0x8915, struct.pack("256s", interface.encode()))
        except OSError as error:
            if error.errno == errno.EADDRNOTAVAIL:
                return None
            raise
        return socket.inet_ntoa(address[20:24])


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        body = b'{"listener":"docker-host-lab"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        # This listener never records request headers, paths, or bodies.
        return


if __name__ == "__main__":
    listener_ip, *bridges = sys.argv[1:]
    interfaces = {name: ipv4_address(name) for name in bridges}
    routes = Path("/proc/net/route").read_text().splitlines()
    with HTTPServer((listener_ip, 0), Handler) as server:
        print(json.dumps({"destination": {"ip": listener_ip, "port": server.server_port},
                          "host_bridge_ipv4": interfaces,
                          "host_bridge_routes": routes[:1] + [line for line in routes[1:]
                                                              if line.split()[0] in bridges]}), flush=True)
        server.serve_forever()
