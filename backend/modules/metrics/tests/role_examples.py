"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from account_auth.tests.tests_role_routes import Case

WITHOUT_ROLE = {}


def set_up(world):
    pass


def cases(world, user):
    return {"MetricsView.GET": Case("read", "get", "/api/metrics/", for_everybody=True)}
