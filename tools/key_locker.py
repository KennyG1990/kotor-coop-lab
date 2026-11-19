"""The companion's encrypted key locker (kotor_player2/locker.py). Type keys here yourself; nothing prints them.

  python tools/key_locker.py add openrouter     store your OpenRouter key (typed, never shown)
  python tools/key_locker.py list               what it holds: names, last four characters, day added
  python tools/key_locker.py remove openrouter  take it out
  python tools/key_locker.py serve              open it in this window (needed only with a passphrase)
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2.locker import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
