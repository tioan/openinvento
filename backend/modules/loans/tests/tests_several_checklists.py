from ..models import Kit, KitItem, Loan, LoanCheck, Reservation
from .simultaneous import run_simultaneously
from .tests_checklists import URL, ChecklistTestCase
from .tests_several import LEND, RETURN, lines


class SeveralChecklistsTestCase(ChecklistTestCase):
    """The kit of KitTestCase has the projector and 4 of the 10 chairs."""

    def setUp(self):
        super().setUp()
        self.settings.return_checklists = True
        self.settings.save()

    def lend_several(self, *items, kits=(), checklist=()):
        return self.client.post(LEND, {
            "items": lines(*items), "kits": [kit.pk for kit in kits], "checklist": list(checklist),
        }, format="json")

    def return_several(self, *loans, checklist=()):
        return self.client.post(RETURN, {"loans": [loan.pk for loan in loans], "checklist": list(checklist)}, format="json")

    def entry_answers(self, checklist, entry, **extra):
        return self.answers(checklist, entry=str(entry.pk), **extra)

    def checks(self, **filters):
        return [(check.loan.entry.name, check.text, check.state) for check in LoanCheck.objects.filter(**filters).order_by("pk")]


class LendWithChecklistsTests(SeveralChecklistsTestCase):
    def setUp(self):
        super().setUp()
        self.manual = self.make_list("Manual", required=("Manual",), entry=self.projector)
        self.wiped = self.make_list("Wiped", entry=self.chairs)

    def test_one_missing_answer_refuses_all(self):
        for checklist in ((), self.entry_answers(self.manual, self.projector, state="open")):
            response = self.lend_several((self.box, 1), (self.projector, 1), checklist=checklist)
            self.assert_error(response, 409, "checklist_incomplete")
            self.assertEqual(response.data["params"], {"item": "Projector", "open": ["Manual"]})
        self.assertEqual(Loan.objects.count(), 0)

    def test_a_kit_in_the_step_does_not_go_around_it(self):
        self.assert_error(self.lend_several((self.box, 1), kits=[self.kit]), 409, "checklist_incomplete")

        response = self.lend_several((self.box, 1), kits=[self.kit], checklist=self.entry_answers(self.manual, self.projector))

        self.assertEqual(response.status_code, 201, response.data)
        self.assertCountEqual(self.checks(), [("Projector", "Manual", "done"), ("Chair", "Wiped", "open")])

    def test_an_article_in_two_lines_is_answered_once(self):
        response = self.lend_several(
            (self.chairs, 2), kits=[self.kit],
            checklist=[*self.entry_answers(self.manual, self.projector), *self.entry_answers(self.wiped, self.chairs)],
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.checks(text="Wiped"), [("Chair", "Wiped", "done")] * 2)

    def test_an_answer_for_something_else_or_an_old_list(self):
        for checklist in (self.entry_answers(self.manual, self.box), self.entry_answers(self.manual, self.projector)):
            self.assert_error(self.lend_several((self.box, 1), checklist=checklist), 409, "checklist_changed")
        problem = self.entry_answers(self.manual, self.projector, state="problem")
        self.assert_error(self.lend_several((self.projector, 1), checklist=problem), 400, "validation_error")

    def test_several_reservations(self):
        reservations = [self.make(entry, 0, 2) for entry in (self.projector, self.box)]
        url = "/api/loans/reservations/lend/"
        body = {"reservations": [reservation.pk for reservation in reservations]}

        self.assert_error(self.client.post(url, body, format="json"), 409, "checklist_incomplete")
        self.assertEqual(Reservation.objects.filter(loan__isnull=False).count(), 0)

        body["checklist"] = self.entry_answers(self.manual, self.projector)
        self.assertEqual(self.client.post(url, body, format="json").status_code, 201)
        self.assertEqual(self.checks(), [("Projector", "Manual", "done")])

    def test_held_pieces_are_named(self):
        loan = Loan.objects.create(entry=self.box, lent_by=self.user, returned_at=self.at(0))
        LoanCheck.objects.create(loan=loan, kind="return", position=0, text="Complete", required=False, state="problem",
                                 blocks_lending=True)

        response = self.lend_several((self.box, 1), (self.chairs, 1))

        self.assert_error(response, 409, "entries_not_available")
        self.assertEqual([item["name"] for item in response.data["params"]["items"]], ["Tent box"])


