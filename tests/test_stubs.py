"""Smoke tests verifying the Day-1 shared module contracts and config schema."""

from pathlib import Path

import yaml

import limits
import metrics
import protocol
import session
import store


def test_shared_contracts_importable() -> None:
    assert protocol.HEADER_SIZE == 4
    assert protocol.MAX_FRAME_SIZE == 64 * 1024
    assert protocol.PAPER_CHUNK_SIZE == 16 * 1024
    assert hasattr(protocol, "FrameDecoder")

    assert hasattr(session.SessionManager, "create")
    assert hasattr(session.SessionManager, "lookup")
    assert hasattr(session.SessionManager, "resume")
    assert hasattr(session.SessionManager, "remaining")

    assert hasattr(store.AnswerStore, "save")
    assert hasattr(store.AnswerStore, "held")
    assert hasattr(store.AnswerStore, "mark_submitted")
    assert hasattr(store.AnswerStore, "set_flush_mode")

    assert hasattr(limits.AdmissionController, "admit_connection")
    assert hasattr(limits.AdmissionController, "admit_request")
    assert hasattr(limits.AdmissionController, "on_login_attempt")
    assert {d.value for d in limits.Decision} == {"ALLOW", "BUSY", "DROP"}

    assert hasattr(metrics.Metrics, "inc")
    assert hasattr(metrics.Metrics, "observe")
    assert hasattr(metrics.Metrics, "gauge")


def test_example_experiment_config_valid() -> None:
    cfg_path = Path("experiments/configs/example.yaml")
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    for key in (
        "server_model",
        "n_clients",
        "arrival_s",
        "seed",
        "flush_mode",
        "nodelay",
        "backlog",
        "sysctls",
        "profile_mix",
    ):
        assert key in data
    assert sum(data["profile_mix"].values()) == 1.0
