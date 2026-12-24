from contextlib import contextmanager
from unittest.mock import patch

from rest_framework.test import APIClient

from account_auth.models import UserAPIKey
from inventory.models import ArticleCategory, Inventory, InventoryEntry
from modules.availability import get_availability

from ..availability import locked_entries
from ..checklists import checklist_items
from ..models import Checklist, ChecklistItem, KitLoan, Loan, LoanCheck, LoanSettings
from .tests_kits import KitTestCase

URL = "/api/loans/checklists/"


class ChecklistTestCase(KitTestCase):
    def setUp(self):
        super().setUp()
        self.category = ArticleCategory.objects.create(inventory=self.inventory, name="Machines")
        self.settings = LoanSettings.objects.create(inventory=self.inventory, lending_checklists=True)

    def make_list(self, *texts, kind="lend", required=(), add_general=False, blocks=False, **place):
        checklist = Checklist.objects.create(kind=kind, add_general=add_general, **place)
        ChecklistItem.objects.bulk_create(
            ChecklistItem(checklist=checklist, position=position, text=text, required=text in required, blocks_lending=blocks)
            for position, text in enumerate(texts)
        )
        return checklist

    def answers(self, checklist, state="done", **extra):
        return [{"item": item.pk, "state": state, **extra} for item in checklist.items.all()]

    def lend_entry(self, entry, checklist=None, client=None):
        body = {"entry": str(entry.pk)}
        if checklist is not None:
            body["checklist"] = checklist
        return (client or self.client).post("/api/loans/", body, format="json")

    def texts(self, entry, kind="lend"):
        entry.refresh_from_db()
        return [item.text for item in checklist_items([entry], kind)[entry.pk]]


class WhichChecklistTests(ChecklistTestCase):
    def setUp(self):
        super().setUp()
        self.projector.category = self.category
        self.projector.save()

    def test_the_most_specific_list_applies(self):
        self.make_list("inventory", inventory=self.inventory)
        self.assertEqual(self.texts(self.projector), ["inventory"])
        self.make_list("category", category=self.category)
        self.assertEqual(self.texts(self.projector), ["category"])
        self.make_list("entry", entry=self.projector)
        self.assertEqual(self.texts(self.projector), ["entry"])
        for other in (self.chairs, self.box):
            self.assertEqual(self.texts(other), ["inventory"])

    def test_a_list_can_add_the_more_general_ones(self):
        self.make_list("inventory", inventory=self.inventory)
        category = self.make_list("category", category=self.category)
        self.make_list("entry", entry=self.projector, add_general=True)
        self.assertEqual(self.texts(self.projector), ["category", "entry"])
        category.add_general = True
        category.save()
        self.assertEqual(self.texts(self.projector), ["inventory", "category", "entry"])
        category.delete()
        self.assertEqual(self.texts(self.projector), ["inventory", "entry"])

    def test_an_empty_list_turns_it_off_for_an_entry(self):
        self.make_list("inventory", inventory=self.inventory)
        self.make_list(entry=self.projector)
        self.assertEqual(self.texts(self.projector), [])

    def test_only_with_the_switch(self):
        self.make_list("inventory", inventory=self.inventory)
        LoanSettings.objects.update(lending_checklists=False)
        self.assertEqual(self.texts(self.projector), [])
        LoanSettings.objects.all().delete()
        self.assertEqual(self.texts(self.projector), [])

    def test_a_moved_entry_takes_its_own_list_along(self):
        self.make_list("inventory", inventory=self.inventory)
        self.make_list("entry", entry=self.projector, add_general=True)
        second = Inventory.objects.create(name="Second")
        LoanSettings.objects.create(inventory=second, lending_checklists=True)
        self.make_list("second", inventory=second)
        InventoryEntry.objects.filter(pk=self.projector.pk).update(inventory=second, category=None)
        self.assertEqual(self.texts(self.projector), ["second", "entry"])


