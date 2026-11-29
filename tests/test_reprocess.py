"""Testes do comando reprocess (reler snapshots guardados).

Reproduz, com dados sintéticos, o que aconteceu de verdade: uma versão nova da
conversa ficou ilegível no snapshot, o arquivo ficou com a versão antiga, e
depois a conversa sumiu do Office. Reprocessar precisa recuperar as mensagens
SEM fingir que a conversa voltou a existir no Office.
"""

from __future__ import annotations

import shutil

import pytest

from office_chat_keeper import cli
from office_chat_keeper.archive import Archive
from office_chat_keeper.discovery import BLOB_DIR_NAME

from idb_builder import build_sample_storage, sample_chat

CHAT = "11111111-2222-3333-4444-555555555555"


class Env:
    def __init__(self, tmp_path):
        self.root = tmp_path / "webview2"
        self.idb = self.root / "aaaa_ADAL" / "2" / "0" / "EBWebView" / "Default" / "IndexedDB"
        self.data = tmp_path / "dados"

    def cli(self, *command: str) -> int:
        return cli.main(["--data-dir", str(self.data), "--source-root", str(self.root), *command])

    def rewrite(self, chats):
        if self.idb.exists():
            shutil.rmtree(self.idb)
        db = build_sample_storage(self.idb, chats=chats)
        db.write()
        return db

    def snapshots(self):
        (source,) = [p for p in (self.data / "snapshots").iterdir() if p.is_dir()]
        return sorted(p for p in source.iterdir() if (p / "manifest.json").is_file())

    def archived(self):
        with Archive(self.data / "archive" / "conversas.sqlite") as archive:
            (row,) = archive.summaries()
            return row["active_messages"], row["missing_since"], row["last_snapshot"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("office_chat_keeper.protect.restrict_to_current_user",
                        lambda path: (True, "teste"))
    e = Env(tmp_path)
    # 1) versão 1, lida normalmente
    e.rewrite([sample_chat()])
    assert e.cli("run") == 0
    # 2) versão 2 (uma mensagem a mais), mas o blob dela não chega ao snapshot
    db = e.rewrite([sample_chat(extra_messages=1)])
    saved = {p.relative_to(db.blob_dir): p.read_bytes()
             for p in db.blob_dir.rglob("*") if p.is_file()}
    for rel in saved:
        (db.blob_dir / rel).unlink()
    assert e.cli("run") == 0
    # "Correção na leitura": o snapshot 2 passa a ser legível.
    snap2 = e.snapshots()[-1]
    for rel, data in saved.items():
        target = snap2 / BLOB_DIR_NAME / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    # 3) o Office recria o banco vazio: a conversa some da origem
    e.rewrite([])
    assert e.cli("run") == 0
    e.snap2 = snap2.name
    return e


def test_simulacao_mostra_o_que_entraria_e_nao_grava(env, capsys):
    before = env.archived()
    assert before[0] == 5 and before[1] is not None  # versão 1, fora da origem
    capsys.readouterr()
    assert env.cli("reprocess") == 0
    out = capsys.readouterr().out
    assert "SIMULAÇÃO: 1 mensagem(ns) entrariam" in out
    assert env.archived() == before
    assert not list((env.data / "archive").glob("conversas-antes-de-reprocessar-*"))


def test_execucao_recupera_mensagens_sem_dizer_que_a_conversa_voltou(env, capsys):
    capsys.readouterr()
    assert env.cli("reprocess", "--execute") == 0
    out = capsys.readouterr().out
    assert "Pronto: 1 mensagem(ns) entraram" in out
    messages, missing_since, last_snapshot = env.archived()
    assert messages == 6
    assert missing_since is not None, "um snapshot antigo não prova que a conversa voltou"
    assert last_snapshot == env.snap2  # a cópia bruta mais nova da conversa
    assert list((env.data / "archive").glob("conversas-antes-de-reprocessar-*.sqlite"))
    # A exportação foi refeita com a mensagem recuperada.
    (md,) = (env.data / "exports").rglob("conversa.md")
    assert "Mensagem extra 0" in md.read_text(encoding="utf-8")
    # O alerta de leitura incompleta fecha: o snapshot mais novo foi lido inteiro.
    capsys.readouterr()
    assert env.cli("alerts") == 0
    assert "não puderam ser lidos" not in capsys.readouterr().out


def test_reprocessar_de_novo_nao_muda_nada(env, capsys):
    assert env.cli("reprocess", "--execute") == 0
    after_first = env.archived()
    capsys.readouterr()
    assert env.cli("reprocess") == 0
    assert "SIMULAÇÃO: 0 mensagem(ns) entrariam" in capsys.readouterr().out
    assert env.archived() == after_first


def test_snapshot_especifico_e_snapshot_inexistente(env, capsys):
    (source,) = [p.name for p in (env.data / "snapshots").iterdir() if p.is_dir()]
    capsys.readouterr()
    assert env.cli("reprocess", "--snapshot", f"{source}/{env.snap2}") == 0
    assert "SIMULAÇÃO: 1 mensagem(ns) entrariam" in capsys.readouterr().out
    assert env.cli("reprocess", "--snapshot", f"{source}/nao-existe") == 2
    assert "não encontrado" in capsys.readouterr().err


def test_nao_reprocessa_enquanto_o_backup_automatico_roda(env, capsys):
    from office_chat_keeper.lock import run_lock

    before = env.archived()
    capsys.readouterr()
    with run_lock(env.data / "state"):
        assert env.cli("reprocess", "--execute") == 1
    assert "backup automático está rodando agora" in capsys.readouterr().out
    assert env.archived() == before
