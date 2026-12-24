"""Counts how often the public sales page is looked at, without following anybody.

The database only gets totals per day. To count a visitor once a day, the server keeps a key per visitor in the cache
directory, which backups leave out. The key is made from the address and the browser name of the request with a secret
that is new every day. The job after midnight deletes both, so nobody can connect the totals with an address any more.
"""

import hashlib
import hmac
import os
import secrets
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user
from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from account_auth.roles import get_role
from openinvento.throttling import AnonRateThrottle

from .models import ViewCount
from .public import PublicSalesView, visible_kits, visible_offer

KEEP_DAYS = 365
PERIODS = {"month": 30, "year": KEEP_DAYS}


def _directory():
    return Path(settings.CACHE_DIR) / "sales-visitors"


def _secret(folder):
    """The secret of a day, the same for all processes of the server."""
    path = folder / "secret"
    if not path.exists():
        # Linked when it is complete, so nobody reads half of it. Whoever comes second uses the first one.
        handle, name = tempfile.mkstemp(dir=folder)
        with os.fdopen(handle, "wb") as file:
            file.write(secrets.token_bytes(32))
        try:
            os.link(name, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(name)
    return path.read_bytes()


def _is_new_visitor(day, inventory_id, target, address, browser):
    """Whether this is the first time today, and remember it until midnight."""
    folder = _directory() / day.isoformat()
    seen = folder / str(inventory_id)
    seen.mkdir(mode=0o700, parents=True, exist_ok=True)
    message = "\n".join((str(inventory_id), target, address, browser))
    key = hmac.new(_secret(folder), message.encode(), hashlib.sha256).hexdigest()
    try:
        (seen / key).touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        return False
    return True


def _forget(before=None, inventory_id=None):
    """Delete the keys of earlier days with their secrets, or those of one inventory."""
    folder = _directory()
    if not folder.exists():
        return
    for day in folder.iterdir():
        if inventory_id is not None:
            shutil.rmtree(day / str(inventory_id), ignore_errors=True)
        elif day.is_dir() and day.name < before.isoformat():
            shutil.rmtree(day)


def count_view(request, sales, offer=None, kit_offer=None):
    day = timezone.localdate()
    target = f"offer {offer.public_id}" if offer else f"kit {kit_offer.public_id}" if kit_offer else "page"
    is_new = _is_new_visitor(
        day, sales.inventory_id, target, AnonRateThrottle().get_ident(request) or "", request.headers.get("User-Agent", ""),
    )
    counted, _ = ViewCount.objects.get_or_create(
        inventory_id=sales.inventory_id, day=day, offer=offer, kit_offer=kit_offer,
    )
    # In the database, so views at the same moment all count.
    ViewCount.objects.filter(pk=counted.pk).update(views=F("views") + 1, visitors=F("visitors") + int(is_new))


def view_totals(inventory_id):
    """The numbers of the page, and by article and kit of those that were looked at."""
    today = timezone.localdate()
    sums = {
        f"{period}_{field}": Sum(field, filter=Q(day__gt=today - timedelta(days=days)), default=0)
        for period, days in PERIODS.items() for field in ("views", "visitors")
    }
    found = ViewCount.objects.filter(inventory=inventory_id).values("offer", "kit_offer").annotate(**sums)
    totals = {"page": {period: {"views": 0, "visitors": 0} for period in PERIODS}, "offers": {}, "kits": {}}
    for row in found:
        numbers = {period: {field: row[f"{period}_{field}"] for field in ("views", "visitors")} for period in PERIODS}
        if row["offer"]:
            totals["offers"][str(row["offer"])] = numbers
        elif row["kit_offer"]:
            totals["kits"][str(row["kit_offer"])] = numbers
        else:
            totals["page"] = numbers
    return totals


def delete_views(inventory_id):
    ViewCount.objects.filter(inventory=inventory_id).delete()
    _forget(inventory_id=inventory_id)


def delete_old_views():
    """Runs once a day after midnight, also while the module is disabled."""
    today = timezone.localdate()
    ViewCount.objects.filter(day__lte=today - timedelta(days=KEEP_DAYS)).delete()
    _forget(before=today)


class ViewThrottle(AnonRateThrottle):
    scope = "sales_public_view"
    rate = "60/minute"


class NewViewSerializer(serializers.Serializer):
    # The public id of an article or kit whose photos were opened. Without it, the page was opened.
    offer = serializers.UUIDField(required=False)


class CountView(PublicSalesView):
    """POST counts a view. The answer is always the same, so it tells nobody what exists or who is a member."""

    http_method_names = ("post", "options")
    throttle_classes = (ViewThrottle,)

    def post(self, request, token):
        sales = self.get_sales(token)
        serializer = NewViewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # This view signs nobody in, so ask the session. Members looking at their own page would distort the numbers.
        user = get_user(request)
        if sales.count_views and not (user.is_authenticated and get_role(user, sales.inventory)):
            self.count(request, sales, serializer.validated_data.get("offer"))
        return Response(status=204)

    def count(self, request, sales, public_id):
        if public_id is None:
            return count_view(request, sales)
        if offer := visible_offer(sales.inventory_id, public_id):
            return count_view(request, sales, offer=offer)
        for kit in visible_kits(sales.inventory_id):
            if kit.offer.public_id == public_id:
                return count_view(request, sales, kit_offer=kit.offer)
