#!/usr/bin/env python3
"""
Gera lista M3U otimizada para SS IPTV a partir da API da RedeiTV.
- Mantém canais ativos
- Remove inativos somente após 6 atualizações consecutivas sem aparecer
- Adiciona canais novos automaticamente
- Agrupa por categorias do site
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
API_CHANNELS = "https://v2.redeitv.com.br/channels"
STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "state.json"
OUTPUT_M3U = Path(__file__).resolve().parent.parent / "playlist.m3u"
MAX_FAILS = 6  # remove após 6 atualizações sem aparecer
USER_AGENT = (
    "Mozilla/5.0 (compatible; RedeiTV-M3U-Generator/1.0; +https://github.com/)"
)
TIMEOUT = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("redeitv-m3u")


def fetch_channels() -> list[dict[str, Any]]:
    """Busca todos os canais da API oficial."""
    log.info("Buscando canais em %s", API_CHANNELS)
    resp = requests.get(
        API_CHANNELS,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise ValueError("Resposta da API não é uma lista de canais")
    log.info("Recebidos %d canais da API", len(data))
    return data


def load_state() -> dict[str, Any]:
    """Carrega estado persistente (fail_count por canal)."""
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
            log.info("Estado carregado: %d canais conhecidos", len(state.get("channels", {})))
            return state
        except Exception as e:
            log.warning("Falha ao ler state.json: %s — iniciando do zero", e)
    return {"channels": {}, "last_update": None, "version": 1}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    log.info("Estado salvo em %s", STATE_FILE)


def update_state(
    current: list[dict[str, Any]], state: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Atualiza o estado:
    - Canais presentes na API → fail_count = 0 (ativos)
    - Canais ausentes → fail_count += 1
    - Remove do estado (e da lista final) se fail_count >= MAX_FAILS
    Retorna a lista de canais que devem ir para o M3U e o novo estado.
    """
    now = datetime.now(timezone.utc).isoformat()
    known: dict[str, Any] = state.setdefault("channels", {})

    # Indexa canais atuais por id (preferido) e deduplica por slug
    current_by_id: dict[str, dict] = {}
    seen_slugs: set[str] = set()
    for ch in current:
        cid = str(ch.get("id") or "")
        slug = (ch.get("slug") or "").strip().lower()
        if not cid:
            cid = slug or (ch.get("name") or "").strip()
        if not cid:
            continue
        # Só considera ativos
        if not ch.get("isActive", True) or ch.get("status") not in (None, "ACTIVE", "active"):
            continue
        hls = (ch.get("hlsUrl") or "").strip()
        if not hls:
            continue
        # Evita duplicatas pelo mesmo slug (API às vezes retorna 2 entradas)
        if slug and slug in seen_slugs:
            continue
        if slug:
            seen_slugs.add(slug)
        current_by_id[cid] = ch

    # Atualiza conhecidos
    for cid, ch in current_by_id.items():
        entry = known.get(cid, {})
        entry.update(
            {
                "id": cid,
                "name": ch.get("name") or entry.get("name") or cid,
                "hlsUrl": ch.get("hlsUrl"),
                "logoUrl": ch.get("logoUrl") or entry.get("logoUrl"),
                "category": (ch.get("category") or {}).get("name")
                or entry.get("category")
                or "Outros",
                "slug": ch.get("slug") or entry.get("slug"),
                "fail_count": 0,
                "last_seen": now,
                "first_seen": entry.get("first_seen") or now,
            }
        )
        known[cid] = entry

    # Incrementa fail_count dos ausentes
    to_remove = []
    for cid, entry in known.items():
        if cid not in current_by_id:
            entry["fail_count"] = entry.get("fail_count", 0) + 1
            if entry["fail_count"] >= MAX_FAILS:
                to_remove.append(cid)
                log.info(
                    "Removendo canal inativo (fail=%d): %s",
                    entry["fail_count"],
                    entry.get("name"),
                )
            else:
                log.debug(
                    "Canal ausente (fail=%d/%d): %s",
                    entry["fail_count"],
                    MAX_FAILS,
                    entry.get("name"),
                )

    for cid in to_remove:
        del known[cid]

    # Lista final: todos que ainda estão no estado (ativos + graça de 6 ciclos)
    final_channels = sorted(
        known.values(),
        key=lambda x: (
            x.get("category") or "",
            (x.get("name") or "").lower(),
        ),
    )

    state["last_update"] = now
    state["channels"] = known
    state["total_active"] = len(current_by_id)
    state["total_in_playlist"] = len(final_channels)

    log.info(
        "Canais ativos na API: %d | Na playlist (com graça): %d | Removidos: %d",
        len(current_by_id),
        len(final_channels),
        len(to_remove),
    )
    return final_channels, state


def escape_m3u(value: str | None) -> str:
    if not value:
        return ""
    return (
        str(value)
        .replace("\n", " ")
        .replace("\r", " ")
        .replace('"', "'")
        .strip()
    )


def generate_m3u(channels: list[dict[str, Any]], output: Path) -> None:
    """Gera arquivo M3U otimizado para SS IPTV."""
    lines: list[str] = [
        "#EXTM3U",
        f"#EXTINF:-1 tvg-name=\"RedeiTV Playlist\" group-title=\"Info\","
        f"Atualizado em {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | "
        f"{len(channels)} canais",
        "https://canais.redeitv.com.br/",
    ]

    # Agrupa por categoria para manter ordem legível
    by_cat: dict[str, list[dict]] = {}
    for ch in channels:
        cat = ch.get("category") or "Outros"
        by_cat.setdefault(cat, []).append(ch)

    # Ordena categorias (as do site primeiro, depois alfabético)
    preferred = [
        "São Paulo",
        "Rio de Janeiro",
        "Minas Gerais",
        "Rio Grande do Sul",
        "Bahia",
        "Ceará",
        "Pernambuco",
        "Paraná",
        "Santa Catarina",
        "Nacional",
        "Kids",
        "Internacional",
    ]
    ordered_cats = [c for c in preferred if c in by_cat] + sorted(
        c for c in by_cat if c not in preferred
    )

    for cat in ordered_cats:
        for ch in sorted(by_cat[cat], key=lambda x: (x.get("name") or "").lower()):
            name = escape_m3u(ch.get("name"))
            logo = escape_m3u(ch.get("logoUrl"))
            url = (ch.get("hlsUrl") or "").strip()
            if not url or not name:
                continue
            # Atributos padrão SS IPTV / players modernos
            attrs = [
                f'tvg-id="{escape_m3u(ch.get("slug") or name)}"',
                f'tvg-name="{name}"',
                f'tvg-logo="{logo}"' if logo else "",
                f'group-title="{escape_m3u(cat)}"',
            ]
            attr_str = " ".join(a for a in attrs if a)
            lines.append(f"#EXTINF:-1 {attr_str},{name}")
            lines.append(url)

    output.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines) + "\n"
    with open(output, "w", encoding="utf-8") as f:
        f.write(content)
    log.info("Playlist gerada: %s (%d linhas, %d canais)", output, len(lines), len(channels))


def main() -> int:
    try:
        current = fetch_channels()
        state = load_state()
        final, state = update_state(current, state)
        save_state(state)
        generate_m3u(final, OUTPUT_M3U)
        log.info("Concluído com sucesso.")
        return 0
    except Exception as e:
        log.exception("Erro fatal: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
