"""Open the optional text-only Player2 companion controller."""
import argparse
import json
from pathlib import Path
import sys
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kotor_player2.controller import Controller
from kotor_player2.profile import ProfileStore
from kotor_player2.server import make_server


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    private=ROOT/'local/player2'
    private.mkdir(parents=True,exist_ok=True)
    profile=ProfileStore(private/'profile.json')
    controller=Controller(ROOT,profile)
    server=make_server(controller,args.port)
    url='http://127.0.0.1:'+str(server.server_port)+'/'
    (private/'server.json').write_text(json.dumps(dict(url=url,pid=__import__('os').getpid()),indent=2))
    controller.start()
    print('Companion text panel: '+url,flush=True)
    print('No guest or host is changed until Connect character is selected.',flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        controller.stop()


if __name__=='__main__':
    main()
