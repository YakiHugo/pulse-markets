import argparse
from http.client import HTTPConnection, HTTPException
import json
import webbrowser

from .server import local_server, snapshot


def running(port):
    client = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", "/api/health")
        response = client.getresponse()
        return response.status == 200 and json.loads(response.read(100)) == {"service": "pulse-markets"}
    except (OSError, HTTPException, ValueError):
        return False
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description="Pulse Markets · 本地市场看板")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--open", action="store_true", help="自动打开浏览器")
    parser.add_argument("--snapshot", action="store_true", help="仅生成示例行情和快讯的离线快照")
    args = parser.parse_args()
    if args.snapshot:
        return snapshot()
    if not 1 <= args.port <= 65535:
        parser.error("端口范围为 1 至 65535")
    url = f"http://127.0.0.1:{args.port}/"
    if args.open and running(args.port):
        webbrowser.open(url)
        return
    try:
        server = local_server(args.port)
    except OSError:
        parser.error("无法启动本地服务，可通过 --port 更换端口")
    with server:
        print(f"Pulse Markets {url}  ·  按 Control+C 退出", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
