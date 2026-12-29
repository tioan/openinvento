import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from django.test import TransactionTestCase, override_settings

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..backup import BACKUP_DATABASE_NAME, copy_database, create_instance_backup


class BackupModuleTests(TransactionTestCase):
	"""The backup logic lives in openinvento.backup, independent of the view."""

	def setUp(self):
		self.data_dir = Path(tempfile.mkdtemp())
		self.addCleanup(shutil.rmtree, self.data_dir)
		CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL)

	def test_create_instance_backup_returns_a_rewound_zip_with_database_and_files(self):
		(self.data_dir / "media").mkdir()
		(self.data_dir / "media" / "photo.jpg").write_bytes(b"jpeg")

		with override_settings(DATA_DIR=self.data_dir):
			archive_file = create_instance_backup()
		self.addCleanup(archive_file.close)

		self.assertEqual(archive_file.tell(), 0)
		names = zipfile.ZipFile(archive_file).namelist()
		self.assertIn(BACKUP_DATABASE_NAME, names)
		self.assertIn("media/photo.jpg", names)

	def test_copy_database_writes_a_readable_database(self):
		target = self.data_dir / "copy.sqlite3"

		copy_database(target)

		database = sqlite3.connect(target)
		try:
			usernames = [row[0] for row in database.execute("SELECT username FROM account_auth_customuser")]
		finally:
			database.close()
		self.assertIn("admin", usernames)
