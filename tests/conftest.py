import pytest


@pytest.fixture(autouse=True)
def no_settings_of_this_person(tmp_path, monkeypatch):
    """Tests neither read nor change the settings in the home folder of whoever runs them."""
    monkeypatch.setenv("PANELWRIGHT_CONFIG", str(tmp_path / "help.yaml"))
