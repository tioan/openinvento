from modules.loans.tests.simultaneous import run_simultaneously
from openinvento.api_errors import ApiException

from ..checking import finish, mark_found
from ..models import Line, Stocktake
from .tests_stocktake import StocktakeTestCase


class SimultaneousTests(StocktakeTestCase):
    def find(self, entry, user):
        return lambda: mark_found(Stocktake.objects.get(pk=self.stocktake), [entry.pk], None, "scan", user)[0][0][1]

    def test_two_people_find_the_same(self):
        self.start(self.shelf)
        for entry in (self.drill, self.lamp):
            with self.subTest(entry.name):
                results, lines = run_simultaneously(
                    self.find(entry, self.anna), self.find(entry, self.ben),
                    afterwards=lambda entry=entry: Line.objects.filter(entry=entry, found_at__isnull=False).count(),
                )
                self.assertEqual((sorted(results), lines), ([False, True], 1))

    def test_somebody_finishes_in_the_same_moment(self):
        self.start(self.shelf)
        results, line = run_simultaneously(
            self.find(self.drill, self.anna),
            lambda: finish(Stocktake.objects.get(pk=self.stocktake), self.ben),
            afterwards=lambda: Line.objects.get(entry=self.drill),
        )
        # Either it was in time or it was refused, but it is never found and missing at once.
        refused = isinstance(results[0], ApiException)
        self.assertEqual((line.found_at is None, line.outcome), (refused, "missing" if refused else "found"))
