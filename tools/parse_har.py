"""One-off HAR parser – extracts community.arc.io API calls."""
import json
import sys
from pathlib import Path


def main(*paths: str) -> None:
    for har_path in paths:
        print(f"\n{'='*60}\n{har_path}\n{'='*60}")
        with open(har_path, encoding="utf-8") as f:
            har = json.load(f)
        for e in har["log"]["entries"]:
            req = e["request"]
            url = req["url"]
            if "community.arc.io" not in url:
                continue
            if "/api/" not in url and "/login/callback" not in url:
                continue
            method = req["method"]
            status = e["response"]["status"]
            body = req.get("postData", {}).get("text", "")
            op = ""
            if body and body.startswith("{"):
                try:
                    op = json.loads(body).get("operationName", "")
                except json.JSONDecodeError:
                    pass
            print(f"{method} {status} {url[:100]} op={op!r}")
            if body and len(body) < 2000:
                print(f"  body: {body[:500]}")
            elif op:
                print(f"  body_len: {len(body)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
