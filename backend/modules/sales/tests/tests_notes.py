from ..models import Offer
from .tests_public import PublicTestCase

MARK = "ONLY-FOR-MEMBERS"


class InternalNoteTests(PublicTestCase):
    """An offer and a kit offer have a note for the members, next to the one for visitors."""

    def test_members_read_what_they_wrote(self):
        self.offer(price="5", note="Hardly used", internal_note="Not below 4")
        self.offer_kit(internal_note="Ask Kim first")

        self.assertEqual(self.state()["offer"]["internal_note"], "Not below 4")
        self.assertEqual(self.offers()[0]["internal_note"], "Not below 4")
        self.assertEqual(self.kits()[0]["offer"]["internal_note"], "Ask Kim first")

    def test_saving_the_offer_without_it_takes_it_away(self):
        self.offer(price="5", internal_note="Not below 4")
        self.offer(price="5")
        self.assertEqual(Offer.objects.get().internal_note, "")

    def test_it_is_as_long_as_the_note_for_visitors(self):
        self.assertEqual(self.offer(price="5", internal_note="x" * 1001).status_code, 400)
        self.assertEqual(self.offer(price="5", internal_note="x" * 1000).status_code, 200)

    def test_another_member_reads_it(self):
        self.offer(price="5", internal_note=MARK)
        offers = self.as_user(self.member).get(f"/api/sales/inventories/{self.inventory.pk}/offers/").json()
        self.assertEqual(offers[0]["internal_note"], MARK)

    def test_visitors_never_get_it(self):
        self.offer(price="5", note="Hardly used", internal_note=MARK)
        self.offer_kit(note="Complete", internal_note=MARK)
        self.publish()

        page = self.view().content.decode()

        self.assertNotIn(MARK, page)
        self.assertIn("Hardly used", page)
        self.assertIn("Complete", page)
