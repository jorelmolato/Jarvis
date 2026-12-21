import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

from jarvis.single_instance import InstanceLock
from jarvis.ui import main


class SingleInstanceTests(unittest.TestCase):
    def test_rejects_another_process_and_allows_restart_after_close(self):
        name = "Local\\Jarvis-test-" + uuid.uuid4().hex
        lock = InstanceLock(name)
        code = ("import sys; from jarvis.single_instance import InstanceLock; "
                "lock=InstanceLock(sys.argv[1]); "
                "sys.exit(0 if lock.acquire() else 2)")
        try:
            self.assertTrue(lock.acquire())
            blocked = subprocess.run([sys.executable, "-c", code, name], check=False, timeout=10)
            self.assertEqual(blocked.returncode, 2)
        finally:
            lock.close()
        restarted = subprocess.run([sys.executable, "-c", code, name], check=False, timeout=10)
        self.assertEqual(restarted.returncode, 0)

    def test_duplicate_launch_shows_message_without_loading_config(self):
        with patch("jarvis.ui.QApplication"), \
             patch("jarvis.ui.InstanceLock") as instance, \
             patch("jarvis.ui.QMessageBox.information") as message, \
             patch("jarvis.ui.load_config") as load:
            instance.return_value.acquire.return_value = False
            self.assertEqual(main(), 0)
            message.assert_called_once()
            load.assert_not_called()
            instance.return_value.close.assert_called_once()

    def test_lock_failure_is_reported_and_configuration_is_not_loaded(self):
        with patch("jarvis.ui.QApplication"), \
             patch("jarvis.ui.InstanceLock") as instance, \
             patch("jarvis.ui.QMessageBox.critical") as message, \
             patch("jarvis.ui.load_config") as load:
            instance.return_value.acquire.side_effect = OSError("permission denied")
            self.assertEqual(main(), 1)
            self.assertIn("permission denied", message.call_args.args[2])
            load.assert_not_called()
            instance.return_value.close.assert_called_once()

    def test_lock_is_released_when_setup_fails(self):
        with patch("jarvis.ui.QApplication"), \
             patch("jarvis.ui.InstanceLock") as instance, \
             patch("jarvis.ui.QMessageBox.critical"), \
             patch("jarvis.ui.load_config", side_effect=ValueError("invalid configuration")):
            instance.return_value.acquire.return_value = True
            self.assertEqual(main(), 1)
            instance.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
