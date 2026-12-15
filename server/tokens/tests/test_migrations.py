from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = ("tokens", "0021_limit_label_id_padding")
AFTER = ("tokens", "0022_unique_blacklisted_token_serial")


class UniqueBlacklistedSerialMigrationTests(TransactionTestCase):
    """0022 deletes duplicates before adding the constraint: every serial has to stay blacklisted."""

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return MigrationExecutor(connection).loader.project_state([target]).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_keeps_one_row_per_serial(self):
        BlacklistedToken = self.migrate(BEFORE).get_model("tokens", "BlacklistedToken")
        first, *_ = [BlacklistedToken.objects.create(serial=serial) for serial in ("abcd", "abcd", "ABCD", "ef")]
        BlacklistedToken = self.migrate(AFTER).get_model("tokens", "BlacklistedToken")
        self.assertEqual(list(BlacklistedToken.objects.order_by("id").values_list("serial", flat=True)), ["abcd", "ef"])
        self.assertTrue(BlacklistedToken.objects.filter(pk=first.pk).exists())