class ManageChecklistTests(ChecklistTestCase):
    def payload(self, **extra):
        return {"kind": "lend", "items": [{"text": "Manual", "required": True}, {"text": "Bag"}], **extra}

    def create(self, client=None, **extra):
        return (client or self.client).post(URL, self.payload(**extra), format="json")

    def test_create_list_change_and_delete(self):
        created = self.create(category=self.category.pk)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["category_name"], "Machines")
        self.assertEqual([(item["text"], item["required"]) for item in created.data["items"]], [("Manual", True), ("Bag", False)])

        member = self.client_of(self.other)
        self.assertEqual([row["id"] for row in member.get(URL, {"inventory": str(self.inventory.pk)}).data], [created.data["id"]])
        url = f"{URL}{created.data['id']}/"
        changed = member.patch(url, {"add_general": True, "items": [{"text": "Bag"}, {"text": "Manual"}]}, format="json")
        self.assertEqual([item["text"] for item in changed.data["items"]], ["Bag", "Manual"])
        self.assertTrue(changed.data["add_general"])
        self.assertTrue({item["id"] for item in changed.data["items"]}.isdisjoint(item["id"] for item in created.data["items"]))
        self.assertEqual(member.delete(url).status_code, 204)

    def test_one_list_per_place(self):
        self.assertEqual(self.create(entry=str(self.box.pk)).status_code, 201)
        self.assert_error(self.create(entry=str(self.box.pk)), 409, "checklist_exists")
        self.assertEqual(ChecklistItem.objects.count(), 2)

    def test_exactly_one_place(self):
        self.assert_error(self.create(), 400, "validation_error")
        self.assert_error(self.create(inventory=str(self.inventory.pk), entry=str(self.box.pk)), 400, "validation_error")
        self.assert_error(self.create(entry=str(self.area.pk)), 400, "validation_error")

    def test_the_place_is_fixed(self):
        checklist = self.make_list("Manual", inventory=self.inventory)
        for change in ({"inventory": None}, {"entry": str(self.box.pk)}):
            self.assert_error(self.client.patch(f"{URL}{checklist.pk}/", change, format="json"), 400, "validation_error")

    def test_limits(self):
        for items in ([{"text": "x"}] * 31, [{"text": "x" * 201}], [{"text": " "}]):
            self.assert_error(self.create(entry=str(self.box.pk), items=items), 400, "validation_error")

    def test_only_items_for_returning_block_lending(self):
        items = [{"text": "Works", "blocks_lending": True}]
        self.assert_error(self.create(entry=str(self.box.pk), items=items), 400, "validation_error")
        response = self.create(entry=str(self.box.pk), items=items, kind="return")
        self.assertIs(response.data["items"][0]["blocks_lending"], True)

    def test_changed_items_need_a_text(self):
        """A PATCH also skips the missing fields of nested items, so this isn't refused by the item itself."""
        checklist = self.make_list("Name noted", inventory=self.inventory)
        response = self.client.patch(f"{URL}{checklist.pk}/", {"items": [{"required": True}]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual([item.text for item in checklist.items.all()], ["Name noted"])

    def test_outsiders(self):
        checklist = self.make_list("Manual", category=self.category)
        client = self.client_of(self.outsider)
        self.assertEqual(client.get(URL).data, [])
        for place in ({"inventory": str(self.inventory.pk)}, {"category": self.category.pk}, {"entry": str(self.box.pk)}):
            self.assert_error(self.create(client, **place), 400, "validation_error")
        self.assertEqual(client.patch(f"{URL}{checklist.pk}/", {}, format="json").status_code, 404)
        self.assertEqual(client.delete(f"{URL}{checklist.pk}/").status_code, 404)
        for target in ({"entry": str(self.box.pk)}, {"kit": self.kit.pk}):
            self.assertEqual(client.get(f"{URL}applicable/", {"kind": "lend", **target}).status_code, 404)
        self.assertEqual(APIClient().get(URL).status_code, 401)

    def test_applicable(self):
        self.make_list("Lamp works", entry=self.projector)
        for target in ({"entry": str(self.projector.pk)}, {"kit": self.kit.pk}):
            data = self.client.get(f"{URL}applicable/", {"kind": "lend", **target}).data
            self.assertEqual([(row["entry_name"], [item["text"] for item in row["items"]]) for row in data],
                             [("Projector", ["Lamp works"])])
        self.assertEqual(self.client.get(f"{URL}applicable/", {"kind": "lend", "entry": str(self.box.pk)}).data, [])
        for params in ({"kind": "lend"}, {"kind": "x", "kit": 1}, {"kind": "lend", "kit": 1, "loan": 1}):
            self.assert_error(self.client.get(f"{URL}applicable/", params), 400, "validation_error")

    def test_the_switch(self):
        url = f"/api/loans/settings/{self.inventory.pk}/"
        self.assertEqual(self.client.patch(url, {"lending_checklists": False}, format="json").data,
                         {**self.client.get(url).data, "lending_checklists": False})


class LendWithChecklistTests(ChecklistTestCase):
    def setUp(self):
        super().setUp()
        self.checklist = self.make_list("Introduction", "Manual", required=("Introduction",), entry=self.projector)

    def stored(self):
        return list(LoanCheck.objects.values_list("text", "required", "state", "note"))

    def test_answers_are_stored_with_the_loan(self):
        first, _ = self.checklist.items.all()
        response = self.lend_entry(self.projector, [{"item": first.pk, "state": "done", "note": "by Otto"}])
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.stored(), [("Introduction", True, "done", "by Otto"), ("Manual", False, "open", "")])
        self.assertEqual([check["text"] for check in response.data["checks"]], ["Introduction", "Manual"])
        self.assertEqual(LoanCheck.objects.first().recorded_by, self.user)

    def test_open_required_items_refuse_the_loan(self):
        for answers in (None, [], self.answers(self.checklist, state="open")):
            response = self.lend_entry(self.projector, answers)
            self.assert_error(response, 409, "checklist_incomplete")
            self.assertEqual(response.data["params"], {"item": "Projector", "open": ["Introduction"]})
        self.assertFalse(Loan.objects.exists())

    def test_clients_without_answers_can_lend_if_nothing_is_required(self):
        ChecklistItem.objects.update(required=False)
        self.assertEqual(self.lend_entry(self.projector).status_code, 201)
        self.assertEqual({state for _, _, state, _ in self.stored()}, {"open"})

    def test_an_outdated_list_is_refused(self):
        answers = self.answers(self.checklist)
        self.client.patch(f"{URL}{self.checklist.pk}/", {"items": [{"text": "New"}]}, format="json")
        self.assert_error(self.lend_entry(self.projector, answers), 409, "checklist_changed")
        self.assertFalse(Loan.objects.exists())

    def test_invalid_answers(self):
        item = self.checklist.items.first().pk
        for answers in ("x", [{"item": item}], [{"item": item, "state": "maybe"}], [{"item": item, "state": "done", "note": "x" * 501}]):
            self.assert_error(self.lend_entry(self.projector, answers), 400, "validation_error")

    def test_later_changes_keep_the_answers(self):
        self.lend_entry(self.projector, self.answers(self.checklist))
        before = self.stored()
        self.client.delete(f"{URL}{self.checklist.pk}/")
        LoanSettings.objects.update(lending_checklists=False)
        self.assertEqual(self.stored(), before)
        self.assertEqual(len(self.client.get("/api/loans/").data[0]["checks"]), 2)

    def test_switched_off_nothing_changes(self):
        LoanSettings.objects.update(lending_checklists=False)
        response = self.lend_entry(self.projector)
        self.assertEqual((response.status_code, response.data["checks"]), (201, []))

    def test_a_reservation_asks_when_it_is_lent_out(self):
        self.assertEqual(self.reserve(self.projector, 0, 2).status_code, 201)
        url = f"/api/loans/reservations/{self.client.get('/api/loans/reservations/').data[0]['id']}/lend/"
        self.assert_error(self.client.post(url), 409, "checklist_incomplete")
        self.assertEqual(len(self.client.get("/api/loans/reservations/").data), 1)
        response = self.client.post(url, {"checklist": self.answers(self.checklist)}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["checks"]), 2)

    def test_the_entry_of_a_loan_is_fixed(self):
        loan = self.lend_entry(self.projector, self.answers(self.checklist)).data["id"]
        plain = self.lend_entry(self.chairs).data["id"]
        for pk, entry in ((loan, self.box), (plain, self.projector)):
            response = self.client.patch(f"/api/loans/{pk}/", {"entry": str(entry.pk)}, format="json")
            self.assert_error(response, 409, "loan_entry_fixed")
        self.assertEqual(self.client.patch(f"/api/loans/{loan}/", {"notes": "x"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(f"/api/loans/{plain}/", {"entry": str(self.box.pk)}, format="json").status_code, 200)

    def test_with_an_api_key(self):
        _, key = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
        self.assert_error(self.lend_entry(self.projector, client=client), 409, "checklist_incomplete")
        self.assertEqual(self.lend_entry(self.projector, self.answers(self.checklist), client).status_code, 201)

    def test_a_kit_asks_for_every_item(self):
        chairs = self.make_list("Counted", required=("Counted",), entry=self.chairs)
        projector = self.answers(self.checklist, entry=str(self.projector.pk))
        response = self.lend_kit(checklist=projector)
        self.assert_error(response, 409, "checklist_incomplete")
        self.assertEqual(response.data["params"]["item"], "Chair")
        # An item of another entry's list is not an answer.
        self.assert_error(self.lend_kit(checklist=self.answers(chairs, entry=str(self.projector.pk))), 409, "checklist_changed")
        self.assert_error(self.lend_kit(checklist=self.answers(chairs, entry=str(self.box.pk))), 409, "checklist_changed")
        self.assertFalse(Loan.objects.exists() or KitLoan.objects.exists())
        response = self.lend_kit(checklist=projector + self.answers(chairs, entry=str(self.chairs.pk)))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual({loan["entry_name"]: len(loan["checks"]) for loan in response.data}, {"Chair": 1, "Projector": 2})


class ReturnWithChecklistTests(ChecklistTestCase):
    def setUp(self):
        super().setUp()
        LoanSettings.objects.update(lending_checklists=False, return_checklists=True)
        self.checklist = self.make_list("Works", "Clean", kind="return", required=("Works",), entry=self.projector)
        self.loan = self.lend(self.projector)

    def give_back(self, checklist=None, loan=None, client=None):
        body = {} if checklist is None else {"checklist": checklist}
        return (client or self.client).post(f"/api/loans/{(loan or self.loan).pk}/return/", body, format="json")

    def test_both_kinds_are_independent(self):
        self.make_list("Manual", entry=self.projector)
        self.assertEqual((self.texts(self.projector, "lend"), self.texts(self.projector, "return")), ([], ["Works", "Clean"]))
        LoanSettings.objects.update(lending_checklists=True, return_checklists=False)
        self.assertEqual((self.texts(self.projector, "lend"), self.texts(self.projector, "return")), (["Manual"], []))

    def test_answers_are_stored(self):
        works, clean = self.checklist.items.all()
        response = self.give_back([{"item": works.pk, "state": "problem", "note": "Lamp is dark"}, {"item": clean.pk, "state": "done"}])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNotNone(response.data["returned_at"])
        self.assertEqual([(check["kind"], check["text"], check["state"], check["note"]) for check in response.data["checks"]],
                         [("return", "Works", "problem", "Lamp is dark"), ("return", "Clean", "done", "")])

    def test_open_required_items_refuse_the_return(self):
        self.assert_error(self.give_back(), 409, "checklist_incomplete")
        self.loan.refresh_from_db()
        self.assertIsNone(self.loan.returned_at)
        self.assertFalse(LoanCheck.objects.exists())

    def test_clients_without_answers_can_return_if_nothing_is_required(self):
        ChecklistItem.objects.update(required=False)
        self.assertEqual(self.client.post(f"/api/loans/{self.loan.pk}/return/").status_code, 200)
        self.assertEqual(LoanCheck.objects.filter(state="open").count(), 2)

    def test_returning_twice_changes_nothing(self):
        first = self.give_back(self.answers(self.checklist)).data
        self.checklist.delete()
        second = self.give_back([{"item": 1, "state": "problem"}])
        self.assertEqual((second.status_code, second.data), (200, first))

    def test_no_problems_when_lending(self):
        LoanSettings.objects.update(lending_checklists=True)
        checklist = self.make_list("Manual", entry=self.chairs)
        self.assert_error(self.lend_entry(self.chairs, self.answers(checklist, "problem")), 400, "validation_error")

    def test_a_member_returns_for_someone_who_left(self):
        self.inventory.users.remove(self.user)
        response = self.give_back(self.answers(self.checklist, note="fine"), client=self.client_of(self.other))
        self.assertEqual((response.status_code, response.data["checks"]), (200, []))
        self.assertEqual(LoanCheck.objects.first().recorded_by, self.other)

    def test_a_kit_is_returned_as_a_whole_or_not_at_all(self):
        self.only_own_returns()
        self.loan.delete()
        loans = {loan["entry_name"]: loan for loan in self.lend_kit().data}
        kit_loan = loans["Projector"]["kit_loan"]
        applicable = self.client.get(f"{URL}applicable/", {"kind": "return", "kit_loan": kit_loan})
        self.assertEqual([row["entry_name"] for row in applicable.data], ["Projector"])
        self.assertEqual(self.client_of(self.other).get(f"{URL}applicable/", {"kind": "return", "kit_loan": kit_loan}).status_code, 404)

        url = f"/api/loans/kit-loans/{kit_loan}/return/"
        self.assert_error(self.client.post(url), 409, "checklist_incomplete")
        self.assertFalse(Loan.objects.filter(returned_at__isnull=False).exists())
        answers = self.answers(self.checklist, entry=str(self.projector.pk))
        for _ in range(2):
            response = self.client.post(url, {"checklist": answers}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual({loan["entry_name"]: len(loan["checks"]) for loan in response.data}, {"Chair": 0, "Projector": 2})

    def test_a_part_of_a_kit_that_is_back_is_not_asked_again(self):
        self.loan.delete()
        loans = {loan["entry_name"]: loan for loan in self.lend_kit().data}
        self.assertEqual(self.give_back(self.answers(self.checklist), Loan.objects.get(pk=loans["Projector"]["id"])).status_code, 200)
        url = f"/api/loans/kit-loans/{loans['Projector']['kit_loan']}/return/"
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(LoanCheck.objects.count(), 2)


class ProblemTests(ChecklistTestCase):
    URL = "/api/loans/problems/"

    def setUp(self):
        super().setUp()
        LoanSettings.objects.update(return_checklists=True)

    def broken(self, entry, quantity=1, blocks=True, note="Broken"):
        """Lend out some pieces and take them back with a problem."""
        checklist = Checklist.objects.filter(entry=entry, kind="return").first()
        checklist = checklist or self.make_list("Works", kind="return", blocks=blocks, entry=entry)
        loan = self.lend(entry, quantity=quantity)
        response = self.client.post(
            f"/api/loans/{loan.pk}/return/", {"checklist": self.answers(checklist, "problem", note=note)}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return loan

    def problems(self, client=None, **params):
        return (client or self.client).get(self.URL, params).data

    def resolve(self, client=None, pk=None):
        return (client or self.client).post(f"{self.URL}{pk or LoanCheck.objects.first().pk}/resolve/")

    def test_every_member_sees_and_resolves_it(self):
        self.broken(self.projector)
        member = self.client_of(self.other)
        for params in ({}, {"inventory": str(self.inventory.pk)}, {"entry": str(self.projector.pk)}):
            [problem] = self.problems(member, **params)
            self.assertEqual((problem["entry_name"], problem["text"], problem["note"]), ("Projector", "Works", "Broken"))
            self.assertEqual((problem["is_own"], problem["recorded_by_name"]), (False, None))
        self.assertEqual(self.problems(entry=str(self.box.pk)), [])
        LoanSettings.objects.update(show_names=True)
        self.assertEqual(self.problems(member)[0]["recorded_by_name"], "Rea")

        self.assertEqual(self.resolve(member).status_code, 204)
        self.assertEqual(self.resolve().status_code, 204)
        self.assertEqual(self.problems(), [])
        self.assertEqual(LoanCheck.objects.get().resolved_by, self.other)
        self.assertIsNotNone(self.client.get("/api/loans/").data[0]["checks"][0]["resolved_at"])

    def test_outsiders(self):
        self.broken(self.projector)
        client = self.client_of(self.outsider)
        self.assertEqual(self.problems(client), [])
        self.assertEqual(self.resolve(client).status_code, 404)
        self.assertEqual(APIClient().get(self.URL).status_code, 401)
        self.assert_error(self.client.get(self.URL, {"entry": "x"}), 400, "validation_error")

    def test_only_problems_can_be_resolved(self):
        checklist = self.make_list("Works", kind="return", entry=self.projector)
        loan = self.lend(self.projector)
        self.client.post(f"/api/loans/{loan.pk}/return/", {"checklist": self.answers(checklist)}, format="json")
        self.assertEqual(self.resolve().status_code, 404)

    def test_a_warning_is_shown_before_lending_but_does_not_block(self):
        self.broken(self.projector, blocks=False)
        for target in ({"entry": str(self.projector.pk)}, {"kit": self.kit.pk}):
            [row] = self.client.get(f"{URL}applicable/", {"kind": "lend", **target}).data
            self.assertEqual((row["items"], [problem["note"] for problem in row["problems"]]), ([], ["Broken"]))
        self.assertEqual(self.post_loan(self.projector).status_code, 201)

    def test_it_blocks_only_the_returned_pieces(self):
        self.broken(self.chairs, quantity=3)
        response = self.post_loan(self.chairs, quantity=8)
        self.assert_error(response, 409, "entry_held")
        self.assertEqual(response.data["params"], {"available": 7})
        self.assertEqual(self.post_loan(self.chairs, quantity=7).status_code, 201)
        self.assert_error(self.post_loan(self.chairs), 409, "entry_held")
        self.resolve()
        self.assertEqual(self.post_loan(self.chairs, quantity=3).status_code, 201)

    def test_several_problems_of_one_loan_hold_its_pieces_once(self):
        checklist = self.make_list("Works", "Clean", kind="return", blocks=True, entry=self.chairs)
        self.broken(self.chairs, quantity=6)
        self.assertEqual(checklist.items.count(), LoanCheck.objects.count())
        self.assert_error(self.post_loan(self.chairs, quantity=5), 409, "entry_held")
        self.resolve(pk=LoanCheck.objects.first().pk)
        self.assert_error(self.post_loan(self.chairs, quantity=5), 409, "entry_held")
        self.resolve(pk=LoanCheck.objects.last().pk)
        self.assertEqual(self.post_loan(self.chairs, quantity=5).status_code, 201)

    def test_reservations_and_kits_respect_it(self):
        self.make(self.projector, 0, 1)
        self.broken(self.projector)
        self.assert_error(self.reserve(self.projector, 5, 6), 409, "entry_held")
        reservation = self.client.get("/api/loans/reservations/").data[0]["id"]
        self.assert_error(self.client.post(f"/api/loans/reservations/{reservation}/lend/"), 409, "entry_held")
        self.assert_error(self.lend_kit(), 409, "kit_item_not_available")
        self.resolve()
        self.assertEqual(self.client.post(f"/api/loans/reservations/{reservation}/lend/").status_code, 201)

    def test_without_the_hold_the_other_reasons_stay(self):
        self.broken(self.chairs)
        self.make(self.chairs, 5, 6, quantity=9)
        self.assert_error(self.reserve(self.chairs, 5, 6, quantity=2), 409, "entry_not_available")

    def test_it_stays_when_the_list_or_the_switch_goes(self):
        self.broken(self.projector)
        Checklist.objects.all().delete()
        LoanSettings.objects.update(return_checklists=False)
        self.assertEqual(len(self.problems()), 1)
        self.assert_error(self.post_loan(self.projector), 409, "entry_held")

    def test_the_loan_can_not_be_deleted_or_change_its_quantity(self):
        url = f"/api/loans/{self.broken(self.chairs, quantity=2).pk}/"
        self.assert_error(self.client.delete(url), 409, "loan_has_problem")
        self.assert_error(self.client.patch(url, {"quantity": 1}, format="json"), 409, "loan_has_problem")
        self.assertEqual(self.client.patch(url, {"notes": "x"}, format="json").status_code, 200)
        self.resolve()
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_a_problem_stored_while_deleting_stays(self):
        loan = self.lend(self.projector)

        @contextmanager
        def return_first(entry_ids):
            with locked_entries(entry_ids) as entries:
                LoanCheck.objects.create(
                    loan=loan, kind="return", position=0, text="Works", required=False, blocks_lending=True,
                    state="problem", recorded_by=self.user,
                )
                yield entries

        with patch("modules.loans.views.locked_entries", return_first):
            response = self.client.delete(f"/api/loans/{loan.pk}/")
        self.assert_error(response, 409, "loan_has_problem")
        self.assertTrue(Loan.objects.filter(pk=loan.pk).exists())

    def test_it_follows_a_moved_entry(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.outsider)
        self.broken(self.projector)
        InventoryEntry.objects.filter(pk=self.projector.pk).update(inventory=second)
        self.assertEqual(self.problems(), [])
        self.assertEqual(len(self.problems(self.client_of(self.outsider))), 1)

    def test_the_status_for_other_modules(self):
        def status():
            return get_availability([self.chairs])[self.chairs.pk]

        loan = self.broken(self.chairs, quantity=4)
        self.assertEqual(status(), "available")
        self.assertEqual(self.post_loan(self.chairs, quantity=6).status_code, 201)
        self.assertEqual(status(), "unavailable")
        self.lend(self.chairs, quantity=4)
        self.assertEqual(status(), "lent_out")
        Loan.objects.exclude(pk=loan.pk).update(returned_at=loan.lent_at)
        self.resolve()
        self.assertEqual(status(), "available")
