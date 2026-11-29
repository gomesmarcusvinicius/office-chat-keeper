"""Testes do autodiagnóstico (doctor).

O Agendador de Tarefas e o icacls são trocados por dublês: nenhum teste cria
tarefa ou mexe em permissão de verdade. Só dados sintéticos.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

from office_chat_keeper import cli
from office_chat_keeper.scheduler import TaskInfo

from idb_builder import build_sample_storage

ONLY_ME = [r"C:\dados DOMINIO\usuario:(OI)(CI)(F)"]


class Env:
    def __init__(self, tmp_path, monkeypatch):
        self.root = tmp_path / "webview2"
        self.idb = self.root / "aaaa_ADAL" / "2" / "0" / "EBWebView" / "Default" / "IndexedDB"
        self.data = tmp_path / "dados"
        self.tmp = tmp_path
        self.task = TaskInfo("office-chat-keeper-teste", "Pronto", "-", "-", "0", 15)
        self.command = sys.executable
        self.acl = list(ONLY_ME)
        monkeypatch.setattr("office_chat_keeper.scheduler.query_task", lambda cfg, name=None: self.task)
        monkeypatch.setattr("office_chat_keeper.scheduler.task_command",
                            lambda cfg, name=None: self.command)
        monkeypatch.setattr("office_chat_keeper.doctor.icacls_lines", lambda path: self.acl)
        monkeypatch.setattr("office_chat_keeper.protect.restrict_to_current_user",
                            lambda path: (True, "teste"))

    def cli(self, *command: str) -> int:
        return cli.main(["--data-dir", str(self.data), "--source-root", str(self.root), *command])


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    build_sample_storage(e.idb).write()
    assert e.cli("run") == 0
    assert e.cli("backup", "--to", str(tmp_path / "copia.zip")) == 0
    return e


def test_tudo_certo(env, capsys):
    capsys.readouterr()
    assert env.cli("doctor") == 0
    out = capsys.readouterr().out
    assert "0 problema(s)" in out and "Arquivo permanente íntegro" in out
    assert "lido por inteiro" in out
    if os.name == "nt":
        assert "Permissão da pasta restrita ao seu usuário" in out and "Tarefa agendada" in out


@pytest.mark.skipif(os.name != "nt", reason="tarefa agendada e ACL só existem no Windows")
def test_falhas_silenciosas_viram_problema_com_o_comando_que_resolve(env, capsys):
    env.command = str(env.tmp / "venv-apagado" / "Scripts" / "pythonw.exe")
    env.acl = ONLY_ME + [r"           BUILTIN\Usuarios:(I)(OI)(CI)(RX)"]
    capsys.readouterr()
    assert env.cli("doctor") == 1
    out = capsys.readouterr().out
    assert "[PROBLEMA] A tarefa agendada aponta para um Python que não existe mais" in out
    assert "como resolver: office-chat-keeper install-task" in out
    assert "[PROBLEMA] A pasta de dados voltou a herdar permissões" in out


@pytest.mark.skipif(os.name != "nt", reason="tarefa agendada só existe no Windows")
def test_backup_automatico_desligado_ou_parado(env, capsys):
    env.task = None
    capsys.readouterr()
    assert env.cli("doctor") == 0  # aviso, não problema
    out = capsys.readouterr().out
    assert "[AVISO]    Backup automático desligado" in out

    env.task = TaskInfo("office-chat-keeper-teste", "Pronto", "-", "-", "0", 15)
    old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat(timespec="seconds")
    (env.data / "state" / "last_run.json").write_text(json.dumps({"at": old, "ok": True}))
    capsys.readouterr()
    env.cli("doctor")
    assert "O backup não roda há mais tempo que o esperado" in capsys.readouterr().out


def test_snapshot_mais_novo_ilegivel_aponta_o_reprocess(tmp_path, monkeypatch, capsys):
    e = Env(tmp_path, monkeypatch)
    db = build_sample_storage(e.idb)
    db.write()
    for blob in [p for p in db.blob_dir.rglob("*") if p.is_file()]:
        blob.unlink()
    assert e.cli("run") == 0
    capsys.readouterr()
    assert e.cli("doctor") == 1
    out = capsys.readouterr().out
    assert "[PROBLEMA] Registros ilegíveis no snapshot mais novo" in out
    assert "office-chat-keeper reprocess" in out
    assert "Sem cópia de segurança recente" in out  # nunca rodou 'backup' aqui


def test_sem_nada_ainda(tmp_path, monkeypatch, capsys):
    e = Env(tmp_path, monkeypatch)
    e.root.mkdir()
    assert e.cli("doctor") == 0
    out = capsys.readouterr().out
    assert "Pasta de dados ainda não existe" in out and "office-chat-keeper run" in out
    assert not e.data.exists(), "o doctor só lê: não pode criar a pasta de dados"
