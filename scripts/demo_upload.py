"""Upload every valid sample document through the public API and print the outcome.

    make demo        (or: python scripts/demo_upload.py [--base-url https://localhost:8443])

Signs in as the demo reviewer with AURORA_DEMO_PASSWORD from the environment or .env.
Already-uploaded samples are reported as duplicates (uploads are de-duplicated by hash).
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CA = ROOT / "artifacts" / "internal-ca.pem"  # `make up` leaves it there
GROUPS = {"application": "social-services", "medical_certificate": "social-services"}
DONE = {"IN_REVIEW", "APPROVED", "REJECTED", "FAILED"}


def demo_password() -> str:
    if os.environ.get("AURORA_DEMO_PASSWORD"):
        return os.environ["AURORA_DEMO_PASSWORD"]
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("AURORA_DEMO_PASSWORD="):
            return line.split("=", 1)[1]
    raise SystemExit("AURORA_DEMO_PASSWORD is not set (run `make env`)")


def call(base: str, method: str, path: str, token: str | None = None, *, json_body=None, upload=None):
    headers, data = {}, None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if json_body is not None:
        data, headers["Content-Type"] = json.dumps(json_body).encode(), "application/json"
    if upload is not None:
        group, name, content = upload
        boundary = uuid.uuid4().hex
        data = b"".join([
            f'--{boundary}\r\nContent-Disposition: form-data; name="access_group"\r\n\r\n'
            f"{group}\r\n".encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ])
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    # Scheme is validated in main(): only https base URLs are accepted.
    req = urllib.request.Request(base + "/api/v1" + path, data=data, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30, context=tls()) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


def tls() -> ssl.SSLContext:
    """Accepts the authorities this computer knows, and AURORA's own."""
    context = ssl.create_default_context()
    if CA.exists():
        context.load_verify_locations(CA)
    return context


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost:8443")
    args = parser.parse_args()
    if urllib.parse.urlsplit(args.base_url).scheme != "https":
        raise SystemExit("--base-url must be an https URL: the API answers only over HTTPS")
    status, body = call(args.base_url, "POST", "/auth/token",
                        json_body={"email": "reviewer@aurora.example", "password": demo_password()})
    if status != 200:
        raise SystemExit(f"login failed: {status} {body}")
    token = body["access_token"]

    manifest = json.loads((ROOT / "samples" / "manifest.json").read_text())["samples"]
    pending: dict[str, str] = {}
    for sample in manifest:
        if sample["file"].startswith("invalid/"):
            continue
        path = ROOT / "samples" / sample["file"]
        group = GROUPS.get(sample["label"], "finance")
        status, body = call(args.base_url, "POST", "/documents", token,
                            upload=(group, path.name, path.read_bytes()))
        if status == 202:
            pending[body["document"]["id"]] = path.name
        else:
            print(f"  {path.name:34s} not uploaded: {status} {body.get('message')}")

    deadline = time.time() + 120
    while pending and time.time() < deadline:
        for doc_id in list(pending):
            _, doc = call(args.base_url, "GET", f"/documents/{doc_id}", token)
            if doc["document"]["status"] in DONE:
                print(f"  {pending.pop(doc_id):34s} -> {doc['document']['status']}")
        time.sleep(1)
    for name in pending.values():
        print(f"  {name:34s} still processing")
    print(f"\nReview queue: {args.base_url}/review (sign in as reviewer@aurora.example)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
