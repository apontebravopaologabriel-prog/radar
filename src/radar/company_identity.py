"""Deterministic detection of generic employers, intermediaries/agencies, and named clients."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from radar.normalize import normalize_company_key, normalize_text

GENERIC_NAME = re.compile(
    r"^(?:"
    r"(?:somos\s+una?\s+)?(?:importante|reconocid[ao]|prestigios[ao]|destacad[ao]|gran|s[oó]lida)\s+empresa\b"
    r"|empresa\s+(?:del\s+sector|del\s+rubro|confidencial|reconocid[ao]|l[ií]der|an[oó]nima|peruana|nacional|transnacional|multinacional|industrial|comercial)\b"
    r"|(?:cliente\s+)?confidencial\b"
    r"|l[ií]der\s+del\s+(?:sector|rubro)\b"
    r"|transnacional\s+l[ií]der\b"
    r"|no\s+indicad[ao]$"
    r"|sin\s+(?:nombre|empresa)$"
    r"|an[oó]nim[ao](?:\s+s\.?a\.?c\.?)?$"
    r"|reservad[ao]$"
    r"|ocult[ao]$"
    r")",
)

# Known staffing/recruiting/headhunting publishers in Peru and unambiguous HR-agency terms.
_INTERMEDIARY_BRAND_RE = re.compile(
    r"\b(?:"
    r"adecco|manpower\w*|overall(?:\s+(?:strategy|business|resources))?|corporativo\s+overall"
    r"|lavoro\s+peru|grupo\s*expro|grupo\s+tawa|tawa\s+peru|tawa\s+consulting|eurofirms"
    r"|total\s+talent|partner\s+service|michael\s+page|page\s+personnel|robert\s+half"
    r"|randstad|experis|kelly\s+services|hays|korn\s+ferry|cornerstone|dna\s+human"
    r"|grafton|bluepartner|grupo\s+progestion|salesland|chamba\s+talent|eulen"
    r"|rcs\s+capital\s+humano|asertiva\s+consulting|ibn\s+talent|m&t\s+professional\s+talent"
    r"|talen\s*-?\s*tu|in\s*-?\s*talent|believing\s+talents|hr\s*&\s*coach|idoneo\s+consultores"
    r"|grupo\s+proterra|arch\s+latam|cl\s+selection"
    r")\b"
)

_INTERMEDIARY_TYPE_RE = re.compile(
    r"\b(?:"
    r"consultora\s+de\s+(?:rr\.?\s*hh\.?|recursos\s+humanos|talento|seleccion|gestion\s+humana)"
    r"|(?:seleccion|reclutamiento)\s+de\s+personal"
    r"|headhunt\w*|staffing|talent\s+solutions|human\s+resources|recursos\s+humanos"
    r"|talento\s+humano|capital\s+humano|intermediacion\s+laboral"
    r")\b"
)

_INTERMEDIARY_DESC_RE = re.compile(
    r"(?:"
    r"\bpor\s+encargo\s+de\s+(?:nuestr[oa]\s+(?:importante\s+|prestigios[oa]\s+|reconocid[oa]\s+|destacad[oa]\s+|gran\s+)?cliente|uno\s+de\s+nuestros\s+(?:principales\s+|importantes\s+)?clientes|un[oa]?\s+(?:importante\s+|reconocid[ao]\s+|prestigios[ao]\s+)?(?:empresa|cliente|grupo|compa[ñn][ií]a)|la\s+empresa|importante\s+empresa)"
    r"|\b(?:para|a\s+solicitud\s+de|a\s+pedido\s+de)\s+(?:nuestr[oa]\s+(?:importante\s+|prestigios[oa]\s+|reconocid[oa]\s+|destacad[oa]\s+|gran\s+)?cliente|uno\s+de\s+nuestros\s+(?:principales\s+|importantes\s+)?clientes)\b(?!\s+(?:interno|final)\b)"
    r"|\bnuestr[oa]\s+cliente\s*(?:,|es\b|se\s+encuentra\b|requiere\b|busca\b|solicita\b|necesita\b|nos\s+ha\s+encargado\b|est[aá]\s+en\s+b[uú]squeda\b)"
    r"|\bempresa\s+cliente\b"
    r")",
    re.IGNORECASE,
)

# Avoid false matches in B2B/service copy ("satisfacción de nuestro cliente", "atención para nuestro cliente").
_B2B_CUSTOMER_PREFIX_RE = re.compile(
    r"(?:atenci[oó]n|servicio|soporte|experiencia|satisfacci[oó]n|fidelizaci[oó]n|valor|soluciones?|calidad|entregas?|productos?)\s+(?:para|de|a)\s+$",
    re.IGNORECASE,
)

_WORD_CHARS = r"A-Za-zÁÉÍÓÚÑáéíóúñÜü0-9&'\-/"
_LEGAL_ENTITY_SUFFIX = r"(?:\s+(?:S\.?\s*A\.?\s*C\.?|S\.?\s*A\.?\s*A\.?|S\.?\s*R\.?\s*L\.?|E\.?\s*I\.?\s*R\.?\s*L\.?|S\.?\s*A\.?|Ltda\.?))?"
_NAME_CORE = rf"([A-ZÁÉÍÓÚÑ][{_WORD_CHARS}]*(?:\s+(?:de|del|la|las|los|y|&|e|en|[A-ZÁÉÍÓÚÑ][{_WORD_CHARS}]*|[a-z]{{1,3}}\.?)){{0,5}}?{_LEGAL_ENTITY_SUFFIX})"

_NAMED_CLIENT_RE = re.compile(
    r"(?P<trigger>"
    r"(?:[Pp]or\s+encargo\s+de(?:\s+nuestr[oa]\s+(?:importante\s+|prestigios[oa]\s+|reconocid[oa]\s+|destacad[oa]\s+)?cliente|\s+uno\s+de\s+nuestros\s+(?:principales\s+|importantes\s+)?clientes|\s+la\s+empresa)?"
    r"|[Pp]ara\s+(?:nuestr[oa]\s+(?:importante\s+|prestigios[oa]\s+|reconocid[oa]\s+|destacad[oa]\s+)?cliente|uno\s+de\s+nuestros\s+(?:principales\s+|importantes\s+)?clientes)"
    r"|[Nn]uestr[oa]\s+cliente)"
    r"(?:\s*[,:\-]\s*|\s+)"
    r"(?:la\s+empresa\s+|el\s+grupo\s+)?"
    r")"
    + _NAME_CORE
    + r"(?=\s*(?:[,;:\(\)\n]|$|\.(?!\s*[A-Z]\.)|\s+(?:en\s+|empresa\b|compa[ñn][ií]a\b|l[ií]der\b|dedicad[ao]\b|especializad[ao]\b|perteneciente\b|ubicad[ao]\b|del\s+sector\b|del\s+rubro\b|nos\s+encontramos\b|se\s+encuentra\b|buscamos\b|requiere\b|busca\b|solicita\b|necesita\b|un\b|una\b|capaz\b|quien\b|con\s+m[aá]s\b|con\s+presencia\b|y\s+nos\b|estamos\b|[Rr]equisitos?\b|[Ff]unciones?\b|[Bb]eneficios?\b|[Oo]frecemos\b|[Pp]erfil\b)))",
)

_SELF_INTRO_RE = re.compile(
    r"(?:^|[\n.!?]\s+)(?P<trigger>(?:En|Somos)\s+)"
    + _NAME_CORE
    + r"(?=\s*(?:[,;:\(\)]|\s+(?:nos\s+encontramos\b|estamos\s+(?:en\s+b[uú]squeda|buscando)\b|buscamos\b|requerimos\b|somos\s+un|es\s+una\s+empresa\b|te\s+invitamos\b|creemos\b)))",
)

_NON_COMPANY_STARTS = frozenset({
    "importante", "empresa", "empresas", "compania", "reconocida", "reconocido", "prestigiosa",
    "prestigioso", "destacada", "destacado", "lider", "transnacional", "multinacional", "peruana",
    "peruano", "nacional", "internacional", "global", "solida", "solido", "exitosa", "moderna",
    "principal", "gran", "sector", "rubro", "bancario", "financiero", "minero", "industrial",
    "retail", "consumo", "cliente", "clientes", "organizacion", "institucion", "entidad",
    "grupo empresarial", "estamos", "nos", "buscamos", "requiere", "solicita",
    "necesita", "area", "equipo", "proyecto", "cuenta", "sede", "planta", "tienda", "obra",
    "unidad", "lima", "peru", "callao", "arequipa", "trujillo", "piura", "cusco", "busqueda",
    "proceso", "oportunidad", "marco", "caso", "actualidad", "conjunto", "linea", "relacion",
    "colaboracion", "alianza", "asociacion", "consorcio", "nuestro", "nuestra", "este", "esta",
    "estos", "estas", "todo", "toda", "todos", "todas", "cada", "uno", "una", "el", "la", "los",
    "las", "un", "su", "sus", "tu", "mi", "quien", "que", "donde", "cuando", "como", "para",
    "por", "con", "sin", "sobre", "entre", "desde", "hasta", "mas", "muy", "puesto", "cargo",
    "posicion", "rol", "vacante", "oferta", "convocatoria", "especialista", "analista", "jefe",
    "asistente", "auxiliar", "practicante", "ingeniero", "tecnico", "operario", "coordinador",
    "supervisor", "gerente", "director", "ejecutivo", "vendedor", "asesor", "consultor",
    "trabajar", "formar", "integrar", "crecer", "brindar", "ofrecer", "desarrollar",
    "marca", "cadena", "red", "corporacion", "holding", "sociedad", "fundacion",
    "distrito", "ciudad", "zona", "region", "provincia", "pais", "mercado", "top",
    "requisitos", "requisito", "funciones", "funcion", "beneficios", "ofrecemos", "perfil",
})

_NON_COMPANY_EXACT = frozenset({
    "empresa", "cliente", "grupo", "peru", "lima", "latam", "banca", "mineria", "retail",
    "industria", "salud", "educacion", "logistica", "tecnologia", "telecomunicaciones",
    "construccion", "alimentos", "servicios", "comercio", "manufactura", "energia",
    "consultora", "consultoria", "confidencial", "anonimo", "empresa lider", "importante empresa",
    "gran empresa", "marca lider", "empresa peruana", "empresa industrial", "empresa minera",
    "empresa comercial", "empresa de servicios", "empresa de consumo", "empresa de retail",
    "colegios peruanos", "zona sur", "zona norte", "zona este", "lima sur", "lima norte",
    "lima este", "lima centro", "lima metropolitana", "top",
    "hotel", "restaurante", "clinica", "colegio", "universidad", "banco", "financiera",
    "tienda", "supermercado", "laboratorio", "constructora", "inmobiliaria", "distribuidora",
})

_TRAILING_NOISE_RE = re.compile(
    r"\s+(?:en\s+(?:Lima|Per[uú]|distintas|la\s+ciudad|el\s+Per[uú]).*|un[ao]?$|nos$|se$|del$|de$|la$|el$|y$|\-+$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CompanyIdentity:
    is_intermediary: bool = False
    client_company: str | None = None
    client_source: Literal["client_mention", "description_intro"] | None = None
    evidence: str | None = None


def is_generic_company(name: str | None) -> bool:
    norm = normalize_text(name).strip(" .,:;–-")
    return not norm or bool(GENERIC_NAME.search(norm))


def is_intermediary_company(name: str | None) -> bool:
    norm = normalize_text(name).strip(" .,:;–-")
    if not norm or GENERIC_NAME.search(norm):
        return False
    return bool(_INTERMEDIARY_BRAND_RE.search(norm) or _INTERMEDIARY_TYPE_RE.search(norm))


def _clean_candidate(raw: str, publisher: str | None) -> str | None:
    cand = re.sub(r"\s+", " ", raw).strip(" ,.;:–-/\"'()")
    cand = _TRAILING_NOISE_RE.sub("", cand).strip(" ,.;:–-/\"'()")
    if not cand or len(cand) < 2 or len(cand) > 60:
        return None
    if not any(ch.isalpha() for ch in cand):
        return None
    # Strip trailing isolated single-letter artifact from truncated S.A. if any, unless valid legal suffix.
    if re.search(r"\bS$", cand) and not re.search(r"\bS\.?\s*A", cand):
        cand = re.sub(r"\s+S$", " S.A.", cand)
    norm = normalize_text(cand)
    if not norm or norm in _NON_COMPANY_EXACT or GENERIC_NAME.search(norm):
        return None
    words = norm.split()
    raw_words = cand.split()
    if len(words) > 6:
        return None
    # Allow Peruvian brand names starting with an article ("El Pozito", "La Positiva") when followed by a proper noun.
    if words[0] in {"el", "la", "los", "las"} and len(words) >= 2 and raw_words[1][:1].isupper() and words[1] not in _NON_COMPANY_STARTS:
        pass
    elif words[0] in _NON_COMPANY_STARTS:
        return None
    if len(words) == 1 and len(words[0]) < 3 and not cand.isupper():
        return None
    if any(phrase in norm for phrase in ("del sector", "del rubro", "en el rubro", "en el sector", "en telecomunicaciones", "de consumo masivo", "marca importante")):
        return None
    # Do not extract the publisher itself as its own client.
    if publisher:
        pub_key = normalize_company_key(publisher)
        cand_key = normalize_company_key(cand)
        if pub_key and cand_key and (cand_key == pub_key or (len(cand_key) >= 4 and (cand_key in pub_key or pub_key in cand_key))):
            return None
    return cand


def _snippet(text: str, start: int, end: int, limit: int = 140) -> str:
    lo = max(0, start - 20)
    hi = min(len(text), end + 50)
    piece = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if len(piece) > limit:
        piece = piece[: limit - 1].rstrip() + "…"
    return piece


def analyze_company_identity(
    company: str | None,
    description: str | None,
    title: str | None = None,
) -> CompanyIdentity:
    del title  # Reserved; description and publisher are cleaner signals than titles.
    pub_intermediary = is_intermediary_company(company)
    if company and "/" in company and re.search(r"\b(?:marca|cliente)\b", normalize_text(company)):
        pub_intermediary = True

    text = re.sub(r"[*_`]+", "", description or "")
    head = text[:1200]
    desc_intermediary = False
    intermediary_evidence: str | None = None

    for match in _INTERMEDIARY_DESC_RE.finditer(head):
        prefix = head[max(0, match.start() - 40) : match.start()]
        if _B2B_CUSTOMER_PREFIX_RE.search(prefix):
            continue
        desc_intermediary = True
        intermediary_evidence = _snippet(head, match.start(), match.end())
        break

    is_intermediary = pub_intermediary or desc_intermediary

    # 1. Try explicit named client after "para nuestro cliente / por encargo de ..."
    if desc_intermediary:
        for match in _NAMED_CLIENT_RE.finditer(head):
            prefix = head[max(0, match.start() - 40) : match.start()]
            if _B2B_CUSTOMER_PREFIX_RE.search(prefix):
                continue
            cand = _clean_candidate(match.group(2), company)
            if cand and not is_intermediary_company(cand):
                return CompanyIdentity(
                    is_intermediary=True,
                    client_company=cand,
                    client_source="client_mention",
                    evidence=_snippet(head, match.start(), match.end()),
                )

    # 2. If publisher is generic/confidential/missing, check opening "En X / Somos X"
    if is_generic_company(company) and head:
        intro_head = head[:550]
        for match in _SELF_INTRO_RE.finditer(intro_head):
            cand = _clean_candidate(match.group(2), None)
            if cand:
                cand_intermediary = is_intermediary_company(cand)
                return CompanyIdentity(
                    is_intermediary=is_intermediary or cand_intermediary,
                    client_company=cand,
                    client_source="description_intro",
                    evidence=_snippet(intro_head, match.start(), match.end()),
                )

    return CompanyIdentity(
        is_intermediary=is_intermediary,
        client_company=None,
        client_source=None,
        evidence=intermediary_evidence,
    )
