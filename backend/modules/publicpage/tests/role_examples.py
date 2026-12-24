"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from account_auth.tests.tests_role_routes import Case

from ..models import PublicPage

WITHOUT_ROLE = {
    "PublicPageView": "visitors, without an account",
    "PublicPhotoView": "visitors, without an account",
    "PublicFurtherPhotoView": "visitors, without an account",
    "PublicContactView": "visitors, without an account",
}


def set_up(world):
    PublicPage.objects.create(entry=world.article)


def cases(world, user):
    page = f"/api/publicpage/entries/{world.article.pk}/"
    hidden = {"show_name": False, "show_photo": False, "allow_contact": False, "note": ""}
    return {
        "PublicPageSettingsView.GET": Case("read", "get", page),
        "PublicPageSettingsView.PUT": Case("edit", "put", page, hidden),
        "PublicPageSettingsView.PUT showing more": Case("publish", "put", page, {**hidden, "show_photo": True}),
        "PublicPageSettingsView.PUT a new page": Case("publish", "put", f"/api/publicpage/entries/{world.area.pk}/", hidden),
        "PublicPageSettingsView.DELETE": Case("edit", "delete", page),
    }
