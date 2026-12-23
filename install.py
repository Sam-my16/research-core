#!/usr/bin/env python3
"""Instala research-core dentro de un proyecto.

Copia el contenido neutro a `<proyecto>/.agent/`, genera `AGENTS.md` y aplica
los adaptadores de las herramientas que uses.

Se copia en vez de usar submodulo o symlink por tres motivos:

  - el proyecto queda autocontenido: el dia que entregues o publiques la tesis,
    las reglas viajan adentro y se leen sin depender de otro repo
  - los symlinks en Windows requieren Developer Mode
  - los submodulos son friccion pura para trabajo individual

`.agent/VERSION` deja registrado desde que commit se copio, para saber cuando
hay que actualizar.

`.agent/MANIFEST.json` guarda el hash de cada archivo copiado. Con eso --update
distingue lo que cambio aca de lo que cambiaste vos, y no pisa lo tuyo sin
avisar: si un archivo cambio en los dos lados, frena antes de tocar nada.

Uso:
    python install.py <proyecto>
    python install.py <proyecto> --tools claude,cursor
    python install.py <proyecto> --update
    python install.py <proyecto> --update --conflicts keep      # dejar los tuyos
    python install.py <proyecto> --update --conflicts replace   # pisarlos
"""

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CORE = Path(__file__).resolve().parent
COPIED = ["rules", "workflows", "templates", "scripts", "hooks"]
MANIFEST = "MANIFEST.json"
BLOCK_START = "<!-- research-core:inicio"
BLOCK_END = "<!-- research-core:fin -->"


for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def log(msg):
    print("  " + msg)


