"""Extract unique GraphQL operations from HAR into captured/operations.json."""
import json
from pathlib import Path

HAR_FILES = [
    Path(r"c:\Users\admin\Downloads\community.arc.ioregistr.har"),
    Path(r"c:\Users\admin\Downloads\community.arc.ioprofilesave.har"),
    Path(r"c:\Users\admin\Downloads\community.arc.iocheckvideo.har"),
]
OUT = Path(__file__).resolve().parents[1] / "captured" / "operations.json"


def header_dict(entry: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in entry["request"]["headers"] if not h["name"].startswith(":")}


def main() -> None:
    ops: dict[str, dict] = {}
    sample_headers: dict[str, str] | None = None

    for har_path in HAR_FILES:
        with open(har_path, encoding="utf-8") as f:
            har = json.load(f)
        for e in har["log"]["entries"]:
            if "/api/graphql" not in e["request"]["url"]:
                continue
            body = e["request"].get("postData", {}).get("text", "")
            if not body:
                continue
            payload = json.loads(body)
            name = payload.get("operationName", "anonymous")
            if name not in ops:
                ops[name] = {
                    "operationName": name,
                    "variables": payload.get("variables"),
                    "query": payload.get("query"),
                    "source_har": har_path.name,
                }
                if sample_headers is None:
                    sample_headers = header_dict(e)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"headers_sample": sample_headers, "operations": ops}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Wrote {len(ops)} operations to {OUT}")


if __name__ == "__main__":
    main()
