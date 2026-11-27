from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

import pytest

from linguaforge import desktop_app, platform
from linguaforge.config import get_config, save_resource_paths
from linguaforge.desktop_app import _SetupBridge, resources_are_ready
from linguaforge.desktop_runtime import DesktopStartupError, InstanceLock, start_or_reuse_model


def test_instance_lock_rejects_second_process_in_same_session(tmp_path):
    first = InstanceLock(tmp_path)
    with first:
        with pytest.raises(DesktopStartupError, match="already running"):
            with InstanceLock(tmp_path):
                pass


def test_existing_healthy_model_is_reused_without_validating_files(monkeypatch, tmp_path):
    monkeypatch.setattr("linguaforge.desktop_runtime.is_healthy", lambda *_args, **_kwargs: True)
    model = start_or_reuse_model(get_config(installed=False), timeout=0.1)
    assert not model.owned
    model.close()


def test_missing_model_fails_before_starting_process(monkeypatch, tmp_path):
    monkeypatch.setattr("linguaforge.desktop_runtime.is_healthy", lambda *_args, **_kwargs: False)
    monkeypatch.setattr("linguaforge.desktop_runtime._port_is_free", lambda *_args: True)
    config = replace(get_config(installed=False), model_path=tmp_path / "missing.gguf")
    with pytest.raises(DesktopStartupError, match="Arquivo necessário"):
        start_or_reuse_model(config, timeout=0.1)


def test_resources_are_ready_requires_existing_model_and_server(tmp_path):
    config = replace(
        get_config(installed=False),
        model_path=tmp_path / "model.gguf",
        llama_server_path=tmp_path / "llama-server",
        llama_server_is_explicit=True,
    )
    assert not resources_are_ready(config)
    config.model_path.touch()
    assert not resources_are_ready(config)
    config.llama_server_path.touch()
    assert resources_are_ready(config)
    invalid_server = config.llama_server_path.with_name("libllama-server-impl.so")
    config = replace(config, llama_server_path=invalid_server)
    invalid_server.touch()
    assert not resources_are_ready(config)


def test_resources_are_ready_checks_managed_backends(tmp_path, monkeypatch):
    from linguaforge.platform import ModelBackend

    model = tmp_path / "model.gguf"
    model.touch()
    vulkan = tmp_path / "vulkan.exe"
    cpu = tmp_path / "cpu.exe"
    monkeypatch.setattr(
        "linguaforge.platform.model_backends",
        lambda _root: (ModelBackend("vulkan", vulkan, "999"), ModelBackend("cpu", cpu, "0")),
    )
    config = replace(get_config(installed=False), model_path=model)

    assert not resources_are_ready(config)  # nenhum backend presente
    cpu.touch()
    assert resources_are_ready(config)  # CPU basta (Vulkan ausente)
    vulkan.touch()
    assert resources_are_ready(config)  # ambos presentes


def test_first_run_setup_saves_resources_and_starts_without_reopening(tmp_path, monkeypatch):
    model = tmp_path / "model.gguf"
    server = tmp_path / "llama-server"
    runtime = tmp_path / "runtime"
    model.touch()
    server.touch()
    server.chmod(0o755)
    runtime.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    config = get_config(installed=True)
    started = []

    class Window:
        def load_html(self, page):
            self.page = page

    reopened = []
    bridge = _SetupBridge(config, object(), started.append, lambda: reopened.append(True))
    bridge.window = Window()
    result = bridge.save_resources(str(model), str(server), str(runtime))

    assert result == {"ok": True}
    assert bridge.window.page == "<!doctype html><title>LinguaForge</title><body style='font:16px sans-serif;background:#171923;color:#eee;padding:3rem'><h1>LinguaForge</h1><p>Starting the local tutor…</p></body>"
    assert started[0].model_path == model
    assert started[0].llama_server_path == server
    assert bridge.open_setup() == {"ok": True}
    assert reopened == [True]


def test_setup_server_picker_filters_for_the_server_executable(tmp_path):
    selected = tmp_path / "llama-server"

    class Webview:
        class FileDialog:
            OPEN = 10
            FOLDER = 20

    class Window:
        def create_file_dialog(self, dialog_type, **kwargs):
            self.dialog_type = dialog_type
            self.file_types = kwargs["file_types"]
            return (selected,)

    bridge = _SetupBridge(get_config(installed=False), Webview, lambda _: None, lambda: None)
    bridge.window = Window()

    assert bridge.select_server() == str(selected)
    assert bridge.window.dialog_type == Webview.FileDialog.OPEN
    assert bridge.window.file_types == ("All files (*)",)


