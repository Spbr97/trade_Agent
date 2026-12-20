from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("keyrings.cryptfile")  # Linux-only dependency

from tradedesk.server_keyring import PASSWORD_ENV, EnvPasswordKeyring  # noqa: E402


def _keyring(monkeypatch, tmp_path: Path) -> EnvPasswordKeyring:
    # The constructor unlocks the file at the DEFAULT path (XDG data root) as soon as the
    # password is in the environment, so the path must point into tmp_path before it runs.
    # Setting kr.file_path afterwards let both tests open ~/.local/share/python_keyring/
    # cryptfile_pass.cfg - the server's real INDstocks keyring when run as the service user.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return EnvPasswordKeyring()


def test_round_trips_without_ever_prompting(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(PASSWORD_ENV, "pw-from-systemd")
    monkeypatch.setattr(
        "getpass.getpass", lambda *a, **k: pytest.fail("a timer-started job cannot answer a prompt")
    )
    kr = _keyring(monkeypatch, tmp_path)
    assert Path(kr.file_path).is_relative_to(tmp_path)
    kr.set_password("svc", "key", "secret-value")
    assert kr.get_password("svc", "key") == "secret-value"
    raw = Path(kr.file_path).read_text(encoding="utf-8")
    assert "secret-value" not in raw  # encrypted on disk


def test_wrong_password_cannot_read_the_file(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(PASSWORD_ENV, "right")
    _keyring(monkeypatch, tmp_path).set_password("svc", "key", "secret-value")
    monkeypatch.setenv(PASSWORD_ENV, "wrong")
    # keyrings.cryptfile 1.3.9 fails the AES-GCM tag check ("MAC check failed") before its own
    # "Incorrect Password" check is reached; either way the wrong password reads nothing.
    with pytest.raises(ValueError, match="Incorrect Password|MAC check failed"):
        _keyring(monkeypatch, tmp_path).get_password("svc", "key")
