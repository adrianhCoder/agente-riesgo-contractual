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
# Claves de metadatos de una política, con sinónimos. Se corta donde empieza la siguiente, sin depender del
# separador (| · • ; , -). Con dos puntos cuentan siempre; sin ellos, ver _claves_meta.
_CLAVES_FECHA = (r"vigente\s+desde|vigente\s+a\s+partir\s+del?|fecha\s+de\s+entrada\s+en\s+vigor|entrada\s+en\s+vigor"
                 r"|entra\s+en\s+vigor|en\s+vigor\s+(?:desde|a\s+partir\s+del?)|fecha\s+de\s+(?:inicio\s+de\s+)?vigencia"
                 r"|vigencia|rige\s+(?:desde|a\s+partir\s+del?)")
RE_CLAVE_META = re.compile(
    rf"(?<!\w)(?P<clave>versi[oó]n|{_CLAVES_FECHA}|severidad|nivel\s+de\s+(?:riesgo|severidad)|estado|derogada"
    r"|abrogada|vigente)(?P<dos>\s*:)?",
    re.IGNORECASE)
_SEPARADORES = "|·•;,"
# Ordinales de cláusula: "PRIMERA", "DÉCIMA", "DÉCIMA PRIMERA", "DECIMOTERCERA", "décimo-segundo", "UNDÉCIMA"
_UNIDADES = r"primer[oa]?|segund[oa]|tercer[oa]?|cuart[oa]|quint[oa]|sext[oa]|s[eé]p?tim[oa]|octav[oa]|noven[oa]"
_DECENAS = r"d[eé]cim[oa]|vig[eé]sim[oa]|trig[eé]sim[oa]|cuadrag[eé]sim[oa]"
ORDINAL = rf"(?:und[eé]cim[oa]|duod[eé]cim[oa]|(?:{_DECENAS})(?:[\s-]*(?:{_UNIDADES}))?|{_UNIDADES})"
_VALOR_UNIDAD = {"primer": 1, "segund": 2, "tercer": 3, "cuart": 4, "quint": 5, "sext": 6, "septim": 7, "setim": 7,
                 "octav": 8, "noven": 9}
_VALOR_DECENA = {"decim": 10, "vigesim": 20, "trigesim": 30, "cuadragesim": 40}
# "Cláusula 8. …", "Cláusula 14 bis. …", "CLÁUSULA DÉCIMA PRIMERA.- …", "Cláusula 2.1 Pago…" (subcláusula)
RE_CLAUSULA = re.compile(
    r"^cl[aá]usula\s+(?:(?P<num>\d+(?:\.\d+)*)|(?P<ord>" + ORDINAL + r"|[a-záéíóúñ]+))"
    r"(?:\s+(?P<suf>bis|ter|qu[aá]ter))?"
    # sin puntuación solo con número y título en mayúscula ("Cláusula 2.1 Pago"), no "Cláusula 5 de este…"
    r"(?:\s*[.:)\-—–]+\s*|(?(num)\s+(?=(?-i:[A-ZÁÉÍÓÚÑ]))|(?!)))(?P<resto>.*)$",
    re.IGNORECASE,
)
# contratos numerados sin la palabra "Cláusula": "1. Objeto…", "1.- Objeto…", "1) Objeto…" (no "2.1 …")
RE_CLAUSULA_NUMERO = re.compile(r"^(?P<num>\d{1,3})\s*(?:\.-|[.)]|-)\s+(?P<resto>\S.*)$")
RE_FECHA = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{1,2})[/-](\d{1,2})[/-](\d{4})")
MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
RE_FECHA_TEXTO = re.compile(r"\b(\d{1,2})\s*(?:o|º|°)?\s+de\s+(" + "|".join(MESES) + r")\s+(?:de\s+|del\s+)?(\d{4})\b")
# estado de una política: lo que no está vigente aunque no diga "derogada"
RE_ESTADO_VIGENTE = re.compile(r"^(vigente|activa|activo|en\s+vigor)\b")
RE_ESTADO_DEROGADA = re.compile(r"\b(derog|abrog|sin\s+efecto|cancelad|revocad|sustituid|reemplazad|obsolet)")
RE_ESTADO_NO_VIGENTE = re.compile(r"\b(no\s+vigente|borrador|propuesta|en\s+revision|pendiente|suspendid|inactiv)")
RE_RFC = re.compile(r"\b[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}\b")
# "PRIMERA.- Objeto…" sin la palabra Cláusula
RE_ORDINAL_SOLO = re.compile(r"^(?P<num>" + ORDINAL + r")\s*[.:)][-—–]?\s*(?P<resto>.*)$", re.IGNORECASE)
# la línea de partes: "Partes: …", "PARTES" en su propia línea, "Partes del contrato:", "Las partes:", "Contratantes:"
RE_PARTES = re.compile(r"^(?:las\s+)?(?:partes(?:\s+(?:del\s+contrato|contratantes))?|contratantes|comparecientes)"
                       r"\s*(?::|$)")
