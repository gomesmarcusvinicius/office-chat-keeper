"""Testes do comando backup (cópia de segurança do arquivo permanente).

Só dados sintéticos, em pastas temporárias.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile

import pytest

from office_chat_keeper import cli
from office_chat_keeper.backup import BackupError, copy_archive_db

from idb_builder import build_sample_storage


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Pasta de dados com uma conversa já arquivada e exportada."""
    monkeypatch.setattr("office_chat_keeper.protect.restrict_to_current_user",
                        lambda path: (True, "teste"))
    root = tmp_path / "webview2"
    build_sample_storage(root / "aaaa_ADAL" / "2" / "0" / "EBWebView" / "Default" / "IndexedDB").write()
    folder = tmp_path / "dados"
    assert cli.main(["--data-dir", str(folder), "--source-root", str(root), "run"]) == 0
    return folder, root


def test_backup_tem_arquivo_e_exportacoes_e_nada_de_snapshot(data, tmp_path, capsys):
    folder, root = data
    dest = tmp_path / "copia" / "backup.zip"
    capsys.readouterr()
    assert cli.main(["--data-dir", str(folder), "--source-root", str(root),
                     "backup", "--to", str(dest)]) == 0
    out = capsys.readouterr().out
    assert "Cópia de segurança gravada" in out and "1 conversa(s)" in out

    with zipfile.ZipFile(dest) as zf:
        names = zf.namelist()
        assert "archive/conversas.sqlite" in names and "manifest-backup.json" in names
        assert any(n.startswith("exports/") and n.endswith("conversa.md") for n in names)
        assert not any(n.startswith(("snapshots/", "pre-restore/", "logs/", "state/"))
                       for n in names)
        # O token do banco de conectores só existe nos snapshots: não pode vazar.
        assert all(b"TOKEN-SUPER-SECRETO" not in zf.read(n) for n in names)
        manifest = json.loads(zf.read("manifest-backup.json"))
        zf.extract("archive/conversas.sqlite", tmp_path / "x")
    con = sqlite3.connect(tmp_path / "x" / "archive" / "conversas.sqlite")
    assert con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 1
    con.close()
    assert manifest["conversations"] == 1 and len(manifest["db_sha256"]) == 64
    assert not list(dest.parent.glob("*.incompleto"))


def test_backup_nunca_sobrescreve(data, tmp_path, capsys):
    folder, root = data
    dest = tmp_path / "backup.zip"
    dest.write_bytes(b"algo que ja existia")
    assert cli.main(["--data-dir", str(folder), "--source-root", str(root),
                     "backup", "--to", str(dest)]) == 2
    assert "já existe" in capsys.readouterr().err
    assert dest.read_bytes() == b"algo que ja existia"


def test_backup_com_pasta_impossivel_da_mensagem_e_nao_traceback(data, tmp_path, capsys):
    folder, root = data
    blocker = tmp_path / "um-arquivo"  # um arquivo no lugar da pasta: mkdir falha
    blocker.write_text("x")
    assert cli.main(["--data-dir", str(folder), "--source-root", str(root),
                     "backup", "--to", str(blocker / "sub" / "b.zip")]) == 2
    assert "não consegui criar a pasta" in capsys.readouterr().err


def test_backup_recusa_destino_na_pasta_do_office(data, capsys):
    folder, root = data
    assert cli.main(["--data-dir", str(folder), "--source-root", str(root),
                     "backup", "--to", str(root / "b.zip")]) == 2
    assert "pasta do Office" in capsys.readouterr().err
    assert not (root / "b.zip").exists()


def test_copia_do_banco_e_conferida(tmp_path):
    src = tmp_path / "a.sqlite"
    con = sqlite3.connect(src)
    con.execute("CREATE TABLE t (x)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    copy_archive_db(src, tmp_path / "b.sqlite")
    con = sqlite3.connect(tmp_path / "b.sqlite")
    assert con.execute("SELECT x FROM t").fetchone()[0] == 1
    con.close()
    with pytest.raises(BackupError):
        (tmp_path / "ruim.sqlite").write_bytes(b"isto nao e um banco")
        copy_archive_db(tmp_path / "ruim.sqlite", tmp_path / "c.sqlite")
