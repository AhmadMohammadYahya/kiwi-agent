#!/usr/bin/env python3
"""
Simple local HTTP server to play Sudoku in any web browser.
Run:
    python3 serve.py [port]
"""

import sys
import os
import argparse
import webbrowser
from http.server import HTTPServer, SimpleHTTPRequestHandler

class SudokuHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # Prevent caching during local development
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        super().end_headers()

def parse_args():
    parser = argparse.ArgumentParser(description="Local HTTP server for Sudoku")
    parser.add_argument('port_pos', nargs='?', type=int, default=None, help='Port number (optional positional)')
    parser.add_argument('-p', '--port', type=int, default=None, help='Port number')
    parser.add_argument('--no-browser', action='store_true', help='Do not open browser automatically')
    args = parser.parse_args()
    port = args.port or args.port_pos or 8000
    return port, args.no_browser

def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    port, no_browser = parse_args()
    server_address = ('', port)
    httpd = HTTPServer(server_address, SudokuHandler)
    url = f"http://localhost:{port}"
    print("=" * 60)
    print(f"  Sudoku Local Web Server running at:")
    print(f"  👉  {url}")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 60)

    if not no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server. Goodbye!")

if __name__ == '__main__':
    main()
