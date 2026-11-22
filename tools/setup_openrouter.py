"""Set up OpenRouter for your companion, step by step (kotor_player2/openrouter_setup.py). Run it from
"Set up OpenRouter.cmd" in the mod's folder, or: python tools/setup_openrouter.py"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2.openrouter_setup import run  # noqa: E402

if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    try:
        sys.exit(run(ROOT))
    except (KeyboardInterrupt, EOFError):
        print('\nStopped; nothing more was changed.')
        sys.exit(1)
