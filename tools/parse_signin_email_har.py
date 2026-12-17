"""Extract Sign in email HTML from firstmail HAR."""
import html as html_lib
import json
import re
import sys

har_path = sys.argv[1] if len(sys.argv) > 1 else r"c:\Users\admin\Downloads\firstmail.ltdsignin.har"

with open(har_path, encoding="utf-8") as f:
    har = json.load(f)

for e in har["log"]["entries"]:
    text = e.get("response", {}).get("content", {}).get("text", "") or ""
    if "Sign in to Arc House" not in text:
        continue
    if '"body"' not in text:
        continue
    data = json.loads(text)
    body = data.get("email", {}).get("body") or ""
    body = html_lib.unescape(body)
    print("=== SUBJECT ===", data["email"]["subject"])
    print("=== FROM ===", data["email"]["from"])
    print("=== LINKS ===")
    for m in re.finditer(r'href=["\']([^"\']+)["\']', body, re.I):
        print(m.group(1))
    idx = body.find("link-button")
    if idx >= 0:
        print("=== BUTTON BLOCK ===")
        print(body[idx : idx + 600])
    break