class ReturnWithChecklistsTests(SeveralChecklistsTestCase):
    def setUp(self):
        super().setUp()
        self.complete = self.make_list("Complete", kind="return", required=("Complete",), blocks=True, entry=self.chairs)
        self.first, self.second = (
            Loan.objects.create(entry=self.chairs, lent_by=self.user, quantity=quantity) for quantity in (2, 3)
        )
        self.tent = Loan.objects.create(entry=self.box, lent_by=self.user)

    def test_each_loan_of_an_article_has_its_own_answers(self):
        answers = [
            *self.answers(self.complete, loan=self.first.pk),
            *self.answers(self.complete, loan=self.second.pk, state="problem", note="One leg broken"),
        ]
        for incomplete in ((), answers[:1]):
            response = self.return_several(self.first, self.second, self.tent, checklist=incomplete)
            self.assert_error(response, 409, "checklist_incomplete")
        self.assertEqual(Loan.objects.filter(returned_at__isnull=False).count(), 0)

        response = self.return_several(self.first, self.second, self.tent, checklist=answers)

        self.assertEqual(response.status_code, 200, response.data)
        states = {row["id"]: [check["state"] for check in row["checks"]] for row in response.data}
        self.assertEqual(states, {self.first.pk: ["done"], self.second.pk: ["problem"], self.tent.pk: []})
        # Only the pieces of the second loan are held.
        self.assert_error(self.lend_several((self.chairs, 8)), 409, "entries_not_available")
        self.assertEqual(self.lend_several((self.chairs, 7)).status_code, 201)

    def test_answers_of_a_loan_that_is_back_are_ignored(self):
        self.first.returned_at = self.at(0)
        self.first.save()
        answers = [answer for loan in (self.first, self.second) for answer in self.answers(self.complete, loan=loan.pk)]

        self.assertEqual(self.return_several(self.first, self.second, checklist=answers).status_code, 200)
        self.assertEqual(LoanCheck.objects.filter(loan=self.first).count(), 0)
        self.assertEqual(LoanCheck.objects.filter(loan=self.second).count(), 1)

    def test_an_answer_for_a_loan_that_is_not_chosen(self):
        answers = self.answers(self.complete, loan=self.first.pk)
        self.assert_error(self.return_several(self.tent, checklist=answers), 409, "checklist_changed")

    def test_two_returns_at_once_store_the_answers_once(self):
        body = {"loans": [self.first.pk], "checklist": self.answers(self.complete, loan=self.first.pk)}
        clients = [self.client_of(self.user) for _ in range(2)]

        responses, count = run_simultaneously(
            *[lambda client=client: client.post(RETURN, body, format="json") for client in clients],
            afterwards=LoanCheck.objects.count,
        )

        self.assertEqual([getattr(response, "status_code", response) for response in responses], [200, 200])
        self.assertEqual(count, 1)


class ApplicableForSeveralTests(SeveralChecklistsTestCase):
    def applicable(self, kind, **params):
        return self.client.get(f"{URL}applicable/", {"kind": kind, **params})

    def test_entries_and_kits(self):
        self.make_list("Wiped", inventory=self.inventory)
        tent = Kit.objects.create(inventory=self.inventory, name="Camping")
        KitItem.objects.create(kit=tent, entry=self.box)

        data = self.applicable("lend", entry=[self.chairs.pk, self.chairs.pk], kit=[self.kit.pk, tent.pk]).data

        self.assertEqual(sorted(row["entry_name"] for row in data), ["Chair", "Projector", "Tent box"])
        self.assertEqual({row["loan"] for row in data}, {None})

    def test_loans(self):
        self.make_list("Complete", kind="return", entry=self.chairs)
        loans = [Loan.objects.create(entry=entry, lent_by=self.user) for entry in (self.chairs, self.chairs, self.box)]

        data = self.applicable("return", loan=[loan.pk for loan in loans]).data
        self.assertEqual([(row["loan"], row["entry_name"]) for row in data], [(loan.pk, "Chair") for loan in loans[:2]])

        self.only_own_returns()
        foreign = Loan.objects.create(entry=self.chairs, lent_by=self.other)
        self.assertEqual(self.applicable("return", loan=[loans[0].pk, foreign.pk]).status_code, 404)
