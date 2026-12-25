import shutil
import tempfile
from io import BytesIO
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from ..models import Loan, LoanCheck, LoanPhoto, LoanSettings
from .tests_checklists import URL, ChecklistTestCase
from .tests_several import RETURN

GPS_IFD = 0x8825


def picture(name="broken.jpg", size=(40, 30), image_format="JPEG", exif=None):
    output = BytesIO()
    Image.new("RGB", size, "red").save(output, format=image_format, **({"exif": exif} if exif else {}))
    return SimpleUploadedFile(name, output.getvalue(), content_type="image/jpeg")


class ReturnNoteTestCase(ChecklistTestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media)
        settings = override_settings(MEDIA_ROOT=media)
        settings.enable()
        self.addCleanup(settings.disable)
        self.media = Path(media)

    def lent_back(self, entry=None, user=None, note="", **extra):
        loan = self.lend(entry or self.projector, user=user)
        Loan.objects.filter(pk=loan.pk).update(returned_at=timezone.now(), return_note=note, **extra)
        loan.refresh_from_db()
        return loan

    def return_loan(self, loan, client=None, **body):
        return (client or self.client).post(f"/api/loans/{loan.pk}/return/", body, format="json")

    def upload(self, loan, image=None, client=None):
        return (client or self.client).post(f"/api/loans/{loan.pk}/photos/", {"image": image or picture()}, format="multipart")

    def problem(self, loan, **extra):
        return LoanCheck.objects.create(
            loan=loan, kind="return", position=0, text="Works", required=False, state="problem", **extra,
        )

    def files(self):
        return [path for path in self.media.rglob("*") if path.is_file()]

    def note_of(self, loan):
        return Loan.objects.get(pk=loan.pk).return_note


class NoteTests(ReturnNoteTestCase):
    def test_a_return_with_a_note(self):
        loan = self.lend(self.projector)
        response = self.return_loan(loan, return_note="Lens cap is missing")

        self.assertEqual((response.status_code, response.data["return_note"]), (200, "Lens cap is missing"))
        self.assertEqual(self.client.get("/api/loans/").data[0]["return_note"], "Lens cap is missing")

    def test_without_a_note(self):
        response = self.return_loan(self.lend(self.projector))

        self.assertEqual((response.data["return_note"], response.data["photos"]), ("", []))

    def test_returning_again_keeps_the_note(self):
        loan = self.lend(self.projector)
        self.return_loan(loan, return_note="First")
        self.return_loan(loan, return_note="Second")

        self.assertEqual(self.note_of(loan), "First")

    def test_a_refused_return_stores_no_note(self):
        LoanSettings.objects.update(return_checklists=True)
        self.make_list("Works", kind="return", required=("Works",), entry=self.projector)
        loan = self.lend(self.projector)

        self.assert_error(self.return_loan(loan, return_note="Broken"), 409, "checklist_incomplete")
        self.assertEqual(self.note_of(loan), "")

    def test_several_loans_with_their_own_notes(self):
        first, second, third = (self.lend(entry) for entry in (self.projector, self.chairs, self.chairs))
        response = self.client.post(RETURN, {
            "loans": [first.pk, second.pk, third.pk],
            "return_notes": [{"loan": first.pk, "note": "Dusty"}, {"loan": third.pk, "note": "One leg is loose"}],
        }, format="json")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([self.note_of(loan) for loan in (first, second, third)], ["Dusty", "", "One leg is loose"])
        self.assertFalse(Loan.objects.filter(returned_at__isnull=True).exists())

    def test_a_kit_with_a_note_for_one_item(self):
        kit_loan = self.lend_kit().data[0]["kit_loan"]
        url = f"/api/loans/kit-loans/{kit_loan}/return/"
        response = self.client.post(
            url, {"return_notes": [{"entry": str(self.chairs.pk), "note": "Scratched"}]}, format="json",
        )

        self.assertEqual({loan["entry_name"]: loan["return_note"] for loan in response.data}, {"Chair": "Scratched", "Projector": ""})
        self.client.post(url, {"return_notes": [{"entry": str(self.chairs.pk), "note": "Again"}]}, format="json")
        self.assertEqual(Loan.objects.get(entry=self.chairs).return_note, "Scratched")

    def test_a_note_for_something_else_refuses_all(self):
        loan, other = self.lend(self.projector), self.lend(self.chairs)
        response = self.client.post(
            RETURN, {"loans": [loan.pk], "return_notes": [{"loan": other.pk, "note": "x"}]}, format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Loan.objects.filter(returned_at__isnull=True).count(), 2)

    def test_change_it_later(self):
        loan = self.lent_back(note="Old")
        response = self.client.patch(f"/api/loans/{loan.pk}/", {"return_note": "New"}, format="json")
        self.assertEqual((response.status_code, response.data["return_note"]), (200, "New"))
        self.client.patch(f"/api/loans/{loan.pk}/", {"return_note": ""}, format="json")
        self.assertEqual(self.note_of(loan), "")

    def test_only_for_something_returned(self):
        loan = self.lend(self.projector)
        for response in (
            self.client.patch(f"/api/loans/{loan.pk}/", {"return_note": "Early"}, format="json"),
            self.client.post("/api/loans/", {"entry": str(self.box.pk), "return_note": "Early"}, format="json"),
        ):
            self.assertEqual(response.status_code, 400)

    def test_a_loan_with_a_note_or_a_photo_keeps_its_entry(self):
        with_note, with_photo = self.lent_back(note="Dusty"), self.lent_back()
        self.upload(with_photo)
        for loan in (with_note, with_photo):
            response = self.client.patch(f"/api/loans/{loan.pk}/", {"entry": str(self.box.pk)}, format="json")
            self.assert_error(response, 409, "loan_entry_fixed")

    def test_nobody_else_can_read_or_change_it(self):
        loan = self.lent_back(note="Private")
        client = self.client_of(self.other)

        self.assertEqual(client.get("/api/loans/").data, [])
        self.assertEqual(client.patch(f"/api/loans/{loan.pk}/", {"return_note": "x"}, format="json").status_code, 404)

    def test_the_loan_of_someone_who_left(self):
        loan = self.lend(self.projector, user=self.outsider)
        response = self.return_loan(loan, return_note="Found it in the cellar")

        self.assertEqual((response.status_code, response.data["return_note"]), (200, ""))
        self.assertEqual(self.note_of(loan), "Found it in the cellar")
        self.assertEqual(self.upload(loan).status_code, 201)