# una línea que parece encabezado de cláusula ("CLÁUSULA VIGÉSIMA OCTAVA BIS.-") aunque no se reconozca
RE_PARECE_CLAUSULA = re.compile(r"^cl[aá]usula\s+\S+.{0,40}?[.:)\-—–]", re.IGNORECASE)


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
    texto = str(valor)
    try:
        m = RE_FECHA.search(texto)
        if m:
            if m.group(1):
                return date.fromisoformat(m.group(1))
            return date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
        m = RE_FECHA_TEXTO.search(sin_acentos(texto.lower()))  # "1 de enero de 2027"
        if m:
            return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1)))
    except ValueError:  # 31 de febrero, mes 13…
        return None
    return None


def _estado_politica(texto: str) -> tuple[str, bool]:
    """('vigente' | 'derogada' | 'no_vigente', ¿se reconoció?)."""
    clave = _clave(texto)
    if not clave or RE_ESTADO_VIGENTE.match(clave):
        return "vigente", True
    if RE_ESTADO_DEROGADA.search(clave):
        return "derogada", True
    if RE_ESTADO_NO_VIGENTE.search(clave):
        return "no_vigente", True
    return "vigente", False


def _limpiar_md(linea: str) -> str:
    """Quita marcas de Markdown que esconden la estructura: '## ', '- ', '**', '`'."""
    limpia = re.sub(r"^#{1,6}\s*", "", linea.strip())
    limpia = re.sub(r"^[-*•]\s+", "", limpia)
    return limpia.replace("**", "").replace("__", "").replace("`", "").strip()


def _ordinal(texto: str) -> int | None:
    """'décima primera' → 11, 'DECIMOTERCERA' → 13, 'undécima' → 11, 'quinto' → 5; None si no es un ordinal."""
    t = re.sub(r"[\s-]+", "", sin_acentos(texto.lower()))
    especial = re.fullmatch(r"(undecim|duodecim)[oa]", t)
    if especial:
        return 11 if especial.group(1) == "undecim" else 12
    m = re.fullmatch(r"(?:(decim|vigesim|trigesim|cuadragesim)[oa])?"
                     r"(?:(primer|segund|tercer|cuart|quint|sext|septim|setim|octav|noven)[oa]?)?", t)
    if not m or not (m.group(1) or m.group(2)):
        return None
    return _VALOR_DECENA.get(m.group(1) or "", 0) + _VALOR_UNIDAD.get(m.group(2) or "", 0)


def _tipo_clave(clave: str) -> str:
    k = _clave(clave)
    if k.startswith("version"):
        return "version"
    if k == "severidad" or k.startswith("nivel de"):
        return "severidad"
    if k in {"estado", "derogada", "abrogada", "vigente"}:
        return k
    return "vigente desde"  # cualquier clave de fecha: "entrada en vigor", "vigente a partir del"…


def _empieza_con_fecha(texto: str) -> bool:
    t = re.sub(r"^\s*(?:el|del)\s+", "", sin_acentos(texto.lower())).lstrip()
    return bool(RE_FECHA.match(t) or RE_FECHA_TEXTO.match(t))


