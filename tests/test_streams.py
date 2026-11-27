#!/usr/bin/env python3
"""
Testa se os links HLS da playlist estão acessíveis e "tocando".
Verifica:
1. HTTP status do playlist.m3u8
2. Presença de tags HLS válidas (#EXTM3U / #EXT-X-)
3. (opcional) primeiro segmento .ts responde 200

Uso:
  python tests/test_streams.py [--limit N] [--timeout T]
"""

from __future__ import annotations

import argparse
import logging
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("test-streams")

ROOT = Path(__file__).resolve().parent.parent
PLAYLIST = ROOT / "playlist.m3u"
USER_AGENT = "Mozilla/5.0 (compatible; RedeiTV-Stream-Tester/1.0)"


def parse_m3u(path: Path) -> list[tuple[str, str]]:
    """Retorna lista de (nome, url)."""
    channels: list[tuple[str, str]] = []
    name = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#EXTINF:"):
                # pega o nome após a última vírgula
                if "," in line:
                    name = line.split(",", 1)[1].strip()
                else:
                    name = "unknown"
            elif line and not line.startswith("#") and name:
                channels.append((name, line))
                name = None
    return channels


def check_stream(name: str, url: str, timeout: float) -> dict:
    """Verifica se o stream HLS responde corretamente."""
    result = {
        "name": name,
        "url": url,
        "ok": False,
        "status": None,
        "error": None,
        "has_hls": False,
        "segment_ok": None,
    }
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        result["status"] = r.status_code
        if r.status_code != 200:
            result["error"] = f"HTTP {r.status_code}"
            return result

        text = r.text[:4000]
        if "#EXTM3U" in text or "#EXT-X-" in text:
            result["has_hls"] = True
        else:
            result["error"] = "Resposta não parece HLS"
            return result

        # Tenta achar um segmento e verificar
        segment_url = None
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and (
                ".ts" in line or ".m4s" in line or line.endswith(".m3u8")
            ):
                segment_url = urljoin(url, line)
                break

        if segment_url:
            try:
                # HEAD ou GET parcial
                rs = session.head(segment_url, timeout=timeout, allow_redirects=True)
                if rs.status_code >= 400:
                    rs = session.get(segment_url, timeout=timeout, stream=True)
                    # lê só um pouco
                    next(rs.iter_content(1024), None)
                result["segment_ok"] = rs.status_code < 400
            except Exception as e:
                result["segment_ok"] = False
                result["error"] = f"segmento: {e}"
        else:
            result["segment_ok"] = None  # master playlist sem media imediato

        result["ok"] = result["has_hls"] and (
            result["segment_ok"] is True or result["segment_ok"] is None
        )
    except requests.Timeout:
        result["error"] = "timeout"
    except Exception as e:
        result["error"] = str(e)[:120]

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Testa streams da playlist M3U")
    parser.add_argument("--limit", type=int, default=30, help="Máximo de canais a testar (0=todos)")
    parser.add_argument("--timeout", type=float, default=12.0, help="Timeout por request")
    parser.add_argument("--workers", type=int, default=8, help="Threads paralelas")
    parser.add_argument("--sample", action="store_true", help="Amostra aleatória em vez dos primeiros")
    args = parser.parse_args()

    if not PLAYLIST.exists():
        log.error("Playlist não encontrada: %s — rode generate_playlist.py primeiro", PLAYLIST)
        return 1

    channels = parse_m3u(PLAYLIST)
    log.info("Playlist contém %d canais", len(channels))

    if args.limit and args.limit < len(channels):
        if args.sample:
            channels = random.sample(channels, args.limit)
        else:
            channels = channels[: args.limit]
        log.info("Testando %d canais...", len(channels))

    ok_count = 0
    fail_count = 0
    results = []

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {
            ex.submit(check_stream, name, url, args.timeout): (name, url)
            for name, url in channels
        }
        for fut in as_completed(futures):
            res = fut.result()
            results.append(res)
            if res["ok"]:
                ok_count += 1
                log.info("OK  | %s", res["name"][:50])
            else:
                fail_count += 1
                log.warning(
                    "FAIL| %s → %s (status=%s)",
                    res["name"][:40],
                    res.get("error") or "?",
                    res.get("status"),
                )

    total = ok_count + fail_count
    pct = (ok_count / total * 100) if total else 0
    log.info("=" * 50)
    log.info("Resultado: %d OK / %d FAIL (%.1f%% funcionando)", ok_count, fail_count, pct)
    log.info("=" * 50)

    # Considera sucesso se pelo menos 70% dos testados funcionam
    if pct < 70 and total >= 5:
        log.error("Taxa de sucesso abaixo de 70%% — verifique a API ou os streams")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
