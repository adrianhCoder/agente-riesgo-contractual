"""Prompts versionados fuera del código: prompts/<nombre>.md con frontmatter y dos secciones.

Formato del archivo:
    ---
    version: analista.v1
    descripcion: …
    ---
    # SISTEMA
    …texto…
    # USUARIO
    …texto con $variables…

La versión y un hash del contenido quedan en la traza de cada solicitud, así una regresión
en la evaluación se puede atribuir a un cambio de prompt concreto.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml


@dataclass(frozen=True)
class Prompt:
    nombre: str
    version: str
    sha: str
    sistema: str
    usuario: str

    def render(self, **variables: str) -> tuple[str, str]:
        return Template(self.sistema).safe_substitute(variables), Template(self.usuario).safe_substitute(variables)


def cargar_prompt(directorio: Path, nombre: str) -> Prompt:
    ruta = directorio / f"{nombre}.md"
    crudo = ruta.read_text(encoding="utf-8")
    meta: dict = {}
    cuerpo = crudo
    if crudo.startswith("---\n"):
        fin = crudo.find("\n---", 4)
        meta = yaml.safe_load(crudo[4:fin]) or {}
        cuerpo = crudo[fin + 4 :]
    if "# SISTEMA" not in cuerpo or "# USUARIO" not in cuerpo:
        raise ValueError(f"{ruta} debe tener las secciones '# SISTEMA' y '# USUARIO'")
    sistema, usuario = cuerpo.split("# USUARIO", 1)
    sistema = sistema.split("# SISTEMA", 1)[1]
    return Prompt(
        nombre=nombre,
        version=str(meta.get("version", nombre)),
        sha=hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:12],
        sistema=sistema.strip(),
        usuario=usuario.strip(),
    )