def _abre_segmento(linea: str, pos: int, separadores: str = _SEPARADORES) -> bool:
    antes = linea[:pos].rstrip()
    return not antes or antes[-1] in separadores


def _claves_meta(linea: str, estricto: bool = False) -> list[tuple[re.Match[str], str]]:
    """Claves de metadatos de la línea, en orden, con su tipo. Con dos puntos cuentan siempre. Sin ellos solo si
    el valor tiene el tipo esperado ('Versión 1', 'Severidad alta', 'Vigente desde 2027-02-01') o, fuera del
    título, si una clave de fecha abre un segmento ('| vigente a partir de…'). Y la línea tiene que parecer de
    metadatos: varias claves o una al inicio. 'Los incidentes de severidad alta…' es prosa."""
    claves: list[tuple[re.Match[str], str]] = []
    for m in RE_CLAVE_META.finditer(linea):
        tipo = _tipo_clave(m.group("clave"))
        resto = linea[m.end():].lstrip()
        if m.group("dos"):
            claves.append((m, tipo))
        elif ((tipo == "version" and re.match(r"(?:n[uú]m(?:ero)?\.?\s*|no\.\s*)?v?\d+\b", resto, re.IGNORECASE))
              or (tipo == "severidad" and re.match(r"(alt|medi|baj|critic)[oa]\b", sin_acentos(resto.lower())))
              or (tipo == "vigente desde" and (_empieza_con_fecha(resto)
                                               or (not estricto and _abre_segmento(linea, m.start()))))):
            claves.append((m, tipo))
    if claves and not any(m.group("dos") for m, _ in claves) and len(claves) < 2 and claves[0][0].start() > 0:
        return []
    return claves


def _metadatos_linea(linea: str) -> dict[str, str]:
    """'Versión: 2 | Vigente desde: 2025-03-01 · Severidad: alta' → {'version': '2', …}. También sin dos puntos
    ('Versión 2 | Vigente desde 2025-03-01 | Severidad alta') y con sinónimos ('Fecha de entrada en vigor',
    'vigente a partir del 1 de febrero de 2027', 'Nivel de riesgo: alto')."""
    claves = _claves_meta(linea)
    pares: dict[str, str] = {}
    i = 0
    while i < len(claves):
        m, tipo = claves[i]
        j = i + 1
        if tipo in {"estado", "derogada", "abrogada"}:
            # texto libre ("derogada el …, sustituida por la versión 2"): sigue hasta otra clave con dos puntos
            # o una que abra un segmento tras '|', '·', '•' o ';'
            while j < len(claves) and not claves[j][0].group("dos") and not _abre_segmento(
                    linea, claves[j][0].start(), "|·•;"):
                j += 1
        fin = claves[j][0].start() if j < len(claves) else len(linea)
        valor = linea[m.end():fin].strip().strip(_SEPARADORES + "-—–").strip()
        if tipo == "vigente":  # "Vigente: 2027-01-01"; "Vigente: sí" no dice desde cuándo
            v = _clave(valor)
            if v == "no":
                pares.setdefault("estado", "no vigente")
            elif v not in {"si", "yes", ""}:
                pares.setdefault("vigente desde", valor)
        else:
            pares.setdefault(tipo, re.sub(r"^(?:el|del)\s+", "", valor, flags=re.IGNORECASE))
        i = j
    return pares


