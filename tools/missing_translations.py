"""List Arabic message ids used in code/templates that have no English translation yet.
Usage: python tools/missing_translations.py   (needs polib)"""
import json, subprocess, sys, polib
subprocess.run([sys.executable, "tools/extract_msgids.py"], check=True, stdout=subprocess.DEVNULL)
ids = json.load(open("/tmp/msgids.json", encoding="utf-8"))
have = {e.msgid for e in polib.pofile("locale/en/LC_MESSAGES/django.po")}
missing = [i for i in ids if i not in have]
print(len(missing), "missing")
for i in missing:
    print(json.dumps(i, ensure_ascii=False))