class PhotoTests(ReturnNoteTestCase):
    def test_add_see_and_remove(self):
        loan = self.lent_back()
        photo = self.upload(loan)
        self.assertEqual(photo.status_code, 201, photo.data)
        self.assertEqual(self.client.get("/api/loans/").data[0]["photos"], [photo.data])

        response = self.client.get(photo.data["url"])
        self.assertEqual((response.status_code, response["Content-Type"]), (200, "image/jpeg"))
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(Image.open(BytesIO(b"".join(response.streaming_content))).size, (40, 30))

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(photo.data["url"]).status_code, 204)
        self.assertEqual((LoanPhoto.objects.count(), self.files()), (0, []))
        self.assertEqual(self.client.get(photo.data["url"]).status_code, 404)

    def test_stored_without_metadata_scaled_down_and_under_a_new_name(self):
        exif = Image.Exif()
        exif.get_ifd(GPS_IFD)[1] = "N"
        self.upload(self.lent_back(), picture("tioan-at-home.jpg", (4000, 100), exif=exif))

        [path] = self.files()
        self.assertNotIn("tioan", path.name)
        with Image.open(path) as image:
            self.assertEqual(dict(image.getexif()), {})
            self.assertLess(image.width, 4000)

    def test_the_content_decides_the_format(self):
        response = self.upload(self.lent_back(), picture("photo.jpg", image_format="PNG"))

        self.assertEqual(self.client.get(response.data["url"])["Content-Type"], "image/png")

    def test_refused_files(self):
        loan = self.lent_back()
        broken = picture(size=(400, 400)).read()[:900]
        for content in (b"no picture", broken):
            self.assert_error(self.upload(loan, SimpleUploadedFile("a.jpg", content)), 400, "invalid_image")
        with override_settings(MAX_FILE_SIZE=100):
            self.assertEqual(self.upload(loan).data["code"], "file_too_large")
        self.assert_error(self.client.post(f"/api/loans/{loan.pk}/photos/"), 400, "file_required")
        self.assertEqual(self.files(), [])

    def test_at_most_five(self):
        loan = self.lent_back()
        for _ in range(5):
            self.assertEqual(self.upload(loan).status_code, 201)
        self.assert_error(self.upload(loan), 409, "loan_too_many_photos")
        self.assertEqual(len(self.files()), 5)

    def test_only_after_the_return(self):
        self.assert_error(self.upload(self.lend(self.projector)), 409, "loan_not_returned")

    def test_the_files_go_with_the_loan_and_with_the_entry(self):
        for delete in (lambda loan: self.client.delete(f"/api/loans/{loan.pk}/"), lambda loan: loan.entry.delete()):
            loan = self.lent_back()
            self.upload(loan)
            with self.captureOnCommitCallbacks(execute=True):
                delete(loan)
            self.assertEqual(self.files(), [])

    def test_not_for_other_members(self):
        self.only_own_returns()
        loan = self.lent_back()
        url = self.upload(loan).data["url"]
        for client in (self.client_of(self.other), self.client_of(self.outsider)):
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.delete(url).status_code, 404)
            self.assertEqual(self.upload(loan, client=client).status_code, 404)

    def test_the_media_url_does_not_serve_it(self):
        self.upload(self.lent_back())
        name = LoanPhoto.objects.get().image.name

        self.assertTrue((self.media / name).is_file())
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f"/media/{name}").status_code, 404)