def _separar_titulo(titulo: str) -> tuple[str, str]:
    """'Seguros Versión: 1 | Vigente desde: 2027-02-01' → ('Seguros', 'Versión: 1 | …'): metadatos en la misma
    línea que el título."""
    claves = _claves_meta(titulo, estricto=True)
    if not claves:
        return titulo, ""
    corte = claves[0][0].start()
    limpio = titulo[:corte].strip().rstrip(_SEPARADORES + "-—–.").strip()
    return (limpio, titulo[corte:]) if limpio else (titulo, titulo)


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
    """'alta', 'Alto', 'MEDIA (revisar)' → alta/media/baja; 'crítica' → alta."""
    m = re.match(r"(alt|medi|baj|critic)[oa]\b", _clave(str(valor or "")))
    return {"alt": "alta", "medi": "media", "baj": "baja", "critic": "alta"}[m.group(1)] if m else None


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
        candidato = linea.strip().lstrip("#").strip()
        # "Contrato C-04 — Servicios…" o "Política POL-08: Seguros": la palabra no es parte del código
        candidato = re.sub(r"^(contrato|pol[ií]tica)\s+(?=[A-Z][A-Z0-9]*-)", "", candidato, flags=re.IGNORECASE)
        m = RE_ENCABEZADO.match(candidato)
        if m:
            vsuf = int(m.group("vsuf")) if m.group("vsuf") else None
            return m.group("codigo"), vsuf, m.group("titulo").strip(), i + 1
        break
    # sin encabezado reconocible: el nombre del archivo hace de código
    stem = Path(nombre_archivo).stem
    m = re.match(r"^(?P<codigo>[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+?)(?:-v(?P<v>\d+))?$", stem)
    if not m:
        raise ErrorDeFormato(
            f"No se encontró encabezado tipo 'CÓDIGO — Título' en {nombre_archivo}. Agrega una primera línea como "
            "'C-04 — Servicios de…' (o 'POL-08 — …'), o nombra el archivo con el código (C-04.md).")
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
        titulo, en_titulo = _separar_titulo(titulo)  # "POL-09 — Seguros Versión: 1 | …" en una sola línea
        datos = _metadatos_linea(en_titulo) if en_titulo else {}
        for linea in lineas[inicio:]:
            if RE_NUMERAL.match(linea) or RE_NUMERAL_SIMPLE.match(linea):
                break
            for clave, valor in _metadatos_linea(linea).items():
                datos.setdefault(clave, valor)
        for clave in ("derogada", "abrogada"):  # "Derogada: 2026-01-15" como clave propia
            if clave in datos and _estado_politica(str(datos.get("estado", "")))[0] == "vigente":
                datos["estado"] = f"{clave} el {datos[clave]}"
        version = _entero(datos.get("version")) or version

    if version is None:
        version = 1
        advertencias.append("Sin versión declarada: se asumió versión 1")

    estado_txt = str(datos.get("estado") or "vigente")
    estado, reconocido = _estado_politica(estado_txt)
    if not reconocido:
        advertencias.append(f"Estado no reconocido ('{estado_txt}'): se consideró vigente")
    metadata: dict[str, Any] = {}
    if estado != "vigente":
        metadata["estado_texto"] = estado_txt
    if estado == "derogada":
        metadata["derogada_el"] = str(_fecha(estado_txt) or "")
        m = re.search(r"sustituida por (.+)$", estado_txt, re.IGNORECASE)
        if m:
            metadata["sustituida_por"] = m.group(1).strip()

    valor_desde = datos.get("vigente desde")
    vigente_desde = _fecha(valor_desde)
    if vigente_desde is None:
        if valor_desde is not None and str(valor_desde).strip():
            # mejor rechazarla que aplicarla "desde siempre": podría ser una política futura
            raise ErrorDeFormato(f"No entendí la fecha 'Vigente desde' de {codigo}: '{valor_desde}'. "
                                 "Escríbela como 2027-01-01, 01/01/2027 o '1 de enero de 2027'.")
        advertencias.append("Sin fecha 'Vigente desde': se considera vigente desde siempre")
    severidad = _severidad(datos.get("severidad"))
    if severidad and _clave(str(datos["severidad"])).split()[0] not in {"alta", "media", "baja"}:
        advertencias.append(f"Severidad '{datos['severidad']}' registrada como '{severidad}'")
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
        raise ErrorDeFormato(f"La política {codigo} no tiene texto después de los metadatos. Si viene todo en un "
                             "renglón, pon el título, los metadatos y cada numeral en su propio renglón.")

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

    cuerpo_contrato = lineas[inicio:]
    secciones, avisos = _secciones_contrato(cuerpo_contrato, [RE_CLAUSULA, RE_ORDINAL_SOLO])
    if not _tiene_clausulas(secciones):
        secciones, avisos = _secciones_contrato(cuerpo_contrato, [RE_CLAUSULA_NUMERO])
        if _tiene_clausulas(secciones):
            avisos.append("Cláusulas numeradas sin la palabra 'Cláusula' ('1.', '2.'…)")
    if not _tiene_clausulas(secciones):
        # sin ninguna numeración: cada párrafo se numera para poder citarlo; "Partes:" conserva su sección
        avisos.append("Sin marcas 'Cláusula N.': se numeraron los párrafos")
        partes_sec: list[tuple[str, str | None, str]] = []
        parrafos: list[str] = []
        etiqueta_sola = False  # "PARTES" en su renglón: el siguiente párrafo es el contenido
        for linea in cuerpo_contrato:
            limpia = linea.strip()
            if not limpia:
                continue
            if not partes_sec and RE_PARTES.match(_clave(limpia)):
                contenido = limpia.split(":", 1)[1].strip() if ":" in limpia else ""
                partes_sec.append(("partes", "Partes", contenido))
                etiqueta_sola = not contenido
            elif etiqueta_sola:
                partes_sec[0] = ("partes", "Partes", limpia)
                etiqueta_sola = False
            else:
                parrafos.append(limpia)
        secciones = partes_sec + [(str(i + 1), None, t) for i, t in enumerate(parrafos)]
    advertencias.extend(avisos)
    if not secciones:
        raise ErrorDeFormato(f"El contrato {codigo} no tiene contenido. Si viene todo en un renglón, pon el título, "
                             "las partes y cada cláusula en su propio renglón.")

    partes = next((t for s, _, t in secciones if s == "partes"), "")
    if not partes:
        advertencias.append("Sin renglón de partes ('Partes: …'): el agente no sabrá el nombre del proveedor y solo "
                            "podrá ubicar este contrato por su código")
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


