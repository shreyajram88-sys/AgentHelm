"""The setup command writes keys into .env and never touches or shows anything else."""

from dotenv import dotenv_values

from app.setup import prepare

EXAMPLE = "AGENTHELM_MOCK_MODE=true\nGROQ_API_KEY=your-groq-api-key\nGROQ_MODEL=your-model\n"


def folder(tmp_path, env=None):
    (tmp_path / ".env.example").write_text(EXAMPLE, encoding="utf-8")
    if env is not None:
        (tmp_path / ".env").write_bytes(env.encode())
    return tmp_path


def test_a_new_copy_is_ready_for_live_after_one_question(tmp_path):
    prepare(folder(tmp_path), ask=lambda _: "gsk_test")
    values = dotenv_values(tmp_path / ".env")
    assert values["GROQ_API_KEY"] == "gsk_test"
    assert values["AGENTHELM_MOCK_MODE"] == "false"
    assert not values["GROQ_MODEL"].startswith("your-")
    assert len(values["AGENTHELM_ACCESS_KEY"]) >= 32


def test_a_new_copy_stays_in_mock_without_a_groq_key(tmp_path):
    prepare(folder(tmp_path), ask=lambda _: "")
    assert dotenv_values(tmp_path / ".env")["AGENTHELM_MOCK_MODE"] == "true"


def test_only_a_missing_access_key_is_added_to_a_finished_env(tmp_path, capsys):
    before = "# mine\r\nGROQ_API_KEY=gsk_mine\r\nGROQ_MODEL=m\r\nAGENTHELM_MOCK_MODE=false"

    def never(_):
        raise AssertionError("nothing needs to be asked")

    prepare(folder(tmp_path, before), ask=never)
    after = (tmp_path / ".env").read_bytes().decode()
    assert after.startswith(before + "\r\n")
    key = dotenv_values(tmp_path / ".env")["AGENTHELM_ACCESS_KEY"]
    shown = capsys.readouterr().out
    assert len(key) >= 32
    assert key not in shown
    assert "gsk_mine" not in shown
    prepare(tmp_path, ask=never)
    assert (tmp_path / ".env").read_bytes().decode() == after


def test_an_empty_access_key_line_is_filled_in(tmp_path):
    env = "AGENTHELM_ACCESS_KEY=\nGROQ_API_KEY=gsk_mine\nGROQ_MODEL=m\nAGENTHELM_MOCK_MODE=false\n"
    prepare(folder(tmp_path, env), ask=None)
    text = (tmp_path / ".env").read_text()
    assert text.count("AGENTHELM_ACCESS_KEY=") == 1
    assert dotenv_values(tmp_path / ".env")["AGENTHELM_ACCESS_KEY"]