class ProblemTests(ReturnNoteTestCase):
    def test_all_members_see_note_and_photos_while_the_problem_is_open(self):
        self.only_own_returns()
        loan = self.lent_back(note="Fell down")
        photo = self.upload(loan).data
        problem = self.problem(loan)
        client = self.client_of(self.other)

        shown = client.get("/api/loans/problems/", {"inventory": str(self.inventory.pk)}).data[0]
        self.assertEqual((shown["loan"], shown["return_note"], shown["photos"]), (loan.pk, "Fell down", [photo]))
        self.assertEqual(client.get(photo["url"]).status_code, 200)
        self.assertEqual(client.delete(photo["url"]).status_code, 404)
        self.assertEqual(self.client_of(self.outsider).get(photo["url"]).status_code, 404)

        client.post(f"/api/loans/problems/{problem.pk}/resolve/")
        self.assertEqual(client.get(photo["url"]).status_code, 404)
        self.assertEqual(self.client.get(photo["url"]).status_code, 200)

    def test_shown_before_it_is_lent_out_again(self):
        self.problem(self.lent_back(note="Fell down"))
        response = self.client.get(f"{URL}applicable/", {"kind": "lend", "entry": str(self.projector.pk)})

        self.assertEqual(response.data[0]["problems"][0]["return_note"], "Fell down")


class AskTests(ReturnNoteTestCase):
    def asked(self, **params):
        response = self.client.get(f"{URL}applicable/", {"kind": "return", **params})
        self.assertEqual(response.status_code, 200, response.data)
        return [(group["entry_name"], group["loan"]) for group in response.data]

    def test_one_tap_is_the_default(self):
        self.lend(self.projector)
        self.assertEqual(self.asked(entry=str(self.projector.pk)), [])

    def test_an_inventory_can_ask_on_every_return(self):
        self.client.patch(f"/api/loans/settings/{self.inventory.pk}/", {"ask_on_return": True}, format="json")
        loans = [self.lend(self.box), self.lend(self.chairs)]
        kit_loan = self.lend_kit().data[0]["kit_loan"]

        self.assertEqual(self.asked(entry=str(self.projector.pk)), [("Projector", None)])
        self.assertEqual(self.asked(loan=[loan.pk for loan in loans]), [("Tent box", loans[0].pk), ("Chair", loans[1].pk)])
        self.assertCountEqual(self.asked(kit_loan=kit_loan), [("Projector", None), ("Chair", None)])
        self.assertEqual(self.asked(kind="lend", entry=str(self.projector.pk)), [])

    def test_a_client_can_ask_for_all(self):
        params = {"entry": str(self.projector.pk), "include_all": "true"}

        self.assertEqual(self.asked(**params), [("Projector", None)])
        self.assertEqual(self.asked(**params, kind="lend"), [])
