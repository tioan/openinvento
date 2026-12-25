"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from account_auth.tests.tests_role_routes import Case

WITHOUT_ROLE = {}


def set_up(world):
    pass


def cases(world, user):
    def report(name):
        return Case("read", "get", f"/api/reports/{name}/?inventory={world.inventory.pk}&months=12")

    return {
        "IncompleteEntriesView.GET": report("incomplete"),
        "UnusedEntriesView.GET": report("unused"),
        "DuplicateEntriesView.GET": report("duplicates"),
        "ExpiringEntriesView.GET": report("expiring"),
    }
