import argparse
import json
import os
from pathlib import Path

from .http import Server
from .service import Service


def main():
    parser = argparse.ArgumentParser(description='UNFLAT local Backend Integration API')
    parser.add_argument('--root', type=Path, default=Path('backend/.state'))
    parser.add_argument('--settings', type=Path)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    settings = json.loads(args.settings.read_text(encoding='utf-8')) if args.settings else {}
    service = Service(args.root, settings)
    service.start()
    server = None
    try:
        server = Server(('127.0.0.1', args.port), service, token=os.environ.get('UNFLAT_BACKEND_TOKEN'))
        print(json.dumps({'url': f'http://127.0.0.1:{server.server_port}', 'paid_enabled': service.settings['allow_paid']}), flush=True)
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.server_close()
        service.close()


if __name__ == '__main__':
    main()
