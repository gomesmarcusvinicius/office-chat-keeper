"""Cópia de segurança do arquivo permanente e das exportações.

Por que existe
--------------
O arquivo permanente (``archive\\conversas.sqlite``) é a memória de longo
prazo: a retenção apaga snapshots antigos, mas o arquivo guarda tudo. Ele
precisa de uma cópia em outro lugar (outro disco, um pendrive), e essa cópia
precisa ser coerente.

Conceito: cópia "online" do SQLite
----------------------------------
Copiar o arquivo ``.sqlite`` com o Explorer enquanto o backup automático grava
nele pode pegar um banco pela metade. O SQLite tem uma API de backup que copia
o banco página por página de forma consistente, mesmo com outro processo
usando o arquivo. É ela que usamos (``sqlite3.Connection.backup``).

O que entra e o que NÃO entra
-----------------------------
* entra: o arquivo permanente (conversas, versões, imagens e anexos), as
  exportações (Markdown/JSON) e os relatórios;
* NÃO entra: os snapshots brutos e as cópias ``pre-restore``, porque contêm
  tokens de conectores; nem logs, estado interno ou pacotes de restauração.

O resultado é um .zip. Ele contém o conteúdo das conversas (dados de
trabalho): guarde-o como guardaria a própria pasta de dados.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import Config

INCLUDED_DIRS = ("exports", "reports")  # além do arquivo permanente
DB_NAME_IN_ZIP = "archive/conversas.sqlite"
MANIFEST_NAME = "manifest-backup.json"


class BackupError(Exception):
    pass


@dataclass
class BackupResult:
    path: Path
    size: int
    files: int
    conversations: int
    messages: int
    db_sha256: str


def copy_archive_db(src: Path, dst: Path) -> None:
    """Cópia consistente do SQLite pela API de backup, conferida no fim."""
    # as_uri(): caminho com espaço, acento, '#' ou '?' vira uma URI válida.
    source = sqlite3.connect(f"{Path(src).resolve().as_uri()}?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    try:
        source.backup(target)
        check = target.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        check = f"{type(exc).__name__}: {exc}"
    finally:
        target.close()
        source.close()
    if check != "ok":
        dst.unlink(missing_ok=True)
        raise BackupError(f"a cópia do arquivo permanente não passou na conferência ({check})")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def create_backup(cfg: Config, dest: Path, *, now: datetime | None = None) -> BackupResult:
    """Grava ``dest`` (.zip). Nunca sobrescreve, nunca grava na pasta do Office."""
    dest = Path(dest).expanduser().resolve()
    if dest.suffix.lower() != ".zip":
        raise BackupError("o destino precisa terminar em .zip")
    if dest.exists():
        raise BackupError(f"{dest} já existe; escolha outro nome (nada é sobrescrito)")
    if dest.is_relative_to(cfg.source_root.resolve()):
        raise BackupError("o destino não pode ficar dentro da pasta do Office")
    if not cfg.archive_path.is_file():
        raise BackupError("ainda não há arquivo permanente; rode 'office-chat-keeper run' antes")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"não consegui criar a pasta {dest.parent} ({exc.strerror or exc}); "
                          "confira se o disco existe e se você pode gravar nele") from exc
    now = now or datetime.now().astimezone()

    with tempfile.TemporaryDirectory(prefix="ock-backup-") as tmp:
        db_copy = Path(tmp) / "conversas.sqlite"
        copy_archive_db(cfg.archive_path, db_copy)
        con = sqlite3.connect(db_copy)
        try:
            conversations = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            messages = con.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        finally:
            con.close()
        db_sha = _sha256(db_copy)

        partial = dest.with_name(dest.name + ".incompleto")
        files = 0
        try:
            with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(db_copy, DB_NAME_IN_ZIP)
                files += 1
                for name in INCLUDED_DIRS:
                    base = cfg.data_dir / name
                    if not base.is_dir():
                        continue
                    for path in sorted(p for p in base.rglob("*") if p.is_file()):
                        zf.write(path, path.relative_to(cfg.data_dir).as_posix())
                        files += 1
                zf.writestr(MANIFEST_NAME, json.dumps({
                    "tool_version": __version__,
                    "created_at": now.isoformat(timespec="seconds"),
                    "conversations": conversations,
                    "messages": messages,
                    "db_sha256": db_sha,
                    "files": files,
                    "contains": [DB_NAME_IN_ZIP, *(f"{n}/" for n in INCLUDED_DIRS)],
                    "excluded": ["snapshots/ (tokens de conectores)", "pre-restore/ (tokens)",
                                 "restore/", "logs/", "state/"],
                }, indent=2, ensure_ascii=False))
            # Renomear é instantâneo: nunca fica um .zip "pela metade" com o nome final.
            os.replace(partial, dest)
        except OSError as exc:  # disco cheio, sem permissão, pendrive removido
            partial.unlink(missing_ok=True)
            raise BackupError(f"não consegui gravar {dest} ({exc.strerror or exc})") from exc
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return BackupResult(dest, dest.stat().st_size, files, conversations, messages, db_sha)
