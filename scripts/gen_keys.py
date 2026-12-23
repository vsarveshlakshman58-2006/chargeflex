"""Create the token-signing key pair (run once).

    python scripts/gen_keys.py

keys/server_private.pem  stays on the laptop / goes into the cloud host's secret settings. Never commit it.
keys/server_public.pem   goes into the ESP32 firmware so it can check tokens offline.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import config, tokens  # noqa: E402

if config.PRIVATE_KEY_PATH.exists() and "--force" not in sys.argv:
    print(f"Key already exists at {config.PRIVATE_KEY_PATH}. Use --force to replace it "
          "(old tokens and the ESP32's copy of the public key will stop working).")
else:
    tokens.generate_keys()
    print("Wrote", config.PRIVATE_KEY_PATH)
    print("Wrote", config.PUBLIC_KEY_PATH)

if "--cloud" in sys.argv:
    one_line = config.PRIVATE_KEY_PATH.read_text().strip().replace("\n", "\\n")
    print("\nPaste this as the value of CF_PRIVATE_KEY_PEM on your cloud host (keep it secret):\n")
    print(one_line)
