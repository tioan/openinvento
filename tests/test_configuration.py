"""Keeps the environment variables of the code, docker-compose.yml, .env.example and deploy/ in step.

A new variable has to be in docker-compose.yml, as a line that is set or commented out, or in NOT_OFFERED below with
the reason why it isn't. The tests use only the standard library, so they run with
`python -m unittest discover -s tests`.
"""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VARIABLE = re.compile(r"[A-Z][A-Z0-9_]+")

# Variables that the code reads and that docker-compose.yml doesn't have, as it is today.
NOT_OFFERED = {
    # Set by the image, the entrypoint or the system.
    "APP_VERSION", "ENTRYPOINT_PID", "ENTRYPOINT_START", "NO_COLOR",
    # Only for development and tests.
    "DEBUG", "OPENINVENTO_MODULES", "CORS_ALLOWED_ORIGINS",
    # Paths that follow from DATA_DIRECTORY or belong to the image.
    "CACHE_DIR", "CJK_FONT_PATH", "DATABASE_PATH",
    # Follows from APP_URL and APP_URLS.
    "ALLOWED_HOSTS",
    # For providers that need something else than the usual. docker-compose.yml has the common settings of OIDC.
    "OIDC_ALLOW_INSECURE_HTTP", "OIDC_AUTHORIZATION_ENDPOINT", "OIDC_CREATE_USERS", "OIDC_EMAIL_CLAIM",
    "OIDC_JWKS_ENDPOINT", "OIDC_LINK_EXISTING_BY_EMAIL", "OIDC_NAME_CLAIM", "OIDC_SCOPES", "OIDC_SIGN_ALGO",
    "OIDC_TIMEOUT", "OIDC_TOKEN_ENDPOINT", "OIDC_TOKEN_USE_BASIC_AUTH", "OIDC_USERINFO_ENDPOINT", "OIDC_USERNAME_CLAIM",
    # Useful for whoever runs an instance, but only the code and in part the documentation mention them.
    "ALLOW_INVENTORY_USER_INVITES", "DRF_ANON_RATE", "DRF_AUTH_RATE", "DRF_USER_RATE", "ENABLE_TASK_SCHEDULER",
    "ENABLE_UPDATE_CHECKER", "GEMINI_API_KEY", "GUNICORN_WORKERS", "LOAN_REMINDER_TIME", "OLLAMA_API_URL",
    "OPENAI_API_KEY",
}
# Read by scripts that people start on their own machine, not by the container.
SCRIPTS = ROOT / "backend" / "scripts"


def read(relative_path):
    return (ROOT / relative_path).read_text(encoding="utf-8")


def python_files():
    for path in sorted((ROOT / "backend").rglob("*.py")):
        parts = path.relative_to(ROOT).parts
        if "tests" not in parts and "migrations" not in parts and ".venv" not in parts and SCRIPTS not in path.parents:
            yield path
    yield ROOT / "docker" / "net_config.py"


def is_environment(node):
    """os.environ, or a parameter of that name."""
    return getattr(node, "attr", getattr(node, "id", None)) == "environ"


def first_name(node):
    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        return node.args[0].value
    return None


def variables_of_python(path):
    """Names given to os.getenv(), os.environ and the helpers around them, whose names contain "env"."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        name = None
        if isinstance(node, ast.Subscript) and is_environment(node.value) and isinstance(node.slice, ast.Constant):
            name = node.slice.value
        elif isinstance(node, ast.Call):
            function = node.func
            called = getattr(function, "attr", getattr(function, "id", ""))
            if (called == "get" and is_environment(getattr(function, "value", None))) or "env" in called.lower():
                name = first_name(node)
        if isinstance(name, str) and VARIABLE.fullmatch(name):
            found.add(name)
    return found


def variables_of_the_code():
    found = set()
    for path in python_files():
        found |= variables_of_python(path)
    # ${NAME:-default} has a default from outside; $NAME and ${NAME} are variables of the script itself.
    found |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+):-", read("docker/entrypoint.sh")))
    return found


def offered(relative_path):
    """Variables of the container in a compose file, also those in lines that are commented out."""
    return set(re.findall(r"^\s*#?\s*([A-Z][A-Z0-9_]+):(?:\s|$)", read(relative_path), re.MULTILINE))


def interpolated(relative_path):
    """Variables that the compose file takes from .env."""
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", read(relative_path)))


class CollectorTests(unittest.TestCase):
    """The other tests are only worth something if the variables are found."""

    def test_every_way_to_read_a_variable_is_found(self):
        code = variables_of_the_code()
        for name, where in {
            "SECRET_KEY": "os.getenv() or os.environ in settings.py", "APP_URLS": "_csv_env() in settings.py",
            "ENABLE_SIGNUP": "_env_flag() in settings.py", "GUNICORN_WORKERS": "entrypoint.sh",
            "CREATE_INIT_ADMIN": "env_flag() in create_initial_admin", "TRUSTED_PROXY_IPS": "entrypoint.sh",
        }.items():
            with self.subTest(name=name, where=where):
                self.assertIn(name, code)


class EnvironmentVariableTests(unittest.TestCase):
    def test_docker_compose_offers_every_variable_of_the_code(self):
        missing = variables_of_the_code() - offered("docker-compose.yml") - NOT_OFFERED
        self.assertEqual(sorted(missing), [], "Add them to docker-compose.yml, or to NOT_OFFERED with the reason.")

    def test_docker_compose_offers_nothing_that_the_code_doesnt_read(self):
        self.assertEqual(sorted(offered("docker-compose.yml") - variables_of_the_code()), [])

    def test_the_list_of_exceptions_is_up_to_date(self):
        self.assertEqual(sorted(NOT_OFFERED - variables_of_the_code()), [], "The code doesn't read them any more.")
        self.assertEqual(sorted(NOT_OFFERED & offered("docker-compose.yml")), [], "docker-compose.yml offers them.")

    def test_every_variable_of_the_example_arrives_somewhere(self):
        example = set(re.findall(r"^#?([A-Z][A-Z0-9_]+)=", read(".env.example"), re.MULTILINE))
        self.assertTrue(example)
        self.assertEqual(sorted(example - interpolated("docker-compose.yml")), [])

    def test_the_example_has_what_docker_compose_needs_to_start(self):
        # Without a default and not commented out.
        needed = set(re.findall(r"^\s*[A-Z][^#\n]*\$\{([A-Z][A-Z0-9_]+)\}", read("docker-compose.yml"), re.MULTILINE))
        self.assertIn("SECRET_KEY", needed)
        example = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", read(".env.example"), re.MULTILINE))
        self.assertEqual(sorted(needed - example), [])

    def test_a_variable_keeps_its_name_on_the_way_into_the_container(self):
        for line in read("docker-compose.yml").splitlines():
            match = re.match(r"\s*#?\s*([A-Z][A-Z0-9_]+):\s*\$\{([A-Z][A-Z0-9_]+)", line)
            if match:
                with self.subTest(line=match[1]):
                    self.assertEqual(match[1], match[2])

    def test_the_other_compose_files_only_have_variables_of_the_code(self):
        for path in ("deploy/casaos/docker-compose.yml", "deploy/umbrel/docker-compose.yml"):
            with self.subTest(path=path):
                # The app proxy of Umbrel has variables of its own.
                own = {"APP_HOST", "APP_PORT", "PROXY_AUTH_ADD"}
                self.assertTrue(offered(path))
                self.assertEqual(sorted(offered(path) - own - variables_of_the_code()), [])


if __name__ == "__main__":
    unittest.main()