def test_saved_resources_can_be_reconfigured_after_startup_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    for name in ("LINGUAFORGE_MODEL_PATH", "LINGUAFORGE_LLAMA_SERVER", "LINGUAFORGE_CUDA_RUNTIME_DIR"):
        monkeypatch.delenv(name, raising=False)

    (tmp_path / "index.html").touch()
    model = tmp_path / "model.gguf"
    model.touch()
    server_name = platform.valid_server_names()[0]
    original_server = tmp_path / "original" / server_name
    replacement_server = tmp_path / "replacement" / server_name
    for server in (original_server, replacement_server):
        server.parent.mkdir()
        server.touch()
        server.chmod(0o755)
    config_dir = get_config(installed=True).config_dir
    save_resource_paths(config_dir, model_path=model, llama_server_path=original_server)

    class Window:
        def load_html(self, page):
            self.page = page

        def create_file_dialog(self, *_args, **_kwargs):
            return (replacement_server,)

        def load_url(self, url):
            self.url = url

    windows = []

    def create_window(_title, *, html, js_api, **_kwargs):
        window = Window()
        window.load_html(html)
        window.api = js_api
        windows.append(window)
        return window

    def run_webview(start, **_kwargs):
        (window,) = windows
        start()
        assert "Configure local resources" in window.page
        assert window.api.open_setup() == {"ok": True}
        assert "Initial setup" in window.page
        selected = window.api.select_server()
        assert selected == str(replacement_server)
        assert window.api.save_resources(str(model), selected, "") == {"ok": True}
        assert window.url == "http://127.0.0.1:18765"
        assert windows == [window]

    attempts = []

    def start_model(config, **_kwargs):
        attempts.append(config.llama_server_path)
        if config.llama_server_path == original_server:
            raise DesktopStartupError("O backend original falhou ao iniciar.")

    # Executa a inicialização em série para controlar as duas tentativas do teste.
    class ImmediateThread:
        def __init__(self, *, target, args, daemon):
            self.target = target
            self.args = args

        def start(self):
            self.target(*self.args)

    webview = SimpleNamespace(create_window=create_window, start=run_webview, FileDialog=SimpleNamespace(OPEN=1))
    monkeypatch.setitem(sys.modules, "webview", webview)
    monkeypatch.setattr(sys, "argv", ["linguaforge"])
    monkeypatch.setattr(desktop_app, "get_config", lambda **options: replace(get_config(**options), frontend_dir=tmp_path))
    monkeypatch.setattr(desktop_app, "_serve_api", lambda *_args: (None, None, None))
    monkeypatch.setattr(desktop_app, "start_or_reuse_model", start_model)
    monkeypatch.setattr(desktop_app, "threading", SimpleNamespace(Thread=ImmediateThread))

    desktop_app.main()

    assert attempts == [original_server, replacement_server]
    assert get_config(installed=True).llama_server_path == replacement_server


@pytest.mark.skipif(sys.platform == "win32", reason="Lifecycle do llama-server ainda é POSIX.")
def test_started_model_is_terminated_by_the_session(tmp_path):
    script = tmp_path / "fake-server.py"
    script.write_text(
        """#!/usr/bin/env python3
import argparse
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
Path(__file__).with_name('arguments.txt').write_text(' '.join(sys.argv[1:]))
parser = argparse.ArgumentParser(); parser.add_argument('--port')
arguments, _ = parser.parse_known_args()
port = int(arguments.port)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{\\\"status\\\":\\\"ok\\\"}')
    def log_message(self, *_args): pass
HTTPServer(('127.0.0.1', port), Handler).serve_forever()
"""
    )
    script.chmod(0o755)
    model_path = tmp_path / "model.gguf"
    model_path.touch()
    config = replace(
        get_config(installed=False),
        llama_server_path=Path("/unused"),
        model_path=model_path,
        cuda_runtime_dir=tmp_path / "runtime",
        state_dir=tmp_path / "state",
        llama_server_is_explicit=True,
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = replace(config, llama_server_path=script, llama_server_is_explicit=True)
    managed = start_or_reuse_model(config, port=port, timeout=2)
    assert managed.owned
    assert managed.process is not None and managed.process.poll() is None
    arguments = (tmp_path / "arguments.txt").read_text()
    assert "--ctx-size 4096" in arguments
    assert "--parallel 1" in arguments
    managed.close()
    assert managed.process.poll() is not None