def core_version():
    try:
        out = subprocess.run(
            ["git", "-C", str(CORE), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "desconocido"


def file_hash(path):
    # Los saltos de linea se unifican: git puede cambiarlos en Windows y eso no
    # es una modificacion.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def core_files():
    """{ruta relativa: archivo} de todo lo que se copia a `.agent/`."""
    found = {}
    for name in COPIED:
        for path in sorted((CORE / name).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                found[path.relative_to(CORE).as_posix()] = path
    return found


def read_manifest(agent_dir):
    """{ruta relativa: hash al instalar}. Vacio en instalaciones viejas."""
    path = agent_dir / MANIFEST
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def plan_update(agent_dir, sources, installed):
    """Decide que hacer con cada archivo, sin tocar nada.

    Devuelve (copiar, borrar, propios, conflictos), listas de rutas relativas.
    """
    to_copy, to_delete, own, conflicts = [], [], [], []
    for rel, source in sources.items():
        target = agent_dir / rel
        if not target.exists():
            to_copy.append(rel)
            continue
        local, new, base = file_hash(target), file_hash(source), installed.get(rel)
        if local == new:
            continue
        if local == base:
            to_copy.append(rel)         # solo cambio en research-core
        elif new == base:
            own.append(rel)             # solo cambio en el proyecto
        else:
            conflicts.append(rel)       # en los dos, o no se sabe

    for rel, base in installed.items():
        target = agent_dir / rel
        if rel in sources or not target.exists():
            continue
        # Ya no existe en research-core: se borra solo si nadie lo toco.
        (to_delete if file_hash(target) == base else own).append(rel)
    return to_copy, to_delete, own, conflicts


def copy_content(agent_dir, update, conflicts_mode="stop"):
    if agent_dir.exists() and not update:
        print("ERROR: ya existe {}".format(agent_dir), file=sys.stderr)
        print("       usa --update para actualizarlo", file=sys.stderr)
        return False

    sources = core_files()
    to_copy, to_delete, own, conflicts = plan_update(
        agent_dir, sources, read_manifest(agent_dir))

    if conflicts and conflicts_mode == "stop":
        print("FRENADO: estos archivos de .agent/ son distintos a los de research-core",
              file=sys.stderr)
        print("y pueden tener cambios tuyos. No se modifico nada.", file=sys.stderr)
        for rel in conflicts:
            print("    " + rel, file=sys.stderr)
        print("Comparalos con {} y despues:".format(CORE), file=sys.stderr)
        print("    --conflicts keep      deja los tuyos y actualiza el resto", file=sys.stderr)
        print("    --conflicts replace   los pisa con los de research-core", file=sys.stderr)
        return False
    if conflicts_mode == "replace":
        to_copy += conflicts
    else:
        own += conflicts

    for rel in to_copy:
        target = agent_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sources[rel], target)
    for rel in to_delete:
        (agent_dir / rel).unlink()
    log("{} archivos copiados, {} borrados".format(len(to_copy), len(to_delete)))
    for rel in own:
        log("se conserva tu version: " + rel)

    # Se anota el hash de research-core, no el local: asi un archivo propio
    # sigue figurando como modificado en la proxima actualizacion.
    manifest = {rel: file_hash(source) for rel, source in sources.items()}
    (agent_dir / MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    version = core_version()
    (agent_dir / "VERSION").write_text(
        "research-core {}\ninstalado {}\n".format(
            version, datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ),
        encoding="utf-8",
    )
    log("VERSION: {}".format(version))
    return True


def write_agents_md(project_root, agent_dir):
    """Genera AGENTS.md respetando lo que el usuario haya escrito.

    El bloque delimitado se regenera; todo lo de afuera se conserva.
    """
    template = (CORE / "templates" / "AGENTS.md").read_text(encoding="utf-8")
    rendered = template.replace("{PROJECT_NAME}", project_root.name)
    target = project_root / "AGENTS.md"

    if not target.exists():
        target.write_text(rendered, encoding="utf-8")
        log("AGENTS.md creado")
        return

    existing = target.read_text(encoding="utf-8")
    if BLOCK_START not in existing or BLOCK_END not in existing:
        log("AGENTS.md ya existe y no tiene el bloque de research-core; se deja intacto")
        log("   -> agregale a mano: 'Ver .agent/rules/ y .agent/workflows/'")
        return

    new_block = rendered[rendered.index(BLOCK_START):rendered.index(BLOCK_END) + len(BLOCK_END)]
    head = existing[:existing.index(BLOCK_START)]
    tail = existing[existing.index(BLOCK_END) + len(BLOCK_END):]
    target.write_text(head + new_block + tail, encoding="utf-8")
    log("AGENTS.md: bloque de research-core actualizado, el resto intacto")


def install_hooks(project_root, agent_dir):
    hooks = agent_dir / "hooks"
    if not hooks.is_dir():
        return
    for hook in hooks.iterdir():
        if hook.is_file():
            hook.chmod(0o755)
    try:
        subprocess.run(
            ["git", "-C", str(project_root), "config", "core.hooksPath", ".agent/hooks"],
            check=True, capture_output=True, text=True,
        )
        log("core.hooksPath -> .agent/hooks")
        log("   OJO: esto vive en .git/config y NO se clona.")
        log("   En cada clon nuevo: git config core.hooksPath .agent/hooks")
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        log("aviso: no se pudo configurar core.hooksPath ({})".format(exc))


def load_adapter(name):
    path = CORE / "adapters" / "{}.py".format(name)
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("adapter_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    ap = argparse.ArgumentParser(description="Instalar research-core en un proyecto.")
    ap.add_argument("project", type=Path, help="directorio del proyecto")
    ap.add_argument("--tools", default="claude",
                    help="adaptadores separados por coma (claude,cursor,generic)")
    ap.add_argument("--update", action="store_true",
                    help="actualizar una instalacion existente")
    ap.add_argument("--conflicts", choices=["stop", "keep", "replace"], default="stop",
                    help="que hacer si un archivo cambio en los dos lados (por defecto, frenar)")
    args = ap.parse_args()

    project_root = args.project.resolve()
    if not project_root.is_dir():
        print("ERROR: no existe {}".format(project_root), file=sys.stderr)
        return 2

    agent_dir = project_root / ".agent"
    print("Instalando research-core en {}".format(project_root))
    print()

    if not copy_content(agent_dir, args.update, args.conflicts):
        return 1
    write_agents_md(project_root, agent_dir)
    install_hooks(project_root, agent_dir)

    for name in [t.strip() for t in args.tools.split(",") if t.strip()]:
        adapter = load_adapter(name)
        if adapter is None:
            log("aviso: no existe el adaptador '{}'".format(name))
            continue
        adapter.apply(project_root, agent_dir, log)

    print()
    print("Listo. Proximos pasos:")
    print("  - revisar AGENTS.md y agregar lo especifico del proyecto al final")
    print("  - versionar .agent/ (para que las reglas viajen con el repo)")
    print("  - comprobar el hook: python .agent/scripts/check_frozen.py --list")
    return 0


if __name__ == "__main__":
    sys.exit(main())
