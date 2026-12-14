import logging

from realestate.logging_setup import LOG_FILE, setup_logging


def test_secrets_masked_in_log_file(tmp_path):
    setup_logging(tmp_path, secrets=["sk-SECRET-123", ""])
    logging.getLogger("t").info("token=%s other=%s", "sk-SECRET-123", "ok")
    logging.getLogger("t").error("plain sk-SECRET-123 in msg")
    for h in logging.getLogger().handlers:
        h.flush()
    text = (tmp_path / LOG_FILE).read_text(encoding="utf-8")
    assert "sk-SECRET-123" not in text
    assert "token=*** other=ok" in text
    setup_logging(None)
