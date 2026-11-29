"""Autodiagnóstico (``office-chat-keeper doctor``).

Por que existe
--------------
As falhas mais perigosas de um backup são as silenciosas: a tarefa agendada
que aponta para um Python apagado, a proteção da pasta que alguém desfez, um
registro que não pode ser lido. Nada disso quebra com estrondo; o backup só
para de proteger. Este comando procura esses casos e, para cada problema,
mostra o comando que resolve.

Só lê: não tira snapshot, não grava no arquivo permanente e nunca toca na
pasta do Office.

Níveis: ``ok``; ``aviso`` (merece atenção, mas o backup continua protegendo);
``problema`` (o backup pode não estar protegendo; o comando sai com código 1).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Config, onedrive_root_for

OK, WARN, PROBLEM = "ok", "aviso", "problema"
LAST_RUN_NAME = "last_run.json"
LAST_BACKUP_NAME = "last_backup.json"
BACKUP_MAX_AGE = timedelta(days=30)
MIN_FREE_BYTES = 1 << 30  # 1 GB
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Check:
    level: str
    title: str
    detail: str = ""
    fix: str = ""


def record_event(cfg: Config, name: str, **fields) -> None:
    """Grava em ``state`` quando algo aconteceu (última execução, último backup)."""
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    data = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}
    (cfg.state_dir / name).write_text(json.dumps(data, indent=2), encoding="utf-8")


def _read_event(cfg: Config, name: str) -> dict | None:
    try:
        data = json.loads((cfg.state_dir / name).read_text(encoding="utf-8"))
        data["at"] = datetime.fromisoformat(data["at"])
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _local(when: datetime) -> str:
    return when.astimezone().strftime("%d/%m/%Y %H:%M")


# ------------------------------------------------------------------ verificações
def check_data_dir(cfg: Config) -> list[Check]:
    if not cfg.data_dir.is_dir():
        return [Check(WARN, "Pasta de dados ainda não existe", str(cfg.data_dir),
                      "office-chat-keeper run")]
    checks = [Check(OK, "Pasta de dados", str(cfg.data_dir))]
    root = onedrive_root_for(cfg.data_dir)
    if root is not None:
        checks.append(Check(WARN, "Pasta de dados dentro do OneDrive",
                            f"{root.name}: os snapshots têm tokens e as conversas têm dados de "
                            "trabalho; sincronizá-los pode ferir a política da empresa.",
                            "office-chat-keeper --data-dir <pasta fora do OneDrive> run"))
    free = shutil.disk_usage(cfg.data_dir).free
    if free < MIN_FREE_BYTES:
        checks.append(Check(WARN, "Pouco espaço livre no disco da pasta de dados",
                            f"{free // (1 << 20)} MB livres"))
    return checks


def icacls_lines(path: Path) -> list[str]:
    """Saída do ``icacls`` para a pasta (as linhas de permissão)."""
    root = os.environ.get("SystemRoot", r"C:\Windows")
    proc = subprocess.run([str(Path(root) / "System32" / "icacls.exe"), str(path)],
                          capture_output=True, creationflags=_NO_WINDOW)
    lines = proc.stdout.decode("oem", errors="replace").splitlines()
    # As permissões vêm até a primeira linha em branco; depois, o resumo.
    out = []
    for line in lines:
        if not line.strip():
            break
        out.append(line)
    return out


def check_acl(cfg: Config) -> list[Check]:
    if os.name != "nt" or not cfg.data_dir.is_dir():
        return []
    entries = [line for line in icacls_lines(cfg.data_dir) if ":(" in line]
    if not entries:
        return [Check(WARN, "Não consegui ler a permissão da pasta de dados")]
    inherited = sum(1 for line in entries if "(I)" in line)
    fix = (f'apague "{cfg.state_dir / "acl.json"}" e rode office-chat-keeper run '
           "(a proteção é aplicada de novo)")
    if inherited:
        return [Check(PROBLEM, "A pasta de dados voltou a herdar permissões",
                      f"{inherited} permissão(ões) herdada(s): outras contas podem ler os "
                      "snapshots, que têm tokens.", fix)]
    if len(entries) > 1:
        return [Check(WARN, "A pasta de dados tem mais de uma conta com acesso",
                      f"{len(entries)} entradas de permissão (esperada: só a sua).", fix)]
    return [Check(OK, "Permissão da pasta restrita ao seu usuário")]


def check_task(cfg: Config) -> list[Check]:
    from .scheduler import query_task, task_command

    if os.name != "nt":
        return []
    info = query_task(cfg)
    if info is None:
        return [Check(WARN, "Backup automático desligado",
                      "Sem a tarefa agendada, o backup só acontece quando você roda 'run'.",
                      "office-chat-keeper install-task")]
    checks = []
    command = task_command(cfg, info.task_name)
    if command and not Path(command).is_file():
        checks.append(Check(PROBLEM, "A tarefa agendada aponta para um Python que não existe mais",
                            command, "office-chat-keeper install-task"))
    else:
        checks.append(Check(OK, "Tarefa agendada", f"{info.task_name} ({info.status})"))
    if info.last_result not in ("0", "267009", "267011"):
        checks.append(Check(WARN, "A última execução agendada não terminou bem",
                            f"resultado: {info.result_hint}", f"veja o log em {cfg.logs_dir}"))
    last = _read_event(cfg, LAST_RUN_NAME)
    interval = info.interval_minutes or 15
    if last and datetime.now(timezone.utc) - last["at"] > timedelta(minutes=interval * 3 + 5):
        checks.append(Check(WARN, "O backup não roda há mais tempo que o esperado",
                            f"última execução: {_local(last['at'])}",
                            "office-chat-keeper run (e confira a tarefa no Agendador)"))
    return checks


def check_sources(cfg: Config) -> list[Check]:
    from .discovery import discover_sources

    sources = discover_sources(cfg.source_root, exclude=(cfg.snapshots_dir,))
    if not sources:
        return [Check(WARN, "Nenhuma fonte do Claude encontrada no Office",
                      "Normal se o suplemento ainda não foi aberto nesta conta.")]
    return [Check(OK, f"Fontes do Claude no Office: {len(sources)}")]


def check_archive(cfg: Config) -> list[Check]:
    if not cfg.archive_path.is_file():
        return [Check(WARN, "O arquivo permanente ainda não existe", fix="office-chat-keeper run")]
    con = sqlite3.connect(f"{cfg.archive_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        result = con.execute("PRAGMA quick_check").fetchone()[0]
        alerts = con.execute("SELECT COUNT(*) FROM alerts WHERE resolved_at IS NULL "
                             "AND acknowledged_at IS NULL").fetchone()[0]
    finally:
        con.close()
    checks = []
    if result != "ok":
        checks.append(Check(PROBLEM, "O arquivo permanente não passou na conferência de integridade",
                            str(result)[:200],
                            "pare o backup automático e restaure a última cópia feita com 'backup'"))
    else:
        checks.append(Check(OK, "Arquivo permanente íntegro"))
    if alerts:
        checks.append(Check(WARN, f"Alertas de possível perda em aberto: {alerts}",
                            fix="office-chat-keeper alerts"))
    last = _read_event(cfg, LAST_BACKUP_NAME)
    if last is None or datetime.now(timezone.utc) - last["at"] > BACKUP_MAX_AGE:
        when = f"último: {_local(last['at'])}" if last else "nenhuma feita por esta ferramenta"
        checks.append(Check(WARN, "Sem cópia de segurança recente do arquivo permanente", when,
                            r"office-chat-keeper backup --to D:\copias\office-chat-keeper.zip"))
    return checks


def check_latest_snapshots(cfg: Config) -> list[Check]:
    """Lê o snapshot mais novo de cada fonte, como o backup leria."""
    from .reader import SnapshotReader
    from .snapshot import list_snapshots

    if not cfg.snapshots_dir.is_dir():
        return []
    checks = []
    for folder in sorted(p for p in cfg.snapshots_dir.iterdir() if p.is_dir()):
        snaps = list_snapshots(folder)
        if not snaps:
            continue
        latest = snaps[-1]
        try:
            with SnapshotReader.from_snapshot(latest.path) as reader:
                list(reader.records("claude-chat-history", "chats"))
                errors = len(reader.errors)
        except Exception as exc:
            checks.append(Check(PROBLEM, f"Não consegui ler o snapshot mais novo de {folder.name}",
                                f"{latest.path.name}: {type(exc).__name__}"))
            continue
        if errors:
            checks.append(Check(PROBLEM, f"Registros ilegíveis no snapshot mais novo de {folder.name}",
                                f"{latest.path.name}: {errors} registro(s). A cópia bruta está "
                                "guardada; o arquivo pode estar sem as mensagens mais novas.",
                                "atualize a ferramenta e rode office-chat-keeper reprocess"))
        else:
            checks.append(Check(OK, f"Snapshot mais novo de {folder.name} lido por inteiro",
                                latest.path.name))
    return checks


CHECKS = (check_data_dir, check_acl, check_task, check_sources, check_archive,
          check_latest_snapshots)


def run_checks(cfg: Config) -> list[Check]:
    results: list[Check] = []
    for check in CHECKS:
        try:
            results += check(cfg)
        except Exception as exc:  # uma verificação quebrada não esconde as outras
            results.append(Check(WARN, f"Não consegui verificar ({check.__name__})",
                                 type(exc).__name__))
    return results
