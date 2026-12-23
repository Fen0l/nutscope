import pytest

from nutscope.config import ConfigError, load

FILE = """
[prism_central]
host = "pc.example.com"
username = "viewer"
password = "from-file"
ca_file = "/etc/ca.crt"
"""


def load_one(config_file, environ):
    (pc,) = load(config_file, environ)
    return pc


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "nutscope.toml"
    path.write_text(FILE)
    return str(path)


def test_everything_can_come_from_the_file(config_file):
    pc = load_one(config_file, environ={})

    assert (pc.host, pc.port, pc.username) == ("pc.example.com", 9440, "viewer")
    assert (pc.password, pc.ca_file) == ("from-file", "/etc/ca.crt")


def test_everything_can_come_from_the_environment():
    environ = {
        "NUTSCOPE_HOST": "192.0.2.10",
        "NUTSCOPE_PORT": "443",
        "NUTSCOPE_USERNAME": "viewer",
        "NUTSCOPE_PASSWORD": "from-env",
    }

    pc = load_one(None, environ)

    assert (pc.host, pc.port, pc.username, pc.password) == ("192.0.2.10", 443, "viewer", "from-env")
    assert pc.ca_file is None


def test_the_environment_wins_over_the_file(config_file):
    pc = load_one(config_file, environ={"NUTSCOPE_PASSWORD": "from-env"})

    assert pc.password == "from-env"
    assert pc.host == "pc.example.com"


def test_the_environment_can_name_the_file(config_file):
    assert load_one(None, environ={"NUTSCOPE_CONFIG": config_file}).host == "pc.example.com"


def test_the_password_is_optional_and_never_printed(config_file):
    assert load_one(None, {"NUTSCOPE_HOST": "h", "NUTSCOPE_USERNAME": "u"}).password is None
    assert "from-file" not in repr(load_one(config_file, environ={}))


def test_an_api_key_needs_no_username_and_is_never_printed():
    pc = load_one(None, environ={"NUTSCOPE_HOST": "pc.example.com", "NUTSCOPE_API_KEY": "k3y"})

    assert (pc.api_key, pc.username, pc.password) == ("k3y", None, None)
    assert "k3y" not in repr(pc)


def test_an_api_key_together_with_a_username_is_an_error(config_file):
    with pytest.raises(ConfigError, match="not both"):
        load_one(config_file, environ={"NUTSCOPE_API_KEY": "k3y"})


def test_a_missing_host_or_credential_is_an_error():
    with pytest.raises(ConfigError, match="host is not set"):
        load_one(None, environ={"NUTSCOPE_USERNAME": "viewer"})
    with pytest.raises(ConfigError, match="no credential"):
        load_one(None, environ={"NUTSCOPE_HOST": "pc.example.com"})


def test_a_misspelt_key_is_an_error(tmp_path):
    path = tmp_path / "nutscope.toml"
    path.write_text('[prism_central]\nhost = "pc.example.com"\nuser = "viewer"\n')

    with pytest.raises(ConfigError, match="unknown key.*user"):
        load_one(str(path), environ={})


def test_a_file_that_cannot_be_read_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="cannot read"):
        load_one(str(tmp_path / "absent.toml"), environ={})


def test_a_port_that_is_not_a_number_is_an_error():
    environ = {"NUTSCOPE_HOST": "h", "NUTSCOPE_USERNAME": "u", "NUTSCOPE_PORT": "https"}

    with pytest.raises(ConfigError, match="port is not a number"):
        load_one(None, environ)


def test_the_certificate_is_verified_unless_insecure_is_asked_for(config_file, tmp_path):
    base = {"NUTSCOPE_HOST": "pc.example.com", "NUTSCOPE_API_KEY": "k3y"}
    path = tmp_path / "insecure.toml"
    path.write_text('[prism_central]\nhost = "pc.example.com"\napi_key = "k3y"\ninsecure = true\n')

    assert load_one(config_file, environ={}).insecure is False
    assert load_one(str(path), environ={}).insecure is True
    assert load_one(None, base | {"NUTSCOPE_INSECURE": "true"}).insecure is True
    assert load_one(str(path), {"NUTSCOPE_INSECURE": "false"}).insecure is False
    with pytest.raises(ConfigError, match="insecure must be true or false"):
        load_one(None, base | {"NUTSCOPE_INSECURE": "maybe"})


SEVERAL = """
[[prism_central]]
name = "site-a"
host = "pc-a.example.com"
api_key = "key-a"

[[prism_central]]
host = "pc-b.example.com"
username = "viewer"
password = "secret-b"
"""


def several(tmp_path, text=SEVERAL):
    path = tmp_path / "nutscope.toml"
    path.write_text(text)
    return str(path)


def test_one_prism_central_is_named_after_its_host(config_file):
    assert load_one(config_file, environ={}).name == "pc.example.com"


def test_several_prism_centrals_each_keep_their_own_credential(tmp_path):
    first, second = load(several(tmp_path), environ={})

    assert (first.name, first.host, first.api_key) == ("site-a", "pc-a.example.com", "key-a")
    assert (second.name, second.host, second.password) == (
        "pc-b.example.com",
        "pc-b.example.com",
        "secret-b",
    )
    assert second.api_key is None


def test_environment_is_refused_with_several_prism_centrals(tmp_path):
    with pytest.raises(ConfigError, match="NUTSCOPE_API_KEY cannot be used with several"):
        load(several(tmp_path), environ={"NUTSCOPE_API_KEY": "k3y"})


def test_two_prism_centrals_cannot_share_a_name(tmp_path):
    text = SEVERAL.replace('name = "site-a"', 'name = "pc-b.example.com"')

    with pytest.raises(ConfigError, match="same name"):
        load(several(tmp_path, text), environ={})


def test_each_of_several_prism_centrals_is_checked(tmp_path):
    text = SEVERAL.replace('api_key = "key-a"', "")

    with pytest.raises(ConfigError, match="no credential"):
        load(several(tmp_path, text), environ={})


def test_a_prism_central_can_leave_collectors_out(tmp_path):
    path = tmp_path / "nutscope.toml"
    path.write_text(
        '[[prism_central]]\nhost = "a.example.com"\napi_key = "k"\nskip = ["vms_stats"]\n'
        '[[prism_central]]\nhost = "b.example.com"\napi_key = "k"\n'
    )

    first, second = load(str(path), environ={})

    assert first.skip == ("vms_stats",)
    assert second.skip == ()


def test_skip_must_be_a_list(tmp_path):
    path = tmp_path / "nutscope.toml"
    path.write_text('[prism_central]\nhost = "a.example.com"\napi_key = "k"\nskip = "vms_stats"\n')

    with pytest.raises(ConfigError, match="skip must be a list"):
        load(str(path), environ={})
