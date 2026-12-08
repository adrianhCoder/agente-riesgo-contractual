"""Convierte texto de políticas y contratos en documentos y chunks por estructura.

Se corta por numeral (políticas) y por cláusula (contratos), nunca por longitud fija: la
unidad que se cita es la misma que se recupera. Acepta el formato del Anexo tal cual
("POL-01 — Título" + "Versión: 2 | Vigente desde: … | Severidad: alta" + "1.1 …") y también
Markdown con frontmatter YAML. Así la política o el contrato que llegue en la sesión se
pega en un archivo y se ingesta sin tocar código.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from app.esquemas import Chunk, Documento

_GUION = r"[—–-]"
RE_ENCABEZADO = re.compile(
    rf"^(?P<codigo>[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?:-v(?P<vsuf>\d+))?\s*(?:{_GUION}|:)\s*(?P<titulo>.+)$"
)
RE_NUMERAL = re.compile(r"^(?P<num>\d+(?:\.\d+)+)[.)]?\s+(?P<texto>.+)$")
RE_NUMERAL_SIMPLE = re.compile(r"^(?P<num>\d+)[.)]\s+(?P<texto>.+)$")
# claves de metadatos: se corta donde empieza la siguiente, sin depender del separador (| · • ; ,)
RE_CLAVE_META = re.compile(r"(?<!\w)(versi[oó]n|vigente\s+desde|vigencia|severidad|estado|derogada)\s*:", re.IGNORECASE)
RE_CLAUSULA = re.compile(
    r"^cl[aá]usula\s+(?P<num>\d+|[a-záéíóúñ]+)(?:\s+(?P<suf>bis|ter|qu[aá]ter))?\s*[.:)\-—–]\s*(?P<resto>.*)$",
    re.IGNORECASE,
)
RE_FECHA = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{1,2})[/-](\d{1,2})[/-](\d{4})")
RE_RFC = re.compile(r"\b[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}\b")

ORDINALES = {
    "primera": 1, "segunda": 2, "tercera": 3, "cuarta": 4, "quinta": 5, "sexta": 6,
    "septima": 7, "séptima": 7, "octava": 8, "novena": 9, "decima": 10, "décima": 10,
    "undecima": 11, "undécima": 11, "duodecima": 12, "duodécima": 12,
    "decimotercera": 13, "decimocuarta": 14, "decimoquinta": 15, "decimosexta": 16,
    "decimoseptima": 17, "decimoctava": 18, "decimonovena": 19, "vigesima": 20, "vigésima": 20,
}


RE_ORDINAL_SOLO = re.compile(
    r"^(?P<num>" + "|".join(sorted(ORDINALES, key=len, reverse=True)) + r")\s*[.:)][-—–]?\s*(?P<resto>.*)$",
    re.IGNORECASE,
)


class ErrorDeFormato(ValueError):
    """El texto no tiene la estructura mínima para ingestarse."""


# --------------------------------------------------------------------------- utilidades
def normalizar_texto(texto: str) -> str:
    texto = unicodedata.normalize("NFC", texto).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(linea.rstrip() for linea in texto.split("\n")).strip()


def sha256_texto(texto: str) -> str:
    return hashlib.sha256(normalizar_texto(texto).encode("utf-8")).hexdigest()


def sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def _clave(texto: str) -> str:
    return re.sub(r"\s+", " ", sin_acentos(texto).strip().lower())


def _fecha(valor: Any) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    m = RE_FECHA.search(str(valor))
    if not m:
        return None
    if m.group(1):
        return date.fromisoformat(m.group(1))
    return date(int(m.group(4)), int(m.group(3)), int(m.group(2)))


def _limpiar_md(linea: str) -> str:
    """Quita marcas de Markdown que esconden la estructura: '## ', '- ', '**', '`'."""
    limpia = re.sub(r"^#{1,6}\s*", "", linea.strip())
    limpia = re.sub(r"^[-*•]\s+", "", limpia)
    return limpia.replace("**", "").replace("__", "").replace("`", "").strip()


def _metadatos_linea(linea: str) -> dict[str, str]:
    """'Versión: 2 | Vigente desde: 2025-03-01 · Severidad: alta' → {'version': '2', …}."""
    posiciones = [m.start() for m in RE_CLAVE_META.finditer(linea)]
    pares: dict[str, str] = {}
    for i, inicio in enumerate(posiciones):
        trozo = linea[inicio : posiciones[i + 1] if i + 1 < len(posiciones) else len(linea)]
        clave, valor = trozo.split(":", 1)
        pares[_clave(clave)] = valor.strip().strip("|·•;,").strip()
    if not pares:
        m = re.match(r"^versi[oó]n\s+(\d+)\b", linea, re.IGNORECASE)  # "Versión 1 | …" sin dos puntos
        if m:
            pares["version"] = m.group(1)
            pares.update(_metadatos_linea(linea[m.end():]))
    return pares


def _numerales(lineas: list[str], patron: re.Pattern[str]) -> list[tuple[str, str]]:
    """Agrupa cada numeral con sus líneas de continuación."""
    numerales: list[tuple[str, str]] = []
    for linea in lineas:
        m = patron.match(linea)
        if m:
            numerales.append((m.group("num"), m.group("texto").strip()))
        elif numerales:
            num, previo = numerales[-1]
            numerales[-1] = (num, f"{previo} {linea}")
    return numerales


def _entero(valor: Any) -> int | None:
    m = re.search(r"\d+", str(valor or ""))
    return int(m.group()) if m else None


def _severidad(valor: Any) -> str | None:
    v = _clave(str(valor or ""))
    return v if v in {"alta", "media", "baja"} else None


def _frontmatter(texto: str) -> tuple[dict[str, Any] | None, str]:
    if not texto.startswith("---\n"):
        return None, texto
    fin = texto.find("\n---", 4)
    if fin == -1:
        return None, texto
    datos = yaml.safe_load(texto[4:fin]) or {}
    return datos, texto[fin + 4 :].lstrip("\n")


def _encabezado(lineas: list[str], nombre_archivo: str) -> tuple[str, int | None, str, int]:
    """Código, versión por sufijo (-v1), título e índice de la primera línea útil."""
    for i, linea in enumerate(lineas):
        if not linea.strip():
            continue
        m = RE_ENCABEZADO.match(linea.strip().lstrip("#").strip())
        if m:
            vsuf = int(m.group("vsuf")) if m.group("vsuf") else None
            return m.group("codigo"), vsuf, m.group("titulo").strip(), i + 1
        break
    # sin encabezado reconocible: el nombre del archivo hace de código
    stem = Path(nombre_archivo).stem
    m = re.match(r"^(?P<codigo>[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+?)(?:-v(?P<v>\d+))?$", stem)
    if not m:
        raise ErrorDeFormato(f"No se encontró encabezado tipo 'CÓDIGO — Título' en {nombre_archivo}")
    primera = next((linea.strip() for linea in lineas if linea.strip()), stem)
    return m.group("codigo"), _entero(m.group("v")) if m.group("v") else None, primera, 0


# --------------------------------------------------------------------------- políticas
def parsear_politica(texto: str, nombre_archivo: str = "") -> tuple[Documento, list[Chunk]]:
    texto = normalizar_texto(texto)
    advertencias: list[str] = []
    meta, cuerpo = _frontmatter(texto)
    lineas = [_limpiar_md(linea) for linea in cuerpo.split("\n")]

    if meta:
        codigo = str(meta.get("id") or meta.get("codigo") or Path(nombre_archivo).stem)
        titulo = str(meta.get("titulo") or codigo)
        version = _entero(meta.get("version"))
        datos = {
            "vigente desde": meta.get("vigente_desde"),
            "severidad": meta.get("severidad"),
            "estado": meta.get("estado", "vigente"),
        }
        inicio = 0
        if meta.get("derogada_el"):
            datos["estado"] = f"derogada el {meta['derogada_el']}"
        if meta.get("sustituida_por"):
            datos["estado"] = f"{datos['estado']}, sustituida por {meta['sustituida_por']}"
    else:
        codigo, version, titulo, inicio = _encabezado(lineas, nombre_archivo)
        datos = {}
        for linea in lineas[inicio:]:
            if RE_NUMERAL.match(linea) or RE_NUMERAL_SIMPLE.match(linea):
                break
            datos.update(_metadatos_linea(linea))
        if "vigente desde" not in datos and "vigencia" in datos:
            datos["vigente desde"] = datos["vigencia"]
        if "derogada" in datos and "derog" not in _clave(str(datos.get("estado", ""))):
            datos["estado"] = f"derogada el {datos['derogada']}"
        version = _entero(datos.get("version")) or version

    if version is None:
        version = 1
        advertencias.append("Sin versión declarada: se asumió versión 1")

    estado_txt = str(datos.get("estado") or "vigente")
    estado = "derogada" if "derog" in _clave(estado_txt) else "vigente"
    metadata: dict[str, Any] = {}
    if estado == "derogada":
        metadata["derogada_el"] = str(_fecha(estado_txt) or "")
        m = re.search(r"sustituida por (.+)$", estado_txt, re.IGNORECASE)
        if m:
            metadata["sustituida_por"] = m.group(1).strip()

    vigente_desde = _fecha(datos.get("vigente desde"))
    if vigente_desde is None:
        advertencias.append("Sin fecha 'Vigente desde': se considera vigente desde siempre")
    severidad = _severidad(datos.get("severidad"))
    if severidad is None and estado == "vigente":
        severidad = "media"
        advertencias.append("Sin severidad válida (alta/media/baja): se asumió 'media'")

    doc_id = f"{codigo}@v{version}"
    cuerpo_politica: list[str] = []
    for linea in lineas[inicio:]:
        if not linea:
            continue
        if not cuerpo_politica and _metadatos_linea(linea):
            continue  # metadatos antes del primer numeral
        cuerpo_politica.append(linea)
    numerales = _numerales(cuerpo_politica, RE_NUMERAL)
    if not numerales:
        numerales = _numerales(cuerpo_politica, RE_NUMERAL_SIMPLE)
        if numerales:
            advertencias.append("Numerales de un solo nivel ('1.'): se citan como '1', '2'…")
    if not numerales and cuerpo_politica:
        numerales = [(str(i + 1), linea) for i, linea in enumerate(cuerpo_politica)]
        advertencias.append("Sin numerales: se numeraron los párrafos para poder citarlos")
    if not numerales:
        raise ErrorDeFormato(f"La política {codigo} no tiene texto después de los metadatos")

    metadata["advertencias"] = advertencias
    doc = Documento(
        doc_id=doc_id, tipo="politica", codigo=codigo, titulo=titulo, version=version,
        vigente_desde=vigente_desde, estado=estado, severidad=severidad, metadata=metadata,
        archivo=nombre_archivo, sha256=sha256_texto(texto),
    )
    chunks = [
        Chunk(chunk_id=f"{doc_id}#{num}", doc_id=doc_id, tipo="politica", codigo=codigo, version=version,
              seccion=num, titulo=titulo, texto=txt, orden=i)
        for i, (num, txt) in enumerate(_sin_duplicados(numerales, advertencias))
    ]
    return doc, chunks


# --------------------------------------------------------------------------- contratos
def parsear_contrato(texto: str, nombre_archivo: str = "") -> tuple[Documento, list[Chunk]]:
    texto = normalizar_texto(texto)
    advertencias: list[str] = []
    meta, cuerpo = _frontmatter(texto)
    lineas = [_limpiar_md(linea) for linea in cuerpo.split("\n")]
    if meta:
        codigo = str(meta.get("id") or meta.get("codigo") or Path(nombre_archivo).stem)
        titulo, inicio = str(meta.get("titulo") or codigo), 0
    else:
        codigo, _, titulo, inicio = _encabezado(lineas, nombre_archivo)

    secciones: list[tuple[str, str | None, str]] = []  # (seccion, titulo, texto)
    for linea in lineas[inicio:]:
        limpia = linea.strip()
        if not limpia:
            continue
        if _clave(limpia).startswith("partes:"):
            secciones.append(("partes", "Partes", limpia.split(":", 1)[1].strip()))
            continue
        m = RE_CLAUSULA.match(limpia) or RE_ORDINAL_SOLO.match(limpia)
        if m:
            num = m.group("num")
            if not num.isdigit():
                n = ORDINALES.get(num.lower()) or ORDINALES.get(sin_acentos(num.lower()))
                if n is None:
                    advertencias.append(f"Cláusula con número no reconocido: {num}")
                num = str(n) if n else num.lower()
            suf = m.groupdict().get("suf")
            seccion = f"{num} {suf.lower()}" if suf else num
            resto = m.group("resto").strip().lstrip("-—–: ").strip()
            secciones.append((seccion, _titulo_clausula(resto), resto))
        elif secciones:
            sec, tit, previo = secciones[-1]
            secciones[-1] = (sec, tit, f"{previo} {limpia}")
        else:
            secciones.append(("preambulo", "Preámbulo", limpia))

    if not any(s[0] not in {"partes", "preambulo"} for s in secciones):
        # sin marcas "Cláusula N.": se numeran los párrafos para poder citarlos
        advertencias.append("Sin marcas 'Cláusula N.': se numeraron los párrafos")
        parrafos = [p.strip() for p in "\n".join(lineas[inicio:]).split("\n") if p.strip()]
        secciones = [(str(i + 1), None, p) for i, p in enumerate(parrafos)]
    if not secciones:
        raise ErrorDeFormato(f"El contrato {codigo} no tiene contenido")

    partes = next((t for s, _, t in secciones if s == "partes"), "")
    rfcs = sorted(set(RE_RFC.findall(partes or texto)))
    doc = Documento(
        doc_id=codigo, tipo="contrato", codigo=codigo, titulo=titulo,
        metadata={"partes": partes, "rfcs": rfcs, "advertencias": advertencias},
        archivo=nombre_archivo, sha256=sha256_texto(texto),
    )
    unicos = _sin_duplicados([(s, (t, x)) for s, t, x in secciones], advertencias)
    chunks = [
        Chunk(chunk_id=f"{codigo}#{sec}", doc_id=codigo, tipo="contrato", codigo=codigo, seccion=sec,
              titulo=tit, texto=txt, orden=i)
        for i, (sec, (tit, txt)) in enumerate(unicos)
    ]
    return doc, chunks


def _titulo_clausula(resto: str) -> str | None:
    """'Objeto. El Proveedor…' → 'Objeto'. Solo si el primer segmento es corto."""
    primero = resto.split(". ", 1)[0]
    if primero != resto and len(primero.split()) <= 6:
        return primero.strip()
    return None


def _sin_duplicados(pares: list[tuple[str, Any]], advertencias: list[str]) -> list[tuple[str, Any]]:
    vistos: dict[str, int] = {}
    salida = []
    for clave, valor in pares:
        if clave in vistos:
            vistos[clave] += 1
            nueva = f"{clave} ({vistos[clave]})"
            advertencias.append(f"Sección repetida '{clave}': se renombró a '{nueva}'")
            clave = nueva
        else:
            vistos[clave] = 1
        salida.append((clave, valor))
    return salida


# --------------------------------------------------------------------------- entrada única
def parsear_documento(texto: str, nombre_archivo: str, tipo: str | None = None) -> tuple[Documento, list[Chunk]]:
    if tipo is None:
        ruta = Path(nombre_archivo)
        primera = next((_limpiar_md(x) for x in texto.split("\n") if x.strip()), "")
        if "politicas" in ruta.parts or ruta.name.upper().startswith("POL") or primera.upper().startswith("POL"):
            tipo = "politica"
        else:
            tipo = "contrato"
    if tipo == "politica":
        return parsear_politica(texto, nombre_archivo)
    if tipo == "contrato":
        return parsear_contrato(texto, nombre_archivo)
    raise ErrorDeFormato(f"Tipo de documento desconocido: {tipo}")


def texto_para_embedding(chunk: Chunk, doc: Documento) -> str:
    """Texto que se vectoriza: el chunk con su contexto (documento, título, sección)."""
    if chunk.tipo == "politica":
        return f"Política {doc.codigo} v{doc.version} — {doc.titulo}. Numeral {chunk.seccion}: {chunk.texto}"
    etiqueta = "Partes" if chunk.seccion == "partes" else f"Cláusula {chunk.seccion}"
    return f"Contrato {doc.codigo} — {doc.titulo}. {etiqueta}: {chunk.texto}"
