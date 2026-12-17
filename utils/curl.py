"""Преобразование cURL из DevTools в код requests."""
from __future__ import annotations

import re
import shlex
from typing import Any


def export_curl_to_python(curl_command: str) -> str:
    """
    Преобразует строку cURL (Copy as cURL из Chrome DevTools) в шаблон requests.

    Пример использования:
        code = export_curl_to_python(open('request.curl').read())
        print(code)
    """
    curl_command = curl_command.strip()
    if curl_command.startswith("curl "):
        curl_command = "curl " + curl_command[4:]

    try:
        parts = shlex.split(curl_command)
    except ValueError:
        parts = curl_command.split()

    if not parts or parts[0] != "curl":
        raise ValueError("Строка должна начинаться с 'curl'")

    method = "GET"
    url = ""
    headers: dict[str, str] = {}
    cookies: dict[str, str] = {}
    data: str | None = None
    json_body: str | None = None

    i = 1
    while i < len(parts):
        token = parts[i]
        if token in ("-X", "--request") and i + 1 < len(parts):
            method = parts[i + 1].upper()
            i += 2
            continue
        if token in ("-H", "--header") and i + 1 < len(parts):
            header = parts[i + 1]
            if ":" in header:
                name, value = header.split(":", 1)
                headers[name.strip()] = value.strip()
            i += 2
            continue
        if token in ("-b", "--cookie") and i + 1 < len(parts):
            for pair in parts[i + 1].split(";"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    cookies[k.strip()] = v.strip()
            i += 2
            continue
        if token in ("-d", "--data", "--data-raw", "--data-binary") and i + 1 < len(parts):
            data = parts[i + 1]
            method = "POST"
            i += 2
            continue
        if token == "--json" and i + 1 < len(parts):
            json_body = parts[i + 1]
            method = "POST"
            i += 2
            continue
        if token.startswith("http"):
            url = token
        i += 1

    if not url:
        for part in parts[1:]:
            if part.startswith("http"):
                url = part
                break

    lines = [
        "import requests",
        "",
        f"url = {url!r}",
        f"method = {method!r}",
        f"headers = {headers!r}",
        f"cookies = {cookies!r}",
    ]
    if json_body is not None:
        lines.append(f"json_body = {json_body!r}")
        lines.append("response = requests.request(method, url, headers=headers, cookies=cookies, json=json.loads(json_body))")
    elif data is not None:
        lines.append(f"data = {data!r}")
        if headers.get("Content-Type", "").startswith("application/json"):
            lines.append("response = requests.request(method, url, headers=headers, cookies=cookies, json=__import__('json').loads(data))")
        else:
            lines.append("response = requests.request(method, url, headers=headers, cookies=cookies, data=data)")
    else:
        lines.append("response = requests.request(method, url, headers=headers, cookies=cookies)")
    lines.append("print(response.status_code, response.text[:500])")
    return "\n".join(lines)


def parse_curl_headers(curl_command: str) -> dict[str, str]:
    """Извлекает только заголовки из cURL."""
    code = export_curl_to_python(curl_command)
    match = re.search(r"headers = (\{.*\})", code, re.DOTALL)
    if not match:
        return {}
    return eval(match.group(1))  # noqa: S307 — утилита для ручного импорта
