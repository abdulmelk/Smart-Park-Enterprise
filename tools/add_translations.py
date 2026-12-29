"""Append translations from a JSON dict {arabic: english} to the .po file and recompile."""
import json, sys, polib
po = polib.pofile("locale/en/LC_MESSAGES/django.po")
have = {e.msgid for e in po}
for ar, en in json.load(open(sys.argv[1], encoding="utf-8")).items():
    if ar not in have:
        po.append(polib.POEntry(msgid=ar, msgstr=en, flags=["python-format"] if "%(" in ar else []))
po.save(); po.save_as_mofile("locale/en/LC_MESSAGES/django.mo"); print("total", len(po))