def _secciones_contrato(lineas: list[str], patrones: list[re.Pattern[str]]
                        ) -> tuple[list[tuple[str, str | None, str]], list[str]]:
    """[(seccion, titulo, texto)] y avisos. 'Partes:' es su propia sección; lo que no abre una
    cláusula continúa la anterior (o el preámbulo, si va antes de la primera)."""
    secciones: list[tuple[str, str | None, str]] = []
    avisos: list[str] = []
    for linea in lineas:
        limpia = linea.strip()
        if not limpia:
            continue
        if RE_PARTES.match(_clave(limpia)) and not any(s == "partes" for s, _, _ in secciones):
            # "Partes: …" o la etiqueta sola ("PARTES"), con el contenido en los renglones siguientes
            secciones.append(("partes", "Partes", limpia.split(":", 1)[1].strip() if ":" in limpia else ""))
            continue
        m = next((x for x in (p.match(limpia) for p in patrones) if x), None)
        if m:
            grupos = m.groupdict()
            num = grupos.get("num") or grupos.get("ord") or ""
            if not num[:1].isdigit():
                n = _ordinal(num)
                if n is None:
                    avisos.append(f"Cláusula con número no reconocido: {num}")
                num = str(n) if n else re.sub(r"\s+", " ", num.lower())
            suf = grupos.get("suf")
            seccion = f"{num} {suf.lower()}" if suf else num
            resto = m.group("resto").strip().lstrip("-—–: ").strip()
            secciones.append((seccion, _titulo_clausula(resto), resto))
            continue
        if RE_PARECE_CLAUSULA.match(limpia):
            avisos.append(f"Renglón con forma de cláusula que no se reconoció y quedó dentro de la anterior: "
                          f"'{limpia[:60]}'")
        if secciones:
            sec, tit, previo = secciones[-1]
            secciones[-1] = (sec, tit, f"{previo} {limpia}".strip())
        else:
            secciones.append(("preambulo", "Preámbulo", limpia))
    return secciones, avisos


def _tiene_clausulas(secciones: list[tuple[str, str | None, str]]) -> bool:
    return any(s[0] not in {"partes", "preambulo"} for s in secciones)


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
