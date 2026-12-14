"""Public Computrabajo search/detail over bounded HTTP, without Node or portal sessions."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from radar import __version__
from radar.normalize import normalize_text
from radar.sources.base import query_variants

BASE = "https://pe.computrabajo.com"
DETAIL = "https://oferta.computrabajo.com/offer/"

# Use standard HTML content negotiation while keeping Radar's identity explicit.
HEADERS = {
    "User-Agent": f"Mozilla/5.0 (compatible; Radar/{__version__}; +https://github.com/apontebravopaologabriel-prog/radar)",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-PE,es;q=0.9",
}


def _slug(text):
    return re.sub(r"[^a-z0-9-]", "", re.sub(r"\s+", "-", normalize_text(text)))[:200]


def fetch(client, url):
    with client.stream("GET", url) as response:
        # El portal renombra slugs (301): se siguen los redirects solo dentro de
        # computrabajo.com; cualquier otro destino es una desviación sospechosa.
        final_host = urlsplit(str(response.url)).hostname or ""
        if not final_host.endswith("computrabajo.com"):
            raise ValueError(f"Computrabajo redirigió fuera de su dominio: {final_host}")
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > 5*1024*1024:
                raise ValueError("Computrabajo devolvió una respuesta demasiado grande")
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace")


def cards(html):
    soup = BeautifulSoup(html, "html.parser")
    results = []
    for card in soup.select("article.box_offer"):
        link = card.select_one("h2 a.js-o-link")
        if not link:
            continue
        href = str(link.get("href") or "").split("#")[0]
        if not href:
            continue
        url = urljoin(BASE, href)
        if urlsplit(url).hostname != "pe.computrabajo.com":
            continue
        company = card.select_one("[offer-grid-article-company-url]") or card.select_one("p.dFlex.vm_fx")
        location = card.select_one("p.fs16.fc_base.mt5:not(.dFlex) span.mr10")
        published = card.select_one("p.fs13.fc_aux")
        salary = card.select_one(".icon.i_salary")
        mode = card.select_one(".icon.i_home_office, .icon.i_home")
        results.append({"offerId": card.get("data-id"), "title": link.get_text(" ", strip=True),
                        "company": company.get_text(" ", strip=True) if company else None,
                        "location": location.get_text(" ", strip=True) if location else None,
                        "publishedDate": published.get_text(" ", strip=True) if published else None,
                        "salary": salary.parent.get_text(" ", strip=True) if salary else None,
                        "modality": mode.parent.get_text(" ", strip=True) if mode else None, "url": url})
    if not results and not re.search(r"no (?:se encontraron|encontramos|hay) (?:ofertas|resultados)|0 ofertas", normalize_text(soup.get_text(" "))):
        raise RuntimeError("Computrabajo no devolvió tarjetas reconocibles; puede haber cambiado el formato o bloqueado la consulta.")
    return results


def detail(payload):
    offer = payload.get("o")
    if not isinstance(offer, dict):
        raise ValueError("Computrabajo devolvió un detalle sin oferta")  # noqa: TRY004 - malformed source payload
    description = BeautifulSoup(str(offer.get("ld") or ""), "html.parser").get_text("\n", strip=True)
    return {"title": offer.get("ltr") or offer.get("t"), "company": offer.get("cn"),
            "description": description, "city": offer.get("c"), "department": offer.get("l"),
            "salary": offer.get("lss"), "contractType": offer.get("lsj"), "workday": offer.get("lset")}


def _enrich_item(client, item):
    offer_id = str(item.get("offerId") or "")
    if not re.fullmatch(r"[a-fA-F0-9]{32}", offer_id):
        return item
    try:
        data = detail(json.loads(fetch(client, DETAIL+offer_id+"/d/j?ipo=3&iapo=1")))
        # Keep publication date, identity, location and public URL from the search card.
        item.update({k: v for k, v in data.items() if v})
    except (httpx.HTTPError, ValueError):
        pass
    return item


# El slug une todas las palabras de la frase del paquete: una consulta larga puede
# no devolver nada aunque el mercado tenga ofertas del rol (igual que en Bumeran).
# Se reintenta con prefijos mas cortos solo cuando la frase completa quedo vacia.


def search(query, location, limit, enrich=True, offset=0):
    for variant in query_variants(query):
        items = _search_once(variant, location, limit, enrich=enrich, offset=offset)
        if items:
            return items
    return []


def _search_once(query, location, limit, enrich=True, offset=0):
    base_url = BASE + "/trabajo-de-" + _slug(query)
    if location:
        base_url += "-en-" + _slug(location)
    wanted = max(0, int(limit)) + max(0, int(offset))
    collected: list[dict] = []
    seen: set[str] = set()
    with httpx.Client(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        page = 1
        while len(collected) < wanted:
            url = base_url if page == 1 else f"{base_url}?p={page}"
            batch = cards(fetch(client, url))
            fresh = [i for i in batch if str(i.get("offerId")) not in seen]
            if not fresh:
                break
            for item in fresh:
                seen.add(str(item.get("offerId")))
            collected.extend(fresh)
            page += 1
        selected = collected[max(0, int(offset)):][:max(0, int(limit))]
        if enrich and selected:
            # El detalle es 1 HTTP por oferta: en paralelo acotado (el cliente httpx
            # sincronico comparte el pool entre hilos) en vez de secuencial.
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=8) as pool:
                selected = list(pool.map(lambda item: _enrich_item(client, item), selected))
        return selected
